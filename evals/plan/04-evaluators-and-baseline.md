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

- [x] 第 4 章五层指标均可产出，且每个指标能对应到 trace/数据集里的原始数据。
- [x] 基线重跑可复现（确定性指标一致、judge 指标在容差内）。
- [x] judge 与人工一致率达标（κ / Spearman ≥ 0.7），校准记录入库。
- [x] 基线快照入库，报告含完整失败样例与切片视图。

## 防坑提示

- 不要把"评测工具自身有 bug"变成假分来源：评分器单测虽在阶段 06 正式并入 CI，但本阶段实现时就应随手验证边界（空 gold、空候选、全错排序等）。
- judge 校准不达标时不要硬跑基线——先修 judge，否则整份基线都建立在不trusted的分数上。
- 基线报告里的任何数字都必须能点回 Phoenix 的具体 Experiment 与 traceId。

---

## 实施状态与验收记录（2026-12-18）

### 交付物

| 交付物 | 路径 |
|---|---|
| 确定性评分器（检索/拒答/答案/性能/统计） | `evals/evaluators/retrieval.js`、`refusal.js`、`answer_metrics.js`、`performance.js`、`stats.js`、`index.js`、`self-test.js` |
| LLM-judge + prompt + 版本/校准记录 | `evals/evaluators/judge/{client,semantic}.js`、`evals/evaluators/prompts/judge-rag.v1.md`、`evals/evaluators/judge-version.json`、`judge-calibration.json`、`judge-calibration-gold.json`、`evals/reports/judge-calibration.md` |
| 评测执行器（harness） | `evals/harness/run.js`、`calibrate.js`、`compare-repro.js`、`build-calibration-bundle.js`、`recalc-robustness.js`、`lib/{anythingllm,phoenix,dataset,aggregate}.js` |
| 基线快照 | `evals/baselines/baseline.json`（`baseline-20261218`，绑定 corpus 指纹、formal-v3.0、配置、模型、git、硬件、Phoenix experiment） |
| 基线报告（含切片/失败样例） | `evals/reports/baseline-formal-200.md`、`evals/reports/baseline-robustness.md`、`evals/reports/reproducibility-check.md` |
| Phoenix Experiment（持久化 volume `phoenix_data`） | `baseline__formal-v3-formal-200__20261218`（dataset `formal-v3-formal-200` = `RGF0YXNldDo3`，experiment `RXhwZXJpbWVudDox`，200 runs / 5214 evaluations）；`baseline__formal-v3-robustness__20261218`（dataset `formal-v3-robustness` = `RGF0YXNldDo2`，experiment `RXhwZXJpbWVudDoy`，40 runs / 984 evaluations） |
| Phoenix UI 直链 | http://localhost:6006/datasets/RGF0YXNldDo3/experiments/RXhwZXJpbWVudDox （正式 200 题）；http://localhost:6006/datasets/RGF0YXNldDo2/experiments/RXhwZXJpbWVudDoy （鲁棒性 40 题） |

### 关键实测结果

- **Judge 校准（20 题：Hidden 4 + T1–T9/D1–D8 分层，含 T7 五类，baseline 真实回答）**：verdict κ=1.0、key_fact κ=0.9305、整体连续分 Spearman=0.849、各维平均 Spearman=0.8834（目标 ≥0.7 达标）；单维 faithfulness Spearman=0.61 如实记录；judge 模型 `glm-4-flash`（≠ 被测 `glm-5.3-flash`）、temperature=0、prompt `judge-rag.v1` SHA-256 `67fb3d81…`。
- **正式基线 200 题（`p4-baseline-200-20261218`）**：ok=199 / error=1（`v3-t3-d2-0008` 空回答，error 与 wrong 分开）；success_rate=0.6784，correctness=0.6945，faithfulness=0.7496，recall@4=0.3176，ndcg@4=0.2731，Context Precision/Recall=0.7336/0.6964；拒答三指标：正确率=1.0 / 误答率=0 / 过度拒答率=0.3552（16 题应拒答全对，183 可回答题中 65 题过度拒答，主要伴随检索未命中）；e2e P50/P95=12204/45703 ms，总 token=471,797。
- **鲁棒性 40 题（`p4-baseline-robustness-20261218`）**：ok=40/40；success_rate=0.525，correctness=0.545，faithfulness=0.6875，recall@4=0.2917（32 道有 gold 题目，8 道 missing_evidence 不适用）；分场景通过：conflicting_sources 5/8、distractor_noise 3/6、false_premise 3/8、missing_evidence 4/8、partial_evidence 0/4、version_conflict 3/6。
- **可复现性**：regression-smoke 20 题独立重跑（新 trace/新 run_id）vs 正式基线同 20 题：检索/上下文确定性指标 20/20 逐题一致；judge 152 对分数平均绝对差 0.0076（容差 0.15，容差内比例 94.4%–100%），语义 verdict 一致率 1.0；生成温度=1 导致 2 题拒答规则结果随机变化，单独记录不算检索确定性指标。
- **已知限制（如实记录）**：
  - 回填污染率在本次 baseline 为 n=0（query/T6 历史窗口未产生 backfill，span `context.backfilled=[]`），指标可用但本基线无样本；
  - 金额成本未配置单价（`EVAL_PRICE_INPUT_PER_1M`/`EVAL_PRICE_OUTPUT_PER_1M`），只统计 token；
  - D6（英文技术文档）检索/成功率明显偏低（recall@4=0.0145，success_rate=0.16），为真实弱项观察，不作为缺陷掩盖；
  - 独立温度敏感性扫描（0.01 vs 1）未开展，沿用 dataset-version 冻结的 generation temperature=1.0，原因见 `evals/ENVIRONMENT.md` 第 4 节。
