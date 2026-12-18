# 阶段 03 · P5 正式题集（200 题）与 Judge 校准报告

> 所属：[阶段 03 正式计划](../../plan/03-dataset-construction.md) ｜ 日期：2026-12-18
> 语料版本：`corpus-full-v2-0dea63bde9bc`（400 篇 / 5,378 chunks）｜选样：`formal-v3-selection.json`（80 篇）｜知识卡：80 份 / 5,744 claims
> 题集目录：`evals/datasets/corpus-full-v2-0dea63bde9bc/qset-v3-formal/`

## 1. 结论

**P5 完成：200 道正式题全部生成并通过 validator v3 `--strict`（0 ERROR；15 条 WARN 已逐条复核）；精确配额、难度 60/100/40、证据闭环 100%、去重/模板达标；judge-question v1 / judge-answer v2 完成 20 题双 LLM 交叉校准与仲裁留痕。**

- 200 题 = 8 领域 × 25；任务配额 **T1 32 / T2 28 / T3 40 / T4 22 / T5 20 / T6 18 / T7 16 / T8 14 / T9 10**；
- 分集：每领域 Dev 5 / Regression 15 / Hidden 5 题（全体 40 / 120 / 40），题目 gold 文档全部来自对应分集的 2 / 6 / 2 篇文档池；
- T3 子类型：同领域同文档跨 chunk 10 / 同领域跨文档 15 / 跨领域同知识库 5 / 跨领域跨文档 10；
- T7 负样本：absolute 5 / near_miss 3 / temporal 3 / entity_absent 2 / out_of_scope 3；16/16 全语料检索 0 命中；
- 难度：Easy 60 / Medium 100 / Hard 40（经四维 rubric 代理校准）；
- 证据闭环：484 个 key_facts（required 481），证据 chunk 支撑 **100%**、required 被 expected_answer 覆盖 **100%**、双向一致 true；`quote`/`evidence_quotes` 残留 0；
- 去重/模板：近重复题 0、同任务重复答案 0、gold 复用无 ERROR（9 个 WARN 已复核）、题干 3-gram 重复率 0.2863、6 字前缀 173 个/最大占比 0.025；
- 校验严格模式：`errors=0, warnings=15, warnings_reviewed=15, strict_ok=true`，CLI `--strict` 退出码 0。

## 2. 生成与配额

- 计划文件：`evals/corpus-full/planning/formal-v3-question-plan.json`（200 specs：任务/领域/分集/文档/claim/难度目标/T3 子类型/T7 类型）；
- 生成器：`generate_questions_v3.py`（切到 `corpus-full-v2-0dea63bde9bc`、`formal-v3-selection.json`、`qset-v3-formal`、`schema_version=v3-formal`、`dataset_version=formal-v3.0`）；
- 通道：T1 32 / T4 22 为脚本通道（`generation_channel=script`，其中 T4 由 LLM 选材+脚本复核计算）；T2/T3/T5/T6/T7/T8/T9 146 题为 LLM 通道（`llm`）；
- 首轮生成 193/200 成功，7 题失败后分两轮定向重试全部补齐（最终 200/200）：
  - 失败原因集中在 key_fact 证据重合/expected_answer 覆盖/history 泄数字/T8 题干未锁版本；
  - 增强 `GENERIC_NOTE` 证据措辞硬要求与 T2/T3/T5/T6/T8 补充提示；
  - 2 题调整到同分集替代文档：`v3-t2-d5-0016`（d5-012→d5-015）、`v3-t6-d7-0014`（d7-001→d7-004）、`v3-t5-d3-0005`（d3-009→d3-010）、`v3-t8-d1-0002`（target 改为 d1-042/干扰 d1-043），均在原分集内。

### 2.1 任务 × 领域配额（实际生成 200 题）

| 领域 | T1 | T2 | T3 | T4 | T5 | T6 | T7 | T8 | T9 | 合计 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| D1 | 4 | 4 | 5 | 3 | 1 | 2 | 2 | 2 | 2 | 25 |
| D2 | 4 | 3 | 5 | 2 | 3 | 2 | 2 | 2 | 2 | 25 |
| D3 | 4 | 4 | 5 | 3 | 2 | 2 | 2 | 2 | 1 | 25 |
| D4 | 4 | 4 | 5 | 2 | 3 | 2 | 2 | 2 | 1 | 25 |
| D5 | 4 | 3 | 5 | 0 | 5 | 3 | 2 | 2 | 1 | 25 |
| D6 | 4 | 4 | 5 | 2 | 3 | 2 | 2 | 2 | 1 | 25 |
| D7 | 4 | 3 | 5 | 8 | 0 | 1 | 2 | 1 | 1 | 25 |
| D8 | 4 | 3 | 5 | 2 | 3 | 4 | 2 | 1 | 1 | 25 |
| **合计** | **32** | **28** | **40** | **22** | **20** | **18** | **16** | **14** | **10** | **200** |

## 3. 质检与修复

### 3.1 发现并修复的问题

| 问题 | 处理 |
|---|---|
| T1 答案重复（`v3-t1-d5-0017` / `v3-t1-d5-0018` 均问“作者”且 expected_answer 完全相同） | `v3-t1-d5-0018` 改用同文档 claim `d5-002-c004`（体裁），重出后答案不同 |
| 双 LLM 校准发现的源数据矛盾（`v3-t3-d7-0031` 原题用初版表 54.21% 反推全年收入得 125807/16.3%，与表内合计 123500/14.14% 矛盾；54.21% 实际对应更正版 125800） | 定向修复为标准初版口径题（123500/108200/增长额 15300/增长率 14.14%），更换 claim 与证据 chunk，重审双 LLM 均 pass；见 `qc/targeted-repairs.json` |
| 难度初步分布 63/100/37 | 按四维 rubric 代理校准 6 题：3 道 Easy→Medium（多 chunk/多要点/跨表计算），3 道 Medium→Hard（5 chunk/2 文档/版本或跨公司多跳）；最终 60/100/40，见 `qc/difficulty-calibration.json` |
| 15 条 `answer_overlap_high` WARN + 9 条 `gold_reuse` WARN | 逐条复核并写入 `qc/warnings-review.json`（proxy-review）；均为题干必须提及的实体/属性名与跨文档核心锚点复用，无答案数值/结论泄漏，无克隆 |

### 3.2 最终校验（`qc-report.json` / `duplication-report.json`）

| 项 | 结果 |
|---|---|
| validator 文件/记录 | 9 文件 / 200 题 |
| ERROR / WARN | **0 / 15**（15/15 已复核） |
| `strict_ok` | **true**（`--strict` 退出码 0） |
| key_facts 证据支撑 / required 覆盖 | 484/484（100%） / 481/481（100%），双向一致 true |
| deprecated 字段残留 | 0 |
| 近重复题 / 重复答案 ERROR | 0 / 0 |
| 模板 3-gram 重复率 / 前缀最大占比 | 0.2863（<0.35） / 0.025（<0.15） |
| T5 证据跨度 | 全部 ≤3 gold chunks（≤topN 4） |
| T6 | 18/18 `chat` 模式，history 2–3 轮 |
| T7 全语料留痕 | 16/16 在 `qc/t7-negative-check.json`，scope=all_chunks、total_chunks=5378、hits=0；3 条 near_miss 均完成类别语义复核（`qc/t7-near-miss-review.json`） |
| 跨 chunk claim 使用 | 2 条（`d1-042-c021`、`d4-011-c005`），对应相邻 support chunk 已入 gold |

## 4. Judge 校准（20 题 = 10%）

- 校准集：`judge-calibration-set.jsonl`（20 题；覆盖 T1–T9 全部、D1–D8 全部（每领域 2–3 题）、T7 五类各 1 题；含 task/domain/split/selection_reason/gold judgments）；
- 评分器：`judge-question.v1.md`（6 维 + key_fact_support）与新建 `judge-answer.v2.md`（拆分 `GOLD_EVIDENCE_JSON` / `RETRIEVED_CONTEXT_JSON`；引用准确率拆为 `citation_source_support` 与 `citation_explicit_accuracy`；`citations_origin=auto_retrieval_sources/none` 时不扣显式引用分）；
- 双 LLM 独立标注：**A = glm-5.3-flash，B = glm-4-flash**（temperature=0, reasoning_effort=low），80/80 输出 JSON 合法；
- 双 LLM 一致率（A vs B）：

| 指标 | judge-question | judge-answer v2（reference control） |
|---|---|---|
| verdict 一致 | 19/20 = 95% | 20/20 = 100% |
| key_fact / key_point 状态一致 | 20/20 = 100% | 20/20 = 100% |
| 维度 ±1 内一致 | 全部 20/20 | 全部 20/20 |

- 仲裁记录：`qc/judge-calibration-arbitration.jsonl`（1 条 verdict 分歧 `v3-t1-d6-0021`：A borderline / B pass → 代理复核采纳 A borderline，附自然度提醒；另上述 `v3-t3-d7-0031` 经代理复核发现源数据矛盾并修复后 A/B 重判均 pass）；
- 对手工/仲裁金标的一致率见 `qc/judge-calibration-report.json`，prompt 冻结指纹见 `judge-prompts-freeze.json`（judge-question.v1 / judge-answer.v2 sha256）。
- 说明：仲裁/金标为 assistant `proxy-review`，非人类双标；双 LLM 为同厂不同模型（A/B）。

## 5. 产物清单（`qset-v3-formal/`）

| 路径 | 内容 |
|---|---|
| `t1.jsonl … t9.jsonl` | 200 题（按题型分文件） |
| `qc-report.json` | validator v3 QC 报告（0 ERROR / 15 WARN 已复核 / strict_ok=true） |
| `duplication-report.json` | 去重/模板多样性报告（errors_total=0） |
| `qc/t7-negative-check.json` | T7 全语料 16 题检索留痕（total_chunks=5378，hits 全 0） |
| `qc/warnings-review.json` | WARN 逐条复核（15 validator + 9 duplication） |
| `qc/difficulty-calibration.json` | 四维 rubric 难度校准记录（6 题调整 → 60/100/40） |
| `qc/targeted-repairs.json` | 定向修复记录（v3-t3-d7-0031 等） |
| `qc/t7-near-miss-review.json` | T7 near_miss 类别语义复核（3/3 confirmed_unanswerable） |
| `qc/self-check.json` | 六性质自查（配额/证据闭环/strict/去重模板/T7/near_miss/分集隔离） |
| `qc/split-assignment.json` | 200 题 → Dev/Regression/Hidden 分集映射（供 P7 分集冻结） |
| `generation-log.json` | 200 题生成日志（首轮 193 + 7 题两轮重试合并） |
| `judge-calibration-set.jsonl` | 20 题双 LLM 校准集（含仲裁后 gold judgments） |
| `judge-prompts-freeze.json` | judge 评分器版本/模型/prompt sha256 冻结 |
| `qc/judge-calibration-report.json` / `qc/judge-calibration-arbitration.jsonl` | 校准一致率报告与仲裁记录 |

## 6. 下一步

- **P6**：基于冻结的 200 题产出独立 `qset-robustness/robustness.jsonl`（40 题，6 场景 8/8/8/6/6/4）与独立 overlay/workspace；
- **P7**：按 `qc/split-assignment.json` 生成 `questions-all.jsonl` 与 dev(40)/regression-full(120)/regression-smoke(~20)/hidden(40) 分集，产出 `dataset-version.json` 并按 `judge-prompts-freeze.json` 绑定版本冻结 `formal-v3.0`。
