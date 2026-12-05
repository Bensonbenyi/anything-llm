# qset-v2-pilot：Pilot 168 题 Schema v2 迁移集

> 所属：[阶段 03 · P1](../../../plan/03-dataset-construction.md#p1schema-v2-与标注规范) ｜ 状态：迁移完成（2026-12-05），P2 流程验证输入
> 来源：`../path-a/`（98 题）+ `../path-b/`（70 题），共 168 题；**仅用于 Schema v2 与流程验证，不进入 v1.0 的 1,000 + 200 配额**。

---

## 1. 目录结构

```
qset-v2-pilot/
├── README.md                    # 本文件
├── migration-report.json        # 迁移统计与自检结果（168 题、T9 8 条 version_context 等）
├── path-a/                      # 由 ../path-a/ 同名文件迁移
│   ├── seed-d1-d4.jsonl         # 40（T1–T5 种子）
│   ├── seed-d5-d8.jsonl         # 40（T1–T5 种子）
│   ├── t6-multiturn.jsonl       # 13
│   ├── t7-unanswerable.jsonl    # 24
│   ├── t8-near-miss.jsonl       # 13
│   └── t9-version-sensitive.jsonl # 8
└── path-b/                      # 由 ../path-b/ 同名文件迁移
    ├── synthesized-t1.jsonl     # 24
    ├── synthesized-t2.jsonl     # 11
    ├── synthesized-t3.jsonl     # 16
    ├── synthesized-t4.jsonl     # 11
    └── synthesized-t5.jsonl     # 8
```

## 2. 迁移口径（只补字段，不改题）

| 变化 | 处理 |
|---|---|
| `category` | 保留为兼容字段，同时新增 `primary_task`（二者一致） |
| `gold_chunk_ids` | 复制为 `primary_gold_chunk_ids`；`alternative_gold_chunk_ids=[]`；`gold_chunk_ids` 保留为兼容并集 |
| T3/T5 多 chunk 题 | 补 1 个 `complementary` evidence group（`required=true`），共 39 题 |
| T9 | 补 `version_context` 五字段（8 题，人工按源文档核定；未载明日期写 `not-stated`） |
| T7 | 原 `negative_type` 三类值保留；v2 枚举已扩展为五类 |
| `provenance` | 补 `source_sha256`、`doc_version`、`dataset_version=pilot-v2`、`annotation_version=ann-v2`、`chunk_config=500/20`、embedding、reranker |
| 其他 | 题目、答案、key_facts、gold chunk、difficulty 全部不变 |

## 3. 校验

```bash
python3 evals/schema/validate_questions_v2.py \
  evals/datasets/corpus-small-0e483c54a04d/qset-v2-pilot/path-a/*.jsonl \
  evals/datasets/corpus-small-0e483c54a04d/qset-v2-pilot/path-b/*.jsonl
```

P2 验证结果见 [`pilot-validation-report.md`](pilot-validation-report.md)（P2 产出）。

## 4. 可复现基线

Pilot 数据集目录的 `../dataset-version.json` 与 `../source-sha256.json` 为可复现基线：

- `dataset-version.json`：`dataset_version=pilot-v2`、`qset_version=qset-v2-pilot`、`annotation_version=ann-v2`、`corpus_id`、chunk 参数、embedding / reranker、seed；
- `source-sha256.json`：80 个原始文件 SHA-256（来自 `corpus-fingerprint.json`）。

可复现校验命令：

```bash
python3 evals/schema/validate_questions_v2.py --check-reproducibility \
  --dataset-dir evals/datasets/corpus-small-0e483c54a04d \
  evals/datasets/corpus-small-0e483c54a04d/qset-v2-pilot/path-a/*.jsonl \
  evals/datasets/corpus-small-0e483c54a04d/qset-v2-pilot/path-b/*.jsonl
```