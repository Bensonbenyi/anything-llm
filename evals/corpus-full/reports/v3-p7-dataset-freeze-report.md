# V3-P7 题集定稿与独立 Data Set 版本化报告（2026-12-17）

> 对应计划：[正式计划 03](../../plan/03-dataset-construction.md) V3-P7
> 冻结对象：`evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/`
> 冻结工具：[evals/corpus-full/tools/finalize_pilot_v3.py](../tools/finalize_pilot_v3.py)

## 1. 冻结版本

| 字段 | 值 |
|---|---|
| `dataset_version` | `pilot-v3.0` |
| `qset_version` | `qset-v3-pilot-1` |
| `schema_version` | `v3-pilot` |
| `annotation_version` | `ann-v3` |
| `knowledge_schema_version` | `knowledge-v1` |
| `source_corpus_id` | `corpus-full-380f44b069fc` |
| `status` | `frozen`（2026-12-17） |
| 题目数 | 50（T1 7 / T2 6 / T3 7 / T4 6 / T5 6 / T6 5 / T7 5 / T8 4 / T9 4） |
| 与 qset-v1 关系 | 无混用；qset-v1 已删除，本 Data Set 独立版本化 |

## 2. 产出文件（qset-v3-pilot/）

| 文件 | 内容 / 校验 |
|---|---|
| `dataset-version.json` | 版本清单：corpus 指纹、chunk/embedding 参数、模型、prompt 版本、文件校验和、绑定校验、冻结规则、审核索引 |
| `questions-all.jsonl` | 50 题合并（t1→t9 顺序）；`sha256=4fe7427bf0c15c39b2d4fc749ae56ac25dd7e4959a8daae13025b40bef782829` |
| `README.md` | 题集说明、覆盖矩阵（题型×领域、格式/难度/channel/版本）、证据口径、审核索引、冻结规则、复现命令 |
| `t1.jsonl … t9.jsonl` | 原始按题型文件；每题校验和见 `dataset-version.json.files.per_task` |
| `judge-calibration-set.jsonl` | 10 题 judge 金标校准集（P6） |
| `qc-report.json` / `duplication-report.json` | P5 质控与去重报告 |
| `qc/t7-negative-check.json` / `qc/warnings-review.json` | T7 全语料检索留痕 / WARN 复核结论 |
| `generation-log.json` | P4 生成日志（初版历史留档） |

## 3. 绑定校验结果

| 检查 | 结果 |
|---|---|
| 题目数 / id 唯一 | 50 / 50 唯一 |
| 配额 T1–T9 | 全部精确匹配（7/6/7/6/6/5/5/4/4） |
| `source_corpus_id` | 50/50 = `corpus-full-380f44b069fc` |
| `provenance.dataset_version` / `annotation_version` | 50/50 = `pilot-v3.0` / `ann-v3` |
| `provenance.source_sha256` 绑定 | 50/50 与 `source-sha256.json` + `manifest.json` 复算一致（45 条非空 + 5 条 T7 允许空） |
| 语料级指纹 | `files_total_sha256=8f1dfee518a200df357ea350f42769e2ec4db68b5800e41fc8f19d0c37378857`；`source_manifest_sha256=c925ed7004e8dada706c6ea59076a17b3436d92585d6189f52d34e04ab6f89bd`；`source_sha256_collection=176d90ca0e8b5e3ebafe0c4d184abd4e641c059d7e45b5b83c2ebdd97e84facf` |
| 废弃字段残留 | 题集 `quote` / `evidence_quotes` = 0；知识卡 15 篇 / 1,211 claims 无 `quote`/`evidence_quotes`（collection_sha256=`67029cc3ad32a1c75ca007bebf922145d41e8452f5cebbf0ccc4e4d4ee59d5a9`） |
| 冻结核对 | `finalize_pilot_v3.py --check` → `[OK] pilot-v3.0 冻结状态一致：50 题` |
| P5 strict 校验 | 0 ERROR，1 WARN（已复核），strict_ok=true；自测 27 个 `[OK]` |
| key_facts 闭环 | 119 条（required 113，derivation 14）；证据支撑 119/119；required 答案覆盖 113/113；双向一致 |
| 去重/模板 | 近重复题 0 ERROR / 0 WARN；题干 3-gram 重复率 0.1914；6 字前缀最大占比 0.10 |

## 4. 覆盖与已知边界

- 覆盖：8 领域（D1 10 / D2 7 / D3 6 / D4 5 / D5 5 / D6 9 / D7 4 / D8 4）、4 格式（pdf 37 / docx 7 / md 5 / xlsx 1）、9 题型配额精确；T7 五类负样本各 1；T9 四组真实版本对；chat_mode：chat 5 / query 45；generation_channel：script 13 / llm 37。
- 难度：medium 37 / easy 13 / hard 0（如实记录，无 hard 题；P9 作为限制说明）。
- judge 校准：judge-question 10/10 JSON 合法、verdict 一致 9/10、key_fact 状态 21/21；judge-answer reference control 10/10、key_point 状态 21/21。
- 已知记录不阻塞冻结、交 P8/P9 如实呈现或后续复核：
  1. `v3-t7-d3-0002`（T7 near_miss）金标 borderline vs judge pass（“不得与其它曲坦类同期使用”条款带来语义可答风险）。
  2. `v3-t9-d6-0004` 已清理 claim 编号标注；标准答案“v1 统一返回 392”的时间条件可再润色；`v3-t4-d7-0005` 题干“变化幅度”略模板化。
  3. 4 条知识卡 cross-chunk claim 当前题集未引用（知识卡与 validator 均支持 `support_chunk_ids` 相邻 chunk）。

## 5. 版本冻结规则

- 任何以下变化都必须升 `dataset_version` / `qset_version` 并重跑 P5/P6：`corpus_id`/`source_sha256`/语料指纹、schema/annotation/knowledge schema、生成或 judge 模型/temperature/reasoning_effort、生成/judge prompt/rubric、证据口径、任何冻结题目字段。
- 冻结后不得静默改写 `t*.jsonl` / `questions-all.jsonl`；`finalize_pilot_v3.py --check` 用于发现不一致（不一致退出码 1）。
- 未将 pilot 题并入正式题集；正式计划已调整为 400 正式 + 100 鲁棒性，按 V3 架构另行生成 `formal-v3.0`。

## 6. 复现命令

```bash
# 冻结（生成 questions-all.jsonl 与 dataset-version.json）
python3 evals/corpus-full/tools/finalize_pilot_v3.py

# 冻结核对
python3 evals/corpus-full/tools/finalize_pilot_v3.py --check

# P5 strict 校验
python3 evals/schema/validate_questions_v3.py \
  --knowledge-dir evals/corpus-full/knowledge \
  --t7-report evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/qc/t7-negative-check.json \
  --warnings-review evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/qc/warnings-review.json \
  --qc-report evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/qc-report.json \
  --duplication-report evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/duplication-report.json \
  --strict evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/t*.jsonl
```
