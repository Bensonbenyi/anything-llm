# 阶段 05 版本对比实验总结（四份样板实验）

> 日期：2026-12-18 ｜ 语料：corpus-full-v2-0dea63bde9bc ｜ 题集：formal-v3.0（Dev 40 / Hidden 40） ｜ 生成模型：glm-5.3-flash（temperature=1.0）｜ judge：glm-4-flash（temperature=0，judge-rag.v1）
> 基线快照：[baseline.json](../baselines/baseline.json)（`baseline-20261218`）

## 1. 四份实验一览

| 实验 | 变量 | 题集 | 结果摘要 | 产物 |
|---|---|---|---|---|
| 样板实验 1 | rerank on/off（vectorSearchMode default→rerank） | Hidden 40 | **负面结果**：Recall@4 0.3654→0.1966，nDCG@4 0.3087→0.1569，E2E 均值 17722→22379 ms、中位数 12767→18438 ms（均上升）；不建议默认开启 | [p5-exp1-rerank-on-off.md](p5-exp1-rerank-on-off.md) |
| 样板实验 2 | topN 扫描 (2, 4, 6, 8, 10) | Dev 40 选点 + Hidden 40 确认 | Dev 推荐 **topN=6**（success 0.8、correctness 0.78）；Hidden 确认 correctness 0.665→0.76（p=0.0316 显著），success 0.675→0.75，过度拒答 0.3077→0.2564 | [p5-exp2-topn-sweep.md](p5-exp2-topn-sweep.md) |
| 样板实验 3 | 代码优化 E1：rerank 候选上限 50→20 | Hidden 40（对照 rerank-on） | rerank 耗时均值 3669→1588 ms（-57%），E2E P50 18438→14808 ms；质量无显著下降（correctness p=0.475）；但 rerank-on 本身低于 baseline，不改变实验 1 结论 | [p5-exp3-code-opt-e1.md](p5-exp3-code-opt-e1.md) |
| 样板实验 4 | 提示词优化 concise-prompt | Hidden 40 | 质量持平（success 0.675→0.675，correctness p=1.0）；回答字数 -45.2%，completion tokens -42.1%，E2E -39.7%（均 p=0.0002）；过度拒答规则口径需关注（见报告） | [p5-exp4-prompt-opt.md](p5-exp4-prompt-opt.md) |

## 2. 统计口径与显著性

- 全部比较为**同题配对**：baseline 取自冻结基线 `formal-v3-formal-200` 的同 split 子集（Dev/Hidden 各 40 题），variant 为新跑 Experiment；每个对比给出 Δ、95% bootstrap CI、配对置换检验 p 值（success_rate 用 McNemar 精确检验）。
- 质量结论：
  - **实验 2（topN=6）** 在 Hidden 40 上 correctness 有统计显著提升（Δ=+0.095，p=0.0316），成功率提升 7.5 个百分点但样本量 40、p=0.25 未达显著，需后续扩大样本确认；
  - **实验 4（concise-prompt）** 质量指标统计上无差异，而成本（字数/token/E2E）显著下降；但过度拒答规则口径上升（逐题核对为限定说明触发规则，已如实报告并建议升级拒答规则）；
  - **实验 1（rerank-on）** 质量与成本均未显示正向，作为负面结果保留；
  - **实验 3（E1）** 相对 rerank-on 质量无显著下降且 rerank 耗时显著下降；因 rerank-on 自身质量低于默认 baseline，不构成“推荐开启 rerank”的结论。
- 错误与 judge error 分开：topN-8（1 条 judge error）、exp3（1 条 judge error）均单列，不混入 wrong。

## 3. Phoenix Experiment 与 trace 追溯

- 基线：http://localhost:6006/datasets/RGF0YXNldDo3/experiments/RXhwZXJpbWVudDox
- 实验 1 rerank-on（Hidden）：http://localhost:6006/datasets/RGF0YXNldDo1/experiments/RXhwZXJpbWVudDoz
- 实验 2 topN Dev：topn-2/6/8/10 分别在 formal-v3-dev 数据集 experiment `RXhwZXJpbWVudDo0/1/2/3`；Hidden 确认 topn-6：http://localhost:6006/datasets/RGF0YXNldDo1/experiments/RXhwZXJpbWVudDo0
- 实验 3 rerank-opt-e1（Hidden）：http://localhost:6006/datasets/RGF0YXNldDo1/experiments/RXhwZXJpbWVudDoxMA==
- 实验 4 concise-prompt（Hidden）：http://localhost:6006/datasets/RGF0YXNldDo1/experiments/RXhwZXJpbWVudDo5
- 逐题 traceId 索引：[p5-trace-index.json](p5-trace-index.json)

## 4. 自查与限制（诚实声明）

- 单变量：每个实验只改一个变量（rerank 开关 / topN / 候选上限代码 / System Prompt），其余配置、模型、judge 版本冻结；
- 语料/题集版本与基线一致，judge 版本未变；
- 预热 2 条已执行；每轮为**单轮运行**（未做 3 次重复取中位数），时延数据受网络/机器负载波动影响，显著性结论仅针对本次实测；
- 实验 3 代码优化补丁未合入 `feat/eval` 默认分支，已保存到 `evals/reports/p5-exp3-e1-search-limit-cap.patch`；复现时需在独立被测分支应用并设置 `EVAL_RERANK_SEARCH_LIMIT_CAP=20`；
- judge error 2 条（topn-8、exp3 各 1 条 T5 摘要题）如实单列，未伪装成答错；
- 实验 4 的过度拒答率变化由当前拒答规则关键词匹配引起，逐题核对主要是限定说明触发规则；本阶段不改冻结评分器，后续如需修正须升版本并重校准/重算。

## 5. DoD 对照

- [x] 四个样板实验全部完成（实验 1–4），每个结论附阶段 + 统计量 + 样本 + 硬件 + 质量对照；
- [x] 所有对比均为单变量 + 配对 + 显著性检验，语料指纹与题集版本一致性已校验；
- [x] 至少一个代码级优化产出“质量不降、性能提升”（E1 相对 rerank-on：rerank 耗时 -57%，质量无显著下降；同时如实说明 rerank-on 本身未优于默认 baseline）；
- [x] 所有数字实测产生、可追溯到 Phoenix Experiment 与 traceId；负面结果如实呈现（rerank-on、concise 过度拒答口径）。
