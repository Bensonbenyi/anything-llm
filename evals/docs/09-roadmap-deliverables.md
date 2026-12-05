> 所属：[AnythingLLM RAG 评测方案](../README.md) ｜ 上一章：[第 8 章 评测自动化与回归测试](08-automation-regression.md) ｜ 下一章：[第 10 章 风险、合规、局限与附录](10-risk-compliance-appendix.md)

---

## 第 9 章 实施路线图、里程碑与交付物

> 本章把前面八章"工程化"成一条可执行的推进路径。每个阶段都有明确的**交付物**与**完成标准（DoD）**，确保"做完一步可验证、可展示"。

### 9.1 分阶段路线（按依赖顺序，非按时间）

#### Phase 0：评测基础设施搭建
- **目标**：跑通"Phoenix 能收到一条 RAG trace"的最小闭环。
- **任务**：起 Phoenix；新增 `evals/` 目录；接入 OTEL（第 5 章），用一个手动脚本触发一次检索并在 Phoenix UI 看到 span 树。
- **交付物**：`evals/harness/tracing.js`、Phoenix 本地实例、一条可见 trace 截图。
- **DoD**：能在 Phoenix 中看到 `retrieval.similarity_search` 及其耗时、候选。

#### Phase 1：数据集 v1.0（1,200 题企业级基线）
- **目标**：产出 800 篇语料 + 1,000 正式题 + 200 鲁棒性题的 v1.0 评测集。
- **任务**：Pilot 用 corpus-small 80 篇跑通流程；v1.0 用 corpus-full 800 篇（8 领域 × 100，分 40 批生成，每批 20 篇）承载正式题。按第 3 章 Schema v2 造题：1,000 正式题（8 领域 × 125）+ 200 鲁棒性题；路径 A 约 290（T6/T7/T8/T9）+ 路径 B 约 710（T1–T5）；双 LLM 交叉复核 1,000 题 + 鲁棒性抽检 ≥30% + 人工仲裁；按文档 20 / 60 / 20 分组划分 Dev / Regression / Hidden（200 / 600 / 200；Regression 拆 full 600 + smoke 约 100）。
- **交付物**：`evals/datasets/corpus-full-<id>/qset-v1/*.jsonl` + 鲁棒性 suite + 语料指纹 + SHA-256 清单 + `dataset-version.json` + 标注 SOP v2。
- **DoD**：T1–T9 精确 160 / 140 / 200 / 110 / 100 / 90 / 80 / 70 / 50；难度 300 / 500 / 200；T3 四子类型 50 / 75 / 25 / 50；T7 五类负样本；T1–T6/T8/T9 有 Primary Gold + Evidence Groups；T6 history；T9 version_context；T8 distractor；鲁棒性 200 六场景 40/40/40/30/30/20；双 LLM κ ≥ 0.6；Dev/Regression/Hidden 200/600/200 且文档无重叠。

#### Phase 2：评分器与基线
- **目标**：能对题集打出一套完整指标。
- **任务**：实现确定性评分器（第 6.2）+ LLM-judge（第 6.3）；在黄金对齐集上校准 judge（κ/Spearman）；跑 `baseline` 得到基线快照。
- **交付物**：`evals/evaluators/*`、`evals/baselines/baseline.json`、基线报告。
- **DoD**：所有指标可复现（重跑差异在容差内）；judge 与人工一致率达目标；基线快照入库。

#### Phase 3：版本对比实验
- **目标**：产出第一批"效果 vs 成本"数字。
- **任务**：按第 7 章跑样板实验 1（rerank on/off）、实验 2（topN sweep）、实验 3（一个代码级优化）；做显著性检验。
- **交付物**：对比报告（表 A/B/C + 帕累托图）、每实验的 traceId 索引。
- **DoD**：每个结论都附"阶段 + 统计量 + 样本 + 硬件 + 质量对照"；至少一个优化产出"质量不降、性能提升"的可验证结论。

#### Phase 4：自动化与回归
- **目标**：评测进入 CI，能挡回归。
- **任务**：实现 quick/full 两套 suite（第 8 章）；写 gate 脚本与基线对比；新增 `rag-eval.yaml` workflow；T1 单测并入 `yarn test`。
- **交付物**：`evals/harness/run.js`、`gate.js`、CI workflow、PR 自动评论。
- **DoD**：一次人为制造的"质量退化"能被门禁拦截；PR 上能看到指标 diff。

#### Phase 5：v1.1 扩展与固化
- **目标**：在 v1.0 1,200 题基线上，从"能跑"到"可靠、可复用、可扩展"。
- **任务**：在 v1.0 之外扩展 Agent 任务（工具调用/多步规划）、跨 workspace 安全测试、可选 corpus-large；nightly 全量 + 趋势曲线；补 judge 校准文档、失败样例库；沉淀成团队可复用的评测 SOP。
- **交付物**：v1.1 扩展题集、全量基线与趋势看板、评测 SOP 文档、可复现的一键脚本。
- **DoD**：新同学按 SOP 能在一天内复现任意一次历史实验；v1.1 扩展有独立版本号且不与 v1.0 混比。

### 9.2 交付物清单（Deliverables）

| 类别 | 交付物 | 对应章节 |
|---|---|---|
| 文档 | 本评测方案（RAG_EVAL_PLAN.md） | 全篇 |
| 数据 | 语料库 + 评测题集（JSONL）+ 语料指纹 | 第 3 章 |
| 代码-评测 | 评分器、指标函数、harness、gate 脚本 | 第 6、7、8 章 |
| 代码-埋点 | tracing 初始化与链路包装（默认关闭） | 第 5 章 |
| 报告 | 基线报告、对比实验报告、趋势看板 | 第 4、7、8 章 |
| CI | `rag-eval.yaml` + `yarn test` 内的评分器单测 | 第 8 章 |
| 资产 | Phoenix Dataset / Experiment / Trace 留存 | 第 5 章 |
| 规范 | 标注 SOP、judge 校准记录、防坑清单 | 第 3、6、7 章 |

### 9.3 角色与职责（企业级视角，个人项目可一人多角）

| 角色 | 职责 |
|---|---|
| 评测负责人 | 定指标口径、把关实验设计、审核结论 |
| 标注员 / 标注器 | 人工造题与标注 gold；两个独立 LLM 交叉标注并计算一致性（单人项目以 LLM–LLM + 人工仲裁替代人类双人 κ） |
| 评测工程师 | 实现 harness、埋点、评分器、CI |
| 领域专家 | 裁定争议题、确认"什么算正确" |
| 评审/面试官（外部视角） | 用第 10 章清单挑战结论的可信度 |

### 9.4 总验收标准（Definition of Done）

1. 能在 Phoenix 中下钻任意一次请求的完整 span 树，并解释每个阶段的耗时与召回。
2. 能对任意两个版本（variant）产出带显著性检验的对比报告。
3. 关键指标（Recall/nDCG/Faithfulness/Correctness/拒答）都有确定性或已校准的评分器。
4. 评测可通过 CI 自动挡回归，PR 上可见指标 diff。
5. 所有对外声称的"提升 X%"都能追溯到具体 Experiment 与 traceId。
6. 全流程可被第三人按 SOP 复现。

