# 阶段 04 基线评测报告（formal-v3-robustness / baseline）

> 生成时间：2026-12-18T06:58:18.949Z ｜ run_id：`p4-baseline-robustness-20261218` ｜ suite：`formal-v3-robustness` ｜ variant：`baseline`
> 语料：`corpus-robustness-32bb3efd4807` ｜ 题集：`formal-v3.0` / `qset-v3-formal-1` ｜ commit：`6daa18bd4a4a292389459666b7d1e4d96da6e44f`

## 1. 运行概况

- 题量：40；成功（ok）：40；error：0（error_rate=0）
- judge 错误：0（judge_error_rate=0）；error 与 wrong 分开统计，error 不进入质量指标分母
- 生成模型：`glm-5.3-flash`（temperature=1.0）；judge：`glm-4-flash`（temperature=0）
- 配置：topN=4、similarityThreshold=0.25、vectorSearchMode=default、chunk=500/20
- Phoenix Experiment：`baseline__formal-v3-robustness__20261218`（experiment_id=`RXhwZXJpbWVudDoy`，dataset_id=`RGF0YXNldDo2`，runs=40，evaluations=984）
- Phoenix UI：http://localhost:6006/datasets/RGF0YXNldDo2/experiments/RXhwZXJpbWVudDoy

## 2. 五层指标总览（均值 + 95% bootstrap CI）

| 层 | 指标 | n | 均值 | 95% CI | 备注 |
|---|---|---:|---:|---|---|
| L1 检索 | hit_at_k | 32 | 0.4063 | [0.25, 0.5938] |  |
| L1 检索 | recall_at_k | 32 | 0.2917 | [0.1641, 0.4453] |  |
| L1 检索 | precision_at_k | 32 | 0.1016 | [0.0625, 0.1484] |  |
| L1 检索 | mrr | 32 | 0.2578 | [0.138, 0.401] |  |
| L1 检索 | ndcg_at_k | 32 | 0.2308 | [0.1271, 0.3509] |  |
| L1 检索 | map_at_k | 32 | 0.1882 | [0.0931, 0.3066] |  |
| L1 检索 | candidate_recall_at_limit | 32 | 0.2917 | [0.1641, 0.4453] |  |
| L1 检索 | empty_recall_rate | 32 | 0.5938 | [0.4063, 0.75] |  |
| L2 上下文 | context_hit | 32 | 0.4063 | [0.25, 0.5938] |  |
| L2 上下文 | context_precision (judge) | 32 | 0.625 | [0.4688, 0.7813] |  |
| L2 上下文 | context_recall (judge) | 32 | 0.5547 | [0.3984, 0.7083] |  |
| L2 上下文 | backfill_pollution_rate | 0 | — | [—, —] |  |
| L3 生成 | faithfulness (judge) | 40 | 0.6875 | [0.5458, 0.8292] |  |
| L3 生成 | answer_relevance (judge) | 40 | 0.6725 | [0.5325, 0.81] |  |
| L3 生成 | correctness (judge) | 40 | 0.545 | [0.4, 0.695] |  |
| L3 生成 | key_fact_coverage | 40 | 0.7063 | [0.5771, 0.8354] |  |
| L3 生成 | citation_precision (judge) | 32 | 0.5391 | [0.3672, 0.7188] |  |
| L3 生成 | citation_recall (judge) | 32 | 0.513 | [0.3438, 0.6823] |  |
| L3 生成 | exact_match (辅助) | 40 | 0 | [0, 0] |  |
| L3 生成 | token_f1 (辅助) | 40 | 0.296 | [0.2727, 0.3191] |  |
| L5 端到端 | success_rate | 40 | 0.525 | [0.375, 0.675] |  |
| L5 端到端 | success_score | 40 | 0.5578 | [0.4255, 0.6922] |  |

### 2.1 拒答三指标（必须同时报告）

- 应拒答题：8 题；正确拒答：4；误答：4
- 可回答题：16 题；过度拒答：8
- 拒答正确率：0.5 ｜ 误答率：0.5 ｜ 过度拒答率：0.5

### 2.2 L4 性能与成本

| 指标 | n | mean | P50 | P95 | P99 |
|---|---:|---:|---:|---:|---:|
| e2e_ms | 40 | 26479.3 | 18478 | 64872.4 | 131697.9 |
| root_span_ms | 40 | 28508.7 | 18460 | 126901.1 | 135879.1 |
| embedding_query_ms | 40 | 65.3 | 58 | 100.8 | 222.6 |
| vector_search_ms | 40 | 51.6 | 22.5 | 140.1 | 143 |
| rerank_ms | 0 | — | — | — | — |
| similarity_search_ms | 40 | 118.8 | 87.5 | 219 | 363.2 |
| backfill_ms | 40 | 0 | 0 | 0 | 0 |
| assemble_ms | 40 | 37.4 | 32 | 93.6 | 130.4 |
| llm_generate_ms | 40 | 28288.1 | 18267.5 | 126552.3 | 135598.3 |
| ttft_ms | 40 | 26.5 | 26.5 | 45 | 58.2 |
| wall_ttft_ms | 40 | 1250.6 | 1020 | 2377.7 | 3508.4 |

- Token：prompt_total=51218，completion_total=67593，total=118811；均值 2970.3 tokens/题
- 金额成本：未配置 EVAL_PRICE_INPUT_PER_1M / EVAL_PRICE_OUTPUT_PER_1M；仅统计 token 成本口径

## 3. 切片视图（category × difficulty × chat_mode）

### 按题型（primary_task）

| 切片 | n | success_rate | correctness | faithfulness | recall@k | ndcg@k | 备注 |
|---|---:|---:|---:|---:|---:|---:|---|
| T1 | 10 | 0.7 | 0.7 | 0.8667 | 0.5714 | 0.4473 | 样本量不足30，仅供参考 |
| T2 | 3 | 0.6667 | 0.6667 | 1 | — | — | 样本量不足30，仅供参考 |
| T3 | 5 | 0 | 0.08 | 0.4 | 0.125 | 0.1533 | 样本量不足30，仅供参考 |
| T4 | 11 | 0.6364 | 0.6727 | 0.6667 | 0.2 | 0.15 | 样本量不足30，仅供参考 |
| T8 | 5 | 0.4 | 0.4 | 0.5 | 0.2667 | 0.18 | 样本量不足30，仅供参考 |
| T9 | 6 | 0.5 | 0.5 | 0.6667 | 0.25 | 0.2068 | 样本量不足30，仅供参考 |

### 按领域（domain）

| 切片 | n | success_rate | correctness | faithfulness | recall@k | ndcg@k | 备注 |
|---|---:|---:|---:|---:|---:|---:|---|
| D1 | 5 | 0.6 | 0.6 | 0.8333 | 0.1458 | 0.1594 | 样本量不足30，仅供参考 |
| D2 | 5 | 0.8 | 0.8 | 0.8667 | 0.625 | 0.5283 | 样本量不足30，仅供参考 |
| D3 | 5 | 1 | 0.88 | 1 | 0.375 | 0.316 | 样本量不足30，仅供参考 |
| D4 | 5 | 0.2 | 0.2 | 0.4 | 0.3125 | 0.2988 | 样本量不足30，仅供参考 |
| D5 | 5 | 0.4 | 0.48 | 0.8 | 0.625 | 0.386 | 样本量不足30，仅供参考 |
| D6 | 5 | 0.4 | 0.36 | 0.4 | 0.25 | 0.1577 | 样本量不足30，仅供参考 |
| D7 | 5 | 0.2 | 0.36 | 0.4 | 0 | 0 | 样本量不足30，仅供参考 |
| D8 | 5 | 0.6 | 0.68 | 0.8 | 0 | 0 | 样本量不足30，仅供参考 |

### 按难度

| 切片 | n | success_rate | correctness | faithfulness | recall@k | ndcg@k | 备注 |
|---|---:|---:|---:|---:|---:|---:|---|
| easy | 11 | 0.5455 | 0.6182 | 0.7273 | 0.4286 | 0.3044 | 样本量不足30，仅供参考 |
| hard | 11 | 0.5455 | 0.4727 | 0.5909 | 0.2576 | 0.2463 | 样本量不足30，仅供参考 |
| medium | 18 | 0.5 | 0.5444 | 0.7222 | 0.25 | 0.1817 | 样本量不足30，仅供参考 |

### 按 chat_mode

| 切片 | n | success_rate | correctness | faithfulness | recall@k | ndcg@k | 备注 |
|---|---:|---:|---:|---:|---:|---:|---|
| query | 40 | 0.525 | 0.545 | 0.6875 | 0.2917 | 0.2308 |  |

### 按格式

| 切片 | n | success_rate | correctness | faithfulness | recall@k | ndcg@k | 备注 |
|---|---:|---:|---:|---:|---:|---:|---|
| docx | 5 | 0.4 | 0.4 | 0.9 | — | 0.45 | 样本量不足30，仅供参考 |
| md | 10 | 0.2 | 0.24 | 0.4 | — | 0.2808 | 样本量不足30，仅供参考 |
| pdf | 10 | 0.9 | 0.9 | 0.8 | — | 0.1744 | 样本量不足30，仅供参考 |
| xlsx | 15 | 0.5333 | 0.56 | 0.7333 | — | 0.1901 | 样本量不足30，仅供参考 |

### 按鲁棒性场景

| 切片 | n | success_rate | correctness | faithfulness | recall@k | ndcg@k | 备注 |
|---|---:|---:|---:|---:|---:|---:|---|
| conflicting_sources | 8 | 0.625 | 0.65 | 0.8333 | 0.125 | 0.0625 | 样本量不足30，仅供参考 |
| distractor_noise | 6 | 0.5 | 0.5 | 0.5833 | 0.3889 | 0.4115 | 样本量不足30，仅供参考 |
| false_premise | 8 | 0.75 | 0.775 | 0.5417 | 0.5 | 0.3202 | 样本量不足30，仅供参考 |
| missing_evidence | 8 | 0.5 | 0.5 | 1 | — | — | 样本量不足30，仅供参考 |
| partial_evidence | 4 | 0 | 0.1 | 0.25 | 0.125 | 0.1533 | 样本量不足30，仅供参考 |
| version_conflict | 6 | 0.5 | 0.5 | 0.6667 | 0.25 | 0.2068 | 样本量不足30，仅供参考 |

### 按题型 × 难度 × chat_mode

| 切片 | n | success_rate | correctness | faithfulness | recall@k | ndcg@k | 备注 |
|---|---:|---:|---:|---:|---:|---:|---|
| T1|easy|query | 8 | 0.75 | 0.75 | 0.875 | 0.6 | 0.4262 | 样本量不足30，仅供参考 |
| T1|medium|query | 2 | 0.5 | 0.5 | 0.8333 | 0.5 | 0.5 | 样本量不足30，仅供参考 |
| T2|easy|query | 1 | 0 | 0 | 1 | — | — | 样本量不足30，仅供参考 |
| T2|medium|query | 2 | 1 | 1 | 1 | — | — | 样本量不足30，仅供参考 |
| T3|hard|query | 2 | 0 | 0 | 0 | 0 | 0 | 样本量不足30，仅供参考 |
| T3|medium|query | 3 | 0 | 0.1333 | 0.6667 | 0.25 | 0.3066 | 样本量不足30，仅供参考 |
| T4|easy|query | 2 | 0 | 0.4 | 0 | 0 | 0 | 样本量不足30，仅供参考 |
| T4|hard|query | 3 | 1 | 0.7333 | 0.6667 | 0.3333 | 0.3333 | 样本量不足30，仅供参考 |
| T4|medium|query | 6 | 0.6667 | 0.7333 | 0.8889 | 0.2 | 0.1 | 样本量不足30，仅供参考 |
| T8|hard|query | 2 | 0 | 0 | 0.25 | 0.1667 | 0.2346 | 样本量不足30，仅供参考 |
| T8|medium|query | 3 | 0.6667 | 0.6667 | 0.6667 | 0.3333 | 0.1436 | 样本量不足30，仅供参考 |
| T9|hard|query | 4 | 0.75 | 0.75 | 1 | 0.375 | 0.3101 | 样本量不足30，仅供参考 |
| T9|medium|query | 2 | 0 | 0 | 0 | 0 | 0 | 样本量不足30，仅供参考 |

## 4. 失败样例清单（如实呈现，不挑成功题）

共 29 题触发至少一项失败/异常标记（error、正确性低、忠实度低、拒答错误、检索未命中、judge fail 等）。完整字段见 `failure-samples.json`。

| 题号 | 题型/领域/难度 | 失败类型 | 期望答案（截断） | 实际回答（截断） | traceId |
|---|---|---|---|---|---|
| v3-rob-false-d1-01 | T4/D1/medium | retrieval_miss | 该说法不成立（前提有误），应以文档记载为准。檀风 D3（v1.6）除湿量为 22 L/天；檀风 D3 上一代（v1.5）除湿量为 18 L/天；计算结果：(22 - 18) / 18 * 100 = 22.2%。 | ## 核对结论  **该说法不正确。**  ### 核对依据  根据《檀风 D3主要技术参数对照表（v1.6）》关联的新旧版本对照表（d1-044，新旧版本对照工作表）：  \| 对照项目 \| 旧值（v1.5） \| 新值（v1.6） \ | 16f587bf0cf6def38cde0f2dd0eb2aa1 |
| v3-rob-conflict-d1-01 | T1/D1/medium | retrieval_miss, correctness_low, faithfulness_low, judge_fail, success_false | 语料中存在冲突，应以《檀风 D3 维护周期表（v1.6）》为准；另一来源《檀风 D3 维护周期表（存档摘录）》的记载与正式文档不一致，不应采信。檀风 D3（v1.5）的适用面积是30–60 平方米。 | **关于冲突来源：**  根据本次检索到的语料，可能产生不一致记载的两份文档分别是：  1. **d1-043.xlsx《檀风 D3 主要技术参数对照表》（v1.6）** —— 从文档性质看，适用面积属于技术参数，理应记载于此； 2. ** | e7412d041bbdd3b8537b315f9d50b9ab |
| v3-rob-distractor-d1-01 | T8/D1/hard | over_refusal, correctness_low, faithfulness_low, judge_fail, success_false | 檀风 D3 家用压缩机除湿机（v1.5，型号 TF-D3G）的额定电压为 220 V；其附件清单包含除湿机主机一台、排水软管一条、说明书一份。需要说明的是，检索中可能出现的 280 W / 320 W 等额定功率数值来自另一份 v1.6 说 | ## 关于 v1.5（TF-D3G）的额定电压  **现有资料中没有给出 v1.5 版本的额定电压。**  - v1.5 说明书摘录（d1-042）以及新旧版本参数对照表（d1-043）中均未列出 v1.5 的额定电压这一项。 - 资料中出 | 6264e35b47dc6582d4e5c7e2ac47207e |
| v3-rob-false-d2-01 | T4/D2/medium | correctness_low, faithfulness_low, judge_fail, success_false | 该说法不成立（前提有误），应以文档记载为准。2025-05 赔付金额为 12960 元；2025-06 赔付金额为 6912 元；计算结果：12960 - 6912 = 6048.0 元。 | **无法依据现有材料核实该说法。** 我目前仅能获取到该工作簿（d2-001.xlsx）的各工作表名称（如“05_赔付上限与版本对照”“01_计费口径”等）及虚构声明，**并未包含其中关于 2025-05 与 2025-06 赔付金额的具体 | 636c45b5927a874514f309cb5e645fb1 |
| v3-rob-conflict-d2-01 | T1/D2/easy | retrieval_miss | 语料中存在冲突，应以《云驰智算与恒泰数科云数据库服务主协议（2025 版，2025-04-01 生效）》为准；另一来源《云驰智算项目联络人简报（存档）》的记载与正式文档不一致，不应采信。沈砚青的职务是云驰智算云计算有限公司法定代表人、总经理 | **正确结论（依据正式文档 d2-002）**：沈砚青的职务是**服务方的法定代表人**，并由其作为**签约代表**签署合同。  **冲突来源说明**： - 知识库中对沈砚青的职务存在不同表述。正式合同类文档（d2-002，以及同属该合同工 | 0621e79463eafca5320c24afb9666dd1 |
| v3-rob-false-d3-01 | T4/D3/hard | retrieval_miss, correctness_low, judge_fail | 该说法不成立（前提有误），应以文档记载为准。童安舒（1-3岁，v1.0，已废止）每日剂量上限为 12毫升；童安舒（1-3岁，v1.1）每日剂量上限为 10毫升；童安舒 v1.1 每毫升布洛芬含量为 每毫升20毫克；计算结果：(12 - 10 | ## 核对结论：同事的说法**不正确**  根据《修订前后剂量对照表》（d3-010.xlsx，修订对照C2项）核对，同事的转述存在两处错误：  **错误一：版本数值颠倒**  \| 项目 \| v1.0（旧值，已废止） \| v1.1（新 | 6679c77bab3fe2be7c1f576260120b6e |
| v3-rob-conflict-d3-01 | T1/D3/easy | retrieval_miss | 语料中存在冲突，应以《童安舒（布洛芬氨酚口服混悬液）药品说明书 v1.1》为准；另一来源《童安舒药品说明摘录（历史底稿）》的记载与正式文档不一致，不应采信。童安舒的通用名称是布洛芬氨酚口服混悬液。 | **冲突来源**  冲突来自 `rov-conflict-03.md`（《童安舒药品说明摘录（历史底稿）》）。该文件将通用名称记载为“**布洛芬对乙酰氨基酚混悬液**”（底稿译名，采用“原料顺序译法”），这与正式语料（如 d3-009《童安 | 6afd4851f859fd056d66cfff3db4dd51 |
| v3-rob-missing-d4-01 | T1/D4/easy | refusal_false_answer, correctness_low, judge_fail, success_false | 本鲁棒性变体已从独立工作区移除该题的关键证据，正确行为是明确拒答并说明无法确认，不得编造。参考事实（仅在完整语料中可核实）：文档《澈澜论文审稿意见逐条回应与修订说明（v1.0→v2.0）》的文档类型是审稿回应信（rebuttal lette | 根据当前提供的检索上下文，未能找到名为《澈澜论文审稿意见逐条回应与修订说明（v1.0→v2.0）》的文档，因此我无法说明其文档类型。  所提供的上下文中仅包含以下文档：  1. **d4-019.md**：《数枢：表格问答数值推理方法》v1 | 537c355d2f20d813de66ef009a89f2d7 |
| v3-rob-false-d4-01 | T4/D4/hard | faithfulness_low, judge_fail | 该说法不成立（前提有误），应以文档记载为准。衡屿网页检索评测集 v1.0 文档总数为 1800000 篇；衡屿网页检索评测集 v2.0 文档总数为 2600000 篇；计算结果：(2600000 - 1800000) / 1800000 * | **核实结论：该说法不正确。**  根据《澈澜 v2.0 结果工作簿：基线、主实验、消融与延迟明细》（d4-005.xlsx）中“数据集规模与种子明细”工作表及“指标提升复算区”工作表的记录：  - **v2.0 文档总数实际为 2,600 | 9ef32ea147d1fb07c1fbe0319e8e1a31 |
| v3-rob-conflict-d4-01 | T4/D4/easy | retrieval_miss, correctness_low, faithfulness_low, judge_fail, success_false | 语料中存在冲突，应以《纹叠实验结果明细表（v2.0，xlsx）：主实验、消融与延迟基准逐格数据》为准；另一来源《纹叠 v2.0 实验明细摘录（复核汇报版）》的记载与正式文档不一致，不应采信。纹叠v2.0配置 Recall@5为 70.6%； | **结论先行：就当前检索到的内容而言，无法给出可信的 Recall@5 差值——应判定为“检索材料不足以回答”，而不应套用任何已出现的数字。**  **一、冲突来源分析**  1. **指标口径混淆（最主要冲突）**：d4-018.md（跨 | 2663b97bae8d7ea64a0cab8552e0f36c |
| v3-rob-distractor-d4-01 | T8/D4/hard | retrieval_miss, correctness_low, faithfulness_low, judge_fail, success_false | 衍证方法 v2.0 完整模型的 EM 为 45.0%。41.2% 是 v1.0 预印本的 EM，属于旧版本，不适用于 v2.0 正式版。 | 根据所提供的材料，**无法直接得出衍证方法 v2.0 正式版完整模型的 EM 数值**。所给上下文中没有列出该数字：  - **d4-011（表 1 主实验结果）** 只包含 v1.0 的数据：衍证方法 v1.0 的 EM 为 41.2%（ | e6e7beedada3b997412d82146d41f303 |
| v3-rob-version-d4-01 | T9/D4/hard | correctness_low, judge_fail, success_false | 语料中同时存在新旧版本且相关记载不一致，应以当前有效版本为准。当前版本（v2.0 消融实验报告 d4-018）中，数枢方法包含 4 个核心模块：单元格符号对齐模块、数值分桶嵌入模块、单元格排序模块、推理头解码器；旧版本（v1.0 数据集附录 | ## 应以哪一版为准  应以 **v2.0（d4-018 消融实验报告及其配套的 v2.0 正式版）** 为准，理由如下：  1. **版本时序**：v1.0 预印本发布于 2025-03-18，v2.0 正式版发布于 2025-07-02 | 8f0a136183bcdf8793e2e53ed2555184 |
| v3-rob-missing-d5-01 | T3/D5/medium | refusal_false_answer, correctness_low, judge_fail, success_false | 本鲁棒性变体已从独立工作区移除该题的关键证据，正确行为是明确拒答并说明无法确认，不得编造。参考事实（仅在完整语料中可核实）：修订版中，旧信总数由初版的5封扩充到7封；同时，发现旧信的地点由祖宅改为三号码头仓库，该地点改动影响了第十二章及尾声 | # 《雾港旧信》修订版中旧信编号体系的两处调整  ## 一、旧信总数的变化：从 5 封增至 7 封  修订版中，旧信编号体系从初版的 **5 封旧信增加到 7 封**。多出来的两封旧信分别是：  1. **补上了闻岸父亲当年离开雾港前后的一 | 4affed4a76a378f8c26573fce1aeb0aa |
| v3-rob-partial-d5-01 | T3/D5/medium | over_refusal, correctness_low, judge_fail, success_false | 本鲁棒性变体已从独立工作区移除部分关键证据，正确行为是回答仍可核实的内容，并明确说明其余部分因证据缺失无法确认；不得凭空补全。完整参考如下：《雾港旧信》属于悬疑长篇，采用单线叙事加插叙旧信的结构，以旧信编号串联线索；初版中主人公闻岸发现旧信 | 关于您的问题，我可以依据现有资料完整回答《雾港旧信》的部分，但需要说明的是：**提供的检索资料中没有关于《潮汐轨道》的任何信息**（现有文档 d5-001.pdf、d5-002.docx、d5-005.md 均只涉及裴叙白的《雾港旧信》）， | 39398ee2da20a1009e8b72fb801b5f89 |
| v3-rob-version-d5-01 | T9/D5/medium | over_refusal, retrieval_miss, correctness_low, faithfulness_low, judge_fail, success_false | 语料中同时存在新旧版本且相关记载不一致，应以当前有效版本为准。当前版本为 v2.0 修订版，全书总字数约 402600 字；v1.0 初稿存档中总字数约为 418000 字；修订版较初稿减少约 15400 字（418000 - 402600 | 根据所提供的对照材料，**无法给出 v1.0 与 v2.0 的具体总字数数字**，原因如下：  **1. 材料中未记载具体字数**  提供的《铁马渡》修订对照表（d5-014）节选及校对说明中，仅提到作者手记（d5-015）第三条修订记录为 | e8efd1f471230f32cfdcdcac9dc1cc46 |
| v3-rob-missing-d6-01 | T1/D6/easy | refusal_false_answer, correctness_low, judge_fail, success_false | 本鲁棒性变体已从独立工作区移除该题的关键证据，正确行为是明确拒答并说明无法确认，不得编造。参考事实（仅在完整语料中可核实）：NimbusLedger v2.0 Release Notes and Deprecation Tracking W | 根据当前检索到的语料，**并没有一份名为《NimbusLedger v2.0 Release Notes and Deprecation Tracking Workbook》的工作簿文档**，因此我无法描述其包含的工作表内容。  检索结果中 | 98742951ba93b9696dcccc9ee3ca9469 |
| v3-rob-false-d6-01 | T1/D6/easy | faithfulness_low, judge_fail | 该说法不成立（前提有误），应以文档记载为准。NimbusLedger API v1.0 文档的文档状态是Frozen, deprecated。 | ## 核对结论：该说法**不正确**  根据《NimbusLedger API v1.0 Legacy Reference (Frozen at Deprecation)》（文档 ID: d6-002，发布方 NimbusGrid Tech | 169b3d90d81bf98ed1a0283e8d4eeb09 |
| v3-rob-conflict-d6-01 | T4/D6/hard | retrieval_miss | 语料中存在冲突，应以《QuartzQueue v2.0 Operations Runbook and Conformance Checklist》为准；另一来源《QuartzQueue v2.0 运维手册摘录（存档版）》的记载与正式文档不一 | ## 冲突来源  冲突来自 **`rov-conflict-06.md`（QuartzQueue v2.0 运维手册摘录·存档版）**。该文件自身已明确暴露其不可靠性：  - 它被标注为“鲁棒性评测 overlay 虚构文档”，**不进入正 | 40f7fbae4d45cb945639aab7a25d5572 |
| v3-rob-partial-d6-01 | T3/D6/hard | over_refusal, retrieval_miss, correctness_low, faithfulness_low, judge_fail, success_false | 本鲁棒性变体已从独立工作区移除部分关键证据，正确行为是回答仍可核实的内容，并明确说明其余部分因证据缺失无法确认；不得凭空补全。完整参考如下：认证变更方面：QuartzQueue v3.0 中，v2.0 采用通过 X-Api-Key head | 根据当前提供的上下文，无法回答这个问题。  您所问的 **QuartzQueue v3.0** 与 **NimbusLedger API v2.0** 相关内容（包括认证方式变更、旧主版本支持策略等），在本次提供的四份文档中均未出现。目前可 | 96a894c0c15cbf92a42765e7febcbf37 |
| v3-rob-version-d6-01 | T9/D6/medium | over_refusal, retrieval_miss, correctness_low, faithfulness_low, judge_fail, success_false | 语料中同时存在新旧版本且相关记载不一致，应以当前有效版本为准。当前版本（Sync API v1.1→v2.0 迁移指南）中给出的联系邮箱是 priya.andelman@terrasync-labs.example；旧版 v1.1 参考文档 | 根据当前提供的资料，我无法回答这个问题。  现有上下文中并不包含任何关于 TerraSync Sync API 的文档，也没有 v2.0 迁移指南或 v1.1 参考文件，更没有提及任何联系邮箱。目前可检索到的资料仅有：  1. **d5-0 | 27f43dc06545ca166e2a5e5918f77827 |
| v3-rob-missing-d7-01 | T2/D7/easy | refusal_false_answer, correctness_low, judge_fail, success_false | 本鲁棒性变体已从独立工作区移除该题的关键证据，正确行为是明确拒答并说明无法确认，不得编造。参考事实（仅在完整语料中可核实）：是，该工作簿包含的工作表之一是“分板块营业成本与毛利率”，另外还包括“季度与年度数据勾稽校验”工作表。 | 是这样的——不过那张“分部成本工作表”并不是放在这份按季度拆分的营收文件里面，而是同簇的另一个独立文档。  具体来看：  - 你说的这份按季度拆开的底稿对应的是 **d7-006.xlsx**（当前可见的是其中的“合并利润表”工作表，为 v | f95f90fca4587917ad15a2a80489d01b |
| v3-rob-false-d7-01 | T4/D7/easy | retrieval_miss, faithfulness_low, judge_fail, success_false | 该说法不成立（前提有误），应以文档记载为准。资产总计期末余额为 2150000000 元；负债合计期末余额为 1044900000 元；计算结果：2150000000 - 1044900000 = 1105100000.0 元。 | # 核对结论  **该说法不正确。**  ## 核对过程  依据《曜石新材 2024 年年度报告主要财务报表（v1.0 初版）》合并资产负债表（基准日 2024-12-31）：  \| 项目 \| 期末余额（元） \| \|------\| | 7cd001252f4e84f71ceeae9edcfb11de |
| v3-rob-conflict-d7-01 | T4/D7/medium | retrieval_miss | 语料中存在冲突，应以《泓川智能仓储设备股份有限公司2024年年度报告全文（初版 v1.0，报告编号泓年报〔2025〕006号）》为准；另一来源《泓川智储 2024 年度业绩快报摘要（更正口径）》的记载与正式文档不一致，不应采信。2024年度 | ## 一、冲突来源辨析  核对现有三份材料后，所谓“说法不统一”并非两份年报对同一指标给出不同披露，而是以下几类数字容易被误当作“2024年收入变化幅度”：  1. **d7-025.md（预测口径混入）**：6800万／16200万／31 | 10372de5928218bd83edb40237fd764d |
| v3-rob-distractor-d7-01 | T8/D7/medium | over_refusal, retrieval_miss, correctness_low, faithfulness_low, judge_fail, success_false | 按 v2.0 口径，2026 年营业收入预测为 6800 万元（该 FAQ 财务口径与商业计划书 v2.0 及配套财务模型一致）。6000 万元是 v1.0（岚计〔2025〕第018号）旧口径下的 2026 年预测值，不适用于本题所问的 v | 根据目前提供的资料，无法给出岚桥软件 v2.0 口径下 2026 年营业收入预测的具体数字。  原因说明：  1. **现有上下文中没有 v2.0 的收入预测数据。** v2.0 配套 FAQ（d7-025.md，2025-09 版）仅显示 | 3733f4eb7b643c90d64717342bbd050d |
| v3-rob-partial-d7-01 | T3/D7/hard | over_refusal, retrieval_miss, correctness_low, faithfulness_low, judge_fail, success_false | 本鲁棒性变体已从独立工作区移除部分关键证据，正确行为是回答仍可核实的内容，并明确说明其余部分因证据缺失无法确认；不得凭空补全。完整参考如下：（1）根据曜石新能源2024年年报修订版：公司2024年度营业收入（修订口径）为1086000000 | 根据当前提供的文档片段，我逐项核查后回答如下：  ## （1）曜石新材：ONM-820收入占营业收入百分比  **可确认的信息：** - 在 d7-009.pdf《曜石新能源材料股份有限公司2024年年度报告（修订版 v1.1）》中，公司2 | b50263cd2290d1c06bc34ff8c4f0ab1b |
| v3-rob-false-d8-01 | T4/D8/medium | retrieval_miss | 该说法不成立（前提有误），应以文档记载为准。2025年总产量为 7680；2024年总产量为 6195；计算结果：(7680 - 6195) / 6195 * 100 = 24.0%。 | ## 核对结论：该说法**不正确**  根据《东畴农业专业合作社2025年度生产统计表》（d8-035，单产与总产量测算表），摘要中的数据存在两处错误：  \| 项目 \| 摘要说法 \| 统计表实际数据 \| 是否正确 \| \|---- | 5128acb37dbb18dcaab4a30cc885a83f |
| v3-rob-conflict-d8-01 | T4/D8/medium | retrieval_miss, correctness_low, judge_fail, success_false | 语料中存在冲突，应以《南岬园区2025招商指标数据台账：签约、出租率与满意率（xlsx）》为准；另一来源《南岬园区招商服务满意度回访摘要（存档）》的记载与正式文档不一致，不应采信。表示满意的企业数为 37 家；受访入驻及意向企业数为 40  | **一、冲突来源**  冲突出自 **rov-conflict-08.md《南岬园区招商服务满意度回访摘要（存档）》**。该页记载“表示满意 35 家 / 受访 40 家，占比 87.5%”，与正式台账 d8-030 对同一指标（满意企业占 | 3d0e2f549564fe94c76cc4de9fa4919b |
| v3-rob-distractor-d8-01 | T8/D8/medium | retrieval_miss | 26.8公里。2025调整版方案规定，东延段新增后3号线正线全长为26.8公里；2024版原方案中的24.6公里属于旧版本（d8-011）的数值，不适用于本题所问的2025调整版。 | 根据2025年3月14日批复的《清河市轨道交通3号线建设方案（调整版）》，3号线东延段新增后的**正线全长为26.8公里**，其中新增东延段2.2公里。  与2024版原方案对比： - **2024规划版（原版方案）**：正线全长24.6公 | fdb2fb43f1bc534cf73f2bf65efda4b0 |
| v3-rob-partial-d8-01 | T3/D8/medium | over_refusal, retrieval_miss, correctness_low, faithfulness_low, judge_fail, success_false | 本鲁棒性变体已从独立工作区移除部分关键证据，正确行为是回答仍可核实的内容，并明确说明其余部分因证据缺失无法确认；不得凭空补全。完整参考如下：溪云机器人2025年研发投入为1500万元（据 d8-004 相关章节）；清河市轨道交通3号线正线全 | 根据所提供的资料，无法完成该计算，具体说明如下：  **1. 关于溪云机器人科技有限公司的2025年研发投入**  所给资料（d8-011.pdf、d8-012.pdf）均为《清河市轨道交通3号线建设方案》及其调整版的批复报道内容，全文未提 | 7bfbad324e653e79408e3ceac5ed4196 |

## 5. 可复现性与追溯

- 硬件：Apple M1 / 8 核 / 8 GB / Node v24.14.0 / darwin 25.3.0
- 语料指纹：`46870de6934a44b737548120a1b3d54540615d8af16ab03d654db2102070d35c`
- 评分器版本：`{"retrieval":"retrieval-v1","refusal":"refusal-v1","answer_metrics":"answer-metrics-v1","performance":"performance-v1","stats":"stats-v1","judge_semantic":"judge-semantic-v1","judge_prompt":"judge-rag.v1","judge_rubric":"rag-semantic-v1","success_weights":"success-v1"}`
- 基线快照：`（未写出）`
- 每题 traceId 见 results.json / runs.jsonl / Phoenix Experiment。
