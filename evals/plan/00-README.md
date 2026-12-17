# RAG / Agent 评测全流程实施计划（索引）

> 所属：[AnythingLLM RAG 评测方案](../README.md)
> 文档性质：面向开发者（或 AI 开发者）的**执行指令集**。本目录只规定"做什么、做到什么程度算完成、遵守什么约束"，**不规定具体代码与实现形式**——实现方式由执行者依据 `RAG_EVAL_PLAN.md` 对应章节自行决定。

---

## 一、这份计划怎么用

1. **按编号顺序执行**。每个阶段文件都自包含：目标、前置依赖、任务指令、交付物、完成标准（DoD）、防坑提示。
2. **每完成一个阶段，先对照 DoD 验收，再进入下一阶段**。不要跨阶段并行推进（数据集没定版就跑实验、基线没冻结就上门禁，都会让结论失效）。
3. 方案细节不在本目录重复展开，执行时按需回读 `RAG_EVAL_PLAN.md` 对应章节（每个文件顶部有精确引用）。
4. 所有数字必须实测产生，**禁止预填、编造任何指标或性能数据**；每个结论都要能追溯到 Phoenix Experiment 与 traceId。

## 二、全局约束（贯穿所有阶段）

| 约束 | 要求 | 方案依据 |
|---|---|---|
| 范围边界 | 仅在个人 Fork 的评测分支内实现，不推上游、不影响上游 | 项目约定 |
| 最小侵入 | 埋点用包装而非改业务主干；`EVAL_TRACING_ENABLED` 默认关闭；新依赖只进 devDependencies | 第 5.3/5.6 节 |
| 可复现 | 语料指纹、题集版本、模型标识、commit hash、硬件信息全程记录 | 第 3.2.3/5.6.3/7.1 节 |
| 分层归因 | 检索（L1）、上下文（L2）、生成（L3）、性能（L4）分开度量，不许只报端到端总分 | 第 4 章 |
| 确定性优先 | 能确定性判定的指标绝不用 LLM-judge；judge 必须校准并冻结版本 | 第 6.1/6.4 节 |
| 成本受控 | judge 温度=0、生成按模型推荐配置；quick/full 分层；敏感数据不外发 judge | 第 8.5/10.2 节 |
| 统计显著 | 版本对比必须配对比较 + 显著性检验 + 样本量与置信区间 | 第 7.1/6.7 节 |
| 不拖慢现有 CI | 慢评测脚本绝不放入 `__tests__`，不动现有 `run-tests.yaml` / `lint.yaml` | 第 8.2 节 |

## 三、阶段与文件对照

| 顺序 | 计划文件 | 对应方案 Phase | 核心产出 | 方案依据 |
|---|---|---|---|---|
| 1 | [01-environment-setup.md](01-environment-setup.md) | Phase 0（上半） | 可运行的 AnythingLLM + Phoenix 环境、模型与环境清单 | 第 5.2 章、附录 A |
| 2 | [02-tracing-instrumentation.md](02-tracing-instrumentation.md) | Phase 0（下半） | OTEL 埋点（默认关闭）、Phoenix 中第一条完整 span 树 | 第 5 章 |
| 3 | [03-dataset-construction.md](03-dataset-construction.md) | Phase 1 | 重新构建 800 篇 corpus-full-v2 语料（账本驱动 + AI 生成/审计 + 校验）+ 400 正式题 + 100 鲁棒性题 + Dev/Regression/Hidden（80/240/80，含 smoke 约 40）+ Phoenix Dataset | 第 3 章 |
| 4 | [04-evaluators-and-baseline.md](04-evaluators-and-baseline.md) | Phase 2 | 评分器全集、judge 校准记录、评测执行器、baseline 快照与基线报告 | 第 4、6 章 |
| 5 | [05-version-comparison-experiments.md](05-version-comparison-experiments.md) | Phase 3 | 三个样板实验的对比报告（三表一图 + 显著性 + traceId 索引） | 第 7 章 |
| 6 | [06-automation-regression.md](06-automation-regression.md) | Phase 4 | T1 单测、quick/full suite、gate 门禁、`rag-eval.yaml` CI、PR 自动评论 | 第 8 章 |
| 7 | [07-final-acceptance-and-scale.md](07-final-acceptance-and-scale.md) | 总验收 + Phase 5（可选） | 六条总验收逐项核验记录；可选的规模化与 SOP 固化 | 第 9.2/9.4 节 |

主线（1→6）即构成"从环境构建到自动化回归测试"的完整闭环；第 7 份用于总验收与后续可选扩展。

## 四、依赖关系

```
01 环境构建 ──► 02 埋点接入 ──► 03 数据集 ──► 04 评分器与基线 ──► 05 版本对比实验 ──► 06 自动化回归 ──► 07 总验收
                  ▲                  │              │
                  │                  └── 03 依赖 02 的灌库与 trace 能力（语料指纹、chunk id 对齐）
                  └── 04/05 的一切指标都依赖 02 打进 trace 的原始数据（第 4.7 节接口契约）
```

## 五、交付物总清单（验收时对照）

- 数据：新建 corpus-full-v2 800 篇 + 400 正式题 + 100 鲁棒性题 + 语料指纹/SHA-256 + dataset/qset/annotation 三版本（formal-v3.0 / qset-v3-formal-1 / ann-v3）+ 标注 SOP 与 LLM–LLM 一致性（κ）/人工仲裁记录
- 代码：tracing 初始化与链路包装（默认关闭）、评分器、评测执行器、gate 脚本
- 报告：基线报告、三份对比实验报告（含帕累托图）、回归报告与趋势
- CI：`rag-eval.yaml` + 并入 `yarn test` 的评分器/契约单测
- 资产：Phoenix Dataset / Experiment / Trace 留存、基线快照 `evals/baselines/baseline.json`