# 文档口径同步清单（420 → v1.0 1,200）

> 所属：[阶段 03 · P0](../../plan/03-dataset-construction.md#p0口径冻结资产盘点与目标矩阵) ｜ 状态：清单已建立（2026-12-05）
> 用途：P8 阶段验收时逐项勾选，确保 `evals/docs`、`RAG_EVAL_PLAN.md` 与阶段计划全部统一为 v1.0（1,200 题）口径，不残留“420 为当前目标”的表述。

---

## 1. 同步口径定义

| 项目 | 旧口径 | 目标口径（v1.0） |
|---|---|---|
| 语料 | corpus-small 80 篇 / 842 chunk | corpus-full 800 篇 / 约 8,000 chunk（实测冻结） |
| 正式题 | 420（8 领域 × 52–53） | 1,000（8 领域 × 125） |
| 鲁棒性 | 含在正式题内 | 独立 Suite 200 题 |
| 总案例 | 420 | 1,200（1,000 + 200） |
| 难度 | 120 / 160 / 140 | 300 / 500 / 200（四维 rubric 逐题判定） |
| 分集 | dev / test / regression = 200 / 160 / 60 | Dev / Regression / Hidden = 200 / 600 / 200（Regression 拆 full 600 + smoke 约 100） |
| Schema | v1（gold_chunk_ids / distractor_chunk_ids） | v2（Primary / Alternative / Evidence Groups / version_context / robustness / provenance） |
| 168 题 | 420 的子集 | Pilot 流程验证资产，不进入 v1.0 配额 |

历史口径（420 / 168 / Pilot）可以保留在**版本历史或封存说明**中，但不得作为“当前目标”出现。

---

## 2. 文档清单与当前状态

| 文档 | 需同步内容 | 当前状态（2026-12-05 核对） | P8 动作 |
|---|---|---|---|
| `evals/docs/03-dataset-design.md` | 3.3 题型配比、3.4 Schema v2、3.8 分集、3.9 规模表、3.2 语料规模 | ✅ 已同步为 v1.0（1,200）口径；无 420 当前目标表述 | 复核 3.3 / 3.4 / 3.8 / 3.9 与最终题集一致 |
| `evals/docs/09-roadmap-deliverables.md` | Phase 1 目标、交付物、DoD | ✅ 已同步为 800 篇 / 1,000 + 200 | 复核 Phase 1 DoD |
| `RAG_EVAL_PLAN.md` | 第 3 章及版本记录 | ✅ 已同步（v1.4 记录 1200 口径；v1.3 的 420 仅作历史行保留） | 全文扫描无“420 为当前目标” |
| `evals/docs/10-risk-compliance-appendix.md` | 版本历史表 | ✅ 保留 v1.3（420）与 v1.4（1200）历史行，属历史记录 | 确认历史行语义标注清楚 |
| `evals/docs/04-metrics.md` | 规模相关描述 | ✅ 扫描无 168 / 420 / 80 篇等旧规模口径 | 无需修改 |
| `evals/docs/06-evaluators.md` | 规模相关描述 | ✅ 扫描无旧规模口径 | 无需修改 |
| `evals/docs/07-version-comparison.md` | 规模相关描述 | ✅ 扫描无旧规模口径 | 无需修改 |
| `evals/docs/08-automation-regression.md` | smoke / 回归规模 | ✅ 已引用 1,200 口径的 smoke 约 100 | 复核 smoke 数量表述 |
| `evals/plan/03-dataset-construction.md` | P0–P8 任务与 DoD | ✅ 当前计划即 1,200 口径 | 保持与产出同步 |
| `evals/datasets/corpus-small-0e483c54a04d/README.md` | 168 / 420 / Pilot 标注 | ✅ 已明确 168 为 Pilot、420 暂停、不进入 v1.0 配额 | 确认封存说明可读 |
| `evals/datasets/corpus-small-0e483c54a04d/path-a/README.md` | 98 题 Pilot 标注 | ✅ 已注明 420 暂停、98 题保留为 Pilot | 无需修改 |
| `evals/datasets/corpus-small-0e483c54a04d/path-b/README.md` | 70 题 Pilot 标注 | ✅ 已注明 168 为 Pilot、不进入 v1.0 | 无需修改 |
| `evals/datasets/corpus-small-0e483c54a04d/scaling/README.md` | 420 历史冻结 | ✅ 已标注“已暂停 · 历史记录” | 无需修改；禁止再更新 |
| `evals/corpus-small/README.md` | 80 篇 Pilot 说明 | ✅ 已说明 Pilot 定位与 v1.0 分档 | 无需修改 |

---

## 3. P8 验收检查命令（建议）

```bash
# 1) 扫描“420 作为当前目标”的表述（历史行需带“历史/暂停/封存”上下文）
grep -rn "420" evals/docs evals/plan RAG_EVAL_PLAN.md

# 2) 确认关键文档已包含 1,200 口径
grep -rln "1,200\|1200" evals/docs/03-dataset-design.md evals/docs/09-roadmap-deliverables.md RAG_EVAL_PLAN.md

# 3) 确认 168 / corpus-small 均带 Pilot 标注
grep -rn "Pilot" evals/datasets/corpus-small-0e483c54a04d/README.md evals/datasets/corpus-small-0e483c54a04d/path-a/README.md evals/datasets/corpus-small-0e483c54a04d/path-b/README.md evals/corpus-small/README.md
```

---

## 4. P8 逐项勾选

- [ ] `evals/docs/03-dataset-design.md`：1,200 口径 + Schema v2 + 分集口径一致
- [ ] `evals/docs/09-roadmap-deliverables.md`：Phase 1 与 DoD 一致
- [ ] `RAG_EVAL_PLAN.md`：无“420 为当前目标”；v1.3 历史行保留
- [ ] `evals/docs/10-risk-compliance-appendix.md`：版本历史语义清楚
- [ ] `evals/docs/04/06/07/08`：无旧规模口径残留
- [ ] `evals/plan/03-dataset-construction.md`：P0–P8 状态与产出一致
- [ ] Pilot 四个 README：168 / corpus-small / scaling 均标记 Pilot / 历史
- [ ] 产出 `docs-sync-record.md`（P8）逐项记录勾选结果与证据