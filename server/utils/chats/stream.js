const { v4: uuidv4 } = require("uuid");
const { DocumentManager } = require("../DocumentManager");
const { WorkspaceChats } = require("../../models/workspaceChats");
const { WorkspaceParsedFiles } = require("../../models/workspaceParsedFiles");
const { getVectorDbClass, resolveProviderConnector } = require("../helpers");
const { addChatCostToMetrics } = require("../helpers/modelPricing");
const { writeResponseChunk } = require("../helpers/chat/responses");
const { abortConnectorOnClientDisconnect } = require("../helpers/abortSignals");
const { grepAgents } = require("./agents");
const {
  grepCommand,
  VALID_COMMANDS,
  chatPrompt,
  recentChatHistory,
  sourceIdentifier,
} = require("./index");
const {
  resolveReasoningEffort,
  usesModelRouter,
} = require("../helpers/reasoningEffort");
const { withSpan, truncateText } = require("../eval/tracing");

const VALID_CHAT_MODE = ["automatic", "chat", "query"];

async function streamChatWithWorkspace(
  response,
  workspace,
  message,
  chatMode = "automatic",
  user = null,
  thread = null,
  attachments = [],
  sessionReasoningEffort = null,
  evalContext = null
) {
  return withSpan(
    "rag.chat",
    evalContext,
    { "openinference.span.kind": "CHAIN" },
    () =>
      _streamChatWithWorkspace(
        response,
        workspace,
        message,
        chatMode,
        user,
        thread,
        attachments,
        sessionReasoningEffort,
        evalContext
      )
  );
}

async function _streamChatWithWorkspace(
  response,
  workspace,
  message,
  chatMode = "automatic",
  user = null,
  thread = null,
  attachments = [],
  sessionReasoningEffort = null,
  evalContext = null
) {
  const uuid = uuidv4();
  // Routed workspaces show no reasoning controls, so a stored effort is
  // never applied to whichever model the router picks.
  if (usesModelRouter(workspace)) sessionReasoningEffort = null;
  const updatedMessage = await grepCommand(message, user);

  if (Object.keys(VALID_COMMANDS).includes(updatedMessage)) {
    const data = await VALID_COMMANDS[updatedMessage](
      workspace,
      message,
      uuid,
      user,
      thread,
      response,
      attachments
    );
    writeResponseChunk(response, data);
    return;
  }

  // If is agent enabled chat we will exit this flow early.
  const isAgentChat = await grepAgents({
    uuid,
    response,
    message: updatedMessage,
    user,
    workspace,
    thread,
    attachments,
    reasoningEffort: sessionReasoningEffort,
  });
  if (isAgentChat) return;

  const {
    connector: LLMConnector,
    routingMetadata,
    prefetchedContext,
    error: routerError,
  } = await withSpan(
    "rag.routing",
    evalContext,
    { "openinference.span.kind": "CHAIN" },
    () =>
      resolveLLMConnector({
        workspace,
        message: updatedMessage,
        user,
        thread,
        attachments,
      })
  );

  if (routerError) {
    return writeResponseChunk(response, {
      id: uuid,
      type: "abort",
      textResponse: null,
      sources: [],
      close: true,
      error: routerError,
    });
  }

  // Stopping the generation (or closing the tab) should stop the provider
  // generating too, not just stop us reading the response.
  abortConnectorOnClientDisconnect(response, LLMConnector);

  if (routingMetadata?.routedTo?.shouldNotify) {
    writeResponseChunk(response, {
      uuid: `${uuid}:route`,
      type: "modelRouteNotification",
      routedTo: routingMetadata.routedTo,
    });
  }

  const VectorDb = getVectorDbClass();

  const messageLimit = workspace?.openAiHistory ?? 20;
  const hasVectorizedSpace = await VectorDb.hasNamespace(workspace.slug);
  const embeddingsCount = await VectorDb.namespaceCount(workspace.slug);

  // User is trying to query-mode chat a workspace that has no data in it - so
  // we should exit early as no information can be found under these conditions.
  if ((!hasVectorizedSpace || embeddingsCount === 0) && chatMode === "query") {
    const textResponse =
      workspace?.queryRefusalResponse ??
      "There is no relevant information in this workspace to answer your query.";
    writeResponseChunk(response, {
      id: uuid,
      type: "textResponse",
      textResponse,
      sources: [],
      attachments,
      close: true,
      error: null,
    });
    await WorkspaceChats.new({
      workspaceId: workspace.id,
      prompt: message,
      response: {
        text: textResponse,
        sources: [],
        type: chatMode,
        attachments,
      },
      threadId: thread?.id || null,
      include: false,
      user,
    });
    return;
  }

  // If we are here we know that we are in a workspace that is:
  // 1. Chatting in "chat" mode and may or may _not_ have embeddings
  // 2. Chatting in "query" mode and has at least 1 embedding
  let completeText;
  let metrics = {};
  let contextTexts = [];
  let sources = [];
  let pinnedDocIdentifiers = [];

  // If the router pre-fetched context we can reuse it; otherwise fetch fresh.
  const {
    rawHistory,
    chatHistory,
    pinnedDocs: prefetchedPinnedDocs,
    parsedFiles: prefetchedParsedFiles,
  } = prefetchedContext ??
  (await recentChatHistory({ user, workspace, thread, messageLimit }));

  // Pinned docs — reuse pre-fetched if available, otherwise fetch with token cap.
  const pinnedDocs =
    prefetchedPinnedDocs ??
    (await new DocumentManager({
      workspace,
      maxTokens: LLMConnector.promptWindowLimit(),
    }).pinnedDocs());
  pinnedDocs.forEach((doc) => {
    const { pageContent, ...metadata } = doc;
    pinnedDocIdentifiers.push(sourceIdentifier(doc));
    contextTexts.push(doc.pageContent);
    sources.push({
      text:
        pageContent.slice(0, 1_000) + "...continued on in source document...",
      ...metadata,
    });
  });

  // Parsed files — reuse pre-fetched if available, otherwise fetch fresh.
  const parsedFiles =
    prefetchedParsedFiles ??
    (await WorkspaceParsedFiles.getContextFiles(
      workspace,
      thread || null,
      user || null
    ));
  parsedFiles.forEach((doc) => {
    const { pageContent, ...metadata } = doc;
    contextTexts.push(doc.pageContent);
    sources.push({
      text:
        pageContent.slice(0, 1_000) + "...continued on in source document...",
      ...metadata,
    });
  });

  const vectorSearchResults =
    embeddingsCount !== 0
      ? await withSpan(
          "retrieval.similarity_search",
          evalContext,
          {
            "openinference.span.kind": "RETRIEVER",
            "retrieval.top_k": workspace?.topN ?? 4,
            "retrieval.threshold": workspace?.similarityThreshold ?? 0.25,
          },
          async (span) => {
            const res = await VectorDb.performSimilaritySearch({
              namespace: workspace.slug,
              input: updatedMessage,
              LLMConnector,
              similarityThreshold: workspace?.similarityThreshold,
              topN: workspace?.topN,
              filterIdentifiers: pinnedDocIdentifiers,
              rerank: workspace?.vectorSearchMode === "rerank",
              evalContext,
            });
            span.setAttribute(
              "retrieval.selected",
              JSON.stringify(
                (res.sources || []).map((source, rank) => ({
                  chunk_id: source.id ?? null,
                  doc_id: source.docId ?? null,
                  score: source.score ?? null,
                  rank,
                }))
              )
            );
            return res;
          }
        )
      : {
          contextTexts: [],
          sources: [],
          message: null,
        };

  // Failed similarity search if it was run at all and failed.
  if (!!vectorSearchResults.message) {
    writeResponseChunk(response, {
      id: uuid,
      type: "abort",
      textResponse: null,
      sources: [],
      close: true,
      error: vectorSearchResults.message,
    });
    return;
  }

  const { fillSourceWindow } = require("../helpers/chat");
  const nDocsTarget = workspace?.topN || 4;
  const filledSources = await withSpan(
    "context.backfill",
    evalContext,
    {
      "openinference.span.kind": "CHAIN",
      "context.n_docs_target": nDocsTarget,
    },
    async (span) => {
      const filled = fillSourceWindow({
        nDocs: nDocsTarget,
        searchResults: vectorSearchResults.sources,
        history: rawHistory,
        filterIdentifiers: pinnedDocIdentifiers,
      });
      span.setAttribute(
        "context.backfilled",
        JSON.stringify(filled.backfilled || [])
      );
      return filled;
    }
  );

  // Why does contextTexts get all the info, but sources only get current search?
  // This is to give the ability of the LLM to "comprehend" a contextual response without
  // populating the Citations under a response with documents the user "thinks" are irrelevant
  // due to how we manage backfilling of the context to keep chats with the LLM more correct in responses.
  // If a past citation was used to answer the question - that is visible in the history so it logically makes sense
  // and does not appear to the user that a new response used information that is otherwise irrelevant for a given prompt.
  // TLDR; reduces GitHub issues for "LLM citing document that has no answer in it" while keep answers highly accurate.
  contextTexts = [...contextTexts, ...filledSources.contextTexts];
  sources = [...sources, ...vectorSearchResults.sources];

  // If in query mode and no context chunks are found from search, backfill, or pins -  do not
  // let the LLM try to hallucinate a response or use general knowledge and exit early
  if (chatMode === "query" && contextTexts.length === 0) {
    const textResponse =
      workspace?.queryRefusalResponse ??
      "There is no relevant information in this workspace to answer your query.";
    writeResponseChunk(response, {
      id: uuid,
      type: "textResponse",
      textResponse,
      sources: [],
      close: true,
      error: null,
    });

    await WorkspaceChats.new({
      workspaceId: workspace.id,
      prompt: message,
      response: {
        text: textResponse,
        sources: [],
        type: chatMode,
        attachments,
      },
      threadId: thread?.id || null,
      include: false,
      user,
    });
    return;
  }

  // Save the prompt before calling the LLM so it stays in the thread even if
  // the response fails or the user leaves before it finishes.
  const { chat } = await WorkspaceChats.new({
    workspaceId: workspace.id,
    prompt: message,
    response: { text: "", sources: [], type: chatMode, attachments },
    threadId: thread?.id || null,
    user,
  });
  if (chat)
    writeResponseChunk(response, {
      uuid,
      type: "promptChatId",
      chatId: chat.id,
    });

  // Compress & Assemble message to ensure prompt passes token limit with room for response
  // and build system messages based on inputs and history.
  // Reuse the system prompt from routing pre-fetch when available.
  const {
    LLMPerformanceMonitor,
  } = require("../helpers/chat/LLMPerformanceMonitor");
  const messages = await withSpan(
    "context.assemble",
    evalContext,
    { "openinference.span.kind": "CHAIN" },
    async (span) => {
      const systemPrompt =
        prefetchedContext?.systemPrompt ??
        (await chatPrompt(workspace, user, {
          prompt: updatedMessage,
          rawHistory,
        }));
      const assembled = await LLMConnector.compressMessages(
        {
          systemPrompt,
          userPrompt: updatedMessage,
          contextTexts,
          chatHistory,
          attachments,
        },
        rawHistory
      );
      span.setAttribute(
        "context.final_chunk_ids",
        JSON.stringify(
          (filledSources.sources || [])
            .map((source) => source?.id ?? null)
            .filter((id) => id != null)
        )
      );
      span.setAttribute(
        "context.token_count",
        LLMPerformanceMonitor.countTokens(assembled)
      );
      span.setAttribute(
        "context.final_context_texts",
        JSON.stringify(
          (contextTexts || []).slice(0, 20).map((text) => truncateText(text))
        )
      );
      return assembled;
    }
  );

  const reasoningEffort = await resolveReasoningEffort(
    LLMConnector,
    sessionReasoningEffort
  );

  await withSpan(
    "llm.generate",
    evalContext,
    {
      "openinference.span.kind": "LLM",
      "llm.model": LLMConnector.model ?? null,
      "llm.temperature": LLMConnector.temperature ?? null,
    },
    async (span) => {
      // If streaming is not explicitly enabled for connector
      // we do regular waiting of a response and send a single chunk.
      if (LLMConnector.streamingEnabled() !== true) {
        console.log(
          `\x1b[31m[STREAMING DISABLED]\x1b[0m Streaming is not available for ${LLMConnector.constructor.name}. Will use regular chat method.`
        );
        const { textResponse, metrics: performanceMetrics } =
          await LLMConnector.getChatCompletion(messages, {
            user: user,
            reasoningEffort,
          });

        completeText = textResponse;
        metrics = addChatCostToMetrics(performanceMetrics, {
          routingMetadata,
          workspace,
          connector: LLMConnector,
        });
        writeResponseChunk(response, {
          uuid,
          sources,
          type: "textResponseChunk",
          textResponse: completeText,
          close: true,
          error: false,
          metrics,
        });
      } else {
        const stream = await LLMConnector.streamGetChatCompletion(messages, {
          user: user,
          reasoningEffort,
        });
        completeText = await LLMConnector.handleStream(response, stream, {
          uuid,
          sources,
        });
        metrics = addChatCostToMetrics(stream.metrics, {
          routingMetadata,
          workspace,
          connector: LLMConnector,
        });
      }

      span.setAttribute(
        "llm.prompt_tokens",
        Number(metrics?.prompt_tokens) || 0
      );
      span.setAttribute(
        "llm.completion_tokens",
        Number(metrics?.completion_tokens) || 0
      );
      span.setAttribute("output.value", truncateText(completeText ?? ""));
      span.setAttribute(
        "output.sources",
        JSON.stringify(
          (sources || []).map((source) => ({
            chunk_id: source?.id ?? null,
            doc_id: source?.docId ?? null,
            score: source?.score ?? null,
          }))
        )
      );
      if (metrics?.ttft_ms != null)
        span.setAttribute("llm.ttft_ms", Number(metrics.ttft_ms));
    }
  );

  if (completeText?.length > 0) {
    const completedChat = {
      workspaceId: workspace.id,
      prompt: message,
      response: {
        text: completeText,
        sources,
        type: chatMode,
        attachments,
        metrics,
      },
      threadId: thread?.id || null,
      user,
      include: true,
    };
    // The early save can fail, so fall back to creating the row here.
    const { chat: savedChat } = chat
      ? await WorkspaceChats.upsert(chat.id, completedChat)
      : await WorkspaceChats.new(completedChat);

    writeResponseChunk(response, {
      uuid,
      type: "finalizeResponseStream",
      close: true,
      error: false,
      chatId: savedChat?.id,
      metrics,
    });
    return;
  }

  writeResponseChunk(response, {
    uuid,
    type: "finalizeResponseStream",
    close: true,
    error: false,
    metrics,
  });
  return;
}

async function resolveLLMConnector({
  workspace,
  message,
  user,
  thread,
  attachments,
}) {
  try {
    const result = await resolveProviderConnector({
      workspace,
      prompt: message,
      user,
      thread,
      attachments,
    });
    return { ...result, error: null };
  } catch (routerError) {
    return {
      connector: null,
      routingMetadata: null,
      prefetchedContext: null,
      error: `Model router error: ${routerError.message}`,
    };
  }
}

module.exports = {
  VALID_CHAT_MODE,
  streamChatWithWorkspace,
};
