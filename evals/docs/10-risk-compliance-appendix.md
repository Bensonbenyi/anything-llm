> 所属：[AnythingLLM RAG 评测方案](../README.md) ｜ 上一章：[第 9 章 实施路线图、里程碑与交付物](09-roadmap-deliverables.md)

---

## 第 10 章 风险、合规、局限与附录

### 10.1 风险登记表（Risk Register）

| 编号 | 风险 | 影响 | 缓解措施 |
|---|---|---|---|
| R1 | LLM-judge 与人工不一致，评分失真 | 结论不可信 | 黄金对齐集 + κ/Spearman 校准 + 版本冻结（6.4） |
| R2 | 评测集过拟合（反复按 test 调参） | 报告虚高、泛化差 | Dev/Regression/Hidden 严格隔离（3.8） |
| R3 | 语料/配置漂移导致不可比 | 版本对比无效 | 语料指纹 + 配置快照 + trace 记录（5.6.3/7.1） |
| R4 | 外部 API（LLM/embedding）成本与限流 | 评测跑不动/超支 | quick/full 分层、本地模型兜底、缓存（8.5） |
| R5 | 评测 flaky（LLM 非确定性、并发） | 门禁误报 | 温度 0、多次多数投票、独占机器、error≠wrong（8.7） |
| R6 | 埋点拖慢/影响生产 | 违背最小改动原则 | 默认关闭、采样、包装不改业务主干（5.6/5.8） |
| R7 | PII/敏感数据进入 trace 或外发 judge | 合规风险 | 脱敏、截断、哈希、私有 judge（10.2） |
| R8 | 样本量不足却下"显著"结论 | 结论不可靠 | 报告样本量/CI，切片标注"仅供参考"（3.9/4.9） |
| R9 | 只用单一领域，结论不泛化 | 外推性差 | 多领域 + L1–L6 分层验证（3.2） |
| R10 | 评测脚本自身有 bug 导致假分 | 全盘失真 | 评测器亦写单测 + 元评测（8.3/10.3） |

### 10.2 合规与伦理

- **数据隐私**：评测语料采用"真实领域 + 虚构内容"（无 PII、无第三方 license），不外发真实企业数据；trace 中禁止出现 API Key、用户令牌、个人隐私字段；对回答/文档可截断或哈希。
- **judge 数据外发**：若用云 LLM 做 judge，需确认数据可外发；敏感场景改用本地模型 judge。
- **评测诚信**：**不制造、不预填虚假性能数字**；所有指标由实跑产生并可追溯；失败样例必须如实报告（含"回填污染""拒答把可回答题也拒了"等负面结果）。这是评测工作的底线，也是求职时最能体现职业素养的点。
- **许可**：引入的第三方评测数据集需检查 license，遵守其引用要求。

### 10.3 已知局限与诚实声明

一份可信的评测方案必须主动声明边界，而不是宣称"万能"：

1. **离线 ≠ 线上**：离线题集的分布与真实用户提问存在差异；离线提升不必然等于线上体验提升（需 A/B 上线验证）。
2. **虚构语料 ≠ 真实企业知识库**：多领域虚构语料虽覆盖跨域干扰，仍不等于真实行业语料；跨行业泛化需更多领域/真实语料验证。
3. **judge 偏差**：LLM-judge 存在长度/位置/自我偏好等偏差，已缓解但未消除；结论在"高一致率"前提下才可信。
4. **样本量限制**：细粒度切片（如 T7 仅数十题）的差异只作趋势参考，不下强结论。
5. **性能数据的机器依赖**：时延强依赖硬件与负载，报告必须标明环境，不可跨机器直接比较。
6. **"正确"的定义有主观性**：key_facts 的拆解粒度会影响正确性分数，需以标注规范固定。

### 10.4 附录 A：目录结构与命令速查

```
anything-llm/
├─ RAG_EVAL_PLAN.md                 # 本方案
└─ evals/
   ├─ datasets/<corpus_id>/*.jsonl  # 题集（第 3 章）
   ├─ evaluators/                   # 评分器（第 6 章）
   │  ├─ retrieval.js
   │  ├─ refusal.js
   │  ├─ faithfulness.js
   │  ├─ correctness.js
   │  └─ context.js
   ├─ harness/                      # tracing + 执行器 + 门禁（第 5/7/8 章）
   │  ├─ tracing.js
   │  ├─ run.js
   │  └─ gate.js
   ├─ baselines/baseline.json       # 基线快照
   └─ reports/                      # 产出的报告
```

常用命令（示意）：

```bash
# 起 Phoenix
docker run -d -p 6006:6006 -p 4317:4317 arizephoenix/phoenix:latest

# 跑快速回归（PR 级）
EVAL_TRACING_ENABLED=true node evals/harness/run.js --suite=quick --variant=pr

# 跑全量
EVAL_TRACING_ENABLED=true node evals/harness/run.js --suite=full --variant=nightly

# 门禁判定
node evals/harness/gate.js --baseline evals/baselines/baseline.json --current evals/reports/latest.json

# 评分器单测（随既有测试体系）
yarn test -- server/__tests__/evals
```

### 10.5 附录 B：术语表

| 术语 | 含义 |
|---|---|
| RAG | Retrieval-Augmented Generation，检索增强生成 |
| Chunk | 文档切分后的文本片段（本仓库默认 chunkSize=1000；评测语料按 bge 窗口校准为 500） |
| topN | 检索返回的结果条数（默认 4） |
| similarityThreshold | 相似度阈值，低于则丢弃（默认 0.25） |
| rerank | 对候选集用 CrossEncoder 精排（本仓库 Xenova/ms-marco-MiniLM-L-6-v2） |
| searchLimit | rerank 前拉取的候选数上限（min(50, max(10, topN, ceil(total*0.1)))） |
| fillSourceWindow | 历史引用回填（补齐上下文，只进 context 不进展示 sources） |
| Recall@k / nDCG@k / MRR | 检索排序质量指标 |
| Faithfulness | 忠实度，回答事实能否被上下文支撑 |
| LLM-as-judge | 用 LLM 作为评分器 |
| Phoenix | Arize 开源 LLM 可观测与评测平台 |
| OpenInference | 面向 LLM 的 span 语义约定（RETRIEVER/LLM/EMBEDDING…） |
| OTLP | OpenTelemetry Protocol，Phoenix 的接入协议 |

### 10.6 附录 C：参考标准与工具

- **Arize Phoenix**：开源 LLM tracing / dataset / experiment / evaluator 平台（自托管，OTLP 接入）。
- **OpenInference**：LLM 应用的可观测语义约定（span kind、retrieval.documents 等）。
- **OpenTelemetry**：通用可观测标准（span/metric/trace），Phoenix 基于它。
- **RAGAS 类指标范式**：Faithfulness / Answer Relevance / Context Precision / Context Recall 的经典定义与判定思路。
- **信息检索经典指标**：Recall@k、Precision@k、MRR、nDCG@k、MAP。

> 引用这些是为了说明"指标不是自创"，而是建立在业界共识之上——面试时被问"你的指标依据是什么"，可答"检索侧用 IR 经典指标，生成侧用 RAGAS 范式 + LLM-judge 校准"。

### 10.7 附录 D：简历与面试口径（求职导向）

#### D.1 简历项目条目（可裁剪成一到两条）

> **AnythingLLM RAG 检索评测系统**（个人项目 / 开源项目评测实践）
> - 基于 **Arize Phoenix + OpenTelemetry(OpenInference)** 为 AnythingLLM 的 RAG 检索链路搭建端到端可观测与评测体系，覆盖 embedding → 向量检索 → rerank → 上下文回填 → 生成的完整 span 树。
> - 设计覆盖 **8 个互不相关领域（两层领域结构、pdf/docx/xlsx/md 四种真实文档格式）** 的 **T1–T9 九类评测题集**（事实/语义/多跳/表格/摘要/多轮/拒答/抗干扰/版本时效）与 **五层指标体系**（检索 Recall/nDCG/MRR、上下文 Precision/Recall、生成忠实度/正确性/引用、性能 TTFT/P95、端到端成功率）。
> - 建立"**确定性评分器优先 + LLM-judge 校准（κ/Spearman）**"的评分体系，并用**受控单变量 + 配对显著性检验**完成 rerank on/off、topN 扫描、代码级优化等版本对比实验，产出可追溯的质量-时延帕累托数据。
> - 将评测接入 **CI 回归门禁**（quick/full 分层、基线快照 + 容差 + 显著性判定），实现改动对 RAG 质量的自动防退化。

#### D.2 面试高频追问与回答要点

| 追问 | 回答要点（对应章节） |
|---|---|
| 你怎么定义"回答是对的"？ | 四条件：事实覆盖 key_facts + 有据（上下文支撑）+ 无冲突错误 + 引用正确（1.4/6.6） |
| 检索质量怎么量化？ | 用 gold_chunk 算 Recall@k/nDCG@k/MRR；注意要记录 rerank 前候选才能算准排序（4.2/5.5） |
| LLM-judge 凭什么可信？ | 黄金对齐集 + κ/Spearman 校准 + 偏差缓解 + 版本冻结（6.4） |
| 怎么证明改动真有提升？ | 单变量 + 配对比较 + bootstrap/McNemar 显著性 + 质量与成本同报（7.1/7.6） |
| rerank 值不值？ | 用帕累托图：nDCG 提升 vs `t_rerank`/RSS 成本，给出工作点建议（7.7） |
| 回填会不会帮倒忙？ | 用 T6 追问准确率 vs "旧文档污染率"双向度量，A/B 回填 on/off（2.3/4.3） |
| 评测怎么进 CI 不拖慢、不烧钱？ | 三层分层：T1 单测随 yarn test；T2 quick（小语料+确定性+judge抽检）PR 跑；T3 full nightly（8.1/8.5） |
| 评测自己会不会错？ | 评测器亦写单测 + 元评测（judge 与人工对齐）+ error≠wrong 分开统计（8.3/8.7/10.1） |
| 为什么用这个相似度换算？ | `distanceToSimilarity` 把正交/反向压到 0，防止不相关越阈；可做归一化对照实验（2.2） |
| 数据从哪来、会不会泄漏答案？ | 8 个互不相关领域（pdf/docx/xlsx/md 四种格式）的虚构语料 + 人工精标 + LLM 合成去泄漏检测 + 双 LLM 交叉 κ + 人工仲裁（3.2/3.5） |

#### D.3 一句话电梯陈述

> "我给 AnythingLLM 的 RAG 做了一套可观测可回归的评测系统：用 Phoenix 把每次检索的召回、rerank、回填、生成全程 trace 下来，配一套分类型题集和多层指标，再用受控对比实验量化'改一个参数/换一个模型'到底让质量和时延变化多少，最后接进 CI 防止悄悄退化。"

### 10.8 变更记录

| 版本 | 日期 | 变更 |
|---|---|---|
| v1.0 | 2026-12-02 | 初稿：完成 0–10 章，覆盖背景/架构/数据集/指标/trace/评分器/对比实验/自动化回归/路线图/风险与附录 |
| v1.1 | 2026-12-05 | 数据集口径统一：8 领域两层语料（真实领域+虚构内容，pdf/docx/xlsx/md 四格式）、Schema 增 domain/sub_domain/format/version_sensitive、双 LLM 交叉 κ + 人工仲裁、PoC 160 题（8×20）、评测切分 chunkSize=500 |
| v1.2 | 2026-12-05 | T7 负样本改为每领域绝对/近似/时效三类各 1 题，PoC 由 160（8×20）扩至 168（8×21），分集 88/56/24，其余题型数量不变 |
| v1.3 | 2026-12-05 | 题集目标由 PoC 168 提升为正式基线 420（8 领域 × 52–53，T1 80 / T2 52 / T3 56 / T4 48 / T5 32 / T6 32 / T7 56 / T8 32 / T9 32），dev/test/regression = 200/160/60；保持 80 篇语料与 corpus_id 不变，新增 252 题按题型分批补齐 |
| v1.4 | 2026-12-05 | 题集目标升级为 v1.0 企业级基线：800 篇（8 领域 × 100）、1,000 正式题（T1 160 / T2 140 / T3 200 / T4 110 / T5 100 / T6 90 / T7 80 / T8 70 / T9 50）+ 200 独立鲁棒性题；难度 300/500/200 按题判定；分集 Dev/Regression/Hidden = 200/600/200（Regression 拆 full 600 + smoke 约 100）；Schema v2（Primary/Alternative/Evidence Groups/version_context/robustness/provenance）；420 扩量暂停，168 题保留为 Pilot |

---

> **结语**：本方案的每一章都可独立执行、独立验收；建议按第 9 章 Phase 0→5 推进，每完成一个 Phase 就用第 7 章的方法产出一次可展示的结论。评测工程的价值不在"报告多漂亮"，而在"结论经得起追问、过程能被复现"。
