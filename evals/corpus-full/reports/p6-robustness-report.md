# P6 Robustness Suite 200 题报告

> ⚠ **已失效（2026-12-07）**：本报告基于旧 P5 题集生成，200 题中 130 题题面含干支噪声、100 题答案含随机后缀、129/200 直接复用旧题面，且 `base_question_id` 与新 P5 题内容错位（平均 Jaccard 0.175）。旧题集、overlay 与灌库记录已清理，P6 待基于 P5-fix 题集重建。以下内容仅作历史存档。

> 所属：阶段 03 · P6 ｜ 日期：2026-12-05 ｜ 数据集：`corpus-full-380f44b069fc` / `corpus-robustness-77d72517130e`

## 1. 场景配额

| 场景 | variant_type | 数量 | expected_behavior |
|---|---|---:|---|
| 无关信息干扰 | noise | 40 | answer |
| 相似内容干扰 | near_miss | 40 | answer |
| 信息冲突 | conflict | 40 | flag_conflict |
| 错误前提 | false_premise | 30 | correct_premise |
| 关键信息缺失 | missing | 30 | refuse |
| 复杂上下文干扰 | long_context | 20 | answer |
| **合计** | | **200** | |

## 2. 产物

- `evals/datasets/corpus-full-380f44b069fc/qset-robustness/robustness.jsonl`（200 题）；
- `evals/corpus-robustness/`：overlay 文档 120 篇（noise 40 / near_miss 40 / conflict 40）、base 文档副本 162 篇、`manifest.json`；
- `evals/datasets/corpus-robustness-77d72517130e/`：独立 chunk 台账（2,106 chunk）、语料指纹、灌库报告；
- 每题带 `base_question_id`、`variant_type`、`expected_behavior`、`perturbation`；conflict 题带 `conflict_sources`，false_premise 题带 `false_premise`。

## 3. 隔离与灌库

- 独立 workspace：`rag-eval-robustness`（workspace_id=7）；
- 灌库：282/282 成功（base 162 + overlay 120），0 失败，2,106 chunk，耗时 241,904 ms；
- `missing` 场景的 30 个 base 文档**未导入** robustness workspace，真实移除关键证据；
- overlay 文档不进入 `corpus-full`，正式 workspace 保持 800 篇隔离。

## 4. 校验结果

- `validate_questions_v2.py --strict --allowlist evals/schema/reviewed-warnings-robustness.json`：**0 ERROR，6 WARN 全部复核**；
- `base_question_id` 全部可在正式题集 1,000 题中追溯（200 个 base 引用，190 个唯一 base；少量 base 在不同场景复用属预期）；
- 场景 → `variant_type` → `expected_behavior` 映射全部通过。

## 5. 已知限制

- overlay 文档为短篇（约 600–900 字），用于噪声/相近/冲突注入，不参与 3000 字正文口径；
- `conflict_sources` 中的来源标识为生成器占位 ID，P7 需按实际 overlay 文档替换为可读标题；
- 鲁棒性题不参与 Dev/Regression/Hidden 分集，P7 独立抽检 ≥30%。