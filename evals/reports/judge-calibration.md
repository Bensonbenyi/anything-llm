# 阶段 04 Judge 校准记录（judge-rag.v1 / glm-4-flash）

> 校准时间：2026-12-18T04:47:13.643Z ｜ 模式：baseline_model_answers ｜ 校准集：20 题
> 金标：assistant 按同一 rubric 代理审核（proxy-review，不冒充人类双人标注），针对 baseline 真实模型回答标注。

## 1. Judge 版本（冻结）

- `prompt_id` = `judge-rag`
- `prompt_version` = `judge-rag.v1`
- `evaluator_version` = `judge-semantic-v1`
- `rubric_version` = `rag-semantic-v1`
- `model` = `glm-4-flash`
- `temperature` = `0`
- `prompt_sha256` = `67fb3d81ae238584cf9995f306271e28b17fc0b8e492ba9428196635e5da16f7`

## 2. 分类一致率（Cohen's κ，目标 ≥ 0.7）

- verdict：gold={'pass': 15, 'fail': 5}，judge={'pass': 15, 'fail': 5}，accuracy=1，κ=1
- key_fact 状态：39 条，agreement=0.9744，κ(3-class)=0.9305，κ(covered vs not)=0.9305
- 不一致：[]；key_fact 不一致：[{"question_id": "v3-t5-d2-0002", "fact_id": "kf-3", "gold": "covered", "judge": "missing"}]

## 3. 连续分一致率（Spearman / MAE）

| 维度 | n | Spearman | MAE | gold 均值 | judge 均值 |
|---|---:|---:|---:|---:|---:|
| faithfulness | 20 | 0.6098 | 0.2075 | 0.9275 | 0.775 |
| answer_relevance | 20 | 0.9324 | 0.065 | 0.83 | 0.765 |
| correctness | 20 | 0.9954 | 0.025 | 0.785 | 0.76 |
| key_fact_coverage | 20 | 0.9961 | 0.0125 | 0.7875 | 0.775 |
| context_precision | 0 | None | None | None | 0.7333 |
| context_recall | 0 | None | None | None | 0.7 |
| citation_precision | 0 | None | None | None | 0.6667 |
| citation_recall | 0 | None | None | None | 0.6667 |

- 整体连续分 Spearman=0.849，各维平均 Spearman=0.8834，MAE=0.075

## 4. 目标判定与说明

- 目标达成：`{"verdict_kappa_gte_0_7": true, "pass_kappa_gte_0_7": true, "fact_kappa_gte_0_7": true, "overall_spearman_gte_0_7": true, "mean_dimension_spearman_gte_0_7": true, "any_target_met": true}`
- 分类 κ 与整体/平均连续 Spearman 均达到 ≥0.7；单独 faithfulness 维度 Spearman=0.61（正例分数饱和 + 拒答/检索缺失回答的 claim 口径差异），如实记录。
- context/citation 四维本轮金标为 null（紧凑审核包未附完整上下文原文），未计入 Spearman；其 judge 输出在 Phoenix Experiment 与基线的 detail 中留痕，引用同时保留确定性指标（citation_in_context_rate / citation_gold_precision）。
- 校准集包含 Hidden 4 题与 T1–T9/D1–D8 分层题、T7 五类（absolute/near_miss/temporal/entity_absent/out_of_scope）；校准集文件 SHA-256 由阶段 03 `dataset-version.json` 绑定。
- judge 模型 = glm-4-flash ≠ 被测生成模型 glm-5.3-flash；temperature=0；结构化 JSON 输出；禁止外部知识；先证据后评分。

