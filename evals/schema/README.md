# 题集 Schema 与校验工具（V3 口径）

> 所属：[阶段 03 评测数据集与题集构建](../plan/03-dataset-construction.md) ｜ 方案依据：[RAG_EVAL_PLAN.md](../../RAG_EVAL_PLAN.md) 第 3 章
> 状态（2026-12-17）：旧 Schema v1/v2、validator v1/v2、迁移脚本与旧样例已删除；当前唯一口径为 V3（`schema-v3-pilot.md` → 正式 P1 固化为 `schema-v3`）。

## 目录

```
evals/schema/
├── README.md                    # 本文件
├── schema-v3-pilot.md           # V3 字段规范（chunk 级证据、结构化 key_facts、无 quote/evidence_quotes）
├── validate_questions_v3.py     # 唯一校验器：结构 + 证据闭环 + 语义门 + 去重/模板报告 + strict
└── samples/v3/                  # 合法样例、非法反例、fixture 知识卡、T7 负样本留痕样例
```

## 关键口径

- 取消 `claim.quote` 与 `evidence_quotes`；证据权威回到 chunk 原文，跨 chunk 通过 `support_chunk_ids` / gold chunk 集合纳入相邻 chunk。
- `key_facts` 为结构化原子评分点：`{fact_id, text, required, evidence_chunk_ids, derivation?}`；required fact 必须被证据 chunk 支撑且被 `expected_answer` 覆盖，答案不得引入无证据事实。
- 证据字段：`gold_doc_ids` / `primary_gold_chunk_ids` / `alternative_gold_chunk_ids` / `evidence_groups` / `gold_chunk_ids` / `distractor_chunk_ids`（T8）。
- 条件字段：`history`（T6）、`negative_type` + `unanswerable_reason`（T7）、`version_context` + `version_sensitive`（T9）、`provenance`。
- 正式 P1 将补充 `t1_scope_ambiguous` 语义门与鲁棒性题字段约束。

## 常用命令

```bash
# 自测：合法样例 + 非法反例
python3 evals/schema/validate_questions_v3.py --self-test

# 校验 pilot-v3 冻结题（strict）
python3 evals/schema/validate_questions_v3.py \
  --knowledge-dir evals/corpus-full/knowledge \
  --t7-report evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/qc/t7-negative-check.json \
  --warnings-review evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/qc/warnings-review.json \
  --strict evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/t*.jsonl
```
