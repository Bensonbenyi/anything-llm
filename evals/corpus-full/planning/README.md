# corpus-full / planning 目录说明

> 所属：[阶段 03 · P0](../../plan/03-dataset-construction.md#p0口径冻结资产盘点与目标矩阵) ｜ 状态：P0 产出（2026-12-05）

本目录存放 v1.0 数据集构建的**口径基线文件**，不存放语料与题目。

| 文件 | 用途 |
|---|---|
| [`target-matrix-v1.json`](target-matrix-v1.json) | 8 领域 × 9 题型目标矩阵（行和 125、列和精确），含难度、格式、子领域与每篇题量目标 |
| [`pilot-v3-selection.json`](pilot-v3-selection.json) | V3 pilot 15 篇选样与覆盖矩阵（2026-12-07，V3-P0 产出） |
| [`generate_target_matrix.py`](generate_target_matrix.py) | 目标矩阵的确定性生成脚本（加权 IPF + 最大余数 + 行列补偿） |
| [`doc-grouping-rules.md`](doc-grouping-rules.md) | 20 / 60 / 20 文档分组规则、算法与校验方式 |
| [`generate_doc_groups.py`](generate_doc_groups.py) | 分组规则的可执行实现（P4 语料完成后生成 `doc-groups.json`） |
| [`difficulty-rubric.md`](difficulty-rubric.md) | 四维难度 rubric、判定规则与标注示例 |
| [`scope-freeze.md`](scope-freeze.md) | v1.0 范围、Agent 范围、Pilot / 420 历史资产封存说明 |
| [`docs-sync-list.md`](docs-sync-list.md) | 420 → 1,200 口径同步文档清单与 P8 勾选项 |

## 重跑方式

```bash
# 目标矩阵：重复执行结果一致
python3 evals/corpus-full/planning/generate_target_matrix.py
python3 evals/corpus-full/planning/generate_target_matrix.py --check

# 文档分组（P4 语料完成后）
python3 evals/corpus-full/planning/generate_doc_groups.py \
  --manifest evals/corpus-full/manifest.json \
  --output evals/corpus-full/planning/doc-groups.json
```

## 纪律

- P0 不生成语料、不生成题；
- `doc-groups.json` 在 P4 语料完成后才生成，P0 不预生成；
- 本目录文件是后续 P4–P8 的配额来源，修改必须走 [`scope-freeze.md`](scope-freeze.md) 第 6 节变更控制。