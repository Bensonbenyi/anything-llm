> 所属：[AnythingLLM RAG 评测方案](../README.md) ｜ 上一章：[第 6 章 评分器（Evaluator）设计与评测方法](06-evaluators.md) ｜ 下一章：[第 8 章 评测自动化与回归测试](08-automation-regression.md)

---

## 第 7 章 版本对比实验（特性优化 → 性能提升量化）

> 这是整份方案"最值钱"的一章：把"改了什么"变成"好了多少、贵了多少"的硬数字。核心纪律是**受控变量法**：一次只动一个变量，其余全部冻结，配对比较，统计检验。本章给出可直接执行的实验矩阵、执行流程、报告模板与防坑清单。

### 7.1 实验设计的四条铁律

1. **单变量（One-factor-at-a-time）**：一次实验只改一个变量（如只开 rerank），其余配置、语料、题集、LLM、judge 全部冻结。否则无法归因。
2. **配对（Paired）**：A/B 在同一批题、同一套 gold、同一环境下逐题比较；用配对统计而非独立均值相减。
3. **可复现（Reproducible）**：语料指纹、题集版本、embedding/rerank/LLM 模型标识、依赖锁、硬件、随机种子、温度全部记录进 trace（第 5 章 L-c）。
4. **去冷启动（Warm）**：embedding/rerank 模型首次加载有冷启动（ONNX 下载/编译），必须预热后再测；每轮重复 ≥3 次取中位数。

### 7.2 实验变量矩阵（Variant Matrix）

以下变体均锚定第 2 章真实可调点。`baseline` 为仓库默认配置（`topN=4`、`similarityThreshold=0.25`、`vectorSearchMode=default`）；评测语料切分按 bge-small-zh 窗口校准为 `chunkSize=500`、`chunkOverlap=20`（见环境清单 K9）。

| 变体 ID | 改动 | 改的代码/配置 | 观测目标（假设） |
|---|---|---|---|
| `baseline` | 默认 | — | 基线 |
| `rerank-on` | 开 rerank | `workspace.vectorSearchMode="rerank"` → `lance/index.js:451` | 检索质量↑，时延↑ |
| `topn-2 / 6 / 8 / 10` | 调 topN | `workspace.topN` | Recall↑但噪声/成本↑，找拐点 |
| `thr-020 / 030 / 035` | 调阈值 | `workspace.similarityThreshold` | 召回 vs 噪声权衡 |
| `chunk-512 / 1500` | 调切分 | `TextSplitter` 参数 | chunk 粒度对召回与 token 的影响 |
| `embed-<modelB>` | 换 embedding | `EmbeddingEngines/*` | 检索质量 vs embed 时延/维度 |
| `rerank-<modelB>` | 换 rerank 模型 | `EmbeddingRerankers/native` | 精排质量 vs 时延 |
| `backfill-off` | 关回填 | 停用 `fillSourceWindow`（`stream.js:225`） | T5 追问↓、T2 新主题污染↓ |
| `mode-query-vs-chat` | 模式对比 | `chatMode` | 拒答行为差异、幻觉率差异 |
| `code-opt-*` | 代码级性能优化 | 见 7.3 | 同质量下时延/吞吐提升 |

### 7.3 代码级优化的对比实验（简历"性能提升"专用）

题目要求里"通过变更特性/代码优化，对比优化前后效率提升"——这类实验的价值在于**效果不变或更好，同时更快/更省**。结合本仓库的可优化点，可设计如下"优化前后"对照（每项都是真实存在的可改进空间）：

| 实验 | 优化内容 | 为什么可能提升 | 对照指标 |
|---|---|---|---|
| **E1 rerank 候选上限** | 调整 `searchLimit = min(50, max(10, topN, ceil(total*0.1)))` 的系数/上限（`lance/index.js:130-133`） | 候选越多精排越准但越慢；找"质量-时延"帕累托拐点 | nDCG@4 ↑? / `t_rerank` ↓? |
| **E2 rerank 批处理** | 利用 `maxBatchSize=10` 分批推理 vs 一次性传入 | 内存可控、避免 RSS 抬高；批大小影响吞吐 | RSS ↓、`t_rerank` 稳定性 |
| **E3 embedding 调用** | 统一 `encoding_format`/维度参数（如 Generic OpenAI 强制 `float`，避免返回 base64 或维度不符） | 减少解析开销、避免重试 | `t_embed` ↓、向量正确率 |
| **E4 结果缓存** | 对"高频重复 query"做检索缓存（命中则跳过 embed+search+rerank） | 重复提问场景直接命中 | P50 时延↓、命中率 |
| **E5 候选预过滤** | 先阈值剪枝再 rerank（现有逻辑 `lance/index.js:141-151` 已做，可量化其收益） | 减少 rerank 输入条数 | `t_rerank` ↓、质量不变 |

> **这些优化必须"效果等价或更优"才有说服力**：报告里要同时给"质量指标（nDCG/Recall/Faithfulness）无下降"和"性能指标（时延/RSS/成本）下降 X%"。只报速度不报质量，面试官会追问"是不是牺牲了效果"。

### 7.4 实验执行流程（标准化 8 步）

```
Step 1  冻结版本：git commit 两个版本（baseline / variant），记录 commit hash
Step 2  准备语料：固定 corpus（指纹一致），清空历史向量库
Step 3  灌库：ingest 文档 → TextSplitter 切分 → embedding → 写入 LanceDB
        （记录 chunk_count、embed 总耗时、向量库大小）
Step 4  预热：跑 3~5 条无关 query，让 embedding/rerank 模型加载完成
Step 5  跑题集：对 Dev/Hidden 集逐题调用（LLM 温度=0），每题产生一条 trace
Step 6  评分：确定性评分器 + LLM-judge（judge 版本固定），写回 Phoenix Experiment
Step 7  聚合：按整体 + 切片（domain×category×difficulty）汇总，计算均值/置信区间
Step 8  显著性：paired bootstrap / McNemar，产出对比报告（第 7.7 模板）
```

**执行脚本骨架（Node，示意）**：

```js
// evals/harness/runExperiment.js（示意）
async function runVariant({ variant, dataset, corpus, llm, judge }) {
  await resetVectorDb(corpus);                    // Step 2 清库
  const ingestStat = await ingestCorpus(corpus);   // Step 3 灌库（记录耗时/块数）
  await warmup(5);                                 // Step 4 预热
  const results = [];
  for (const ex of dataset) {                      // Step 5 逐题跑
    const t0 = now();
    const out = await callChat({ question: ex.question, chatMode: ex.chat_mode, config: variant.config });
    const latency = now() - t0;
    const scores = await scoreAll({ example: ex, output: out }); // Step 6 评分
    results.push({ id: ex.id, out, latency, scores, traceId: out.traceId });
  }
  return { variant: variant.id, ingestStat, results, summary: aggregate(results) }; // Step 7
}
// Step 8：baseline 与 variant 的 results 按 id 配对后做显著性检验
```

### 7.5 结果呈现：三张表 + 一张图

**表 A：效果对比（质量）**

| 变体 | HitRate@4 | Recall@4 | nDCG@4 | Context Recall | Faithfulness | Correctness | 拒答正确率 |
|---|---|---|---|---|---|---|---|
| baseline | 0.xx | 0.xx | 0.xx | 0.xx | 0.xx | 0.xx | 0.xx |
| rerank-on | ↑/↓ 数值 | … | … | … | … | … | … |
| topn-8 | … | … | … | … | … | … | … |

**表 B：成本对比（性能）**

| 变体 | `t_embed` P50 | `t_vector` P50 | `t_rerank` P50 | TTFT P95 | E2E P95 | prompt_tokens/题 | $/query | 进程 RSS |
|---|---|---|---|---|---|---|---|---|
| baseline | … | … | … | … | … | … | … | … |
| rerank-on | … | … | … | … | … | … | … | … |

**表 C：显著性（配对检验）**

| 对比 | 指标 | baseline 均值 | variant 均值 | Δ | 95% CI | p 值 | 是否显著 |
|---|---|---|---|---|---|---|---|
| rerank-on vs baseline | nDCG@4 | … | … | +x.xx | [a,b] | <0.05? | ✅/❌ |

**图：帕累托前沿（质量 vs 时延）**——把每个变体画成 (E2E P95, nDCG@4) 的点，靠"左上"的（又快又准）为优。这张图能直观回答"多花 0.8s rerank 换来多少 nDCG"，是面试讲解的杀手锏。

> **数字必须实测填充**：本方案坚决不预制"假数据"。表内 `…`/`0.xx` 必须由第 7.4 流程在真实环境跑出。简历/报告中引用的任何"提升 X%"，都应能指向某次 Experiment 的 traceId 与报告文件。

### 7.6 "提速 X%" 的严谨口径

声称性能提升时必须交代清楚：

1. **测的是哪个阶段**：是 TTFT 还是 E2E？是检索还是生成？（分阶段归因，见 4.5）
2. **统计量**：P50 还是 P95？只看均值会误导。
3. **样本量**：多少题 × 多少次重复。
4. **是否去冷启动**：首轮含模型加载的时延要剔除或单列。
5. **并发条件**：单请求还是 N 并发？（吞吐指标必须标并发度）
6. **硬件**：CPU 型号、内存、是否 GPU。
7. **质量是否等价**：若"提速"以质量下降为代价，必须同时报告质量指标变化。

> 反面教材："我们优化后快了 50%" 但没说是 P50 还是 P95、没去冷启动、没提质量是否下降——这种数字经不起追问。方案要求每个性能结论都附"阶段 + 统计量 + 样本 + 硬件 + 质量对照"。

### 7.7 三个可执行的样板实验（照此即可产出数据）

**样板实验 1：rerank on/off（效果 vs 成本）**
- 目的：量化 rerank 的价值与代价。
- 做法：`baseline`(default) vs `rerank-on`，其余全冻结。
- 预期观测：nDCG@4 / Recall 提升（尤其 T7 抗干扰）、`t_rerank` 增加、RSS 上升。
- 产出：表 A/B/C 各一行 + 帕累托图两点。

**样板实验 2：topN 参数扫描（Recall vs 上下文成本）**
- 目的：找"召回收益递减、token 成本激增"的拐点。
- 做法：topN ∈ {2,4,6,8,10}，画 Recall@k 与 prompt_tokens 随 topN 的曲线。
- 产出：双轴折线图（Recall 与 token 成本），标注推荐工作点。

**样板实验 3：代码级优化（E1~E5 任选）**
- 目的：证明代码优化"质量不降、性能提升"。
- 做法：`code-opt` 前后两版，同题集配对跑。
- 产出：质量表（确保无显著下降）+ 性能表（时延/RSS 下降 X%，附显著性）+ 结论。

### 7.8 防"假提升"陷阱清单（自查用）

| 陷阱 | 表现 | 规避 |
|---|---|---|
| 语料/题集变了 | 拿新题集对比旧基线 | 校验语料指纹与 dataset 版本一致 |
| 冷启动污染 | 首轮慢被算进均值/或首轮快被算入 | 预热 + 每轮重复取中位数 |
| 缓存命中 | 重复 query 命中缓存导致"变快" | 每轮清缓存，或固定是否启用缓存 |
| 过拟合 test | 反复根据 test 调参 | 调参只看 dev，结论只看 test |
| judge 漂移 | 换了 judge 模型/prompt 导致分虚高 | 冻结 judge 版本，变更即重跑对齐集 |
| 样本不足 | 30 题切片得出"显著提升" | 报告样本量与置信区间，切片结论标注"参考" |
| 并发干扰 | 压测时其他进程抢 CPU | 独立评测机、锁频/记录负载 |
| 幸存者偏差 | 只报成功题 | 全量报告，含失败样例分析 |

