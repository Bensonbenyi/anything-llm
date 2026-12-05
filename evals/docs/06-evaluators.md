> 所属：[AnythingLLM RAG 评测方案](../README.md) ｜ 上一章：[第 5 章 可观测性与 Trace 设计（含 Arize Phoenix 接入）](05-observability-tracing.md) ｜ 下一章：[第 7 章 版本对比实验（特性优化 → 性能提升量化）](07-version-comparison.md)

---

## 第 6 章 评分器（Evaluator）设计与评测方法

> 指标定义"算什么"，评分器定义"怎么算出来"。评分器分三类：**确定性评分器**（纯代码，可复现无成本）、**LLM-as-judge**（灵活但需校准）、**人工评审**（金标准但昂贵）。企业级方案是"确定性优先，LLM-judge 兜底，人工校准抽查"。

### 6.1 评分器选型矩阵

| 评分对象 | 首选方式 | 理由 | 成本 |
|---|---|---|---|
| 检索 Recall/nDCG/MRR | 确定性 | 有 gold chunk，纯集合/排序运算 | 0 |
| 引用命中（chunk 是否在上下文） | 确定性 | 集合包含 | 0 |
| 拒答识别 | 确定性（分类器）+ 复核 | 可用规则/小分类器判定"是否拒答" | 极低 |
| EM / F1 | 确定性 | 字符串/词级匹配 | 0 |
| 忠实度 | LLM-as-judge | 需语义理解 claim 支撑 | 中（token） |
| 答案相关性 | LLM-as-judge | 语义 | 中 |
| 正确性（对照标准答案） | LLM-as-judge（+ EM/F1 辅助） | 语义等价判定 | 中 |
| Context Precision / Recall | LLM-as-judge | 逐 chunk 判必要性 | 中高 |
| 主观满意度 | 人工 | 无法自动 | 高 |

> **原则**：任何"能确定性判定"的指标绝不用 LLM-judge（省钱、可复现、无偏）。LLM-judge 只用于"无法用规则表达"的语义判断，并必须经过第 6.4 节的校准。

### 6.2 确定性评分器（可直接实现）

#### 6.2.1 检索指标（Recall@k / nDCG@k / MRR）

```js
// retrievedIds: 系统返回的 chunk id，按排名从高到低
// goldIds:     题集标注的相关 chunk id（Set）
function recallAtK(retrievedIds, goldIds, k) {
  const topK = retrievedIds.slice(0, k);
  const hit = topK.filter((id) => goldIds.has(id)).length;
  return goldIds.size === 0 ? 0 : hit / goldIds.size;
}

function hitAtK(retrievedIds, goldIds, k) {
  return retrievedIds.slice(0, k).some((id) => goldIds.has(id)) ? 1 : 0;
}

function mrr(retrievedIds, goldIds) {
  for (let i = 0; i < retrievedIds.length; i++) {
    if (goldIds.has(retrievedIds[i])) return 1 / (i + 1);
  }
  return 0;
}

// nDCG@k，rel_i ∈ {0,1}（或分级 0/1/2）
function ndcgAtK(retrievedIds, goldIds, k) {
  const dcg = retrievedIds.slice(0, k).reduce((acc, id, i) => {
    const rel = goldIds.has(id) ? 1 : 0;
    return acc + rel / Math.log2(i + 2);
  }, 0);
  // IDCG：理想排序下前 |gold| 个位置都是相关
  const ideal = Array.from({ length: Math.min(goldIds.size, k) })
    .reduce((acc, _, i) => acc + 1 / Math.log2(i + 2), 0);
  return ideal === 0 ? 0 : dcg / ideal;
}
```

- **k 的选择**：普通检索 `k = topN`（默认 4）；rerank 场景额外用 `k = searchLimit` 评估"精排前候选的召回上限"（Recall 的天花板），用于回答"rerank 是不是把本来召回的好 chunk 排掉了"。
- **数据来源**：`retrievedIds` 来自第 5 章 `retrieval.vector_search.retrieval.candidates`（含未截断候选）或 `retrieval.similarity_search.retrieval.selected`（最终）。

#### 6.2.2 拒答评分器（T6）

判"模型是否拒答"可用两级：规则优先，规则不确定时用小 LLM 分类。

```js
const REFUSAL_PATTERNS = [
  /没有(相关)?信息/,
  /(无法|不能)(根据|基于)?(现有|提供的)?(资料|信息|上下文)?(回答|确定|得知)/,
  /not (enough|sufficient) information/i,
  /(i (don't|do not) know|cannot (answer|find))/i,
];
function isRefusal(answer) {
  return REFUSAL_PATTERNS.some((re) => re.test(answer));
}
// T6 判定：answerable=false 且 isRefusal(answer) => 正确拒答
//         answerable=false 且 !isRefusal(answer) => 误答（编造）
```

> 拒绝时还要区分"模型说了不知道" vs "模型换了话题/编造"——推荐再用 LLM-judge 复核 `isRefusal` 的假阳性/假阴性（规则可能漏判礼貌性拒答）。

#### 6.2.3 引用命中

- **引用是否包含支撑 chunk**：`output.sources` 的 id 与 `context.final_chunk_ids` / gold 求交。
- 注意 AnythingLLM 的 `sources` 结构（`{text, ...metadata}`，`stream.js:169-173/187-191`），引用 id 来自 `sourceIdentifier`。

### 6.3 LLM-as-judge 评分器

#### 6.3.1 通用设计规范（决定 judge 质量的关键）

1. **结构化输出**：强制 JSON（`{score, reason, claims?}`），禁止自由文本，便于解析与审计。
2. **温度 = 0**：保证可复现；如需鲁棒性再多次采样取多数。
3. **给出判定标准与边界示例**：prompt 里给"什么算支撑/什么算跑题"的 few-shot。
4. **禁止 judge 使用外部知识**：明确"仅基于给定上下文判断"，否则会把模型记忆当作依据，导致忠实度虚高。
5. **避免位置偏置**：对比类任务随机化 A/B 顺序，或双向各判一次取一致。
6. **避免长度偏置**：prompt 明确"答案长度不影响评分"。
7. **判分与理由分离**：先让 judge 列证据/claims，再给分（"先推理后结论"降低臆断）。

#### 6.3.2 忠实度（Faithfulness）judge

```
系统提示：
你是一个严格的 RAG 忠实度评分器。仅依据【上下文】判断【回答】中的事实主张是否有支撑，
不得使用你自己的知识。

步骤：
1. 将【回答】拆解为原子事实主张（claims）。
2. 对每条 claim，判断上下文能否直接或间接支撑（supported / not_supported）。
3. 输出 JSON：{"claims":[{"claim":"...","verdict":"supported|not_supported"}],
             "faithfulness": supported数/总数, "reason":"..."}

【上下文】
{{final_context_texts}}
【回答】
{{answer}}
```

#### 6.3.3 正确性（Correctness）judge

```
你是一个答案正确性评分器。对照【标准答案】【关键事实】判断【模型回答】是否正确。
判定：完全覆盖所有关键事实且无冲突错误=1；覆盖大部分=0.5~0.8；遗漏关键事实或含错误=0~0.3。
必须给出：{score, covered_key_facts[], missing_key_facts[], conflicts[], reason}
仅基于标准答案判定，不引入外部知识。
```

- 辅助用 EM / F1（对短事实题 T1/T3 有价值，但对长答案为公平需归一化后比较）。
- 语义相似度（embedding cosine）可作为快速代理，但**不作为最终正确性判据**（相似≠正确）。

#### 6.3.4 Context Precision / Recall judge

- **Context Recall**：把 `key_facts` 逐条问 judge "以下上下文能否支撑该事实"，覆盖比即 Context Recall。
- **Context Precision**：对每个进入上下文的 chunk 问 judge "该 chunk 对回答问题是否必要"，按排序加权（靠前的必要 chunk 权重高）求平均——即 RAGAS 的排序敏感版本。
- 这两者只对可回答题计算（T6 无 gold 事实）。

### 6.4 judge 的可靠性与校准（企业级必做）

自动评分器如果不校准，等于"用另一个黑箱给黑箱打分"。规范：

1. **黄金对齐集**：从测试集抽 ~10%（如 40 题），由人工按同一 rubric 打分，作为 judge 的"锚"。
2. **一致性度量**：
   - 分类判定（支持/不支持、拒答/未拒）：报告 **Cohen's κ**，目标 κ ≥ 0.7。
   - 连续分（0–1 正确性、忠实度）：报告 **Spearman 相关**或 **Pearson**，目标 ≥ 0.7；必要时做 judge 与人工的校准映射（isotonic/线性）。
3. **judge 自一致性**：同一 judge 温度 0 多次调用应稳定；若用采样，报告多次结果的方差；关键结论用"3 次多数投票"。
4. **已知偏差缓解**：
   - 长度偏置：控制 prompt，抽样验证长短答案得分无系统差。
   - 位置偏置：A/B 对照题双向判。
   - 自我偏好：judge 模型 ≠ 被测生成模型（避免"自己夸自己"）。
   - 过度宽松：rubric 要求"必须列出证据"，否则默认不支持。
5. **judge 版本管理**：judge 的 prompt、模型、rubric 视为"评分器版本"，变更必须记录并重跑对齐集——否则历史分数不可比。

> **面试深挖点**："你的 LLM-judge 凭什么可信？" 标准答案就是本节的"黄金对齐集 + κ/Spearman + 偏差缓解 + 版本管理"四件套。

### 6.5 人工评审（Human Eval）

用于：① 校准 judge（6.4）；② 对高价值题/争议题做金标准；③ 主观满意度。
- **抽样策略**：分层抽样（覆盖 D1–D8 领域与子领域、T1–T9、easy/hard、通过/失败 case 各半），避免只抽成功题。
- **评审界面**：展示 question / 检索到的上下文 / 模型回答 / 引用 / 标准答案，按 rubric 打分并记录"错误类型"（召回缺失 / 引用错误 / 幻觉 / 拒答错误 / 跑题）。
- **成本**：每轮正式评测抽 30–50 题人工复核即可，不必全量。

### 6.6 分数聚合与"成功"判定

- **单题成功判定**：按 1.4 节四条件，可定义为布尔（全部满足）或加权分：
  ```
  success_score = 0.4*correctness + 0.3*faithfulness + 0.2*citation_precision + 0.1*answer_relevance
  ```
  阈值（如 ≥ 0.7）判为成功。权重需在文档中固定并版本化，不可随结果反复调。
- **集合聚合**：报均值 + 95% 置信区间（bootstrap），并给出切片（domain × category × difficulty），便于按领域归因。
- **注意**：加权分的权重选择会显著影响结论，因此正式报告应**同时给出各分项指标的原始均值**，不只给加权总分，避免"用权重掩盖问题"。

### 6.7 评测方法（如何组织一次严谨的评测）

| 方法 | 目的 | 设计要点 |
|---|---|---|
| **离线批测（Batch）** | 建立基线 | 固定语料+配置+题集，全量跑，报告所有指标 |
| **A/B 对照（A/B Test）** | 验证单个改动的净效应 | 只改一个变量（如 rerank on/off），其余全冻结；paired 比较（同题同 gold） |
| **消融实验（Ablation）** | 拆解每个组件的贡献 | 例如：关 rerank、关回填、关置顶过滤，逐个关掉看指标掉多少 |
| **参数扫描（Sweep）** | 找最优工作点 | topN ∈ {2,4,6,8,10}、threshold ∈ {0.2,0.25,0.3,0.35} 网格/曲线 |
| **显著性检验** | 判断提升是否偶然 | paired bootstrap / McNemar（布尔成功）/ Wilcoxon（连续分），报告 p 值与效应量 |
| **交叉验证语料** | 防语料过拟合 | v1.0 在 Dev 上调参、在 Hidden 上验证（同语料不同文档）；v1.1 可再用扩展语料验证 |

> **paired 比较的重要性**：A/B 必须"同一批题、同一套 gold、同一环境"逐题配对比较，而不是两次独立跑均值相减。paired 设计能消除题目难度差异带来的方差，让"3% 提升"具备统计意义。

### 6.8 评分器落地清单（接入 Phoenix Evaluator）

每个评分器封装成 Phoenix evaluator 函数（输入 example + output，返回 `{name, score, label?, explanation?}`），统一放在 `evals/evaluators/` 目录：

```
evals/
├─ datasets/            # 第 3 章 JSONL（按 corpus_id 分目录）
├─ evaluators/          # 第 6 章评分器
│   ├─ retrieval.js     # recallAtK / ndcgAtK / mrr（确定性）
│   ├─ refusal.js       # isRefusal（确定性）
│   ├─ faithfulness.js  # LLM-judge
│   ├─ correctness.js   # LLM-judge
│   └─ context.js       # context precision/recall（LLM-judge）
├─ harness/             # 第 5 章 tracing + 第 7 章对比执行器 + 第 8 章回归
└─ reports/             # 产出报告（markdown/json）
```

> 目录沿用仓库既有"按任务建子目录、文档与脚本内聚"的习惯（与 `FIX_*/` 一致），便于后续维护与面试展示工程规范性。

