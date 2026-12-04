> 所属：[AnythingLLM RAG 评测方案](../README.md) ｜ 上一章：[第 1 章 背景、目标与评测范围](01-background-goals-scope.md) ｜ 下一章：[第 3 章 评测数据集与题集设计](03-dataset-design.md)

---

## 第 2 章 被测系统架构与可评测点拆解

> 本章是全方案的"地基"：所有指标与实验都锚定在这一章拆解出的真实代码路径上。凡涉及行号均以当前仓库为准，面试被追问时可现场打开对应文件复核。

### 2.1 检索侧主链路（以流式聊天为例）

以 `server/utils/chats/stream.js` 的 `streamChatWithWorkspace` 为主干（非流式 `apiChatHandler.js`、OpenAI 兼容接口 `openaiCompatible.js` 为同构实现，指标通用）：

```
用户问题 message
  │
  ├─ grepCommand(message)                      // 命令拦截（/reset 等），stream.js:38
  ├─ grepAgents(...)                           // Agent 聊天分流，stream.js:55（命中则走独立 agent 链路）
  ├─ resolveLLMConnector(...)                  // 解析 LLM/embedding 连接器，stream.js:67
  │
  ├─ VectorDb.hasNamespace / namespaceCount   // 判断工作区是否有向量，stream.js:106-107
  │
  ├─ performSimilaritySearch({                 // ★ 检索核心，stream.js:194-209
  │     namespace: workspace.slug,
  │     input: updatedMessage,                 //   检索 query
  │     LLMConnector,                          //   用于 embedTextInput
  │     similarityThreshold: workspace.similarityThreshold,   // 默认 0.25
  │     topN: workspace.topN,                  //   默认 4
  │     filterIdentifiers: pinnedDocIdentifiers,               // 过滤置顶文档
  │     rerank: workspace.vectorSearchMode === "rerank"        // 是否开 rerank
  │  })
  │     │
  │     ├─ [LanceDB] connect() → namespaceExists()
  │     ├─ LLMConnector.embedTextInput(input)  // 查询向量化，lance/index.js:450
  │     └─ rerank ? rerankedSimilarityResponse() : similarityResponse()
  │
  ├─ fillSourceWindow({ nDocs: topN||4, searchResults, history, filterIdentifiers })  // ★ 回填，stream.js:224-230
  │
  ├─ contextTexts = [...pinned, ...parsedFiles, ...filledSources.contextTexts]        // stream.js:239
  ├─ sources      = [...pinned, ...parsedFiles, ...vectorSearchResults.sources]       // stream.js:240
  │
  ├─ chatPrompt(workspace, user, {prompt, rawHistory})       // 生成 system prompt，stream.js:292
  ├─ LLMConnector.compressMessages({systemPrompt, userPrompt, contextTexts, chatHistory, attachments})  // ★ 上下文组装，stream.js:298
  └─ streamGetChatCompletion / getChatCompletion → 回答 + sources（引用）              // stream.js:316-355
```

### 2.2 两条检索路径的内部差异（版本对比实验的基础）

**路径 A：普通相似度检索** `similarityResponse`（`lance/index.js:190-231`）

- 直接 `collection.vectorSearch(queryVector).distanceType("cosine").limit(topN)`，取 topN。
- 逐条用 `distanceToSimilarity(item._distance)` 转相似度，`< similarityThreshold` 的直接丢弃。
- 过滤被置顶文档命中的 chunk（`filterIdentifiers`）。
- 输出 `contextTexts / sourceDocuments / scores`。

**路径 B：rerank 检索** `rerankedSimilarityResponse`（`lance/index.js:99-177`）

- 候选集放大：`searchLimit = Math.min(50, Math.max(10, topN, Math.ceil(totalEmbeddings * 0.1)))`（`lance/index.js:130-133`）——拉到 10% 命名空间、至少 10、至多 50 条。
- 先用阈值与置顶过滤"预剪枝"（`lance/index.js:141-151`），保证低质候选不占用 reranker 的 topK 名额。
- 用本地 CrossEncoder `NativeEmbeddingReranker`（默认模型 `Xenova/ms-marco-MiniLM-L-6-v2`，见 `server/utils/EmbeddingRerankers/native/index.js`）对候选重排，取 `topK = topN`。
- 排序分数优先用 `rerank_score`，回退到向量相似度。
- 关键成本约束：`NativeEmbeddingReranker.maxBatchSize = 10`（native/index.js 注释说明 ONNX 内存不归还 OS，单批过大将长期占用 RSS）；模型注释实测"18 docs ≈ 1.6s（CPU）"。

**相似度换算公式** `distanceToSimilarity`（`lance/index.js:50-55`）

```js
distance = cosine distance ∈ [0, 2]  // 0 同向、1 正交、2 反向
if (distance === null) return 0
if (distance >= 1.0) return 0         // 正交及以下一律 0（不相关永不超过阈值）
if (distance < 0)  return 1 - |d|
return 1 - distance                   // 线性映射到 [0,1]
```

> **可评测点**：该公式把"正交/反向"统一压到 0，是有意的"不相关不越阈"保护。评测时需重点验证阈值（默认 0.25）在不同语料上的召回/噪声权衡，并可对比"若改为 min-max 归一化是否会更好"（属受控对照实验）。

### 2.3 上下文回填：`fillSourceWindow`（`helpers/chat/index.js:443-503`）

- 触发条件：本次检索命中的 `sources.length < nDocs`（默认 `topN || 4`）且历史非空。
- 从 `rawHistory`（最近对话，受 `openAiHistory` 默认 20 限制）**从新到旧**倒序遍历，解析每条历史回答的 `sources`。
- 过滤规则：排除当前置顶文档命中（`filterIdentifiers`）、必须带 `score`（排除当时来自置顶文档的无分引用）、必须有 `text`、且未在当前命中（`seenChunks` 去重）。
- 回填片段**只进 `contextTexts`（给 LLM 看），不进展示给用户的 `sources`（引用标记）**——这是为了"减少幻觉/减少'引用了无关文档'的观感投诉"（`stream.js:232-238` 注释）。
- **可评测点**：回填能提升多轮追问的连贯性（利好"追问型"题），但也可能引入"旧文档污染"（不利"新主题"题）。这正是评测要量化的：回填 ON/OFF 对**多轮追问准确率**与**新主题污染率**的双向影响。

### 2.4 上下文组装与生成

- `chatPrompt`（`server/utils/chats/index.js`）：生成 system prompt，注入工作区设定、引用指令、历史。
- `LLMConnector.compressMessages`：按 token 预算压缩历史、把 `contextTexts` 拼进上下文（含 `messageArrayCompressor` / `messageStringCompressor`，见 `helpers/chat/index.js`）。
- **可评测点**：上下文顺序（置顶 → 解析文件 → 检索）、token 预算、截断策略都会影响"模型是否用到了正确 chunk"，是生成侧失真的重要来源。

### 2.5 可评测点总览表

| 阶段 | 代码位置 | 可调/可对比变量 | 主要指标 |
|---|---|---|---|
| 切分 | `TextSplitter/index.js:193` | chunkSize=1000, chunkOverlap=20, chunkHeader | chunk 召回、上下文 token 成本 |
| 向量化 | `EmbeddingEngines/*` | embedding 引擎/模型/维度 | 检索质量、embedding 时延 |
| 检索（普通） | `lance/index.js:190` | topN, similarityThreshold | Recall@k, nDCG@k, MRR, Context Precision |
| 检索（rerank） | `lance/index.js:99` | 上述 + rerank 模型 + searchLimit | 同上 + rerank 时延/成本 |
| 回填 | `helpers/chat/index.js:443` | nDocs, 回填开关 | 多轮追问准确率、旧文档污染率 |
| 上下文组装 | `chats/index.js` / `compressMessages` | token 预算、顺序、截断 | 上下文命中率、TTFT、token 成本 |
| 生成 | LLMConnector | 模型、温度、模式（chat/query） | 忠实度、答案相关性、引用准确率、拒答正确率 |
| 端到端 | `stream.js` | 以上组合 | 任务成功率、P50/P95 时延、每次回答成本 |

> 后续章节将围绕这张表展开：第 3 章设计"喂给这张表的题"，第 4 章定义"这张表的指标"，第 5 章让"每个格子都能在 Phoenix 里被观测"，第 6 章定义"每个格子如何打分"，第 7 章做"改一个格子，其余不变"的受控实验。

