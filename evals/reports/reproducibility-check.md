# 阶段 04 基线可复现性验证报告

> 验证日期：2026-12-18 ｜ 比较对象：正式基线 200 题中 regression-smoke 20 题 vs 独立重跑（新 run_id/新 trace）
> 产物：`evals/artifacts/p4/p4-repro-smoke/reproducibility.json`

## 1. 结论

- 确定性检索/上下文指标：20 题逐题一致（mismatch=0），包括 hit/recall/precision/MRR/nDCG/MAP/候选召回上限/context_hit 与 retrieved_chunk_ids 顺序；
- judge 指标：152 个分数对，平均绝对差 0.0076（容差 0.15），各维容差内比例 94.4%~100%，语义 verdict 一致率 1（20/20）；
- 生成温度=1 的非确定性影响：2/20 题拒答规则结果随回答措辞变化（over_refusal ↔ answered），这是生成模型随机性，不属于检索确定性指标，已单列。

## 2. 逐维 judge 差异

| 维度 | n | mean_abs_diff | max_abs_diff | 容差内比例 |
|---|---:|---:|---:|---:|
| faithfulness | 20 | 0 | 0 | 1 |
| answer_relevance | 20 | 0 | 0 | 1 |
| correctness | 20 | 0.02 | 0.4 | 0.95 |
| key_fact_coverage | 20 | 0 | 0 | 1 |
| context_precision | 18 | 0 | 0 | 1 |
| context_recall | 18 | 0 | 0 | 1 |
| citation_precision | 18 | 0.0417 | 0.75 | 0.9444 |
| citation_recall | 18 | 0 | 0 | 1 |

## 3. 说明

- 全 200 题重跑成本高（单次约 30+ 分钟生成 + judge），本阶段按要求以 20 题分层 smoke 子集做独立重跑验证；正式基线快照仍为全 200 题。
- 确定性检索指标逐题完全一致，说明 embedding/检索/数据拼接链路可复现；judge 平均差异 <0.01，关键结论稳定。
- error 与 wrong 分开：基线中 1 题 `v3-t3-d2-0008` 两次生成均在 think 块耗尽预算导致空回答，记为 error（不计入质量分母）。
