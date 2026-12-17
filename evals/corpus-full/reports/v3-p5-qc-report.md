# V3-P5 validator v3 语义门与自动质检报告（2026-12-17）

> 对应计划：[正式计划 03](../../plan/03-dataset-construction.md) V3-P5
> 校验器：`evals/schema/validate_questions_v3.py`（2026-12-17 新口径：chunk 级证据、无 quote/evidence_quotes、结构化 key_facts）
> 题集：`evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/t1.jsonl … t9.jsonl`（50 题）

## 1. 产出文件

| 文件 | 说明 |
|---|---|
| `evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/qc-report.json` | P5 自动质检报告：summary / semantic_gates / evidence_closure / warnings_review / issues |
| `evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/duplication-report.json` | 去重与模板多样性报告：近重复题、答案重复、gold 复用、3-gram 重复率、前缀分布 |
| `evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/qc/warnings-review.json` | 逐条 WARN 人工结论（validator 1 条 + duplication 5 条） |
| `evals/schema/samples/v3/invalid/`（新增 10 个语义反例） | 覆盖 T2/T3/T5/T6/T7/T8/T9、answer_leak、attribute_fragment（含“并在”“成交价的”），全部纳入 `--self-test` |

> 说明：`evals/datasets/` 被 `.gitignore` 忽略；可提交的汇总记录为本报告与 schema/校验器变更。

## 2. 校验器扩展内容

`validate_questions_v3.py` 在既有结构/质量门（0 ERROR 的 chunk 级支撑、key_facts 双向覆盖）之上新增：

### 2.1 P5 语义门

| 规则 | 级别 | 检查 | 50 题结果 |
|---|---|---|---|
| `claim_chunk_support` | ERROR | 题目引用的 claim `object` 数字/文本由 `chunk_id` + `support_chunk_ids` 原文支撑 | 0 ERROR |
| `attribute_fragment` | ERROR | 题干/答案/key_facts/claim predicate 不含“成交价的”“弟弟顾在”、独立成词“并在”或截断尾词 | 0 ERROR（自测反例命中） |
| `t2_keyword_overlap` | ERROR | T2 题干不含 claim predicate 原文、与证据 chunk 无连续 8 字重合 | 6/6 通过 |
| `t3_cross_evidence` | ERROR | T3 的 claim 证据与 key_facts 证据均覆盖 ≥2 个 chunk | 7/7 通过（修复 1 题，见 §4） |
| `t5_multi_fact` | ERROR | T5 至少 2 个 required 要点 | 6/6 通过 |
| `t5_attribute_soup` | ERROR | T5 答案非“属性：值；”清单拼接、非 key_facts 直接拼接（2-gram < 0.90） | 6/6 通过 |
| `t6_history_dependency` | ERROR | T6 末轮含指代/上下文线索，不能自足到无需 history | 5/5 通过 |
| `t6_history_leak` | ERROR | history 不提前泄露 key_fact、答案数值、答案英文关键词 | 0 ERROR |
| `t7_expected_refusal` / `t7_reason_too_short` | ERROR | T7 答案含拒答语义；原因 ≥20 字 | 5/5 通过 |
| `t7_negative_recheck` | ERROR | 复算 T7 报告 `total_chunks`、`per_term_hits` 与全语料一致 | 5/5 通过，全 0 命中 |
| `t8_target_lock` | ERROR | T8 题干含版本/型号/版本年限定词 | 4/4 通过 |
| `t8_distractor_unrelated` | ERROR | distractor 与题目领域一致且与 gold/题干 2-gram 重合 ≥0.10 | 4/4 通过 |
| `t9_version_pair` | ERROR | 真实新旧版本对；version_context 与知识卡一致；key_facts 同时绑定新旧文档证据 | 4/4 通过 |
| `answer_leak` | ERROR | T2/T3/T5/T6 题干与 expected_answer 3-gram 覆盖 ≥0.60 或中文 LCS ≥12 | 0 ERROR |
| `answer_overlap_high` | WARN | 3-gram 覆盖 ≥0.50 或中文 LCS ≥10 | 1 WARN（已复核） |

### 2.2 报告与严格模式

- 新增 CLI：`--qc-report`、`--duplication-report`、`--warnings-review`、`--strict`。
- `--strict` 要求：ERROR=0、未复核 WARN=0、去重/模板错误=0。
- 未使用“自动收敛删 key_facts”过校验；发现证据绑定不足时优先补齐证据 chunk（本次仅 1 处，见 §4）。

## 3. 校验结果

### 3.1 总览

| 指标 | 结果 |
|---|---|
| 文件 / 记录 | 9 个文件 / 50 条记录 |
| ERROR | **0** |
| WARN | **1**（1/1 已人工复核） |
| `strict_ok` | **true**（`--strict` 退出码 0） |
| 配额 | T1 7 / T2 6 / T3 7 / T4 6 / T5 6 / T6 5 / T7 5 / T8 4 / T9 4 |
| `deprecated_field_residue`（quote/evidence_quotes 残留） | 0 |
| 自测 | 27 个 `[OK]`（合法样例 9 条 + 26 个反例，含 10 个 P5 语义反例），0 FAIL |

### 3.2 证据闭环（key_facts）

| 指标 | 结果 |
|---|---|
| key_facts 总数 | 119 |
| required key_facts | 113 |
| 带 derivation 的 key_facts | 14 |
| 被证据 chunk 支撑 | 119 / 119（100%） |
| required 被 expected_answer 覆盖 | 113 / 113（100%） |
| 双向覆盖一致 | **true** |
| 知识卡 cross-chunk claim 数 | 4（`d4-001-c080` / `d6-002-c005` / `d7-001-c111` / `d3-002-c062`；P3 已校验通过） |
| 题目实际引用的 cross-chunk claim | 0（本批 50 题未用到这 4 条；校验器支持 `support_chunk_ids` 相邻 chunk 支撑） |

### 3.3 语义门统计

| 题型 | 通过 / 总数 |
|---|---|
| T2 | 6 / 6 |
| T3 | 7 / 7 |
| T5 | 6 / 6 |
| T6 | 5 / 5 |
| T7 | 5 / 5 |
| T8 | 4 / 4 |
| T9 | 4 / 4 |
| answer_leak（T2/T3/T5/T6） | 24 条检查，0 ERROR，1 WARN；最大 3-gram 覆盖 0.333，最大中文 LCS 11 |

### 3.4 去重与模板多样性（`duplication-report.json`）

| 指标 | 结果 | 阈值/说明 |
|---|---|---|
| 近重复题 ERROR / WARN | 0 / 0 | Jaccard ≥0.90 或 LCS ≥20 为 ERROR；≥0.80 为 WARN |
| 答案重复 ERROR | 0 | 同任务重复为 ERROR |
| 答案跨任务 WARN | 2（已复核） | 详见 §5 |
| gold 复用 ERROR / WARN | 0 / 3（已复核） | pilot 阈值：>5 WARN，>10 ERROR |
| 题干 3-gram 重复率 | 0.1914 | WARN 0.35 / ERROR 0.50，通过 |
| 6 字前缀去重数 / 最大占比 | 42 / 0.10 | WARN 0.15 / ERROR 0.25，通过 |
| `template_diversity_ok` | true | |

## 4. P5 发现并修复的数据缺口（1 处）

- **`v3-t3-d1-0002`**：`t3_cross_evidence` 报 `key_facts` 证据只绑定 1 个 chunk（`d1-001` 的 `797265df-…`），未体现跨证据。已把 `d1-005` 表格 chunk `3f775006-2bf3-4b30-b744-826d35bde4f5` 补入 `kf-2`/`kf-3` 的 `evidence_chunk_ids`（该 chunk 原文含“额定制冷量,2600,3600,5100,W”与 LF-X7C 参数），并在 `notes` 留痕。未改写题干/答案、未重新生成题目。

## 5. WARN 人工复核结论

复核记录：`qset-v3-pilot/qc/warnings-review.json`（复核人：claude-code，受用户授权代行抽检）。

| 类型 | 对象 | 结论 |
|---|---|---|
| `answer_overlap_high` | `v3-t5-d8-0006` | 题干与答案 11 字公共子串为文档主题/实体名“澜海新区数字装备产业园”，3-gram 覆盖 0.33 低于 WARN 阈值 0.5；不构成答案细节泄漏，保留 |
| `duplicate_answers_cross_task` | `v3-t1-d3-0003` / `v3-t2-d3-0002` | 同源 claim `d3-001-c003`（宁舒汀片生产企业）；T1 直接提问、T2 同义改写，标准答案一致符合题型设计，题干不同，保留 |
| `duplicate_answers_near` | `v3-t2-d1-0001` / `v3-t6-d1-0001` | 同源 claim `d1-001-c021`（排水管/漏水处置）；T2 单轮语义改写 vs T6 带 history 多轮指代，题干与模式不同，保留 |
| `gold_reuse` | `d1-001`（8/50） | D1 核心说明书，承担 T1/T2/T3/T5/T6/T8/T9 多题型覆盖，pilot 仅 15 篇选样，计划内复用 |
| `gold_reuse` | `d2-048`（6/50） | 2025 修订版劳动合同，版本对比/计算题核心文档 |
| `gold_reuse` | `d6-002`（6/50） | NovaBridge API v2 核心参考文档，多题型复用 |

## 6. 已知边界

- 语义门均为确定性启发式（词面/结构/版本/语料复算），不替代 P6 的 LLM judge 与人工抽检；对“答案文本是否引入无证据额外事实”的完整语义核验留待 P6 judge/人工复核。
- `answer_leak` 仅对 T2/T3/T5/T6 启用：T1/T4 模板题题干必然包含主体/操作数标签，T8/T9 题干必须包含版本/型号锁定词，统一阈值会误报。
- T7 负样本已按 query_terms 全语料复算 0 命中；T7 的“只要模型拒答即可”评测口径仍按 P8/P9 实测。

## 7. 复现命令

```bash
python3 evals/schema/validate_questions_v3.py --self-test

python3 evals/schema/validate_questions_v3.py \
  --knowledge-dir evals/corpus-full/knowledge \
  --t7-report evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/qc/t7-negative-check.json \
  --warnings-review evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/qc/warnings-review.json \
  --qc-report evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/qc-report.json \
  --duplication-report evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/duplication-report.json \
  --strict \
  evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/t*.jsonl
```
