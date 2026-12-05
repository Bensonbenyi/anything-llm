# 阶段 06：评测自动化与回归门禁（CI 接入）

> 所属：[实施计划索引](00-README.md) ｜ 上一阶段：[05 版本对比实验](05-version-comparison-experiments.md) ｜ 下一阶段：[07 总验收与规模化](07-final-acceptance-and-scale.md)
> 对应方案：第 9 章 Phase 4、第 8 章全章
> 目标：让评测从"一次性报告"变成"持续防退化"——三层自动化进入 CI，人为制造的质量退化必须能被门禁拦截。

---

## 前置依赖

- 阶段 04 的基线快照 `evals/baselines/baseline.json` 已冻结。
- 阶段 05 证明执行器与评分器在真实实验中稳定可用。

## 任务指令

### 1. T1：评分器与埋点契约单测（并入现有 yarn test）

1. 为全部确定性评分器与聚合函数编写单元测试，放在 `server/__tests__/evals/`，随现有 `yarn test` 秒级执行（第 8.3 节）。覆盖正常路径与边界：空 gold、空候选、全错排序、k 大于候选数、拒答规则的中英文与礼貌性拒答变体等。
2. 编写埋点契约测试：`EVAL_TRACING_ENABLED` 未开启时 `withSpan` 直通且无额外开销；开启时包装后的 `performSimilaritySearch` 返回结构与原实现完全一致（contextTexts/sources/message 不变）；span 属性不含密钥与超长全文。
3. **慢评测脚本（调 LLM/embedding、灌库）绝不放入 `__tests__`**，避免拖慢并污染现有 jest 体系（第 8.2 节）。

### 2. T2/T3：quick / full 两套回归 suite

4. 在执行器上实现 suite 分层（第 8.4.3 节）：
   - `quick`：corpus-full + regression-smoke（约 100 题）+ 确定性指标全量 + LLM-judge 仅抽约 10 题，用于 PR 门禁；
   - `full`：corpus-full + Hidden 200 + Regression-full 600 + 全量 LLM-judge + 性能压测，用于 nightly 与发版前。
5. 两个 suite 都输出统一格式的报告 JSON/Markdown（含与基线的 diff 和失败样例），供门禁与 PR 评论消费。

### 3. 门禁判定（gate）

6. 实现 `evals/harness/gate.js`：读取基线快照与本次报告，按第 8.4.2 节规则表逐项判定——**容差 ε 与统计显著性双判据**同时满足才 FAIL；时延类指标用相对容差（+15%）；硬错误率零容忍，任何新增硬错误直接 FAIL。
7. 样本量不足的切片（如 T7）只降级为 WARN，不阻断合并。
8. 门禁输出机器可读结论（pass/fails 列表）与人可读摘要，供 CI 退出码与 PR 评论使用。

### 4. CI 集成（新增独立 workflow，不动现有 CI）

9. 参照现有 `run-tests.yaml` 的结构与 Node 版本，新增 `.github/workflows/rag-eval.yaml`（第 8.5 节）：
   - PR 触发且带路径过滤（仅 chats/vectorDbProviders/TextSplitter/evals 等相关路径改动时跑 quick）；
   - nightly 定时跑 full，另保留手动触发入口；
   - 复用 rerank/embedding 模型缓存，避免每次冷启动下载；
   - 报告作为 artifact 上传（无论成败）；
   - 密钥走 CI secrets；若不宜在 CI 使用云 API，改用本地 Ollama + 本地 embedding 实现零外部依赖回归。
10. 实现 PR 自动评论：贴"门禁结论 + 关键指标 diff 表"，让评审一眼看到质量变化（第 8.8 节）。
11. 按第 8.6 节触发矩阵自查：无关改动不触发评测、主干合并与夜间跑 full、发版前三层全跑。

### 5. Flaky 治理与趋势

12. 落实第 8.7 节：确定性优先、温度=0、关键判定 3 次多数投票、单题异常重试 1 次后记 error、error 与 wrong 分开统计且 error 率纳入门禁、每个 variant 独立 namespace/DB。
13. 将每次 nightly 指标留存（写回 Phoenix 或时序存储），形成随 commit 漂移的趋势曲线，用于发现渐进式退化。

### 6. 门禁有效性验证（本阶段关键验收动作）

14. **人为制造一次质量退化**（例如临时调坏 similarityThreshold 或破坏检索返回），跑 quick + gate，确认门禁 FAIL 且 PR 评论正确展示退化指标。
15. 恢复正常后重跑，确认门禁 PASS。两次结果连同报告一并留存，作为"门禁真的能挡回归"的证据。

## 交付物

- `server/__tests__/evals/` 单测（评分器 + 埋点契约），随 `yarn test` 运行。
- `evals/harness/run.js` 的 quick/full suite、`evals/harness/gate.js`。
- `.github/workflows/rag-eval.yaml` + PR 自动评论。
- 人为退化被拦截 / 恢复后放行的两次验证报告。
- nightly 趋势留存机制。

## 完成标准（DoD）

- [ ] 一次人为制造的质量退化能被门禁拦截，恢复后能放行（有两次记录）。
- [ ] PR 上可见门禁结论与关键指标 diff；报告 artifact 可取。
- [ ] T1 单测随 `yarn test` 全绿，且未拖慢/污染现有测试与 lint 流程。
- [ ] quick 成本可控（小语料 + judge 抽检），full 只在 nightly/发版前运行。
- [ ] error 与 wrong 分开统计，小样本切片仅 WARN。

## 防坑提示

- 只看容差会把噪声当回归、只看显著性会放过微小真实退化——双判据缺一不可。
- 单题报错绝不允许被算作"答错"混入质量指标，否则可以用报错逃避评分；反之 error 率过高也必须 FAIL。
- 现有 `run-tests.yaml` / `lint.yaml` 保持原样，新流水线独立新增。