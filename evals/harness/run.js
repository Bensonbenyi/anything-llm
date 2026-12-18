#!/usr/bin/env node
"use strict";

/**
 * 阶段 04 评测执行器（harness）。
 *
 * 职责：加载数据集 → 预检/预热 → 逐题调用 AnythingLLM（带 x-eval-* header，产生 Phoenix trace）
 * → 确定性评分器 → LLM-as-judge 语义评分 → 写回 Phoenix Experiment → 聚合 + JSON/Markdown 报告。
 *
 * 用法示例：
 *   node evals/harness/run.js --suite formal-v3-regression-smoke --variant baseline \
 *     --run-id p4-smoke-001 --out-dir evals/artifacts/p4/smoke-001 --experiment-name baseline__smoke__p4
 */

const fs = require("fs");
const path = require("path");
const os = require("os");
const crypto = require("crypto");
const { execFileSync } = require("child_process");

const E = require("../evaluators");
const { SUCCESS_WEIGHTS, successScore, summarizeMetric, mean, percentile } = require("../evaluators/stats");
const { loadQuestions, loadChunkMap, loadDatasetVersion, buildRobustnessGoldMap, ROOT } = require("./lib/dataset");
const {
  envValues,
  ping,
  workspaceIntegrity,
  clearWorkspaceHistory,
  seedHistory,
  setChatMode,
  streamChat,
  getServerRssMb,
} = require("./lib/anythingllm");
const phoenix = require("./lib/phoenix");
const { aggregateRecords, buildFailureSamples } = require("./lib/aggregate");
const {
  loadVariants,
  loadVariant,
  computeTarget,
  applyVariant,
  restoreVariant,
  variantInfoForRecord,
} = require("./lib/variants");

function parseArgs(argv) {
  const args = {
    suite: "formal-v3-regression-smoke",
    variant: "baseline",
    runId: null,
    baseUrl: "http://localhost:3002",
    workspaceSlug: null,
    phoenixUrl: "http://localhost:6006",
    phoenixProject: "anythingllm-rag-eval",
    outDir: null,
    experimentName: null,
    ids: null,
    limit: null,
    resume: false,
    judge: true,
    judgeModel: process.env.EVAL_JUDGE_MODEL || "glm-4-flash",
    judgeConcurrency: 4,
    judgeCacheDir: null,
    traceWaitSeconds: 30,
    timeoutSeconds: 300,
    warmup: 2,
    skipPhoenixSync: false,
    snapshotOut: null,
    reportOut: null,
    baselineSnapshotId: null,
    maxJudge: null,
    reaggregate: false,
  };
  for (let i = 2; i < argv.length; i += 1) {
    const a = argv[i];
    const next = () => {
      i += 1;
      if (i >= argv.length) throw new Error(`参数 ${a} 缺少值`);
      return argv[i];
    };
    switch (a) {
      case "--suite": args.suite = next(); break;
      case "--variant": args.variant = next(); break;
      case "--run-id": args.runId = next(); break;
      case "--base-url": args.baseUrl = next(); break;
      case "--workspace-slug": args.workspaceSlug = next(); break;
      case "--phoenix-url": args.phoenixUrl = next(); break;
      case "--phoenix-project": args.phoenixProject = next(); break;
      case "--out-dir": args.outDir = next(); break;
      case "--experiment-name": args.experimentName = next(); break;
      case "--ids": args.ids = next(); break;
      case "--limit": args.limit = Number(next()); break;
      case "--resume": args.resume = true; break;
      case "--no-judge": args.judge = false; break;
      case "--judge-model": args.judgeModel = next(); break;
      case "--judge-concurrency": args.judgeConcurrency = Number(next()); break;
      case "--judge-cache-dir": args.judgeCacheDir = next(); break;
      case "--trace-wait": args.traceWaitSeconds = Number(next()); break;
      case "--timeout": args.timeoutSeconds = Number(next()); break;
      case "--warmup": args.warmup = Number(next()); break;
      case "--skip-phoenix-sync": args.skipPhoenixSync = true; break;
      case "--snapshot-out": args.snapshotOut = next(); break;
      case "--report-out": args.reportOut = next(); break;
      case "--baseline-snapshot-id": args.baselineSnapshotId = next(); break;
      case "--max-judge": args.maxJudge = Number(next()); break;
      case "--reaggregate": args.reaggregate = true; break;
      case "--help":
      case "-h":
        printHelp();
        process.exit(0);
        break;
      default:
        throw new Error(`未知参数: ${a}`);
    }
  }
  return args;
}

function printHelp() {
  console.log(`阶段 04 评测执行器
  --suite <name>              评测套件（${Object.keys(require("./lib/dataset").SUITES).join(", ")}）
  --variant <name>            variant 名称（默认 baseline；定义见 evals/harness/variants.json，如 concise-prompt）
  --run-id <id>               运行 ID（写入 trace 的 eval.run_id）
  --out-dir <dir>             产物目录（默认 evals/artifacts/p4/<run-id>）
  --base-url <url>            AnythingLLM 地址（默认 http://localhost:3002，需 EVAL_TRACING_ENABLED=true）
  --phoenix-url <url>         Phoenix 地址（默认 http://localhost:6006）
  --experiment-name <name>    Phoenix Experiment 名称
  --ids a,b,c                 只跑指定题号
  --limit N                   只跑前 N 题（冒烟）
  --no-judge                  跳过 LLM judge（仅确定性评分）
  --judge-model <model>       judge 模型（默认 glm-4-flash，必须 ≠ 被测模型）
  --judge-concurrency N       judge 并发（默认 4）
  --resume                    从 runs.jsonl 断点续跑
  --warmup N                  预热查询数（默认 2）
  --skip-phoenix-sync         不写 Phoenix Experiment
  --snapshot-out <file>       写出基线快照 JSON
  --report-out <file>         写出 Markdown 报告
`);
}

function utcNow() {
  return new Date().toISOString();
}

function timestampCompact() {
  return new Date().toISOString().replace(/[-:.TZ]/g, "").slice(0, 14);
}

function gitInfo() {
  try {
    const commit = execFileSync("git", ["rev-parse", "HEAD"], { cwd: ROOT, encoding: "utf8" }).trim();
    const branch = execFileSync("git", ["rev-parse", "--abbrev-ref", "HEAD"], { cwd: ROOT, encoding: "utf8" }).trim();
    return { commit, branch };
  } catch (_) {
    return { commit: null, branch: null };
  }
}

function hardwareInfo() {
  const cpus = os.cpus();
  return {
    platform: process.platform,
    release: os.release(),
    arch: os.arch(),
    cpu_model: cpus[0]?.model || null,
    cpu_count: cpus.length,
    total_memory_gb: Number((os.totalmem() / 1024 ** 3).toFixed(2)),
    node: process.version,
    hostname: os.hostname(),
  };
}

function sha256File(file) {
  return crypto.createHash("sha256").update(fs.readFileSync(file)).digest("hex");
}

function parseArrayAttr(v) {
  if (Array.isArray(v)) return v;
  if (typeof v === "string") {
    try {
      const p = JSON.parse(v);
      return Array.isArray(p) ? p : [];
    } catch (_) {
      return [];
    }
  }
  return [];
}

function extractIds(list) {
  return parseArrayAttr(list)
    .map((x) => (typeof x === "string" ? x : x && (x.chunk_id || x.id)))
    .filter((x) => typeof x === "string" && x.length > 0);
}

function spanByName(trace, name) {
  return ((trace && trace.spans) || []).filter((s) => s.name === name);
}

function firstSpanAttrs(trace, name) {
  const sp = spanByName(trace, name)[0];
  return (sp && sp.attributes) || {};
}

function compactTraceForRecord(trace) {
  if (!trace) return null;
  const keepAttrs = new Set([
    "eval.run_id", "eval.case_id", "eval.variant", "eval.corpus_id",
    "retrieval.top_k", "retrieval.threshold", "retrieval.selected",
    "retrieval.candidates", "retrieval.candidates_before", "retrieval.candidates_after",
    "retrieval.search_limit", "context.backfilled", "context.n_docs_target",
    "context.final_chunk_ids", "context.token_count",
    "llm.model", "llm.temperature", "llm.prompt_tokens", "llm.completion_tokens",
    "llm.ttft_ms", "output.sources",
  ]);
  return {
    trace_id: trace.trace_id,
    span_count: trace.span_count,
    spans: (trace.spans || []).map((s) => {
      const attrs = {};
      for (const [k, v] of Object.entries(s.attributes || {})) {
        if (keepAttrs.has(k)) attrs[k] = typeof v === "string" && v.length > 800 ? `${v.slice(0, 800)}...` : v;
      }
      return {
        name: s.name,
        span_kind: s.span_kind,
        parent_id: s.parent_id,
        start_time: s.start_time,
        end_time: s.end_time,
        status_code: s.status_code,
        attributes: attrs,
      };
    }),
  };
}

async function runWarmup({ args, spec, workspaceId, integrity }) {
  const warmups = [];
  if (args.warmup <= 0) return warmups;
  const questions = [
    "你好，请用一句话确认服务正常。",
    "请确认当前知识库是否可用。",
    "介绍一下你能做什么。",
  ];
  await setChatMode(args.baseUrl, spec.workspaceSlug, "query").catch(() => {});
  for (let i = 0; i < args.warmup; i += 1) {
    clearWorkspaceHistory(workspaceId);
    const started = utcNow();
    try {
      const res = await streamChat({
        baseUrl: args.baseUrl,
        slug: spec.workspaceSlug,
        message: questions[i % questions.length],
        headers: {
          "x-eval-run-id": `${args.runId}-warmup`,
          "x-eval-case-id": `warmup-${i + 1}`,
          "x-eval-variant": args.variant,
          "x-eval-corpus-id": spec.corpusId,
        },
        timeoutMs: args.timeoutSeconds * 1000,
      });
      warmups.push({
        index: i + 1,
        status: res.status,
        error: res.error,
        latency_ms: res.latency_ms,
        ttft_ms: res.wall_ttft_ms,
        answer_chars: res.answer_chars,
        started_at: started,
      });
    } catch (err) {
      warmups.push({ index: i + 1, status: "error", error: String(err.message || err), started_at: started });
    }
    clearWorkspaceHistory(workspaceId);
  }
  const okWarmups = warmups.filter((w) => w.status === "ok");
  if (okWarmups.length === 0) {
    throw new Error(`预热失败：所有预热请求均未成功（${JSON.stringify(warmups).slice(0, 500)}）`);
  }
  return warmups;
}

function writeJsonl(file, records, orderIds) {
  const order = new Map((orderIds || []).map((id, i) => [id, i]));
  const sorted = [...records].sort((a, b) => {
    const oa = order.has(a.question_id) ? order.get(a.question_id) : 1e9;
    const ob = order.has(b.question_id) ? order.get(b.question_id) : 1e9;
    return oa - ob;
  });
  const tmp = `${file}.tmp`;
  fs.writeFileSync(tmp, sorted.map((r) => JSON.stringify(r)).join("\n") + (sorted.length ? "\n" : ""), "utf8");
  fs.renameSync(tmp, file);
}

function buildQuestionForJudge(question) {
  return question;
}

function pickGoldEvidence(question, chunkMap, workspaceChunkIds = null) {
  return (question.gold_chunk_ids || [])
    .filter((id) => !workspaceChunkIds || workspaceChunkIds.has(id))
    .map((id) => chunkMap.get(id))
    .filter(Boolean)
    .map((c) => ({
      chunk_id: c.chunk_id,
      doc_title: c.doc_title,
      doc_version: null,
      chunk_text: c.chunk_text,
    }));
}

function pickRetrievedContext(record, chunkMap) {
  const ids = record.context_chunk_ids || record.retrieved_chunk_ids || [];
  return ids
    .map((id) => chunkMap.get(id))
    .filter(Boolean)
    .map((c) => ({
      chunk_id: c.chunk_id,
      doc_title: c.doc_title,
      doc_version: null,
      chunk_text: c.chunk_text,
    }));
}

function preflight({ args, spec, questions, integrity, env, datasetVersion, judgeEnabled, variantDef = null, targetInfo = null }) {
  const errors = [];
  const warnings = [];
  const maxTokens = Number(env.GENERIC_OPEN_AI_MAX_TOKENS || 0);
  if (!(maxTokens >= 8192)) errors.push(`GENERIC_OPEN_AI_MAX_TOKENS=${env.GENERIC_OPEN_AI_MAX_TOKENS} < 8192`);
  if (env.LLM_PROVIDER !== "generic-openai") warnings.push(`LLM_PROVIDER=${env.LLM_PROVIDER}（冻结基线应为 generic-openai）`);
  const generationModel = env.GENERIC_OPEN_AI_MODEL_PREF || null;
  if (generationModel !== "glm-5.3-flash") warnings.push(`生成模型=${generationModel}（冻结基线应为 glm-5.3-flash）`);
  if (judgeEnabled && args.judgeModel === generationModel) {
    errors.push(`judge 模型(${args.judgeModel}) 不能与被测生成模型(${generationModel})相同`);
  }
  if (!integrity.chunks_match) errors.push(`workspace chunks=${integrity.chunks} != 期望 ${integrity.expected_chunks}`);
  const effectiveConfig = targetInfo ? targetInfo.targetConfig : {
    topN: Number(integrity.config.topN),
    similarityThreshold: Number(integrity.config.similarityThreshold),
    vectorSearchMode: integrity.config.vectorSearchMode,
  };
  const requireBaselineConfig =
    args.variant === "baseline" || !variantDef || variantDef.require_baseline_retrieval_config !== false;
  if (requireBaselineConfig) {
    if (Number(effectiveConfig.topN) !== 4) errors.push(`${args.variant} topN=${effectiveConfig.topN} != 4`);
    if (Number(effectiveConfig.similarityThreshold) !== 0.25) errors.push(`${args.variant} similarityThreshold=${effectiveConfig.similarityThreshold} != 0.25`);
    if (effectiveConfig.vectorSearchMode !== "default") errors.push(`${args.variant} vectorSearchMode=${effectiveConfig.vectorSearchMode} != default`);
  }
  if (variantDef && variantDef.system_prompt.mode === "append_file") {
    if (!integrity.raw_prompt) errors.push(`variant ${args.variant} 需要 workspace openAiPrompt 非空以便追加`);
    if (!targetInfo || !targetInfo.promptChanged) errors.push(`variant ${args.variant} system prompt 未产生变化`);
  }
  if (variantDef && variantDef.server_env) {
    for (const [k, v] of Object.entries(variantDef.server_env)) {
      if (String(process.env[k] || "") !== String(v)) {
        errors.push(`variant ${args.variant} 需要运行环境 ${k}=${v}（harness 进程当前为 ${process.env[k] || "未设置"}；被测服务端也需以同一 env 启动）`);
      }
    }
  }
  if (variantDef && variantDef.system_prompt.mode === "unchanged" && targetInfo && targetInfo.promptChanged) {
    warnings.push(`variant ${args.variant} 声明不改 System Prompt，但目标 prompt hash 发生了变化`);
  }
  // 正式题库 gold 必须全部在 workspace；鲁棒性套件按设计移除部分文档，不做此校验
  let goldChecked = 0;
  const goldMissing = [];
  if (!spec.suite || !spec.suite.includes("robustness")) {
    for (const q of questions) {
      for (const cid of q.gold_chunk_ids || []) {
        goldChecked += 1;
        if (!integrity.known_vector_ids.has(cid)) goldMissing.push({ question_id: q.id, chunk_id: cid });
      }
    }
    if (goldMissing.length > 0) errors.push(`有 ${goldMissing.length} 个 gold chunk 不在 workspace 向量库中`);
  }
  return {
    ok: errors.length === 0,
    errors,
    warnings,
    checked_at: utcNow(),
    base_url: args.baseUrl,
    env: {
      LLM_PROVIDER: env.LLM_PROVIDER || null,
      GENERIC_OPEN_AI_MODEL_PREF: generationModel,
      GENERIC_OPEN_AI_MAX_TOKENS: env.GENERIC_OPEN_AI_MAX_TOKENS || null,
      GENERIC_OPEN_AI_BASE_PATH: env.GENERIC_OPEN_AI_BASE_PATH || null,
      EMBEDDING_MODEL_PREF: env.EMBEDDING_MODEL_PREF || null,
    },
    workspace: {
      workspace_id: integrity.workspace_id,
      workspace_slug: integrity.workspace_slug,
      chunks: integrity.chunks,
      expected_chunks: integrity.expected_chunks,
      chunks_match: integrity.chunks_match,
      config: effectiveConfig,
      original_config: integrity.config,
    },
    variant: variantDef && targetInfo ? variantInfoForRecord(variantDef, targetInfo) : null,
    dataset_version: datasetVersion.dataset_version,
    judge_model: judgeEnabled ? args.judgeModel : null,
    judge_model_differs_from_generation: judgeEnabled ? args.judgeModel !== generationModel : null,
    gold_chunks_checked: goldChecked,
    gold_chunks_missing: goldMissing.slice(0, 20),
    phoenix: { url: args.phoenixUrl, project: args.phoenixProject },
  };
}

function computeDeterministic({ question, res, trace, chunkMap, integrity }) {
  const sources = res.sources || [];
  const citations = sources.map((src, i) => ({
    chunk_id: src.id || src.chunk_id || null,
    doc_id: src.doc_id || null,
    title: src.title || null,
    score: typeof src.score === "number" ? src.score : null,
    rank: i + 1,
    text_preview: String(src.text || "").slice(0, 160),
  }));
  const sourceIds = citations.map((c) => c.chunk_id).filter(Boolean);
  const selectedAttr = firstSpanAttrs(trace, "retrieval.similarity_search")["retrieval.selected"];
  const traceSelected = extractIds(selectedAttr);
  const retrievedIds = traceSelected.length > 0 ? traceSelected : sourceIds;
  const candidateAttr = firstSpanAttrs(trace, "retrieval.vector_search")["retrieval.candidates"];
  const candidateIds = extractIds(candidateAttr);
  const rerankAttrs = firstSpanAttrs(trace, "retrieval.rerank");
  const searchLimit = Number(rerankAttrs["retrieval.search_limit"] ?? NaN);
  const finalChunkIdsAttr = firstSpanAttrs(trace, "context.assemble")["context.final_chunk_ids"];
  const finalChunkIdsRaw = extractIds(finalChunkIdsAttr);
  const contextChunkIds = finalChunkIdsRaw.length > 0 ? finalChunkIdsRaw : retrievedIds;
  const backfilled = parseArrayAttr(firstSpanAttrs(trace, "context.backfill")["context.backfilled"]);
  const goldIds = question.gold_chunk_ids || [];
  const topN = Number(integrity.config.topN || 4);
  const retrieval = E.retrievalMetrics({
    selectedIds: retrievedIds,
    candidateIds: candidateIds.length > 0 ? candidateIds : null,
    goldIds,
    k: topN,
    candidateK: Number.isFinite(searchLimit) && searchLimit > 0 ? searchLimit : candidateIds.length || null,
  });
  const contextHit = E.contextHitDetail({ finalChunkIds: contextChunkIds, goldChunkIds: goldIds });
  const backfill = E.backfillPollution({
    backfilled,
    goldChunkIds: goldIds,
  });
  const detCitation = E.deterministicCitationMetrics({
    citedIds: sourceIds,
    contextIds: contextChunkIds,
    goldChunkIds: goldIds,
  });
  const answerMetrics = {
    exact_match: question.expected_answer ? E.exactMatch(res.answer, question.expected_answer) : null,
    token_f1: question.expected_answer ? E.f1Score(res.answer, question.expected_answer) : null,
  };
  const refusal = E.refusalJudgment(
    {
      primary_task: question.primary_task,
      answerable: question.answerable,
      expected_behavior: question.expected_behavior || null,
    },
    res.answer
  );
  const performance = E.extractPerformance({
    trace,
    metrics: res.metrics || {},
    wallLatencyMs: res.latency_ms,
    wallTtftMs: res.wall_ttft_ms,
  });
  return {
    citations,
    retrieved_chunk_ids: retrievedIds,
    candidate_chunk_ids: candidateIds,
    context_chunk_ids: contextChunkIds,
    backfilled,
    retrieval_metrics: retrieval,
    context_hit: contextHit,
    backfill_pollution: backfill,
    deterministic_citation: detCitation,
    answer_metrics: answerMetrics,
    refusal,
    performance,
  };
}

async function runJudgePool({ args, records, questionsById, chunkMap, outDir, saveRuns, orderIds, workspaceChunkIds = null }) {
  const { evaluateSemantic, JudgeClient, semanticEvaluatorResults } = require("../evaluators/judge/semantic");
  const client = new JudgeClient({
    model: args.judgeModel,
    cacheDir: args.judgeCacheDir || path.join(outDir, "judge-cache"),
  });
  const pending = records.filter(
    (r) => r.status === "ok" && !r.semantic && r.judge_status !== "ok"
  ).slice(0, args.maxJudge != null ? args.maxJudge : undefined);
  if (pending.length === 0) return { client, processed: 0 };
  const judgeDir = path.join(outDir, "judge");
  fs.mkdirSync(judgeDir, { recursive: true });
  console.log(`[judge] model=${client.model} pending=${pending.length} concurrency=${args.judgeConcurrency}`);
  let cursor = 0;
  let done = 0;
  const workers = [];
  for (let w = 0; w < Math.max(1, args.judgeConcurrency); w += 1) {
    workers.push(
      (async () => {
        while (true) {
          const idx = cursor;
          cursor += 1;
          if (idx >= pending.length) break;
          const rec = pending[idx];
          const baseQ = questionsById.get(rec.question_id) || { id: rec.question_id, question: rec.question };
          const q =
            rec.gold_chunk_ids && rec.gold_chunk_ids_original
              ? { ...baseQ, gold_chunk_ids: rec.gold_chunk_ids }
              : baseQ;
          const started = Date.now();
          try {
            const judgeInput = {
              question: buildQuestionForJudge(q),
              goldEvidence: pickGoldEvidence(q, chunkMap, workspaceChunkIds),
              retrievedContext: pickRetrievedContext(rec, chunkMap),
              answer: rec.answer || "",
              citations: (rec.citations || []).map((c) => c.chunk_id).filter(Boolean),
              citationsOrigin: (rec.citations || []).length > 0 ? "auto_retrieval_sources" : "none",
              client,
              cacheEnabled: true,
            };
            const result = await evaluateSemantic(judgeInput);
            fs.writeFileSync(
              path.join(judgeDir, `${rec.question_id}.json`),
              JSON.stringify({ question_id: rec.question_id, ...result }, null, 2)
            );
            const detResults = semanticEvaluatorResults(result).map((r) => ({
              name: r.name,
              score: r.score,
              label: r.label,
              explanation: r.explanation,
            }));
            rec.judge_status = "ok";
            rec.judge_error = null;
            rec.semantic = {
              scores: result.scores,
              judge_verdict: result.judge_verdict,
              mechanical_verdict: result.mechanical_verdict,
              reason: result.reason,
              validation_ok: result.validation.ok,
              judge_version: result.judge_version,
              elapsed_ms: result.elapsed_ms,
              evaluation_results: detResults,
            };
            rec.semantic_detail_file = path.join("judge", `${rec.question_id}.json`);
            // 单题成功判定（方案 6.6 权重冻结）
            const unanswerable =
              q.answerable === false || q.primary_task === "T7" || q.expected_behavior === "refuse";
            if (unanswerable) {
              const refused = rec.refusal && rec.refusal.outcome === "correct_refusal";
              rec.success_rule = "refusal";
              rec.success = Boolean(refused && result.scores.correctness != null && result.scores.correctness >= 0.75);
              rec.success_score = result.scores.correctness;
            } else {
              const s = result.scores;
              const inputs = {
                correctness: s.correctness ?? 0,
                faithfulness: s.faithfulness ?? 0,
                citation_precision: s.citation_precision ?? 0,
                answer_relevance: s.answer_relevance ?? 0,
              };
              const ss = successScore(inputs);
              rec.success_rule = "weighted";
              rec.success_score = ss.success_score;
              rec.success = ss.success;
            }
          } catch (err) {
            rec.judge_status = "error";
            rec.judge_error = String(err.message || err).slice(0, 500);
            rec.semantic = null;
            rec.success = null;
            rec.success_score = null;
            console.error(`[judge] ${rec.question_id} ERROR: ${rec.judge_error}`);
          }
          done += 1;
          if (done % 5 === 0 || done === pending.length) {
            saveRuns();
            console.log(
              `[judge] ${done}/${pending.length} ${rec.question_id} status=${rec.judge_status} elapsed=${Date.now() - started}ms`
            );
          }
        }
      })()
    );
  }
  await Promise.all(workers);
  return { client, processed: pending.length };
}

function phoenixEvaluationPayloads(record) {
  const evaluations = [];
  const now = new Date().toISOString();
  const push = (name, annotatorKind, result) => {
    if (!result || (result.score == null && result.label == null)) return;
    evaluations.push({
      name,
      annotator_kind: annotatorKind,
      result,
      startedAt: now,
      endedAt: now,
    });
  };
  if (record.status !== "ok") {
    push("run_status", "CODE", { label: "error", score: 0, explanation: String(record.error || "error") });
    return evaluations;
  }
  push("run_status", "CODE", { label: "ok", score: 1, explanation: "请求正常完成（非 error）" });
  const rm = record.retrieval_metrics || {};
  if (rm.applicable) {
    for (const [name, score, label] of [
      ["retrieval_hit_at_k", rm.hit_at_k, rm.hit_at_k ? "hit" : "miss"],
      ["retrieval_recall_at_k", rm.recall_at_k, null],
      ["retrieval_precision_at_k", rm.precision_at_k, null],
      ["retrieval_mrr", rm.mrr, null],
      ["retrieval_ndcg_at_k", rm.ndcg_at_k, null],
      ["retrieval_map_at_k", rm.map_at_k, null],
      ["retrieval_candidate_recall_at_limit", rm.candidate_recall_at_limit, null],
      ["retrieval_empty_recall", rm.empty_recall ? 1 : 0, rm.empty_recall ? "empty" : "non_empty"],
    ]) {
      if (score == null) continue;
      push(name, "CODE", {
        score,
        label: label || (score >= 0.7 ? "good" : score >= 0.4 ? "partial" : "poor"),
        explanation: `k=${rm.k}; gold=${rm.gold_count}; selected=${rm.selected_count}`,
      });
    }
  }
  if (record.context_hit && record.context_hit.applicable) {
    push("context_hit", "CODE", {
      score: record.context_hit.hit,
      label: record.context_hit.hit ? "hit" : "miss",
      explanation: `最终上下文命中 gold chunk ${record.context_hit.hit_count}/${record.context_hit.gold_count}`,
    });
  }
  if (record.backfill_pollution && record.backfill_pollution.backfilled_count > 0) {
    push("backfill_pollution_rate", "CODE", {
      score: record.backfill_pollution.pollution_rate,
      label: record.backfill_pollution.pollution_rate > 0 ? "polluted" : "clean",
      explanation: `回填 ${record.backfill_pollution.backfilled_count} 条`,
    });
  }
  if (record.answer_metrics?.exact_match != null) {
    push("exact_match", "CODE", { score: record.answer_metrics.exact_match, label: record.answer_metrics.exact_match ? "exact" : "diff", explanation: "规范化字符串完全匹配" });
    push("token_f1", "CODE", { score: record.answer_metrics.token_f1, label: null, explanation: "规范化词元级 F1" });
  }
  if (record.deterministic_citation?.citation_in_context_rate != null) {
    push("citation_in_context_rate", "CODE", {
      score: record.deterministic_citation.citation_in_context_rate,
      label: null,
      explanation: `cited=${record.deterministic_citation.cited_count}`,
    });
  }
  if (record.deterministic_citation?.citation_gold_precision != null) {
    push("citation_gold_precision", "CODE", {
      score: record.deterministic_citation.citation_gold_precision,
      label: null,
      explanation: "引用 chunk 落在 gold 集合的比例",
    });
  }
  if (record.refusal) {
    push("refusal_detected", "CODE", {
      score: record.refusal.is_refusal ? 1 : 0,
      label: record.refusal.is_refusal ? "refusal" : "not_refusal",
      explanation: record.refusal.is_refusal
        ? `命中规则: ${(record.refusal.matched_patterns || []).join(" | ").slice(0, 200)}`
        : record.refusal.needs_judge_review
          ? "模糊拒答措辞，需 judge 复核"
          : "未命中拒答规则",
    });
    if (record.refusal.outcome !== "not_applicable") {
      push("refusal_correct", "CODE", {
        score: record.refusal.outcome === "correct_refusal" ? 1 : 0,
        label: record.refusal.outcome,
        explanation: `should_refuse=${record.refusal.should_refuse}`,
      });
    }
  }
  if (record.semantic) {
    for (const r of record.semantic.evaluation_results || []) {
      push(r.name, "LLM", { score: r.score, label: r.label, explanation: r.explanation });
    }
  }
  if (record.success != null) {
    push("success", "CODE", {
      score: record.success ? 1 : 0,
      label: record.success ? "success" : "fail",
      explanation: `rule=${record.success_rule}; success_score=${record.success_score}`,
    });
  }
  if (record.success_score != null) {
    push("success_score", "CODE", {
      score: record.success_score,
      label: record.success ? "success" : "fail",
      explanation: `weights=${JSON.stringify(SUCCESS_WEIGHTS)}`,
    });
  }
  return evaluations;
}

async function syncPhoenix({ args, spec, questions, records, version, outDir, config, datasetVersion, variantInfo = null }) {
  const dsInfo = await phoenix.ensureDataset({
    phoenixUrl: args.phoenixUrl,
    name: spec.phoenixDataset,
    questions,
    version: datasetVersion,
    allowUpload: Boolean(spec.uploadDataset),
  });
  const missingExamples = questions.filter((q) => !dsInfo.byQuestionId.has(String(q.id))).map((q) => q.id);
  if (missingExamples.length > 0) {
    throw new Error(`Phoenix Dataset ${spec.phoenixDataset} 缺少 ${missingExamples.length} 个 example，如 ${missingExamples.slice(0, 3).join(",")}`);
  }
  const experimentName =
    args.experimentName || `${args.variant}__${spec.phoenixDataset}__${args.runId}`;
  const expNameUnique = experimentName;
  const judgeVersion = records.find((r) => r.semantic?.judge_version)?.semantic.judge_version || null;
  const { experiment, created } = await phoenix.ensureExperiment({
    phoenixUrl: args.phoenixUrl,
    datasetId: dsInfo.dataset.id,
    name: expNameUnique,
    description: `阶段 04/05 评测：variant=${args.variant}${variantInfo ? `(${variantInfo.variant_version})` : ""}; suite=${spec.phoenixDataset}; dataset=${datasetVersion.dataset_version}; run=${args.runId}; corpus=${spec.corpusId}`,
    metadata: {
      run_id: args.runId,
      variant: args.variant,
      variant_definition: variantInfo,
      suite: args.suite,
      dataset_version: datasetVersion.dataset_version,
      corpus_id: spec.corpusId,
      evaluator_versions: E.VERSIONS,
      judge_version: judgeVersion,
      workspace_config: config,
      created_by_harness: "evals/harness/run.js",
    },
  });
  const existingRuns = await phoenix.listRuns(args.phoenixUrl, experiment.id);
  const runByExample = new Map();
  for (const r of existingRuns) {
    const key = r.dataset_example_id || r.dataset_example?.id || r.dataset_example?.node_id;
    if (key) runByExample.set(String(key), r);
  }
  const evalCounts = { created_runs: 0, created_evaluations: 0, failed_evaluations: 0 };
  for (const rec of records) {
    const ex = dsInfo.byQuestionId.get(String(rec.question_id));
    if (!ex) continue;
    const exampleGlobalId = ex.node_id || ex.global_id || ex.id;
    let run = runByExample.get(String(exampleGlobalId));
    if (!run) {
      const output =
        rec.status === "ok"
          ? {
              answer: rec.answer,
              sources: (rec.citations || []).map((c) => ({ chunk_id: c.chunk_id, doc_id: c.doc_id, score: c.score, rank: c.rank })),
              retrieved_chunk_ids: rec.retrieved_chunk_ids,
              context_chunk_ids: rec.context_chunk_ids,
              retrieval_metrics: rec.retrieval_metrics,
              refusal_outcome: rec.refusal?.outcome || null,
              performance: rec.performance,
              success: rec.success,
              success_score: rec.success_score,
            }
          : { error: rec.error, status: rec.status };
      const createdRun = await phoenix.createRun({
        phoenixUrl: args.phoenixUrl,
        experimentId: experiment.id,
        payload: {
          dataset_example_id: exampleGlobalId,
          output,
          repetition_number: 1,
          start_time: rec.started_at || rec.completed_at || utcNow(),
          end_time: rec.completed_at || utcNow(),
          trace_id: rec.trace_id || null,
          error: rec.status === "ok" ? null : String(rec.error || "error"),
        },
      });
      run = createdRun.data || createdRun;
      runByExample.set(String(exampleGlobalId), run);
      evalCounts.created_runs += 1;
    }
    rec.phoenix_experiment_id = experiment.id;
    rec.phoenix_run_id = run.id || run.run_id;
    const payloads = phoenixEvaluationPayloads(rec);
    for (const ev of payloads) {
      try {
        await phoenix.createOrUpdateEvaluation({
          phoenixUrl: args.phoenixUrl,
          runId: rec.phoenix_run_id,
          name: ev.name,
          annotatorKind: ev.annotator_kind,
          result: ev.result,
          traceId: rec.trace_id || null,
          startedAt: ev.startedAt,
          endedAt: ev.endedAt,
          metadata: { variant: args.variant, run_id: args.runId, question_id: rec.question_id },
        });
        evalCounts.created_evaluations += 1;
      } catch (err) {
        evalCounts.failed_evaluations += 1;
        console.error(`[phoenix] evaluation ${rec.question_id}/${ev.name} 失败: ${String(err.message || err).slice(0, 200)}`);
      }
    }
  }
  const uiUrls = [
    `${args.phoenixUrl}/datasets/${dsInfo.dataset.id}/experiments/${experiment.id}`,
    `${args.phoenixUrl}/experiments/${experiment.id}`,
    `${args.phoenixUrl}/datasets/${dsInfo.dataset.id}`,
  ];
  const syncInfo = {
    synced_at: utcNow(),
    phoenix_url: args.phoenixUrl,
    project: args.phoenixProject,
    dataset_name: spec.phoenixDataset,
    dataset_id: dsInfo.dataset.id,
    experiment_id: experiment.id,
    experiment_name: experiment.name || expNameUnique,
    experiment_created: created,
    run_count: records.length,
    sample_ids_synced: records.filter((r) => r.phoenix_run_id).length,
    ...evalCounts,
    ui_urls: uiUrls,
  };
  fs.writeFileSync(path.join(outDir, "phoenix-sync.json"), JSON.stringify(syncInfo, null, 2));
  return syncInfo;
}

function metricMeansForSnapshot(agg) {
  const metrics = {};
  for (const [k, v] of Object.entries(agg.metrics || {})) {
    metrics[k] = {
      mean: v.mean,
      ci95: v.ci95,
      n: v.n,
      small_sample: v.small_sample || false,
    };
  }
  return metrics;
}

function buildBaselineSnapshot({ args, spec, agg, records, version, preflightReport, git, hardware, phoenixSync, config }) {
  const judgeVersions = [...new Set(records.filter((r) => r.semantic?.judge_version).map((r) => JSON.stringify(r.semantic.judge_version)))].map((s) => JSON.parse(s));
  const snapshotId = args.baselineSnapshotId || `baseline-${new Date().toISOString().slice(0, 10).replace(/-/g, "")}`;
  return {
    snapshot_id: snapshotId,
    created_at: utcNow(),
    variant: args.variant,
    variant_definition: preflightReport.variant || null,
    suite: args.suite,
    dataset_name: spec.phoenixDataset,
    corpus_id: spec.corpusId,
    dataset_version: version.dataset_version,
    qset_version: version.qset_version,
    robustness_qset_version: version.robustness_qset_version,
    schema_version: version.schema_version,
    annotation_version: version.annotation_version,
    corpus_fingerprint: {
      files_total_sha256: version.corpus?.files_total_sha256 || version.corpus_robustness?.files_total_sha256 || null,
      source_sha256_collection: version.corpus?.source_sha256_collection || version.corpus_robustness?.source_sha256_collection || null,
      chunk_count: version.corpus?.chunk_count || version.corpus_robustness?.chunk_count || null,
    },
    config: {
      topN: config.topN,
      similarityThreshold: config.similarityThreshold,
      vectorSearchMode: config.vectorSearchMode,
      chunkSize: 500,
      chunkOverlap: 20,
      openAiHistory: config.openAiHistory,
      openAiTemp: config.openAiTemp,
    },
    embedding_model: version.embedding_model,
    reranker_model: version.reranker_model,
    llm_model: preflightReport.env.GENERIC_OPEN_AI_MODEL_PREF,
    generation_temperature: 1.0,
    judge_model: args.judge ? args.judgeModel : null,
    judge_version: judgeVersions[0] || null,
    evaluator_versions: E.VERSIONS,
    success_definition: SUCCESS_WEIGHTS,
    git,
    hardware,
    run_id: args.runId,
    phoenix: phoenixSync
      ? {
          project: args.phoenixProject,
          dataset_id: phoenixSync.dataset_id,
          experiment_id: phoenixSync.experiment_id,
          experiment_name: phoenixSync.experiment_name,
          ui_urls: phoenixSync.ui_urls,
        }
      : null,
    question_count: records.length,
    ok_count: agg.ok_count,
    error_count: agg.error_count,
    error_rate: agg.error_rate,
    metrics: metricMeansForSnapshot(agg),
    refusal: agg.refusal,
    performance: {
      latencies: agg.performance.latencies,
      tokens: agg.performance.tokens,
      cost: agg.performance.cost,
    },
    slices: agg.slices,
    failure_sample_count: buildFailureSamples(records).length,
  };
}

function fmt(v, digits = 4) {
  if (v == null) return "—";
  if (typeof v !== "number") return String(v);
  return Number(v.toFixed(digits)).toString();
}

function buildMarkdownReport({ args, spec, agg, records, failures, preflightReport, phoenixSync, snapshot, git, hardware }) {
  const lines = [];
  lines.push(`# 阶段 04/05 评测报告（${spec.phoenixDataset} / ${args.variant}）`);
  lines.push("");
  lines.push(`> 生成时间：${utcNow()} ｜ run_id：\`${args.runId}\` ｜ suite：\`${args.suite}\` ｜ variant：\`${args.variant}\``);
  lines.push(`> 语料：\`${spec.corpusId}\` ｜ 题集：\`${snapshot.dataset_version}\` / \`${snapshot.qset_version}\` ｜ commit：\`${git.commit || "unknown"}\``);
  if (preflightReport.variant) {
    const v = preflightReport.variant;
    lines.push(`> variant 版本：\`${v.variant_version}\` ｜ ${v.variant_description} ｜ System Prompt SHA-256：\`${v.final_prompt_sha256 || "unchanged"}\``);
  }
  lines.push("");
  lines.push("## 1. 运行概况");
  lines.push("");
  lines.push(`- 题量：${agg.total_questions}；成功（ok）：${agg.ok_count}；error：${agg.error_count}（error_rate=${fmt(agg.error_rate)}）`);
  lines.push(`- judge 错误：${agg.judge_error_count}（judge_error_rate=${fmt(agg.judge_error_rate)}）；error 与 wrong 分开统计，error 不进入质量指标分母`);
  lines.push(`- 生成模型：\`${preflightReport.env.GENERIC_OPEN_AI_MODEL_PREF}\`（temperature=1.0）；judge：\`${preflightReport.judge_model || "未启用"}\`（temperature=0）`);
  lines.push(`- 配置：topN=${snapshot.config.topN}、similarityThreshold=${snapshot.config.similarityThreshold}、vectorSearchMode=${snapshot.config.vectorSearchMode}、chunk=${snapshot.config.chunkSize}/${snapshot.config.chunkOverlap}`);
  if (phoenixSync) {
    lines.push(`- Phoenix Experiment：\`${phoenixSync.experiment_name}\`（experiment_id=\`${phoenixSync.experiment_id}\`，dataset_id=\`${phoenixSync.dataset_id}\`，runs=${phoenixSync.sample_ids_synced}，evaluations=${phoenixSync.created_evaluations}）`);
    lines.push(`- Phoenix UI：${phoenixSync.ui_urls[0]}`);
  }
  lines.push("");
  lines.push("## 2. 五层指标总览（均值 + 95% bootstrap CI）");
  lines.push("");
  lines.push("| 层 | 指标 | n | 均值 | 95% CI | 备注 |");
  lines.push("|---|---|---:|---:|---|---|");
  const rows = [
    ["L1 检索", "hit_at_k", "retrieval_hit_at_k"],
    ["L1 检索", "recall_at_k", "retrieval_recall_at_k"],
    ["L1 检索", "precision_at_k", "retrieval_precision_at_k"],
    ["L1 检索", "mrr", "retrieval_mrr"],
    ["L1 检索", "ndcg_at_k", "retrieval_ndcg_at_k"],
    ["L1 检索", "map_at_k", "retrieval_map_at_k"],
    ["L1 检索", "candidate_recall_at_limit", "retrieval_candidate_recall_at_limit"],
    ["L1 检索", "empty_recall_rate", "retrieval_empty_recall_rate"],
    ["L2 上下文", "context_hit", "context_hit"],
    ["L2 上下文", "context_precision (judge)", "context_precision"],
    ["L2 上下文", "context_recall (judge)", "context_recall"],
    ["L2 上下文", "backfill_pollution_rate", "backfill_pollution_rate"],
    ["L3 生成", "faithfulness (judge)", "faithfulness"],
    ["L3 生成", "answer_relevance (judge)", "answer_relevance"],
    ["L3 生成", "correctness (judge)", "correctness"],
    ["L3 生成", "key_fact_coverage", "key_fact_coverage"],
    ["L3 生成", "citation_precision (judge)", "citation_precision"],
    ["L3 生成", "citation_recall (judge)", "citation_recall"],
    ["L3 生成", "exact_match (辅助)", "exact_match"],
    ["L3 生成", "token_f1 (辅助)", "token_f1"],
    ["L5 端到端", "success_rate", "success_rate"],
    ["L5 端到端", "success_score", "success_score"],
  ];
  for (const [layer, label, key] of rows) {
    const m = agg.metrics[key] || { n: 0, mean: null, ci95: [null, null], note: null };
    lines.push(`| ${layer} | ${label} | ${m.n} | ${fmt(m.mean)} | [${fmt(m.ci95?.[0])}, ${fmt(m.ci95?.[1])}] | ${m.note || ""} |`);
  }
  lines.push("");
  lines.push("### 2.1 拒答三指标（必须同时报告）");
  lines.push("");
  lines.push(`- 应拒答题：${agg.refusal.counts.should_refuse} 题；正确拒答：${agg.refusal.counts.correct_refusal}；误答：${agg.refusal.counts.false_answer}`);
  lines.push(`- 可回答题：${agg.refusal.counts.answerable} 题；过度拒答：${agg.refusal.counts.over_refusal}`);
  lines.push(`- 拒答正确率：${fmt(agg.refusal.refusal_accuracy)} ｜ 误答率：${fmt(agg.refusal.false_answer_rate)} ｜ 过度拒答率：${fmt(agg.refusal.over_refusal_rate)}`);
  lines.push("");
  lines.push("### 2.2 L4 性能与成本");
  lines.push("");
  lines.push("| 指标 | n | mean | P50 | P95 | P99 |");
  lines.push("|---|---:|---:|---:|---:|---:|");
  for (const [k, v] of Object.entries(agg.performance.latencies)) {
    lines.push(`| ${k} | ${v.n} | ${fmt(v.mean, 1)} | ${fmt(v.p50, 1)} | ${fmt(v.p95, 1)} | ${fmt(v.p99, 1)} |`);
  }
  lines.push("");
  lines.push(`- Token：prompt_total=${agg.performance.tokens.prompt_total}，completion_total=${agg.performance.tokens.completion_total}，total=${agg.performance.tokens.total_tokens}；均值 ${fmt(agg.performance.tokens.mean_total_tokens, 1)} tokens/题`);
  lines.push(`- 金额成本：${agg.performance.cost.pricing_configured ? `均值 ${fmt(agg.performance.cost.mean_cost_per_query, 6)} / 题，总计 ${fmt(agg.performance.cost.total_cost, 6)}` : agg.performance.cost.note}`);
  lines.push("");
  lines.push("## 3. 切片视图（category × difficulty × chat_mode）");
  lines.push("");
  for (const [sliceKey, sliceName] of [
    ["by_task", "按题型（primary_task）"],
    ["by_domain", "按领域（domain）"],
    ["by_difficulty", "按难度"],
    ["by_chat_mode", "按 chat_mode"],
    ["by_format", "按格式"],
    ["by_scenario", "按鲁棒性场景"],
    ["by_task_difficulty_chat_mode", "按题型 × 难度 × chat_mode"],
  ]) {
    const slice = agg.slices[sliceKey];
    if (!slice) continue;
    lines.push(`### ${sliceName}`);
    lines.push("");
    lines.push("| 切片 | n | success_rate | correctness | faithfulness | recall@k | ndcg@k | 备注 |");
    lines.push("|---|---:|---:|---:|---:|---:|---:|---|");
    for (const [key, g] of Object.entries(slice.groups)) {
      const m = g.metrics;
      lines.push(
        `| ${key} | ${g.n} | ${fmt(m.success_rate?.mean)} | ${fmt(m.correctness?.mean)} | ${fmt(m.faithfulness?.mean)} | ${fmt(m.retrieval_recall_at_k?.mean)} | ${fmt(m.retrieval_ndcg_at_k?.mean)} | ${g.note || ""} |`
      );
    }
    lines.push("");
  }
  lines.push("## 4. 失败样例清单（如实呈现，不挑成功题）");
  lines.push("");
  lines.push(`共 ${failures.length} 题触发至少一项失败/异常标记（error、正确性低、忠实度低、拒答错误、检索未命中、judge fail 等）。完整字段见 \`failure-samples.json\`。`);
  lines.push("");
  lines.push("| 题号 | 题型/领域/难度 | 失败类型 | 期望答案（截断） | 实际回答（截断） | traceId |");
  lines.push("|---|---|---|---|---|---|");
  for (const f of failures) {
    const esc = (s) => String(s ?? "").replace(/\|/g, "\\|").replace(/\n/g, " ").slice(0, 120);
    lines.push(
      `| ${f.question_id} | ${f.primary_task}/${f.domain}/${f.difficulty} | ${f.failure_types.join(", ")} | ${esc(f.expected_answer)} | ${esc(f.actual_answer)} | ${f.trace_id || "—"} |`
    );
  }
  lines.push("");
  lines.push("## 5. 可复现性与追溯");
  lines.push("");
  lines.push(`- 硬件：${hardware.cpu_model} / ${hardware.cpu_count} 核 / ${hardware.total_memory_gb} GB / Node ${hardware.node} / ${hardware.platform} ${hardware.release}`);
  lines.push(`- 语料指纹：\`${snapshot.corpus_fingerprint.files_total_sha256}\``);
  lines.push(`- 评分器版本：\`${JSON.stringify(E.VERSIONS)}\``);
  lines.push(`- 基线快照：\`${args.snapshotOut || "（未写出）"}\``);
  lines.push(`- 每题 traceId 见 results.json / runs.jsonl / Phoenix Experiment。`);
  lines.push("");
  return lines.join("\n");
}

async function main() {
  const args = parseArgs(process.argv);
  const git = gitInfo();
  const hardware = hardwareInfo();
  args.runId = args.runId || `${args.variant}-${timestampCompact()}`;
  args.outDir = args.outDir || path.join(ROOT, "evals/artifacts/p4", args.runId);
  fs.mkdirSync(args.outDir, { recursive: true });
  fs.mkdirSync(path.join(args.outDir, "traces"), { recursive: true });
  const runsPath = path.join(args.outDir, "runs.jsonl");
  const env = envValues();
  const datasetVersion = loadDatasetVersion();
  const { spec: rawSpec, questions: allQuestions } = loadQuestions(args.suite);
  const spec = { ...rawSpec, suite: args.suite };
  if (args.workspaceSlug) spec.workspaceSlug = args.workspaceSlug;
  const chunkMap = loadChunkMap(spec);
  // 鲁棒性套件：separate overlay 语料仅部分 gold chunk 进入 workspace（missing/partial 场景被真实移除）
  const workspaceChunkIds =
    args.suite === "formal-v3-robustness"
      ? new Set(require("./lib/dataset").readJsonl(spec.chunksPath).map((r) => r.chunk_id))
      : null;
  const robustnessGoldMap =
    args.suite === "formal-v3-robustness" ? buildRobustnessGoldMap(spec) : null;
  const resolveGoldIds = (q) => {
    const original = q.gold_chunk_ids || [];
    if (!robustnessGoldMap) return original;
    return [...new Set(original.map((id) => robustnessGoldMap.get(id)).filter(Boolean))];
  };

  let questions = allQuestions;
  if (args.ids) {
    const wanted = new Set(args.ids.split(",").map((s) => s.trim()).filter(Boolean));
    questions = questions.filter((q) => wanted.has(q.id));
  }
  if (args.limit != null) questions = questions.slice(0, args.limit);
  const questionsById = new Map(allQuestions.map((q) => [q.id, q]));
  const orderIds = questions.map((q) => q.id);

  // 仅重算聚合/报告/快照（复用已完成的 runs.jsonl 与 Phoenix 绑定，不重新调用被测系统/judge）
  if (args.reaggregate) {
    if (!fs.existsSync(runsPath)) throw new Error(`--reaggregate 需要已有 ${runsPath}`);
    const all = new Map();
    for (const line of fs.readFileSync(runsPath, "utf8").split(/\r?\n/)) {
      if (!line.trim()) continue;
      const rec = JSON.parse(line);
      all.set(rec.question_id, rec);
    }
    const ordered = orderIds.map((id) => all.get(id)).filter(Boolean);
    const preCfg = (fs.existsSync(path.join(args.outDir, "preflight-report.json"))
      ? JSON.parse(fs.readFileSync(path.join(args.outDir, "preflight-report.json"), "utf8")).workspace?.config
      : null) || { topN: 4 };
    // 用 variant 生效 topN 重算检索指标（旧记录可能按 baseline topN 计算过 k）
    for (const rec of ordered) {
      if (rec.status !== "ok" || !rec.retrieval_metrics) continue;
      const k = Number(preCfg.topN || 4);
      const prevCandidateK = rec.retrieval_metrics.candidate_k || null;
      rec.retrieval_metrics = E.retrievalMetrics({
        selectedIds: rec.retrieved_chunk_ids || [],
        candidateIds: Array.isArray(rec.candidate_chunk_ids) && rec.candidate_chunk_ids.length ? rec.candidate_chunk_ids : null,
        goldIds: rec.gold_chunk_ids || [],
        k,
        candidateK: prevCandidateK,
      });
    }
    writeJsonl(runsPath, ordered, orderIds);
    const agg = aggregateRecords(ordered, { suite: args.suite });
    const failures = buildFailureSamples(ordered);
    const preflightPath = path.join(args.outDir, "preflight-report.json");
    const preflightReport = fs.existsSync(preflightPath) ? JSON.parse(fs.readFileSync(preflightPath, "utf8")) : {};
    const syncPath = path.join(args.outDir, "phoenix-sync.json");
    const phoenixSync = fs.existsSync(syncPath) ? JSON.parse(fs.readFileSync(syncPath, "utf8")) : null;
    const workspace = preflightReport.workspace || { config: {} };
    const snapshot = buildBaselineSnapshot({
      args,
      spec,
      agg,
      records: ordered,
      version: datasetVersion,
      preflightReport,
      git,
      hardware,
      phoenixSync,
      config: workspace.config || {},
    });
    fs.writeFileSync(path.join(args.outDir, "aggregate.json"), JSON.stringify(agg, null, 2));
    fs.writeFileSync(path.join(args.outDir, "failure-samples.json"), JSON.stringify(failures, null, 2));
    fs.writeFileSync(
      path.join(args.outDir, "results.json"),
      JSON.stringify({ run_id: args.runId, suite: args.suite, variant: args.variant, aggregate: agg, phoenix: phoenixSync, records: ordered.map((r) => ({ ...r, trace_summary: undefined })) }, null, 2)
    );
    if (args.snapshotOut) {
      const out = path.resolve(ROOT, args.snapshotOut);
      fs.mkdirSync(path.dirname(out), { recursive: true });
      fs.writeFileSync(out, JSON.stringify(snapshot, null, 2) + "\n");
    }
    const reportPath = args.reportOut ? path.resolve(ROOT, args.reportOut) : path.join(args.outDir, "report.md");
    fs.mkdirSync(path.dirname(reportPath), { recursive: true });
    fs.writeFileSync(reportPath, buildMarkdownReport({ args, spec, agg, records: ordered, failures, preflightReport, phoenixSync, snapshot, git, hardware }));
    console.log(`[reaggregate] records=${ordered.length} ok=${agg.ok_count} error=${agg.error_count}`);
    console.log(`Report: ${reportPath}`);
    if (args.snapshotOut) console.log(`Snapshot: ${path.resolve(ROOT, args.snapshotOut)}`);
    return;
  }

  const variantDef = loadVariant(args.variant);
  const serverOk = await ping(args.baseUrl);
  if (!serverOk) throw new Error(`AnythingLLM 服务不可用: ${args.baseUrl}/api/ping`);
  const integrity = workspaceIntegrity(spec.workspaceSlug, chunkMap.size > 0 ? spec.expectedChunks : spec.expectedChunks);
  const targetInfo = computeTarget({ variant: variantDef, integrity });
  const variantInfo = variantInfoForRecord(variantDef, targetInfo);
  const preflightReport = preflight({
    args,
    spec,
    questions,
    integrity,
    env,
    datasetVersion,
    judgeEnabled: args.judge,
    variantDef,
    targetInfo,
  });
  preflightReport.workspace.known_vector_ids = undefined;
  preflightReport.questions_in_run = questions.length;
  preflightReport.git = git;
  preflightReport.hardware = hardware;
  preflightReport.variant = variantInfo;
  fs.writeFileSync(path.join(args.outDir, "preflight-report.json"), JSON.stringify(preflightReport, null, 2));
  if (!preflightReport.ok) {
    console.error("[preflight] FAILED:", preflightReport.errors);
    console.error(`详见 ${path.join(args.outDir, "preflight-report.json")}`);
    process.exit(2);
  }
  console.log(
    `[preflight] OK questions=${questions.length} variant=${args.variant}(${variantDef.version}) workspace=${spec.workspaceSlug} chunks=${integrity.chunks} ` +
      `topN=${targetInfo.targetConfig.topN} threshold=${targetInfo.targetConfig.similarityThreshold} mode=${targetInfo.targetConfig.vectorSearchMode} ` +
      `prompt_sha256=${targetInfo.final_prompt_sha256 ? targetInfo.final_prompt_sha256.slice(0, 12) : "unchanged"} ` +
      `model=${env.GENERIC_OPEN_AI_MODEL_PREF} judge=${args.judge ? args.judgeModel : "off"}`
  );

  const startedAt = utcNow();
  let warmups = [];
  let rssAfterWarmupMb = null;
  let rssAfterRunMb = null;
  const records = new Map();
  const saveRuns = () => writeJsonl(runsPath, [...records.values()], orderIds);
  let variantApplied = null;
  let variantRestore = null;
  try {
    variantApplied = await applyVariant({
      baseUrl: args.baseUrl,
      slug: spec.workspaceSlug,
      integrity,
      variant: variantDef,
      targetInfo,
    });
    if (variantApplied.applied) {
      console.log(`[variant] applied ${args.variant}(${variantDef.version}) patch=${variantApplied.patch_keys.join(",")}`);
    }
    // 重新读取 workspace 配置，确认 variant 生效
    const appliedIntegrity = workspaceIntegrity(spec.workspaceSlug, spec.expectedChunks);
    if (variantDef.system_prompt.mode === "append_file" && appliedIntegrity.raw_prompt !== targetInfo.targetPrompt) {
      throw new Error("variant 应用后 workspace openAiPrompt 与目标不一致");
    }
    if (
      Number(appliedIntegrity.config.topN) !== Number(targetInfo.targetConfig.topN) ||
      Number(appliedIntegrity.config.similarityThreshold) !== Number(targetInfo.targetConfig.similarityThreshold) ||
      appliedIntegrity.config.vectorSearchMode !== targetInfo.targetConfig.vectorSearchMode
    ) {
      throw new Error("variant 应用后 workspace 检索配置与目标不一致");
    }

    warmups = await runWarmup({ args, spec, workspaceId: integrity.workspace_id, integrity });
    console.log(`[warmup] ${warmups.map((w) => `${w.status}:${w.latency_ms ?? "?"}ms`).join(", ")}`);
    rssAfterWarmupMb = getServerRssMb(args.baseUrl);
    if (rssAfterWarmupMb != null) console.log(`[rss] server_after_warmup_mb=${rssAfterWarmupMb}`);

    if (args.resume && fs.existsSync(runsPath)) {
      for (const line of fs.readFileSync(runsPath, "utf8").split(/\r?\n/)) {
        if (!line.trim()) continue;
        const rec = JSON.parse(line);
        records.set(rec.question_id, rec);
      }
      console.log(`[resume] loaded ${records.size} existing records`);
    }

    for (let i = 0; i < questions.length; i += 1) {
    const q = questions[i];
    const qid = q.id;
    if (args.resume && records.has(qid) && records.get(qid).status === "ok") {
      console.log(`[${i + 1}/${questions.length}] ${qid} skip RAG (resume)`);
      continue;
    }
    const chatMode = q.chat_mode || (q.primary_task === "T6" ? "chat" : "query");
    await setChatMode(args.baseUrl, spec.workspaceSlug, chatMode);
    clearWorkspaceHistory(integrity.workspace_id);
    let seeded = 0;
    if (Array.isArray(q.history) && q.history.length > 0) {
      seeded = seedHistory(integrity.workspace_id, q.history);
    }
    const headers = {
      "x-eval-run-id": args.runId,
      "x-eval-case-id": qid,
      "x-eval-variant": args.variant,
      "x-eval-corpus-id": spec.corpusId,
    };
    const attempts = [];
    let res = null;
    let firstAttemptStart = utcNow();
    for (let attempt = 1; attempt <= 2; attempt += 1) {
      const attemptStart = utcNow();
      if (attempt === 1) firstAttemptStart = attemptStart;
      const t0 = Date.now();
      try {
        const out = await streamChat({
          baseUrl: args.baseUrl,
          slug: spec.workspaceSlug,
          message: q.question,
          headers,
          timeoutMs: args.timeoutSeconds * 1000,
        });
        attempts.push({
          attempt,
          started_at: attemptStart,
          status: out.status,
          error: out.error,
          latency_ms: out.latency_ms,
        });
        res = out;
        if (out.status === "ok") break;
        await new Promise((r) => setTimeout(r, 1500));
      } catch (err) {
        attempts.push({
          attempt,
          started_at: attemptStart,
          status: "exception",
          error: String(err.message || err).slice(0, 300),
          latency_ms: Date.now() - t0,
        });
        await new Promise((r) => setTimeout(r, 1500));
      }
    }
    clearWorkspaceHistory(integrity.workspace_id);

    let trace = null;
    let traceInfo = null;
    if (res) {
      traceInfo = await phoenix.findRagTrace({
        phoenixUrl: args.phoenixUrl,
        project: args.phoenixProject,
        runId: args.runId,
        caseId: qid,
        notBeforeIso: firstAttemptStart,
        tries: Math.max(1, Math.ceil(args.traceWaitSeconds / 0.5)),
        intervalMs: 500,
      });
      if (traceInfo && traceInfo.trace_id) {
        trace = await phoenix.getTraceSpans({
          phoenixUrl: args.phoenixUrl,
          project: args.phoenixProject,
          traceId: traceInfo.trace_id,
        });
        fs.writeFileSync(path.join(args.outDir, "traces", `${qid}.json`), JSON.stringify(trace, null, 2));
      }
    }

    const status = res ? res.status : "error";
    const completedAt = utcNow();
    const baseRecord = {
      question_id: qid,
      id: qid,
      run_id: args.runId,
      variant: args.variant,
      variant_version: variantInfo.variant_version,
      variant_prompt_sha256: variantInfo.final_prompt_sha256,
      corpus_id: spec.corpusId,
      dataset_version: datasetVersion.dataset_version,
      primary_task: q.primary_task || null,
      secondary_tags: q.secondary_tags || [],
      domain: q.domain || null,
      sub_domain: q.sub_domain || null,
      difficulty: q.difficulty || null,
      format: q.format || null,
      chat_mode: chatMode,
      history_seeded_turns: seeded,
      question: q.question,
      expected_answer: q.expected_answer || null,
      answerable: q.answerable,
      must_cite: q.must_cite ?? null,
      scenario: q.scenario || null,
      expected_behavior: q.expected_behavior || null,
      gold_chunk_ids: q.gold_chunk_ids || [],
      gold_doc_ids: q.gold_doc_ids || [],
      status,
      error: res ? res.error : attempts.slice(-1)[0]?.error || "request failed",
      attempts,
      answer: res ? res.answer : null,
      answer_raw: res ? res.raw_text : null,
      think_chars: res ? res.think_chars : null,
      answer_chars: res ? res.answer_chars : null,
      metrics: res ? res.metrics : {},
      latency_ms: res ? res.latency_ms : null,
      wall_ttft_ms: res ? res.wall_ttft_ms : null,
      trace_id: traceInfo?.trace_id || null,
      trace_span_id: traceInfo?.span_id || null,
      trace_start_time: traceInfo?.start_time || null,
      trace_end_time: traceInfo?.end_time || null,
      trace_summary: compactTraceForRecord(trace),
      started_at: attempts[0]?.started_at || firstAttemptStart,
      completed_at: completedAt,
    };
    if (status === "ok" && res) {
      const resolvedGoldIds = resolveGoldIds(q);
      const qForEval = { ...q, gold_chunk_ids: resolvedGoldIds };
      const effectiveIntegrityForEval = {
        ...integrity,
        config: { ...integrity.config, ...preflightReport.workspace.config },
      };
      const det = computeDeterministic({ question: qForEval, res, trace, chunkMap, integrity: effectiveIntegrityForEval });
      baseRecord.gold_chunk_ids_original = q.gold_chunk_ids || [];
      baseRecord.gold_chunk_ids = resolvedGoldIds;
      Object.assign(baseRecord, det);
      baseRecord.retrieval_trace_available = Boolean(trace);
      baseRecord.judge_status = null;
      baseRecord.semantic = null;
      baseRecord.success = null;
      baseRecord.success_score = null;
    } else {
      baseRecord.judge_status = "skipped_error";
    }
    records.set(qid, baseRecord);
    saveRuns();
    console.log(
      `[${i + 1}/${questions.length}] ${qid} task=${q.primary_task} status=${status} latency=${baseRecord.latency_ms ?? "?"}ms ` +
        `trace=${baseRecord.trace_id || "none"} recall=${baseRecord.retrieval_metrics?.recall_at_k ?? "—"} ` +
        `ndcg=${baseRecord.retrieval_metrics?.ndcg_at_k ?? "—"} refusal=${baseRecord.refusal?.outcome || "—"}`
    );
    }
    rssAfterRunMb = getServerRssMb(args.baseUrl);
    if (rssAfterRunMb != null) console.log(`[rss] server_after_run_mb=${rssAfterRunMb}`);
  } finally {
    variantRestore = await restoreVariant({
      baseUrl: args.baseUrl,
      slug: spec.workspaceSlug,
      targetInfo,
      applied: variantApplied,
    });
    if (variantApplied && variantApplied.applied) {
      console.log(
        `[variant] restore ${args.variant} restored=${variantRestore.restored}${variantRestore.error ? ` error=${variantRestore.error}` : ""}`
      );
      if (!variantRestore.restored) {
        console.error(`[variant] WARNING: workspace ${spec.workspaceSlug} 未成功恢复原 prompt/配置，请手动检查`);
      }
    }
  }

  if (args.judge) {
    await runJudgePool({
      args,
      records: [...records.values()].filter((r) => orderIds.includes(r.question_id)),
      questionsById,
      chunkMap,
      outDir: args.outDir,
      saveRuns,
      orderIds,
      workspaceChunkIds,
    });
    saveRuns();
  }

  const orderedRecords = orderIds.map((id) => records.get(id)).filter(Boolean);
  const agg = aggregateRecords(orderedRecords, { suite: args.suite });
  const failures = buildFailureSamples(orderedRecords);
  const effectiveConfig = preflightReport.workspace.config;
  const phoenixSync = args.skipPhoenixSync
    ? null
    : await syncPhoenix({
        args,
        spec,
        questions,
        records: orderedRecords,
        version: datasetVersion,
        outDir: args.outDir,
        config: effectiveConfig,
        datasetVersion,
        variantInfo: preflightReport.variant,
      });
  saveRuns();
  const snapshot = buildBaselineSnapshot({
    args,
    spec,
    agg,
    records: orderedRecords,
    version: datasetVersion,
    preflightReport,
    git,
    hardware,
    phoenixSync,
    config: effectiveConfig,
  });

  const manifest = {
    run_id: args.runId,
    suite: args.suite,
    variant: args.variant,
    variant_definition: preflightReport.variant,
    variant_apply: variantApplied,
    variant_restore: variantRestore,
    started_at: startedAt,
    finished_at: utcNow(),
    base_url: args.baseUrl,
    phoenix_url: args.phoenixUrl,
    phoenix_project: args.phoenixProject,
    workspace: {
      slug: spec.workspaceSlug,
      id: integrity.workspace_id,
      chunks: integrity.chunks,
      config: effectiveConfig,
    },
    dataset_version: datasetVersion.dataset_version,
    qset_version: datasetVersion.qset_version,
    corpus_id: spec.corpusId,
    git,
    hardware,
    preflight: preflightReport,
    warmup: warmups,
    server_rss_mb: { after_warmup: rssAfterWarmupMb, after_run: rssAfterRunMb },
    judge: args.judge
      ? { model: args.judgeModel, concurrency: args.judgeConcurrency, version: E.promptVersionInfo?.() || null }
      : null,
    evaluator_versions: E.VERSIONS,
    question_ids: orderIds,
    phoenix_sync: phoenixSync,
    artifacts: {
      runs: "runs.jsonl",
      results: "results.json",
      aggregate: "aggregate.json",
      failure_samples: "failure-samples.json",
      preflight: "preflight-report.json",
      traces: "traces/",
      report_markdown: args.reportOut || "report.md",
      snapshot: args.snapshotOut || null,
    },
  };
  fs.writeFileSync(path.join(args.outDir, "aggregate.json"), JSON.stringify(agg, null, 2));
  fs.writeFileSync(path.join(args.outDir, "failure-samples.json"), JSON.stringify(failures, null, 2));
  fs.writeFileSync(
    path.join(args.outDir, "results.json"),
    JSON.stringify(
      {
        run_id: args.runId,
        suite: args.suite,
        variant: args.variant,
        manifest: { finished_at: manifest.finished_at, git, hardware, dataset_version: datasetVersion.dataset_version, corpus_id: spec.corpusId },
        aggregate: agg,
        phoenix: phoenixSync,
        records: orderedRecords.map((r) => ({ ...r, trace_summary: undefined })),
      },
      null,
      2
    )
  );
  fs.writeFileSync(path.join(args.outDir, "run-manifest.json"), JSON.stringify(manifest, null, 2));

  if (args.snapshotOut) {
    const out = path.resolve(ROOT, args.snapshotOut);
    fs.mkdirSync(path.dirname(out), { recursive: true });
    fs.writeFileSync(out, JSON.stringify(snapshot, null, 2) + "\n");
  }
  const reportPath = args.reportOut ? path.resolve(ROOT, args.reportOut) : path.join(args.outDir, "report.md");
  fs.mkdirSync(path.dirname(reportPath), { recursive: true });
  fs.writeFileSync(reportPath, buildMarkdownReport({ args, spec, agg, records: orderedRecords, failures, preflightReport, phoenixSync, snapshot, git, hardware }));

  console.log("\n=== 完成 ===");
  console.log(`records=${orderedRecords.length} ok=${agg.ok_count} error=${agg.error_count} judge_error=${agg.judge_error_count}`);
  console.log(`success_rate=${fmt(agg.metrics.success_rate.mean)} correctness=${fmt(agg.metrics.correctness.mean)} faithfulness=${fmt(agg.metrics.faithfulness.mean)}`);
  console.log(`recall@k=${fmt(agg.metrics.retrieval_recall_at_k.mean)} ndcg@k=${fmt(agg.metrics.retrieval_ndcg_at_k.mean)}`);
  if (phoenixSync) console.log(`Phoenix Experiment UI: ${phoenixSync.ui_urls[0]}`);
  console.log(`Report: ${reportPath}`);
  if (args.snapshotOut) console.log(`Snapshot: ${path.resolve(ROOT, args.snapshotOut)}`);
}

main().catch((err) => {
  console.error(err && err.stack ? err.stack : err);
  process.exit(1);
});
