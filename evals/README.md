# AnythingLLM RAG 检索与 Agent 质量评测方案（企业级）

> 文档类型：评测计划书 / Evaluation Plan
> 版本：v1.0（草稿，随调研逐步补全；2026-12-05 数据集口径升级为 v1.0 1,200 题基线）
> 评测对象：AnythingLLM 的 RAG 检索链路（WorkSpace 知识库问答）
> 评测平台：Arize Phoenix（Trace / Dataset / Experiment / Evaluator）+ Coding Harness Tracing
> 目标读者：项目维护者、求职面试官、评测工程师
> 状态：编写中（分章节增量产出）

---

## 一、这份目录是什么

本目录是评测方案全文的**分章节拆分版**。原始大文件 `../RAG_EVAL_PLAN.md`（约 1585 行）已按「第 0 章 ~ 第 10 章」拆成 `docs/` 下的 11 个 Markdown 文件。

拆分目的：**避免一次性把十万字全部载入上下文导致膨胀**。需要哪一章就只读哪一章，正文内容与原文逐字一致，未做任何改写。

- 原文全文仍保留在 `../RAG_EVAL_PLAN.md`，本目录只是它的结构化镜像。
- 每个章节文件顶部有「上一章 / 下一章 / 返回索引」导航。

## 二、方案一句话概览

为 AnythingLLM 的 RAG 链路（文档摄取 → 向量化 → 检索含 rerank → 上下文回填 → Prompt 组装 → LLM 生成）搭建一套**可量化、可复现、可回归**的企业级评测体系：用 Arize Phoenix 把每次请求全过程 trace 下来，配一套分类型题集（T1–T9）与五层指标体系（L1–L5），再用受控单变量对比实验量化「改一个参数 / 换一个模型」到底让质量与时延变化多少，最后接入 CI 门禁防止悄悄退化。既服务工程归因，也作为求职简历的「AI 评测 / Agent 评测」项目。

## 三、章节索引

| 章节 | 文件 | 主题 | 一句话摘要 |
|---|---|---|---|
| 第 0 章 | [00-document-guide.md](docs/00-document-guide.md) | 文档定位与阅读指南 | 说明方案解决什么问题、按兴趣的阅读路径、五条贯穿全文的设计原则（可复现/分层归因/成本受控/统计显著/自动化回归）。 |
| 第 1 章 | [01-background-goals-scope.md](docs/01-background-goals-scope.md) | 背景、目标与评测范围 | AnythingLLM RAG 链路现状与度量缺口，7 个可验证目标 G1–G7，In/Out Scope，以及「基于证据」的金标准判定口径。 |
| 第 2 章 | [02-system-architecture.md](docs/02-system-architecture.md) | 被测系统架构与可评测点拆解 | 全方案地基：`stream.js` 主链路图、普通检索 vs rerank 两条路径差异、`distanceToSimilarity` 换算、`fillSourceWindow` 回填、可评测点总览表（锚定真实代码行号）。 |
| 第 3 章 | [03-dataset-design.md](docs/03-dataset-design.md) | 评测数据集与题集设计 | 题集六性质、8 领域两层多格式语料（Pilot 80 篇 / v1.0 800 篇，真实领域+虚构内容，pdf/docx/xlsx/md）与 L1–L6 检索难点正交、语料指纹与 dataset/qset/annotation 三版本号、T1–T9 题型分类法与 v1.0 配比（1,000 正式 + 200 鲁棒性）、JSONL Schema v2（Primary/Alternative/Evidence Groups/version_context/robustness/provenance）、三条造题路径、双 LLM 交叉标注 κ + 人工仲裁、Dev/Regression/Hidden 三分与规模建议。 |
| 第 4 章 | [04-metrics.md](docs/04-metrics.md) | 指标体系（检索/生成/端到端/性能） | 五层指标 L1–L5：检索 Recall/nDCG/MRR、上下文 Precision/Recall、生成忠实度/正确性/引用/拒答、分阶段性能 TTFT/P95/RSS、业务成功率；含指标→数据来源映射与 SLO 建议。 |
| 第 5 章 | [05-observability-tracing.md](docs/05-observability-tracing.md) | 可观测性与 Trace 设计（含 Phoenix 接入） | 可观测性三层次（含 Coding Harness Tracing）、Phoenix Docker 部署、OpenInference + OTLP 接入、span 树与属性规范、最小侵入埋点（默认关闭）、Phoenix Experiment 范式、隐私脱敏。 |
| 第 6 章 | [06-evaluators.md](docs/06-evaluators.md) | 评分器设计与评测方法 | 评分器选型矩阵（确定性优先）、确定性评分器代码、LLM-as-judge 设计与校准（黄金对齐集 + κ/Spearman + 偏差缓解 + 版本冻结）、人工评审、分数聚合与六种评测方法。 |
| 第 7 章 | [07-version-comparison.md](docs/07-version-comparison.md) | 版本对比实验 | 四条铁律（单变量/配对/可复现/去冷启动）、实验变量矩阵、代码级优化 E1–E5、标准化 8 步流程、三表一图（含帕累托图）、「提速 X%」严谨口径、防假提升清单。 |
| 第 8 章 | [08-automation-regression.md](docs/08-automation-regression.md) | 评测自动化与回归测试 | 三层自动化 T1 单测 / T2 quick / T3 full、与现有 jest 体系的关系、评分器单测与埋点契约测试、基线快照、门禁规则（容差+显著性）、GitHub Actions 集成、flaky 治理。 |
| 第 9 章 | [09-roadmap-deliverables.md](docs/09-roadmap-deliverables.md) | 实施路线图、里程碑与交付物 | Phase 0–5 分阶段推进（基础设施→数据集 v1→评分器与基线→版本对比→自动化回归→规模化），每阶段目标/任务/交付物/DoD，交付物清单与总验收标准。 |
| 第 10 章 | [10-risk-compliance-appendix.md](docs/10-risk-compliance-appendix.md) | 风险、合规、局限与附录 | 风险登记表 R1–R10、合规与伦理（隐私/judge 外发/评测诚信/许可）、已知局限、附录 A 目录命令速查、术语表、参考标准、简历与面试口径、变更记录。 |

## 四、各章摘要（详细）

**第 0 章 · 文档定位与阅读指南**
明确本文档的两个目标——工程上回答「这次改动到底让检索/回答变好还是变坏、好多少」，求职上作为经得起面试追问的评测项目。给出按兴趣的阅读路径，并定义贯穿全文的 5 条原则：可复现、分层归因（检索差≠生成差）、成本受控、统计显著、自动化回归。

**第 1 章 · 背景、目标与评测范围**
指出 AnythingLLM 默认以 LanceDB + `RecursiveCharacterTextSplitter` + 可选本地 CrossEncoder rerank + `fillSourceWindow` 回填的链路缺少度量闭环，由此提出 7 个 Definition of Done（G1–G7）。划定 In Scope（摄取切分/向量化/检索/回填/组装生成/两种聊天模式/agent 检索）与 Out of Scope（解析器正确率、前端体验、纯对话、多模态），并确立基于证据的金标准：事实覆盖 + 有据 + 无冲突 + 引用正确。

**第 2 章 · 被测系统架构与可评测点拆解**
全方案地基，所有指标与实验都锚定真实代码。以 `stream.js` 的 `streamChatWithWorkspace` 为主干画出主链路；对比普通检索 `similarityResponse` 与 rerank 检索 `rerankedSimilarityResponse` 的内部差异（含 `searchLimit = min(50, max(10, topN, ceil(total*0.1)))`）；解释 `distanceToSimilarity` 的相似度换算；剖析 `fillSourceWindow` 回填的双向影响；最后给出「阶段 × 代码位置 × 可调变量 × 主要指标」的可评测点总览表。

**第 3 章 · 评测数据集与题集设计**
评测的「标尺」。定义题集六性质（可判定/有区分度/有依据/无泄漏/可复现/场景化）；设计"8 个互不相关领域 × 两层子领域（真实领域+虚构内容，pdf/docx/xlsx/md 四种真实格式）"的多领域语料（Pilot corpus-small 80 篇 / v1.0 corpus-full 800 篇），并用 L1–L6 检索难点维度与领域维度正交铺开、配语料指纹与 dataset/qset/annotation 三版本号规则；给出 T1–T9 九类题型分类法及 v1.0 配比（1,000 正式 + 200 鲁棒性）；规定 Schema v2 字段（Primary/Alternative/Evidence Groups/version_context/robustness/provenance）；描述人工精标/LLM 合成/难例挖掘三条造题路径及质量控制（双 LLM 交叉标注 + Cohen's κ + 人工仲裁，如实标注非人类双人 κ）；专章设计 T7 五类负样本与 T6 多轮；用 Dev/Regression/Hidden 三分防过拟合；给规模建议与 Phoenix Dataset 集成；最后是标注 SOP。

**第 4 章 · 指标体系**
解决「分辨率」问题。给出五层指标体系总览图：L1 检索质量（Recall@k/Precision@k/MRR/nDCG@k/MAP@k）、L2 上下文质量（Context Precision/Recall、回填污染率）、L3 生成质量（忠实度/答案相关性/正确性/引用/拒答三指标）、L4 性能成本（分阶段 t_embed/t_vector_search/t_rerank/t_backfill/t_ttft、TTFT、P50/P95、RSS）、L5 端到端业务（任务成功率、每正确回答成本）。附指标→数据来源映射表、SLO 建议、聚合与切片方法。

**第 5 章 · 可观测性与 Trace 设计**
让每个阶段都变成 Phoenix 里可下钻的 span。区分 L-a 请求级 Trace、L-b 评测级 Experiment、L-c Harness 级 Tracing；给出 Phoenix 自托管部署命令与 OpenInference + OTLP 接入架构；定义 span 树与命名规范、span 属性字段规范（能算第 4 章指标的原始数据）；给出最小侵入埋点方案（`withSpan` 包装、`EVAL_TRACING_ENABLED` 默认关闭）；介绍 Phoenix Experiment 范式、隐私脱敏采样留存策略与一条端到端 trace 示例。

**第 6 章 · 评分器设计与评测方法**
解决「怎么算出来」。评分器选型矩阵强调确定性优先、LLM-judge 兜底、人工校准；给出确定性评分器（`recallAtK`/`ndcgAtK`/`mrr`/`hitAtK`/`isRefusal`）实现；详述 LLM-as-judge 的设计规范与忠实度、正确性、Context Precision/Recall 三个 judge prompt；重点讲 judge 校准四件套（黄金对齐集 + κ/Spearman + 偏差缓解 + 版本管理）；人工评审、分数聚合成功判定权重、六种评测方法（离线批测/A-B/消融/参数扫描/显著性检验/交叉验证语料）；最后是评分器落地目录清单。

**第 7 章 · 版本对比实验**
把「改了什么」变成「好了多少、贵了多少」的硬数字。四条铁律：单变量、配对、可复现、去冷启动；给出变体矩阵（baseline / rerank-on / topN / threshold / chunk / embed / rerank 模型 / backfill-off 等）与代码级优化 E1–E5；标准化 8 步执行流程与脚本骨架；结果呈现三张表 + 帕累托图；「提速 X%」的严谨口径（阶段/统计量/样本/去冷启动/并发/硬件/质量对照）；三个样板实验；防「假提升」陷阱自查清单。

**第 8 章 · 评测自动化与回归测试**
让评测「持续」。三层自动化：T1 单测（随 `yarn test`）、T2 quick（PR 门禁）、T3 full（nightly）。强调慢评测脚本绝不能放 `__tests__`；给出评分器单测示例与埋点契约测试（行为等价 + 默认直通 + 脱敏）；定义基线快照与门禁规则（容差 + 显著性双判据）；quick/full 分层；GitHub Actions workflow 示例与成本控制；触发矩阵；flaky 治理（区分 error 与 wrong）；报告与趋势。

**第 9 章 · 实施路线图、里程碑与交付物**
把前八章工程化成可执行路径。Phase 0 基础设施 → Phase 1 数据集 v1 → Phase 2 评分器与基线 → Phase 3 版本对比实验 → Phase 4 自动化与回归 → Phase 5 规模化与固化，每阶段有目标、任务、交付物与 DoD；给出交付物清单、角色职责，以及 6 条总验收标准。

**第 10 章 · 风险、合规、局限与附录**
风险登记表 R1–R10（judge 失真、过拟合、漂移、成本、flaky、埋点影响、PII、样本不足等）；合规与伦理（数据隐私、judge 数据外发、评测诚信不造假、第三方许可）；六条已知局限与诚实声明；附录 A 目录结构与命令速查、附录 B 术语表、附录 C 参考标准与工具、附录 D 简历与面试口径（简历条目/高频追问/电梯陈述）、变更记录。

## 五、推荐阅读路径

- **只想看结论与架构**：第 1、2 章。
- **关心怎么造题、怎么算分**：第 3、4、6 章。
- **关心怎么接 Phoenix、怎么看 Trace**：第 5 章。
- **关心怎么做版本对比、怎么产出性能提升数据**：第 7 章。
- **关心怎么进 CI、怎么做回归**：第 8 章。
- **关心整体推进节奏与交付**：第 9 章。

## 六、目录结构

```
evals/
├─ README.md                          # 本索引（整体概要 + 各章摘要）
└─ docs/                              # 方案全文的分章节 Markdown
   ├─ 00-document-guide.md            # 第 0 章
   ├─ 01-background-goals-scope.md    # 第 1 章
   ├─ 02-system-architecture.md       # 第 2 章
   ├─ 03-dataset-design.md            # 第 3 章
   ├─ 04-metrics.md                   # 第 4 章
   ├─ 05-observability-tracing.md     # 第 5 章
   ├─ 06-evaluators.md                # 第 6 章
   ├─ 07-version-comparison.md        # 第 7 章
   ├─ 08-automation-regression.md     # 第 8 章
   ├─ 09-roadmap-deliverables.md      # 第 9 章
   └─ 10-risk-compliance-appendix.md  # 第 10 章
```

> 说明：以上仅为「评测方案文档」的目录布局。方案第 10 章附录 A 中另有评测**工程代码**的规划布局（`datasets/`、`evaluators/`、`harness/`、`baselines/`、`reports/`），随 Phase 0 落地时再创建。
