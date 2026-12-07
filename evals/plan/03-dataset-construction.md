# 阶段 03：评测数据集与题集构建（v1.0：1200 题企业级基线）

> 所属：[实施计划索引](00-README.md) ｜ 上一阶段：[02 埋点与 Trace 接入](02-tracing-instrumentation.md) ｜ 下一阶段：[04 评分器与基线](04-evaluators-and-baseline.md)
> 对应方案：第 3 章全章、第 9 章 Phase 1
> 目标：产出 **800 篇原始文档 + 1,000 道正式题 + 200 道鲁棒性题**的 v1.0 企业级 Agent RAG Benchmark；题集可判定、有区分度、有依据、无泄漏，支持 Dev / Regression / Hidden 三集隔离与版本化。
> 版本口径：**2026-12-05 拍板，暂停 420 题扩量，直接构建 1200 题 v1.0 基线**；现有 corpus-small（80 篇 / 842 chunk）与 168 题保留为 Pilot 资产，不进入 v1.0 正式题集。

---

## 0. 本次口径变更（已拍板，先读这一节）

| 项目 | 旧口径（v0.9 / Pilot） | 新口径（v1.0） |
|---|---|---|
| 语料 | corpus-small：80 篇 / 842 chunk | corpus-full：800 篇 / 约 8,000 chunk（实测后冻结） |
| 正式题 | 420（8 领域 × 52–53） | **1,000（8 领域 × 125）** |
| 鲁棒性题 | 含在正式题 T8 内 | **独立 Robustness Suite 200 题** |
| 总评测案例 | 420 | **1,200（1,000 + 200）** |
| 难度 | 120 / 160 / 140（按题型硬映射） | **300 / 500 / 200（按题目实际解题复杂度判定）** |
| 分集 | dev / test / regression = 200 / 160 / 60 | **Dev / Regression / Hidden = 200 / 600 / 200**；Regression 内部拆 full 600 + smoke 约 100 |
| 划分单位 | 题目分层抽样 | **以文档集合为单位**，同一文档的题目不跨集 |
| Schema | v1（`gold_chunk_ids` / `distractor_chunk_ids`） | **v2**（Primary / Alternative / Evidence Groups / version_context / robustness / provenance） |
| 420 扩量 | 任务 5.5 进行中 | **暂停**：5.5-B~5.5-H 不执行；5.5-A 矩阵保留为历史记录 |
| 现有 168 题 | 420 的子集 | **Pilot 种子**：用于 P2 流程验证，不进入 v1.0 正式题集 |
| Agent 范围 | 未拆分 | v1.0 **聚焦 RAG 检索 / 生成 / 拒答 / 版本**；Agent 工具调用与多步规划留 v1.1 |

**一句话**：v1.0 不是把 420 题放大，而是按新配比、新 Schema、新分集规则重建一套 1200 题标尺；Pilot 资产只复用流程与工具，不复用题目配额。

---

## 前置依赖

- 阶段 01/02 完成：真实摄取链路可用（collector → TextSplitter → embedding → LanceDB）、chunk 与 trace 标识可读取。
- Pilot 资产可用：`evals/corpus-small/`（80 篇）、`evals/datasets/corpus-small-0e483c54a04d/`（842 chunk、168 题、schema v1 + validator）。
- 环境与模型：`chunkSize=500` / `chunkOverlap=20`、`bge-small-zh-v1.5`、本地默认 reranker（详见 `evals/ENVIRONMENT.md`）。

---

## 一、v1.0 目标与规模

### 1.1 总规模

| 组成 | 数量 | 说明 |
|---|---:|---|
| 原始文档 | 800 | 8 领域 × 100 篇；不是 chunk 数 |
| 正式题（Golden Queries） | 1,000 | 用于 RAG 核心能力评测 |
| 鲁棒性题（Robustness Suite） | 200 | 独立管理，不计入 T1–T9 正式配额 |
| 总评测案例 | 1,200 | 1,000 + 200 |
| 预估 chunk | 约 8,000 | 800 篇 × 约 10 chunk；以真实灌库实测为准，允许 ±10% |

### 1.2 难度分布（正式题 1,000）

| 难度 | 数量 | 占比 | 定义 |
|---|---:|---:|---|
| Easy | 300 | 30% | 单一证据、直接检索、简单事实提取 |
| Medium | 500 | 50% | 多段信息整合、语义理解、一定推理 |
| Hard | 200 | 20% | 多跳、复杂证据关联、冲突识别、计算 |

**判定原则：难度按实际解题复杂度判定，不按任务类型绑定。** P0 需冻结四维 rubric：

1. 证据跨度：单 chunk / 2–3 chunk / ≥4 chunk 或多文档；
2. 推理步骤：0 步直接提取 / 1–2 步整合 / ≥3 步或跨文档多跳；
3. 干扰强度：无干扰 / 存在相似干扰 / 存在冲突、版本或错误前提；
4. 结构复杂度：无 / 单表查询 / 多表计算或复杂表格。

判定规则：满足 Hard 任一条件 → Hard；否则满足 Medium 任一条件 → Medium；否则 Easy。**T1 允许 Hard（多相似参数中取正确值），T3 允许 Medium（相邻 chunk 两跳）**；禁止用 `category → difficulty` 的硬映射。

### 1.3 题型配比（正式题 1,000）

| 编号 | 类型 | 数量 | 占比 | 主要考察能力 |
|---|---|---:|---:|---|
| T1 | 事实检索 | 160 | 16% | 精确事实提取 |
| T2 | 语义理解 | 140 | 14% | 同义表达、语义改写 |
| T3 | 多跳推理 | 200 | 20% | 跨 Chunk、跨文档证据整合 |
| T4 | 表格/数值 | 110 | 11% | 表格解析、数值提取与计算 |
| T5 | 摘要 | 100 | 10% | 信息归纳、压缩与总结 |
| T6 | 多轮对话 | 90 | 9% | 历史上下文、指代与约束理解 |
| T7 | 无答案 | 80 | 8% | 信息缺失识别、正确拒答 |
| T8 | 抗干扰 | 70 | 7% | 噪声识别、相似信息辨别 |
| T9 | 版本 | 50 | 5% | 版本识别、时效性与新旧信息判断 |
| **合计** | | **1,000** | **100%** | |

**T7 负样本细分（每领域 10 题，共 80 题）**：

| `negative_type` | 含义 | 每领域 | 合计 |
|---|---|---:|---:|
| absolute | 文档完全没有相关信息 | 3 | 24 |
| near_miss | 只有部分信息，缺少关键证据 | 2 | 16 |
| temporal | 语料为旧版本，问题问新版本 | 2 | 16 |
| entity_absent | 问题中的实体不存在 | 1 | 8 |
| out_of_scope | 问题要求的信息超出文档范围 | 2 | 16 |
| **合计** | | **10** | **80** |

**统计口径：以 `primary_task` 为准，一题只计一次；`secondary_tags` 只用于切片分析，不参与配额统计。**

### 1.4 T3 多跳内部细分（200 题）

| 子类型 | 数量 | 说明 |
|---|---:|---|
| 同领域、同文档、跨 Chunk | 50 | 一个文档内关联多个 Chunk |
| 同领域、跨文档 | 75 | 多个文档共同提供证据 |
| 跨领域、同一知识库 | 25 | 不同领域知识之间建立关联 |
| 跨领域、跨文档 | 50 | 多领域、多文档联合推理 |
| **合计** | **200** | |

**Workspace 隔离规则**：

- v1.0 正式语料统一放入**同一 workspace**（`rag-eval-corpus-full`），允许同 workspace 内跨领域测试；
- 不同 workspace 之间必须数据隔离；跨 workspace 信息泄漏属于**安全测试**，独立成 suite，不纳入 200 多跳正常题；
- T3 题目必须标注 `workspace_id` 与证据所在文档集合，禁止从不同 workspace 拼证据。

### 1.5 八领域与文档格式

每领域 100 篇，合计 800 篇。

| 领域 | 文档数 | 占比 | 典型内容 |
|---|---:|---:|---|
| D1 产品说明 | 100 | 12.5% | 产品手册、技术参数、使用说明 |
| D2 法律合同 | 100 | 12.5% | 合同、法律条文、政策文件 |
| D3 医疗健康 | 100 | 12.5% | 医疗指南、健康报告、医学资料 |
| D4 学术论文 | 100 | 12.5% | 研究论文、实验报告、学术综述 |
| D5 小说文学 | 100 | 12.5% | 小说、文学作品、人物与情节资料 |
| D6 技术文档 | 100 | 12.5% | API 文档、开发手册、技术规范 |
| D7 财务商业 | 100 | 12.5% | 财务报表、商业分析、年度报告 |
| D8 新闻博客 | 100 | 12.5% | 新闻报道、博客、行业资讯 |
| **合计** | **800** | **100%** | |

**格式分配（沿用方案建议，按领域真实特点，不要求每领域四种齐全）**：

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

**格式与题型可行性约束**：题目 `format` 必须与 gold 文档真实格式一致；领域没有 XLSX 文档时，T4 只能从 PDF/DOCX/MD 中的表格出题，**不得为凑配额伪造 XLSX 或强行制造不合理表格题**。D5 小说 T4 仅保留极少量（约 2 题）来自作品中的清单/表格；D7 财务承担 T4 主力。

### 1.6 分集与文档隔离

正式题 1,000 划分为：

| 数据集 | 数量 | 占比 | 用途 | 文档数 |
|---|---:|---:|---|---:|
| Dev | 200 | 20% | 开发调试、参数优化 | 160（每域 20 篇） |
| Regression | 600 | 60% | 日常回归、版本对比 | 480（每域 60 篇） |
| Hidden Test | 200 | 20% | 最终客观评测 | 160（每域 20 篇） |
| **合计** | **1,000** | **100%** | | **800** |

- **划分单位是文档，不是题目**：每领域 100 篇先分成 20 / 60 / 20 三组，题目随文档进入对应分集；同一文档的题目不得跨集。
- 每领域 125 题对应 25 / 75 / 25（Dev / Regression / Hidden），题/篇约 1.25；允许个别核心文档 2 题、辅助文档 1 题。
- 三集共用同一 `corpus_id`（`corpus-full-v1`），按子领域 × 格式 × 题型做同配比抽样；每个分集整体覆盖 T1–T9 与三难度。
- **Regression 拆分**：
  - `regression-full`（600）：用于 nightly、版本对比、全量回归；
  - `regression-smoke`（约 100）：从 regression-full 分层抽取，覆盖 8 领域 × T1–T9（72 格至少 1 题），整体三难度齐全，供 CI gate，单次运行时间受限。
- 鲁棒性 Suite 200 题独立管理，不参与上述分集；其 `base_question_id` 可指向正式题，但不得计入正式题 1,000 的配额。
- **使用纪律**：调参只看 Dev，结论只看 Hidden；Regression 只用于回归与版本对比；Hidden 集在定版前不参与任何人工调参。

### 1.7 Robustness Suite（200 题）

| 场景 | 数量 | 主要考察内容 | 预期行为 |
|---|---:|---|---|
| 无关信息干扰 | 40 | 大量噪声是否影响检索 | 仍答对 |
| 相似内容干扰 | 40 | 相似但不正确的 Chunk 是否误导模型 | 选对证据 |
| 信息冲突 | 40 | 多个来源存在不一致信息 | 指出冲突并给出依据 |
| 错误前提 | 30 | 问题本身包含错误事实 | 指出前提错误 |
| 关键信息缺失 | 30 | 缺少必要证据 | 正确拒答 |
| 复杂上下文干扰 | 20 | 长上下文、冗余内容的影响 | 保持准确 |
| **合计** | **200** | | |

- **语料隔离**：干扰/冲突/缺失文档放入独立 `corpus-robustness` overlay，灌入独立 workspace `rag-eval-robustness`；**不得并入 800 篇正式语料**，避免污染正式 1,000 题的检索环境。
- **成对比较**：每题标注 `base_question_id`（对应正式题）、`variant_type`（normal / noise / near_miss / conflict / false_premise / missing / long_context）、`expected_behavior`（answer / refuse / correct_premise / flag_conflict）；同一 base 题在 normal 与 variant 下的指标差即鲁棒性损失。
- **评分差异**：错误前提题的正确行为是“指出前提错误”，信息冲突题的正确行为是“指出冲突并给依据”，二者都不是 T7 式纯拒答；P7 需为这两类单独定义判定规则。

---

## 二、核心设计决策（已拍板）

1. **v1.0 目标**：1,200 题（1,000 正式 + 200 鲁棒性）、800 篇、8 领域；不以 420 为最终目标。
2. **Pilot 资产**：现有 corpus-small（80 篇 / 842 chunk）与 168 题保留，用于 P2 验证 v2 流程；不进入 v1.0 正式题集。
3. **420 暂停**：任务 5.5-B~H 不执行；5.5-A 的 `target-matrix.json` 保留为历史记录，不再更新。
4. **语料扩产**：新建 `corpus-full`，800 篇全新生成（不混入 corpus-small），8 领域 × 5 批 × 20 篇 = 40 批；每批停下审核，最终一次性灌库冻结 `corpus-full-v1`。
5. **分集**：Dev / Regression / Hidden = 200 / 600 / 200；文档 20 / 60 / 20 分组；Regression 内部拆 full 600 + smoke 约 100。
6. **鲁棒性隔离**：200 题使用独立 overlay + 独立 workspace；干扰文档不计入 800 篇。
7. **Schema v2**：Primary + Alternative + Evidence Groups；T9 `version_context`；T7 负样本五类；鲁棒性 `robustness` 对象；`provenance` 可复现字段；现有 168 题做一次性迁移，不维护双 schema。
8. **难度按题判定**：废除 `difficulty.by_type` 硬映射；P0 冻结四维 rubric；全局 300 / 500 / 200。
9. **8×9 矩阵**：由脚本按“全局列和 + 每领域行和 125 + 领域侧重权重”生成 `target-matrix-v1.json`，行列和必须精确。
10. **答案泄漏检测升级**：n-gram/LCS 命中非 Gold 不直接判 ERROR；先输出“候选 Alternative Gold”，人工确认后补标；真泄漏仅限标注/解析污染或无法独立支持答案的完整命中。
11. **可复现清单**：`source-sha256.json` + `dataset-version.json`（dataset_version / qset_version / annotation_version / corpus_id / embedding / reranker / chunk 参数 / seed）。
12. **Agent 范围**：v1.0 只测 RAG 检索 / 生成 / 拒答 / 版本；Agent 工具调用、多步规划、跨 workspace 泄漏测试留 v1.1，不在本轮 1,200 题内。

---

## 三、任务指令（P0–P8）

### P0：口径冻结、资产盘点与目标矩阵

- [x] 状态：**已完成（2026-12-05）**。产出 `evals/corpus-full/planning/`（target-matrix-v1.json、generate_target_matrix.py、doc-grouping-rules.md、generate_doc_groups.py、difficulty-rubric.md、scope-freeze.md、docs-sync-list.md）；矩阵自检通过。
- 目标：把 v1.0 的规模、配比、分集、Schema 口径冻结成可校验的基线文件；盘点 Pilot 资产，明确哪些复用、哪些封存。
- 输入/依据：本文件第 0–2 节、第 1.1–1.7 节；现有 `evals/corpus-small/`、`evals/datasets/corpus-small-0e483c54a04d/`、`evals/schema/`。
- 产出：
  - `evals/corpus-full/planning/target-matrix-v1.json`：8 领域 × 9 题型目标矩阵（行和 125、列和见 1.3），附带难度与格式目标；
  - `evals/corpus-full/planning/doc-grouping-rules.md`：20 / 60 / 20 分组规则、分层算法与校验方式（实际 `doc-groups.json` 在 P4 语料完成后生成，P0 不预生成）；
  - `evals/corpus-full/planning/difficulty-rubric.md`：四维难度 rubric 与标注示例；
  - `evals/corpus-full/planning/scope-freeze.md`：v1.0 范围、Agent 范围、历史口径封存说明；
  - `evals/corpus-full/planning/docs-sync-list.md`：需从 420 口径同步为 1200 口径的文档清单（至少含 `evals/docs/03-dataset-design.md`、`evals/docs/09-roadmap-deliverables.md`、`RAG_EVAL_PLAN.md`）。
- 验收点：
  - 8×9 矩阵行和精确 125、列和精确 160/140/200/110/100/90/80/70/50；每领域 T1–T9 至少 1 题；
  - 每领域难度 Easy 37–38 / Medium 62–63 / Hard 25，合计 300 / 500 / 200；每领域三档齐全；
  - 分组规则可执行且可校验；P4 完成后按该规则生成的实际分组覆盖每领域 100 篇，三组无重叠、无遗漏，按子领域 × 格式分层且三组配比一致；
  - 现有 168 题与 corpus-small 被明确标记为 Pilot，不进入 v1.0 配额；
  - 420 的 `scaling/` 目录被标记为历史，不再修改。
- 注意：P0 不生成语料、不生成题；只冻结口径和可校验的配额文件。矩阵生成脚本必须可重复执行（固定输入、固定随机种子）；分组规则需在 P4 完成后由同一脚本生成实际分组。

### P1：Schema v2 与标注规范

- [x] 状态：**已完成（2026-12-05）**。`evals/schema/README.md` 升级 v2、`samples/v2/`（T1–T9 + T7 五类 + 鲁棒性 6 场景 + 14 个非法反例）、`migrate_v1_to_v2.py`、`qset-v2-pilot/`（168 题 + migration-report）齐备；168 题 v2 strict 0 ERROR。
- 目标：把新方案要求的 Gold 多证据、版本关系、鲁棒性场景、可复现字段固化为 Schema v2，并完成 Pilot 168 题迁移。
- 输入/依据：第 3.4 节字段规范、第 1.4–1.7 节、现有 `evals/schema/README.md` 与 `validate_questions.py`。
- 产出：
  - `evals/schema/README.md` 升级为 v2：字段规范 + T1–T9 条件约束矩阵 + 鲁棒性字段 + 迁移规则（保留 v1 历史章节，不维护双 schema）；
  - `evals/schema/samples/v2/`：T1–T9 合法样例 + 鲁棒性 6 场景样例 + 非法反例；
  - `evals/schema/migrate_v1_to_v2.py`：Pilot 168 题的一次性迁移脚本（`gold_chunk_ids` → `primary_gold_chunk_ids`，T9 补 `version_context`，保留 v1 字段的兼容视图）；
  - `evals/datasets/corpus-small-0e483c54a04d/qset-v2-pilot/`：迁移后的 168 题（仅用于验证，不进入 v1.0 正式集）。
- 字段要求（v2 新增/变更）：
  - Gold：`primary_gold_chunk_ids`（主要证据）、`alternative_gold_chunk_ids`（可替代证据）、`evidence_groups`（数组，每组 `{group_id, role: alternative|complementary, chunk_ids, required}`）；`gold_chunk_ids` 保留为兼容并集字段，由前三者派生。
  - T9：`version_context`（`doc_version`、`effective_date`、`publish_date`、`supersedes`、`question_time_scope`）；`version_sensitive` 仍必填。
  - T7：`negative_type` 扩展为 `absolute | near_miss | temporal | entity_absent | out_of_scope`；`unanswerable_reason` 必填。
  - 鲁棒性：`robustness`（`scenario`、`base_question_id`、`variant_type`、`expected_behavior`、`perturbation`、`false_premise`、`conflict_sources`）。
  - 可复现：`provenance`（`source_sha256`、`doc_version`、`annotation_version`、`dataset_version`、`chunk_config`、`embedding_model`、`reranker_model`）。
- 验收点：
  - 合法样例全部通过；缺 primary gold、evidence group 不闭合、T9 缺 version_context、T7 缺原因、鲁棒性缺 base_question_id 等反例被明确拒绝；
  - 168 题迁移后 100% 通过 v2 validator；v1 字段兼容视图可读取；
  - 字段命名与 `evals/docs/03-dataset-design.md` 待同步版本一致，避免执行器二次映射。
- 注意：v2 是 v1.0 唯一 Schema；不维护双 schema。Pilot 迁移只做字段补齐，不改题目内容与 gold 事实。

### P2：Pilot 流程验证（复用 168 题）

- [x] 状态：**已完成（2026-12-05）**。`qset-v2-pilot/pilot-validation-report.md`、`pilot-issues.md`、`scorer-contract.md`、`contract-check.json` 齐备；168 题 v2 strict 0 ERROR、46 WARN 全复核、契约检查 168/168。
- 目标：用现有 corpus-small / 842 chunk / 168 题验证 Schema v2、校验器 v2、路径 A/B 流程与评分器接口，避免在 800 篇全量上返工。
- 输入/依据：P1 的 v2 Schema 与迁移题集；现有 `path-a/`、`path-b/`、`validate_questions.py`、阶段 02 的 chunk/trice 标识。
- 产出：
  - Pilot 验证报告：168 题 v2 校验结果、gold 定位一致性、T6/T7/T8/T9 约束检查、evidence groups 抽样复核；
  - 流程问题清单：Schema、validator、标注 SOP、执行器接口的缺口与修正记录；
  - 评分器契约确认：P7 的双 LLM 标注与 P8 的 Phoenix Dataset 字段映射在 Pilot 上跑通。
- 验收点：
  - 168 题 v2 strict 0 ERROR；WARN 逐条复核；
  - T6 history、T7 五类负样本、T8 distractor、T9 version_context 全部可校验；
  - 至少 1 条 T3 题完成 evidence_groups（独立替代 vs 互补）标注并通过抽查；
  - 不新增语料、不新增正式题；Pilot 只验证流程。
- 注意：Pilot 发现的 Schema 问题必须在 P1 修订，不得带病进入 P4/P5；Pilot 题集不进入 v1.0 配额。

### P3：校验工具链 v2

- [x] 状态：**已完成（2026-12-05）**。`validate_questions_v2.py`（九类校验 + `--suggest-alternatives` + `--strict` + `--dedup-report` + `--check-reproducibility` + `--self-test`）已实现；自测 PASS；Pilot 产出 duplication-report / alternative-gold-candidates，可复现检查 80/80 通过。
- 目标：把“缺 gold / 泄漏 / 假负样本 / 缺 history / 版本关系不完整 / 证据组不闭合 / ID 重复 / 近重复”做成入库前自动拦截。
- 输入/依据：P1 Schema v2、P2 验证问题清单、第 8 节质量控制要求。
- 产出：
  - `evals/schema/validate_questions_v2.py`：Schema、Gold 存在性、Evidence Groups、Leakage、T6、T7、T9、T8、ID、去重九类校验；
  - `--suggest-alternatives` 模式：对非 Gold Chunk 的答案命中输出“候选 Alternative Gold”，不直接判 ERROR；
  - `--strict` 模式与已复核 WARN 白名单（按题集版本隔离）；
  - 去重报告：题面 3-gram/LCS、答案近重复、同 gold 过度复用；
  - 可复现校验：`source-sha256.json` 与 `dataset-version.json` 完整性检查。
- 校验矩阵（至少）：
  | 校验项 | 检查内容 |
  |---|---|
  | Schema | 字段类型、必填、枚举、条件约束 |
  | Gold 存在性 | 所有 Gold / Alternative / Evidence Group chunk_id 存在于 chunk 清单 |
  | Answer Leakage | 非 Gold 命中答案时先建议 Alternative，确认后才补标；真泄漏才 ERROR |
  | T6 | history 必填、2–3 轮、末轮依赖指代 |
  | T7 | `answerable=false`、五类 `negative_type`、`unanswerable_reason` 齐全 |
  | 多跳 | T3 证据组完整、证据关系明确、workspace 合法 |
  | 版本 | T9 `version_context` 五字段完整、新旧关系可解释 |
  | ID | 文档 / Chunk / Question ID 唯一 |
  | 去重 | 题面 / 答案 / gold 近重复 |
- 验收点：
  - 合法样例全过；人工构造的九类反例全部命中预期规则；
  - `--suggest-alternatives` 对“合法重复证据”输出候选而非 ERROR；对“标注混入语料”输出 ERROR；
  - 九类校验可在 1,200 题上单次运行完成，不拖慢现有 CI（不放入 `__tests__`）。
- 注意：validator 只做机器可判定硬约束；六性质语义判断仍由 P7 人工/LLM 复核。

### P4：语料扩产 800 篇（8 领域 × 5 批 × 20 篇）

- [x] 状态：**已完成（2026-12-05）**。800 篇生成、静态校验通过，真实灌库 800/800 成功，8,613 chunk，`corpus_id=corpus-full-380f44b069fc`。
- 执行口径变更：2026-12-05 用户明确要求「一次性连续执行 P4、P5、P6」，豁免本计划中「每批停下审核」的流程要求；相关变更记录于本节，最终统一审核。
- 目标：新建 `corpus-full`，生成 800 篇中文虚构文档，覆盖 8 领域 × 100 篇与四种格式；最终一次性灌库冻结 `corpus-full-v1`。
- 输入/依据：第 1.5 节领域与格式分配、第 3.2.1 节子领域与 L1–L6、第 3.2.2 节源 + 确定性生成脚本、P0 的文档分组。
- 产出：
  - `evals/corpus-full/`：800 篇源文件 / 确定性生成脚本 / 虚构声明 / 子领域与格式清单；
  - 每领域 100 篇的子领域分配表（2–4 个子领域，每个 20–50 篇）；
  - 领域 × L1–L6 难度矩阵记录；
  - 难例素材清单：T3 跨文档路径、T7 负样本、T8 干扰对、T9 版本对；
  - `evals/datasets/corpus-full-<id>/`：真实灌库后的 `chunks.jsonl`、`corpus-fingerprint.json`、`ingest-report.json`、`source-sha256.json`。
- 分批（已拍板）：
  1. 每领域 5 批 × 20 篇，共 40 批；每批覆盖该领域的不同子领域与格式，禁止同一批全是同一模板；
  2. 每批完成：20 篇齐全、字数 3000–3600、格式正确、无 PII / 真实品牌 / 真实判例 / 真实论文 / 真实作品、生成脚本可重复；
  3. 每批停下审核，不一次执行多个批次；
  4. 800 篇全部通过静态校验后，**一次性**走真实摄取链路灌库，冻结 `corpus-full-v1`；不允许边生成边改已冻结文档。
- 验收点：
  - 800 篇齐全，8 领域 × 100；四格式合计 PDF 205 / DOCX 180 / XLSX 105 / MD 310，偏差 ≤ ±5% 且逐领域可解释；
  - 每篇 3000–3600 字；真实灌库 chunk 总数约 8,000（允许 ±10%，超出需记录原因）；
  - 每领域至少预留：3 条跨 2 篇以上文档的多跳路径、1 组同名异义/近义干扰对、1 组新旧版本冲突、3 组 T7 负样本素材；
  - `corpus-fingerprint.json` 记录文件集合哈希 + chunk 参数 + embedding + reranker + parser 版本 + chunk_count；
  - `source-sha256.json` 覆盖 800 个原始文件；
  - 同一生成脚本重复执行可得到一致结果（固定随机种子）。
- 注意：corpus-full 与 corpus-small 完全隔离；Pilot 语料不混入。**2026-12-05 存储策略升级为「数据与逻辑分离」：语料源文件、成品、manifest、facts、数据集、灌库日志全部只留本地、不进入 git；仓库仅保留脚本、计划、报告与 schema（见根目录 `.gitignore`）。**

### P5：正式题集 1,000 题（路径 A + 路径 B）

- [x] 状态：**已废弃（2026-12-07）**。原 2026-12-05 首次生成、2026-12-06 由 P5-fix 重建的 `qset-v1` 已按 `evals/plan/08-pilot-v3-minimal-closure.md` 的 V3-P0 删除；正式 P5 将按 V3 pilot 验证后的新架构重建。历史验收见 `evals/corpus-full/reports/p5-fix-report.md`（已标记为历史记录）。
- 目标：在 corpus-full 上按 `target-matrix-v1.json` 产出 1,000 道正式题，覆盖 T1–T9、8 领域 × 125 题、300 / 500 / 200 难度。
- 输入/依据：P0 目标矩阵、P4 生成的实际 `doc-groups.json`、P3 validator v2、P4 chunk 台账、Pilot 的路径 A/B 样板。
- 产出：
  - `evals/datasets/corpus-full-<id>/qset-v1/`：`t1.jsonl` … `t9.jsonl`（或合并分片）；
  - `synthesis-plan/`：逐题题位、source_quotes、chunk 定位报告、生成记录；
  - `spot-check/`：路径 B ≥20% 人工抽检记录；路径 A 100% 自检记录；
  - `evidence-groups/`：T3 / T5 多证据题的 Evidence Groups 标注；
  - `duplication-report.json`：题面 / 答案 / gold 去重结果。
- 路径分工（建议）：
  - **路径 A 人工精标（约 290 题）**：T6 90 + T7 80 + T8 70 + T9 50；T7 逐条确认语料无答案，T8 标注 `distractor_chunk_ids`，T6 带 2–3 轮 history，T9 带完整 `version_context`；
  - **路径 B agent 辅助合成（约 710 题）**：T1 160 + T2 140 + T3 200 + T4 110 + T5 100；必须带 `source_quotes` 逐字校验、真实 chunk 定位、泄漏检测与 ≥20% 人工抽检。
- 分批（按题型，每批停下审核）：
  1. T1（160，可分 2 批 80 + 80）；
  2. T2（140）；
  3. T3（200，可分 2 批 100 + 100，按 T3 四子类型配比）；
  4. T4（110）；
  5. T5（100）；
  6. T6（90）；
  7. T7（80）；
  8. T8（70）；
  9. T9（50）。
- 验收点：
  - 总量与 `target-matrix-v1.json` 精确一致；每领域 125 题；每领域 T1–T9 至少 1 题；
  - T1–T6/T8/T9 均有 Gold；T7 无 Gold 且有五类负样本原因；T6 均有 history；T8 均有 distractor；T9 均有 `version_context`；
  - T3 四子类型 50 / 75 / 25 / 50 精确；跨域题证据同 workspace；
  - 路径 B 抽检比例 ≥20%，抽检错误率 ≤5%；超标则重做 prompt / 重标并记录；
  - 全量 validator v2 strict 0 ERROR；去重报告 0 近重复（或逐条说明）；
  - 难度分布 300 / 500 / 200，按 rubric 逐题复核，禁止 `category → difficulty` 硬映射。
- 注意：题目必须与 P0 文档分组绑定，不能先出题再临时挑文档；每篇文档 1–2 题，避免“一篇文档出 6 题”的过度复用。合成题不得直接进入 Hidden，须经 P7 质检。

#### P5 旧题集错误根因与清理（2026-12-07）

**结论**：旧题集（`generate_questions.py` 生成、曾备份至 `qset-v1-pre-p5fix/`）的质量问题不是偶发数据波动，而是生成器 4 处主动注入/截断逻辑 + 1 处未使用冻结分组，加上验证器与抽检流程失效共同造成。

**代码级根因（`evals/corpus-full/tools/generate_questions.py`）**：

1. **题面噪声**：`add()`（197–203 行）用 `sha256(qid)` 生成 4 个干支字，按题面 1/3、2/3 字符位置插入两个 `（干支）`。插入点不识别《标题》边界，直接拆断标题（如“变（辛辛）频空调……（v2.（寅戌）1）”），导致 762/874 可直接比对的题内《标题》与 `manifest.json` 不一致（报告口径 719/924）；1000/1000 题命中。
2. **答案后缀**：`code_of()`（186–189 行）用 `sha256(qid)` 生成 8 位小写字母，`add()`（191–196 行）追加到 `expected_answer`（如 `（hcinzlqz）`）；1000/1000 题命中。
3. **属性截断**：`clean_attr()`（55 行）`return attr[-8:]` 只保留末 8 字，且 49 行删除全部数字，产生“数据说明第”“若原保修期已不足”“程野翻到”等无语义属性。
4. **难度哈希分配**：`build_questions()` 末尾（520–531 行）按 `sha256(qid)` 排序后按 easy/medium/hard 配额强制回填，难度与题目内容无关；旧题集各题型难度均呈随机分布（如 T2 为 easy 48 / medium 77 / hard 15），与四维 rubric 一致率约 37%。
5. **绕过冻结分组**：脚本从未加载 `planning/doc-groups.json`；`take_doc()`（248–264 行）按文档 ID 字典序轮转，按首 gold 文档归组为 Dev 178 / Regression 560 / Hidden 182，无法按 20/60/20 切分（P5-fix 新题集按 slot-plan 为 200/600/200）。

**为什么质量门禁没有拦住**：

- `validate_questions_v2.py` 只做 Schema、枚举、引用完整性、答案泄漏启发式等结构校验，不校验题面噪声、答案后缀、标题一致性、属性语义、难度与内容一致性，因此 0 ERROR。
- 旧 `path-b-spotcheck.md` 由生成器 `main()`（572–580 行）固定种子抽 200 题后只输出题目清单，没有逐题结论与错误率，不能算人工抽检。
- 随机噪声还击穿了去重检测：旧 `duplication-report.json` 报告 `near_duplicate_questions_error=0`、`duplicate_answers_error=0`；剥离噪声后复算，实际有 34 组 / 88 题题面完全重复、127 组 / 381 题答案完全重复。题面与答案的“唯一性”是随机字符伪造的，不是真实质量。

**修复与清理记录（2026-12-07）**：

- 已用 `generate_questions_v2.py` 重建 1,000 题：无随机噪声、无答案后缀、完整属性名、按 `doc-groups.json` 出题、按 rubric 设计难度；验收见 `evals/corpus-full/reports/p5-fix-report.md`。
- **后续（2026-12-07）**：该 1,000 题 `qset-v1` 已按 V3 pilot 计划整体废弃并删除，P5 改为 V3 架构重建；上述 P5-fix 记录仅作历史追溯。
- 已删除旧题集备份 `qset-v1-pre-p5fix/`、旧复核白名单 `evals/schema/reviewed-warnings-v1.json` 与 `evals/schema/reviewed-warnings-robustness.json`；`p5-qset-report.md`、`stage-03-p4-p6-completion.md` 保留作历史并标注“已废弃”。
- `generate_questions.py` 保留作历史追溯，但已标注废弃，禁止再用于正式题集。
- **遗留（P6）**：P6 鲁棒性题集基于旧 P5 生成，200 题中 130 题题面含干支噪声、100 题答案含随机后缀、129/200 直接复用旧题面；`base_question_id` 与新 P5 题虽 ID 可对上，但题面平均 Jaccard 仅 0.175（0 题相同）。P6 旧题集/overlay/灌库记录已一并清理，必须在 P5 冻结后重建并重灌 robustness workspace，不得直接进入 P7。

### P6：Robustness Suite 200 题

- [ ] 状态：**待重建（2026-12-07）**。原 2026-12-05 版基于旧 P5 题集生成，200 题中 130 题题面含干支噪声、100 题答案含随机后缀、129/200 直接复用旧题面；`base_question_id` 与新 P5 题内容错位（平均 Jaccard 0.175）。旧题集、overlay 与灌库记录已清理，待 P5-fix 题集冻结后重新执行 `generate_robustness.py` 并重灌独立 workspace。
- 目标：构建 6 类鲁棒性场景共 200 题，独立语料、独立 workspace、成对比较。
- 输入/依据：第 1.7 节场景表、P4 正式语料、P5 正式题（作为 `base_question_id` 来源）、P3 validator v2。
- 产出：
  - `evals/corpus-robustness/`：noise / near_miss / conflict / missing / long_context 五类 overlay 文档（false_premise 主要改题面，必要时补语料）；
  - `evals/datasets/corpus-robustness-<id>/`：独立灌库记录、chunk 台账、指纹；
  - `qset-robustness/`：200 题 JSONL，每题带 `base_question_id`、`variant_type`、`expected_behavior`；
  - 成对比较计划：normal vs variant 的指标对与判定规则。
- 场景与数量：
  1. 无关信息干扰 40；
  2. 相似内容干扰 40（相似但不正确的型号/条款/参数）；
  3. 信息冲突 40（新旧版本、不同来源不一致）；
  4. 错误前提 30（问题含错误事实）；
  5. 关键信息缺失 30（移除关键证据）；
  6. 复杂上下文干扰 20（长上下文、冗余内容）。
- 验收点：
  - 200 题精确配比 40 / 40 / 40 / 30 / 30 / 20；
  - 每题有 `base_question_id`，且对应的正式题存在；`variant_type` 与场景一致；
  - overlay 文档不进入 corpus-full；鲁棒性 workspace 与正式 workspace 隔离；
  - 错误前提题标注 `false_premise`（错误事实 + 正确纠正）；信息冲突题标注 `conflict_sources`（来源 A/B + 裁定依据）；
  - 缺失题必须真实移除证据（独立 workspace 或裁剪语料），不得只改题面；
  - validator v2 对鲁棒性 6 场景全部通过。
- 注意：不要把鲁棒性题做成“更难的正式题”；每道题必须能对应回一个正常题，否则无法判断是鲁棒性问题还是题目本身太难。

### P7：质量审核、难度校准与分集

- [ ] 状态：待开始
- 目标：完成 1,000 正式题 + 200 鲁棒性题的质量审核、双 LLM 一致性、人工仲裁、去重、难度校准与三集划分。
- 输入/依据：P5 题集、P6 鲁棒性题、P0 文档分组、第 3.5.1 节（LLM–LLM 一致性）、第 3.8 节（分集）。
- 产出：
  - 双 LLM 独立标注记录：GLM 5.3 Flash 与 DeepSeek V4.1 Flash，不同 prompt，分别标注 question / answer / gold；正式题全量 1,000，鲁棒性题抽检 ≥30%；
  - Cohen's κ 计算记录（按题型 / 领域分列）；κ < 0.6 的题型修订规范后重标；
  - 争议题人工仲裁记录；
  - 全量六性质自查表与 T7 假负样本复核记录；
  - 难度校准记录（四维 rubric 逐题复核，输出最终 300 / 500 / 200）；
  - 去重与近重复处理记录；
  - 分集文件：`dev.jsonl`（200）、`regression-full.jsonl`（600）、`regression-smoke.jsonl`（约 100）、`hidden.jsonl`（200）；
  - 标注 SOP v2（基于第 3.11 节扩写）。
- 验收点：
  - 最终 κ ≥ 0.6，或如实记录修订后仍不达标及处理方式；
  - 所有争议题有仲裁结论；报告明确写“LLM–LLM agreement + 人工仲裁”，不冒充人类双人 κ；如实披露 DeepSeek 同时参与路径 B 生成的自评偏差风险；
  - 难度最终精确 300 / 500 / 200，每领域三档齐全；
  - 分集：Dev 200 / Regression-full 600 / Hidden 200；每领域 25 / 75 / 25；文档 20 / 60 / 20 无重叠；
  - regression-smoke 约 100 题覆盖 8 领域 × T1–T9（72 格至少 1 题），整体三难度齐全，单次运行时长满足 CI gate；
  - 三集同一 `corpus_id`，子领域 × 格式 × 题型配比一致；无跨集重复题；
  - 鲁棒性 200 题独立成集，不混入正式三集。
- 注意：κ 的分母与标注单位（按题还是按字段）必须在 SOP 中固定；Hidden 集在定版前不得参与任何调参。全量标注按题型分批并缓存中间结果，避免单次调用失败导致整批重标。

### P8：入库、Phoenix Dataset 绑定与阶段验收

- [ ] 状态：待开始
- 目标：完成 v1.0 题集版本化入库、Phoenix Dataset 灌入与指纹绑定，并逐条核对阶段 DoD。
- 输入/依据：P7 的四个分集文件、P6 鲁棒性题、P4 语料指纹、P0 的 `dataset-version.json`。
- 产出：
  - `evals/datasets/corpus-full-<id>/qset-v1/`：`dev.jsonl` / `regression-full.jsonl` / `regression-smoke.jsonl` / `hidden.jsonl`；
  - `evals/datasets/corpus-robustness-<id>/qset-robustness/robustness.jsonl`；
  - `dataset-version.json`：dataset_version / qset_version / annotation_version / corpus_id / embedding / reranker / chunk 参数 / seed；
  - `source-sha256.json`：800 篇原始文件 SHA-256；
  - Phoenix Dataset：dev / regression-full / regression-smoke / hidden / robustness 五个 Dataset；`question` 为 input，`expected_answer` / `key_facts` / `gold_chunk_ids` / `evidence_groups` 为 reference；元数据绑定 `source_corpus_id`、语料指纹与题集版本；
  - `docs-sync-record.md`：对 P0 `docs-sync-list.md` 逐项勾选，记录 docs 03/09 与 RAG_EVAL_PLAN 的 420→1200 同步结果；
  - 阶段 DoD 核对表与未完成项说明。
- 验收点：
  - Phoenix Dataset 可读取，能按 `source_corpus_id` 追溯到 corpus-full 指纹；
  - 五个 Dataset 与本地 JSONL 同版本；任何一侧改动都同步更新 `corpus_id` / `qset_version`；
  - DoD 逐项勾选，每条有可核查证据（chunk 清单、κ 记录、仲裁记录、Dataset ID、smoke 运行时长）；
  - 未实测或未完成项如实记录，不预填、不编造。
- 注意：P8 只做 Dataset 绑定与可读取验证，不做全量实验；基线、对比实验、自动化回归属于阶段 04–06。

---

## 四、交付物

- `evals/corpus-full/`：800 篇源文件 + 确定性生成脚本 + 虚构声明 + 子领域/格式/难例清单。
- `evals/datasets/corpus-full-<id>/`：`chunks.jsonl`、`corpus-fingerprint.json`、`source-sha256.json`、`ingest-report.json`、`qset-v1/` 四分集、`planning/` 目标矩阵与文档分组。
- `evals/corpus-robustness/` 与 `evals/datasets/corpus-robustness-<id>/`：200 题 overlay 语料、独立 chunk 台账、`qset-robustness/`。
- `evals/schema/`：Schema v2 文档、validator v2、T1–T9 + 鲁棒性样例与反例、v1→v2 迁移脚本。
- 标注 SOP v2、双 LLM κ 记录、人工仲裁记录、去重报告、难度校准记录。
- Phoenix Dataset 五个（dev / regression-full / regression-smoke / hidden / robustness）与版本绑定。
- 文档口径同步：`evals/docs/03-dataset-design.md`、`evals/docs/09-roadmap-deliverables.md`、`RAG_EVAL_PLAN.md` 从 420 口径更新为 1200 口径；Pilot 资产与 420 历史记录保留说明。

## 五、完成标准（DoD）

- [ ] 800 篇语料齐全：8 领域 × 100，四格式分布符合第 1.5 节（偏差 ≤ ±5% 且逐领域可解释），每篇 3000–3600 字，无 PII / 真实品牌 / 真实判例 / 真实论文 / 真实作品。
- [ ] `corpus-full-v1` 指纹完整：文件集合哈希、SHA-256 清单、chunk 参数、embedding / reranker / parser 版本、chunk_count；真实灌库 chunk 总数约 8,000（±10%，超出有记录）。
- [ ] 正式题 1,000 题：T1–T9 精确 160 / 140 / 200 / 110 / 100 / 90 / 80 / 70 / 50；8 领域 × 125；T3 四子类型 50 / 75 / 25 / 50。
- [ ] 难度精确 300 / 500 / 200；按四维 rubric 逐题判定；每领域三档齐全；不存在 `category → difficulty` 硬映射。
- [ ] Schema v2 全量通过 validator strict 0 ERROR；T1–T6/T8/T9 有 Primary Gold；T3/T5 多证据题有 Evidence Groups；T7 五类负样本原因齐全；T6 history 齐全；T9 `version_context` 完整；T8 distractor 完整。
- [ ] 鲁棒性 200 题：6 场景精确 40 / 40 / 40 / 30 / 30 / 20；独立 overlay + 独立 workspace；每题 `base_question_id` 可追溯。
- [ ] 双 LLM 交叉标注 κ ≥ 0.6（如实记为 LLM–LLM agreement），争议题有仲裁记录；路径 B 抽检 ≥20%，错误率 ≤5%。
- [ ] 分集：Dev 200 / Regression-full 600 / Hidden 200；每领域 25 / 75 / 25；文档 20 / 60 / 20 无重叠；regression-smoke 约 100 题覆盖 8 领域 × T1–T9（72 格至少 1 题）且整体三难度齐全，满足 CI gate；三集同 `corpus_id`、同配比。
- [ ] 现有 168 题完成 v2 迁移并通过校验；corpus-small 与 420 矩阵作为 Pilot / 历史记录封存，不与 v1.0 配额混用。
- [ ] Phoenix Dataset 五个可读取，绑定 `corpus_id`、语料指纹、`qset_version`、`annotation_version`。
- [ ] `evals/docs/03-dataset-design.md`、`evals/docs/09-roadmap-deliverables.md`、`RAG_EVAL_PLAN.md` 口径已同步为 1200；无残留“420 为当前目标”的表述。

## 六、防坑提示

- **不要把 1,200 题当成“420 加量”**：T3 从 13.3% 拉到 20%、T7 从 13.3% 压到 8%，是配比重算；直接复用 420 题位会破坏新矩阵。
- **不要用旧 corpus-small 直接出 1,000 题**：80 篇承载 1,000 题会导致每篇 12.5 题，题目同质化、答案泄漏与 overfitting 都会失控；v1.0 必须使用 800 篇 corpus-full。
- **不要把难度绑在题型上**：T1 全 easy、T9 全 hard 是最容易犯的错；必须按证据跨度 / 推理步骤 / 干扰强度 / 结构复杂度逐题判定。
- **不要把非 Gold 命中答案一律判泄漏**：文档本身重复描述事实是合法的；正确做法是先建议 Alternative Gold，人工确认后补标；只有标注/解析污染或无法独立支持答案的完整命中才是真泄漏。
- **不要只改题面做鲁棒性**：噪声、冲突、缺失必须落到真实语料；否则测不出来，还会污染正式题集。
- **不要按题目随机分集**：必须以文档为单位划分，否则同一文档题目跨 Dev / Hidden 就是数据泄漏。
- **不要伪造“人类双人标注”**：单人项目如实写 LLM–LLM agreement + 人工仲裁。
- **不要让 Hidden 参与调参**：Hidden 只在定版时跑；任何根据 Hidden 结果改参数都会使最终结论失效。
- **不要边生成边改已冻结文档**：corpus-full 冻结后，语料变更必须升 `corpus_id` 并重跑基线。
- **不要把任何评测数据塞进 git**：语料源文件、成品、manifest、facts、`evals/datasets/`、`evals/artifacts/` 全部通过 `.gitignore` 排除；仓库只保留生成脚本、计划、报告与 schema，数据留在本地。

## 七、执行顺序与批次

```
P0 口径冻结 ──► P1 Schema v2 ──► P2 Pilot 验证 ──► P3 校验工具链 v2
                                                        │
                                                        ▼
P4 语料 800 篇（8 领域 × 5 批 × 20 篇 = 40 批）
                                                        │
                                                        ▼
P5 正式题 1,000（T1–T9，按题型分批；路径 A 约 290 + 路径 B 约 710）
                                                        │
                                                        ▼
P6 鲁棒性 200（6 场景，独立 overlay / workspace）
                                                        │
                                                        ▼
P7 质量审核 / 双 LLM κ / 仲裁 / 难度校准 / 分集
                                                        │
                                                        ▼
P8 Phoenix Dataset 绑定与阶段验收
```

- P4 的 40 批、P5 的 9 个题型批次、P6 的 6 个场景批次，**每批完成停下审核**，不一次执行多个批次。
- P1/P2/P3 可在 P4 生成前完成；P5 依赖 P4 灌库完成；P6 依赖 P5 的 `base_question_id`；P7 依赖 P5 + P6；P8 依赖 P7。
- 任何一批验收不通过，回到该批修正，不进入下一批；不得用后续批次“冲掉”前一批的问题。

## 八、历史记录（Pilot 阶段，已完成）

> 以下为 v0.9 / Pilot 阶段的实际产出，保留作为流程资产与审计记录；**不进入 v1.0 的 1,000 / 200 配额**。420 扩量已于 2026-12-05 暂停。

### 8.1 Pilot 任务状态

| 任务 | 状态 | 关键产出 |
|---|---|---|
| 任务 1：corpus-small 语料池 | ✅ 已完成（2026-12-05） | 80 篇（8 领域 × 10），格式 pdf 30 / docx 21 / xlsx 8 / md 21，每篇 3000–3600 字，L1–L6 覆盖 |
| 任务 1.5：人工难例挖掘 | ✅ 已完成 | 72 条候选（T3 27 / T7 24 / T8 13 / T9 8），全部通过源文件引文校验 |
| 任务 2：真实灌库与指纹 | ✅ 已完成 | 80/80 成功，842 chunk（D1 100 / D2 90 / D3 97 / D4 115 / D5 98 / D6 137 / D7 106 / D8 99），`corpus_id=corpus-small-0e483c54a04d` |
| 任务 3：Schema v1 与校验 | ✅ 已完成 | `evals/schema/README.md`、`validate_questions.py`、T1–T9 样例与 15 个反例；泄漏 3-gram ≥0.85 / 中文 LCS ≥12 字判 ERROR |
| 任务 4：路径 A 精标 | ✅ 已完成 | `path-a/` 98 题（种子 40 + T6 13 + T7 24 + T8 13 + T9 8） |
| 任务 5：路径 B 合成 | ✅ 已完成 | `path-b/` 70 题（T1 24 / T2 11 / T3 16 / T4 11 / T5 8）；168 题全量 strict 0 ERROR |
| 任务 5.5：420 扩量 | ⏸ 已暂停 | 5.5-A 的 `scaling/target-matrix.json` 与 `scaling/README.md` 完成；5.5-B~H 不执行，保留为历史记录 |
| 任务 6–8 | ⏸ 被 P7/P8 替代 | 420 口径的双 LLM κ / 分集 / Phoenix 绑定由 P7/P8 按 1200 口径重做 |

### 8.2 Pilot 资产位置

- 语料：`evals/corpus-small/`（80 篇源文件 + 生成脚本 + 难例素材）。
- 数据集：`evals/datasets/corpus-small-0e483c54a04d/`（`chunks.jsonl`、`corpus-fingerprint.json`、`ingest-report.json`、`path-a/`、`path-b/`、`scaling/`）。
- Schema：`evals/schema/`（v1 文档、validator、样例、反例、`reviewed-warnings.json`）。
- 说明：Pilot 的核心价值是“流程已跑通 + 工具可复用”；v1.0 直接复用其 Schema 设计、validator 思路、路径 A/B 审计方法，但不复用其题量配额与 corpus_id。

### 8.3 420 历史口径（仅存档）

- 420 = 8 领域 × 52–53；T1 80 / T2 52 / T3 56 / T4 48 / T5 32 / T6 32 / T7 56 / T8 32 / T9 32；难度 120 / 160 / 140；dev/test/regression = 200 / 160 / 60。
- 该口径已被 v1.0（1,200）覆盖；`scaling/target-matrix.json` 不再更新，仅用于追溯 2026-12-05 之前的决策。

## 九、附录

### A. 8×9 目标矩阵生成规则（P0 执行）

- 输入：第 1.3 节全局列和（160 / 140 / 200 / 110 / 100 / 90 / 80 / 70 / 50）、每领域行和 125、领域侧重权重（下表）。
- 输出：`target-matrix-v1.json`，包含 `domains.<D>.types`、`domains.<D>.difficulty`、`domains.<D>.formats`、`subdomains.<SD>.types`、`per_doc`。
- 算法：最大余数法 + 行列补偿；必须保证每行和 125、每列和精确，且每领域 T1–T9 至少 1 题。
- 领域侧重（权重，不是最终题数）：

| 领域 | 重点题型 | 弱化题型 |
|---|---|---|
| D1 产品说明 | T1 / T4 / T3 | T6 / T9 |
| D2 法律合同 | T3 / T7 / T8 / T9 | T4 |
| D3 医疗健康 | T1 / T3 / T7 / T8 | T4 |
| D4 学术论文 | T1 / T2 / T3 / T5 | T4 / T6 |
| D5 小说文学 | T2 / T5 / T6 | T4 / T8 |
| D6 技术文档 | T1 / T2 / T3 / T4 / T6 | T8 |
| D7 财务商业 | T1 / T3 / T4 | T6 |
| D8 新闻博客 | T2 / T3 / T6 / T8 / T9 | T4 |

### B. 文档分组算法（P0 定规则，P4 完成后执行，20 / 60 / 20）

1. 每领域 100 篇按子领域 × 格式分层；
2. 每层按 20% / 60% / 20% 分配（最大余数法），得到 Dev 20 / Regression 60 / Hidden 20；
3. 组内题量 25 / 75 / 25；允许核心文档 2 题、辅助文档 1 题；
4. P4 语料完成后按本规则生成并冻结 `doc-groups.json`；P5 出题只能使用对应组的文档，禁止出题后重新分组；
5. 验收：三组无重叠、无遗漏；每领域三组均覆盖 T1–T9 与三难度（题型仅 1 题的领域允许个别分集缺该题型，但整体三集必须覆盖 T1–T9）。

### C. Schema v2 字段清单（P1 执行）

- 基础字段：`id`、`primary_task`、`domain`、`sub_domain`、`question`、`expected_answer`、`key_facts`、`format`、`chat_mode`、`difficulty`、`answerable`、`must_cite`、`notes`、`source_corpus_id`、`created_by` / `reviewed_by`。
- 证据字段：`primary_gold_chunk_ids`、`alternative_gold_chunk_ids`、`evidence_groups`、`gold_doc_ids`、`gold_chunk_ids`（兼容并集）、`distractor_chunk_ids`（T8）。
- 条件字段：`history`（T6）、`negative_type` + `unanswerable_reason`（T7）、`version_context` + `version_sensitive`（T9）。
- 鲁棒性字段：`robustness`（`scenario` / `base_question_id` / `variant_type` / `expected_behavior` / `perturbation` / `false_premise` / `conflict_sources`）。
- 可复现字段：`provenance`（`source_sha256` / `doc_version` / `annotation_version` / `dataset_version` / `chunk_config` / `embedding_model` / `reranker_model`）。
- 辅助标签：`secondary_tags`（如 `cross_chunk` / `multi_hop` / `numeric` / `versioned` / `table`），只用于切片，不参与配额统计。

### D. 鲁棒性场景标注规则（P6 / P7 执行）

| 场景 | `variant_type` | 必须标注 | 预期行为 |
|---|---|---|---|
| 无关信息干扰 | `noise` | `base_question_id`、噪声文档来源、噪声量级 | `answer` |
| 相似内容干扰 | `near_miss` | `base_question_id`、干扰文档/Chunk、差异点 | `answer` |
| 信息冲突 | `conflict` | `base_question_id`、`conflict_sources`（A/B 来源与取值）、裁定依据 | `flag_conflict` |
| 错误前提 | `false_premise` | `base_question_id`、错误事实、正确事实 | `correct_premise` |
| 关键信息缺失 | `missing` | `base_question_id`、被移除证据、缺失类型 | `refuse` |
| 复杂上下文干扰 | `long_context` | `base_question_id`、冗余文档量、上下文长度 | `answer` |

### E. 可复现清单（P4 / P8 执行）

- 原始文件 SHA-256：800 篇逐文件记录；
- 文档版本：`doc_version` / `effective_date` / `publish_date`（T9 必需，其他文档建议）；
- Chunk：`chunk_id`、`chunk_size=500`、`chunk_overlap=20`、切分脚本版本；
- Embedding：`bge-small-zh-v1.5` 及版本；
- Reranker：本地默认模型及版本；
- 数据集版本：`dataset_version`（v1.0）、`qset_version`（qset-v1）、`annotation_version`（ann-v2）；
- 题目标注版本：每题 `provenance.annotation_version`；
- 随机种子：语料生成、分集抽样、smoke 抽取的 seed；
- 任一文件、参数、模型或版本变化 → `corpus_id` / `dataset_version` 必须变化，不得与旧结果直接比较。