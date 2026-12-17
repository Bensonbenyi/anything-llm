# 阶段 04：评分器实现、judge 校准与基线建立

> 所属：[实施计划索引](00-README.md) ｜ 上一阶段：[03 数据集构建](03-dataset-construction.md) ｜ 下一阶段：[05 版本对比实验](05-version-comparison-experiments.md)
> 对应方案：第 9 章 Phase 2、第 6 章全章、第 4 章、第 8.4.1 节
> 目标：能对题集打出**完整、可复现、经得起"凭什么可信"追问**的一套指标，并冻结第一份基线快照。

---

## 前置依赖

- 阶段 02 的 trace 数据契约可用（第 4.7 节映射表能取到数）。
- 阶段 03 的题集与 Phoenix Dataset 就绪。

## 任务指令

### 1. 确定性评分器（优先实现，零成本零偏差）

1. 按第 6.2 节实现检索指标：`recallAtK` / `hitAtK` / `mrr` / `ndcgAtK`（普通检索 k=topN；rerank 场景额外以 k=searchLimit 评估精排前召回上限）。
2. 实现拒答识别 `isRefusal`（规则优先，模糊样本留给 judge 复核）、EM/F1、Context Hit（最终上下文是否含 gold chunk）、回填污染率、空召回率、各阶段时延与 token/$ 成本聚合。
3. 评分器统一放 `evals/evaluators/`，并各自封装成 Phoenix evaluator 形态（输入 example + output，返回 name/score/label/explanation），目录组织参照第 6.8 节。

### 2. LLM-as-judge 评分器（只做语义判定）

4. 实现忠实度、正确性、Context Precision/Recall、答案相关性、引用准确率/召回的 judge（第 6.3 节）。
5. 全部遵守第 6.3.1 节设计规范：结构化 JSON 输出、温度=0、prompt 内含判定标准与边界示例、**禁止 judge 使用外部知识**、先列证据再给分、长度/位置偏置缓解、judge 模型 ≠ 被测生成模型。
6. Context Precision/Recall 只对可回答题计算；拒答三指标（拒答正确率/误答率/过度拒答率）必须一起输出，不允许只报其一（第 4.4 节）。

### 3. 冻结聚合口径

7. 按第 6.6 节定义单题成功判定（布尔四条件或加权 success_score），权重与阈值写入文档并版本化，之后不得随结果调整。
8. 聚合必须同时输出：整体均值 + 95% 置信区间（bootstrap）、按 category × difficulty × chat_mode 的切片、以及各分项指标原始均值（不许只给加权总分）。
9. 切片样本量不足（如 T7 仅数十题）时，结论一律标注"仅供参考"（第 3.9/4.9 节）。

### 4. judge 校准（企业级必做，不可跳过）

10. 从 Hidden 集抽约 10%（约 4 题）并结合 T1–T9/D1–D8 分层组成正式 judge 校准集（约 20 题，含 T7 五类），由人工/代理审核按同一 rubric 打分。
11. 计算一致性：分类判定报 Cohen's κ（目标 ≥ 0.7），连续分报 Spearman 或 Pearson（目标 ≥ 0.7）；不达标则修 prompt/rubric 后重校准（第 6.4 节）。
12. 记录 judge 版本（模型 + prompt + rubric），此后任何变更必须重跑对齐集，否则历史分数不可比。
13. 抽样验证长度/位置偏置无系统性差异，关键结论可用 3 次多数投票增强稳定性。

### 5. 评测执行器（harness）

14. 实现评测执行器 `evals/harness/run.js`：加载数据集 → 逐题调用被测系统（生成温度按冻结基线默认 1，judge 温度=0；T6 携带 history 并用 chat 模式，其余 query 模式）→ 每题产生一条 trace 并挂入 `eval.run` 根 span → 运行评分器 → 写回 Phoenix Experiment → 输出聚合结果与 JSON/Markdown 报告。
15. 单题异常允许重试 1 次；仍失败记为 **error**（不等于答错），error 与 wrong 分开统计（第 8.7 节）。
16. 慢评测逻辑全部留在 `evals/harness/`，不得进入 `__tests__`（第 8.2 节）。

### 6. 跑 baseline 并冻结快照

17. 用仓库默认检索配置（topN=4、similarityThreshold=0.25、vectorSearchMode=default）作为 `baseline` variant；评测语料切分按 bge-small-zh 窗口校准为 `chunkSize=500`、`chunkOverlap=20`（见环境清单 K9）。运行前预检 `GENERIC_OPEN_AI_MAX_TOKENS≥8192`、空回答与 `finish_reason`；先预热再完整跑题集。
18. 重跑至少一次确认可复现：确定性指标应完全一致，judge 指标差异在容差内。
19. 产出基线报告：五层指标全量 + 切片 + 失败样例清单（题号/期望/实际/检索到的 chunk/错误类型），失败样例如实呈现，不许只挑成功题。
20. 生成 `evals/baselines/baseline.json` 基线快照，与语料指纹、题集版本、配置、模型标识绑定（第 8.4.1 节），作为阶段 06 门禁的比较基准。

## 交付物

- `evals/evaluators/` 全部评分器 + `evals/harness/run.js` 执行器。
- judge 校准记录（黄金对齐集、κ/Spearman 数值、judge 版本）。
- `evals/baselines/baseline.json` + 基线报告（含失败样例）。
- Phoenix 中 baseline Experiment（可追溯每题 trace）。

## 完成标准（DoD）

- [ ] 第 4 章五层指标均可产出，且每个指标能对应到 trace/数据集里的原始数据。
- [ ] 基线重跑可复现（确定性指标一致、judge 指标在容差内）。
- [ ] judge 与人工一致率达标（κ / Spearman ≥ 0.7），校准记录入库。
- [ ] 基线快照入库，报告含完整失败样例与切片视图。

## 防坑提示

- 不要把"评测工具自身有 bug"变成假分来源：评分器单测虽在阶段 06 正式并入 CI，但本阶段实现时就应随手验证边界（空 gold、空候选、全错排序等）。
- judge 校准不达标时不要硬跑基线——先修 judge，否则整份基线都建立在不trusted的分数上。
- 基线报告里的任何数字都必须能点回 Phoenix 的具体 Experiment 与 traceId。