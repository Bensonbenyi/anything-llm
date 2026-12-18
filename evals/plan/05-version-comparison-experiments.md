# 阶段 05：版本对比实验（效果 vs 成本量化）

> 所属：[实施计划索引](00-README.md) ｜ 上一阶段：[04 评分器与基线](04-evaluators-and-baseline.md) ｜ 下一阶段：[06 自动化回归](06-automation-regression.md)
> 对应方案：第 9 章 Phase 3、第 7 章全章
> 目标：用受控单变量实验产出第一批"改了什么 → 好了多少 → 贵了多少"的硬数字。本阶段是整套评测体系价值最集中的体现。

---

## 前置依赖

- 阶段 04 完成：基线快照冻结、评分器可信、执行器可复现。
- 若使用难例挖掘（阶段 03 路径 C）构造"能区分版本"的敏感题，应在正式对比前完成。

## 一、通用实验纪律（每次实验都必须遵守）

1. **四条铁律**（第 7.1 节）：单变量（一次只动一个变量，其余配置/语料/题集/LLM/judge 全冻结）；配对（同题同 gold 同环境逐题比较，禁止两次独立均值相减）；可复现（commit、指纹、模型、硬件、种子、温度全部记录）；去冷启动（先预热，每轮重复 ≥3 次取中位数）。
2. **每次实验严格走第 7.4 节标准化 8 步**，作为执行 SOP：
   - Step 1 冻结版本：固定 baseline 与 variant 各自的 commit 并记录 hash；
   - Step 2 准备语料：校验语料指纹一致，清空历史向量库；
   - Step 3 灌库：走真实摄取链路，记录 chunk_count、embed 总耗时、向量库大小；
   - Step 4 预热：跑 3~5 条无关 query，让 embedding/rerank 模型完成加载；
   - Step 5 跑题集：逐题调用（生成温度按冻结基线、judge 温度=0），每题一条 trace，T6 带 history（chat 模式）；
   - Step 6 评分：确定性评分器 + 冻结版本的 judge，写回 Phoenix Experiment；
   - Step 7 聚合：整体 + 切片汇总，计算均值与置信区间；
   - Step 8 显著性：按指标类型选 paired bootstrap / McNemar（布尔成功）/ Wilcoxon（连续分），产出对比报告。
3. **调参只看 dev，结论只看 test**。任何根据 test 结果反复改参数的行为都视为数据泄漏（第 7.8 节）。
4. 报告中的每个性能结论必须带齐"阶段 + 统计量 + 样本量 + 是否去冷启动 + 并发条件 + 硬件 + 质量对照"（第 7.6 节）；只报速度不报质量的结论不予验收。
5. 每个实验完成后对照第 7.8 节"防假提升清单"逐项自查并留痕。

## 二、样板实验 1：rerank on/off（效果 vs 成本）

1. 设 `baseline`（vectorSearchMode=default）与 `rerank-on` 两个 variant，其余全部冻结，按上述 8 步执行。
2. 重点观测：nDCG@4 / Recall@4 变化（尤其 T7 抗干扰切片）、`t_rerank` 增量、进程 RSS 变化（ONNX 内存不归还 OS，属隐藏成本，第 4.5 节）、TTFT/E2E 变化。
3. 产出：表 A/B/C 各一行 + 帕累托图两点 + 每题 traceId 索引；回答"开 rerank 值不值、在什么题型上值"。

## 三、样板实验 2：topN 参数扫描（找质量-成本拐点）

1. topN 取 {2, 4, 6, 8, 10} 逐档跑（每档一次完整 8 步），其余冻结。
2. 画 Recall@k 与 prompt_tokens 随 topN 变化的双轴折线图，标注"召回收益递减、token 成本激增"的拐点与推荐工作点。
3. 扫描过程只允许使用 Dev 集做工作点选择；选定推荐工作点后，在 Hidden 集上做一次最终确认并作为结论数字。

## 四、样板实验 3：代码级优化（质量不降、性能提升）

1. 从第 7.3 节 E1–E5 中任选一项实施（如 E1 rerank 候选上限调参、E2 rerank 批处理、E5 候选预过滤收益量化等）。优化代码本身属于**被测变更**，在独立分支实施，不与评测代码混在一起。
2. 优化前后两版按 8 步配对跑同一题集。
3. 报告必须同时给出两组证据：质量指标（nDCG/Recall/Faithfulness 等）**无显著下降**，性能指标（时延/RSS/成本）**显著下降 X%**；缺一即结论不成立。
4. 至少产出一个"质量不降、性能提升"的可验证结论，作为本阶段核心成果。

## 五、样板实验 4：提示词优化（Prompt Optimization）

1. 设 `baseline`（冻结基线 System Prompt）与 `prompt-opt` 变体，其余配置、语料、题集、模型、judge 版本全部冻结，按上述 8 步执行。**提示词优化本身属于被测变更，一次实验只改一个提示词方向**（单变量铁律），不要同时把“简短 + 引用 + 拒答 + few-shot”全塞进同一版 Prompt。
2. 候选优化方向（可选择其中一个作为该轮模板实验的变量）：
   - **简洁性约束**：要求先给结论、只保留必要事实/步骤；减少冗余与重复（已接入 harness 的首个候选 variant：`concise-prompt`，`concise-prompt-v1`，位于 `evals/harness/variants/concise-prompt.v1.txt`）；
   - **结构/格式约束**：要求固定输出结构（结论 → 依据 → 计算/步骤 → 限定说明），改善表格/数值题与多要点题的可读性；
   - **依据与引用约束**：要求只依据检索上下文作答、给出来自文档的依据、明确标注不确定内容；
   - **拒答与鲁棒性约束**：在证据不足、来源冲突、题干前提有误、版本并存、部分证据缺失时明确输出对应行为，避免统一“简短”导致鲁棒性退化；
   - **few-shot/角色约束**：在 Prompt 内提供 1–2 个高质量示例或限定角色，控制上下文长度并在题集上验证是否过拟合。
3. 执行与版本管理：
   - 每个 Prompt 版本必须冻结为独立文件并记录 SHA-256（prompt 文件、最终 System Prompt 均写入 preflight-report / run-manifest / Phoenix Experiment metadata / 快照）；
   - harness 通过 workspace `openAiPrompt` 应用 variant、跑完（含异常）恢复原值；预检校验检索配置（topN=4、similarityThreshold=0.25、vectorSearchMode=default）与基线一致；
   - 与 `baseline` 做同名同题配对比较，用 `evals/harness/compare-variants.js` 产出配对 Δ、95% bootstrap CI、置换检验/McNemar p 值、拒答三指标、按题型切片与 traceId 索引；
   - judge 模型/prompt/校准版本保持不变，Prompt 变更不得静默改变评分口径。
4. 重点观测与产出：
   - 效果：`success_rate`、`correctness`、`key_fact_coverage`、`faithfulness`、`answer_relevance`、Context Precision/Recall；特别关注 T3/T5 长答案切片与鲁棒性场景；
   - 风险：拒答正确率、误答率、过度拒答率是否因提示词变化而恶化；
   - 成本：`answer_chars`、`completion_tokens`（含思考 token，独立计费）、e2e/生成时延；提示词不一定减少思考 token，需如实报告；
   - 产出与样板实验 1–3 一致：表 A/B/C（含 Prompt 版本与 diff）+ 质量-时延帕累托图 + 失败样例 + 每题 traceId 索引 + Phoenix Experiment；质量不显著下降且成本/可读性有明确收益才可推荐采纳，负面结果同样如实呈现。

## 六、报告要求（每个实验统一）

1. 按第 7.5 节产出**三表一图**：表 A 效果对比、表 B 成本对比（分阶段 P50、TTFT/E2E P95、token、$/query、RSS）、表 C 配对显著性（Δ、95% CI、p 值、是否显著）、质量-时延帕累托图。
2. 报告命名与归档参照第 8.8 节（`<variant>__<commit>`），附失败样例分析（含负面结果，如回填污染、过度拒答等）。
3. 可选扩展（时间允许时，按优先级建议）：
   - **similarityThreshold 扫描**（如 0.20 / 0.25 / 0.30 / 0.35）：基线过度拒答率 35.52%、空召回率 58.47%，这是最值得优先追加的检索参数实验（Dev 选阈值、Hidden 确认）；
   - **换 embedding / 换 rerank 模型**：基线 D6 英文技术文档 Recall@4 仅约 1.45%，可验证多语言 embedding 或 query prefix 调整；
   - **backfill-off**：验证 T5 追问收益 vs T2 新主题污染（当前基线回填污染率无样本，先确认是否有实际回填发生）；
   - **chat vs query 模式 / query rewrite**：T6 多轮成功率约 55.6%，可验证模式差异与指代改写；
   - 以上均为非阻塞扩展，先完成样板实验 1–4 并观察结果后再决定是否追加；均复用同一 SOP。

## 交付物

- 四份对比实验报告（样板实验 1–4，各含三表一图 + 显著性 + 失败样例 + traceId 索引）。
- 每实验对应的 Phoenix Experiment 与 `eval.run` 环境记录。
- 防假提升清单自查记录。
- 每份实验都要有Phoenix上的Experiment记录、Details和Trace记录留存。
## 完成标准（DoD）

- [x] 四个样板实验全部完成，每个结论附"阶段 + 统计量 + 样本 + 硬件 + 质量对照"。
- [x] 所有对比均为单变量 + 配对 + 显著性检验，语料指纹与题集版本一致性已校验。
- [x] 至少一个代码级优化产出"质量不降、性能提升"的可验证结论。
- [x] 所有数字实测产生、可追溯到具体 Experiment 与 traceId；负面结果如实呈现。

## 防坑提示

- 冷启动、缓存命中、并发争抢是性能数字的三大污染源：预热、固定缓存策略、评测机独占。
- 换了 judge 模型/prompt 后的分数不能与旧分数直接比——发现即重跑对齐集与受影响实验。
- 小样本切片（如 T7）只下趋势性结论，报告中明确标注。

---

## 实施状态与验收记录（2026-12-18）

### 交付物

- 四份对比实验报告（含三表一图 + 显著性 + 失败/负面结果 + traceId 索引）：
  - [p5-exp1-rerank-on-off.md](../reports/p5-exp1-rerank-on-off.md)
  - [p5-exp2-topn-sweep.md](../reports/p5-exp2-topn-sweep.md)
  - [p5-exp3-code-opt-e1.md](../reports/p5-exp3-code-opt-e1.md)
  - [p5-exp4-prompt-opt.md](../reports/p5-exp4-prompt-opt.md)
- 总览与 DoD 对照：[p5-summary.md](../reports/p5-summary.md)；逐题 traceId 索引：[p5-trace-index.json](../reports/p5-trace-index.json)；图表：[figures/](../reports/figures/)。
- 代码级优化补丁（独立被测变更，未合入 feat/eval 默认路径）：[p5-exp3-e1-search-limit-cap.patch](../reports/p5-exp3-e1-search-limit-cap.patch)。
- harness 扩展：[variants.json](../harness/variants.json)（baseline / concise-prompt / rerank-on / topn-2/6/8/10 / rerank-opt-e1）、[variants.js](../harness/lib/variants.js)（System Prompt + workspace overrides 应用与恢复、server_env 预检）、[compare-variants.js](../harness/compare-variants.js)（配对 Δ、bootstrap CI、置换检验/McNemar、拒答/切片/翻转 trace）、[build_p5_reports.py](../harness/build_p5_reports.py)。

### 实测结论（同题配对，Dev/Hidden 各 40 题；baseline 取自 formal-200 同 split 子集）

| 实验 | 关键结果 | 判定 |
|---|---|---|
| 1 rerank on/off（Hidden 40） | Recall@4 0.3654→0.1966、nDCG@4 0.3087→0.1569、过度拒答 0.3077→0.4615、E2E 均值 17722→22379 ms、中位数 12767→18438 ms；语义成功率/正确性差异不显著（p≈1） | **负面结果**，不建议默认开启 rerank |
| 2 topN 扫描（Dev 40 选点 + Hidden 40 确认） | Dev 推荐 topN=6（success 0.8、correctness 0.78，prompt tokens 1737/题）；Hidden 确认 correctness 0.665→0.76（p=0.0316 显著）、success 0.675→0.75（p=0.25）、faithfulness 0.6833→0.7792（p=0.064）、过度拒答 0.3077→0.2564、E2E P95 50410→34216 ms | **正向候选**（quality 提升有显著证据，token 成本上升 44%） |
| 3 代码优化 E1（Hidden 40，对照 rerank-on） | rerank 候选上限 50→20：rerank 阶段均值 3668.7→1588.4 ms（-56.7%，p=0.0002）、wall TTFT -44.9%（p=0.0002）、E2E P50 18438→14808 ms；检索指标略升（Recall@4 0.1966→0.2009，nDCG 0.1569→0.1747）；语义质量无显著下降（correctness p=0.475 等） | **质量不降、性能提升**（相对 rerank-on；rerank-on 自身仍低于 baseline） |
| 4 提示词优化 concise-prompt（Hidden 40） | success 0.675→0.675、correctness p=1.0、faithfulness p=1.0；回答字数 -45.2%、completion tokens -42.1%、E2E 均值 -39.7%（p=0.0002）；过度拒答规则口径 0.3077→0.4359（逐题核对为限定说明触发关键词规则，非未作答） | **质量持平、成本显著下降**；拒答规则口径需后续升版治理 |

### Phoenix Experiment 留档

- 基线：`baseline__formal-v3-formal-200__20261218`（formal-v3-formal-200 / `RXhwZXJpbWVudDox`）
- 实验 1：`rerank-on__formal-v3-hidden__exp1`（`RXhwZXJpbWVudDoz`）
- 实验 2：Dev `topn-2/6/8/10__formal-v3-dev__exp2`（`RXhwZXJpbWVudDo0/1/2/3`）；Hidden 确认 `topn-6__formal-v3-hidden__exp2-confirm`（`RXhwZXJpbWVudDo0`）
- 实验 3：`rerank-opt-e1__formal-v3-hidden__exp3`（`RXhwZXJpbWVudDoxMA==`）
- 实验 4：`concise-prompt__formal-v3-hidden__exp4`（`RXhwZXJpbWVudDo5`）
- UI 直链与逐题 traceId 见 [p5-summary.md](../reports/p5-summary.md) 与 [p5-trace-index.json](../reports/p5-trace-index.json)。

### 诚实记录与限制

- 每个 variant 为单轮运行（预热 2 条后逐题执行），未做 3 次重复取中位数；性能结论仅代表本次实测，受网络与机器负载影响；
- judge error 2 条（topn-8 Dev 与 exp3 Hidden 各 1 条 T5 题 judge 返回非法 JSON 重试仍失败）按 error 单列，不进入语义均值分母；
- topN-8 的 judge error 修正后仍为 1 条（error 单独报告）；exp3 的 RSS 仅优化版采集（51.1 MB），rerank-on 未采集，不据此下结论；
- 实验 3 代码改动未合入默认分支，仅以 patch 留档；实验 1 的 rerank recall 下降及实验 4 的过度拒答口径变化均如实呈现，未做选择性剔除。
