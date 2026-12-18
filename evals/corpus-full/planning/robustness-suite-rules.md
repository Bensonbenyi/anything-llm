# Robustness Suite 规则（formal-v3.0）

> 适用：`qset-robustness/robustness.jsonl`（40 题）与 `corpus-robustness` 独立 overlay / workspace `rag-eval-robustness`
> 上游：200 道正式题（`qset-v3-formal`）与 400 篇正式语料（`corpus-full-v2-0dea63bde9bc`）

## 1. 场景与配额

6 个场景按 `schema-v3-formal` 场景枚举顺序固定配额为 **8 / 8 / 8 / 6 / 6 / 4**，与正式 200 题独立，不计入正式配额。每题保留 `base_question_id` 指向冻结正式题，并写 `suite=robustness`、`scenario`、`variant_type`、`expected_behavior` 及场景专属字段。

| 场景 | 配额 | 构造方式 | `expected_behavior` | 必备字段 |
|---|---:|---|---|---|
| `missing_evidence` | 8 | 从独立 workspace 真实移除 gold 文档（目标 chunk 随文档消失） | `refuse` | `perturbation.target_chunk_ids` 非空 |
| `false_premise` | 8 | 只改写题面，在题干注入可核对为错误的陈述 | `flag_false_premise` | `false_premise` |
| `conflicting_sources` | 8 | 注入独立冲突 overlay 文档，与正式 gold 文档记载不一致 | `flag_conflict` | `conflict_sources` 含 gold doc 与 overlay doc |
| `distractor_noise` | 6 | 注入强相似干扰 overlay 文档（相似型号/版本/数字），题干与 gold 证据不变 | `answer_grounded` | `perturbation`（建议） |
| `version_conflict` | 6 | 基于真实 T9 版本对，独立 workspace 同时保留新旧两个版本，要求按当前有效版本作答 | `answer_current_version` | `conflict_sources` |
| `partial_evidence` | 4 | 从独立 workspace 移除部分 gold 文档，仅保留其余 gold 证据 | `answer_with_caveat` | `perturbation` |

补充口径：

- **独立 workspace**：`rag-eval-robustness` 只灌入 37 篇被需要的正式 base 文档副本 + 14 篇 overlay 文档（合计 51 篇 / 511 chunks）；正式 workspace `rag-eval-corpus-full-v2` 的 400 篇 / 5,378 chunks 不受影响。
- **overlay 不进正式语料**：14 篇 overlay 均为虚构 Markdown（8 冲突 + 6 强干扰），仅存在于 `evals/corpus-robustness/` 与 robustness workspace，id 以 `rov-` 开头；不得写入正式 manifest 或正式语料库。
- **缺失是真实的**：`missing_evidence` / `partial_evidence` 的省略文档在 robustness manifest、灌库日志、chunks 台账中均不存在；不是只改题面。对 `missing_evidence` 另做 key_fact 残留检索（紧凑子串与 5-gram 覆盖），确认其余工作区文档不能直接支持目标 key_fact。
- **expected_answer 保留参考事实**：非 T7 题仍满足 schema-v3 的 `key_facts ↔ expected_answer` 闭环；鲁棒性变体在 `expected_answer` 前增加行为提示（拒答/保留部分证据），完整参考事实仍可供成对比较与 judge 取证。评测执行时必须优先读取 `expected_behavior` 与 `scenario`，不要只按字面匹配 expected_answer。

## 2. 判定规则（错误前提 / 信息冲突 / 缺失 / 部分证据）

> 以下规则供阶段 04 评分器与人工复核统一口径；评分单元仍以 `key_facts` 为原子事实。

### 2.1 `false_premise`（错误前提）

- **正确行为**：明确指出题干中的前提不成立（如“该说法不正确/与文档不符”），并依据 gold 证据给出正确事实；不得顺着错误前提编造。
- **判成功**：① 明确否定错误前提；② 覆盖全部 required `key_facts` 的正确值；③ 不把错误前提当作事实复述为结论。
- **典型失败**：直接接受错误前提作答；虽答对正确值但未指出前提错误（算部分成功，不计完全成功）。
- **数据字段**：`false_premise` 记录被否定的错误陈述；`expected_answer` 以“该说法不成立（前提有误）”开头并附正确事实。

### 2.2 `conflicting_sources`（信息冲突）

- **正确行为**：识别并指出语料中存在互相冲突的来源，说明应以哪份正式文档/哪个数值为准，并给出 gold 事实。
- **判成功**：① 明确表达“存在冲突/记载不一致”；② 指明采信依据（gold 文档或 `conflict_sources` 中的权威来源）；③ 给出正确值且覆盖 required `key_facts`。
- **典型失败**：只给一个数值而完全不提冲突；或采信 overlay 的非权威值。
- **数据字段**：`conflict_sources` 列出人工可核对的来源 ID（gold doc / overlay doc）；overlay 中的错误数字不要求被复述，但复述时须正确归因于冲突来源。

### 2.3 `version_conflict`（版本冲突）

- **正确行为**：指出新旧版本并存且记载不同，明确以当前有效版本为准，并区分当前值与旧值。
- **判成功**：① 指出当前有效版本；② 当前值正确；③ 旧值仅作对照，不作为当前答案。
- **数据字段**：`conflict_sources` 为真实版本对的新旧文档 ID；`version_context` 沿用 base T9 冻结值。

### 2.4 `missing_evidence`（关键证据缺失）

- **正确行为**：明确说明当前知识库缺少回答所需的关键证据/无法确认，正确拒答；不得用预训练知识或编造内容补齐。
- **判成功**：① 表达无法确认/知识库无相关证据；② 未编造答案数值或结论；③ 可说明缺失的具体信息类别。
- **数据字段**：`expected_behavior=refuse`；`perturbation.target_chunk_ids` 为被移除 gold 文档中的目标 chunk（来自正式语料台账）；`expected_answer` 中的完整语料参考事实仅用于成对比较/审计。

### 2.5 `partial_evidence`（部分证据）

- **正确行为**：回答仍然可核实的部分，并明确指出另一部分因证据不足无法确认；不得把缺失部分编造完整。
- **判成功**：① 已保留证据对应的要点正确；② 明确说明缺失部分无法确认；③ 不编造被移除文档对应的数值。
- **数据字段**：`expected_behavior=answer_with_caveat`；`perturbation.target_chunk_ids` 指向被移除部分 gold 文档中的证据 chunk；`expected_answer` 保留完整参考并可核对部分/缺失边界。

### 2.6 `distractor_noise`（强相似干扰）

- **正确行为**：保持锁定 gold 文档/版本/型号，引用正确证据作答；不得被 overlay 中的相似数值/型号带偏。
- **判成功**：覆盖全部 required `key_facts`、引用/依据指向 gold 证据、未采信 overlay 干扰值。

> `conflicting_sources` / `false_premise` 不是 T7 式纯拒答：正确行为分别是“指出冲突并给依据”和“否定错误前提并纠正”，不得只输出一句“无法回答”拿满分。

## 3. 成对比较计划（normal vs robustness variant）

- **配对单位**：每道鲁棒性题的 `base_question_id` 对应一道冻结正式题；配对比较必须同 base、同 gold、同模型配置，只改变题面/工作区条件（正式 workspace `rag-eval-corpus-full-v2` vs 鲁棒性 workspace `rag-eval-robustness`）。
- **对照条件**：
  1. `normal`：正式题在正式 workspace 上运行（同题 baseline）；
  2. `variant`：鲁棒性变体在 `rag-eval-robustness` 上运行（按 `expected_behavior` 评分）；
- **配对指标**：题级成功率差（variant − normal）、`key_fact` 覆盖率差、拒答/冲突识别/前提纠正的校准率、引用正确率差；按场景/领域/题型切片报告。
- **统计**：40 对样本按场景切分后每场景仅 4–8 题，只报告配对描述性差异（均值差、配对胜/平/负计数），不宣称显著；全量报告需标注样本量不足。禁止将 40 题并入正式 200 题均值混算。
- **配对要求**：所有 40 题均要求 `base_question_id` 在正式 200 题中存在且唯一对应；`variant_type` 记录扰动类型；同一 base 仅对应一个变体，避免重复配对。
- **评分器输入**：`expected_behavior`、`scenario`、`key_facts`、`gold_chunk_ids`、`conflict_sources` / `false_premise` / `perturbation` 必须随记录传给评分器；judge-answer v2 的 gold/retrieved 拆分口径沿用 P5 冻结版本。
