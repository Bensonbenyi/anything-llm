# 阶段 05 样板实验 3：代码级优化 E1（rerank 候选上限 50 → 20）

> 日期：2026-12-18 ｜ 题集：formal-v3-hidden（Hidden 40） ｜ 对照：`rerank-on`（searchLimit 上界 50） ｜ 优化版：`rerank-opt-e1`（`EVAL_RERANK_SEARCH_LIMIT_CAP=20`，其余均与 rerank-on 一致）
> Phoenix：优化版 http://localhost:6006/datasets/RGF0YXNldDo1/experiments/RXhwZXJpbWVudDoxMA== ｜ 对照的 rerank-on：http://localhost:6006/datasets/RGF0YXNldDo1/experiments/RXhwZXJpbWVudDoz

## 1. 优化内容与结论

- **改动**：`server/utils/vectorDbProviders/lance/index.js` 的 `rerankedSimilarityResponse` 中候选上限由固定 50 改为读取 `EVAL_RERANK_SEARCH_LIMIT_CAP`（默认 50 保持原行为），优化版设为 **20**；即精排前只把 top-20 向量候选送去 CrossEncoder。补丁留档：[p5-exp3-e1-search-limit-cap.patch](p5-exp3-e1-search-limit-cap.patch)；按“被测变更在独立分支”的要求，实验结束后已从 `feat/eval` 工作区还原该文件，默认行为仍为 50。
- **结果**：rerank 阶段耗时均值 3668.7 → 1588.4 ms（**下降 56.7%**，平均 Δ=-2080.2 ms，p=0.0002）；端到端 P50 18438 → 14808 ms（-19.7%）；检索指标略升（Recall@4 0.1966 → 0.2009，nDCG@4 0.1569→0.1747）。
- **质量判定**：优化版 1 题 judge error（`v3-t5-d4-0008`，judge 返回非法 JSON 重试仍失败）按 error 单列，因此语义配对 n=39：success_rate 0.641→0.5641（Δ=-0.0769，p=0.581 不显著）、correctness 0.6462→0.5692（p=0.475 不显著）、faithfulness 0.6667→0.5983（p=0.504 不显著）、过度拒答率 0.4615→0.3846（下降）；**没有证据表明优化导致质量显著下降，且检索指标略好**。
- **重要背景**：对照组 `rerank-on` 本身的检索质量低于默认 baseline（Recall@4 0.1966 vs 0.3654），因此本优化解决的是“rerank 已开启时的耗时/候选上限问题”，并不改变“当前 rerank 模型对中文语料整体不划算”的实验 1 结论；不建议仅凭本实验把 rerank 作为默认配置。

## 2. 表 A：效果对比（同题配对）

| 层 | 指标 | n | rerank-on(cap50) | rerank-opt-e1(cap20) | Δ | 95% CI(Δ) | p | 显著 |
|---|---:|---:|---:|---:|---:|---|---:|---|
| L5 | success_score（加权） | 39 | 0.6374 | 0.5728 | -0.0646 | [-0.2303, 0.0985] | 0.4405 | 否 |
| L5 | success_rate（成功率） | 39 | 0.641 | 0.5641 | -0.0769 | [-0.2564, 0.1026] | 0.5811 | 否 |
| L3 | correctness（正确性） | 39 | 0.6462 | 0.5692 | -0.0769 | [-0.2462, 0.0923] | 0.4751 | 否 |
| L3 | faithfulness（忠实度） | 39 | 0.6667 | 0.5983 | -0.0684 | [-0.2222, 0.0855] | 0.5035 | 否 |
| L3 | answer_relevance（相关性） | 39 | 0.6487 | 0.5795 | -0.0692 | [-0.2333, 0.0923] | 0.5093 | 否 |
| L3 | key_fact_coverage（关键事实覆盖） | 39 | 0.6923 | 0.6239 | -0.0684 | [-0.2479, 0.1068] | 0.4945 | 否 |
| L3 | citation_precision（judge） | 38 | 0.5592 | 0.5263 | -0.0329 | [-0.1974, 0.1316] | 0.764 | 否 |
| L3 | citation_recall（judge） | 38 | 0.5658 | 0.5263 | -0.0395 | [-0.1974, 0.1184] | 0.7491 | 否 |
| L2 | context_precision（上下文精度） | 38 | 0.5789 | 0.6316 | 0.0526 | [-0.1053, 0.2105] | 0.763 | 否 |
| L2 | context_recall（上下文召回） | 38 | 0.5684 | 0.5614 | -0.007 | [-0.1632, 0.1421] | 1 | 否 |
| L1 | recall@4（检索召回） | 39 | 0.1966 | 0.2009 | 0.0043 | [-0.047, 0.0726] | 1 | 否 |
| L1 | ndcg@4（排序质量） | 39 | 0.1569 | 0.1747 | 0.0178 | [-0.0429, 0.0759] | 0.5491 | 否 |
| L3 | token_f1（辅助） | 40 | 0.2392 | 0.2599 | 0.0207 | [0.0046, 0.0379] | 0.0186 | 是 |

## 3. 表 B：成本对比

| 指标 | n | rerank-on | rerank-opt-e1 | Δ | 95% CI(Δ) | p | 显著 |
|---|---:|---:|---:|---:|---|---:|---|
| answer_chars（回答字数） | 40 | 410.425 | 386.25 | -24.175 | [-63.925, 13.9] | 0.241 | 否 |
| prompt_tokens | 40 | 1238.025 | 1257.8 | 19.775 | [-11.75, 50.75] | 0.2246 | 否 |
| completion_tokens（含思考） | 40 | 1160.425 | 1133.7 | -26.725 | [-451.65, 366.925] | 0.9124 | 否 |
| total_tokens | 40 | 2398.45 | 2391.5 | -6.95 | [-431.225, 378.8] | 0.9754 | 否 |
| e2e_ms（端到端） | 40 | 22379.45 | 19335.55 | -3043.9 | [-9651.475, 3573.775] | 0.3983 | 否 |
| llm_generate_ms（生成） | 40 | 18390.725 | 17440.925 | -949.8 | [-7730.075, 5177.75] | 0.7988 | 否 |
| wall_ttft_ms（首字） | 40 | 4804 | 2648.875 | -2155.125 | [-2487.2, -1848.2] | 0.0002 | 是 |
| rerank 阶段均值/P50/P95 (ms) | 40 | 3668.7 / 3412.0 / 5349.5 | 1588.4 / 1456.0 / 2598.7 | -2080.2 | — | 0.0002 | 是 |
| 服务端 RSS (MB，warmup 后 / 跑完) | — | 未采集 | 51.1 / 51.1 | — | — | — | — |

## 4. 表 C：拒答与判定

- 拒答正确率：1 → 1；误答率：0 → 0；过度拒答率：0.4615 → 0.3846。
- judge 错误：优化版 1/40（error 与 wrong 分开；语义均值分母 39），如实记录。

## 5. 图：优化前后质量-时延帕累托

![实验 3 帕累托图](figures/p5-exp3-pareto.svg)

## 6. 复现与留档

- 补丁：`git apply evals/reports/p5-exp3-e1-search-limit-cap.patch`（在独立被测分支应用；`feat/eval` 默认代码保持上限 50）；服务端以 `EVAL_RERANK_SEARCH_LIMIT_CAP=20` 启动，harness 同样带该 env 运行 `--variant rerank-opt-e1`。
- 产物：`evals/artifacts/p5/exp3-code-opt-e1-hidden/`；traceId 见 [p5-trace-index.json](p5-trace-index.json)。
- 自查：单变量 ✅（仅改变 candidate cap 与对应被测代码分支）；对照为 rerank-on 同 Hidden 40；预热 2 条 ✅；单轮时延记录；RSS 仅优化版采集，对照未采集（不据此下结论）。
