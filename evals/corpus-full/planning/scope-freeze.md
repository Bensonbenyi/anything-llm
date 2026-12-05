# v1.0 范围冻结与历史资产封存

> 所属：[阶段 03 · P0](../../plan/03-dataset-construction.md#p0口径冻结资产盘点与目标矩阵) ｜ 状态：已冻结（2026-12-05）
> 本文件是 v1.0 数据集构建的**范围基线**。任何与本文件冲突的口径均无效；变更必须按第 5 节流程升版。

---

## 1. v1.0 目标口径

| 项目 | 冻结值 |
|---|---|
| 数据集版本 | `dataset_version = v1.0` |
| 题集版本 | `qset_version = qset-v1` |
| 标注版本 | `annotation_version = ann-v2` |
| 语料 | `corpus-full`：800 篇（8 领域 × 100），约 8,000 chunk（实测后冻结，允许 ±10%） |
| 正式题 | 1,000 题（8 领域 × 125；T1 160 / T2 140 / T3 200 / T4 110 / T5 100 / T6 90 / T7 80 / T8 70 / T9 50） |
| 鲁棒性题 | 200 题（独立 Suite，不参与正式题配额） |
| 总评测案例 | 1,200（1,000 + 200） |
| 难度 | Easy 300 / Medium 500 / Hard 200，按四维 rubric 逐题判定 |
| 分集 | Dev 200 / Regression-full 600 / Hidden 200；Regression-smoke 约 100（从 full 中抽） |
| Schema | Schema v2（Primary / Alternative / Evidence Groups / version_context / robustness / provenance），不维护双 schema |
| 工作区 | 正式语料统一 `rag-eval-corpus-full`；鲁棒性独立 `rag-eval-robustness` |

---

## 2. v1.0 范围（In Scope）

1. **纯 RAG 能力评测**：检索、生成、拒答（T7）、版本时效（T9）、抗干扰（T8）与鲁棒性 6 场景；
2. **8 个顶层领域**：D1 产品说明 / D2 法律合同 / D3 医疗健康 / D4 学术论文 / D5 小说文学 / D6 技术文档 / D7 财务商业 / D8 新闻博客；
3. **4 种真实格式**：PDF / DOCX / XLSX / Markdown（不使用 `.doc` / `.html` / CSV）；
4. **语料与题目解耦**：语料冻结 `corpus-full-v1` 后，任何语料变更必须升 `corpus_id` 并重跑基线；
5. **可复现**：`source-sha256.json` + `dataset-version.json`（含 chunk 参数、embedding、reranker、seed）。

---

## 3. v1.0 范围外（Out of Scope，留 v1.1）

| 项目 | 说明 |
|---|---|
| Agent 工具调用评测 | 工具选择、参数校验、多轮工具编排不在 v1.0 的 1,200 题内 |
| Agent 多步规划 | 复杂计划分解、跨工具依赖留 v1.1 |
| 跨 workspace 信息泄漏测试 | 属安全测试套件，独立成 suite，不纳入 T3 的 200 题正常多跳题 |
| corpus-large 扩展 | v1.1 可选扩展，用于 rerank searchLimit 边界与更大规模回归 |
| 真实人类双人标注 / 人类 κ | 个人项目不伪造；v1.0 使用 LLM–LLM agreement + 人工仲裁，如实披露 |
| 商用 LLM API 合成口径 | 路径 B 由 CodeArts agent 辅助合成 + 人工抽检，报告不得写成“调用商用 LLM API 合成” |

---

## 4. Pilot 与历史资产封存

| 资产 | 状态 | 处理方式 |
|---|---|---|
| `evals/corpus-small/`（80 篇 / 842 chunk） | **Pilot 冻结** | 仅用于 P2 流程验证；不进入 v1.0 的 800 篇语料，不承载正式题 |
| `evals/datasets/corpus-small-0e483c54a04d/path-a/` + `path-b/`（168 题） | **Pilot 冻结** | P1 一次性迁移为 `qset-v2-pilot/`，只验证 Schema v2 与流程；不进入 v1.0 的 1,000 题配额 |
| `evals/datasets/corpus-small-0e483c54a04d/scaling/`（420 扩量矩阵） | **历史记录（已暂停）** | 不再更新；5.5-B~H 不执行；仅用于追溯 2026-12-05 之前的决策 |
| 旧 `evals/schema/README.md`（v1 字段规范） | **历史（P1 升级为 v2）** | P1 保留 v1 历史章节，不维护双 schema；validator v2 取代 v1 |
| Pilot 的 dev / test / regression 划分 | **历史** | v1.0 的 Dev 200 / Regression 600 / Hidden 200 按文档分组重新生成 |

> 封存不等于删除：所有 Pilot 资产保留可读、可追溯，但不得与新口径混用配额或混报指标。

---

## 5. 已冻结的核心决策（不可逐条重开）

1. v1.0 目标为 1,200 题（1,000 正式 + 200 鲁棒性），不是 420 的放大；
2. Pilot 资产只复用流程与工具，不复用题目配额；
3. 420 扩量暂停，`target-matrix.json` 不再更新；
4. `corpus-full` 为 800 篇全新生成语料，分 40 批（8 领域 × 5 批 × 20 篇），每批停下审核；最终一次性灌库冻结 `corpus-full-v1`；
5. 分集以文档为单位：20 / 60 / 20，题目随文档；
6. 鲁棒性 200 题使用独立 overlay 语料 + 独立 workspace；
7. Schema v2 是唯一 Schema，Pilot 168 题一次性迁移；
8. 难度按四维 rubric 逐题判定，禁止按题型硬映射；
9. 8×9 目标矩阵由 `generate_target_matrix.py` 确定性生成，行列和精确；
10. 答案泄漏检测升级：非 Gold 命中先建议 Alternative，人工确认后补标；真泄漏才判 ERROR；
11. 可复现清单：`source-sha256.json` + `dataset-version.json`；
12. Agent 范围仅 RAG，工具调用与多步规划留 v1.1。

---

## 6. 变更控制

任何对本文件第 1–5 节内容的修改，必须：

1. 在阶段 03 计划中记录变更原因与日期；
2. 同步更新 `evals/docs/03-dataset-design.md`、`evals/docs/09-roadmap-deliverables.md`、`RAG_EVAL_PLAN.md`（见 [`docs-sync-list.md`](docs-sync-list.md)）；
3. 若影响题量或配额，重新运行 `generate_target_matrix.py` 并记录新版本号；
4. 若影响语料，必须升 `corpus_id` 并重跑基线，不得与旧结果直接比较；
5. 未完成上述步骤前，任何批次不得按新口径执行。

---

## 7. 边界提醒

- 不得用 `corpus-small` 直接出 1,000 题（每篇 12.5 题，必然同质化与泄漏）；
- 不得把 800 篇二进制成品全量塞进 git；优先“源 + 确定性生成脚本 + SHA-256 清单”；
- **2026-12-05 存储策略升级**：所有语料/成品/manifest/facts/数据集/灌库日志均不进入 git，仅脚本、计划、报告与 schema 进 git（见根目录 `.gitignore`）。
- 不得边生成边改已冻结文档；`corpus-full` 冻结后变更必须升 `corpus_id`；
- Hidden 在定版前不参与任何调参，任何根据 Hidden 结果改参数都会使最终结论失效。