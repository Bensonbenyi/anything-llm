> 所属：[AnythingLLM RAG 评测方案](../README.md) ｜ 上一章：[第 0 章 文档定位与阅读指南](00-document-guide.md) ｜ 下一章：[第 2 章 被测系统架构与可评测点拆解](02-system-architecture.md)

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

