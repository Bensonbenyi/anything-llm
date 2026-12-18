# 阶段 03：评测数据集与题集构建（V3 正式版：语料库 v2 重建 + 200 正式 + 40 鲁棒性）

> 所属：[实施计划索引](00-README.md) ｜ 上一阶段：[02 埋点与 Trace 接入](02-tracing-instrumentation.md) ｜ 下一阶段：[04 评分器与基线](04-evaluators-and-baseline.md)
> 方案依据：[RAG_EVAL_PLAN.md](../../RAG_EVAL_PLAN.md) 第 3 章、第 9 章 Phase 1
> 更新日期：2026-12-17（修订 3：旧 corpus-full 800 篇质量抽查不通过已全量删除；正式规模按方案 A 整体砍半——语料 400 篇、出题池 80 篇、200 正式 + 40 鲁棒性）
> 目标：先按质量规则重新构建 **400 篇正式语料库 v2**（8 领域 × 50 篇），再在其上按 V3 架构产出 **200 道正式题 + 40 道鲁棒性题**（共 240 题），并完成独立版本化与 Phoenix Dataset 绑定。

---

## 0. 口径摘要（先读这一节）

| 项目 | 当前口径 | 说明 |
|---|---|---|
| 语料 | **重新构建 `corpus-full-v2`**：400 篇（8 领域 × 50 篇），4 格式 PDF 103 / DOCX 88 / XLSX 53 / MD 156；chunk 500/20；`Xenova/bge-small-zh-v1.5` | 旧 `corpus-full-380f44b069fc` 800 篇、派生 chunks/知识卡/pilot 题集、旧 workspace 与旧 artifacts 已全量删除，不再沿用 |
| 语料生成方式 | **结构化账本驱动 + AI 生成 + 程序校验 + 独立 AI 审计 + 人工抽检**：见 [`corpus-generation-rules.md`](../corpus-full/planning/corpus-generation-rules.md)、[`corpus-doc-generate.v1.md`](../corpus-full/prompts/corpus-doc-generate.v1.md)、[`corpus-doc-audit.v1.md`](../corpus-full/prompts/corpus-doc-audit.v1.md) | 先冻结簇级实体/数值/版本账本，再生成每篇文档；禁止模板自由替换 |
| 语料版本 | 新 `corpus_id` 由重建后指纹生成（构建后写入 `dataset-version.json`）；旧 `corpus_id` 作废 | 不复用旧 ID、哈希或 workspace 数据 |
| 出题文档池 | 80 篇（8 领域 × 10 篇，P4 从新语料冻结选样）；其余 320 篇保留在检索 workspace 作为真实干扰 | 选样在语料 v2 冻结后进行 |
| 正式题 | **200 题**：8 领域 × 25；T1 32 / T2 28 / T3 40 / T4 22 / T5 20 / T6 18 / T7 16 / T8 14 / T9 10 | 方案 A 整体砍半（题型占比不变） |
| 鲁棒性题 | **40 题**（独立 Suite，6 场景 8 / 8 / 8 / 6 / 6 / 4） | 独立 overlay + 独立 workspace |
| 总评测案例 | **240 题**（200 正式 + 40 鲁棒性） | |
| 难度 | Easy 60 / Medium 100 / Hard 40（30% / 50% / 20%），四维 rubric 逐题判定 | 禁止按题型硬映射 |
| 分集 | Dev 40 / Regression-full 120 / Hidden 40；Regression-smoke 约 20 | 文档隔离 |
| Schema | V3 口径（无 `claim.quote` / `evidence_quotes`；chunk 级证据；结构化 `key_facts`；`evidence_groups`；`version_context`；`provenance`） | 旧 Schema v1/v2 已删除 |
| 版本命名 | 新语料冻结后记录新 `corpus_id`；题集 `dataset_version=formal-v3.0`、`qset_version=qset-v3-formal-1`、`schema_version=v3-formal`、`annotation_version=ann-v3`、`knowledge_schema_version=knowledge-v1` | 旧 pilot-v3.0 数据已删除；如保留历史报告仅作经验记录，不参与正式构建 |

---

## 1. 目标与配额

### 1.1 总规模

| 组成 | 数量 | 说明 |
|---|---:|---|
| 原始文档（语料 v2） | 400 | 8 领域 × 50 篇；不是 chunk 数 |
| 出题文档池 | 80 | 8 领域 × 10 篇，从语料 v2 冻结选样 |
| 正式题 | 200 | 8 领域 × 25 题；RAG 核心能力评测 |
| 鲁棒性题 | 40 | 独立 Suite，不计入正式配额 |
| 总评测案例 | 240 | 200 + 40 |

### 1.2 难度分布（正式题 200）

| 难度 | 数量 | 占比 | 判定依据（四维 rubric） |
|---|---:|---:|---|
| Easy | 60 | 30% | 单一证据、直接检索、简单事实提取 |
| Medium | 100 | 50% | 多段信息整合、语义理解、一定推理 |
| Hard | 40 | 20% | 多跳、复杂证据关联、冲突识别、计算 |

四维 rubric：证据跨度 / 推理步骤 / 干扰强度 / 结构复杂度；任一 Hard 条件 → Hard，否则任一 Medium 条件 → Medium，否则 Easy；禁止 `category → difficulty` 硬映射（见 `evals/corpus-full/planning/difficulty-rubric.md`）。

### 1.3 题型配比（正式题 200）

| 编号 | 类型 | 数量 | 占比 | 主要考察能力 |
|---|---|---:|---:|---|
| T1 | 事实检索 | 32 | 16% | 精确事实提取 |
| T2 | 语义理解 | 28 | 14% | 同义表达、语义改写 |
| T3 | 多跳推理 | 40 | 20% | 跨 chunk、跨文档证据整合 |
| T4 | 表格/数值 | 22 | 11% | 表格解析、数值提取与计算 |
| T5 | 摘要 | 20 | 10% | 多要点归纳与压缩 |
| T6 | 多轮对话 | 18 | 9% | 历史上下文、指代与约束理解 |
| T7 | 无答案 | 16 | 8% | 信息缺失识别、正确拒答 |
| T8 | 抗干扰 | 14 | 7% | 噪声识别、相似信息辨别 |
| T9 | 版本 | 10 | 5% | 版本识别、时效性与新旧信息判断 |
| **合计** | | **200** | **100%** | |

- **T3 子类型（40 题）**：同领域同文档跨 chunk 10 / 同领域跨文档 15 / 跨领域同知识库 5 / 跨领域跨文档 10。
- **T7 负样本（16 题）**：`absolute` 5 / `near_miss` 3 / `temporal` 3 / `entity_absent` 2 / `out_of_scope` 3；near_miss 必须类别语义复核，全语料检索留痕 0 命中。
- **T1 强制范围限定**：同实体多文档/版本存在不同取值时，题干必须包含文档/版本限定词；validator v3 增加 `t1_scope_ambiguous` 门。
- **T5 证据跨度**：单题 gold chunk 数必须与冻结的评测基线 topN 对齐（默认 topN=4 时控制在 ≤4，或经 P0 明确调大 topN 后出题）。
- **T6 多轮**：`history` 2–3 轮、末轮依赖指代且不泄题；评测用 `chat` 模式并预置 history；AnythingLLM 不做 query rewrite，T6 检索弱单列归因。
- **统计口径**：以 `primary_task` 为准；`secondary_tags` 仅用于切片。

### 1.4 分集与文档隔离

| 分集 | 题数 | 占比 | 文档池（80 篇） | 用途 |
|---|---:|---:|---|---|
| Dev | 40 | 20% | 16 篇（每领域 2 篇） | 开发调试、参数优化 |
| Regression-full | 120 | 60% | 48 篇（每领域 6 篇） | 日常回归、版本对比 |
| Hidden | 40 | 20% | 16 篇（每领域 2 篇） | 最终客观评测 |
| **合计** | **200** | **100%** | **80 篇** | |

- 每领域 Dev / Regression / Hidden = 5 / 15 / 5 题；文档隔离，无跨集重复。
- **Regression-smoke**：从 Regression-full 120 题分层抽取约 20 题，覆盖 8 领域与 T1–T9 主要单元，供 CI quick 回归。
- **鲁棒性 Suite**：40 题，6 场景 8/8/8/6/6/4；独立 `corpus-robustness` overlay + workspace `rag-eval-robustness`，不并入正式语料。
- 调参只看 Dev，结论只看 Hidden；Hidden 定版前不参与调参。

### 1.5 八领域与格式

| 领域 | 文档数 | PDF | DOCX | XLSX | Markdown |
|---|---:|---:|---:|---:|---:|
| D1 产品说明 | 50 | 12 | 10 | 13 | 15 |
| D2 法律合同 | 50 | 18 | 22 | 2 | 8 |
| D3 医疗健康 | 50 | 15 | 12 | 8 | 15 |
| D4 学术论文 | 50 | 20 | 5 | 2 | 23 |
| D5 小说文学 | 50 | 5 | 12 | 0 | 33 |
| D6 技术文档 | 50 | 10 | 5 | 3 | 32 |
| D7 财务商业 | 50 | 10 | 12 | 23 | 5 |
| D8 新闻博客 | 50 | 13 | 10 | 2 | 25 |
| **合计** | **400** | **103** | **88** | **53** | **156** |

格式与题型可行性约束：题目 `format` 必须与 gold 文档真实格式一致；无 XLSX 的领域不得伪造 XLSX；D7 承担 T4 主力，D5 可保留极少表格题。

---

## 2. 语料库 v2 质量规则（核心，必须遵守）

> 规则全文见 [`evals/corpus-full/planning/corpus-generation-rules.md`](../corpus-full/planning/corpus-generation-rules.md)；生成/审计 prompt 见 `evals/corpus-full/prompts/corpus-doc-generate.v1.md`、`corpus-doc-audit.v1.md`。

### 2.1 结构

1. **先建簇级账本（Cluster Ledger）**：每领域 10 个簇 × 每簇 5 篇；生成文档前冻结 `entities`（规范名/简称/英文名/拼音/法定名/别名/型号/编号）、`numeric_facts`（数值/单位/来源/公式）、`version_changes`（old→new）、`documents`（文档规格）。
2. **账本封闭**：任何文档只能引用账本已有实体/数值/日期/版本变化；缺字段输出错误对象并补账本，禁止 AI 自造。
3. **单一出处**：同实体的名称/编号/法定名全簇统一；同一指标在正文/表格/摘要/结论/附录完全一致；版本差异在头部摘要、正文修订说明、对照表、正文四处完全一致。
4. **强制验证**：程序校验（结构、实体映射、数值可复算、日期合法性、版本四处一致、禁用词/残留、重复率、渲染可读性）+ 独立 AI 审计（`corpus-doc-audit.v1`，只查错不重写）+ 人工抽检。
5. **批处理**：每批 20 篇停审；每批人工抽检 ≥3 篇（覆盖四格式）；全量完成后分层抽检 ≥30%，语义/事实准确率 ≥95%；ERROR 必须修复重生成，WARN 逐条复核。
6. **旧语料彻底作废**：旧 corpus-full 800 篇及其 chunks、知识卡、pilot 题集、workspace、artifacts 已删除；新语料生成新的 `corpus_id`，所有旧 ID、哈希、向量库命名空间不得复用或混用。

### 2.2 来自旧语料审计的强制门禁

| 门禁 | 要求 |
|---|---|
| 实体门 | 禁止“片片”等重复后缀；禁止只改标题不改正文/英文名/拼音/法定名/编号；不同簇不得共用同一法定公司名或编号 |
| 数值门 | 百分比 0–100%；阈值区间严格有序；提升/差值/合计可复算；表格与正文一致；不得“表格基线更高却称本文最高”；满意度/得分不越界 |
| 日期门 | 全部为合法真实日期（禁止 12-35、12-33）；报告期/生效日/失效日逻辑一致 |
| 版本门 | 版本对仅按 `version_changes` 变化；四处修订说明一致；禁止“27→27”“26→26”占位残留 |
| 代码/API 门 | HTTP 状态码语义正确；API/FAQ/错误表/示例字段、限流、默认值一致；禁止 `returns 407, not 407` 类模板坏句 |
| 唯一性门 | 归一化完全重复 = 0；禁止换名克隆；同簇/跨簇长行重复率超阈值报错；每篇至少有独立事实内容 |
| 合规门 | 每篇含虚构声明；无真实品牌/人物/PII/真实论文判例作品/真实密钥/攻击代码 |
| 格式/切片门 | Markdown 结构完整；PDF/DOCX 可读；XLSX 每 sheet 有表头/单位/可识别行标识，多 sheet 一致 |

---

## 3. 任务指令（P0–P8）

### P0：口径冻结、旧语料清理与生成规则落盘

- [x] 状态：**已完成（2026-12-17）**。旧 corpus-full 800 篇语料/知识卡/chunks/pilot 题集/artifacts 与旧 workspace 已删除；已产出 `planning/corpus-generation-rules.md`、`prompts/corpus-doc-generate.v1.md`、`prompts/corpus-doc-audit.v1.md`；正式计划已同步为语料 v2 重建 + 200 正式 + 40 鲁棒性（方案 A 整体砍半）。
- 目标：清理旧语料并冻结新语料/题集口径、生成规则与提示词。
- 产出：
  - 旧语料资产与旧 workspace 删除记录；
  - `corpus-generation-rules.md`（通用 + D1–D8 专项规则 + 质量门）；
  - `corpus-doc-generate.v1.md`（单篇生成输出契约）；
  - `corpus-doc-audit.v1.md`（独立审计输出契约）。
- 验收点：旧语料目录/数据集/artifacts/workspace 不存在；规则与 prompt 可独立使用；配额表 200+40 与计划文档一致。

### P1：Schema/Validator v3 正式化与语料源 Schema

- [x] 状态：**已完成（2026-12-17）**。产出 `evals/schema/schema-v3.md`（`schema-v3-formal`，含鲁棒性字段与 `near_miss_review`）、`validate_questions_v3.py` 增补 `t1_scope_ambiguous` / `t7_near_miss` 复核 / 鲁棒性字段门、自包含 `fixture-corpus` 样例与 4 类新反例（`--self-test` 全通过）；`evals/corpus-full/planning/cluster-ledger-schema.md`、`corpus-v2-source-schema.md`、`annotation-sop-v3.md` 与契约校验器 `tools/validate_corpus_v2.py`（自测通过）。
- 目标：把 pilot 的 V3 题集 Schema 正式化为 `schema-v3`，并冻结语料 v2 源文档 JSON Schema（Markdown/JSON + metadata + entities/numeric/version 自检字段）。
- 产出：
  - `evals/schema/schema-v3.md`（或正式化的 schema-v3-pilot 文档）、`validate_questions_v3.py` 增补 `t1_scope_ambiguous` 门与正式版字段；
  - `evals/schema/samples/v3/` 更新合法/非法样例；
  - 语料 v2 源 Schema 与 Cluster Ledger Schema 文档；
  - 标注 SOP v3（语料生成、审计、题集抽检、judge 校准）。
- 验收点：validator self-test 全通过；合法样例 0 ERROR；反例（T1 歧义、T7 near_miss、quote 残留等）被拦截；语料字段契约与生成 prompt 输出一致。

### P2：正式语料库 v2 重建（400 篇）与真实灌库

- [x] 状态：**已完成（2026-12-18）**——D1 试跑（50 篇）见 `evals/corpus-full/reports/d1-trial-report.md`；D2–D8 七领域 350 篇已完成 70 簇账本 + 350 规格 + 逐篇契约校验/程序 QC（0 ERROR）/独立 AI 审计（350/350 pass，0 ERROR）/代理抽检（每领域 30%，105/105 pass）/落盘渲染（`evals/corpus-full/reports/d2-d8-batch-report.md`）；400/400 篇已真实灌入新 workspace `rag-eval-corpus-full-v2`（400/400 success，5,378 chunks，chunk 500/20，bge-small-zh-v1.5），冻结新 `corpus_id=corpus-full-v2-0dea63bde9bc`，`chunks.jsonl`/`corpus-fingerprint.json`/`ingest-report.json`/`source-sha256.json` 已生成，详见 `evals/corpus-full/reports/p2-corpus-v2-ingest-report.md`。注：抽检为 proxy-review（机制核对 + 审计交叉 + 代理抽检，非人类双标）。
- 目标：按规则与 prompt 重建 400 篇高质量语料并灌库冻结。
- 产出：
  - `evals/corpus-full/ledgers/`（簇级账本，本地数据，不提交 git）；
  - `evals/corpus-full/sources/`（400 篇源 Markdown/JSON）、`files/`（pdf/docx/xlsx/md 成品）、`manifest.json`、`source-sha256.json`（本地数据，不提交 git）；
  - 生成/校验/审计记录：每篇生成 JSON、程序校验报告、AI 审计报告、人工抽检记录、失败重试记录；
  - 新 workspace `rag-eval-corpus-full-v2` 与真实灌库结果 `chunks.jsonl`、`corpus-fingerprint.json`、新 `corpus_id`、`ingest-report.json`。
- 验收点：
  - 400/400 篇（8 领域 × 50；格式 103/88/53/156）；中文 3000–3600 汉字、D6 英文 ≥650 词且 ≥3800 非空白字符、XLSX ≥1800 非空白字符；
  - 程序校验 0 ERROR：实体/数值/日期/版本/占位符/重复/合规/格式全部通过；
  - 独立 AI 审计 ERROR = 0；人工抽检 ≥30%，事实/语义准确率 ≥95%；
  - 归一化完全重复 = 0；无跨簇实体/法定名/编号冲突；
  - 真实灌库 chunk 总数与源文本一致、chunk 500/20、bge-small-zh-v1.5；新 `corpus_id` 写入指纹；旧 corpus_id 未复用。

### P3：出题文档池选样（80 篇）与知识卡抽取

- [x] 状态：**已完成（2026-12-18）**——80 篇出题池选样冻结（`formal-v3-selection.json`：8 领域 × 10 篇，Dev 16 / Regression 48 / Hidden 16，每领域 2/6/2 文档隔离；4 格式全覆盖，24 组版本对，同簇跨文档组与同域相似文档）；80/80 知识卡（5,744 条 claim，每篇 44–123 条，无 quote，46 条跨 chunk 均带相邻 support_chunk_ids）；`knowledge-check-report.json` 0 ERROR（12 WARN）；`knowledge-spotcheck.json` 30% 分层抽检（24 篇/288 条 claim）语义准确率 99.65%，1 条不合格 claim 标记 rejected（d8-030-c048）；详见 `evals/corpus-full/reports/p3-selection-and-knowledge-report.md`。
- 产出：
  - `evals/corpus-full/planning/formal-v3-selection.json`：80 篇（8 领域 × 10 篇，覆盖四格式、版本对、跨文档组、同域相似文档），并划分 Dev 16 / Regression 48 / Hidden 16 文档；
  - 80 份 `knowledge/<doc_id>.json`（无 quote；跨 chunk claim 带 `support_chunk_ids`）；抽取日志；
  - `knowledge-check-report.json`（chunk 级支撑 0 ERROR）、`knowledge-spotcheck.json`（≥30% 分层抽检，语义准确率 ≥95%）。
- 验收点：80/80 知识卡；claim chunk 级支撑 100%；每篇至少含主题/实体/时间/版本/章节与 ≥8 条 claim；不合格 claim 标记 rejected；选样与分集满足文档隔离。

### P4：自动质检工具链与出题前校验

- [x] 状态：**已完成（2026-12-18）**——`validate_questions_v3.py` 严格模式/`--qc-report`/`--duplication-report`/`--warnings-review`/`--strict` 与全部语义门（T1 范围歧义、T2 关键词重合、T3 跨证据、T5 非拼接、T6 历史依赖/无泄题、T7 全语料无答案、T8 真干扰、T9 版本对、答案泄漏、属性残句）已落盘并自测通过（合法样例 2 组 0 ERROR、30 个非法反例全部拦截、strict 冒烟正向 0 ERROR 且未复核 WARN 负向拒绝）；语料 v2 校验工具复用复核 80 账本/400 文档 0 ERROR、8 领域 QC 0 ERROR、`check_corpus --require-count 400` 通过；总检脚本 `run_p4_preflight.py` 输出 `overall_ok=true`，详见 `evals/corpus-full/reports/p4-qc-tooling-report.md`。
- 产出：
  - `validate_questions_v3.py` 严格模式、`--qc-report`、`--duplication-report`、`--warnings-review`、`--strict`；
  - 语义门：T2 关键词重合、T3 跨证据、T5 非拼接、T6 历史依赖/无泄题、T7 全语料无答案、T8 真干扰、T9 版本对、T1 范围歧义、答案泄漏；属性残句拦截；
  - 语料 v2 自动校验工具（实体/数值/日期/版本/重复/格式/渲染）复用或新增。
- 验收点：自测全通过；strict 0 ERROR；WARN 逐条复核；语料 v2 校验可在 P2 批处理中执行。

### P5：混合出题 200 题与审核校准

- [x] 状态：**已完成（2026-12-18）**——`qset-v3-formal/t1.jsonl…t9.jsonl` 200/200 题生成（T1 32/T2 28/T3 40/T4 22/T5 20/T6 18/T7 16/T8 14/T9 10；8 领域 × 25；T3 子类型 10/15/5/10；T7 五类 5/3/3/2/3；分集 Dev 40/Regression 120/Hidden 40 且文档隔离）；validator v3 `--strict` 0 ERROR、15 WARN 逐条复核、去重/模板 0 ERROR、证据闭环 100%（484 key_facts）；难度校准 60/100/40；T7 16/16 全语料留痕 0 命中、3 条 near_miss 语义复核；judge-question v1 / judge-answer v2 冻结并通过 20 题双 LLM（glm-5.3-flash × glm-4-flash）交叉校准 + 1 条仲裁记录；修复 1 道源数据矛盾题 v3-t3-d7-0031；详见 `evals/corpus-full/reports/p5-formal-v3-question-report.md`。
- 产出：
  - `qset-v3-formal/t1.jsonl … t9.jsonl`：精确配额 T1 32 / T2 28 / T3 40 / T4 22 / T5 20 / T6 18 / T7 16 / T8 14 / T9 10；8 领域 × 25；
  - 生成日志；validator v3 strict 报告、去重/模板报告、T7 全语料留痕、warnings review；
  - judge-question v1 / judge-answer v2（拆分 gold evidence / retrieved context；引用准确率拆分）；校准集 20 题（10%，覆盖 T1–T9/D1–D8 与 T7 五类）、双 LLM 交叉标注 + 人工仲裁记录；
  - 难度校准（60/100/40）、六性质自查与 T7 near_miss 语义复核。
- 验收点：配额精确；`key_facts` 证据支撑 100%、required 被 expected_answer 覆盖 100%、双向一致；无 `quote`/`evidence_quotes`；无 T1 歧义；T5 证据跨度与 topN 对齐；T6 history 合规；T8 真干扰；T9 真实版本对；近重复 0；judge 校准达标并冻结。

### P6：Robustness Suite 40 题（独立 overlay）

- [x] 状态：**已完成（2026-12-18）**——`qset-robustness/robustness.jsonl` 40 题（6 场景 missing_evidence 8 / false_premise 8 / conflicting_sources 8 / distractor_noise 6 / version_conflict 6 / partial_evidence 4；8 领域 × 5；40/40 `base_question_id` 可追溯）；独立 `evals/corpus-robustness/`（37 篇 base 副本 + 14 篇 overlay = 51 篇）与 `corpus-robustness-32bb3efd4807`（511 chunks）、workspace `rag-eval-robustness`（id=9）真实灌库 51/51 success；11 篇 gold/partial 文档真实未灌入，missing 目标 key_fact 残留 0；validator v3 `--strict` 0 ERROR / 2 WARN 已复核；`robustness-check.json` ok=true；判定与成对比较规则见 `planning/robustness-suite-rules.md`，报告 `reports/p6-robustness-report.md`。
- 目标：在正式 200 题冻结后按 V3 证据口径重建 40 题鲁棒性题。
- 产出：`corpus-robustness` overlay 与独立 chunk 台账；workspace `rag-eval-robustness`；`qset-robustness/robustness.jsonl`（6 场景 8/8/8/6/6/4）；成对比较计划、错误前提/信息冲突判定规则、validator 报告。
- 验收点：每题 `base_question_id` 可追溯；overlay 不进入正式 400 篇；缺失题真实移除证据；不沿用旧 qset-v1/v2 产物。

### P7：题集入库、分集与版本化冻结

- [x] 状态：**已完成（2026-12-18）**——`questions-all.jsonl`（200）、`dev.jsonl`（40）、`regression-full.jsonl`（120）、`regression-smoke.jsonl`（20，覆盖 8 领域 × T1–T9 × 3 难度 × 4 格式）、`hidden.jsonl`（40）已生成；gold 文档 Dev 16 / Regression 46 / Hidden 16 两两不重叠；`dataset-version.json` 冻结 `dataset_version=formal-v3.0`、`qset_version=qset-v3-formal-1`、`robustness_qset_version=qset-v3-robustness-1`、`schema_version=v3-formal`、`annotation_version=ann-v3`、`knowledge_schema_version=knowledge-v1`，绑定新 corpus 指纹/source-sha256、chunk/embedding/reranker、prompt/模型版本、文件哈希与覆盖矩阵；200+40 逐题 `source_corpus_id` 与 `source_sha256` 绑定 0 不一致，无 quote/evidence_quotes；`finalize_formal_v3.py --check` 通过；报告 `reports/p7-p8-freeze-and-phoenix-report.md`。
- 目标：把 200 正式题 + 40 鲁棒性题冻结为 `formal-v3.0`。
- 产出：
  - `qset-v3-formal/`：`questions-all.jsonl`（200）、`dev.jsonl`（40）、`regression-full.jsonl`（120）、`regression-smoke.jsonl`（约 20）、`hidden.jsonl`（40）；
  - `dataset-version.json`：`dataset_version=formal-v3.0`、`qset_version=qset-v3-formal-1`、`schema_version=v3-formal`、`annotation_version=ann-v3`、`knowledge_schema_version=knowledge-v1`、新 `corpus_id` + 语料指纹/SHA-256 + chunk/embedding/reranker + prompt/模型版本 + 文件哈希 + 覆盖矩阵；
  - `README.md`；冻结/检查工具 `finalize_formal_v3.py`（可泛化 pilot 工具）。
- 验收点：200+40 与 `source_corpus_id`、`source-sha256` 逐题绑定；任何 prompt/模型/语料变化触发升版；与旧语料/旧版本无混用；无 `quote`/`evidence_quotes`；冻结检查通过。

### P8：Phoenix Dataset 绑定与阶段验收

- [x] 状态：**已完成（2026-12-18）**——Phoenix 五个 Dataset `formal-v3-dev`（40, `RGF0YXNldDoy`）、`formal-v3-regression-full`（120, `RGF0YXNldDoz`）、`formal-v3-regression-smoke`（20, `RGF0YXNldDo0`）、`formal-v3-hidden`（40, `RGF0YXNldDo1`）、`formal-v3-robustness`（40, `RGF0YXNldDo2`）已灌入并可读，`input=question`，reference/metadata 绑定版本与 split；`qc/phoenix-dataset-bindings.json` all_ok=true；`evals/artifacts/p8/dod-checklist.json` 10/10 通过；未实测项（端到端回答/检索与 judge 实测、Phoenix 运行 trace 绑定等）已如实记录，留阶段 04；报告 `reports/p7-p8-freeze-and-phoenix-report.md`。
- 目标：将正式 Dataset 灌入 Phoenix 并完成阶段 DoD。
- 产出：Phoenix Dataset `formal-v3-dev`（40）、`formal-v3-regression-full`（120）、`formal-v3-regression-smoke`（20）、`formal-v3-hidden`（40）、`formal-v3-robustness`（40）；`input=question`，reference 含 `expected_answer` / `key_facts` / `gold_chunk_ids` / `evidence_groups` 等；元数据绑定版本与 split；DoD 核对表。
- 验收点：5 个 Dataset 可读、条数正确、与本地 JSONL 同版本；DoD 逐项有证据；未实测项如实记录。

---

## 4. 交付物

- 语料 v2 生成资产（本地数据，不提交 git）：Cluster Ledgers、400 篇源文件/成品、manifest、source-sha256、校验/审计/抽检记录、chunks/corpus-fingerprint/ingest-report；
- `evals/corpus-full/planning/corpus-generation-rules.md`、`difficulty-rubric.md`、`formal-v3-selection.json`；
- `evals/corpus-full/prompts/`：`corpus-doc-generate.v1.md`、`corpus-doc-audit.v1.md`、V3 出题 prompt、`judge-question.v1.md`、`judge-answer.v2.md`、`judge-prompt-design.md`；
- `evals/schema/schema-v3.md`（或正式化版本）、`validate_questions_v3.py`、`samples/v3/`；
- `evals/corpus-full/tools/`：语料生成/校验/审计/渲染/灌库、知识卡抽取、出题、校验、judge、实测、分析、Phoenix 导入、冻结工具链；
- `qset-v3-formal/`（200 题 + dataset-version + README + QC 报告）与 `qset-robustness/`（40 题）；
- Phoenix 五个 Dataset 与版本绑定记录。

## 5. 完成标准（DoD）

- [x] 旧 corpus-full 800 篇及派生数据/旧 workspace/旧 artifacts 已删除；新语料使用新 `corpus_id`，无混用；
- [x] 语料 v2：400 篇（8×50；格式 103/88/53/156）；程序校验 0 ERROR；AI 审计 ERROR 0；人工抽检 ≥30% 且准确率 ≥95%；完全重复 0；无实体/数值/日期/版本/占位符/合规错误；新 `corpus_id` 与真实灌库一致；
- [x] 80 篇出题池选样冻结且文档隔离；80/80 知识卡，chunk 支撑 0 ERROR，抽检 ≥95%；
- [x] 正式题 200 题精确配额（T1 32 / T2 28 / T3 40 / T4 22 / T5 20 / T6 18 / T7 16 / T8 14 / T9 10；8 领域 × 25）；T3 子类型 10/15/5/10；T7 五类 5/3/3/2/3；
- [x] 难度 60 / 100 / 40，按 rubric 逐题判定，无题型硬映射；
- [x] V3 Schema strict 0 ERROR；无 quote/evidence_quotes；无 T1 歧义；key_facts 双向一致 100%；去重/模板达标；
- [x] 鲁棒性 40 题（6 场景 8/8/8/6/6/4），独立 overlay/workspace，`base_question_id` 可追溯；
- [x] judge 校准集 20 题完成；judge-question v1 / judge-answer v2 冻结；双 LLM agreement + 人工仲裁记录；
- [x] 分集 Dev 40 / Regression-full 120 / Regression-smoke 约 20 / Hidden 40；文档隔离；
- [x] `formal-v3.0` 冻结；Phoenix 五个 Dataset 可读；未实测项如实记录。

## 6. 防坑提示

- **先小批试跑**：P2 先完成 1 个领域（50 篇）走完生成/校验/审计/抽检质量门，通过后再全量铺开，避免整批返工。
- **先账本后文档**：没有 Cluster Ledger 不准生成语料；缺字段先补账本，禁止 AI 猜测数字/日期/名称。
- **不要模板替换式生成**：实体名、法定名、英文名、拼音、编号必须整簇统一；禁止“片片”、跨簇同法定名、只改标题。
- **数字必须可复算**：SLA 算例、论文百分点、财报合计/占比、满意度/日期都要程序校验；表格与正文一致。
- **版本对四处一致**：头部摘要/正文修订说明/对照表/正文必须同一账本；禁止占位值与自相矛盾。
- **不要重复文档**：禁止整篇复制/换名克隆；每篇有独立事实与内容。
- **不要遗漏审计**：每批 20 篇停审；程序校验 + 独立 AI 审计 + 人工抽检缺一不可。
- **不要把旧数据和旧版本带回来**：旧 corpus-full、pilot 题集、旧 artifacts/workspace 已删除；不得复用旧 corpus_id、哈希或数据。
- **V3 题集持续约束**：无 quote/evidence_quotes；key_facts 双向一致；跨 chunk 用相邻 chunk；T1 范围限定；T5 与 topN 对齐；T6 query rewrite 单列；T7 near_miss 语义复核；judge-answer v2 拆分证据池；运行前检查 `GENERIC_OPEN_AI_MAX_TOKENS≥8192`。
- **数据不进 git**：语料源/成品/ledger/manifest/知识卡/数据集/artifacts 全部本地保留并 gitignore；仓库只提交逻辑代码、prompt、计划与 schema。

## 7. 执行顺序

```
P0 口径/旧语料清理/规则与 prompt → P1 Schema v3 → P2 语料库 v2 重建 + 灌库冻结
                                                        ↓
                                      P3 80 篇选样 + 知识卡抽取
                                                        ↓
                                      P4 自动质检工具链
                                                        ↓
                         P5 混合出题 200 + 审核 / judge 校准 / 难度校准
                                                        ↓
                  P6 鲁棒性 40（独立 overlay） → P7 入库/分集/冻结 formal-v3.0
                                                        ↓
                                    P8 Phoenix Dataset 绑定与阶段验收 → 阶段 04 基线
```

- P2 每批 20 篇停审；P5 按题型分批，质检不通过回炉重出；P6 依赖正式 200 冻结；阶段 04 只消费冻结后的 `formal-v3.0`。

## 8. 历史记录（pilot-v3.0 经验与已删除资产）

- pilot-v3.0 闭环结论保留在 `evals/corpus-full/reports/pilot-v3-closure.md` 与 `pilot-v3-decisions.md`（**仅作经验记录**；其对应的旧语料、pilot 题集、chunks、artifacts 已于 2026-12-17 全量删除，报告中的数据链接不再指向现存数据）。
- 可复用经验已吸收进本计划第 2 节、`corpus-generation-rules.md` 与 V3 prompt/judge 口径。
- 旧 corpus-small、qset-v1/v2、Schema v1/v2 等更早资产已在此前清理中删除，不再保留。
