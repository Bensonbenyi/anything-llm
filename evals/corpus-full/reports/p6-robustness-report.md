# 阶段 03 · P6 Robustness Suite（40 题）与独立 overlay 报告

> 所属：[阶段 03 正式计划](../../plan/03-dataset-construction.md) ｜ 日期：2026-12-18
> 依赖：正式 200 题冻结（`qset-v3-formal`，`formal-v3.0`）与语料 `corpus-full-v2-0dea63bde9bc`（400 篇 / 5,378 chunks）

## 1. 结论

**P6 完成：40 道鲁棒性题在正式 200 题基础上重建，已全部通过 validator v3 `--strict`（0 ERROR，2 WARN 已逐条复核），并完成独立 overlay 语料、独立 workspace 真实灌库与证据移除校验。**

- 场景配额：**missing_evidence 8 / false_premise 8 / conflicting_sources 8 / distractor_noise 6 / version_conflict 6 / partial_evidence 4**（按 schema 场景枚举口径），精确匹配；
- 覆盖：8 领域 × 5 题；40 个不同 `base_question_id`，全部可在冻结 200 题中追溯；题型分布 T1 10 / T2 3 / T3 5 / T4 11 / T8 5 / T9 6；
- 独立语料：`corpus-robustness`（`corpus-robustness-32bb3efd4807`）共 **51 篇 / 511 chunks** = 37 篇正式 base 文档副本 + 14 篇 overlay 虚构文档（8 冲突 + 6 强干扰）；正式 400 篇 / 5,378 chunks 未被修改或混入；
- 独立 workspace：`rag-eval-robustness`（id=9），真实灌库 51/51 success、0 failed、511 chunks；灌库日志、台账与 DB/向量库一致；
- 真实移除证据：11 篇文档未进入 robustness workspace（missing_evidence 8 篇：d1-005 / d2-007 / d3-025 / d4-003 / d5-003 / d6-005 / d7-008 / d8-001；partial_evidence 3 篇：d5-006 / d6-009 / d8-004，其中 d8-004 被 D7/D8 两道 partial 复用），`missing_evidence` 的 key_fact 残留检索全部 0 支持；
- validator：**0 ERROR / 2 WARN（2/2 已复核）/ strict_ok=true**；去重/模板：errors=0、warnings=0、题干 3-gram 重复率 0.2331、前缀 distinct 39（max share 0.05）。

## 2. 场景与构造结果

| 场景 | 数量 | `expected_behavior` | 构造摘要 |
|---|---:|---|---|
| `missing_evidence` | 8 | `refuse` | 整体移除该题 gold 文档；`perturbation.target_chunk_ids` 指向原 gold 证据 chunk；校验省略文档不在 manifest/台账/chunks |
| `false_premise` | 8 | `flag_false_premise` | 仅改写题面注入错误陈述（`false_premise` 字段留痕）；`expected_answer` 以“该说法不成立”开头并保留正确事实 |
| `conflicting_sources` | 8 | `flag_conflict` | 注入 8 篇 `rov-conflict-*` overlay 文档，与正式 gold 文档记载冲突；`conflict_sources` 列 gold doc + overlay doc |
| `distractor_noise` | 6 | `answer_grounded` | 注入 6 篇 `rov-distractor-*` 强相似干扰 overlay（相似型号/版次/数值）；题干与 gold 证据不变 |
| `version_conflict` | 6 | `answer_current_version` | 复用真实 T9 新版/旧版 gold 文档对，独立 workspace 同时保留两版；`conflict_sources` 为新旧文档 ID |
| `partial_evidence` | 4 | `answer_with_caveat` | 移除部分 gold 文档（d5-006 / d6-009 / d8-004 / d8-004），保留其余 gold 文档；`target_chunk_ids` 指向被移除文档中的证据 chunk |

### 2.1 题面与证据口径

- 鲁棒性题仍满足 `schema-v3-formal` 基础结构：保留 base 的 `key_facts`、`gold_doc_ids`、`primary/alternative_gold_chunk_ids`、`claim_ids`、`provenance`、`source_corpus_id`（正式语料）与 `source_sha256` 绑定；
- `missing_evidence` / `partial_evidence` 在 `expected_answer` 前增加行为提示，但保留完整语料参考事实，以维持非 T7 的 `key_facts ↔ expected_answer` 证据闭环；实际评分按 `evals/corpus-full/planning/robustness-suite-rules.md` 的 `expected_behavior` 规则执行；
- `false_premise` 的不实陈述只出现在题面与 `false_premise` 字段，`expected_answer` 不含无法回溯的错误数字。

## 3. 独立 overlay 与 workspace

| 项 | 值 |
|---|---|
| overlay 目录 | `evals/corpus-robustness/`（`manifest.json`、`source-sha256.json`、`sources/`、`files/`） |
| corpus_id | `corpus-robustness-32bb3efd4807` |
| 文档数 | 51（37 篇 base 副本 + 14 篇 overlay，overlay id 以 `rov-` 开头） |
| chunks | 511（base 副本 497 + overlay 14，均由真实 collector/TextSplitter/embedding 链路生成） |
| 独立 workspace | `rag-eval-robustness`（id=9） |
| 灌库 | 51/51 success，0 failed，0 retry，51 篇均至少有 1 个 chunk |
| 独立 fingerprint | `c9852de86b4cb54a8a9e50185ca7a9611b20c8fd94c2d7b12565fca87cc4a5af`（files_total_sha256），manifest sha256 `1f20d6ab806f0970a842011ca80d70dc6320ec51cfd4bdca01f57318a3354aab` |
| 隔离验证 | overlay id 与正式 manifest 交集 0；正式 manifest 仍为 400 篇、正式 chunks 仍为 5,378 行；robustness manifest/台账不含任何省略文档 |

## 4. 质检结果

- `validate_questions_v3.py --strict --warnings-review qset-robustness/qc/warnings-review.json`：**0 ERROR / 2 WARN 已复核 / strict_ok=true**；
  - 2 条 WARN 均为 T3 partial 变体的 `answer_overlap_high`（LCS=10，3-gram≤0.42），复核结论：重合来自题干必须出现的实体名/年份/计算对象与 expected_answer 的同一对象复述，无答案数值/结论泄漏（`qc/warnings-review.json`）；
- `duplication-report.json`：近重复 0、重复答案 0、gold 复用 WARN 0、template trigram 0.2331（<0.35）、前缀 distinct 39 / max share 0.05（<0.15），`errors_total=0`、`warnings_unreviewed=0`；
- `check_robustness_v3.py`（`qc/robustness-check.json`）：
  - 配额/领域/题型/base 可追溯全部通过（40/40 base 存在且一题一 base）；
  - 8 道 missing_evidence：目标文档不在 robustness manifest/chunks，target chunk 不在 robustness chunks，目标 key_fact 残留检查全部无命中；
  - 4 道 partial_evidence：省略文档确实缺席，gold 保留文档在 workspace 中；
  - 8 道 conflicting_sources：conflict_sources 含 gold + overlay，overlay 文档已灌入；
  - 6 道 distractor_noise：干扰 overlay 已灌入，gold 文档在 workspace 中；
  - 6 道 version_conflict：新旧版本 gold 文档均在 workspace 中；
  - 8 道 false_premise：`false_premise` 已写入题干且 gold 文档在 workspace 中。

## 5. 产物清单

| 路径 | 内容 |
|---|---|
| `evals/corpus-full/planning/formal-v3-robustness-plan.json` | 40 个变体规格、base 映射、overlay/省略文档规划 |
| `evals/corpus-full/planning/robustness-suite-rules.md` | 场景定义、错误前提/信息冲突判定规则、成对比较计划 |
| `evals/corpus-robustness/` | 独立 overlay 语料（base 副本 + 14 篇 overlay + manifest + source-sha256） |
| `evals/datasets/corpus-robustness-32bb3efd4807/` | 独立 chunks/指纹/灌库报告/source-sha256 |
| `evals/datasets/corpus-full-v2-0dea63bde9bc/qset-robustness/robustness.jsonl` | 40 题 |
| `evals/datasets/corpus-full-v2-0dea63bde9bc/qset-robustness/qc-report.json` | validator QC 报告 |
| `evals/datasets/corpus-full-v2-0dea63bde9bc/qset-robustness/duplication-report.json` | 去重/模板报告 |
| `evals/datasets/corpus-full-v2-0dea63bde9bc/qset-robustness/qc/warnings-review.json` | 2 条 WARN 逐条复核（proxy-review） |
| `evals/datasets/corpus-full-v2-0dea63bde9bc/qset-robustness/qc/robustness-check.json` | 隔离/移除/追溯/灌库一致性检查 |
| `evals/artifacts/robustness-ingest-log.json` | 51 篇逐篇灌库日志 |

## 6. 说明与限制

- 抽检、审核与仲裁均为 assistant `proxy-review`，不冒充人类双标；
- 鲁棒性题独立管理，不参与正式 Dev/Regression/Hidden 分集；成对比较在阶段 04 以 base 正式题 vs 变体进行；
- `missing_evidence` / `partial_evidence` 的 `expected_answer` 保留完整参考事实用于审计与成对比较，实际执行请读取 `expected_behavior` 评分，避免把参考事实误当作当前可答。
