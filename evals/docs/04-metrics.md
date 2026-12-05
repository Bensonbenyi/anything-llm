> 所属：[AnythingLLM RAG 评测方案](../README.md) ｜ 上一章：[第 3 章 评测数据集与题集设计](03-dataset-design.md) ｜ 下一章：[第 5 章 可观测性与 Trace 设计（含 Arize Phoenix 接入）](05-observability-tracing.md)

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

记：`R` = 本次返回的相关 chunk 集合（由 Gold 集合（`primary_gold_chunk_ids` + `alternative_gold_chunk_ids`，v1.0 含 `evidence_groups`）与系统返回的 `sources[].id` 求交），`A` = 系统实际返回的 chunk 集合，`G` = gold 相关 chunk 集合，`k` = 返回条数上限（普通检索为 `topN`，默认 4；rerank 候选为 `searchLimit`，10–50）。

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
- gold 来自题集的 `primary_gold_chunk_ids` / `alternative_gold_chunk_ids` / `evidence_groups`（Schema v2）；兼容并集为 `gold_chunk_ids`。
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
| Recall@k / nDCG@k / MRR | Gold 集合（primary / alternative / evidence_groups）+ 返回 chunk 顺序 | `retrieval.*` span 的 `candidates`/`selected` + dataset gold | 确定性 |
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

