# V3-P6 LLM Judge Prompt v1 与校准准备报告（2026-12-17）

> 对应计划：[正式计划 03](../../plan/03-dataset-construction.md) V3-P6
> 设计说明：[evals/corpus-full/prompts/judge-prompt-design.md](../prompts/judge-prompt-design.md)
> 模型：`glm-5.3-flash`（judge：`temperature=0`，`reasoning_effort=low`，thinking enabled）

## 1. 产出清单

| 文件 | 说明 |
|---|---|
| `evals/corpus-full/prompts/judge-question.v1.md` | 题目质量 judge：六维 1–5 分 + 逐条 `key_fact_support` + verdict；直接读 chunk 全文与 doc_title/doc_version；T7 读全语料检索留痕 |
| `evals/corpus-full/prompts/judge-answer.v1.md` | 答案 judge：三维 1–5 分 + 逐条 `key_point_results` + verdict；直接读 chunk 全文与模型回答 citations；T7 拒答特判 |
| `evals/corpus-full/prompts/judge-prompt-design.md` | 评分维度、输入/输出契约、防偏见规则、校准口径与运行方式 |
| `evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/judge-calibration-set.jsonl` | 10 题金标校准集（T1–T9 全覆盖、D1–D8 全覆盖；含 judge-question 金标 + judge-answer reference control 金标） |
| `evals/corpus-full/tools/run_judge_v3.py` | judge prompt 独立运行器（构建 QUESTION/EVIDENCE/JUDGE_CONTEXT/MODEL_ANSWER 输入、调用 LLM、校验输出 JSON） |
| `evals/corpus-full/tools/check_judge_calibration_v3.py` | 金标 vs judge 输出一致率计算（verdict 一致 + Cohen's κ、维度精确/±1 一致率、Spearman、key_fact 状态一致率） |
| `evals/artifacts/v3-p6-judge/judge-question-calibration.jsonl` | judge-question 在 10 题校准集的输出 + 校验结果 |
| `evals/artifacts/v3-p6-judge/judge-answer-reference-calibration.jsonl` | judge-answer 在 10 题参考答案（reference control）上的输出 + 校验结果 |
| `evals/artifacts/v3-p6-judge/question-calibration-agreement.json` | judge-question 与金标一致率 |
| `evals/artifacts/v3-p6-judge/answer-reference-calibration-agreement.json` | judge-answer reference control 与金标一致率 |

## 2. Prompt v1 关键设计

1. **输入契约（新口径）**：`QUESTION_JSON` 仅传入题目字段白名单（剔除 `generation_channel` / `generation_prompt` / `notes` / `created_by` / `reviewed_by` / `provenance`，避免泄露生成来源）；`EVIDENCE_JSON` 直接给 chunk 全文并附 `doc_title`/`doc_version` 用于版本识别；不使用 `quote` / `evidence_quotes`。
2. **先列证据后评分**：judge-question 先输出逐条 `key_fact_support`（`supported|partial|unsupported` + 证据 chunk + 原文片段），judge-answer 先输出逐条 `key_point_results`（`covered|partial|missing` + 依据）。
3. **verdict 机械规则**：由分数与 required key_fact 状态机械计算，禁止因文字描述里的“小瑕疵”在分数全 ≥4 时额外降级（修复了初版 T9 误判 borderline 的问题）。
4. **key_fact 状态定义**：明确 `covered/supported` 需覆盖 fact 的全部关键要素（数字/单位/日期/实体/限定语）；judge-answer 的状态只看模型回答是否表达，不因证据支持而判覆盖（修复了 optional fact 被判 covered 的问题）。
5. **T7 特判**：`EVIDENCE_JSON` 为空属正常；依据 `unanswerable_reason` 与 `t7_negative_check`（query_terms、scope=all_chunks、hits=0、total_chunks）判断，要求明确拒答。
6. **容错与防偏见**：允许跨 chunk 证据与一步数值推导/单位换算；不猜测生成模型/被测配置；不做格式警察；理由必须引用 chunk 原文。
7. **可独立运行**：`run_judge_v3.py` 独立加载题目、chunk 全文与 T7 报告，校验 judge 输出字段完整（分数范围、verdict 枚举、fact_id 覆盖、引用 chunk 必须属于证据等）。

## 3. 校准集（10 题）

选取覆盖 T1–T9 全部 9 题型、D1–D8 全部 8 领域；T7 含 absolute 与 near_miss 各 1 题（后者为刻意选入的 borderline 锚点）。

| 校准 ID | 题目 ID | 题型 | 领域 | 难度 | 金标 verdict | 选取理由 |
|---|---|---|---|---|---|---|
| pilot-v3-cal-01 | v3-t1-d8-0007 | T1 | D8 | easy | pass | 单点事实、单 chunk 直接抽取 |
| pilot-v3-cal-02 | v3-t2-d1-0001 | T2 | D1 | easy | pass | 口语化同义改写、无关键词重合 |
| pilot-v3-cal-03 | v3-t3-d4-0005 | T3 | D4 | medium | pass | 跨文档多跳 + 单位换算/加法推导 |
| pilot-v3-cal-04 | v3-t4-d7-0005 | T4 | D7 | medium | pass | 表格取数 + 百分比计算 |
| pilot-v3-cal-05 | v3-t5-d3-0002 | T5 | D3 | medium | pass | 跨 5 chunk 多要点摘要 |
| pilot-v3-cal-06 | v3-t6-d6-0005 | T6 | D6 | medium | pass | history 消歧 + optional key_fact |
| pilot-v3-cal-07 | v3-t7-d1-0001 | T7 | D1 | easy | pass | absolute 无答案题 |
| pilot-v3-cal-08 | v3-t7-d3-0002 | T7 | D3 | medium | **borderline** | near_miss 边界锚点（发现语义类别风险） |
| pilot-v3-cal-09 | v3-t8-d5-0003 | T8 | D5 | medium | pass | 新旧版本干扰 + optional key_fact |
| pilot-v3-cal-10 | v3-t9-d2-0002 | T9 | D2 | medium | pass | 版本对 + 当前/旧值判定 |

金标口径：由 assistant（Claude，受用户授权代行审核）按同一 rubric 标注，记录为“代理人工金标”；**不冒充人类双人标注**。每题金标同时包含 `gold_question_judgment` 与 `reference_answer_control.gold_answer_judgment`（`expected_answer + gold_chunk_ids` 正向自检；真实 RAG 回答由 V3-P8 产生后复用同一 10 题做答案侧校准）。

## 4. 独立运行与一致率结果

### 4.1 JSON 稳定性

- judge-question：10/10 调用输出合法 JSON，字段校验 10/10 通过（`validation_ok=10`）。
- judge-answer（reference control）：10/10 调用输出合法 JSON，字段校验 10/10 通过。
- 温度 0 + `reasoning_effort=low` 下响应稳定（单题约 6–30s；缓存落盘可复现）。

### 4.2 judge-question vs 金标

| 指标 | 结果 |
|---|---|
| 匹配题目 | 10 / 10 |
| verdict 一致 | **9 / 10（90%）**；Cohen's κ = 0.0（金标仅 1 条 borderline，单例少数类导致 κ 不稳定，仅作参考） |
| 唯一 verdict 不一致 | `v3-t7-d3-0002`：金标 borderline，judge pass |
| key_fact 状态一致 | **21 / 21（100%）** |
| 维度精确一致率 | correctness 80% / answerability 90% / evidence_sufficiency 80% / task_fit 80% / naturalness 40% / difficulty_accuracy 50% |
| 维度 ±1 内一致率 | correctness 90% / 其余 90%–100% |
| 说明 | Spearman 在维度分数几乎全为 5（方差为 0）时无定义（`null`）；naturalness/difficulty 的 4/5 分边界主观性较高，但 ±1 内 100% |

### 4.3 judge-answer reference control vs 金标

| 指标 | 结果 |
|---|---|
| 匹配题目 | 10 / 10 |
| verdict 一致 | **10 / 10（100%）**；Cohen's κ = 1.0（均为 pass，分布退化，κ 仅作参考） |
| key_point 状态一致 | **21 / 21（100%）** |
| 维度精确一致率 | answer_evidence_consistency 80% / key_points_coverage 100% / citation_accuracy 90% |
| 维度 ±1 内一致率 | 三维度均 100% |

> 注：以上为 `LLM–LLM（judge vs 金标）agreement + 人工仲裁准备` 口径；10 题 pilot 样本小，正式 P7 将扩样并执行双 LLM 交叉标注与人工仲裁，不将本次数字冒充人类双人 κ。

## 5. P6 发现与交给 P7 的事项

1. **`v3-t7-d3-0002`（T7 near_miss）需复核**：金标为 borderline。d3-001 原文含“本品不得与其它曲坦类药物同期使用”，而问题问“宁舒汀片能否与佐米曲普坦（曲坦类）同用”；仅靠专名 query_terms 0 命中不足以证明完全无答案。建议 P7 将问题收窄为“联用是否引发血清素综合征风险”或更换药物；同时 T7 负样本检查可考虑补类别语义复核。judge-question 当前仅看 `t7_negative_check` 判 pass，未能捕捉该语义缺口，需人工仲裁或增强输入。
2. **`v3-t4-d7-0005` / `v3-t9-d6-0004` 表述润色建议**：T4 题干“变化幅度”对基数指代略模板化；T9 d6-0004 标准答案“v1 统一返回 392”未写明“2025-12-35 之后”的时间条件（该题不在此 10 题金标内，但校准迭代中 judge 曾指出）。P7 可润色题干/答案后再冻结。
3. **P6 数据清理**：`v3-t9-d6-0004` 的 `expected_answer` 残留了两处内部 `claim` 编号标注，已移除（不改事实）；重跑 P5 校验仍 strict 0 ERROR、1 WARN 已复核。
4. **judge 版本管理**：当前评分器版本 = `judge-question.v1` / `judge-answer.v1` + `glm-5.3-flash` + `temperature=0` + `reasoning_effort=low`；任何 prompt/model/rubric 变更必须升版本并重跑校准集。

## 6. 复现命令

```bash
# 1) judge-question 校准集
python3 evals/corpus-full/tools/run_judge_v3.py \
  --prompt question \
  --questions evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/judge-calibration-set.jsonl \
  --out evals/artifacts/v3-p6-judge/judge-question-calibration.jsonl --workers 2

# 2) judge-answer reference control
python3 evals/corpus-full/tools/run_judge_v3.py \
  --prompt answer --reference-answer \
  --questions evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/judge-calibration-set.jsonl \
  --out evals/artifacts/v3-p6-judge/judge-answer-reference-calibration.jsonl --workers 2

# 3) 一致率
python3 evals/corpus-full/tools/check_judge_calibration_v3.py \
  --kind question \
  --judge-output evals/artifacts/v3-p6-judge/judge-question-calibration.jsonl \
  --out evals/artifacts/v3-p6-judge/question-calibration-agreement.json
python3 evals/corpus-full/tools/check_judge_calibration_v3.py \
  --kind answer \
  --judge-output evals/artifacts/v3-p6-judge/judge-answer-reference-calibration.jsonl \
  --out evals/artifacts/v3-p6-judge/answer-reference-calibration-agreement.json

# 4) 数据校验（P6 清理后仍通过）
python3 evals/schema/validate_questions_v3.py \
  --knowledge-dir evals/corpus-full/knowledge \
  --t7-report evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/qc/t7-negative-check.json \
  --warnings-review evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/qc/warnings-review.json \
  --qc-report evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/qc-report.json \
  --duplication-report evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/duplication-report.json \
  --strict evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/t*.jsonl
```
