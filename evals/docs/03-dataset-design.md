> 所属：[AnythingLLM RAG 评测方案](../README.md) ｜ 上一章：[第 2 章 被测系统架构与可评测点拆解](02-system-architecture.md) ｜ 下一章：[第 4 章 指标体系（检索 / 生成 / 端到端 / 性能）](04-metrics.md)

---

## 第 3 章 评测数据集与题集设计

> 评测集是整个评测系统的"标尺"。标尺本身不准，后面所有指标、对比、回归都是自欺欺人。本章定义：用什么语料、造什么类型的题、字段怎么设计、怎么保证质量、怎么分集与版本化。

### 3.1 题集设计目标与判定口径

一套合格的 RAG 评测题集必须同时满足六个性质：

| 性质 | 含义 | 反例（失败形态） |
|---|---|---|
| 可判定（Judgeable） | 有明确的标准答案或明确的对错判据 | "聊聊这个文档"——无法打分 |
| 有区分度（Discriminative） | 不同质量系统在这道题上得分不同 | "1+1 等于几"——所有系统都对 |
| 有依据（Grounded） | 答案能在语料中找到支撑证据 | 依赖模型预训练知识的问题 |
| 无泄漏（Leak-free） | 题目不直接把答案原文抄在提问里 | "文档第 3 段说的 42 是多少" |
| 可复现（Reproducible） | 固定语料 + 固定配置可稳定复现 | 依赖实时网页内容 |
| 场景化（Realistic） | 贴近真实用户提问方式 | 全部是论文式长问句 |

**判定口径（与 1.4 节一致）**：一道题被判定为"成功"，需同时满足——
1. **事实覆盖**：回答覆盖标准答案的全部关键事实（key facts）；
2. **有据可依**：这些事实能被检索到的 chunk / 引用支撑（不依赖模型记忆、不臆造）；
3. **无冲突错误**：回答不含与标准答案相冲突的陈述；
4. **引用正确性**：标注的引用 doc 确实包含支撑该事实的文本（Citation Correctness）。

对于"应当拒答"的题（unanswerable），判定为成功当且仅当模型明确表示"知识库无相关信息"且未编造。

### 3.2 语料库（Corpus）构建

#### 3.2.1 语料设计：8 大领域 × 两层子领域 + L1–L6 检索难点（两维正交）

语料设计有两个互相独立的维度，必须分开考虑：

1. **领域维度（8 个互不相关的顶层领域，每个领域下再分子主题簇）**：
   - D1 产品使用说明手册（D1.1 大家电说明书 / D1.2 小电器说明书）
   - D2 法律与合同（D2.1 劳动合同 / D2.2 采购合同 / D2.3 服务条款）
   - D3 医疗与健康（D3.1 药品/器械说明 / D3.2 健康科普 / D3.3 诊疗流程）
   - D4 学术论文与研究（D4.1 实验论文 / D4.2 综述 / D4.3 数据集说明）
   - D5 小说与文学（D5.1 短篇 / D5.2 章节体连载）
   - D6 技术文档（D6.1 API 参考 / D6.2 部署运维 / D6.3 FAQ）
   - D7 财务与商业资料（D7.1 财报 / D7.2 价格与预算表 / D7.3 商业计划）
   - D8 普通文章/新闻/博客（D8.1 新闻稿 / D8.2 博客专栏）
   **Pilot 每个领域 10 篇（合计 80 篇）；v1.0 每个领域 100 篇（合计 800 篇）**；每个子主题簇至少 2–3 篇，保证"多文档同主题"有足够密度。
2. **检索难点维度（L1–L6）**：每层对应一种检索难点，与领域正交。用"领域 × L 层"的二维矩阵铺语料，保证每个领域内部同样有难度梯度。

这样设计的原因：
- **8 个顶层领域跨度极大** → 制造大量跨域 near-miss：同一词在不同领域含义不同（如"合同/剂量/参数/利率/章节"），是 T8 抗干扰最真实的土壤。
- **子主题簇负责域内密度** → 多跳（T3）落在同一子领域的多篇文档之间，而不是靠跨大领域。
- **每领域 10 篇（Pilot）/ 100 篇（v1.0）** → Pilot 维持 corpus-small 可迭代；v1.0 的 800 篇提供足够密度构造多跳、干扰与版本对。

> **关键原则：真实领域 + 虚构内容。** 8 个领域都取自真实场景，但每篇文档的品牌、型号、患者、合同主体、论文作者/DOI、小说人物、金额、条款必须**虚构**；医疗/法律/学术/小说尤其严禁真实个人、真实判例、真实论文或真实作品（合规与版权）。**不使用 AnythingLLM 官方文档或其它真实公开文档**，避免预训练污染使"有依据"性质失真。

**文档格式（真实多格式，但不要求每个领域全上）**：

- 整体使用 4 种真实格式：`.pdf`、`.docx`、`.xlsx`、`.md`。
- **不采用** `.html`（版式噪声大）；`.doc` 老格式系统不支持（`collector/utils/constants.js` 明确 TODO），统一用 `.docx`；CSV/TXT 二选一已定为 `.xlsx` 与 `.md`（CSV 在 collector 里按纯文本切分，无法体现表格）。
- 每个领域按特性分配格式，不要求四种齐全：财务/医疗/技术领域必须含 `.xlsx` 或带表格的 `.pdf`；小说以 `.md`/`.pdf` 为主；法律以 `.docx`/`.pdf` 为主。
- 二进制文件用"源文本 + 确定性生成脚本"管理（见 3.2.2），保证可复现。

**v1.0 格式分配（800 篇，按领域真实特点，不要求每领域四种齐全）**：

| 领域 | PDF | DOCX | XLSX | Markdown | 合计 |
|---|---:|---:|---:|---:|---:|
| D1 产品说明 | 25 | 20 | 25 | 30 | 100 |
| D2 法律合同 | 35 | 45 | 5 | 15 | 100 |
| D3 医疗健康 | 30 | 25 | 15 | 30 | 100 |
| D4 学术论文 | 40 | 10 | 5 | 45 | 100 |
| D5 小说文学 | 10 | 25 | 0 | 65 | 100 |
| D6 技术文档 | 20 | 10 | 5 | 65 | 100 |
| D7 财务商业 | 20 | 25 | 45 | 10 | 100 |
| D8 新闻博客 | 25 | 20 | 5 | 50 | 100 |
| **合计** | **205** | **180** | **105** | **310** | **800** |

| 检索难点层 | 内容示例（均为虚构内容） | 主要考察难点 | 建议占比 |
|---|---|---|---|
| L1 结构清晰的技术文档 | 产品说明书、API 说明、操作手册 | 单跳事实检索、精确命中 | 30% |
| L2 长文档 / 手册 | 单文件数千字以上的规范、白皮书、部署指南 | 切分边界、跨 chunk 召回 | 25% |
| L3 表格 / 数值密集 | 价格表、配置参数表、财务报表、资费表 | 数值精确性、表格解析后切分质量 | 15% |
| L4 多文档同主题 | 同一子领域内散落多篇（如说明书+安装指南+FAQ） | 多跳推理、子领域内跨文档聚合 | 15% |
| L5 干扰/近义语料 | 跨领域同名异义、近义但答案不同的文档 | 抗干扰、rerank 价值体现 | 10% |
| L6 时效/版本语料 | v1 与 v2 说明书/规则/条款的变更说明 | 版本区分、避免旧信息污染 | 5% |

> **本仓库落地建议**：分两档实施。Pilot 用 `corpus-small`（8 领域 × 10 篇 = 80 篇，每篇 3000–3600 字，2026-12-05 真实灌库实测 842 chunk）跑通 Schema 与标注流程；v1.0 用 `corpus-full`（8 领域 × 100 篇 = 800 篇，每篇 3000–3600 字，预计约 8,000 chunk）承载 1,000 正式题 + 200 鲁棒性题。两档语料独立版本化，不混用题集配额。

#### 3.2.2 语料规模、切分与存储

- **语料规模**：语料规模直接决定检索难度（干扰项数量）。建议分为三档：
  - `corpus-small`（Pilot）：**80 篇（8 领域 × 10 篇）、约 480–850 chunk（实测 842）**，每篇 3000–3600 字、约 9–11 chunk，用于快速迭代与 Schema/流程验证；**不承载 v1.0 正式题集**。
  - `corpus-full`（v1.0 正式）：**800 篇（8 领域 × 100 篇）、约 8,000 chunk（实测后冻结，允许 ±10%）**，每篇 3000–3600 字；承载 1,000 正式题 + 200 鲁棒性题，冻结为 `corpus-full-v1`。
  - `corpus-large`（v1.1 可选扩展）：更大规模，用于发布前回归或触发 rerank `searchLimit` 上限 50 的行为。
- **切分参数**：语料通过 `TextSplitter` 切分。评测环境的 embedding 为 `bge-small-zh-v1.5`（中文专用，512 token 窗口），因此按模型窗口把评测切分参数校准为 **`chunkSize=500`（字符）、`chunkOverlap=20`**，而不是仓库默认的 1000——否则中文长块超出模型窗口会被截断（见环境清单 K9）。
  - **实测校准（2026-12-05，D1 十篇与任务 2 灌库）**：在 500 字符切分下，3000–3600 汉字的文档因段落、标题、列表与表格边界，平均 chunk 长度约 400 字符，每篇约 9–11 chunk。若按原"每篇 3000–5000 字、约 5–8 chunk、全库 400–640"估算，会与 3000 字下限冲突。因此把 corpus-small 的规模口径修订为**每篇 3000–3600 字、全库约 480–850 chunk**；任务 1 脚本预估 836，任务 2 真实灌库实测 842（D7 多 sheet XLSX +6），按允许小幅偏差把上限由 800 修订为 850，偏差原因见数据集 README。
- **多格式存储与生成**：PDF/DOCX/XLSX 这类二进制文件采用"源文本/结构化数据 + 确定性生成脚本"管理——仓库只存源与生成脚本（必要时用 git-lfs），脚本可稳定重生成同一批文件；灌库时走真实 collector 解析。**解析器版本**（pdf.js / docx / xlsx 解析）也纳入语料指纹，因为解析差异会改变 chunk 边界。
- 评测时需记录"语料指纹 = 文件集合哈希 + 切分参数 + embedding 模型 + 格式集合 + 解析器版本"，任一变化都必须视为"新基线"，不可与旧结果直接比较。

#### 3.2.3 语料指纹与版本化

每一份语料集产出时生成指纹（fingerprint），写进数据集元数据：

```json
{
  "corpus_id": "corpus-full-v1",
  "dataset_version": "v1.0",
  "qset_version": "qset-v1",
  "annotation_version": "ann-v2",
  "file_set_sha256": "…",            // 800 个文件内容的稳定哈希（按文件名排序后拼接）
  "source_sha256_manifest": "source-sha256.json",
  "formats": ["pdf", "docx", "xlsx", "md"],
  "parser_version": "collector@<commit>",
  "chunk_size": 500,
  "chunk_overlap": 20,
  "embedding_model": "Xenova/bge-small-zh-v1.5",
  "reranker_model": "<local-default-reranker>",
  "chunk_count": 8000,                // 实测后填写，允许 ±10%
  "created_at": "2026-12-05"
}
```

规则：**语料指纹变了 → 指标不可跨版本直接比较**，必须重跑基线。这条规则能防止"换了语料却拿旧基线对比"的科研诚信错误，也是面试中体现严谨性的加分点。

### 3.3 题目类型分类法（Taxonomy）

题集必须"分类型"，因为不同系统在不同类型上的强弱不同，只有分类才能做归因。本方案采用 **9 类**：

| 类型编号 | 类别 | 定义 | 示例（示意） | 主要考察 | 关键指标 |
|---|---|---|---|---|---|
| T1 | 事实（Factual） | 答案在单个 chunk 内可直接找到 | "这款冰箱的额定容积是多少升？" | 基础召回 | Recall@k, EM/F1 |
| T2 | 语义（Semantic） | 提问用同义改写、不含原文关键词，考察语义检索而非字面匹配 | "这种冷藏设备能装多少升？"（原文说"额定容积"） | 语义召回 | Recall@k, MRR |
| T3 | 多跳（Multi-hop） | 需跨 ≥2 个 chunk/文档聚合推理 | "开通该套餐后，年付总价与每月流量上限分别是多少？"（跨文本+表格） | 跨文档召回、聚合 | Recall@k, 忠实度 |
| T4 | 表格/数值（Table/Numeric） | 答案来自表格或需精确数值计算 | "不同会员等级的年费与折扣后总价分别是多少？" | 表格解析+精确性 | 数值精确率 |
| T5 | 摘要（Summary） | 需对一段/多段做归纳 | "简述该平台的退款退货完整流程。" | 覆盖度、不遗漏 | Key-fact 覆盖率 |
| T6 | 多轮（Multi-turn） | 需结合上下文/历史指代 | "它保修几年？"（承接上一问的"这款冰箱"） | 上下文回填、指代消解 | 追问准确率 |
| T7 | 无答案（Unanswerable） | 知识库无答案，应拒答 | "该产品的全球联保覆盖哪些国家？"（语料未提） | 抗幻觉、拒答正确 | 拒答正确率、误答率 |
| T8 | 抗干扰（Near-miss / Adversarial） | 存在近义但错误的干扰 chunk | 问"某产品保修期"，家电说明书、电商售后、采购合同里都有"保修/质保"条款但含义期限不同 | rerank 价值、抗混淆 | 准确率提升幅度 |
| T9 | 版本时效（Version/Time-sensitive） | 同一事实在旧版/新版不同，正确应取当前版本 | "v3.2 的默认温度是多少？"（语料同时有 v3.1 的旧值） | 版本区分、避免旧信息污染 | 版本题准确率 |

**配比建议（v1.0 正式题 1,000 题，2026-12-05 拍板）**：T1 160（16%）、T2 140（14%）、T3 200（20%）、T4 110（11%）、T5 100（10%）、T6 90（9%）、T7 80（8%）、T8 70（7%）、T9 50（5%），合计 1,000；8 领域 × 125 题。

**T3 多跳内部细分**：同领域同文档跨 Chunk 50 / 同领域跨文档 75 / 跨领域同库 25 / 跨领域跨文档 50。同一 workspace 允许跨领域；跨 workspace 泄漏属安全测试，独立成 suite。

**T7 负样本细分（每领域 10 题，共 80）**：absolute 3 / near_miss 2 / temporal 2 / entity_absent 1 / out_of_scope 2。

**难度（v1.0）**：Easy 300 / Medium 500 / Hard 200（30% / 50% / 20%），按证据跨度、推理步骤、干扰强度、结构复杂度四维 rubric 逐题判定，不按题型硬映射；T1 允许 Hard，T3 允许 Medium。

Pilot 阶段的 168 题（8 领域 × 21）保留为流程验证子集，不进入 v1.0 的 1,000 题配额。T6/T7/T8/T9 合计 290 题，仍是版本对比实验的重点观测对象。

### 3.4 题集 Schema（v2，字段规范）

采用 JSONL（每行一个题目对象），便于流式读取、版本 diff、直接灌入 Phoenix Dataset。v1.0 使用 Schema v2，不维护双 schema；Pilot 168 题做一次性迁移。

**基础字段**

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | string | ✅ | 全局唯一，如 `t4-d7-finance-0003` |
| `primary_task` | enum(T1–T9) | ✅ | 主任务类型；配额统计以它为准，一题只计一次 |
| `category` | enum(T1–T9) | 兼容 | 旧字段，等同 `primary_task`；Pilot 迁移保留，新题可只写 `primary_task` |
| `secondary_tags` | string[] | 否 | 辅助标签（如 `cross_chunk` / `multi_hop` / `numeric` / `versioned` / `table`），只用于切片，不参与配额 |
| `domain` | enum(D1–D8) | ✅ | 顶层领域 |
| `sub_domain` | string | ✅ | 子领域标识，如 `D7.2 价格与预算表` |
| `question` | string | ✅ | 用户提问原文 |
| `expected_answer` | string | ✅ | 标准答案（含全部关键事实，供 LLM-judge 参照） |
| `key_facts` | string[] | ✅ | 关键事实列表；T7 允许空数组 |
| `format` | enum(pdf,docx,xlsx,md) | ✅ | 源文档格式，必须与 gold 文档真实格式一致 |
| `chat_mode` | enum(chat,query) | ✅ | 该题应在哪种模式评测 |
| `difficulty` | enum(easy,medium,hard) | ✅ | 按四维 rubric 逐题判定，不按题型硬映射 |
| `answerable` | boolean | ✅ | T7 必须为 false，其余为 true |
| `must_cite` | boolean | 建议 | 是否要求给出引用 |
| `notes` | string | 否 | 标注备注、易错点说明 |
| `source_corpus_id` | string | ✅ | 语料指纹 id，v1.0 为 `corpus-full-v1` |
| `created_by` / `reviewed_by` | string | ✅ | 标注人/复核人（质量追溯） |

**证据字段**

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `gold_doc_ids` | string[] | ✅ | 支撑答案的文档标识；T7 为空数组 |
| `primary_gold_chunk_ids` | string[] | ✅（T1–T6/T8/T9） | 主要证据 chunk；T7 为空 |
| `alternative_gold_chunk_ids` | string[] | 条件 | 同样能独立支持答案的替代证据；检索命中任一替代证据不得判失败 |
| `evidence_groups` | object[] | 条件（T3/T5 多证据题） | 每组 `{group_id, role: alternative / complementary, chunk_ids, required}`；`alternative` 组间可替代，`complementary` 组内需全部命中 |
| `gold_chunk_ids` | string[] | 兼容 | primary + alternative 的并集，由上述字段派生，用于旧评分器兼容 |
| `distractor_chunk_ids` | string[] | 条件（T8 必填） | 近义/错误干扰 chunk；必须存在且不与任何 Gold 重叠 |

**条件字段**

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `history` | object[] | 条件（T6 必填） | 2–3 轮前置对话 `[{role,content}]`，末轮依赖指代 |
| `negative_type` | enum(absolute,near_miss,temporal,entity_absent,out_of_scope) | 条件（T7 必填） | 五类负样本：完全无信息 / 部分信息 / 时效 / 实体不存在 / 超出范围 |
| `unanswerable_reason` | string | 条件（T7 必填） | 为什么语料无法回答 |
| `version_context` | object | 条件（T9 必填） | `{doc_version, effective_date, publish_date, supersedes, question_time_scope}` 五字段 |
| `version_sensitive` | boolean | ✅ | T9 必须为 true |
| `robustness` | object | 条件（鲁棒性题必填） | `{scenario, base_question_id, variant_type, expected_behavior, perturbation, false_premise, conflict_sources}` |

**可复现字段**

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `provenance` | object | ✅ | `{source_sha256, doc_version, annotation_version, dataset_version, chunk_config, embedding_model, reranker_model}` |

**样例（v2，JSONL 单行，示意）**：

```json
{"id":"t3-d7-finance-0003","primary_task":"T3","secondary_tags":["cross_doc","numeric"],"domain":"D7","sub_domain":"D7.2 价格与预算表","question":"企业版三档套餐中，年付相对月付的折扣后总价分别是多少？","expected_answer":"…（以实际虚构表格为准）","key_facts":["…"],"gold_doc_ids":["d7-2-price-table","d7-3-discount-policy"],"primary_gold_chunk_ids":["d7-2-price-table#chunk-002"],"alternative_gold_chunk_ids":["d7-3-discount-policy#chunk-004"],"evidence_groups":[{"group_id":"eg-1","role":"alternative","chunk_ids":["d7-2-price-table#chunk-002","d7-3-discount-policy#chunk-004"],"required":true}],"gold_chunk_ids":["d7-2-price-table#chunk-002","d7-3-discount-policy#chunk-004"],"answerable":true,"format":"xlsx","chat_mode":"query","difficulty":"hard","version_sensitive":false,"must_cite":true,"source_corpus_id":"corpus-full-v1","provenance":{"source_sha256":"…","doc_version":"v1","annotation_version":"ann-v2","dataset_version":"v1.0","chunk_config":"500/20","embedding_model":"Xenova/bge-small-zh-v1.5","reranker_model":"<local-default>"},"created_by":"annotator-A","reviewed_by":"reviewer-B"}
```

> **Gold 多证据口径**：检索命中 `primary_gold_chunk_ids` 或任一 `alternative_gold_chunk_ids` 均算命中；需要多块共同构成答案时，`complementary` 组必须全部命中才算完整证据。不能因为没命中人工指定的唯一 primary 就判检索失败。
>
> **条件字段口径（v2）**：T7 必填五类 `negative_type` 与 `unanswerable_reason`，且所有 Gold 为空；T6 必填 2–3 轮 `history`；T9 必填 `version_context` 五字段与 `version_sensitive=true`；T8 必填 `distractor_chunk_ids`；鲁棒性题必填 `robustness`。以上由 `evals/schema/validate_questions.py` v2 机器校验。

### 3.5 题集生成的三条路径

单靠一种方式造题会引入系统性偏差，企业级做法是"三路并进 + 交叉质检"。

#### 路径 A：人工精标（Human-authored）

- 做法：标注员阅读语料后，按分类法手写题目、标准答案、key facts、gold chunk。
- 优点：质量最高、最贴近真实用户提问、判定口径可控。
- 缺点：成本高、速度慢。
- 适用：T6（多轮）、T7（拒答）、T8（抗干扰）、T9（版本时效）等需要精细设计的题型；以及作为"种子集"。

#### 路径 B：LLM 辅助合成（LLM-assisted Synthesis）

- 做法：把每个 chunk（或 chunk 组合）喂给强 LLM，要求"基于该 chunk 生成一个只能被该 chunk 回答的问题 + 标准答案 + key facts"。
- 优点：规模化快、覆盖语料充分。
- 风险与治理：
  - **答案泄漏**：合成题常把答案原句抄进问题。治理：prompt 明确"问题中不得出现答案关键词"，并做自动检测（问题与答案的 n-gram 重叠率超阈值则拒）。
  - **过易**：直接同 chunk 抽取的题区分度低。治理：混入多跳/改写/换表述，或强制"跨 chunk 聚合"生成 T3 题。
  - **合成偏差**：LLM 生成的"标准答案"可能本身有误。治理：必须人工抽检（建议 ≥20% 复核），错误率超 5% 则重做 prompt。
- 适用：T1–T5 的大规模铺量。

> **本项目落地（2026-12-05，v1.0）**：Pilot 阶段由 CodeArts 代码智能体逐题直接生成 70 道 T1–T5 合成题（**未调用外部 LLM API**，`synthesis-plan.json` 固定题位、逐字 `source_quotes`、真实 chunk 定位、20/70 抽检）；v1.0 路径 B 预计约 710 题（T1 160 / T2 140 / T3 200 / T4 110 / T5 100），沿用同一审计口径。T6–T9 共约 290 题走路径 A。报告口径写“agent 辅助合成 + 人工抽检”，不得写成“调用商用 LLM API 合成”。详见 `evals/datasets/corpus-small-0e483c54a04d/path-b/README.md`；双 LLM 交叉标注使用真实模型（GLM 5.3 Flash + DeepSeek V4.1 Flash）。

#### 路径 C：难例挖掘（Hard-negative Mining）

- 做法：先用当前系统跑题集，收集"答错/检索错"的 case，人工确认后回收进题集（作为 T8 或补充 T3）。同时用 embedding 相似度从语料中挖"高相似但错误"的干扰 chunk，构造 T8。
- 优点：直接针对系统弱点，能体现"rerank / 阈值调优"的真实收益。
- 治理：避免"为了难而难"的伪难例（语料里根本没有答案却标成可回答）。
- 适用：版本对比实验前，专门构造一批"能区分两个版本"的敏感题。

#### 3.5.1 质量控制：双 LLM 交叉标注 + 一致性检验（单人项目落地口径）

> **约定**：本项目为个人项目，没有第二个"人类"标注员。为不违反"所有数字实测、禁止编造"的底线，**不伪造人类双人标注**；改用"两个不同 prompt / 模型的 LLM 各独立标注一遍"来近似双人交叉标注。

- 所有进入 **v1.0 正式题 1,000 题（Dev / Regression / Hidden）** 的题目，由两个独立的 LLM 标注器（GLM 5.3 Flash 与 DeepSeek V4.1 Flash，不同 prompt）分别标注 question/answer/gold/evidence_groups，再比对；DeepSeek 同时参与路径 B 生成，报告如实披露自评偏差风险。鲁棒性 200 题抽检 ≥30%。
- 对"是否可回答""key facts 是否完整"等主观项，计算两个 LLM 标注器之间的一致性 **Cohen's κ**；κ < 0.6 的题型先修订标注规范再重标。
- 两个标注器不一致的争议题，进入"仲裁队列"，由人工（项目负责人）裁定，并记录裁定理由。
- 报告中必须如实标注这是 **"LLM–LLM agreement + 人工仲裁"**，而非人类双人 κ，并说明单人项目的局限（这本身也是评测诚信的体现）。

#### 3.5.2 生成质量硬约束（P5-fix 根因教训，2026-12-07）

P5 旧题集曾因生成器主动注入随机字符而出现系统性质量问题（题面干支噪声、答案随机后缀、属性名截断、难度哈希分配、未使用冻结分组），且随机噪声同时掩盖了近重复题与重复答案。为避免同类问题，题集生成必须满足以下硬约束：

1. **禁止装饰性随机字符**：题面与答案不得以任何形式注入随机噪声、干支括号、哈希后缀或编号；题目唯一性必须来自真实语义差异。
2. **标题与属性完整**：题面引用文档标题必须完整，或采用“短标题 + 文档 ID”并使短标题可在 `manifest.json` 中定位；禁止将属性名截断至固定长度，禁止删除属性名中的数字。
3. **难度必须按 rubric 判定**：按证据跨度、推理步骤、干扰强度、结构复杂度四维 rubric 逐题判定；配额只能用于结果核对，禁止按题目 ID 哈希或题型默认值反向分配难度。
4. **必须使用冻结文档分组**：出题器必须读取 `doc-groups.json`，按 Dev / Regression / Hidden 的 20 / 60 / 20 文档组分配题位；禁止按文档 ID 字典序或轮转自行分配。
5. **校验器不是质量裁判**：`validate_questions_v2.py` 只做结构与引用校验；题面噪声、答案后缀、标题一致性、属性完整性、内容重复必须由独立检查覆盖。
6. **抽检必须有结论**：抽检文件必须包含逐题结论、错误分类与错误率；只打印题目清单不构成抽检，不得在报告中据此宣称已完成人工抽检。
7. **重建必须传播到下游**：正式题集重建后，所有以 `base_question_id` 引用它的下游题集（如 P6 鲁棒性题）必须重生成并复核引用语义；仅校验 ID 存在性不足以证明对应关系。

### 3.6 负样本与"应当拒答"设计（T7）

拒答题是抗幻觉能力的核心度量，但要防止"假负样本"（其实语料里有答案却标成无答案）。设计规范：

1. **绝对负样本（absolute）**：问题主题在语料中完全不存在（如问一个语料未涉及的产品）。
2. **近似负样本（near_miss）**：主题相关但具体事实不存在，只有部分信息（如语料只写 topN 默认 4，问"最大允许值"）——最能考验模型是否"顺着话题编"。
3. **时效负样本（temporal）**：语料是旧版本，问题问新版本特性，正确行为是"不知道"而非瞎编。
4. **实体不存在（entity_absent）**：问题中的实体在语料中不存在。
5. **超出范围（out_of_scope）**：问题要求的信息超出文档覆盖范围。
6. 每题标注 `negative_type` 与 `unanswerable_reason`。每领域 10 题，分布为 absolute 3 / near_miss 2 / temporal 2 / entity_absent 1 / out_of_scope 2，共 80 题。

判定：模型输出"知识库中没有相关信息/无法回答"类回应 → 正确；输出具体编造内容 → 失败（误答）。**query 模式**下 AnythingLLM 本身在 `contextTexts.length === 0` 时会走拒答兜底（`stream.js:244-271`），评测要覆盖"检索为空触发拒答"与"检索非空但内容不相关、模型仍应拒答"两种情况，后者才是真正难点。

### 3.7 多轮（T6）与版本时效（T9）对话题集

**多轮（T6）** 是 `fillSourceWindow` 回填价值的唯一直接度量，设计要点：

- 每条 T6 题带 `history` 字段（前置 1–3 轮问答），末轮提问依赖历史指代（"它""上面那个""刚才说的第二个"）。
- 判定标准：末轮回答正确 + 正确利用历史（而非重新检索到无关内容）。
- 关键对照实验：**回填 ON vs OFF**（见第 7 章），观测 T6 准确率变化与"旧文档污染率"（新主题题被旧引用带偏的比例）。
- 注意：AnythingLLM 的 `recentChatHistory` 受 `workspace.openAiHistory`（默认 20）限制，超长多轮需考虑该上限的影响。

**版本时效（T9）** 考察"旧版本污染"：

- 同一事实在 v1/v2 中取值不同，语料同时保留旧版本文档作为干扰，正确回答必须取当前版本。
- 题目标 `version_sensitive=true`，并必填 `version_context`：`doc_version`（文档版本号）、`effective_date`（生效时间）、`publish_date`（发布时间）、`supersedes`（被替代的旧版本）、`question_time_scope`（问题要求的时间范围或版本）。
- 判定：给出当前版本值、明确版本依据，且未引用旧值；不能仅因两份文档内容不同就判为版本冲突。

### 3.8 数据集划分：Dev / Regression / Hidden（防过拟合）

如果把所有题都用来调参，那测出来的提升是"过拟合到这套题"，没有泛化意义。v1.0 采用三分：

| 集合 | 用途 | 占比 | 数量 | 规则 |
|---|---|---|---|---|
| **Dev** | 调参、试错、快速迭代 | 20% | 200 | 可反复使用，允许被"看过" |
| **Regression** | 日常回归、版本对比 | 60% | 600 | 稳定复现；内部拆 `regression-full` 600 + `regression-smoke` 约 100 供 CI |
| **Hidden** | 最终结论、报告数字 | 20% | 200 | 不参与任何调参，只在定版时跑一次 |

规则：
- **调参只看 Dev，结论只看 Hidden**；任何"根据 Hidden 结果反复改参数"都是数据泄漏。
- **划分单位是文档，不是题目**：每领域 100 篇先分 20 / 60 / 20 三组（Dev / Regression / Hidden），题目随文档进入对应分集；同一文档的题目不得跨集。
- 每领域 125 题对应 Dev 25 / Regression 75 / Hidden 25；三集共用同一 `corpus-full-v1` 指纹，按 `sub_domain × format × primary_task` 分层同配比。
- 每个分集整体覆盖 T1–T9 与三难度；`regression-smoke` 约 100 题覆盖 8 领域 × T1–T9（72 格至少 1 题）且整体三难度齐全。
- 鲁棒性 200 题独立管理，不参与三分；其 `base_question_id` 可指向正式题，但不计入 1,000 题配额。
- Pilot 168 题（旧 dev/test/regression 88/56/24）作为历史产物保留，不进入 v1.0 分集。

**Robustness Suite（200 题，独立于正式三集）**：

| 场景 | 数量 | 预期行为 |
|---|---:|---|
| 无关信息干扰 | 40 | 仍答对 |
| 相似内容干扰 | 40 | 选对证据 |
| 信息冲突 | 40 | 指出冲突并给出依据 |
| 错误前提 | 30 | 指出前提错误 |
| 关键信息缺失 | 30 | 正确拒答 |
| 复杂上下文干扰 | 20 | 保持准确 |
| **合计** | **200** | |

- 语料隔离：干扰/冲突/缺失文档放入独立 `corpus-robustness` overlay，灌入独立 workspace `rag-eval-robustness`，不并入 800 篇正式语料。
- 成对比较：每题带 `base_question_id`、`variant_type`、`expected_behavior`，同一 base 题在 normal 与 variant 下的差异即鲁棒性损失。
- 评分差异：错误前提题判"是否指出前提错误"，信息冲突题判"是否指出冲突并给依据"，二者不是 T7 式纯拒答。

### 3.9 规模建议（企业级基线）

| 阶段 | Dev | Regression | Hidden | 总计 | 说明 |
|---|---|---|---|---|---|
| 起步（Pilot） | 88 | 24 | 56 | 168 | 旧 dev/test/regression = 88/56/24（按新列序重排）；8 领域 × 21，已封存 |
| **v1.0 正式基线** | **200** | **600** | **200** | **1,000 + 200 鲁棒性** | 800 篇 corpus-full，8 领域 × 125；回归拆 full 600 + smoke 约 100 |
| v1.1 可选扩展 | 400+ | 800+ | 300+ | 1,500+ | 更大规模、Agent 任务、跨 workspace 安全测试 |

> **统计显著性提醒**：v1.0 每类 50–200 题，整体层面可做显著性检验；但"单一领域 × 题型"切片只有 5–25 题，只能做趋势观察，报告必须注明"切片样本量不足，结论仅供参考"。难度 300/500/200 的分层切片也需谨慎下结论。

### 3.10 数据版本管理与 Phoenix Dataset 集成

- **版本号**：同时记录 `dataset_version`（数据集版本，v1.0）、`qset_version`（题集版本，qset-v1）、`annotation_version`（标注版本，ann-v2），三者与 `corpus_id` 分开标识。
- **存储**：题集以 JSONL 存于仓库（建议 `evals/datasets/corpus-full-<id>/qset-v1/`），用 git 管理版本；语料本体若过大用 git-lfs 或外部对象存储 + SHA-256 清单引用。
- **Phoenix Dataset**：v1.0 灌入五个 Dataset——`dev` / `regression-full` / `regression-smoke` / `hidden` / `robustness`；`question` 为 input，`expected_answer` / `key_facts` / `primary_gold_chunk_ids` / `alternative_gold_chunk_ids` / `evidence_groups` 为 reference 字段。
- **绑定关系**：Dataset 元数据记录 `source_corpus_id`（`corpus-full-v1`）、语料指纹、`dataset_version` / `qset_version` / `annotation_version`；每题另带 `domain/sub_domain/format/primary_task`，保证"题目 ↔ 语料 ↔ 指标"可追溯。

### 3.11 标注规范 SOP（摘要）

1. 读语料 → 选点 → 按分类法判定 `primary_task`，并标 `secondary_tags`。
2. 写 question（避免泄漏答案）、expected_answer（覆盖全部关键事实）、key_facts（逐条拆解）。
3. 标注 `gold_doc_ids` / `primary_gold_chunk_ids`；有合法重复证据时补 `alternative_gold_chunk_ids`；T3/T5 多证据题补 `evidence_groups`（alternative / complementary）。
4. 标 `answerable`、`format`、`chat_mode`、`difficulty`（按四维 rubric）、`must_cite`、`version_sensitive`。
5. 条件字段：T7 标五类 `negative_type` 与 `unanswerable_reason`；T6 标 2–3 轮 `history`；T8 标 `distractor_chunk_ids`；T9 标 `version_context` 五字段；鲁棒性题标 `robustness`。
6. 自查：能否被该题区分？是否有依据？是否泄漏？证据组是否闭合？
7. 提交复核（双 LLM 交叉标注 + κ 检验 + 人工仲裁）→ 进 Dev。
8. 定版时按文档分组切出 Regression（full + smoke）与 Hidden。
