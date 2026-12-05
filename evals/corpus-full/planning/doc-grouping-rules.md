# 文档分组规则（Dev / Regression / Hidden = 20 / 60 / 20）

> 所属：[阶段 03 · P0](../../plan/03-dataset-construction.md#p0口径冻结资产盘点与目标矩阵) ｜ 依据：本计划附录 B、docs 3.8 ｜ 状态：规则已冻结（2026-12-05）
> 实现脚本：[`generate_doc_groups.py`](generate_doc_groups.py)（P4 语料完成后执行，P0 不预生成 `doc-groups.json`）

---

## 1. 目标与不变式

v1.0 题集 1,000 题按 **文档集合** 而非题目随机划分，防止同一文档的题目跨 Dev / Hidden 造成数据泄漏。

| 分集 | 文档数（每领域） | 题数（每领域） | 全局题数 | 用途 |
|---|---:|---:|---:|---|
| Dev | 20 / 100 | 25 / 125 | 200 | 调参、试错、快速迭代 |
| Regression | 60 / 100 | 75 / 125 | 600 | 日常回归、版本对比（内部再拆 full 600 + smoke 约 100） |
| Hidden | 20 / 100 | 25 / 125 | 200 | 最终客观评测，定版前不参与调参 |
| **合计** | **100** | **125** | **1,000** | |

不变式：

1. 每领域 100 篇文档恰好分为 20 / 60 / 20 三组，**无重叠、无遗漏**；
2. 同一文档的所有题目只进入该文档所在分集；
3. 分集按 `sub_domain × format` 分层，三组在各层的配比一致（小层例外见第 4 节）；
4. `doc-groups.json` 必须在 P4 语料完成后、P5 出题开始前生成并冻结；出题后不得重新分组。

---

## 2. 输入

P4 生成的 `evals/corpus-full/manifest.json`，其中每篇文档至少包含：

| 字段 | 用途 |
|---|---|
| `id` | 文档唯一标识，如 `d1-01` |
| `domain` | D1–D8，按领域独立分组 |
| `sub_domain` | 子领域，如 `D1.1 大家电说明书` |
| `format` | `pdf` / `docx` / `xlsx` / `md` |
| `l_primary` / `l_layers` | L1–L6 检索难点（仅用于均衡性检查，不单独作为分层键） |
| `roles` / `hard_case_tags` | 多跳、版本、干扰等特殊角色（仅用于均衡性检查） |

---

## 3. 算法

分层键：`stratum = (sub_domain, format)`。每个领域独立执行：

1. **层内排序**：按 `sha256(f"{seed}:{doc_id}")` 的十六进制字符串升序排序；seed 固定为 `20261205`。该排序与文件系统顺序、生成顺序无关，保证可复现。
2. **比例拟合**：以「层为行、组为列」做 IPF（迭代比例拟合），行目标 = 该层文档数，列目标 = 该领域 Dev / Regression / Hidden 的 20 / 60 / 20（100 篇时精确为 20 / 60 / 20；其他规模按最大余数法换算）。
3. **取整**：每行用最大余数法取整，保证每层总和不变。
4. **补偿**：仅在同一层内搬移文档，修复领域级列和，保证每领域精确 20 / 60 / 20；移动时优先选择使该层偏离理想值最小的方案。
5. **输出**：每组的文档 id 列表 + 每层计数 + 校验结果。

---

## 4. 小层例外

当某层文档数 `< 5` 时（典型如 D2 的 XLSX 仅 5 篇、D5 的 DOCX 25 篇按 2 个子领域拆分后每层约 12 篇），无法同时满足「层内 20/60/20」与「领域级精确 20/60/20」。规则：

- **领域级 20 / 60 / 20 优先**；小层允许层内偏差，具体计数记录在 `doc-groups.json` 的 `strata.<stratum>.counts`；
- 小层文档仍按固定哈希顺序分配，保证可复现；
- P4/P8 校验时，小层的偏差不作为失败条件，但必须在分组报告的 `validation` 中列明。

其余层（`n >= 5`）的单组数量与理想值的偏差必须 ≤ 1。

---

## 5. 执行与校验

```bash
# P4 语料完成后生成并冻结
python3 evals/corpus-full/planning/generate_doc_groups.py \
  --manifest evals/corpus-full/manifest.json \
  --output evals/corpus-full/planning/doc-groups.json

# 复算校验（输出必须与冻结文件完全一致）
python3 evals/corpus-full/planning/generate_doc_groups.py \
  --manifest evals/corpus-full/manifest.json \
  --output evals/corpus-full/planning/doc-groups.json --check
```

脚本内置校验项：

- 所有文档恰好出现一次，无重复、无遗漏；
- 每领域 100 篇时计数精确 `dev=20 / regression=60 / hidden=20`；
- `n >= 5` 的层内偏差 ≤ 1；
- 输出与冻结文件逐字节一致（`--check`）。

---

## 6. 输出结构

```json
{
  "grouping_version": "doc-groups-v1",
  "dataset_version": "v1.0",
  "seed": 20261205,
  "ratios": {"dev": 0.2, "regression": 0.6, "hidden": 0.2},
  "domains": {
    "D1": {
      "counts": {"dev": 20, "regression": 60, "hidden": 20},
      "strata": {"D1.1 大家电说明书|pdf": {"docs": 10, "counts": {"dev": 2, "regression": 6, "hidden": 2}}},
      "groups": {"dev": ["d1-01", "..."], "regression": ["..."], "hidden": ["..."]}
    }
  },
  "validation": {"errors": []}
}
```

---

## 7. 题量与文档的绑定

- 每领域 125 题 / 100 篇 ≈ **1.25 题/篇**：25 篇核心文档各出 2 题、75 篇各出 1 题；
- P5 出题必须使用 `doc-groups.json` 指定文档，先定文档、后出题；
- 任何「先出题再挑文档」「一篇文档出 6 题」的做法都违反本规则；
- `regression-smoke` 从 `regression-full` 的题中按 8 领域 × 9 题型分层抽取约 100 题（72 格至少 1 题 + 三难度齐全），不改变文档分组。

---

## 8. 验收对照（P4）

- [ ] `doc-groups.json` 覆盖 800 篇、8 领域 × 100，无重叠无遗漏；
- [ ] 每领域 `dev=20 / regression=60 / hidden=20`；
- [ ] `n >= 5` 的层内偏差 ≤ 1，小层偏差已在报告中列明；
- [ ] `generate_doc_groups.py --check` 通过；
- [ ] 分组冻结后，P5 不再修改。