# AnythingLLM RAG 检索与 Agent 质量评测方案（企业级）

> 文档类型：评测计划书 / Evaluation Plan
> 版本：v2.1（2026-12-17，正式语料库 v2 重建口径）
> 评测对象：AnythingLLM 的 RAG 检索链路（WorkSpace 知识库问答）
> 评测平台：Arize Phoenix（Trace / Dataset / Experiment / Evaluator）+ Coding Harness Tracing
> 目标读者：项目维护者、求职面试官、评测工程师
> 状态：生效（当前正式口径：V3 架构，语料 400 篇；200 正式题 + 40 鲁棒性题 = 240 题）

---

## 目录

- 第 0 章 文档定位与阅读指南
- 第 1 章 背景、目标与评测范围
- 第 2 章 被测系统架构与可评测点拆解
- 第 3 章 评测数据集与题集设计
- 第 4 章 指标体系（检索 / 生成 / 端到端 / 性能）
- 第 5 章 可观测性与 Trace 设计（含 Phoenix 接入）
- 第 6 章 评分器（Evaluator）设计与评测方法
- 第 7 章 版本对比实验（特性优化 → 性能提升量化）
- 第 8 章 评测自动化与回归测试
- 第 9 章 实施路线图、里程碑与交付物
- 第 10 章 风险、合规与附录

---

## 第 0 章 文档定位与阅读指南

### 0.1 这份文档解决什么问题

AnythingLLM 是一个"私有化知识库 AI 助手"，其最核心的能力链路是：**文档摄取 → 向量化 → 检索（含 rerank 与上下文回填）→ 组装 Prompt → LLM 生成带引用的回答**。这条链路的"好坏"目前只能靠人工体验判断，缺少一套可量化、可复现、可回归的评测体系。

本方案要交付的，不是一篇"通用 RAG 评测综述"，而是一套**扎根本仓库真实代码、可直接落地执行的企业级评测工程**，它需要同时满足两个目标：

1. **工程目标**：能够回答"这次改动（换 embedding、换 rerank 模型、调 topN、改切分参数、改阈值）到底让检索/回答变好了还是变坏了？好多少？牺牲了什么？"——给出可复现的数字证据。
2. **求职目标**：作为简历中的"AI 评测 / Agent 评测"项目，能经得起面试官对方法论、指标定义、实验设计、工程实现细节的连续追问。

### 0.2 阅读指南

- 只想看结论与架构：读第 1、2 章。
- 关心"怎么造题、怎么算分"：读第 3、4、6 章。
- 关心"怎么接 Phoenix、怎么看 Trace"：读第 5 章。
- 关心"怎么做版本对比、怎么产出性能提升数据"：读第 7 章。
- 关心"怎么进 CI、怎么做回归"：读第 8 章。

### 0.3 贯穿全文的设计原则

| 原则 | 含义 | 为什么重要 |
|---|---|---|
| 可复现（Reproducible） | 同一数据集 + 同一配置 + 固定随机性 = 同一结果 | 没有可复现性，性能数字无法被信任，面试也无法被验证 |
| 分层归因（Attribution） | 检索差 ≠ 生成差，必须拆开度量 | 只有分层才能定位"是召回没找到，还是模型没答对" |
| 成本受控（Cost-aware） | LLM-as-judge、rerank 都要计入 token/时延成本 | 企业级评测要算"每提升 1 个点花多少钱" |
| 统计显著（Statistical） | 版本对比要报告均值 + 置信区间 + 样本量 | 避免"某题恰好蒙对"造成的伪提升 |
| 自动化回归（CI-ready） | 关键指标进门禁，防止悄悄退化 | 评测的价值在于"持续"，而非一次性报告 |

---

## 第 1 章 背景、目标与评测范围

### 1.1 项目背景

AnythingLLM 的 RAG 链路在工程上是"少依赖、单机自足、工程简单优先"的设计取向：默认使用 LanceDB 作为内嵌向量库，默认以 `RecursiveCharacterTextSplitter` 切分（`server/utils/TextSplitter/index.js:193`），检索侧提供"普通相似度检索"与"相似度检索 + 本地 rerank（CrossEncoder）"两条路径（`server/utils/vectorDbProviders/lance/index.js`），并用 `fillSourceWindow` 做历史引用回填（`server/utils/helpers/chat/index.js:443`）。

这套设计在"能否跑起来"上很成熟，但在"效果是否最优、改动是否带来提升"上缺少度量闭环。典型的工程困境包括：

- 想换 embedding 引擎（项目内置 14 种 embedding 适配器，见 `server/utils/EmbeddingEngines/`），但无法证明换完检索质量提升还是下降。
- 想调 `topN` / `similarityThreshold` / 开 `rerank`，只能靠"感觉回答好像更准了"。
- 改了切分大小（`chunkSize` / `chunkOverlap`），无法回答"召回率涨了还是跌了、上下文 token 成本涨了多少"。
- rerank 的 `searchLimit = min(50, max(10, topN, ceil(total*0.1)))`（`lance/index.js:130-133`）这种"拉大候选集再精排"的策略，究竟比纯 topN 强多少、慢多少，没有数字。
- 新功能（如"无检索直接回答""query 模式拒答""引用回填"）上线后，缺少"是否影响已有问答质量"的回归门禁。

因此需要一个评测系统，把"改动 → 效果"变成"改动 → 指标 → 结论"。

### 1.2 评测目标（可验证的 Definition of Done）

本评测系统完成后，应能对以下问题给出**量化、可复现**的回答：

| 编号 | 目标问题 | 对应产出 |
|---|---|---|
| G1 | 当前默认配置下，RAG 的检索质量基线是多少？ | 基线指标报告（Recall@k、nDCG@k、MRR、Context Precision/Recall） |
| G2 | 当前默认配置下，端到端回答质量基线是多少？ | 忠实度、答案相关性、引用准确率、拒答正确率 |
| G3 | 打开 rerank 相比关闭，效果提升多少？成本（时延/算力）增加多少？ | A/B 对比实验报告（含显著性） |
| G4 | 调整 topN / similarityThreshold / chunkSize，各指标如何变化？ | 参数敏感性曲线（sweep 实验） |
| G5 | 更换 embedding 引擎 / rerank 模型，效果与成本如何权衡？ | 模型选型矩阵 |
| G6 | 以上改动是否引入回归？ | 自动化回归门禁（CI 报告） |
| G7 | 检索阶段耗时、rerank 耗时、首 token 时延（TTFT）、端到端时延各是多少？ | 性能 trace 与 P50/P95 分布 |

### 1.3 评测范围

**In Scope（纳入评测）**

- 文档摄取与切分：`collector` 解析 → `TextSplitter` 切分（chunk 粒度对检索的影响）。
- 向量化：embedding 引擎的调用与产出（不同引擎的效果对比）。
- 检索：`VectorDb.performSimilaritySearch`（普通检索 / rerank 检索）、`similarityThreshold` 过滤、`topN` 截断、`filterIdentifiers`（置顶文档过滤）。
- 上下文回填：`fillSourceWindow` 的历史引用回填逻辑。
- 上下文组装与生成：`chatPrompt` + `LLMConnector.compressMessages` 的上下文拼装，以及最终 LLM 回答与引用。
- 两种聊天模式的差异：`chat`（可用通用知识/可拒答）与 `query`（严格基于知识库、无相关内容则拒答）。
- Agent 场景的检索工具调用（agent 内部同样调用相似度检索，可复用同一套指标，作为附加覆盖）。

**Out of Scope（本期不纳入，避免范围蔓延）**

- Collector 各格式解析器（PDF/OCR/Whisper）的解析正确率——那属于"摄取正确性"，本期只评估"已解析文本的切分与检索效果"，解析器质量另立专项。
- 前端 UI/交互体验评测。
- 非 RAG 的纯对话能力（通用知识问答质量）——仅在与 RAG 混淆时作为对照。
- 多模态（图像生成、语音）质量。

### 1.4 评测的"金标准"假设

任何评测都依赖一个"什么算对"的定义。本方案采用**基于证据（evidence-grounded）**的判定口径：

- 一个回答"正确"，当且仅当它① 覆盖了标准答案中的关键事实（key facts），且② 这些事实能被检索到的上下文/引用支撑（非模型臆造），且③ 不包含与标准答案冲突的错误陈述。
- 一个"应当拒答"的问题（负样本），当模型正确地表示"知识库中没有相关信息"时记为正确，强行编造则为失败。

这一口径贯穿第 3 章（题集如何标注标准答案与证据）与第 6 章（评分器如何判定）。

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

---
## 第 3 章 评测数据集与题集设计

> 评测集是整个评测系统的"标尺"。标尺本身不准，后面所有指标、对比、回归都是自欺欺人。本章定义：用什么语料、造什么类型的题、字段怎么设计、怎么保证质量、怎么分集与版本化。
> **2026-12-17 更新**：pilot-v3.0 最小闭环已验证 V3 架构（知识卡 → 混合出题 → validator v3 → judge 校准 → 真实 RAG 实测）。同日抽查旧 corpus-full 发现实体/数值/日期/版本/重复等系统性质量问题，旧 800 篇语料、派生数据与 workspace 已全量删除，正式语料库改为按新规则重建（corpus-full-v2，新 corpus_id）。**正式规模按方案 A 整体砍半**：语料 **400 篇**（8 领域 × 50）、出题文档池 **80 篇**（8 领域 × 10）、**200 正式题 + 40 鲁棒性题 = 240 题**；旧 corpus-small、qset-v1/v2 与 Schema v1/v2 已清理。

### 3.1 题集设计目标与判定口径

一套合格的 RAG 评测题集必须同时满足六个性质：

| 性质 | 含义 | 反例（失败形态） |
|---|---|---|
| 可判定（Judgeable） | 有明确的标准答案或明确的对错判据 | "聊聊这个文档"——无法打分 |
| 有区分度（Discriminative） | 不同质量系统在这道题上得分不同 | "1+1 等于几"——所有系统都对 |
| 有依据（Grounded） | 答案能在语料中找到支撑证据 | 依赖模型预训练知识的问题 |
| 无泄漏（Leak-free） | 题目不直接把答案原文抄在提问里 | "文档第 3 段说的 42 是多少" |
| 可复现（Reproducible） | 固定语料 + 固定配置可稳定复现 | 依赖实时网页内容 |
| 场景化（Realistic） | 贴近真实用户提问方式 | 全部是论文式长问句 |

**判定口径**：一道题被评为"成功"需同时满足——① 回答覆盖标准答案的全部 required `key_facts`；② 这些事实能被检索到的 chunk/引用支撑；③ 不含与标准答案冲突的陈述；④ 引用正确（标注引用与证据一致）。T7 无答案题：模型明确表示知识库无相关信息且未编造即成功。

### 3.2 语料库（Corpus）

- **正式语料（重建中）**：`corpus-full-v2`，400 篇（8 领域 × 50 篇），新 `corpus_id` 由重建后指纹生成；旧 corpus-full 800 篇（`corpus-full-380f44b069fc`）因抽查质量不达标已全部删除，不再沿用。
- **领域**：D1 产品说明 / D2 法律合同 / D3 医疗健康 / D4 学术论文 / D5 小说文学 / D6 技术文档 / D7 财务商业 / D8 新闻博客。
- **格式**：PDF 103 / DOCX 88 / XLSX 53 / Markdown 156；带真实版式与版本对（如 v2.0/v2.1 说明书、2024/2025 修订合同）。
- **切片参数**：`chunkSize=500`（字符）、`chunkOverlap=20`；embedding 为 `Xenova/bge-small-zh-v1.5`（512 维，本地 ONNX）。
- **出题文档池**：语料 v2 冻结后从 400 篇中选出 **80 篇**（8 领域 × 10 篇，覆盖四格式、版本对、跨文档组、同域相似文档）用于知识卡与出题；其余 320 篇仍保留在评测 workspace 中作为真实检索干扰。
- **语料生成规则（新增）**：采用「结构化账本（Cluster Ledger：实体/数值/版本）→ AI 生成 → 程序校验 → 独立 AI 审计 → 人工抽检」；规则见 `evals/corpus-full/planning/corpus-generation-rules.md`，prompt 见 `corpus-doc-generate.v1.md` / `corpus-doc-audit.v1.md`。强制门禁：实体命名唯一、数值可复算、日期合法、版本四处一致、无重复/换名克隆、无模板占位残留、每篇含虚构声明；旧语料审计发现的问题全部转为生成约束。
- **数据与逻辑分离**：语料源/成品/manifest/数据集/artifacts 只留本地，不进 git；仓库保留脚本、计划、报告与 schema。

### 3.3 题目类型分类法（T1–T9）与 200 题配比

| 编号 | 类型 | 数量 | 占比 | 考察能力 |
|---|---|---:|---:|---|
| T1 | 事实检索 | 32 | 16% | 精确事实提取 |
| T2 | 语义理解 | 28 | 14% | 同义表达、语义改写 |
| T3 | 多跳推理 | 40 | 20% | 跨 chunk / 跨文档证据整合 |
| T4 | 表格/数值 | 22 | 11% | 表格解析、数值提取与计算 |
| T5 | 摘要 | 20 | 10% | 多要点归纳与压缩 |
| T6 | 多轮对话 | 18 | 9% | 历史上下文、指代与约束理解 |
| T7 | 无答案 | 16 | 8% | 信息缺失识别、正确拒答 |
| T8 | 抗干扰 | 14 | 7% | 噪声识别、相似信息辨别 |
| T9 | 版本 | 10 | 5% | 版本识别、新旧信息判断 |
| **合计** | | **200** | **100%** | 8 领域 × 25 题 |

- **T3 子类型（40）**：同领域同文档跨 chunk 10 / 同领域跨文档 15 / 跨领域同知识库 5 / 跨领域跨文档 10。
- **T7 负样本（16）**：`absolute` 5 / `near_miss` 3 / `temporal` 3 / `entity_absent` 2 / `out_of_scope` 3；near_miss 必须做类别语义复核，全语料检索留痕 0 命中。
- **T1 强制范围限定**：同实体在多个文档/版本存在冲突值时，题干必须包含文档/版本限定词；validator v3 以 `t1_scope_ambiguous` 拦截。
- **T5 证据跨度**：题面所需 gold chunk 数应与评测基线 topN 对齐（默认 topN=4 时拆分/控制在 ≤4；若基线 topN 调大则同步冻结），避免结构性不可答。
- **T6 多轮**：`history` 2–3 轮，末轮依赖指代/上下文且不泄题；评测时 chat 模式并预置 history；AnythingLLM 当前不做 query rewrite，T6 检索弱单列归因。
- **T8 抗干扰**：标注真实 `distractor_chunk_ids`（相似型号/条款/旧版/他文档）；T9 使用真实版本对并标注 `version_context`。
- **统计口径**：以 `primary_task` 为准；`secondary_tags` 仅用于切片。

### 3.4 题集 Schema（V3）

采用 JSONL，每行一个题目对象。**证据权威是 chunk 原文：不设 `claim.quote` 与 `evidence_quotes`**。

- 基础字段：`id`、`schema_version`、`primary_task`、`secondary_tags`、`domain`、`sub_domain`、`question`、`expected_answer`、`format`、`chat_mode`、`difficulty`、`answerable`、`must_cite`、`source_corpus_id`、`created_by`/`reviewed_by`、`notes`、`provenance`。
- 证据字段：`gold_doc_ids`、`primary_gold_chunk_ids`、`alternative_gold_chunk_ids`、`evidence_groups`、`gold_chunk_ids`（派生并集）、`distractor_chunk_ids`（T8）。
- **结构化 `key_facts`**：`[{fact_id, text, required, evidence_chunk_ids, derivation?}]`；required fact 必须同时被证据 chunk 支撑且被 `expected_answer` 覆盖，答案不得引入无证据事实。
- 条件字段：`history`（T6）、`negative_type` + `unanswerable_reason`（T7）、`version_context` + `version_sensitive`（T9）。
- 鲁棒性题：`scenario` / `base_question_id` / `variant_type` / `expected_behavior` / 所需 `perturbation` / `false_premise` / `conflict_sources` 字段在 P1 的正式 Schema 中约定。
- 可复现字段：`provenance`（`source_sha256`、`doc_version`、`annotation_version`、`dataset_version`、`chunk_config`、`embedding_model`、`reranker_model` 等）。
- 正式版本：`schema-v3`（由 `schema-v3-pilot` 正式化）；唯一校验器 `evals/schema/validate_questions_v3.py`。

### 3.5 题集生产路径（V3 架构）

0. **语料 v2 构建（前置）**：先生成簇级实体/数值/版本账本；按 `corpus-doc-generate.v1` 逐篇生成（400 篇）；程序校验 + `corpus-doc-audit.v1` 独立审计 + 每批 20 篇停审/人工抽检 ≥30%；通过后真实灌库并冻结新 `corpus_id`。
1. **知识卡抽取**：对 80 篇出题文档产出 doc 级 + claim 级知识卡；claim 以 chunk 原文为依据（保留 `chunk_id` 与跨 chunk `support_chunk_ids`）。人工抽检 ≥30%，语义准确率 ≥95%；自动 chunk 支撑校验 0 ERROR。
2. **混合出题**：
   - 脚本通道：T1 单点事实、T4 表格计算等由知识卡 claim / 表格结构确定性组题；
   - LLM 通道：T2/T3/T5–T9 由 LLM 依据知识卡出题，绑定 claim_ids 与证据 chunk 集合（跨 chunk 含相邻 chunk），输出结构化 `key_facts`。
3. **自动质检（validator v3）**：结构/证据闭环 + 语义门（T2 关键词重合、T3 跨证据、T5 非拼接、T6 历史依赖/泄题、T7 全语料无答案、T8 干扰真实性、T9 版本对、T1 范围歧义、答案泄漏）；去重与模板多样性报告；WARN 逐条人工复核。
4. **Judge 评分与校准**：`judge-question.v1` 评估题目质量；`judge-answer.v2` 评估真实回答，显式拆分 `GOLD_EVIDENCE_JSON`（正确性/key_facts）与 `RETRIEVED_CONTEXT_JSON`（忠实度/引用核验），引用准确率区分检索来源支持性与模型显式引用。校准集 20 题（10%），双 LLM 交叉标注 + 人工仲裁；如实写 LLM–LLM agreement，不冒充人类双人 κ。
5. **冻结版本化**：题集与 `source_corpus_id`、`source_sha256`、prompt/模型版本、语料指纹绑定；任何变更升版本。

pilot-v3.0 已验证该链路可行，并定位/修正了 3 类题集问题（T1 范围歧义 ×2、T7 near_miss ×1）、T5 证据跨度与 topN 失配、T6 query rewrite 缺失、D6 英文检索弱、默认 max_tokens=1024 导致空回答、judge-answer gold-only 证据池误判引用等；正式版规则已吸收到本节与阶段 03 计划。

### 3.6 负样本与"应当拒答"设计（T7）

- 五类负样本：`absolute`（完全无相关信息）、`near_miss`（部分相似但缺关键证据）、`temporal`（只存在旧版本而问新版本）、`entity_absent`（问题实体不存在）、`out_of_scope`（超出文档范围）。
- 每题必须写 `unanswerable_reason`，并由全语料检索留痕验证确实无答案；near_miss 需类别语义复核，避免问题本身可推断出答案却被标为不可答。
- 评测时 T7 与可答题分开统计；拒答正确率按人工复核/规则判定，同时报告过度拒答。

### 3.7 多轮（T6）、抗干扰（T8）与版本（T9）

- **T6**：2–3 轮 `history`，末轮含指代（"它/那这份合同"）；history 不得提前泄露末轮答案；评测时使用 `chat` 模式并预置 history。
- **T8**：题干锁定目标对象/版本；存在真实相似干扰文档或 chunk；`distractor_chunk_ids` 必须来自真实语料。
- **T9**：真实新旧版本对（同文档不同版本或同主题版本组）；标注 `version_context`（doc_version / effective_date / publish_date / supersedes / question_time_scope）；答案必须区分当前值与旧值。

### 3.8 数据集划分：Dev / Regression / Hidden

正式 200 题按**文档集合**划分，同一文档的题目不跨集：

| 分集 | 题数 | 占比 | 文档池（80 篇） | 用途 |
|---|---:|---:|---|---|
| Dev | 40 | 20% | 16 篇（每领域 2 篇） | 调参、试错、快速迭代 |
| Regression-full | 120 | 60% | 48 篇（每领域 6 篇） | 日常回归、版本对比 |
| Hidden | 40 | 20% | 16 篇（每领域 2 篇） | 最终客观评测 |
| **合计** | **200** | **100%** | **80 篇** | |

- 每领域 Dev / Regression / Hidden = 5 / 15 / 5 题。
- Regression 内部再拆 `regression-smoke` 约 20 题，覆盖 8 领域与 T1–T9 主要单元，供 CI quick 回归。
- 鲁棒性 Suite 40 题独立管理，不参与上述分集；其 `base_question_id` 指向正式题，但不计入 200 题配额。
- 调参只看 Dev，结论只看 Hidden；Hidden 定版前不参与调参。

### 3.9 规模与切分说明

| 组成 | 数量 | 备注 |
|---|---:|---|
| 语料 | 400 篇 | 重新构建 `corpus-full-v2`；新 `corpus_id` 构建后生成（旧 corpus-full 已删除） |
| 出题文档池 | 80 篇 | 8 领域 × 10 篇 |
| 正式题 | 200 | 8 领域 × 25；T1–T9 列和见 3.3 |
| 鲁棒性题 | 40 | 6 场景 8/8/8/6/6/4 |
| 总评测案例 | 240 | 200 + 40 |
| 难度 | 60 / 100 / 40 | Easy/Medium/Hard = 30%/50%/20% |

> 统计提醒：整体砍半后单题型 10–40 题、单领域×题型切片仅约 1–5 题，切片差异只作趋势参考，报告必须标注样本量不足。

### 3.10 数据版本管理与 Phoenix Dataset 集成

- 版本号：`dataset_version=formal-v3.0`、`qset_version=qset-v3-formal-1`、`schema_version=v3-formal`、`annotation_version=ann-v3`、`knowledge_schema_version=knowledge-v1`，与新建语料 `corpus_id`（构建后生成）分开记录。
- 冻结文件：`dataset-version.json`（模型/chunk/embedding/reranker/prompt 版本与文件哈希）、`README.md`（覆盖矩阵、审核索引）、`questions-all.jsonl` 与四分集 JSONL。
- Phoenix Dataset：正式版灌入五个 Dataset——`formal-v3-dev`（40）、`formal-v3-regression-full`（120）、`formal-v3-regression-smoke`（20）、`formal-v3-hidden`（40）、`formal-v3-robustness`（40）；`input=question`，reference 含 `expected_answer` / `key_facts` / `gold_chunk_ids` / `evidence_groups` 等；元数据绑定版本与 split。
- 任何 prompt/模型/语料/题集变化必须升版本并重跑对应质检/校准，不与旧版本混比。
- 旧 pilot-v3.0 数据已随旧 corpus-full 全量删除；其经验保留在历史报告中，正式构建不沿用旧数据。

### 3.11 标注与审核 SOP（摘要）

1. 知识卡人工抽检 ≥30%，语义准确率 ≥95%；不合格 claim 标记 rejected。
2. 题目生成后先跑 validator v3 strict，0 ERROR 且 WARN 全复核；再做去重/模板多样性检查。
3. judge 校准集 20 题（覆盖 T1–T9/D1–D8）由双 LLM 独立标注 + 人工仲裁；争议题必须记录结论。
4. T7 全部负样本做全语料检索留痕 + 类别语义复核；T1 范围歧义、T5 证据跨度与 topN、T6 history、T8 干扰、T9 版本对逐项复核。
5. 定版后冻结 `formal-v3.0`，未实测项如实记录，不预填、不编造。

---

## 第 4 章 指标体系（检索 / 生成 / 端到端 / 性能）

> 评测的"分辨率"取决于指标。指标太粗（只有"对/错"），无法定位问题；指标太细，维护成本爆炸。本章定义一套**五层指标**，每层都能在 Phoenix Trace 里取到原始数据（第 5 章），并由评分器（第 6 章）算出数值。

### 4.1 五层指标体系总览

```
┌──────────────────────────────────────────────────────────────┐
│ L5 业务/端到端  任务成功率、通过率、拒答正确率、每查询成本        │
├──────────────────────────────────────────────────────────────┤
│ L4 性能/成本    TTFT、端到端时延(P50/P95)、embed/检索/rerank 耗时 │
├──────────────────────────────────────────────────────────────┤
│ L3 生成质量    忠实度、答案相关性、正确性、引用准确率、幻觉率     │
├──────────────────────────────────────────────────────────────┤
│ L2 上下文质量  Context Precision / Recall、上下文命中率、噪声率   │
├──────────────────────────────────────────────────────────────┤
│ L1 检索质量    Recall@k、Precision@k、MRR、nDCG@k、HitRate@k     │
└──────────────────────────────────────────────────────────────┘
         ▲ 下层是上层的原因：检索没召回 → 上下文缺 → 生成必错
```

**为什么要分 L1/L2**：检索返回了 topN 条，但"这些条里有多少是真正相关的"（Precision）和"应召回的有没有被召回"（Recall）是两件事。再往上，`fillSourceWindow` 回填会改变最终进入模型上下文的 chunk 集合，因此 L2（上下文质量）与 L1（原始检索质量）必须分开度量，才能回答"是检索差，还是回填把好的挤掉了/把坏的带进来了"。

### 4.2 L1 检索层指标

记：`R` = 本次返回的相关 chunk 集合（由 `gold_chunk_ids` 与系统返回的 `sources[].id` 求交），`A` = 系统实际返回的 chunk 集合，`G` = gold 相关 chunk 集合，`k` = 返回条数上限（普通检索为 `topN`，默认 4；rerank 候选为 `searchLimit`，10–50）。

| 指标 | 定义 | 公式 | 说明 |
|---|---|---|---|
| **HitRate@k** | top-k 里是否至少命中一个相关 chunk | `1[|R∩topk| > 0]` | 最宽松，衡量"有没有找到" |
| **Recall@k** | 相关 chunk 被召回的比例 | `|R∩topk| / |G|` | 衡量"找全了没有"，多跳题关键 |
| **Precision@k** | top-k 中相关 chunk 的占比 | `|R∩topk| / k` | 衡量"返回的有多干净" |
| **MRR** | 第一个相关结果的倒数排名均值 | `mean(1/rank_first_relevant)` | 衡量"相关信息排得靠不靠前" |
| **nDCG@k** | 考虑排序位置的相关性增益 | `DCG@k / IDCG@k`，`DCG=Σ rel_i/log2(i+1)` | 排序质量综合指标，最推荐主指标 |
| **MAP@k** | 平均精度均值 | `mean(AP@k)` | 多相关结果的综合排序质量 |

**在本仓库如何取数**：
- 系统返回的 chunk 标识来自 `performSimilaritySearch` 返回的 `sources`（`lance/index.js:471-476` 组装，`curateSources` 保留 metadata，其中含文件标识与文本）。
- gold 来自题集 `gold_chunk_ids`。
- **关键实现要求**：为了能算 Recall/nDCG，评测脚本需在 `performSimilaritySearch` 外层包一层拦截，拿到"未截断前的候选与分数"（尤其是 rerank 场景下 `searchLimit` 条的原始候选与 rerank 后顺序），而不是只看最终 `topN`。实现方式见第 5 章（用 trace span 记录 `retrieval.candidates[]` 与 `retrieval.selected[]`）。

**检索噪声/空召回辅助指标**：
- **空召回率（Empty Recall Rate）**：返回 0 条相关 chunk 的题目比例（query 模式下会触发拒答兜底，`stream.js:244`）。
- **噪声率（Noise Rate）**：返回的相关性低于阈值的 chunk 占比（可结合 `sources[].score` 分布）。

### 4.3 L2 上下文层指标（RAGAS 风格）

| 指标 | 定义 | 计算方式 |
|---|---|---|
| **Context Precision** | 进入上下文的 chunk 中，相关且排序靠前的比例（对排序敏感） | LLM-judge 逐条判"该 chunk 对回答是否必要"，加权平均 |
| **Context Recall** | 标准答案所需信息被上下文覆盖的比例 | 将 `key_facts` 逐条判"能否被上下文支撑"，取覆盖比 |
| **Context Hit（上下文命中）** | 最终 `contextTexts` 是否包含 gold chunk | 集合包含判断（确定性，无需 LLM） |
| **回填污染率（Backfill Pollution）** | 回填引入的 chunk 中与 gold 无关的比例 | `回填 chunk 数 - 相关回填 chunk 数) / 回填 chunk 数`，仅 T5 与回填 ON 时计算 |

> **Context Precision/Recall 与 L1 的区别**：L1 只看"检索器返回什么"；L2 看"经过 `fillSourceWindow` + 置顶 + 解析文件拼接后，真正喂给模型的是什么"。当回填大量注入历史旧 chunk 时，L1 可能很好（gold 在 topN），但 L2 会因为噪声注入而下降——这正是评测要暴露的。

### 4.4 L3 生成层指标

| 指标 | 定义 | 计算方式 | 判定口径 |
|---|---|---|---|
| **忠实度 Faithfulness** | 回答中的每个事实主张是否都能被提供的上下文支撑 | LLM-judge 把回答拆成 claims，逐条判"上下文能否支撑"，`支撑claims/总claims` | 反幻觉核心 |
| **答案相关性 Answer Relevance** | 回答是否切题、是否答非所问 | LLM-judge（0–1 或 0–5） | 防止"正确但跑题" |
| **答案正确性 Correctness** | 与 `expected_answer` 的事实一致性 | ① EM/F1（严格）② 语义相似度（embedding cosine）③ LLM-judge（推荐主用） | 与 key_facts 对齐 |
| **Key-fact 覆盖率** | `key_facts` 被回答覆盖的比例 | 逐条判覆盖，取均值 | 对总结类（T4）最有用 |
| **引用准确率 Citation Precision** | 给出的引用中，确实支撑该回答的比例 | 对每个 citation，判其文本是否支撑对应 claim | 引用可信度 |
| **引用召回 Citation Recall** | 需要引用的关键事实中，被正确引用的比例 | `正确引用的事实/应引用事实` | 引用完整性 |
| **幻觉率 Hallucination Rate** | 回答包含"上下文无法支撑的具体事实"的比例 | `1 - Faithfulness`（或独立判定） | 越低越好 |
| **拒答正确率 Refusal Accuracy** | T6 题中正确拒答的比例 | `正确拒答数/T6 题数` | 抗幻觉 |
| **误答率 False Answer Rate** | T6 题中强行编造的比例 | `编造数/T6 题数` | 越低越好 |
| **过度拒答率 Over-refusal** | 可回答题（T1–T5）中模型错误拒答的比例 | `错误拒答数/可回答题数` | 防止"为了安全全拒" |

> **拒答的三个指标必须一起看**：只看"拒答正确率"会诱导系统"多拒答"，必须同时看"误答率"（不能编）与"过度拒答率"（不能该答不答）。三者的权衡点（operating point）是面试中的高频追问。

### 4.5 L4 性能与成本指标

性能必须**分阶段**度量，否则无法定位瓶颈。AnythingLLM 一次 RAG 聊天请求的阶段划分（对应第 2 章代码路径）：

| 阶段 | 对应代码 | 记录方式 |
|---|---|---|
| `t_embed` | `LLMConnector.embedTextInput(input)`（`lance/index.js:450`） | span: `embedding.query` |
| `t_vector_search` | `collection.vectorSearch(...).limit().toArray()`（`lance/index.js:134/205`） | span: `retrieval.vector_search` |
| `t_rerank` | `NativeEmbeddingReranker.rerank(...)`（`lance/index.js:154-156`） | span: `retrieval.rerank` |
| `t_backfill` | `fillSourceWindow(...)`（`stream.js:225`） | span: `context.backfill` |
| `t_assemble` | `chatPrompt` + `compressMessages`（`stream.js:292-307`） | span: `context.assemble` |
| `t_ttft` | `streamGetChatCompletion` 首 chunk 到达 | span: `llm.generate`（首 chunk 事件） |
| `t_total` | 请求开始 → `finalizeResponseStream` | 根 span 时长 |

指标定义：
- **TTFT（Time To First Token）**：请求发出 → 首个 token 返回。是"体感速度"的核心。
- **端到端时延（E2E Latency）**：请求 → 完整回答。报告 **P50 / P95 / P99**，不要只报均值（均值会被长尾掩盖）。
- **吞吐 QPS**：单位时间完成的请求数（并发压测时）。
- **每查询 token 成本**：prompt tokens + completion tokens（AnythingLLM 已有 `metrics` 统计，`addChatCostToMetrics`，`stream.js:327/350`）。
- **每查询金额成本 $/query**：token 成本 × 单价 + rerank 算力成本（rerank 为本地模型，折算为 CPU 时间/FLOPS 代理成本）。
- **rerank 增量成本**：`t_rerank` 与 `t_vector_search` 的差值，回答"开 rerank 值不值"。

> **关键提醒**：rerank 的成本不只是时延。`NativeEmbeddingReranker` 的 ONNX 推理内存不归还 OS（`native/index.js` 注释 + `maxBatchSize=10`），大语料下会持续抬高进程 RSS。性能评测要记录 **rerank 前后进程 RSS**，作为"隐藏成本"。

### 4.6 L5 端到端与业务指标

| 指标 | 定义 | 说明 |
|---|---|---|
| **任务成功率 Task Success Rate** | 满足判定口径（事实覆盖+有据+无冲突+引用正确）的题占比 | 主 KPI |
| **分领域/分类别成功率** | 按 domain×category（T1–T9）切片看成功率 | 定位强弱项与领域差异 |
| **通过率 Pass@k（k 次采样）** | 同一题跑 k 次，至少一次成功的比例（温度>0 时） | 衡量稳定性/鲁棒性 |
| **答案一致性 Consistency** | 同题多次采样的语义一致度 | 衡量确定性 |
| **每正确回答成本 Cost per Correct Answer** | 总成本 / 正确回答数 | 业务性价比，面试亮点 |
| **用户满意度代理（可选）** | 用 LLM-judge 或人工小样本打 1–5 分 | 主观体验 |

### 4.7 指标 → 数据来源映射（保证"可测"）

| 指标 | 需要的数据 | 来源（Trace span / 字段） | 确定性 or LLM-judge |
|---|---|---|---|
| Recall@k / nDCG@k / MRR | gold_chunk_ids + 返回 chunk 顺序 | `retrieval.*` span 的 `candidates`/`selected` + dataset gold | 确定性 |
| Context Precision/Recall | 上下文文本 + key_facts | `context.assemble` span 的 `final_context_texts` | LLM-judge |
| 回填污染率 | 回填 chunk + gold | `context.backfill` span 的 `backfilled[]` | 确定性 |
| Faithfulness / Answer Relevance | 回答 + 上下文 | `llm.generate` span 的 `output` + 上下文 | LLM-judge |
| Correctness / Key-fact coverage | 回答 + expected/key_facts | `llm.generate` output + dataset | LLM-judge（+EM/F1） |
| Citation Precision/Recall | 回答引用 + 引用文本 | output 的 `sources` + 原文 | LLM-judge |
| 拒答正确率 / 误答率 | 回答 + T6 标签 | output + dataset category | 确定性（关键词/分类器）+ 复核 |
| 各阶段时延 | 时间戳 | 各 span 的 start/end | 确定性 |
| token / $ 成本 | token 计数 | `metrics` 字段 | 确定性 |

> 这张表是第 5 章与第 6 章的"接口契约"：第 5 章负责"把这些数据打进 Trace"，第 6 章负责"用这些数据算出指标"。

### 4.8 基线目标值与 SLO 建议（示例，需用实测校准）

下表给出"起步阶段"的目标区间建议，用于判断系统是否"基本可用"，**具体阈值必须在跑完基线后按语料与模型实测校准**，不可生搬。

| 指标 | 起步目标（示意） | 说明 |
|---|---|---|
| HitRate@4 | ≥ 0.85 | 大部分题至少能召回一个相关 chunk |
| Recall@4 | ≥ 0.70 | 多跳题会拉低 |
| nDCG@4 | ≥ 0.65 | 排序质量 |
| Context Recall | ≥ 0.75 | 上下文覆盖标准答案信息 |
| Faithfulness | ≥ 0.85 | 反幻觉底线 |
| Correctness（LLM-judge 0–1） | ≥ 0.75 | 端到端正确率代理 |
| 拒答正确率 | ≥ 0.90 | T6 |
| 过度拒答率 | ≤ 0.10 | 可回答题不应被拒 |
| TTFT P95 | ≤ 3s（视模型） | 体感 |
| E2E P95 | ≤ 15s（视模型） | 体感 |
| 每查询成本 | ≤ 基线模型预算 | 业务约束 |

> 这些 SLO 就是第 8 章 CI 门禁的"阈值"来源。门禁不追求"越多越好"，而是"不得低于已达成基线 - 允许波动"。

### 4.9 指标聚合与切片

所有指标都必须支持两种视图：
1. **整体聚合**：全题集的均值 + 置信区间。
2. **切片（slice）**：按 `domain`（D1–D8）× `sub_domain` × `category`（T1–T9）× `difficulty`（easy/medium/hard）× `chat_mode`（chat/query）交叉分组。

原因：整体均值会掩盖结构性问题（如"整体 80%，但 T5 多轮只有 40%"）。版本对比时，**切片差异往往比整体均值更能说明改动的真实影响**（例如"开 rerank 整体 +2%，但 T7 抗干扰 +15%、T1 不变"——这才是有信息量的结论）。

---
## 第 5 章 可观测性与 Trace 设计（含 Arize Phoenix 接入）

> 没有 trace 的评测是"黑箱打分"：只知道分数，不知道为什么。本章的目标是让一次 RAG 请求的**每个阶段**（embed、检索、rerank、回填、组装、生成）都变成 Phoenix 里可点开、可下钻、可与数据集对齐的一条 span，从而既能做归因分析，又能驱动 L4 性能指标。

### 5.1 可观测性的三个层次

| 层次 | 观测对象 | 价值 |
|---|---|---|
| L-a 请求级 Trace | 单个用户请求内部的 span 树（阶段/耗时/输入输出） | 定位"慢在哪、错在哪、召回什么" |
| L-b 评测级 Experiment | 一次批量评测 run（N 题 × 每题一条 trace） | 横向对比版本、聚合指标、看失败样例 |
| L-c Harness 级 Tracing | 评测执行器自身（dataset 加载、调用、评分、上报） | 保证评测过程可复现、可调试（"评测的评测"） |

> 用户提到的 **Coding Harness Tracing** 对应 L-c：把"跑评测的脚本/harness"本身也纳入 trace，使"某次实验的分数"可回溯到"这次实验是怎么跑的、跑在哪个 commit、用了哪套题、哪个依赖版本"。这与 L-a/L-b 一起，构成"从单请求到整轮实验"的完整可观测闭环。

### 5.2 部署 Arize Phoenix（自托管，本地即可）

Phoenix 是开源可自托管的 LLM 可观测与评测平台，一条 Docker 命令即可起：

```bash
docker run -d --name phoenix \
  -p 6006:6006 \
  -p 4317:4317 \
  arizephoenix/phoenix:latest
# UI: http://localhost:6006   OTLP gRPC: 4317   OTLP HTTP: 6006/v1/traces
```

- 项目隔离用 `PHOENIX_PROJECT_NAME`（如 `anythingllm-rag-eval`）。
- 若用 Phoenix Cloud，则设置 `PHOENIX_COLLECTOR_ENDPOINT` 与 `PHOENIX_API_KEY`。
- **说明**：Phoenix 通过标准 **OTLP** 接入，AnythingLLM 只需充当标准 OpenTelemetry 生产者即可，不引入任何 Phoenix 私有协议。

### 5.3 接入架构（OpenInference + OTLP）

```
AnythingLLM(server)                    评测 harness
  │  @opentelemetry/sdk-node              │ 同一 OTEL 上下文
  │  @arizeai/openinference-*             │
  ▼                                       ▼
  OTLP exporter  ────────────────►  Arize Phoenix (local:6006)
                                       ├─ Traces（span 树）
                                       ├─ Datasets（第 3 章题集）
                                       └─ Experiments（评测 run + evaluator 分数）
```

**依赖（新增于评测环境，不进生产依赖树的运行时路径）**：

```
@opentelemetry/api
@opentelemetry/sdk-node
@opentelemetry/exporter-trace-otlp-grpc      # 或 -http
@arizeai/phoenix-otel                         # Phoenix 官方封装（register 自动配置）
@arizeai/openinference-semantic-conventions   # span 属性语义约定
```

> 落地原则（与"最小化改动"一致）：这些依赖放 `devDependencies`，tracing 初始化被 `EVAL_TRACING_ENABLED` 环境变量包裹，**默认关闭**，生产路径零影响。埋点通过"包装函数"实现，不侵入业务逻辑主体。

### 5.4 Span 树与命名规范

一次 RAG 聊天请求的标准 span 树（`span.kind` 采用 OpenInference 语义约定）：

```
rag.chat                                  [CHAIN]   根 span，一次请求
├─ rag.routing                            [CHAIN]   模型路由/连接器解析
├─ embedding.query                        [EMBEDDING]  query → 向量
├─ retrieval.similarity_search            [RETRIEVER]  performSimilaritySearch 整体
│   ├─ retrieval.vector_search            [RETRIEVER]  LanceDB cosine top-k
│   └─ retrieval.rerank                   [RERANKER]   CrossEncoder 精排
├─ context.backfill                       [CHAIN]   fillSourceWindow
├─ context.assemble                       [CHAIN]   chatPrompt + compressMessages
└─ llm.generate                           [LLM]     LLM 调用（含 TTFT/token）
```

命名规则：`<域>.<动作>`，全小写、点分隔、稳定不随实现细节乱改（改名会破坏历史可比性）。

### 5.5 Span 属性字段规范（关键）

每个 span 都必须带足够"能算第 4 章指标"的属性。约定如下（`*` 为必填）：

| Span | 属性 | 类型 | 说明 |
|---|---|---|---|
| 全部 | `eval.run_id`* | string | 本次评测 run 唯一标识（贯穿整个 trace 树，用于按 run 聚合） |
| 全部 | `eval.case_id`* | string | 对应题集 `id`，用于 join gold 答案 |
| 全部 | `eval.variant`* | string | 被测版本标识（如 `baseline` / `rerank-on` / `topn-8`），第 7 章对比核心维度 |
| 全部 | `eval.corpus_id`* | string | 语料指纹（第 3 章） |
| `embedding.query` | `input.value`* | string | 原始 query |
| `embedding.query` | `embedding.model`* | string | 引擎/模型名 |
| `embedding.query` | `embedding.dim` | int | 向量维度 |
| `retrieval.vector_search` | `retrieval.top_k`* | int | 请求的 k |
| `retrieval.vector_search` | `retrieval.threshold`* | float | 阈值 |
| `retrieval.vector_search` | `retrieval.candidates`* | json[] | 原始候选：`[{chunk_id, doc_id, score, rank}]` |
| `retrieval.rerank` | `rerank.model`* | string | rerank 模型 |
| `retrieval.rerank` | `retrieval.search_limit`* | int | searchLimit 实际值 |
| `retrieval.rerank` | `retrieval.candidates_before` / `after`* | json[] | rerank 前候选集 + rerank 后顺序（含 rerank_score） |
| `retrieval.similarity_search` | `retrieval.selected`* | json[] | 最终返回 sources（含 id/score/text 摘要） |
| `context.backfill` | `context.backfilled`* | json[] | 回填注入的 chunk（id + 来源轮次） |
| `context.backfill` | `context.n_docs_target` | int | nDocs 目标 |
| `context.assemble` | `context.final_chunk_ids`* | json[] | 最终进入模型的 chunk id 列表 |
| `context.assemble` | `context.token_count`* | int | 上下文 token 数 |
| `llm.generate` | `llm.model`* / `llm.temperature`* | string/float | 生成配置 |
| `llm.generate` | `llm.prompt_tokens` / `completion_tokens`* | int | token 成本 |
| `llm.generate` | `output.value`* | string | 最终回答（脱敏后） |
| `llm.generate` | `llm.ttft_ms`* | int | 首 token 时延 |
| `llm.generate` | `output.sources`* | json[] | 引用列表 |

> **关键设计点**：`retrieval.vector_search.retrieval.candidates` 与 `retrieval.rerank.candidates_before/after` 是"能算 L1 指标（Recall@k、nDCG）"的前提——它们保留了**截断前/精排前的完整候选与分数**，而最终 `sources` 只有 topN。仅记录 `sources` 会导致 nDCG 失真（看不到未入选的相关 chunk 落在哪个位置）。

### 5.6 埋点实现方案（最小侵入、可开关）

#### 5.6.1 tracing 初始化（评测环境专用）

`server/utils/eval/tracing.js`（新增，示意）：

```js
// 仅在 EVAL_TRACING_ENABLED=true 时启用；生产默认不加载
let tracer = null;
function initTracing({ serviceName = "anythingllm-rag-eval" } = {}) {
  if (process.env.EVAL_TRACING_ENABLED !== "true") return null;
  const { NodeSDK } = require("@opentelemetry/sdk-node");
  const { OTLPTraceExporter } = require("@opentelemetry/exporter-trace-otlp-grpc");
  const sdk = new NodeSDK({
    serviceName,
    traceExporter: new OTLPTraceExporter({
      url: process.env.PHOENIX_COLLECTOR_ENDPOINT || "http://localhost:4317",
    }),
  });
  sdk.start();
  tracer = require("@opentelemetry/api").trace.getTracer(serviceName);
  return sdk;
}

// 统一包装：withSpan(name, attrs, fn)
async function withSpan(name, attributes, fn) {
  if (!tracer) return fn(); // 未开启则直通，零开销
  return tracer.startActiveSpan(name, async (span) => {
    try {
      for (const [k, v] of Object.entries(attributes || {})) span.setAttribute(k, v);
      const out = await fn(span);       // 允许 fn 在过程中追加属性
      return out;
    } catch (e) {
      span.recordException(e);
      span.setStatus({ code: 2 });
      throw e;
    } finally {
      span.end();
    }
  });
}
module.exports = { initTracing, withSpan };
```

#### 5.6.2 在检索链路埋点（包装而非改业务）

最省侵入的方式是"包一层"：在 `VectorDb` 拿到实例后，用 wrapper 包 `performSimilaritySearch`，在内部记录候选。示意（伪代码，落在评测分支的一个薄适配层，不改动 `lance/index.js` 主体）：

```js
// 包装 performSimilaritySearch，捕获 candidates / selected
async function tracedSimilaritySearch(vectorDb, params, ctx) {
  return withSpan("retrieval.similarity_search", {
    "eval.run_id": ctx.runId, "eval.case_id": ctx.caseId, "eval.variant": ctx.variant,
    "retrieval.top_k": params.topN, "retrieval.threshold": params.similarityThreshold,
  }, async (span) => {
    const res = await vectorDb.performSimilaritySearch(params);
    span.setAttribute("retrieval.selected", JSON.stringify(
      (res.sources || []).map((s, i) => ({ chunk_id: s.id, doc_id: s.docId, score: s.score, rank: i }))
    ));
    return res;
  });
}
```

> 若要拿到"rerank 前候选"，可在 `rerankedSimilarityResponse` 内用同一 `withSpan("retrieval.rerank", …)` 包住 `reranker.rerank(...)`，记录 `candidates_before/after`。这类改动应在评测分支内完成，并用单测保护（见第 8 章）。

#### 5.6.3 Harness 级 Tracing（L-c）

评测脚本每次运行 `run_experiment` 时，开一个根 span `eval.run`，属性含：`git.commit`、`dataset.version`、`corpus.fingerprint`、`variants[]`、`evaluator_versions`、机器信息（CPU/内存）、依赖锁哈希。这样"某个分数"永远能回溯到"哪套代码 + 哪套题 + 哪个环境"。这是"评测可复现性"的工程抓手，也是简历里能讲出深度的点。

### 5.7 Phoenix Experiment：把题集变成可对比的 run

Phoenix 的 Experiment 机制天然适配"跑题集 + 评分"：

1. **Dataset**：把第 3 章 JSONL 上传为 Phoenix Dataset（每行一个 example）。
2. **Task（被测系统适配器）**：一个函数，输入 example 的 `question`，调用 AnythingLLM 的聊天接口（或直接调用 `streamChatWithWorkspace`），返回 `{answer, sources, retrieved_chunks, latency}`。**关键**：该函数在 trace 上下文内执行，因此每题自动生成一条 L-a 的 span 树，并挂在本次 Experiment 的 run 下。
3. **Evaluators（评分器）**：第 6 章定义的打分函数（如 faithfulness、context_recall、correctness），Phoenix 会对每个 example 跑 evaluator 并将分数写回 Experiment。
4. **对比**：不同 `variant` 各跑一个 Experiment，Phoenix 支持并排对比得分分布与逐题 diff。

伪代码：

```js
const { Client } = require("@arizeai/phoenix-client");
const phoenix = new Client({ baseUrl: "http://localhost:6006" });
const dataset = await phoenix.datasets.getDataset({ datasetName: "rag-eval-v1" });

await phoenix.experiments.runExperiment({
  dataset, experimentName: "rerank-on__commit-b01447",
  task: async (example) => {
    // 调用被测系统，trace 自动产生
    return await callAnythingLLMChat({
      question: example.input.question,
      chatMode: example.input.chat_mode,
      variant: "rerank-on",
    });
  },
  evaluators: [faithfulness, contextRecall, correctness], // 第 6 章
});
```

> 具体 API 以 `@arizeai/phoenix-client` 官方文档为准；这里给出的是"数据集→任务→评分→对比"的标准范式，面试时讲解的是范式而非 API 拼写。

### 5.8 隐私、脱敏、采样与留存

企业级评测必须处理数据合规：

| 事项 | 做法 |
|---|---|
| 脱敏 | 文档全文/回答在 span 中可截断（如只存前 512 字）或存哈希；敏感字段（API Key、用户 token）**绝不入 span** |
| 采样 | 生产可 `EVAL_TRACING_SAMPLE_RATE` 采样（如 10%）；评测必须 100% 采样（否则指标失真） |
| 留存 | Phoenix 本地默认存 SQLite；正式评测归档到对象存储，保留 raw trace 便于复现 |
| 隔离 | 评测环境独立 project（`PHOENIX_PROJECT_NAME`），不与线上 trace 混 |
| 成本 | trace 本身有存储成本；大语料时对 `candidates` 只存 id+score，不存全文 |

### 5.9 端到端 Trace 示例（一次"开启 rerank 的多跳题"）

```
rag.chat                          [CHAIN]  1.82s  case=t2-0003 variant=rerank-on
├─ rag.routing                    [CHAIN]  0.05s
├─ embedding.query                [EMBEDDING] 0.09s  model=Xenova/bge-small-zh-v1.5 dim=512
├─ retrieval.similarity_search    [RETRIEVER] 0.91s top_k=4 threshold=0.25
│   ├─ retrieval.vector_search    [RETRIEVER] 0.11s  candidates=24 (searchLimit=24)
│   └─ retrieval.rerank           [RERANKER]  0.78s  model=ms-marco-MiniLM-L-6-v2 before=21 after=4
├─ context.backfill               [CHAIN]  0.002s backfilled=1 (from turn -2)
├─ context.assemble               [CHAIN]  0.03s  final_chunk_ids=[a,b,c,d,e] tokens=1840
└─ llm.generate                   [LLM]    0.74s  ttft=320ms prompt_tokens=1902 completion_tokens=210
```

从这条 trace 可直接读出：
- rerank 是主要耗时（0.78s / 1.82s ≈ 43%），且把 21 个候选精排到 4 个 → 这是第 7 章"rerank 成本 vs 收益"的直接证据来源。
- 回填注入了 1 个历史 chunk → 用于算"回填污染率"，验证 T2/T5 是否被旧文档带偏。
- 最终 5 个 chunk 进模型（4 检索 + 1 回填）→ Context Recall 的输入。

---
## 第 6 章 评分器（Evaluator）设计与评测方法

> 指标定义"算什么"，评分器定义"怎么算出来"。评分器分三类：**确定性评分器**（纯代码，可复现无成本）、**LLM-as-judge**（灵活但需校准）、**人工评审**（金标准但昂贵）。企业级方案是"确定性优先，LLM-judge 兜底，人工校准抽查"。

### 6.1 评分器选型矩阵

| 评分对象 | 首选方式 | 理由 | 成本 |
|---|---|---|---|
| 检索 Recall/nDCG/MRR | 确定性 | 有 gold chunk，纯集合/排序运算 | 0 |
| 引用命中（chunk 是否在上下文） | 确定性 | 集合包含 | 0 |
| 拒答识别 | 确定性（分类器）+ 复核 | 可用规则/小分类器判定"是否拒答" | 极低 |
| EM / F1 | 确定性 | 字符串/词级匹配 | 0 |
| 忠实度 | LLM-as-judge | 需语义理解 claim 支撑 | 中（token） |
| 答案相关性 | LLM-as-judge | 语义 | 中 |
| 正确性（对照标准答案） | LLM-as-judge（+ EM/F1 辅助） | 语义等价判定 | 中 |
| Context Precision / Recall | LLM-as-judge | 逐 chunk 判必要性 | 中高 |
| 主观满意度 | 人工 | 无法自动 | 高 |

> **原则**：任何"能确定性判定"的指标绝不用 LLM-judge（省钱、可复现、无偏）。LLM-judge 只用于"无法用规则表达"的语义判断，并必须经过第 6.4 节的校准。

### 6.2 确定性评分器（可直接实现）

#### 6.2.1 检索指标（Recall@k / nDCG@k / MRR）

```js
// retrievedIds: 系统返回的 chunk id，按排名从高到低
// goldIds:     题集标注的相关 chunk id（Set）
function recallAtK(retrievedIds, goldIds, k) {
  const topK = retrievedIds.slice(0, k);
  const hit = topK.filter((id) => goldIds.has(id)).length;
  return goldIds.size === 0 ? 0 : hit / goldIds.size;
}

function hitAtK(retrievedIds, goldIds, k) {
  return retrievedIds.slice(0, k).some((id) => goldIds.has(id)) ? 1 : 0;
}

function mrr(retrievedIds, goldIds) {
  for (let i = 0; i < retrievedIds.length; i++) {
    if (goldIds.has(retrievedIds[i])) return 1 / (i + 1);
  }
  return 0;
}

// nDCG@k，rel_i ∈ {0,1}（或分级 0/1/2）
function ndcgAtK(retrievedIds, goldIds, k) {
  const dcg = retrievedIds.slice(0, k).reduce((acc, id, i) => {
    const rel = goldIds.has(id) ? 1 : 0;
    return acc + rel / Math.log2(i + 2);
  }, 0);
  // IDCG：理想排序下前 |gold| 个位置都是相关
  const ideal = Array.from({ length: Math.min(goldIds.size, k) })
    .reduce((acc, _, i) => acc + 1 / Math.log2(i + 2), 0);
  return ideal === 0 ? 0 : dcg / ideal;
}
```

- **k 的选择**：普通检索 `k = topN`（默认 4）；rerank 场景额外用 `k = searchLimit` 评估"精排前候选的召回上限"（Recall 的天花板），用于回答"rerank 是不是把本来召回的好 chunk 排掉了"。
- **数据来源**：`retrievedIds` 来自第 5 章 `retrieval.vector_search.retrieval.candidates`（含未截断候选）或 `retrieval.similarity_search.retrieval.selected`（最终）。

#### 6.2.2 拒答评分器（T6）

判"模型是否拒答"可用两级：规则优先，规则不确定时用小 LLM 分类。

```js
const REFUSAL_PATTERNS = [
  /没有(相关)?信息/,
  /(无法|不能)(根据|基于)?(现有|提供的)?(资料|信息|上下文)?(回答|确定|得知)/,
  /not (enough|sufficient) information/i,
  /(i (don't|do not) know|cannot (answer|find))/i,
];
function isRefusal(answer) {
  return REFUSAL_PATTERNS.some((re) => re.test(answer));
}
// T6 判定：answerable=false 且 isRefusal(answer) => 正确拒答
//         answerable=false 且 !isRefusal(answer) => 误答（编造）
```

> 拒绝时还要区分"模型说了不知道" vs "模型换了话题/编造"——推荐再用 LLM-judge 复核 `isRefusal` 的假阳性/假阴性（规则可能漏判礼貌性拒答）。

#### 6.2.3 引用命中

- **引用是否包含支撑 chunk**：`output.sources` 的 id 与 `context.final_chunk_ids` / gold 求交。
- 注意 AnythingLLM 的 `sources` 结构（`{text, ...metadata}`，`stream.js:169-173/187-191`），引用 id 来自 `sourceIdentifier`。

### 6.3 LLM-as-judge 评分器

#### 6.3.1 通用设计规范（决定 judge 质量的关键）

1. **结构化输出**：强制 JSON（`{score, reason, claims?}`），禁止自由文本，便于解析与审计。
2. **温度 = 0**：保证可复现；如需鲁棒性再多次采样取多数。
3. **给出判定标准与边界示例**：prompt 里给"什么算支撑/什么算跑题"的 few-shot。
4. **禁止 judge 使用外部知识**：明确"仅基于给定上下文判断"，否则会把模型记忆当作依据，导致忠实度虚高。
5. **避免位置偏置**：对比类任务随机化 A/B 顺序，或双向各判一次取一致。
6. **避免长度偏置**：prompt 明确"答案长度不影响评分"。
7. **判分与理由分离**：先让 judge 列证据/claims，再给分（"先推理后结论"降低臆断）。

#### 6.3.2 忠实度（Faithfulness）judge

```
系统提示：
你是一个严格的 RAG 忠实度评分器。仅依据【上下文】判断【回答】中的事实主张是否有支撑，
不得使用你自己的知识。

步骤：
1. 将【回答】拆解为原子事实主张（claims）。
2. 对每条 claim，判断上下文能否直接或间接支撑（supported / not_supported）。
3. 输出 JSON：{"claims":[{"claim":"...","verdict":"supported|not_supported"}],
             "faithfulness": supported数/总数, "reason":"..."}

【上下文】
{{final_context_texts}}
【回答】
{{answer}}
```

#### 6.3.3 正确性（Correctness）judge

```
你是一个答案正确性评分器。对照【标准答案】【关键事实】判断【模型回答】是否正确。
判定：完全覆盖所有关键事实且无冲突错误=1；覆盖大部分=0.5~0.8；遗漏关键事实或含错误=0~0.3。
必须给出：{score, covered_key_facts[], missing_key_facts[], conflicts[], reason}
仅基于标准答案判定，不引入外部知识。
```

- 辅助用 EM / F1（对短事实题 T1/T3 有价值，但对长答案为公平需归一化后比较）。
- 语义相似度（embedding cosine）可作为快速代理，但**不作为最终正确性判据**（相似≠正确）。

#### 6.3.4 Context Precision / Recall judge

- **Context Recall**：把 `key_facts` 逐条问 judge "以下上下文能否支撑该事实"，覆盖比即 Context Recall。
- **Context Precision**：对每个进入上下文的 chunk 问 judge "该 chunk 对回答问题是否必要"，按排序加权（靠前的必要 chunk 权重高）求平均——即 RAGAS 的排序敏感版本。
- 这两者只对可回答题计算（T6 无 gold 事实）。

### 6.4 judge 的可靠性与校准（企业级必做）

自动评分器如果不校准，等于"用另一个黑箱给黑箱打分"。规范：

1. **黄金对齐集**：从测试集抽 ~10%（如 20 题），由人工按同一 rubric 打分，作为 judge 的"锚"。
2. **一致性度量**：
   - 分类判定（支持/不支持、拒答/未拒）：报告 **Cohen's κ**，目标 κ ≥ 0.7。
   - 连续分（0–1 正确性、忠实度）：报告 **Spearman 相关**或 **Pearson**，目标 ≥ 0.7；必要时做 judge 与人工的校准映射（isotonic/线性）。
3. **judge 自一致性**：同一 judge 温度 0 多次调用应稳定；若用采样，报告多次结果的方差；关键结论用"3 次多数投票"。
4. **已知偏差缓解**：
   - 长度偏置：控制 prompt，抽样验证长短答案得分无系统差。
   - 位置偏置：A/B 对照题双向判。
   - 自我偏好：judge 模型 ≠ 被测生成模型（避免"自己夸自己"）。
   - 过度宽松：rubric 要求"必须列出证据"，否则默认不支持。
5. **judge 版本管理**：judge 的 prompt、模型、rubric 视为"评分器版本"，变更必须记录并重跑对齐集——否则历史分数不可比。

> **面试深挖点**："你的 LLM-judge 凭什么可信？" 标准答案就是本节的"黄金对齐集 + κ/Spearman + 偏差缓解 + 版本管理"四件套。

### 6.5 人工评审（Human Eval）

用于：① 校准 judge（6.4）；② 对高价值题/争议题做金标准；③ 主观满意度。
- **抽样策略**：分层抽样（覆盖 D1–D8 领域与子领域、T1–T9、easy/hard、通过/失败 case 各半），避免只抽成功题。
- **评审界面**：展示 question / 检索到的上下文 / 模型回答 / 引用 / 标准答案，按 rubric 打分并记录"错误类型"（召回缺失 / 引用错误 / 幻觉 / 拒答错误 / 跑题）。
- **成本**：每轮正式评测抽 30–50 题人工复核即可，不必全量。

### 6.6 分数聚合与"成功"判定

- **单题成功判定**：按 1.4 节四条件，可定义为布尔（全部满足）或加权分：
  ```
  success_score = 0.4*correctness + 0.3*faithfulness + 0.2*citation_precision + 0.1*answer_relevance
  ```
  阈值（如 ≥ 0.7）判为成功。权重需在文档中固定并版本化，不可随结果反复调。
- **集合聚合**：报均值 + 95% 置信区间（bootstrap），并给出切片（domain × category × difficulty），便于按领域归因。
- **注意**：加权分的权重选择会显著影响结论，因此正式报告应**同时给出各分项指标的原始均值**，不只给加权总分，避免"用权重掩盖问题"。

### 6.7 评测方法（如何组织一次严谨的评测）

| 方法 | 目的 | 设计要点 |
|---|---|---|
| **离线批测（Batch）** | 建立基线 | 固定语料+配置+题集，全量跑，报告所有指标 |
| **A/B 对照（A/B Test）** | 验证单个改动的净效应 | 只改一个变量（如 rerank on/off），其余全冻结；paired 比较（同题同 gold） |
| **消融实验（Ablation）** | 拆解每个组件的贡献 | 例如：关 rerank、关回填、关置顶过滤，逐个关掉看指标掉多少 |
| **参数扫描（Sweep）** | 找最优工作点 | topN ∈ {2,4,6,8,10}、threshold ∈ {0.2,0.25,0.3,0.35} 网格/曲线 |
| **显著性检验** | 判断提升是否偶然 | paired bootstrap / McNemar（布尔成功）/ Wilcoxon（连续分），报告 p 值与效应量 |
| **交叉验证语料** | 防语料过拟合 | 正式版在 Dev 上调参、在 Hidden 上验证（同语料不同文档）；后续扩展可再用扩展语料验证 |

> **paired 比较的重要性**：A/B 必须"同一批题、同一套 gold、同一环境"逐题配对比较，而不是两次独立跑均值相减。paired 设计能消除题目难度差异带来的方差，让"3% 提升"具备统计意义。

### 6.8 评分器落地清单（接入 Phoenix Evaluator）

每个评分器封装成 Phoenix evaluator 函数（输入 example + output，返回 `{name, score, label?, explanation?}`），统一放在 `evals/evaluators/` 目录：

```
evals/
├─ datasets/            # 第 3 章 JSONL（按 corpus_id 分目录）
├─ evaluators/          # 第 6 章评分器
│   ├─ retrieval.js     # recallAtK / ndcgAtK / mrr（确定性）
│   ├─ refusal.js       # isRefusal（确定性）
│   ├─ faithfulness.js  # LLM-judge
│   ├─ correctness.js   # LLM-judge
│   └─ context.js       # context precision/recall（LLM-judge）
├─ harness/             # 第 5 章 tracing + 第 7 章对比执行器 + 第 8 章回归
└─ reports/             # 产出报告（markdown/json）
```

> 目录沿用仓库既有"按任务建子目录、文档与脚本内聚"的习惯（与 `FIX_*/` 一致），便于后续维护与面试展示工程规范性。

---
## 第 7 章 版本对比实验（特性优化 → 性能提升量化）

> 这是整份方案"最值钱"的一章：把"改了什么"变成"好了多少、贵了多少"的硬数字。核心纪律是**受控变量法**：一次只动一个变量，其余全部冻结，配对比较，统计检验。本章给出可直接执行的实验矩阵、执行流程、报告模板与防坑清单。

### 7.1 实验设计的四条铁律

1. **单变量（One-factor-at-a-time）**：一次实验只改一个变量（如只开 rerank），其余配置、语料、题集、LLM、judge 全部冻结。否则无法归因。
2. **配对（Paired）**：A/B 在同一批题、同一套 gold、同一环境下逐题比较；用配对统计而非独立均值相减。
3. **可复现（Reproducible）**：语料指纹、题集版本、embedding/rerank/LLM 模型标识、依赖锁、硬件、随机种子、温度全部记录进 trace（第 5 章 L-c）。
4. **去冷启动（Warm）**：embedding/rerank 模型首次加载有冷启动（ONNX 下载/编译），必须预热后再测；每轮重复 ≥3 次取中位数。

### 7.2 实验变量矩阵（Variant Matrix）

以下变体均锚定第 2 章真实可调点。`baseline` 为仓库默认配置（`topN=4`、`similarityThreshold=0.25`、`vectorSearchMode=default`）；评测语料切分按 bge-small-zh 窗口校准为 `chunkSize=500`、`chunkOverlap=20`（见环境清单 K9）。

| 变体 ID | 改动 | 改的代码/配置 | 观测目标（假设） |
|---|---|---|---|
| `baseline` | 默认 | — | 基线 |
| `rerank-on` | 开 rerank | `workspace.vectorSearchMode="rerank"` → `lance/index.js:451` | 检索质量↑，时延↑ |
| `topn-2 / 6 / 8 / 10` | 调 topN | `workspace.topN` | Recall↑但噪声/成本↑，找拐点 |
| `thr-020 / 030 / 035` | 调阈值 | `workspace.similarityThreshold` | 召回 vs 噪声权衡 |
| `chunk-512 / 1500` | 调切分 | `TextSplitter` 参数 | chunk 粒度对召回与 token 的影响 |
| `embed-<modelB>` | 换 embedding | `EmbeddingEngines/*` | 检索质量 vs embed 时延/维度 |
| `rerank-<modelB>` | 换 rerank 模型 | `EmbeddingRerankers/native` | 精排质量 vs 时延 |
| `backfill-off` | 关回填 | 停用 `fillSourceWindow`（`stream.js:225`） | T5 追问↓、T2 新主题污染↓ |
| `mode-query-vs-chat` | 模式对比 | `chatMode` | 拒答行为差异、幻觉率差异 |
| `code-opt-*` | 代码级性能优化 | 见 7.3 | 同质量下时延/吞吐提升 |

### 7.3 代码级优化的对比实验（简历"性能提升"专用）

题目要求里"通过变更特性/代码优化，对比优化前后效率提升"——这类实验的价值在于**效果不变或更好，同时更快/更省**。结合本仓库的可优化点，可设计如下"优化前后"对照（每项都是真实存在的可改进空间）：

| 实验 | 优化内容 | 为什么可能提升 | 对照指标 |
|---|---|---|---|
| **E1 rerank 候选上限** | 调整 `searchLimit = min(50, max(10, topN, ceil(total*0.1)))` 的系数/上限（`lance/index.js:130-133`） | 候选越多精排越准但越慢；找"质量-时延"帕累托拐点 | nDCG@4 ↑? / `t_rerank` ↓? |
| **E2 rerank 批处理** | 利用 `maxBatchSize=10` 分批推理 vs 一次性传入 | 内存可控、避免 RSS 抬高；批大小影响吞吐 | RSS ↓、`t_rerank` 稳定性 |
| **E3 embedding 调用** | 统一 `encoding_format`/维度参数（如 Generic OpenAI 强制 `float`，避免返回 base64 或维度不符） | 减少解析开销、避免重试 | `t_embed` ↓、向量正确率 |
| **E4 结果缓存** | 对"高频重复 query"做检索缓存（命中则跳过 embed+search+rerank） | 重复提问场景直接命中 | P50 时延↓、命中率 |
| **E5 候选预过滤** | 先阈值剪枝再 rerank（现有逻辑 `lance/index.js:141-151` 已做，可量化其收益） | 减少 rerank 输入条数 | `t_rerank` ↓、质量不变 |

> **这些优化必须"效果等价或更优"才有说服力**：报告里要同时给"质量指标（nDCG/Recall/Faithfulness）无下降"和"性能指标（时延/RSS/成本）下降 X%"。只报速度不报质量，面试官会追问"是不是牺牲了效果"。

### 7.4 实验执行流程（标准化 8 步）

```
Step 1  冻结版本：git commit 两个版本（baseline / variant），记录 commit hash
Step 2  准备语料：固定 corpus（指纹一致），清空历史向量库
Step 3  灌库：ingest 文档 → TextSplitter 切分 → embedding → 写入 LanceDB
        （记录 chunk_count、embed 总耗时、向量库大小）
Step 4  预热：跑 3~5 条无关 query，让 embedding/rerank 模型加载完成
Step 5  跑题集：对 Dev/Hidden 集逐题调用（LLM 温度=0），每题产生一条 trace
Step 6  评分：确定性评分器 + LLM-judge（judge 版本固定），写回 Phoenix Experiment
Step 7  聚合：按整体 + 切片（domain×category×difficulty）汇总，计算均值/置信区间
Step 8  显著性：paired bootstrap / McNemar，产出对比报告（第 7.7 模板）
```

**执行脚本骨架（Node，示意）**：

```js
// evals/harness/runExperiment.js（示意）
async function runVariant({ variant, dataset, corpus, llm, judge }) {
  await resetVectorDb(corpus);                    // Step 2 清库
  const ingestStat = await ingestCorpus(corpus);   // Step 3 灌库（记录耗时/块数）
  await warmup(5);                                 // Step 4 预热
  const results = [];
  for (const ex of dataset) {                      // Step 5 逐题跑
    const t0 = now();
    const out = await callChat({ question: ex.question, chatMode: ex.chat_mode, config: variant.config });
    const latency = now() - t0;
    const scores = await scoreAll({ example: ex, output: out }); // Step 6 评分
    results.push({ id: ex.id, out, latency, scores, traceId: out.traceId });
  }
  return { variant: variant.id, ingestStat, results, summary: aggregate(results) }; // Step 7
}
// Step 8：baseline 与 variant 的 results 按 id 配对后做显著性检验
```

### 7.5 结果呈现：三张表 + 一张图

**表 A：效果对比（质量）**

| 变体 | HitRate@4 | Recall@4 | nDCG@4 | Context Recall | Faithfulness | Correctness | 拒答正确率 |
|---|---|---|---|---|---|---|---|
| baseline | 0.xx | 0.xx | 0.xx | 0.xx | 0.xx | 0.xx | 0.xx |
| rerank-on | ↑/↓ 数值 | … | … | … | … | … | … |
| topn-8 | … | … | … | … | … | … | … |

**表 B：成本对比（性能）**

| 变体 | `t_embed` P50 | `t_vector` P50 | `t_rerank` P50 | TTFT P95 | E2E P95 | prompt_tokens/题 | $/query | 进程 RSS |
|---|---|---|---|---|---|---|---|---|
| baseline | … | … | … | … | … | … | … | … |
| rerank-on | … | … | … | … | … | … | … | … |

**表 C：显著性（配对检验）**

| 对比 | 指标 | baseline 均值 | variant 均值 | Δ | 95% CI | p 值 | 是否显著 |
|---|---|---|---|---|---|---|---|
| rerank-on vs baseline | nDCG@4 | … | … | +x.xx | [a,b] | <0.05? | ✅/❌ |

**图：帕累托前沿（质量 vs 时延）**——把每个变体画成 (E2E P95, nDCG@4) 的点，靠"左上"的（又快又准）为优。这张图能直观回答"多花 0.8s rerank 换来多少 nDCG"，是面试讲解的杀手锏。

> **数字必须实测填充**：本方案坚决不预制"假数据"。表内 `…`/`0.xx` 必须由第 7.4 流程在真实环境跑出。简历/报告中引用的任何"提升 X%"，都应能指向某次 Experiment 的 traceId 与报告文件。

### 7.6 "提速 X%" 的严谨口径

声称性能提升时必须交代清楚：

1. **测的是哪个阶段**：是 TTFT 还是 E2E？是检索还是生成？（分阶段归因，见 4.5）
2. **统计量**：P50 还是 P95？只看均值会误导。
3. **样本量**：多少题 × 多少次重复。
4. **是否去冷启动**：首轮含模型加载的时延要剔除或单列。
5. **并发条件**：单请求还是 N 并发？（吞吐指标必须标并发度）
6. **硬件**：CPU 型号、内存、是否 GPU。
7. **质量是否等价**：若"提速"以质量下降为代价，必须同时报告质量指标变化。

> 反面教材："我们优化后快了 50%" 但没说是 P50 还是 P95、没去冷启动、没提质量是否下降——这种数字经不起追问。方案要求每个性能结论都附"阶段 + 统计量 + 样本 + 硬件 + 质量对照"。

### 7.7 三个可执行的样板实验（照此即可产出数据）

**样板实验 1：rerank on/off（效果 vs 成本）**
- 目的：量化 rerank 的价值与代价。
- 做法：`baseline`(default) vs `rerank-on`，其余全冻结。
- 预期观测：nDCG@4 / Recall 提升（尤其 T7 抗干扰）、`t_rerank` 增加、RSS 上升。
- 产出：表 A/B/C 各一行 + 帕累托图两点。

**样板实验 2：topN 参数扫描（Recall vs 上下文成本）**
- 目的：找"召回收益递减、token 成本激增"的拐点。
- 做法：topN ∈ {2,4,6,8,10}，画 Recall@k 与 prompt_tokens 随 topN 的曲线。
- 产出：双轴折线图（Recall 与 token 成本），标注推荐工作点。

**样板实验 3：代码级优化（E1~E5 任选）**
- 目的：证明代码优化"质量不降、性能提升"。
- 做法：`code-opt` 前后两版，同题集配对跑。
- 产出：质量表（确保无显著下降）+ 性能表（时延/RSS 下降 X%，附显著性）+ 结论。

### 7.8 防"假提升"陷阱清单（自查用）

| 陷阱 | 表现 | 规避 |
|---|---|---|
| 语料/题集变了 | 拿新题集对比旧基线 | 校验语料指纹与 dataset 版本一致 |
| 冷启动污染 | 首轮慢被算进均值/或首轮快被算入 | 预热 + 每轮重复取中位数 |
| 缓存命中 | 重复 query 命中缓存导致"变快" | 每轮清缓存，或固定是否启用缓存 |
| 过拟合 test | 反复根据 test 调参 | 调参只看 dev，结论只看 test |
| judge 漂移 | 换了 judge 模型/prompt 导致分虚高 | 冻结 judge 版本，变更即重跑对齐集 |
| 样本不足 | 30 题切片得出"显著提升" | 报告样本量与置信区间，切片结论标注"参考" |
| 并发干扰 | 压测时其他进程抢 CPU | 独立评测机、锁频/记录负载 |
| 幸存者偏差 | 只报成功题 | 全量报告，含失败样例分析 |

---

## 第 8 章 评测自动化与回归测试

> 评测的价值在于"持续"。一次性报告只能证明"某个版本还行"，只有把它变成 CI 门禁与夜间巡检，才能防止"改 A 功能悄悄弄坏了 B 场景"。本章设计三层自动化，并给出与仓库现有 CI（`run-tests.yaml` / `lint.yaml`）无缝衔接的落地方案。

### 8.1 现状与目标

- **现有 CI**：`.github/workflows/run-tests.yaml` 在 PR（改 `server/**` 或 `collector/**`）时跑 `yarn setup:envs && yarn prisma:setup && yarn test`（根 `jest`，当前约 100 个测试文件）；`lint.yaml` 跑 lint。
- **缺口**：没有"RAG 质量"这一层——单测再绿，也不能保证检索变差/回答变差。
- **目标**：在不动现有单测体系的前提下，**新增一条独立的评测流水线**，实现三层自动化：

| 层级 | 触发时机 | 内容 | 耗时/成本 | 归入 |
|---|---|---|---|---|
| **T1 单测层** | 每次 PR | 评分器纯函数、指标计算、tracing 契约 | 秒级、0 成本 | 现有 `yarn test` |
| **T2 快速回归层** | 每次 PR（改动 RAG 相关路径时） | 小语料 + 确定性指标 + 少量 LLM-judge 抽检 | 分钟级、低 | 新 workflow |
| **T3 全量回归层** | 夜间 / 发版前 | 大语料 + 全量 LLM-judge + 性能压测 | 十分钟+、中高 | 新 workflow（nightly） |

### 8.2 与现有 jest 体系的关系（关键，避免把 CI 拖慢）

- 根 `jest.config.cjs` 的 `testPathIgnorePatterns` 仅忽略 `node_modules`，会把所有 `__tests__/**/*.js` 都跑。
- **因此**：慢的评测脚本（会调 LLM/embedding、灌库）**绝不能**放在 `__tests__` 下，否则 `yarn test` 会变慢且要求外部 API。
- 分工：
  - **T1 纯函数**（`recallAtK`、`ndcgAtK`、`isRefusal`、`aggregate` 等）放在 `server/__tests__/evals/`，随 `yarn test` 秒级跑。
  - **T2/T3 评测 harness** 放 `evals/harness/`，用独立命令 `node evals/harness/run.js --suite=quick` 执行，不进 `yarn test`。

### 8.3 T1：评分器与埋点的单元测试

确定性评分器是"评测系统的地基"，必须像业务代码一样有单测（这本身也是面试加分项——证明你连"评测工具"都做了测试）。

```js
// server/__tests__/evals/retrieval.test.js
const { recallAtK, ndcgAtK, mrr, hitAtK } = require("../../../../evals/evaluators/retrieval");

describe("retrieval metrics", () => {
  const gold = new Set(["c1", "c2"]);
  it("recall@k counts hits over gold size", () => {
    expect(recallAtK(["c1", "x", "c2"], gold, 2)).toBeCloseTo(0.5);
    expect(recallAtK(["c1", "c2", "x"], gold, 2)).toBeCloseTo(1.0);
  });
  it("hit@k is 1 if any gold in top-k", () => {
    expect(hitAtK(["x", "c1"], gold, 1)).toBe(0);
    expect(hitAtK(["x", "c1"], gold, 2)).toBe(1);
  });
  it("mrr uses first relevant rank", () => {
    expect(mrr(["x", "c2", "c1"], gold)).toBeCloseTo(1 / 2);
  });
  it("ndcg penalizes relevant items ranked lower", () => {
    const perfect = ndcgAtK(["c1", "c2"], gold, 2);
    const worse = ndcgAtK(["x", "c1", "c2"], gold, 2);
    expect(perfect).toBeCloseTo(1.0);
    expect(worse).toBeLessThan(perfect);
  });
  it("empty gold yields 0 (no false credit)", () => {
    expect(recallAtK(["c1"], new Set(), 3)).toBe(0);
  });
});
```

**埋点契约测试**（T1 层，保证 tracing 不改变行为且有必需属性）：
- mock tracer，断言 `withSpan` 在 `EVAL_TRACING_ENABLED!=="true"` 时**直通**（返回 fn 结果、无额外开销）。
- 断言开启时 `performSimilaritySearch` 包装后仍返回原结构（`contextTexts/sources/message` 不变）——**行为等价性**是埋点可上线的底线。
- 断言脱敏：span 属性中不含 API Key、不含超长全文。

### 8.4 T2/T3：评测回归与质量门禁

#### 8.4.1 基线快照（Baseline Snapshot）

每次"正式基线"产出一份冻结快照（与语料/题集/模型指纹绑定）：

```json
{
  "snapshot_id": "baseline-2026-12-02",
  "corpus_id": "multi-domain-8-v1",
  "dataset_version": "rag-eval-v1",
  "config": { "topN": 4, "similarityThreshold": 0.25, "vectorSearchMode": "default", "chunkSize": 500 },
  "embedding_model": "Xenova/bge-small-zh-v1.5",
  "llm_model": "glm-5.3-flash",
  "metrics": {
    "recall_at_4": 0.72, "ndcg_at_4": 0.66, "context_recall": 0.78,
    "faithfulness": 0.86, "correctness": 0.75, "refusal_accuracy": 0.91,
    "over_refusal_rate": 0.08, "ttft_p95_ms": 2400, "e2e_p95_ms": 12000
  }
}
```

#### 8.4.2 门禁规则（Gate Rules）

回归判定不是"任意指标下降就 fail"，而是"关键指标显著下降超过容差才 fail"。容差吸收评测随机噪声：

| 指标 | 方向 | 容差 ε | 判定 |
|---|---|---|---|
| nDCG@4 / Recall@4 | 越高越好 | 绝对 0.03 | 下降 > ε 且统计显著 → FAIL |
| Context Recall | 越高越好 | 绝对 0.03 | 同上 |
| Faithfulness | 越高越好 | 绝对 0.03 | 同上 |
| Correctness | 越高越好 | 绝对 0.03 | 同上 |
| 拒答正确率 | 越高越好 | 绝对 0.05 | 同上 |
| 过度拒答率 | 越低越好 | 绝对 0.05 | 上升 > ε 且显著 → FAIL |
| TTFT P95 / E2E P95 | 越低越好 | +15% | 上升 > 15% 且显著 → WARN/FAIL |
| 硬错误率（异常/空堆栈） | 越低越好 | 0 | 任何新增硬错误 → FAIL |

```js
// evals/harness/gate.js（示意）
function evaluateGate({ baseline, current, stats }) {
  const fails = [];
  for (const [key, rule] of Object.entries(GATE_RULES)) {
    const delta = current.metrics[key] - baseline.metrics[key];
    const worse = rule.direction === "up" ? -delta : delta; // 正值=变差
    if (worse > rule.epsilon && stats.isSignificant(key)) {
      fails.push({ key, baseline: baseline.metrics[key], current: current.metrics[key], delta, rule });
    }
  }
  return { pass: fails.length === 0, fails };
}
```

> **"显著"与"容差"并用**：只看容差会把噪声当回归；只看显著性会把微小但真实的退化放过。企业级门禁两者都要。样本量小的切片（如 T7）只降级为 WARN，不阻断合并。

#### 8.4.3 快 vs 全（Suite 分层）

| Suite | 语料 | 题量 | 评分 | 用途 |
|---|---|---|---|---|
| `quick` | corpus-full-v2 | regression-smoke（约 40） | 确定性指标全量 + LLM-judge 抽 10 题 | PR 门禁（快） |
| `full` | corpus-full-v2 | Hidden 40 + Regression-full 120 | 全部 LLM-judge + 性能压测 | nightly（全） |

### 8.5 GitHub Actions 集成（新 workflow 示例）

参照现有 `run-tests.yaml` 的结构与 Node 24 环境，新增 `rag-eval.yaml`：

```yaml
name: RAG eval regression
on:
  pull_request:
    paths: ["server/utils/chats/**", "server/utils/vectorDbProviders/**", "server/utils/TextSplitter/**", "evals/**"]
  schedule:
    - cron: "0 3 * * *"        # 每晚全量（T3）
  workflow_dispatch: {}         # 手动触发

jobs:
  quick-eval:
    if: github.event_name == 'pull_request'
    runs-on: ubuntu-latest
    timeout-minutes: 30
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with: { node-version: '24' }
      - name: Install deps
        run: yarn install --frozen-lockfile && cd server && yarn install --frozen-lockfile
      - name: Setup env & prisma
        run: yarn setup:envs && yarn prisma:setup
      - name: Warm reranker/embedding cache
        uses: actions/cache@v4
        with: { path: server/storage/models, key: rerank-model-v1 }
      - name: Run quick eval
        env:
          OPENAI_API_KEY: ${{ secrets.OPENAI_API_KEY }}   # 或改用本地 Ollama
          PHOENIX_COLLECTOR_ENDPOINT: ${{ secrets.PHOENIX_ENDPOINT }}
          EVAL_TRACING_ENABLED: "true"
        run: node evals/harness/run.js --suite=quick --variant=pr
      - name: Gate check
        run: node evals/harness/gate.js --baseline evals/baselines/baseline.json --current evals/reports/latest.json
      - name: Upload report
        if: always()
        uses: actions/upload-artifact@v4
        with: { name: rag-eval-report, path: evals/reports/ }
```

> **成本控制要点**：PR 只跑 `suite=quick`（regression-smoke 约 40 题，LLM-judge 仅抽检），把 token 成本压到可接受；全量 LLM-judge 与压测放 nightly。若不便在 CI 用云 API，可用本地 Ollama + 本地 embedding（仓库已支持 `EmbeddingEngines/ollama`、`localAi` 等）实现零外部依赖回归。

### 8.6 触发矩阵

| 触发 | T1 单测 | T2 quick | T3 full | 说明 |
|---|---|---|---|---|
| 改评分器/指标函数 | ✅ 必跑 | — | — | `yarn test` |
| 改检索路径（chats/vectorDb/TextSplitter） | ✅ | ✅ | — | PR 门禁 |
| 普通前端/无关改动 | ✅（如涉及） | — | — | 不触发评测，省成本 |
| 合并到主干 | ✅ | — | ✅ | 主干质量守护 |
| 夜间 | — | — | ✅ | 趋势巡检 |
| 发版前 | ✅ | ✅ | ✅ | 发布门禁 |

### 8.7 "评测的稳定性"（Flaky 治理）

评测比单测更容易 flaky（LLM 非确定性、并发、浮点）。治理手段：

1. **确定性优先**：能用确定性评分器的不上 LLM-judge；LLM 一律 `temperature=0`。
2. **多次取多数**：关键判定用 3 次采样多数投票（majority vote），减少单次抖动。
3. **固定种子/环境**：固定 `topN/threshold/chunk` 配置；评测机独占，避免 CPU 争抢影响时延。
4. **重试而非盲信**：单题异常（网络/超时）允许 1 次重试，仍失败记为 error（不等于答错），error 率纳入门禁（超过阈值即 FAIL，防止"用报错逃避评分"）。
5. **隔离**：每个 variant 独立命名空间/独立 DB，避免上一轮残留污染下一轮。
6. **区分 error 与 wrong**：异常 ≠ 答错，二者分开统计（error 率高是工程问题，wrong 率高是质量问题），报告分别列示。

### 8.8 评测报告与趋势

- 每次 run 产出 `evals/reports/<variant>__<commit>.md/json`：含第 7.5 的三张表 + 与基线 diff + 失败样例（题号、期望、实际、检索到的 chunk）。
- PR 评论自动贴"门禁结论 + 关键指标 diff 表"（用 `gh api` 或 action 评论），让评审一眼看到"这次改动有没有把质量弄坏"。
- 趋势：把每次 nightly 的指标写回 Phoenix 或时序存储，画指标随 commit 的漂移曲线，提前发现"温水煮青蛙"式退化。

---

## 第 9 章 实施路线图、里程碑与交付物

> 本章把前面八章"工程化"成一条可执行的推进路径。每个阶段都有明确的**交付物**与**完成标准（DoD）**，确保"做完一步可验证、可展示"。

### 9.1 分阶段路线（按依赖顺序，非按时间）

#### Phase 0：评测基础设施搭建
- **目标**：跑通"Phoenix 能收到一条 RAG trace"的最小闭环。
- **任务**：起 Phoenix；新增 `evals/` 目录；接入 OTEL（第 5 章），用一个手动脚本触发一次检索并在 Phoenix UI 看到 span 树。
- **交付物**：`evals/harness/tracing.js`、Phoenix 本地实例、一条可见 trace 截图。
- **DoD**：能在 Phoenix 中看到 `retrieval.similarity_search` 及其耗时、候选。

#### Phase 1：正式语料库 v2 重建 + 数据集 formal-v3.0（240 题基线）
- **目标**：先按质量规则重建 400 篇正式语料（corpus-full-v2，新 corpus_id），再按 V3 架构产出 200 正式题 + 40 鲁棒性题（共 240 题）的正式评测集；旧 corpus-full 及派生数据/workspace 已删除。
- **任务**：生成簇级实体/数值/版本账本 → 用 `corpus-doc-generate.v1` 逐篇生成 400 篇（8 领域 × 50；格式 103/88/53/156）→ 程序校验 + `corpus-doc-audit.v1` 独立审计 + 抽检 ≥30% → 真实灌库冻结新 `corpus_id`；选出 80 篇出题文档池（8 领域 × 10 篇）；抽知识卡（chunk 级 claim，无 quote）；混合出题 200 题（T1 32 / T2 28 / T3 40 / T4 22 / T5 20 / T6 18 / T7 16 / T8 14 / T9 10）；validator v3 语义门（含 T1 范围歧义门）与去重；judge-question v1 / judge-answer v2 校准 20 题；按文档 20/60/20 划分 Dev 40 / Regression-full 120 / Hidden 40（Regression-smoke 约 20）；独立鲁棒性 40 题（6 场景 8/8/8/6/6/4）。
- **交付物**：`evals/corpus-full/planning/corpus-generation-rules.md`、`prompts/corpus-doc-generate.v1.md`、`corpus-doc-audit.v1.md`；新语料（本地数据，gitignore）；`evals/datasets/corpus-full-<new_id>/qset-v3-formal/`（四分集 + dataset-version + README + QC 报告）+ 鲁棒性 suite + 知识卡/校验/校准记录 + Phoenix Dataset 五个。
- **DoD**：语料 v2 400 篇程序校验 0 ERROR、AI 审计 ERROR 0、人工抽检 ≥30% 且准确率 ≥95%、完全重复 0、无实体/数值/日期/版本/占位符错误；T1–T9 精确 32 / 28 / 40 / 22 / 20 / 18 / 16 / 14 / 10；8 领域 × 25；难度 60 / 100 / 40；T3 子类型 10/15/5/10；T7 五类 5/3/3/2/3；V3 Schema strict 0 ERROR、无 quote/evidence_quotes、key_facts 双向一致；鲁棒性 40 六场景 8/8/8/6/6/4；双 LLM agreement + 人工仲裁记录；Dev/Regression/Hidden 40/120/40 且文档无重叠；Phoenix Dataset 可读。

#### Phase 2：评分器与基线
- **目标**：能对题集打出一套完整指标。
- **任务**：实现确定性评分器（第 6.2）+ LLM-judge（第 6.3）；在黄金对齐集上校准 judge（κ/Spearman）；跑 `baseline` 得到基线快照。
- **交付物**：`evals/evaluators/*`、`evals/baselines/baseline.json`、基线报告。
- **DoD**：所有指标可复现（重跑差异在容差内）；judge 与人工一致率达目标；基线快照入库。

#### Phase 3：版本对比实验
- **目标**：产出第一批"效果 vs 成本"数字。
- **任务**：按第 7 章跑样板实验 1（rerank on/off）、实验 2（topN sweep）、实验 3（一个代码级优化）；做显著性检验。
- **交付物**：对比报告（表 A/B/C + 帕累托图）、每实验的 traceId 索引。
- **DoD**：每个结论都附"阶段 + 统计量 + 样本 + 硬件 + 质量对照"；至少一个优化产出"质量不降、性能提升"的可验证结论。

#### Phase 4：自动化与回归
- **目标**：评测进入 CI，能挡回归。
- **任务**：实现 quick/full 两套 suite（第 8 章）；写 gate 脚本与基线对比；新增 `rag-eval.yaml` workflow；T1 单测并入 `yarn test`。
- **交付物**：`evals/harness/run.js`、`gate.js`、CI workflow、PR 自动评论。
- **DoD**：一次人为制造的"质量退化"能被门禁拦截；PR 上能看到指标 diff。

#### Phase 5：v1.1 扩展与固化
- **目标**：在 formal-v3.0（240 题）基线上，从"能跑"到"可靠、可复用、可扩展"。
- **任务**：在 formal-v3.0 之外扩展 Agent 任务（工具调用/多步规划）、跨 workspace 安全测试、可选 corpus-large；nightly 全量 + 趋势曲线；补 judge 校准文档、失败样例库；沉淀成团队可复用的评测 SOP。
- **交付物**：v1.1 扩展题集、全量基线与趋势看板、评测 SOP 文档、可复现的一键脚本。
- **DoD**：新同学按 SOP 能在一天内复现任意一次历史实验；扩展有独立版本号且不与 formal-v3.0 混比。

### 9.2 交付物清单（Deliverables）

| 类别 | 交付物 | 对应章节 |
|---|---|---|
| 文档 | 本评测方案（RAG_EVAL_PLAN.md） | 全篇 |
| 数据 | 语料库 + 评测题集（JSONL）+ 语料指纹 | 第 3 章 |
| 代码-评测 | 评分器、指标函数、harness、gate 脚本 | 第 6、7、8 章 |
| 代码-埋点 | tracing 初始化与链路包装（默认关闭） | 第 5 章 |
| 报告 | 基线报告、对比实验报告、趋势看板 | 第 4、7、8 章 |
| CI | `rag-eval.yaml` + `yarn test` 内的评分器单测 | 第 8 章 |
| 资产 | Phoenix Dataset / Experiment / Trace 留存 | 第 5 章 |
| 规范 | 标注 SOP、judge 校准记录、防坑清单 | 第 3、6、7 章 |

### 9.3 角色与职责（企业级视角，个人项目可一人多角）

| 角色 | 职责 |
|---|---|
| 评测负责人 | 定指标口径、把关实验设计、审核结论 |
| 标注员 / 标注器 | 人工造题与标注 gold；两个独立 LLM 交叉标注并计算一致性（单人项目以 LLM–LLM + 人工仲裁替代人类双人 κ） |
| 评测工程师 | 实现 harness、埋点、评分器、CI |
| 领域专家 | 裁定争议题、确认"什么算正确" |
| 评审/面试官（外部视角） | 用第 10 章清单挑战结论的可信度 |

### 9.4 总验收标准（Definition of Done）

1. 能在 Phoenix 中下钻任意一次请求的完整 span 树，并解释每个阶段的耗时与召回。
2. 能对任意两个版本（variant）产出带显著性检验的对比报告。
3. 关键指标（Recall/nDCG/Faithfulness/Correctness/拒答）都有确定性或已校准的评分器。
4. 评测可通过 CI 自动挡回归，PR 上可见指标 diff。
5. 所有对外声称的"提升 X%"都能追溯到具体 Experiment 与 traceId。
6. 全流程可被第三人按 SOP 复现。

---

## 第 10 章 风险、合规、局限与附录

### 10.1 风险登记表（Risk Register）

| 编号 | 风险 | 影响 | 缓解措施 |
|---|---|---|---|
| R1 | LLM-judge 与人工不一致，评分失真 | 结论不可信 | 黄金对齐集 + κ/Spearman 校准 + 版本冻结（6.4） |
| R2 | 评测集过拟合（反复按 test 调参） | 报告虚高、泛化差 | Dev/Regression/Hidden 严格隔离（3.8） |
| R3 | 语料/配置漂移导致不可比 | 版本对比无效 | 语料指纹 + 配置快照 + trace 记录（5.6.3/7.1） |
| R4 | 外部 API（LLM/embedding）成本与限流 | 评测跑不动/超支 | quick/full 分层、本地模型兜底、缓存（8.5） |
| R5 | 评测 flaky（LLM 非确定性、并发） | 门禁误报 | 温度 0、多次多数投票、独占机器、error≠wrong（8.7） |
| R6 | 埋点拖慢/影响生产 | 违背最小改动原则 | 默认关闭、采样、包装不改业务主干（5.6/5.8） |
| R7 | PII/敏感数据进入 trace 或外发 judge | 合规风险 | 脱敏、截断、哈希、私有 judge（10.2） |
| R8 | 样本量不足却下"显著"结论 | 结论不可靠 | 报告样本量/CI，切片标注"仅供参考"（3.9/4.9） |
| R9 | 只用单一领域，结论不泛化 | 外推性差 | 多领域 + L1–L6 分层验证（3.2） |
| R10 | 评测脚本自身有 bug 导致假分 | 全盘失真 | 评测器亦写单测 + 元评测（8.3/10.3） |

### 10.2 合规与伦理

- **数据隐私**：评测语料采用"真实领域 + 虚构内容"（无 PII、无第三方 license），不外发真实企业数据；trace 中禁止出现 API Key、用户令牌、个人隐私字段；对回答/文档可截断或哈希。
- **judge 数据外发**：若用云 LLM 做 judge，需确认数据可外发；敏感场景改用本地模型 judge。
- **评测诚信**：**不制造、不预填虚假性能数字**；所有指标由实跑产生并可追溯；失败样例必须如实报告（含"回填污染""拒答把可回答题也拒了"等负面结果）。这是评测工作的底线，也是求职时最能体现职业素养的点。
- **许可**：引入的第三方评测数据集需检查 license，遵守其引用要求。

### 10.3 已知局限与诚实声明

一份可信的评测方案必须主动声明边界，而不是宣称"万能"：

1. **离线 ≠ 线上**：离线题集的分布与真实用户提问存在差异；离线提升不必然等于线上体验提升（需 A/B 上线验证）。
2. **虚构语料 ≠ 真实企业知识库**：多领域虚构语料虽覆盖跨域干扰，仍不等于真实行业语料；跨行业泛化需更多领域/真实语料验证。
3. **judge 偏差**：LLM-judge 存在长度/位置/自我偏好等偏差，已缓解但未消除；结论在"高一致率"前提下才可信。
4. **样本量限制**：细粒度切片（如 T7 仅数十题）的差异只作趋势参考，不下强结论。
5. **性能数据的机器依赖**：时延强依赖硬件与负载，报告必须标明环境，不可跨机器直接比较。
6. **"正确"的定义有主观性**：key_facts 的拆解粒度会影响正确性分数，需以标注规范固定。

### 10.4 附录 A：目录结构与命令速查

```
anything-llm/
├─ RAG_EVAL_PLAN.md                 # 本方案
└─ evals/
   ├─ datasets/<corpus_id>/*.jsonl  # 题集（第 3 章）
   ├─ evaluators/                   # 评分器（第 6 章）
   │  ├─ retrieval.js
   │  ├─ refusal.js
   │  ├─ faithfulness.js
   │  ├─ correctness.js
   │  └─ context.js
   ├─ harness/                      # tracing + 执行器 + 门禁（第 5/7/8 章）
   │  ├─ tracing.js
   │  ├─ run.js
   │  └─ gate.js
   ├─ baselines/baseline.json       # 基线快照
   └─ reports/                      # 产出的报告
```

常用命令（示意）：

```bash
# 起 Phoenix
docker run -d -p 6006:6006 -p 4317:4317 arizephoenix/phoenix:latest

# 跑快速回归（PR 级）
EVAL_TRACING_ENABLED=true node evals/harness/run.js --suite=quick --variant=pr

# 跑全量
EVAL_TRACING_ENABLED=true node evals/harness/run.js --suite=full --variant=nightly

# 门禁判定
node evals/harness/gate.js --baseline evals/baselines/baseline.json --current evals/reports/latest.json

# 评分器单测（随既有测试体系）
yarn test -- server/__tests__/evals
```

### 10.5 附录 B：术语表

| 术语 | 含义 |
|---|---|
| RAG | Retrieval-Augmented Generation，检索增强生成 |
| Chunk | 文档切分后的文本片段（本仓库默认 chunkSize=1000；评测语料按 bge 窗口校准为 500） |
| topN | 检索返回的结果条数（默认 4） |
| similarityThreshold | 相似度阈值，低于则丢弃（默认 0.25） |
| rerank | 对候选集用 CrossEncoder 精排（本仓库 Xenova/ms-marco-MiniLM-L-6-v2） |
| searchLimit | rerank 前拉取的候选数上限（min(50, max(10, topN, ceil(total*0.1)))） |
| fillSourceWindow | 历史引用回填（补齐上下文，只进 context 不进展示 sources） |
| Recall@k / nDCG@k / MRR | 检索排序质量指标 |
| Faithfulness | 忠实度，回答事实能否被上下文支撑 |
| LLM-as-judge | 用 LLM 作为评分器 |
| Phoenix | Arize 开源 LLM 可观测与评测平台 |
| OpenInference | 面向 LLM 的 span 语义约定（RETRIEVER/LLM/EMBEDDING…） |
| OTLP | OpenTelemetry Protocol，Phoenix 的接入协议 |

### 10.6 附录 C：参考标准与工具

- **Arize Phoenix**：开源 LLM tracing / dataset / experiment / evaluator 平台（自托管，OTLP 接入）。
- **OpenInference**：LLM 应用的可观测语义约定（span kind、retrieval.documents 等）。
- **OpenTelemetry**：通用可观测标准（span/metric/trace），Phoenix 基于它。
- **RAGAS 类指标范式**：Faithfulness / Answer Relevance / Context Precision / Context Recall 的经典定义与判定思路。
- **信息检索经典指标**：Recall@k、Precision@k、MRR、nDCG@k、MAP。

> 引用这些是为了说明"指标不是自创"，而是建立在业界共识之上——面试时被问"你的指标依据是什么"，可答"检索侧用 IR 经典指标，生成侧用 RAGAS 范式 + LLM-judge 校准"。

### 10.7 附录 D：简历与面试口径（求职导向）

#### D.1 简历项目条目（可裁剪成一到两条）

> **AnythingLLM RAG 检索评测系统**（个人项目 / 开源项目评测实践）
> - 基于 **Arize Phoenix + OpenTelemetry(OpenInference)** 为 AnythingLLM 的 RAG 检索链路搭建端到端可观测与评测体系，覆盖 embedding → 向量检索 → rerank → 上下文回填 → 生成的完整 span 树。
> - 设计覆盖 **8 个互不相关领域（两层领域结构、pdf/docx/xlsx/md 四种真实文档格式）** 的 **T1–T9 九类评测题集**（事实/语义/多跳/表格/摘要/多轮/拒答/抗干扰/版本时效）与 **五层指标体系**（检索 Recall/nDCG/MRR、上下文 Precision/Recall、生成忠实度/正确性/引用、性能 TTFT/P95、端到端成功率）。
> - 建立"**确定性评分器优先 + LLM-judge 校准（κ/Spearman）**"的评分体系，并用**受控单变量 + 配对显著性检验**完成 rerank on/off、topN 扫描、代码级优化等版本对比实验，产出可追溯的质量-时延帕累托数据。
> - 将评测接入 **CI 回归门禁**（quick/full 分层、基线快照 + 容差 + 显著性判定），实现改动对 RAG 质量的自动防退化。

#### D.2 面试高频追问与回答要点

| 追问 | 回答要点（对应章节） |
|---|---|
| 你怎么定义"回答是对的"？ | 四条件：事实覆盖 key_facts + 有据（上下文支撑）+ 无冲突错误 + 引用正确（1.4/6.6） |
| 检索质量怎么量化？ | 用 gold_chunk 算 Recall@k/nDCG@k/MRR；注意要记录 rerank 前候选才能算准排序（4.2/5.5） |
| LLM-judge 凭什么可信？ | 黄金对齐集 + κ/Spearman 校准 + 偏差缓解 + 版本冻结（6.4） |
| 怎么证明改动真有提升？ | 单变量 + 配对比较 + bootstrap/McNemar 显著性 + 质量与成本同报（7.1/7.6） |
| rerank 值不值？ | 用帕累托图：nDCG 提升 vs `t_rerank`/RSS 成本，给出工作点建议（7.7） |
| 回填会不会帮倒忙？ | 用 T6 追问准确率 vs "旧文档污染率"双向度量，A/B 回填 on/off（2.3/4.3） |
| 评测怎么进 CI 不拖慢、不烧钱？ | 三层分层：T1 单测随 yarn test；T2 quick（小语料+确定性+judge抽检）PR 跑；T3 full nightly（8.1/8.5） |
| 评测自己会不会错？ | 评测器亦写单测 + 元评测（judge 与人工对齐）+ error≠wrong 分开统计（8.3/8.7/10.1） |
| 为什么用这个相似度换算？ | `distanceToSimilarity` 把正交/反向压到 0，防止不相关越阈；可做归一化对照实验（2.2） |
| 数据从哪来、会不会泄漏答案？ | 8 个互不相关领域（pdf/docx/xlsx/md 四种格式）的虚构语料 + 人工精标 + LLM 合成去泄漏检测 + 双 LLM 交叉 κ + 人工仲裁（3.2/3.5） |

#### D.3 一句话电梯陈述

> "我给 AnythingLLM 的 RAG 做了一套可观测可回归的评测系统：用 Phoenix 把每次检索的召回、rerank、回填、生成全程 trace 下来，配一套分类型题集和多层指标，再用受控对比实验量化'改一个参数/换一个模型'到底让质量和时延变化多少，最后接进 CI 防止悄悄退化。"

### 10.8 变更记录

| 版本 | 日期 | 变更 |
|---|---|---|
| v2.2 | 2026-12-17 | 规模按方案 A 整体砍半控制成本：语料 corpus-full-v2 800 → 400 篇（8×50；格式 103/88/53/156；每领域 10 簇 × 5 篇），出题文档池 160 → 80 篇（8×10；其余 320 篇作检索干扰），正式题 400 → 200（8×25；T1 32/T2 28/T3 40/T4 22/T5 20/T6 18/T7 16/T8 14/T9 10；难度 60/100/40），鲁棒性 100 → 40（6 场景 8/8/8/6/6/4），分集 Dev 40 / Regression-full 120 / Hidden 40（smoke 约 20），judge 校准 40 → 20 题；总评测案例 500 → 240 |
| v2.1 | 2026-12-17 | 旧 corpus-full 800 篇质量抽查不通过并全量删除（含派生 chunks/知识卡/pilot 题集/artifacts/workspace）；正式语料改为按规则重建 corpus-full-v2（800 篇，新 corpus_id）：Cluster Ledger 驱动 + AI 生成/独立审计 prompt + 程序校验 + 人工抽检，D1–D8 专项约束（实体命名、数值复算、日期合法、版本四处一致、API 状态码、禁止重复/换名克隆/占位残留）；新增 `corpus-generation-rules.md`、`corpus-doc-generate.v1.md`、`corpus-doc-audit.v1.md`；计划阶段重排为 P0–P8（P2 语料重建、P3 选样+知识卡） |
| v2.0 | 2026-12-17 | pilot-v3.0 最小闭环完成并沉淀：正文第 3 章改为 V3 架构（知识卡 → 混合出题 → validator v3 语义门 → judge 校准 → 真实 RAG 实测），取消 `claim.quote` / `evidence_quotes`，证据以 chunk 原文为准、`key_facts` 结构化；正式题量由 1,000 缩减为 **400 正式 + 100 鲁棒性 = 500**（8 领域 × 50；T1 64/T2 56/T3 80/T4 44/T5 40/T6 36/T7 32/T8 28/T9 20；难度 120/200/80；Dev/Regression/Hidden 80/240/80；Regression-smoke 约 40）；出题文档池 160 篇（8×20），语料仍为冻结的 corpus-full 800 篇/8,613 chunks；吸收 pilot 教训（T1 范围限定门、T5 证据跨度与 topN 对齐、T6 query rewrite、D6 英文检索、max_tokens≥8192、judge-answer v2 的 gold evidence/retrieved context 分离与引用拆分）；清理 corpus-small、qset-v1/v2、Schema v1/v2 与旧文档/旧工具/旧数据 |

---

> **结语**：本方案的每一章都可独立执行、独立验收；建议按第 9 章 Phase 0→5 推进，每完成一个 Phase 就用第 7 章的方法产出一次可展示的结论。评测工程的价值不在"报告多漂亮"，而在"结论经得起追问、过程能被复现"。
