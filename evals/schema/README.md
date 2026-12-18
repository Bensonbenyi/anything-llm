# 题集 Schema 与校验工具（V3 正式口径）

> 所属：[阶段 03 评测数据集与题集构建](../plan/03-dataset-construction.md) ｜ 方案依据：[RAG_EVAL_PLAN.md](../../RAG_EVAL_PLAN.md) 第 3 章
> 状态（2026-12-17）：正式 P1 完成——`schema-v3-pilot` 已正式化为 **`schema-v3-formal`**（`schema_version=v3-formal`、`dataset_version=formal-v3.0`）；旧 Schema v1/v2 与 pilot 样例已删除。正式题集 `formal-v3.0`（200 正式题 + 40 鲁棒性题）唯一口径。

## 目录

```
evals/schema/
├── README.md                    # 本文件
├── schema-v3.md                 # v3-formal 字段规范（chunk 级证据、结构化 key_facts、鲁棒性字段、near_miss_review、T1 范围门）
├── validate_questions_v3.py     # 唯一校验器：结构 + 证据闭环 + 语义门 + T1 范围歧义 + 鲁棒性字段 + 去重/模板报告 + strict
└── samples/v3/
    ├── valid-all-types.jsonl    # T1–T9 合法样例（v3-formal）
    ├── valid-edge-cases.jsonl   # T7 near_miss（含 near_miss_review）+ suite=robustness 合法样例
    ├── strict-smoke.jsonl       # P4 strict 冒烟样例（9 条，题干前缀分散）
    ├── strict-smoke-warnings-review.json  # strict 冒烟 WARN 复核（gold_reuse|d1-001）
    ├── fixture-knowledge/       # 配套 fixture 知识卡
    ├── fixture-corpus/corpus-full-v2-fixture/chunks.jsonl  # 自包含 fixture chunk 台账
    ├── t7-negative-check.json   # T7 全语料检索留痕 fixture
    └── invalid/                 # 结构/质量门/语义门/新增门反例（每个文件至少命中 1 条预期规则）
```

## 关键口径

- 取消 `claim.quote` 与 `evidence_quotes`；证据权威回到 chunk 原文，跨 chunk 通过 `support_chunk_ids` / gold chunk 集合纳入相邻 chunk。
- `key_facts` 为结构化原子评分点：`{fact_id, text, required, evidence_chunk_ids, derivation?}`；required fact 必须被证据 chunk 支撑且被 `expected_answer` 覆盖，答案不得引入无证据事实。
- 证据字段：`gold_doc_ids` / `primary_gold_chunk_ids` / `alternative_gold_chunk_ids` / `evidence_groups` / `gold_chunk_ids` / `distractor_chunk_ids`（T8）。
- 条件字段：`history`（T6）、`negative_type` + `unanswerable_reason`（T7）、`near_miss_review`（T7 near_miss 必填）、`version_context` + `version_sensitive`（T9）、`provenance`。
- 正式版字段：`suite=robustness` + `scenario` / `base_question_id` / `variant_type` / `expected_behavior` / `perturbation` / `false_premise` / `conflict_sources`（见 `schema-v3.md` §3.6）。
- 新增确定性门：`t1_scope_ambiguous`（T1 同实体/属性跨文档冲突值缺限定）、`t7_missing_near_miss_review` / `t7_invalid_near_miss_review`、`robustness_fields_on_formal` / `robustness_missing_requirement` / `robustness_invalid_field`。

## 常用命令

```bash
# 自测：合法样例（含边界样例）+ 全部非法反例（使用自包含 fixture-corpus，不依赖本地语料数据）
python3 evals/schema/validate_questions_v3.py --self-test

# 校验正式题集（P5，strict）
python3 evals/schema/validate_questions_v3.py \
  --knowledge-dir evals/corpus-full/knowledge \
  --t7-report evals/datasets/<corpus_id>/qset-v3-formal/qc/t7-negative-check.json \
  --warnings-review evals/datasets/<corpus_id>/qset-v3-formal/qc/warnings-review.json \
  --qc-report evals/datasets/<corpus_id>/qset-v3-formal/qc-report.json \
  --duplication-report evals/datasets/<corpus_id>/qset-v3-formal/duplication-report.json \
  --strict evals/datasets/<corpus_id>/qset-v3-formal/t*.jsonl

# 语料 v2 账本 / 源文档契约校验（正式 P1）
python3 evals/corpus-full/tools/validate_corpus_v2.py --self-test
python3 evals/corpus-full/tools/validate_corpus_v2.py --ledger <ledgers_dir> --docs <generated_docs_dir>
```
