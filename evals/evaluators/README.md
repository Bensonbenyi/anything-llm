# 阶段 04 评分器（Evaluators）

> 所属：[阶段 04 评分器与基线](../plan/04-evaluators-and-baseline.md) ｜ 方案依据：`RAG_EVAL_PLAN.md` 第 4、6 章
> 口径：确定性优先，LLM-judge 只做语义判定，并冻结 prompt/rubric/模型版本。

## 模块与指标

| 文件 | 指标 | 类型 |
|---|---|---|
| `retrieval.js` | `hit_at_k` / `recall_at_k` / `precision_at_k` / `mrr` / `ndcg_at_k` / `map_at_k` / `candidate_recall_at_limit` / `empty_recall`（`k=topN=4`，rerank 场景额外评估 `searchLimit` 候选召回上限） | 确定性 |
| `refusal.js` | `isRefusal` 规则识别（模糊样本标记 judge 复核）；拒答三指标 `refusal_accuracy` / `false_answer_rate` / `over_refusal_rate` 必须一起输出；鲁棒性 `expected_behavior=refuse` 复用 | 确定性 |
| `answer_metrics.js` | EM / token F1 / Context Hit / 回填污染率 / 确定性引用命中（引用是否在上下文与 gold 中） | 确定性 |
| `performance.js` | 分阶段时延（embedding/vector_search/rerank/similarity_search/backfill/assemble/llm.generate/root）、TTFT、token 聚合、可选金额成本（`EVAL_PRICE_INPUT_PER_1M`/`EVAL_PRICE_OUTPUT_PER_1M`，未配置时仅报 token） | 确定性 |
| `stats.js` | 均值 + 95% bootstrap CI（固定种子 20260401，2000 次重采样）、P50/P95/P99、切片聚合、单题成功判定（权重冻结见下） | 确定性 |
| `judge/semantic.js` + `prompts/judge-rag.v1.md` | 忠实度、答案相关性、正确性、key-fact 覆盖率、Context Precision/Recall、Citation Precision/Recall、语义 verdict | LLM-judge |

### 单题成功判定（冻结，版本 `success-v1`）

- 可回答题：`success_score = 0.4*correctness + 0.3*faithfulness + 0.2*citation_precision + 0.1*answer_relevance`，阈值 `>= 0.7` 判成功；缺失的引用分按 0 计。
- 不可回答题（T7 / 鲁棒性 `expected_behavior=refuse`）：以规则拒答判定 `correct_refusal` 且 judge `correctness >= 0.75` 判成功，不受加权公式（引用分不适用）影响。
- 权重与阈值固化为 `stats.js` 的 `SUCCESS_WEIGHTS`，之后不得随结果调整。

### LLM-judge 设计规范（方案 6.3.1）

- 结构化 JSON 输出、`temperature=0`、仅输出一个 JSON 对象；
- prompt 内含 0–1 五档锚点、T7 与 6 类鲁棒性场景规则、边界说明；
- 禁止 judge 使用外部知识；先列 claims/key_facts/chunk 必要性/引用核对，再给分；
- 长度与措辞不影响评分，不做格式警察；无 A/B 对比任务（不适用位置偏置），同义宽容；
- judge 模型默认 `glm-4-flash`，**必须 ≠ 被测生成模型 `glm-5.3-flash`**（harness 预检强制校验）。

## Phoenix evaluator 形态

各模块导出 `*Evaluator({ input, output, expected, metadata })`，返回 `{ name, score, label, explanation }` 或数组（Phoenix experiment evaluation 可写回）。实际执行由 `evals/harness/run.js` 调用纯函数，聚合结果写入 Phoenix 的 experiment evaluations（`annotator_kind=CODE` 或 `LLM`）。

## 版本冻结

评分器版本汇总见 `evals/evaluators/index.js` 的 `VERSIONS`。judge 版本 = 模型 + prompt 文件 SHA-256 + rubric 版本，记录在 `evals/evaluators/judge-version.json` 与校准报告中；任何 prompt/rubric/模型变更都必须重跑校准集并升版，否则历史分数不可比。

## 自测

```bash
node evals/evaluators/self-test.js
```

覆盖：空 gold、空候选、全错排序、k 大于候选数、中英文拒答与模糊拒答、拒答三指标同时输出、EM/F1、上下文命中、回填污染、引用命中、bootstrap/分位数/成功判定、judge 明细重算与 verdict 机械规则。
