# 阶段 03 临时闭环计划：qset-v3-pilot 最小评测闭环（2026-12-07 追加）

> 定位：本计划是临时插入的**最小闭环验证**，不替代 `03-dataset-construction.md` 中 P0–P8 的正式目标，也不改变 v1.0 的 1,200 题口径。目的有三个：
> 1. 用 50 题验证“Python 资产层 + LLM 语义层 + 混合出题 + 自动质检 + LLM judge”的新生成架构；
> 2. 把 50 题作为独立 Data Set，真实灌库、真实跑 RAG、导入 Phoenix 分析，跑通“生成 → 质检 → 入库 → 实测 → trace → 分析 → 反馈”的完整链路；
> 3. 用闭环结果决定正式 P5 是否按新架构重建 1,000 题，以及 P7 审核流程如何落地。

## 1. 背景与触发

- P5-fix 的 qset-v1（1,000 题）经抽查发现语义质量不合格：812/1,000 答案为“文档的 X：值”模板；T2 140/140 违反“同义改写、不含原文关键词”定义；T5 100/100 是数值拼接而非摘要；属性名出现“并在”“成交价的”“弟弟顾在”等残句。根因是旧生成器用正则从“数字+单位”反推属性名，再用固定模板套壳。
- 结论：旧范式不可修补，qset-v1 直接删除；正式 P5 改为“Python 脚本 + LLM + 人工审核”混合生成。
- 为降低一次性重建 1,000 题的风险，先做 50 题 pilot，并跑通完整评测闭环。

## 2. 范围与非目标

**范围内：**

- 从 corpus-full 现有 800 篇中抽取 15 篇代表性文档；
- 生成 50 题，严格覆盖 T1–T9；
- 知识卡 + 混合出题 + 自动质检 + judge prompt；
- 独立 Data Set 版本化；
- 真实 RAG 实测 + Phoenix 导入 + 分析报告。

**非目标：**

- 不做鲁棒性题集（T1–T9 已含多跳、版本、无答案等鲁棒性维度；P6 仍在正式计划中）；
- 不追求 1,000 题配额；
- 不做多版本对比实验（属于阶段 05）；
- 不做全量双 LLM κ 与人工仲裁（属于正式 P7；pilot 只做 judge 校准准备）。

## 3. 关键口径（已拍板）

| 项 | 口径 |
|---|---|
| Schema | 独立 `schema-v3-pilot`，不与 v2 混用 |
| 题集版本 | `qset-v3-pilot`，`dataset_version=pilot-v3.0` |
| 生成模型 | glm-5.3-flash，temperature=1（官方推荐），thinking 默认开启 |
| 调用方式 | Python 直连 `https://open.bigmodel.cn/api/paas/v4`，key 读 `server/.env.development` 的 `GENERIC_OPEN_AI_API_KEY`，串行 + 1302/1305 退避 |
| 知识卡 | 文档级 + claim 级双层；claim 必须带 verbatim quote + chunk_id |
| 出题通道 | 简单事实题：LLM 产 claim → 脚本组题面；复杂题（T2/T3/T5/T6/T7/T8/T9）：LLM 出题 |
| 旧题集 | qset-v1 直接删除，不做回归反例 |
| 题型配额 | T1 7 / T2 6 / T3 7 / T4 6 / T5 6 / T6 5 / T7 5 / T8 4 / T9 4 = 50 |
| 审核 | 先写 judge prompt v1 + 校准集准备；全量审核流程在题集生成后确定 |
| 语料 | 只读现有 corpus-full，不新增/修改语料，`corpus_id` 不变 |

## 4. 任务拆解（V3-P0 ~ V3-P9）

每个任务完成即停下审核，不连续执行。

### V3-P0：资产清理与 Pilot 选样

- [x] 状态：**已完成（2026-12-07）**。已删除 `qset-v1`；P5 状态与 `p5-fix-report.md` 已标记废弃/历史；15 篇选样见 `evals/corpus-full/planning/pilot-v3-selection.json`。
- 目标：删除 qset-v1，冻结 pilot 范围与 15 篇选样。
- 输入：corpus-full manifest、chunks.jsonl、doc-groups、target-matrix。
- 产出：
  - 删除 `evals/datasets/corpus-full-380f44b069fc/qset-v1/`；
  - 更新 `03-dataset-construction.md` 的 P5 状态为“已废弃（2026-12-07）”，`p5-fix-report.md` 标记为历史记录；
  - `evals/corpus-full/planning/pilot-v3-selection.json`：15 篇文档 ID、领域、格式、选样理由、覆盖矩阵（8 领域、4 格式、T1–T9 素材、版本对、跨文档组）。
- 验收点：
  - qset-v1 目录不存在；
  - 15 篇覆盖 8 领域，每领域至少 1 篇；4 格式齐全；至少 2 组版本对、3 组跨文档素材、3 篇同域相似文档；
  - 选样只读现有 corpus-full，不新增/修改语料，`corpus_id` 不变。

### V3-P1：Schema v3、Prompt v1 与 LLM 客户端

- [x] 状态：**已完成（2026-12-07）**。已产出 `evals/schema/schema-v3-pilot.md`、`validate_questions_v3.py`、`samples/v3/`、`evals/corpus-full/prompts/`（11 个 prompt）、`knowledge_schema.py`、`llm_client.py`；d1-001 冒烟成功（15 条 claim、0 结构 ERROR，响应落盘 `evals/artifacts/v3-p1-smoke/`）；validator v3 自测 9 条合法样例 + 15 个反例全通过。
- [x] P1.1 追加（2026-12-07）：9 条样例改为与 fixture 知识卡同源（补 claim/quote、修正 T3/T4 version_sensitive、T8 claim、缩小 T8 答案、补 T7 检索留痕）；质量门 v1 的确定性规则已落入 validator（claim 映射、quote 逐字、answer-support、版本一致性、T7 negative scope）。
- 目标：把知识卡契约、题目契约、生成/审核 prompt 固定下来。
- 产出：
  - `evals/schema/schema-v3-pilot.md`：字段规范、T1–T9 条件约束、`evidence_quotes` 要求；
  - `evals/schema/validate_questions_v3.py`：结构/字段校验 + 质量门 v1 确定性规则（语义门在 V3-P5 扩展）；
  - `evals/corpus-full/prompts/`：`doc-knowledge-extract.v1.md`、`question-t2.v1.md` … `question-t9.v1.md`、`judge-question.v1.md`、`judge-answer.v1.md`；
  - `evals/corpus-full/tools/llm_client.py`：GLM 调用、重试、缓存落盘；
  - `evals/corpus-full/tools/knowledge_schema.py`：schema 常量与校验函数。
- 验收点：
  - prompt 文件头含版本、schema、模型、temperature；
  - 每个 prompt 有明确输入/输出 JSON 契约与禁止事项；
  - llm_client 用 1 篇文档做冒烟调用成功，响应落盘；
  - validator v3 对 v3 样例 0 ERROR。

### V3-P2：15 篇 Knowledge Card 抽取

- [ ] 状态：待开始（抽取方式：方案 C，按 2–3 个 chunk 分批串行调用，规避单次 thinking 输出超限）
- 目标：LLM 逐篇产出双层知识卡。
- 输入：sources 原文（Markdown/JSON）、chunks.jsonl、manifest。
- 产出：`evals/corpus-full/tools/extract_knowledge.py`（分 batch 抽取与合并）；`evals/corpus-full/knowledge/<doc_id>.json` 15 份；`knowledge-extract-log.json`（调用次数、token、时延、重试）。
- 验收点：
  - 15/15 产出，schema 合法；
  - 每条 claim 的 `chunk_id` 属于该文档；
  - 每篇至少覆盖：主题、实体、时间/版本、章节、≥8 条 claim；
  - 记录失败与重试，不静默补全。

### V3-P3：知识卡自动校验与人工抽检

- [ ] 状态：待开始
- 目标：确保知识卡可作为出题依据。
- 产出：
  - `evals/corpus-full/tools/check_knowledge.py`：quote 精确匹配（剥离 `<document_metadata>` 后）、chunk 归属、value-in-quote、predicate 残句检测；
  - `knowledge-check-report.json`；
  - 人工抽检记录（15 篇全检或 ≥30% claim 抽检，用户审核）。
- 验收点：
  - quote 匹配 100%；
  - claim 抽检语义正确率 ≥95%；
  - 不合格 claim 标记 `rejected`，不进入出题。

### V3-P4：混合出题 50 题

- [ ] 状态：待开始
- 目标：按配额生成 T1–T9。
- 产出：
  - `evals/corpus-full/tools/generate_questions_v3.py`：脚本通道（T1 表格/事实、T4 计算）+ LLM 通道（T2/T3/T5/T6/T7/T8/T9）；
  - `evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/t1.jsonl … t9.jsonl`；
  - `generation-log.json`（每题通道、prompt 版本、claim_ids、token、时延）。
- 验收点：
  - 50 题精确配额；
  - 每题有 `evidence_quotes`、gold chunk、`claim_ids`、`generation_channel`；
  - T7 全语料检索无答案；T9 只用真实版本对；
  - 脚本通道题面多样性检查（模板重复率低于阈值）。

### V3-P5：validator v3 语义门与自动质检

- [ ] 状态：待开始（P1.1 已实现确定性质量门；本任务扩展语义门并生成 qc-report）
- 目标：把“结构合规”升级为“语义可判定”。
- 产出：
  - 扩展 `validate_questions_v3.py`：T2 关键词重合、T3 跨证据、T5 非拼接、T6 历史依赖、T7 无答案、T8 distractor 真实性、T9 版本字段；
  - `qset-v3-pilot/qc-report.json` + `duplication-report.json`。
- 验收点：
  - strict 0 ERROR；未复核 WARN 全部有人工结论；
  - 旧题集的已知坏例（“并在”“成交价的”）能被新检查器拦截；
  - 模板多样性：题干 3-gram 重复率与前缀分布达标。

### V3-P6：LLM judge prompt v1 与校准准备

- [ ] 状态：待开始
- 目标：先写精致 judge prompt，审核流程后置。
- 产出：
  - `judge-question.v1.md`：正确性、可回答性、证据充分性、题型符合度、自然度、难度准确性，各 1–5 分 + 理由 + 结论；
  - `judge-answer.v1.md`：答案与证据一致性、要点覆盖、引用准确性；
  - `judge-calibration-set.jsonl`：10 题人工金标（从 50 题中选，覆盖 9 题型）；
  - `judge-prompt-design.md`：评分维度、输出契约、防偏见规则（不告知生成模型、必须引用证据原文）。
- 验收点：
  - prompt 可独立运行，输出稳定 JSON；
  - 金标集与 judge 输出可对齐计算一致率；
  - 明确“LLM–LLM agreement + 人工仲裁”口径，不冒充人类双人标注。

### V3-P7：题集定稿与独立 Data Set 版本化

- [ ] 状态：待开始
- 目标：把 50 题冻结为独立 Data Set。
- 产出：
  - `qset-v3-pilot/dataset-version.json`：`dataset_version=pilot-v3.0`、`corpus_id`、`qset_version`、`annotation_version`、模型、chunk 参数、prompt 版本；
  - `qset-v3-pilot/README.md`：题集说明、覆盖矩阵、生成/审核记录索引；
  - `qset-v3-pilot/questions-all.jsonl`（50 题合并，便于灌库）。
- 验收点：
  - 50 题与 `source_corpus_id`、`source-sha256` 绑定；
  - 任何 prompt/模型/语料变化 → 版本号变化；
  - 与 qset-v1 无任何版本混用。

### V3-P8：真实 RAG 实测与 trace

- [ ] 状态：待开始
- 目标：让 50 题真实跑过 AnythingLLM RAG 链路。
- 输入：corpus-full workspace（8,613 chunk 台账）、harness、Phoenix tracing。
- 产出：
  - 确认/重建 workspace `rag-eval-corpus-full`，核对 chunk 数与台账一致；
  - `evals/corpus-full/tools/run_pilot_v3.py`（或复用现有 harness）：逐题调用 chat API，T6 带 history、T7 判拒答；
  - `evals/artifacts/pilot-v3/`：逐题回答、引用、延迟、token、trace_id；
  - 失败重试与超时记录。
- 验收点：
  - 50/50 有回答或明确失败记录；
  - 50/50 有 `trace_id`，Phoenix 可查；
  - T6 多轮按 chat 模式执行；T7 记录是否拒答；
  - 不修改被测系统业务代码（tracing 埋点沿用阶段 02）。

### V3-P9：Phoenix 分析、闭环报告与正式计划调整建议

- [ ] 状态：待开始
- 目标：形成“pilot 反馈 → 正式 P5/P7/P8 调整”的闭环。
- 产出：
  - Phoenix Dataset `pilot-v3-50`（input=question，reference=expected_answer/key_facts/gold_chunk_ids/evidence_groups）；
  - `evals/corpus-full/reports/pilot-v3-closure.md`：
    - 数据质量：知识卡准确率、题集通过率、judge 与人工一致率；
    - 评测效果：答案正确率、gold chunk 召回、引用准确率、T7 拒答正确率；
    - 成本与延迟：token、时延、限流次数；
    - 切片分析：T1–T9 / 8 领域 / 三难度；
    - 失败案例分类：题集问题、检索问题、生成问题、评分器问题；
    - 对正式 P5/P7/P8 的调整建议。
  - `evals/corpus-full/reports/pilot-v3-decisions.md`：需要拍板的后续方案（是否按新架构重建 1,000 题、P7 审核流程、P6 鲁棒性重建方式）。
- 验收点：
  - Phoenix Dataset 可读，trace 可按题回查；
  - 报告每个结论有数据支撑，未实测项如实标注；
  - 至少给出 3 条可执行的正式计划调整建议。

## 5. 执行顺序

```
V3-P0 清理与选样
   ↓
V3-P1 Schema v3 + Prompt v1 + LLM 客户端
   ↓
V3-P2 知识卡抽取（15 篇）
   ↓
V3-P3 知识卡校验 + 人工抽检
   ↓
V3-P4 混合出题（50 题）
   ↓
V3-P5 validator v3 语义门 + 自动质检
   ↓
V3-P6 judge prompt v1 + 校准准备
   ↓
V3-P7 题集定稿与独立 Data Set 版本化
   ↓
V3-P8 真实 RAG 实测 + trace
   ↓
V3-P9 Phoenix 分析 + 闭环报告
```

- 每个任务完成即停下审核；V3-P2/P4 出现批量失败时先修 prompt/校验器，不带着问题进入下一任务。
- V3-P3 人工抽检不通过，回到 V3-P2 调整提取 prompt，不进入出题。
- V3-P5 质检不通过，回到 V3-P4 重出对应题，不用白名单“洗白”。
- V3-P8 依赖 workspace 与 trace 可用；不可用时先修环境，不伪造结果。

## 6. 交付物清单

- `evals/schema/schema-v3-pilot.md`、`validate_questions_v3.py`；
- `evals/corpus-full/prompts/`（生成 + judge prompt v1）；
- `evals/corpus-full/knowledge/`（15 份知识卡 + 校验报告）；
- `evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/`（t1–t9、dataset-version、qc/duplication 报告、README）；
- `evals/artifacts/pilot-v3/`（运行结果、trace 映射）；
- `evals/corpus-full/reports/pilot-v3-closure.md`、`pilot-v3-decisions.md`；
- Phoenix Dataset `pilot-v3-50`。

## 7. 完成标准（DoD）

- [ ] qset-v1 已删除，P5 状态与报告口径同步；
- [ ] 15 篇选样覆盖 8 领域 / 4 格式 / T1–T9 素材，`corpus_id` 不变；
- [ ] 知识卡 15/15，quote 匹配 100%，claim 抽检准确率 ≥95%；
- [ ] 50 题精确配额 T1 7 / T2 6 / T3 7 / T4 6 / T5 6 / T6 5 / T7 5 / T8 4 / T9 4；
- [ ] 每题有 `evidence_quotes` + gold chunk + `claim_ids`；
- [ ] validator v3 strict 0 ERROR；T2 关键词重合 0；T5 非属性拼接；T7 全语料无答案；T9 版本对真实；
- [ ] judge prompt v1 + 10 题金标校准集可用；
- [ ] 独立 Data Set `pilot-v3.0` 版本化，与 `corpus_id` / `source-sha256` 绑定；
- [ ] 真实跑 50/50，trace 50/50，Phoenix Dataset 可读；
- [ ] 闭环报告含质量、效果、成本、切片、失败分类与正式计划调整建议；
- [ ] 未实测项如实记录，不预填、不编造。

## 8. 防坑提示

- 不要把 pilot 题直接并入正式 1,000 题配额；pilot 是独立 Data Set，正式题需重新按 target-matrix 出。
- 不要让 LLM 一次性读全语料出题；必须逐篇知识卡 + 证据绑定。
- 不要用 allowlist 把语义 WARN 洗成“已复核”；pilot 的 WARN 必须逐条有结论。
- 不要为了凑 T1–T9 配额而伪造证据；某题型素材不足时，减少该题并记录，不跨文档混用事实。
- 不要修改被测系统业务代码来“让评测通过”；tracing 只加埋点。
- 不要把 pilot 运行结果与 qset-v1 旧结果直接比较；语料相同但题集版本不同，必须重新基线。
- 不要隐瞒失败：50 题中失败/争议题要在报告中逐条列出。

## 9. 与正式计划的关系

- 本临时计划完成后，P5 的生成架构以 pilot 验证结果为准：若 50 题通过率达标，正式 1,000 题按 V3 架构重建；若不达标，先修 prompt/校验器再扩量。
- P7 的审核流程（双 LLM κ、人工仲裁、分集）在 pilot 闭环后细化；pilot 的 judge prompt 与金标集作为 P7 的起点。
- P8 的 Phoenix Dataset 绑定口径沿用 pilot 的 `dataset-version.json` 与 `evidence_quotes` 字段。
- P6 鲁棒性题集仍按原计划在正式题集冻结后重建；pilot 不产出鲁棒性题。