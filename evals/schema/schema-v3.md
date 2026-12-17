# Schema v3 规范（formal-v3.0 正式版）

> 所属：[阶段 03 正式计划](../plan/03-dataset-construction.md) ｜ 任务：正式 P1
> 状态：**正式生效（`schema_version=v3-formal`，2026-12-17 由 V3-P1 的 `schema-v3-pilot` 正式化）**。适用于 `dataset_version=formal-v3.0`：语料 `corpus-full-v2` 400 篇、正式题 200（8 领域 × 25）+ 鲁棒性题 40。旧 Schema v1/v2 与 pilot 样例已删除；v3-pilot 仅留存于 git 历史与归档报告，不再维护双 Schema。

---

## 1. 定位与设计目标

Schema v3 服务于 formal-v3.0（200 道正式题 + 40 道鲁棒性题）。证据链不再保存摘录 `quote`，而是**直接以 chunk 原文为准**：事实跨 chunk 属于正常情况，允许引用相邻 chunk，由 judge 直接读取证据 chunk 全文。

```
源文档 chunk 原文（chunk_id + 可选相邻 support_chunk_ids）
   └── 知识卡 claim（结构化 subject/predicate/object + chunk 绑定）
          └── 题目（claim_ids + gold/evidence chunk 集合 + 结构化 key_facts 评分点）
                 └── 评分 / Phoenix Dataset（judge 直接读 chunk 全文）
```

**不变量：**

1. 每个非 T7 题必须能通过 `claim_ids` 回溯到知识卡 claim，并通过 `gold_chunk_ids`（含跨 chunk 的相邻 chunk）回溯到 chunk 原文；
2. **不设 `claim.quote` 与题目 `evidence_quotes` 字段**（残留会被 validator 判 ERROR）；证据以 chunk 原文为准；
3. `key_facts` 是结构化原子评分点 `{fact_id, text, required, evidence_chunk_ids, derivation?}`：非 T7 至少 1 条 `required=true`；T7 为空数组；
4. 每个非 T7 的 key_fact 必须被其 `evidence_chunk_ids` 对应 chunk 原文支撑（数字可追溯，推导型需提供 `derivation`），且每个 required key_fact 必须被 `expected_answer` 覆盖；`expected_answer` 中的数字必须能在 gold chunk 原文中找到或推导；
5. 事实跨 chunk 时：claim 用 `support_chunk_ids` 记录相邻 chunk；题目把该相邻 chunk 纳入 `gold_chunk_ids`；judge 直接读连续 chunk 原文；
6. 每题只能有一个 `primary_task`，配额统计以它为准；T7 不伪造证据（gold / claim / key_facts 均为空）。

---

## 2. 知识卡 Schema `knowledge-v1`

知识卡按文档产出，一份 JSON 对应一篇文档，路径约定 `evals/corpus-full/knowledge/<doc_id>.json`。

### 2.1 顶层结构

```json
{
  "schema_version": "knowledge-v1",
  "doc": { "...文档级字段..." },
  "claims": [ { "...claim级字段..." } ]
}
```

### 2.2 文档级字段 `doc`

| 字段 | 类型 | 必填 | 约束与说明 |
|---|---|---|---|
| `doc_id` | string | ✅ | 必须是 corpus-full 的文档 ID，如 `d1-001` |
| `title` | string | ✅ | 文档完整标题（与 manifest 一致） |
| `domain` | enum(D1–D8) | ✅ | 顶层领域 |
| `sub_domain` | string | ✅ | 必须以 `{domain}.` 开头 |
| `format` | enum(pdf,docx,xlsx,md) | ✅ | 源文档格式 |
| `doc_version` | string | ✅ | 文档版本；无版本信息写 `n/a`，不得编造 |
| `summary` | string | ✅ | 2–4 句文档主题摘要，至少 20 字 |
| `topics` | string[] | ✅ | 文档主题词，至少 1 条 |
| `entities` | object[] | ✅ | 实体列表，至少 1 条；`{name, type, aliases}`，`type` ∈ `product / organization / person / location / publication / term / other` |
| `temporal` | object | ✅ | 时间/版本信息，字段 `publish_date` / `effective_date` / `supersedes` / `time_scope`，均为字符串；未知写 `not-stated` |
| `sections` | object[] | ✅ | 章节结构，至少 1 条；`{heading, chunk_ids}`，`chunk_ids` 必须属于该文档 |

### 2.3 claim 级字段

| 字段 | 类型 | 必填 | 约束与说明 |
|---|---|---|---|
| `claim_id` | string | ✅ | 格式 `{doc_id}-c{3位序号}`，如 `d1-001-c001`；文档内唯一 |
| `doc_id` | string | ✅ | 必须等于 `doc.doc_id` |
| `chunk_id` | string | ✅ | 必须是该文档真实 chunk（主证据 chunk） |
| `support_chunk_ids` | string[] | 否 | 跨 chunk 事实的相邻 `chunk_id` 列表；必须属于同一文档、不重复、不包含主 `chunk_id`；证据集合 = `{chunk_id} ∪ support_chunk_ids` |
| `claim_type` | enum | ✅ | `fact / numeric / definition / relation / temporal / procedure / summary / other` |
| `section` | string | ✅ | 所属章节标题；无法定位写 `n/a` |
| `subject` | string | ✅ | 主语 / 实体 |
| `predicate` | string | ✅ | 谓词 / 属性名，必须完整，不得截断或残句 |
| `object` | string | ✅ | 宾语 / 取值；数值必须保留原单位 |
| `normalized` | object | 否 | `{value, unit}`，仅数值型 claim 使用；不得与原值矛盾 |
| `confidence` | enum | ✅ | `high / medium / low` |
| `notes` | string | 否 | 歧义、易错点说明 |

> `quote` 字段已于 2026-12-17 移除；knowledge_schema / validator 会对残留 `quote` 报 `deprecated_field`。

### 2.4 证据口径（chunk 级）

1. **以原文为准**：claim 的 `subject / predicate / object` 所表达的事实必须能在 `chunk_id` 对应 `chunk.text` 原文（剥离 `<document_metadata>` 后）中找到依据；
2. **跨 chunk 是常态**：事实跨两个 chunk 时，用 `support_chunk_ids` 记录相邻 chunk（通常前一个/后一个），不得因此丢弃 claim；
3. **数字与实体**：`object` 中的阿拉伯数字（去千分位/空白归一化后）必须出现在所绑定 chunk（含 support）原文数字串中；中文数字或单位换算走语义/人工抽检；
4. **不跨文档**：`support_chunk_ids` 只能来自同一文档；
5. **不摘录**：不再要求/保存任何 quote 连续片段。

---

## 3. 题目 Schema v3-formal

采用 JSONL，每行一题；文件按题型分 `t1.jsonl … t9.jsonl`。

### 3.1 基础字段

| 字段 | 类型 | 必填 | 取值约束与说明 |
|---|---|---|---|
| `id` | string | ✅ | 全局唯一；不得含空白；建议 `v3-t{1-9}-d{1-8}-{4位序号}` |
| `schema_version` | string | ✅ | 固定 `v3-formal` |
| `primary_task` | enum(T1–T9) | ✅ | 主任务类型；配额统计以此为准 |
| `secondary_tags` | string[] | 否 | `cross_chunk / multi_hop / numeric / versioned / table` 等切片标签 |
| `domain` | enum(D1–D8) | ✅ | 顶层领域 |
| `sub_domain` | string | ✅ | 必须以 `{domain}.` 开头 |
| `question` | string | ✅ | 用户提问原文，非空 |
| `expected_answer` | string | ✅ | 标准答案，覆盖全部 required key_facts |
| `key_facts` | object[] | ✅ | **结构化原子评分点**；非 T7 至少 1 条，T7 必须为空数组 |
| `format` | enum(pdf,docx,xlsx,md) | ✅ | 题目的 gold 文档格式 |
| `chat_mode` | enum(chat,query) | ✅ | T6 必须为 `chat` |
| `difficulty` | enum(easy,medium,hard) | ✅ | 按四维 rubric 判定，不按题型硬映射 |
| `answerable` | boolean | ✅ | T7 必须为 `false`；其余为 `true` |
| `must_cite` | boolean | 建议 | 是否要求给出引用 |
| `notes` | string | 否 | 易错点、干扰说明 |
| `source_corpus_id` | string | ✅ | 语料指纹 ID（P2 灌库冻结后生成的新 `corpus_id`，如 `corpus-full-v2-<hash>`；不得复用旧 `corpus-full-380f44b069fc`） |
| `created_by` / `reviewed_by` | string | ✅ | 生成器 / 复核者，非空 |
| `suite` | enum(formal, robustness) | 否 | 缺省 `formal`；`robustness` 表示独立鲁棒性 Suite 题，必须填写 3.6 鲁棒性字段 |

`key_facts` 每条对象：

| 字段 | 类型 | 必填 | 约束与说明 |
|---|---|---|---|
| `fact_id` | string | ✅ | 题内唯一，如 `kf-1` |
| `text` | string | ✅ | 原子事实/评分点文本；保留原文数字、单位、版本号、实体名 |
| `required` | boolean | ✅ | 主答案必须覆盖的评分点；非 T7 至少 1 条为 true |
| `evidence_chunk_ids` | string[] | ✅ | 支撑该 key_fact 的证据 chunk；非 T7 至少 1 个，且必须在题目 `gold_chunk_ids` 内；T7 无 |
| `derivation` | string / null | 否 | 推导型事实（计算/比较结论）的算式或推导说明；存在时允许事实数字由证据 chunk 数字推导 |

### 3.2 溯源字段（v3 新增）

| 字段 | 类型 | 必填 | 约束与说明 |
|---|---|---|---|
| `claim_ids` | string[] | ✅ | 支撑题目的知识卡 claim ID 列表；非 T7 至少 1 条，T7 必须为空 |
| `generation_channel` | enum(script,llm) | ✅ | `script` = 脚本组题；`llm` = LLM 出题 |
| `generation_prompt` | string | 否 | 生成该题使用的 prompt 文件名/版本（如 `question-t2.v1`、`script-template-v1`），用于追溯 |

> 题目 **不再包含 `evidence_quotes`**；它已被 `gold_chunk_ids` + `key_facts[].evidence_chunk_ids` 取代。若记录残留 `evidence_quotes`，validator 报 `deprecated_field` / `unknown_field`。

`generation_channel` 与题型绑定：

| 题型 | 通道 | 说明 |
|---|---|---|
| T1 | `script` | 知识卡 claim → 脚本模板组题面 |
| T4 | `script` | 知识卡数值 claim → 脚本计算与组题 |
| T2/T3/T5/T6/T7/T8/T9 | `llm` | LLM 基于知识卡出题 |

### 3.3 证据字段

| 字段 | 类型 | 必填 | 取值约束与说明 |
|---|---|---|---|
| `gold_doc_ids` | string[] | ✅ | 支撑答案的文档；T7 为空 |
| `primary_gold_chunk_ids` | string[] | ✅ | 主要证据 chunk；T7 为空 |
| `alternative_gold_chunk_ids` | string[] | 否 | 可独立支持答案的替代证据 |
| `evidence_groups` | object[] | 条件（T3 必填） | `{group_id, role: alternative / complementary, chunk_ids, required}` |
| `gold_chunk_ids` | string[] | 兼容 | 必须等于 `primary ∪ alternative`（若填写） |
| `distractor_chunk_ids` | string[] | 条件（T8 必填） | 真实干扰 chunk，不得与 Gold 重叠 |

Evidence Groups 闭合规则（同 v2）：

1. `group_id` 题内唯一；`role` ∈ {`alternative`, `complementary`}；
2. `chunk_ids` 非空且全部存在于 corpus；
3. `chunk_ids` 必须落在 `primary_gold_chunk_ids ∪ alternative_gold_chunk_ids` 内；
4. T3 必须至少 1 组；T5 多证据时可选；其他题型不得填写非空证据组。

**跨 chunk 口径：**

- 事实跨 chunk 时，claim 的 `support_chunk_ids` 对应相邻 chunk 必须纳入题目 gold chunk 集合；
- judge-question / judge-answer 读取 **证据 chunk 全文**；跨 chunk 题目读取相邻 chunk 的完整原文，不需要摘录 quote；
- 题目 `gold_chunk_ids` 上限仍为 6 个（primary + alternative），跨 chunk 题通常 2–4 个。

### 3.4 条件字段

| 字段 | 类型 | 条件 | 约束与说明 |
|---|---|---|---|
| `history` | object[] | T6 必填 | 2–3 轮前置对话（4–6 条消息），user 开始、交替、assistant 结尾 |
| `negative_type` | enum | T7 必填 | `absolute / near_miss / temporal / entity_absent / out_of_scope` |
| `unanswerable_reason` | string | T7 必填 | 说明为什么语料无法回答 |
| `version_context` | object | T9 必填 | `{doc_version, effective_date, publish_date, supersedes, question_time_scope}` 五字段均非空；日期允许 `YYYY-MM-DD / YYYY-MM / not-stated` |
| `version_sensitive` | boolean | 所有题必填 | T9 必须为 `true` |

### 3.5 可复现字段 `provenance`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `source_sha256` | string | ✅ | 单 gold 文档 = 文件 SHA-256；多 gold 文档 = 按 doc_id 排序后 `\|` 拼接再 SHA-256；T7 允许空字符串 |
| `doc_version` | string | ✅ | 文档版本；无版本写 `n/a` |
| `annotation_version` | string | ✅ | 固定 `ann-v3` |
| `dataset_version` | string | ✅ | 固定 `formal-v3.0` |
| `chunk_config` | string | ✅ | `500/20` |
| `embedding_model` | string | ✅ | `Xenova/bge-small-zh-v1.5` |
| `reranker_model` | string | ✅ | `Xenova/ms-marco-MiniLM-L-6-v2` |

### 3.5.1 `near_miss_review`（T7 `negative_type=near_miss` 必填）

`near_miss` 必须完成类别语义复核（避免问题本身可由类别常识推断出答案却被标为不可答），复核记录结构化保存：

| 字段 | 类型 | 必填 | 约束 |
|---|---|---|---|
| `reviewed_by` | string | ✅ | 复核者/复核流程标识，非空 |
| `reviewed_at` | string | ✅ | `YYYY-MM-DD` |
| `category_check` | string | ✅ | 类别语义复核说明（例如“问题问 X，语料仅有 Y，无类别可推断答案”） |
| `missing_evidence` | string | ✅ | 明确缺少的关键证据 |
| `conclusion` | enum | ✅ | `confirmed_unanswerable / replaced / revised` |

非 T7 或 T7 非 near_miss 携带 `near_miss_review` 判 ERROR（`near_miss_review_invalid_scope`）。

### 3.6 鲁棒性字段（`suite=robustness` 专用）

| 字段 | 类型 | 必填条件 | 约束与说明 |
|---|---|---|---|
| `suite` | enum(formal, robustness) | 鲁棒性题必填 | 固定 `robustness`；缺省为 `formal`。鲁棒性字段出现在 `formal` 题上判 `robustness_fields_on_formal` |
| `scenario` | enum | ✅ | 6 场景之一，见下表 |
| `base_question_id` | string | ✅ | 指向冻结后的正式题 `id`，可追溯 |
| `variant_type` | string | ✅ | 变体类型标记（如 `chunk_removed` / `strong_distractor` / `false_premise_v1`），非空 |
| `expected_behavior` | enum | ✅ | `refuse / flag_false_premise / flag_conflict / answer_with_caveat / answer_grounded / answer_current_version` |
| `perturbation` | object | 条件 | `{type, description, target_chunk_ids?}`；`missing_evidence` 必须提供且 `target_chunk_ids` 非空；`partial_evidence` 必须提供 |
| `false_premise` | string | 条件 | `false_premise` 场景必填，写明错误前提 |
| `conflict_sources` | string[] | 条件 | `conflicting_sources` / `version_conflict` 场景必填，列出冲突来源 chunk 或 doc ID |

| `scenario` | 含义 | 额外必填 |
|---|---|---|
| `missing_evidence` | 关键证据被移除/知识库缺失该证据 | `perturbation`（含非空 `target_chunk_ids`） |
| `false_premise` | 问题包含错误前提 | `false_premise` |
| `conflicting_sources` | 检索上下文/文档存在互相冲突的信息 | `conflict_sources` |
| `distractor_noise` | 注入强相似干扰信息 | —（建议填 `perturbation` 说明） |
| `version_conflict` | 新旧版本并存/版本不可得导致冲突 | `conflict_sources` |
| `partial_evidence` | 只召回部分证据/上下文不完整 | `perturbation` |

鲁棒性题仍满足正式题的基础结构（`primary_task`、`key_facts`、`gold_*`、`provenance` 等）；`suite=robustness` 不计入正式 200 题配额，独立存于 `qset-robustness/` 与独立 workspace。


---

## 4. T1–T9 条件约束矩阵

| 条件项 | T1 | T2 | T3 | T4 | T5 | T6 | T7 | T8 | T9 |
|---|---|---|---|---|---|---|---|---|---|
| `gold_doc_ids` | 必填 | 必填 | 必填 | 必填 | 必填 | 必填 | **空** | 必填 | 必填 |
| `primary_gold_chunk_ids` | 必填 | 必填 | **≥2** | 必填 | 必填 | 必填 | **空** | 必填 | 必填 |
| `claim_ids` | ≥1 | ≥1 | **≥2** | ≥1 | ≥1 | ≥1 | **空** | ≥1 | ≥1 |
| `key_facts` | ≥1 结构化评分点 | ≥1 | ≥1（跨 ≥2 chunk 证据） | ≥1 | ≥1（多要点） | ≥1 | **空** | ≥1 | ≥1 |
| `key_facts[].evidence_chunk_ids` | 非空 | 非空 | 跨 ≥2 chunk | 非空 | 非空（多 chunk） | 非空 | — | 非空 | 非空 |
| `evidence_groups` | — | — | **≥1 组** | — | 可选 | — | — | — | — |
| `distractor_chunk_ids` | — | — | — | — | — | — | — | **≥1** | — |
| `answerable` | true | true | true | true | true | true | **false** | true | true |
| `history` | — | — | — | — | — | **2–3 轮** | — | — | — |
| `negative_type` / `unanswerable_reason` | — | — | — | — | — | — | **必填** | — | — |
| `version_context` | — | — | — | — | — | — | — | — | **五字段** |
| `version_sensitive` | 必填 | 必填 | 必填 | 必填 | 必填 | 必填 | 必填 | 必填 | **true** |
| `generation_channel` | **script** | llm | llm | **script** | llm | llm | llm | llm | llm |
| `near_miss_review` | — | — | — | — | — | — | **near_miss 必填** | — | — |
| 题型语义（P5 语义门） | 单点事实 + **范围/版本/型号限定（`t1_scope_ambiguous`）** | 同义改写、题干不含证据关键词 | 跨 chunk/文档证据整合 | 表格/数值计算且可复核 | 覆盖关键事实、非属性拼接 | 末轮依赖历史指代 | 全语料确无答案 + near_miss 类别复核 | 干扰有真实来源 | 旧值真实存在、取当前版本 |

> 不再有 `evidence_quotes` 行/字段；题目证据统一由 `gold_chunk_ids` 与 `key_facts[].evidence_chunk_ids` 表达。

---

## 5. 校验规则

### 5.1 结构级 ERROR（`validate_questions_v3.py`）

| rule | 触发条件 |
|---|---|
| `invalid_json` / `not_object` | 行不是合法 JSON 对象 |
| `unknown_field` / `missing_field` / `empty_field` | 字段漂移 / 缺必填 / 字符串为空 |
| `deprecated_field` | 记录或 claim 残留已废弃的 `evidence_quotes` / `quote` 字段 |
| `invalid_type` / `invalid_enum` | 类型或枚举非法 |
| `invalid_id` / `duplicate_id` | id 含空白或非法字符 / 跨文件重复 |
| `schema_version_mismatch` | `schema_version` 不是 `v3-formal` |
| `sub_domain_prefix` | `sub_domain` 未以 `{domain}.` 开头 |
| `empty_key_facts` / `key_fact_invalid` / `key_fact_duplicate_id` / `key_fact_no_required` | key_facts 为空 / 元素不是合法对象（含未知字段、缺字段、evidence_chunk_ids 为空或类型错误） / fact_id 重复 / 非 T7 无 required=true |
| `key_fact_unknown_chunk` | `key_facts[].evidence_chunk_ids` 引用了台账中不存在的 chunk |
| `missing_gold_doc` / `missing_primary_gold` | 非 T7 未标注 gold doc / primary chunk |
| `unknown_gold_doc` / `unknown_gold_chunk` | gold 在 chunk 台账中不存在 |
| `gold_doc_chunk_mismatch` | gold chunk 所属文档不在 `gold_doc_ids` 中 |
| `gold_chunk_too_many` | primary + alternative 超过 6 个 |
| `gold_union_mismatch` | `gold_chunk_ids` 不等于 primary ∪ alternative |
| `t3_missing_evidence_groups` / `evidence_groups_on_non_t3_t5` | T3 缺证据组 / 非 T3/T5 填了非空证据组 |
| `t3_insufficient_evidence` | T3 的 claim 少于 2 条或 primary gold chunk 少于 2 个 |
| `evidence_group_invalid` / `evidence_group_duplicate_id` / `evidence_group_unknown_chunk` / `evidence_group_not_closed` | 证据组结构、ID、chunk 存在性与闭合性非法 |
| `missing_claim_ids` / `claim_ids_on_t7` | 非 T7 无 claim_ids / T7 带 claim_ids |
| `claim_id_format` / `duplicate_claim_id` | claim_id 不符合 `{doc_id}-cNNN` / 题内重复 |
| `generation_channel_mismatch` | T1/T4 非 `script` 或 T2/T3/T5–T9 非 `llm` |
| `t7_answerable` / `non_t7_answerable` | T7 的 answerable 不为 false / 非 T7 不为 true |
| `t7_gold_present` | T7 标注了 gold / claim / key_facts |
| `t7_key_facts_present` | T7 的 key_facts 非空 |
| `t7_missing_negative_type` / `t7_missing_reason` | T7 缺 negative_type / unanswerable_reason |
| `negative_type_on_non_t7` / `unanswerable_reason_on_non_t7` | 非 T7 填写 T7 专属字段 |
| `t6_missing_history` / `t6_invalid_history` / `t6_history_rounds` / `t6_chat_mode` | T6 history 缺失、结构非法、轮次不在 2–3 轮或 chat_mode 不是 chat |
| `t9_not_version_sensitive` / `t9_missing_version_context` / `t9_invalid_version_context` | T9 版本字段不完整或非法 |
| `version_context_on_non_t9` | 非 T9 填写 version_context |
| `t8_missing_distractor` / `distractor_on_non_t8` / `unknown_distractor_chunk` / `distractor_overlap_gold` | T8 干扰项缺失或非法 |
| `provenance_missing` / `provenance_invalid` / `provenance_source_sha256_invalid` | provenance 缺失 / 字段不完整或 `dataset_version != formal-v3.0` / source_sha256 非 64 位十六进制或非空 |
| `robustness_fields_on_formal` | `suite != robustness` 却填写鲁棒性字段 |
| `robustness_missing_requirement` / `robustness_invalid_field` | 鲁棒性题缺少必填字段/场景必填项，或枚举/格式非法 |
| `near_miss_review_invalid_scope` | 非 T7 near_miss 填写 `near_miss_review` |
| `corpus_not_found` | `source_corpus_id` 对应的 `chunks.jsonl` 不存在 |

### 5.2 质量门（确定性规则）

| rule | 级别 | 检查 |
|---|---|---|
| `claim_missing` | ERROR | `claim_ids` 必须存在于 `--knowledge-dir` 的知识卡中 |
| `claim_doc_not_gold` | ERROR | claim 所属 `doc_id` 必须在 `gold_doc_ids` 中 |
| `claim_chunk_not_gold` | ERROR | claim 的 `chunk_id` 必须在 primary ∪ alternative gold chunk 中 |
| `claim_support_chunk_not_gold` | ERROR | claim 的 `support_chunk_ids` 必须全部在 gold chunk 池中（跨 chunk 相邻 chunk 已纳入） |
| `key_fact_unknown_chunk` | ERROR | `key_facts[].evidence_chunk_ids` 引用的 chunk 不存在 |
| `key_fact_chunk_not_gold` | ERROR | `key_facts[].evidence_chunk_ids` 必须在本题 gold chunk 池内 |
| `key_fact_chunk_support` | ERROR | 每个 key_fact 必须被其 `evidence_chunk_ids` 对应 chunk 原文支撑：数字在原文可查（数字串子串匹配兼容表格粘连，或可由 chunk 数字推导且提供 `derivation`）；文本 2-gram 覆盖率 ≥ 阈值（默认 0.5）；英文原文 + 中文 key_fact 视为翻译放行 |
| `key_fact_expected_answer_missing` | ERROR | 每个 `required=true` 的 key_fact 必须被 `expected_answer` 覆盖（数字可追溯 + 字符 2-gram ≥ 阈值，默认 0.5） |
| `expected_answer_ungrounded` | ERROR | `expected_answer` 中的每个数字必须能在 gold chunk 原文中找到，或可由其数字推导；T7 跳过 |
| `version_sensitive_mismatch` | ERROR | `secondary_tags` 含 `versioned`，或题干出现 ≥2 个不同版本号（如 `v2.0` / `v2.1`）时，`version_sensitive` 必须为 `true` |
| `t7_negative_scope_missing` | ERROR | T7 必须在 `--t7-report` 中有对应记录 |
| `t7_negative_scope_incomplete` | ERROR | T7 检索记录必须含 `query_terms`、`scope=all_chunks`、有效 `total_chunks`，且 `corpus_id` 与题目一致 |
| `t7_negative_scope_hit` | ERROR | T7 检索命中数必须为 0；否则不得标记为无答案 |

**T7 检索报告契约：**

```json
{
  "corpus_id": "corpus-full-v2-<hash>",
  "source": "evals/datasets/<corpus_id>/chunks.jsonl",
  "checked_at": "2026-12-17",
  "method": "keyword_grep_all_chunks",
  "total_chunks": 4312,
  "checks": [
    {
      "id": "v3-t7-d1-0001",
      "query_terms": ["地暖", "多联机"],
      "scope": "all_chunks",
      "hits": 0,
      "conclusion": "全语料 0 命中，可判定为无答案负样本"
    }
  ]
}
```

**P5 语义门（`validate_questions_v3.py`，确定性启发式）：**

| rule | 级别 | 检查 |
|---|---|---|
| `claim_chunk_support` | ERROR | 题目引用的 claim 的 `object` 数字/文本必须由 `chunk_id` + `support_chunk_ids` 原文支撑（跨 chunk 事实按相邻 chunk 集合校验） |
| `attribute_fragment` | ERROR | 题干、答案、`key_facts[].text` 或 claim `predicate` 含历史坏例残句（`成交价的` / `弟弟顾在` / 独立成词的 `并在`）或以虚词/顿号结尾 |
| `t1_scope_ambiguous` | ERROR | T1 引用的 claim 与其他文档存在同实体/同属性的冲突取值（且冲突文档不在 gold_doc_ids 中），但题干缺少文档/版本/型号限定词（版本号、独占别名/型号、完整标题） |
| `t2_keyword_overlap` | ERROR | T2 题干含 claim predicate 原文，或与证据 chunk 原文连续 8 字重合（要求重合数为 0） |
| `t3_cross_evidence` | ERROR | T3 的 claim 证据集合与 `key_facts[].evidence_chunk_ids` 均需覆盖 ≥2 个不同 chunk |
| `t5_multi_fact` | ERROR | T5 摘要题至少 2 个 `required=true` 要点 |
| `t5_attribute_soup` | ERROR | T5 答案不得是“属性：值；”清单拼接（冒号列表 ≥3 处），且答案与 `key_facts` 直接拼接的 2-gram 覆盖率 < 0.90 |
| `t6_history_dependency` | ERROR | T6 末轮题干必须含指代/上下文线索（如 它/那/这份/公司/合同），或不得自足到含完整实体而无需 history |
| `t6_history_leak` | ERROR | T6 history 不得提前包含末轮 key_fact、`expected_answer` 数值（≥2 位）或未在题干出现的答案英文关键词 |
| `t7_expected_refusal` | ERROR | T7 `expected_answer` 必须表达“知识库无相关信息/无法回答”的拒答语义 |
| `t7_missing_near_miss_review` / `t7_invalid_near_miss_review` | ERROR | T7 near_miss 缺少 `near_miss_review` 或字段不完整/取值非法 |
| `t7_reason_too_short` | ERROR | T7 `unanswerable_reason` 少于 20 字 |
| `t7_negative_recheck` | ERROR | 复算 T7 报告的 `total_chunks`、逐词 `per_term_hits` 与全语料实际结果，必须一致且全为 0 |
| `t8_target_lock` | ERROR | T8 题干必须含版本/型号/版本年等限定词（如 `v2.1`、`修订版`、`LF-X7C`） |
| `t8_distractor_unrelated` | ERROR | distractor 所属文档领域须与题目领域一致（知识卡可得时），且与 gold/题干 2-gram 覆盖率 ≥ 0.10（真实可混淆） |
| `t9_version_pair` | ERROR | T9 至少 2 个 gold 文档；`version_context.doc_version`/`supersedes` 必须与 gold 知识卡及 `temporal` 一致；`key_facts` 必须同时绑定当前版本与旧版本证据 chunk |
| `answer_leak` | ERROR | T2/T3/T5/T6 题干与 `expected_answer` 的 3-gram 覆盖率 ≥ 0.60 或中文 LCS ≥ 12 |
| `answer_overlap_high` | WARN | 同上门槛的 WARN 档：3-gram 覆盖率 ≥ 0.50 或中文 LCS ≥ 10，必须有人工结论 |

说明：`answer_leak` 仅作用于需要语义改写的 T2/T3/T5/T6；T1/T4 模板题题干必然包含主体/操作数标签，T8/T9 题干必然包含版本/型号锁定词，不适用同一阈值。`expected_answer_grounded` 继续由 `expected_answer_ungrounded`（数字必须回溯 gold chunk 或可推导）与 `key_fact_expected_answer_missing`（required key_fact 反向覆盖）共同保证。

**P5 自动质检报告：**

- `qset-v3-formal/qc-report.json`：`summary`（ERROR/WARN/未复核数、`strict_ok`）、`semantic_gates`（按 T1/T2/T3/T5/T6/T7/T8/T9 统计通过数 + answer_leak 指标）、`evidence_closure`（key_facts 支撑率/答案覆盖率/双向一致率/废弃字段残留/跨 chunk claim 统计）、`warnings_review`、`issues`。
- `qset-v3-formal/duplication-report.json`：近重复题（3-gram Jaccard / 中文 LCS）、答案重复（同任务 ERROR、跨任务 WARN）、gold 复用计数（pilot 阈值 warn >5、error >10）、模板多样性（题干 3-gram 重复率 warn 0.35 / error 0.50；6 字前缀最大占比 warn 0.15 / error 0.25）。
- `qset-v3-formal/qc/warnings-review.json`：逐条 WARN 人工结论（键：validator 为 `rule|record_id|where`，duplication 为 `rule|doc_id` 或 `rule|a|b`）；`--strict` 要求 ERROR=0、未复核 WARN=0、去重/模板错误=0。

> **Dataset Quality 与 RAG Performance 分离**：质量门只回答“题目/答案/证据/评分点是否正确”；Recall@K、Faithfulness、Citation Accuracy 等属于 P8 实测指标，不能用 RAG 失败反推题目标注正确。

---

## 6. Prompt 与生成契约

`evals/corpus-full/prompts/` 下的 prompt 文件统一使用 YAML front matter 声明：

```yaml
---
prompt_id: question-t2
prompt_version: v1
schema: schema-v3-formal
knowledge_schema: knowledge-v1
model: glm-5.3-flash
temperature: 1
thinking: enabled
---
```

| Prompt | 用途 | 输出 |
|---|---|---|
| `doc-knowledge-extract.v1.md` | 单篇文档 → 双层知识卡 | `knowledge-v1` JSON（claim 无 quote；跨 chunk 可带 `support_chunk_ids`） |
| `question-t2.v1.md` | 语义理解题 | 题目字段片段（question / answer / key_facts / claim_ids / difficulty） |
| `question-t3.v1.md` | 多跳推理题 | 同上 + evidence_groups（跨 chunk/文档） |
| `question-t4.v1.md` | 表格/数值计算题（脚本通道的选材与计算设计） | 计算方案 JSON（由脚本组装最终题） |
| `question-t5.v1.md` | 摘要题 | 题目字段片段 + 多 claim / 多要点 |
| `question-t6.v1.md` | 多轮题 | 题目字段片段 + history |
| `question-t7.v1.md` | 无答案题 | 题目字段片段（claim / key_facts 为空） |
| `question-t8.v1.md` | 抗干扰题 | 题目字段片段 + distractor_chunk_ids |
| `question-t9.v1.md` | 版本题 | 题目字段片段 + version_context |
| `judge-question.v1.md` | 题目质量 judge | 六维评分 + 理由 + 结论；证据直接读 chunk 全文（跨 chunk 读相邻 chunk） |
| `judge-answer.v1.md` | 答案质量 judge | 三维评分 + 要点覆盖（逐条对照结构化 key_facts）+ 理由 + 结论；证据读 chunk 全文 |

> 生成器脚本负责把 LLM 输出的 key_facts 规范为结构化对象（解析 `evidence_chunk_ids` / `derivation`）；不再生成或复制 `evidence_quotes`。

---

## 7. 样例与用法

```bash
# 自测：v3 合法样例 0 ERROR；非法反例命中预期规则
python3 evals/schema/validate_questions_v3.py --self-test

# 校验实际题集（P5：质量门 + 语义门 + QC/去重报告 + strict）
python3 evals/schema/validate_questions_v3.py \
  --knowledge-dir evals/corpus-full/knowledge \
  --t7-report evals/datasets/<corpus_id>/qset-v3-formal/qc/t7-negative-check.json \
  --warnings-review evals/datasets/<corpus_id>/qset-v3-formal/qc/warnings-review.json \
  --qc-report evals/datasets/<corpus_id>/qset-v3-formal/qc-report.json \
  --duplication-report evals/datasets/<corpus_id>/qset-v3-formal/duplication-report.json \
  --strict \
  evals/datasets/<corpus_id>/qset-v3-formal/t*.jsonl

# 知识卡校验（chunk 级支撑）
python3 evals/corpus-full/tools/check_knowledge.py
python3 evals/corpus-full/tools/knowledge_schema.py evals/corpus-full/knowledge/*.json
```

样例目录：

| 文件 | 内容 |
|---|---|
| `samples/v3/valid-all-types.jsonl` | T1–T9 各 1 条（`schema_version=v3-formal`），引用 `fixture-corpus` 自包含 chunk，结构化 key_facts 与 fixture 知识卡同源，无 quote/evidence_quotes |
| `samples/v3/valid-edge-cases.jsonl` | 合法边界样例：T7 near_miss（含 `near_miss_review`）与 `suite=robustness` 题 |
| `samples/v3/fixture-corpus/corpus-full-v2-fixture/chunks.jsonl` | 自包含 fixture chunk 台账（validator `--self-test` 使用） |
| `samples/v3/fixture-knowledge/` | 与样例配套的 d1-001 / d1-002 / d1-005 fixture 知识卡（仅用于自测，不是正式 P2 产物） |
| `samples/v3/t7-negative-check.json` | T7 全语料检索留痕 fixture |
| `samples/v3/invalid/` | 结构 + chunk 级质量门 + P5 语义门 + P1 新增门反例，每个文件至少命中 1 条预期规则（含 `deprecated-evidence-quotes.jsonl`、`key-fact-*.jsonl`、`t1-scope-ambiguous.jsonl`、`t7-near-miss-missing-review.jsonl`、`robustness-*.jsonl`、`answer-leak.jsonl`、`attribute-fragment.jsonl` 等） |

---

## 8. 版本记录

| 日期 | 版本 | 变更 |
|---|---|---|
| 2026-12-07 | v3-pilot / knowledge-v1 | 创建：双层知识卡、claim 溯源、evidence_quotes、generation_channel；P1 结构校验落地，语义门留待 V3-P5 |
| 2026-12-17 | v3-pilot / knowledge-v1 | **口径变更**：删除 `claim.quote` 与题目 `evidence_quotes`；证据以 chunk 原文为准，跨 chunk 允许 `support_chunk_ids` 相邻 chunk；`key_facts` 改为结构化评分点（fact_id/text/required/evidence_chunk_ids/derivation）；新增 chunk 级支撑、key_fact↔expected_answer 覆盖、expected_answer 数字可回溯校验；judge 改为直接读取证据 chunk 全文 |
| 2026-12-17 | v3-formal / knowledge-v1 | **正式 P1 固化**：`schema_version` 升为 `v3-formal`、`dataset_version=formal-v3.0`；新增 `suite`/6 个鲁棒性字段（scenario/base_question_id/variant_type/expected_behavior/perturbation/false_premise/conflict_sources）与 T7 near_miss 类别复核 `near_miss_review`；validator 新增 `t1_scope_ambiguous`、`t7_missing_near_miss_review`/`t7_invalid_near_miss_review`、`robustness_*` 门；样例迁移到 `fixture-corpus` 自包含夹具（9 chunks） |
| 2026-12-17 | v3-pilot / knowledge-v1 | **V3-P5**：新增 P5 语义门（T2 关键词重合、T3 跨证据、T5 非拼接、T6 历史依赖/泄题、T7 拒答与负样本复算、T8 目标锁定/干扰真实性、T9 版本对、answer_leak、属性残句）；新增 `--qc-report`、`--duplication-report`、`--warnings-review`、`--strict`，产出 `qc-report.json`、`duplication-report.json`；10 类语义反例纳入 `--self-test` |
