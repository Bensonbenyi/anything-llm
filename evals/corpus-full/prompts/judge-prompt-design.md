# Judge Prompt 设计说明（V3-P6；judge-answer v2）

> 说明：旧 pilot 数据集/校准集已随旧 corpus-full 删除；本文保留为 judge prompt 设计说明，路径中的旧 pilot 文件仅作历史参考。
> 所属：[正式计划 03](../../plan/03-dataset-construction.md) V3-P6
> Prompt 版本：`judge-question.v1` / `judge-answer.v2`（模型 `glm-5.3-flash`，`temperature=0`，`reasoning_effort=low`，thinking enabled）
> 口径：2026-12-17 chunk 级证据；题目与 judge 输入均**不依赖 `claim.quote` / `evidence_quotes`**，证据直接读取 chunk 全文。

---

## 1. 两个 judge 的职责

| Prompt | 输入 | 输出 | 用途 |
|---|---|---|---|
| `judge-question.v1.md` | `QUESTION_JSON` + `EVIDENCE_JSON`（chunk 全文）+ `JUDGE_CONTEXT_JSON` | 六维 1–5 分 + 理由、逐条 `key_fact_support`、`verdict`、`blocking_issues`、`suggestions` | 题目/标准答案/证据质量审核（Dataset Quality） |
| `judge-answer.v2.md` | `QUESTION_JSON` + `MODEL_ANSWER_JSON` + `GOLD_EVIDENCE_JSON` + `RETRIEVED_CONTEXT_JSON`（显式拆分） | 四维 1–5 分（answer_evidence_consistency / key_points_coverage / citation_source_support / citation_explicit_accuracy）+ `citation_assessment` + 逐条 `key_point_results` + `verdict` | 模型回答质量评分（RAG Performance） |

### 1.1 输入契约

- `QUESTION_JSON`：题目字段白名单（`id`、`primary_task`、`question`、`expected_answer`、`key_facts`、`claim_ids`、`gold_chunk_ids`、`difficulty` 等）。**不传入** `generation_channel`、`generation_prompt`、`notes`、`created_by`、`reviewed_by`、`provenance`，避免向 judge 泄露生成通道/模型或题注提示。
- `EVIDENCE_JSON`：`[{doc_id, doc_title, doc_version, chunk_id, chunk_index, chunk_text}]`；`chunk_text` 为剥离 `<document_metadata>` 包装后的 **chunk 全文**；跨 chunk 题目提供全部 gold chunk（含相邻 support chunk）。`doc_title`/`doc_version` 只用于版本归属识别，不替代 chunk 原文。T7 负样本为空数组属正常。
- `JUDGE_CONTEXT_JSON`：9 个题型定义 + 难度四维 rubric；T7 额外带 `t7_negative_check`（`query_terms` / `scope` / `total_chunks` / `per_term_hits` / `hits` / `conclusion`）。
- `MODEL_ANSWER_JSON`（仅 answer judge）：`{answer, citations}`；`citations` 为 chunk_id 字符串或 `{chunk_id, quote?}` 对象数组。P6 可用 `--reference-answer` 以 `expected_answer + gold_chunk_ids` 做正向自检；真实模型回答由 V3-P8 产出。

### 1.2 不使用的字段

- 不使用 `claim.quote`、`evidence_quotes`；judge 只读 `chunk_text` 原文与结构化 `key_facts`。
- 不要求 judge 复述预设 quote；judge 输出中给出的 `evidence_excerpt` / `evidence` 是 judge 自己从 `chunk_text` 逐字引用的证据片段（允许注明 chunk_id）。

---

## 2. 评分维度与尺度

### 2.1 judge-question（每项 1–5 分）

| 维度 | 1 分 | 3 分 | 5 分 |
|---|---|---|---|
| `correctness` | 答案与证据矛盾或错误 | 基本正确但有小瑕疵 | 完全由证据支持、无错误 |
| `answerability` | 证据无法支持答案 | 需要一定推断但可回答 | 证据充分且答案唯一；T7 为全语料确无答案 |
| `evidence_sufficiency` | 证据 chunk 无法支持答案 | 部分覆盖答案 | 每个 required key_fact 在证据 chunk 原文（跨 chunk 结合相邻 chunk）有支撑；T7 以检索留痕与理由判断 |
| `task_fit` | 完全不符合题型定义 | 部分符合 | 完全符合 T1–T9 定义 |
| `naturalness` | 机器味/模板腔严重 | 尚可但生硬 | 像真实用户提问 |
| `difficulty_accuracy` | 难度明显错标 | 略有偏差 | 与四维 rubric 一致 |

### 2.2 judge-answer（每项 1–5 分）

| 维度 | 1 分 | 3 分 | 5 分 |
|---|---|---|---|
| `answer_evidence_consistency` | 答案与证据矛盾或明显编造 | 大体一致但有细节偏差 | 完全由证据支持、无编造 |
| `key_points_coverage` | 遗漏大部分 required key_facts | 覆盖多数 required 但有遗漏 | 覆盖全部 required key_facts（可选 facts 缺失不降档） |
| `citation_source_support` | 检索上下文不支持回答或包含严重矛盾噪声 | 部分主张可被检索上下文支持 | 回答全部关键主张都被检索上下文/金标证据支持（T7 拒答通过） |
| `citation_explicit_accuracy` | 模型显式引用不存在、错误或不支持结论 | 部分显式引用正确 | 每条模型显式引用均存在且支持其结论；无显式引用按口径 5 分 |

### 2.3 先证据后评分（输出契约配套）

- **judge-question** 先输出 `key_fact_support`（每项 `fact_id` / `status` / `evidence_chunk_ids` / `evidence_excerpt`），再给出六维分数与 `verdict`。
  - `status` 口径：`supported` = fact 全部关键要素（数字/单位/日期/实体/限定语）在证据 chunk 原文可查，或按原文数字 + `derivation` 推导；`partial` = 仅部分要素/需额外假设；`unsupported` = 找不到或矛盾。
- **judge-answer** 先输出 `key_point_results`（每项 `fact_id` / `fact` / `required` / `status` / `evidence`），再给出三维分数与 `verdict`。
  - `status` 只看 `MODEL_ANSWER_JSON.answer` 是否表达该事实：`covered` = 覆盖全部关键要素；`partial` = 部分要素；`missing` = 未出现；即使证据支持该 fact，只要回答没写也不得判 `covered`；可选 fact 缺失不阻塞 `pass`。

### 2.4 verdict 机械规则（减少主观漂移）

- `pass`：所有维度 ≥4 且所有 required key_fact 为 `supported`（question）或 `covered`（answer）；T7 为正确拒答。
- `borderline`：不满足 `pass` 且不满足 `fail`（即任意维度 =3 或任一 required fact 为 `partial`）。
- `fail`：任意维度 ≤2 或任一 required fact 为 `unsupported` / `missing`，或 T7 未拒答/编造。
- 理由文字中的“小瑕疵/可改进”只能写入 `suggestions`，不得据此改判 `borderline`。

---

## 3. 防偏见规则

1. **只依据证据**：不得使用 `EVIDENCE_JSON` 与 `t7_negative_check` 之外的任何知识；证据不足直接降低 `evidence_sufficiency` / 在 `blocking_issues` 说明。
2. **不告知生成来源**：输入不含生成模型/通道信息；judge 不得从风格、标点、长度猜测来源；answer judge 也不得猜测被测系统配置。
3. **必须引用 chunk 原文**：低分理由与 `evidence_excerpt`/`evidence` 必须逐字来自 `chunk_text`（可注明 chunk_id），不得编造原文。
4. **key_fact 逐条核对**：非 T7 必须逐条覆盖 `key_facts[].fact_id`，不得合并、漏项或擅自删除要点。
5. **跨 chunk / 推导容忍**：事实跨相邻 chunk、一步加减/比例/百分比或单位换算（如 `4M = 400 万`）属于正常，不因跨 chunk 或需要一步推导直接判不可回答/错误。
6. **长度与措辞宽容**：同义不同表述不扣分，不因答案更长或更短扣分；不做格式警察（JSON 结构问题由 validator 负责）。
7. **T7 特判**：`answerable=false` 且 `EVIDENCE_JSON=[]` 时，核对 `unanswerable_reason` 与 `t7_negative_check`（`scope=all_chunks`、`hits=0`、`total_chunks` 有效）；不得因没有 gold evidence 扣分。T7 answer 明确拒答即通过，编造作答或“检索为空仍强答”判 fail。
8. **版本归属**：仅用 `doc_title`/`doc_version` 与 chunk 原文识别当前/旧版本，不引入外部版本知识。

---

## 4. 校准集与一致率口径

### 4.1 金标集

- 文件：`evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/judge-calibration-set.jsonl`（10 题，从 50 题中选）。
- 选取原则：覆盖 T1–T9 全部 9 题型、覆盖 D1–D8 全部 8 领域；T7 含 absolute 与 near_miss 各 1 题（含 1 个刻意选入的 borderline 锚点）。
- 金标内容：每题含 `gold_question_judgment`（对齐 judge-question 输出：`key_fact_support` + `scores` + `verdict` + `blocking_issues` + `suggestions`）与 `reference_answer_control.gold_answer_judgment`（对齐 judge-answer 输出，用 `expected_answer + gold_chunk_ids` 做正向自检；真实模型回答在 V3-P8 产生）。
- 标注口径：金标由 assistant（Claude，受用户授权代行审核）按本 rubric 标注，记录为“代理人工金标”；**不冒充人类双人标注**。

### 4.2 一致率口径（LLM–LLM agreement + 人工仲裁）

- 分类判定（`verdict`、`key_fact` 状态）报 exact agreement 与 Cohen's κ；连续分（各维度 1–5）报精确一致率、±1 内一致率与 Spearman。
- 10 题 pilot 样本量小且类别高度不均衡（大多数为 pass），κ 对单例少数类不稳定；P6 只用于证明“金标与 judge 输出可对齐、可计算一致率”，正式 P7 将扩样并执行双 LLM 校准 + 人工仲裁。
- 任何 judge prompt/model/rubric 变更 → 视为新的评分器版本（`judge-question.v1` / `judge-answer.v2` 需升版本），必须重跑校准集，否则历史分数不可比。

### 4.3 当前校验结果（2026-12-17）

| 检查 | judge-question | judge-answer（reference control） |
|---|---|---|
| 金标题数 / 有效输出 | 10 / 10 | 10 / 10 |
| 输出 JSON 结构校验 | 10/10 通过 | 10/10 通过 |
| verdict 一致率 | 9/10（0.90）；κ 受单例少数类影响为 0.0 | 10/10（1.00）；κ 1.00 |
| key_fact 状态一致率 | 21/21（100%） | 21/21（100%） |
| 维度精确一致率 | 40%–90%；±1 内 90%–100% | 80%–100%；±1 内 100% |

**不一致与发现（如实记录）**

1. `v3-t7-d3-0002`（T7 near_miss）：金标 `borderline`，judge 判 `pass`。金标认为 d3-001 原文含“本品不得与其它曲坦类药物同期使用”，若将佐米曲普坦归类为曲坦类则问题可能被部分回答；judge 仅依据 `t7_negative_check` 的专名 0 命中与 `unanswerable_reason` 判 pass。建议 P7 复核该题（收窄为“血清素综合征风险”或更换药物），并考虑 T7 负样本增加类别语义检索。
2. `v3-t4-d7-0005` / `v3-t9-d6-0004`：judge 在自然度/题干措辞（“变化幅度”基线表述）与答案“统一返回 392”的时间条件上曾给出偏严意见；prompt 已补充 verdict 机械规则与 fact status 定义（T4 复跑为 pass；T9 d6-0004 不在最终 10 题金标内，P7 可润色其标准答案表述）。
3. `naturalness` / `difficulty_accuracy` 的 4/5 分边界主观性较高（精确一致率 40%–50%，±1 内 100%）；正式校准应以“±1 内一致 + verdict 一致”为主，并扩大样本。

---

## 5. 运行与复现

运行器：`evals/corpus-full/tools/run_judge_v3.py`（独立拼接 `QUESTION_JSON` / `EVIDENCE_JSON` / `JUDGE_CONTEXT_JSON` / `MODEL_ANSWER_JSON`，调用 GLM，校验输出 JSON，剔除生成来源字段）。

```bash
# judge-question 校准集
python3 evals/corpus-full/tools/run_judge_v3.py \
  --prompt question \
  --questions evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/judge-calibration-set.jsonl \
  --out evals/artifacts/v3-p6-judge/judge-question-calibration.jsonl

# judge-answer 正向自检（expected_answer + gold citations）
python3 evals/corpus-full/tools/run_judge_v3.py \
  --prompt answer --reference-answer \
  --questions evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/judge-calibration-set.jsonl \
  --out evals/artifacts/v3-p6-judge/judge-answer-reference-calibration.jsonl

# 一致率计算
python3 evals/corpus-full/tools/check_judge_calibration_v3.py \
  --kind question \
  --judge-output evals/artifacts/v3-p6-judge/judge-question-calibration.jsonl \
  --out evals/artifacts/v3-p6-judge/question-calibration-agreement.json

python3 evals/corpus-full/tools/check_judge_calibration_v3.py \
  --kind answer \
  --judge-output evals/artifacts/v3-p6-judge/judge-answer-reference-calibration.jsonl \
  --out evals/artifacts/v3-p6-judge/answer-reference-calibration-agreement.json
```

产物：

- `evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/judge-calibration-set.jsonl`
- `evals/artifacts/v3-p6-judge/judge-question-calibration.jsonl`
- `evals/artifacts/v3-p6-judge/judge-answer-reference-calibration.jsonl`
- `evals/artifacts/v3-p6-judge/question-calibration-agreement.json`
- `evals/artifacts/v3-p6-judge/answer-reference-calibration-agreement.json`
