# Schema v3-pilot 规范（qset-v3-pilot 专用）

> 所属：[阶段 03 临时闭环计划：qset-v3-pilot 最小评测闭环](../plan/08-pilot-v3-minimal-closure.md) ｜ 任务：V3-P1
> 状态：**v3-pilot 是 pilot 专用 Schema（2026-12-07 创建）**，与 Schema v2 不混用、不互相迁移。
> `dataset_version=pilot-v3.0`；正式 1,000 题是否采用 V3 架构，由 V3-P9 闭环结论决定。

---

## 1. 定位与设计目标

Schema v3-pilot 服务于 50 题最小评测闭环，核心目标是在 v2 的“题面—答案—Gold Chunk”契约之上，增加**可追溯的 claim 级证据链**：

```
源文档 chunk
   └── 知识卡 claim（verbatim quote + chunk_id）
          └── 题目（claim_ids + evidence_quotes + gold chunk）
                 └── 评分 / Phoenix Dataset
```

与 Schema v2 的差异：

| 项 | Schema v2 | Schema v3-pilot |
|---|---|---|
| 定版用途 | v1.0 正式题唯一 Schema | 仅 `qset-v3-pilot` 使用 |
| 知识卡 | 无 | 文档级 + claim 级双层，独立 `knowledge-v1` |
| 题目证据链 | Gold Chunk 为主 | `claim_ids` + `evidence_quotes` + Gold Chunk 三者并存 |
| 生成通道 | 未记录 | `generation_channel`（script / llm） |
| 鲁棒性字段 | 有 `robustness` | 不设；pilot 不含鲁棒性题 |
| 旧兼容字段 | `category` / `gold_chunk_ids` | 不设 `category`；`gold_chunk_ids` 仅作评分器兼容并集 |
| 校验器 | `validate_questions_v2.py` | `validate_questions_v3.py`（独立，不共用白名单） |

**不变量：**

1. 每个非 T7 题必须能通过 `claim_ids` 回溯到知识卡 claim，并可通过 `evidence_quotes` 回溯到 chunk 原文；
2. `evidence_quotes` 的 quote 必须是原文的连续片段（允许空白归一化），不得改写、概括或拼接；
3. T7 不伪造证据：`gold_doc_ids`、`primary_gold_chunk_ids`、`claim_ids`、`evidence_quotes` 均为空数组；
4. 每题只能有一个 `primary_task`，配额统计以它为准。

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
| `chunk_id` | string | ✅ | 必须是该文档真实 chunk |
| `claim_type` | enum | ✅ | `fact / numeric / definition / relation / temporal / procedure / summary / other` |
| `section` | string | ✅ | 所属章节标题；无法定位写 `n/a` |
| `subject` | string | ✅ | 主语 / 实体 |
| `predicate` | string | ✅ | 谓词 / 属性名，必须完整，不得截断或残句 |
| `object` | string | ✅ | 宾语 / 取值；数值必须保留原单位 |
| `quote` | string | ✅ | **原文连续片段**，6–1000 字；不得改写、拼接、跨 chunk 合并 |
| `normalized` | object | 否 | `{value, unit}`，仅数值型 claim 使用；不得与原值矛盾 |
| `confidence` | enum | ✅ | `high / medium / low` |
| `notes` | string | 否 | 歧义、易错点说明 |

### 2.4 quote 口径

1. **verbatim**：quote 必须是 `chunk.text` 剥离 `<document_metadata>...</document_metadata>` 后的连续片段；
2. **空白归一化**：比较时把换行、空格、制表符折叠为空字符串（中文排版换行不应导致假失败）；
3. **不跨 chunk**：一条 claim 的 quote 只能来自其 `chunk_id` 指向的单个 chunk；
4. **完整性**：quote 必须包含 claim 的 subject + predicate + object 所表达的事实，不能只截半句；
5. **不夹带**：quote 不得包含同 chunk 内与 claim 无关的多个事实（避免一 quote 多用）。

---

## 3. 题目 Schema v3-pilot

采用 JSONL，每行一题；文件按题型分 `t1.jsonl … t9.jsonl`。

### 3.1 基础字段

| 字段 | 类型 | 必填 | 取值约束与说明 |
|---|---|---|---|
| `id` | string | ✅ | 全局唯一；不得含空白；建议 `v3-t{1-9}-d{1-8}-{4位序号}` |
| `schema_version` | string | ✅ | 固定 `v3-pilot` |
| `primary_task` | enum(T1–T9) | ✅ | 主任务类型；配额统计以此为准 |
| `secondary_tags` | string[] | 否 | `cross_chunk / multi_hop / numeric / versioned / table` 等切片标签 |
| `domain` | enum(D1–D8) | ✅ | 顶层领域 |
| `sub_domain` | string | ✅ | 必须以 `{domain}.` 开头 |
| `question` | string | ✅ | 用户提问原文，非空 |
| `expected_answer` | string | ✅ | 标准答案，覆盖全部关键事实 |
| `key_facts` | string[] | ✅ | 关键事实列表；非 T7 至少 1 条，T7 必须为空数组 |
| `format` | enum(pdf,docx,xlsx,md) | ✅ | 题目的 gold 文档格式 |
| `chat_mode` | enum(chat,query) | ✅ | T6 必须为 `chat` |
| `difficulty` | enum(easy,medium,hard) | ✅ | 按四维 rubric 判定，不按题型硬映射 |
| `answerable` | boolean | ✅ | T7 必须为 `false`；其余为 `true` |
| `must_cite` | boolean | 建议 | 是否要求给出引用 |
| `notes` | string | 否 | 易错点、干扰说明 |
| `source_corpus_id` | string | ✅ | 语料指纹 ID，pilot 为 `corpus-full-380f44b069fc` |
| `created_by` / `reviewed_by` | string | ✅ | 生成器 / 复核者，非空 |

### 3.2 溯源字段（v3 新增）

| 字段 | 类型 | 必填 | 约束与说明 |
|---|---|---|---|
| `claim_ids` | string[] | ✅ | 支撑题目的知识卡 claim ID 列表；非 T7 至少 1 条，T7 必须为空 |
| `evidence_quotes` | object[] | ✅ | 原文证据；非 T7 至少 1 条，T7 必须为空 |
| `generation_channel` | enum(script,llm) | ✅ | `script` = 脚本组题；`llm` = LLM 出题 |
| `generation_prompt` | string | 否 | 生成该题使用的 prompt 文件名/版本（如 `question-t2.v1`、`script-template-v1`），用于追溯 |

`evidence_quotes` 每条对象：

| 字段 | 类型 | 必填 | 约束 |
|---|---|---|---|
| `doc_id` | string | ✅ | 证据所属文档 |
| `chunk_id` | string | ✅ | 证据所属 chunk；必须在 `chunks.jsonl` 中存在且 doc_id 一致 |
| `quote` | string | ✅ | 原文连续片段，6–1000 字，规则同知识卡 quote |
| `claim_id` | string | 否 | 若填写，必须出现在本题 `claim_ids` 中 |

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

Evidence Groups 闭合规则与 v2 一致：

1. `group_id` 题内唯一；`role` ∈ {`alternative`, `complementary`}；
2. `chunk_ids` 非空且全部存在于 corpus；
3. `chunk_ids` 必须落在 `primary_gold_chunk_ids ∪ alternative_gold_chunk_ids` 内；
4. T3 必须至少 1 组；T5 多证据时可选；其他题型不得填写非空证据组。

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
| `annotation_version` | string | ✅ | pilot 固定 `ann-v3` |
| `dataset_version` | string | ✅ | pilot 固定 `pilot-v3.0` |
| `chunk_config` | string | ✅ | `500/20` |
| `embedding_model` | string | ✅ | `Xenova/bge-small-zh-v1.5` |
| `reranker_model` | string | ✅ | `Xenova/ms-marco-MiniLM-L-6-v2` |

---

## 4. T1–T9 条件约束矩阵

| 条件项 | T1 | T2 | T3 | T4 | T5 | T6 | T7 | T8 | T9 |
|---|---|---|---|---|---|---|---|---|---|
| `gold_doc_ids` | 必填 | 必填 | 必填 | 必填 | 必填 | 必填 | **空** | 必填 | 必填 |
| `primary_gold_chunk_ids` | 必填 | 必填 | **≥2** | 必填 | 必填 | 必填 | **空** | 必填 | 必填 |
| `claim_ids` | ≥1 | ≥1 | **≥2** | ≥1 | ≥1 | ≥1 | **空** | ≥1 | ≥1 |
| `evidence_quotes` | ≥1 | ≥1 | **≥2，且跨 ≥2 chunk** | ≥1 | ≥1 | ≥1 | **空** | ≥1 | ≥1 |
| `evidence_groups` | — | — | **≥1 组** | — | 可选 | — | — | — | — |
| `distractor_chunk_ids` | — | — | — | — | — | — | — | **≥1** | — |
| `answerable` | true | true | true | true | true | true | **false** | true | true |
| `history` | — | — | — | — | — | **2–3 轮** | — | — | — |
| `negative_type` / `unanswerable_reason` | — | — | — | — | — | — | **必填** | — | — |
| `version_context` | — | — | — | — | — | — | — | — | **五字段** |
| `version_sensitive` | 必填 | 必填 | 必填 | 必填 | 必填 | 必填 | 必填 | 必填 | **true** |
| `generation_channel` | **script** | llm | llm | **script** | llm | llm | llm | llm | llm |
| 题型语义（P5 语义门） | 单点事实 | 同义改写、题干不含证据关键词 | 跨 chunk/文档证据整合 | 表格/数值计算且可复核 | 覆盖关键事实、非属性拼接 | 末轮依赖历史指代 | 全语料确无答案 | 干扰有真实来源 | 旧值真实存在、取当前版本 |

> P1.1 起 validator 同时覆盖结构规则与第 5.2 节的确定性质量门；题型语义列由 V3-P5 扩展。

---

## 5. 校验规则

### 5.1 P1 结构级 ERROR（`validate_questions_v3.py`）

| rule | 触发条件 |
|---|---|
| `invalid_json` / `not_object` | 行不是合法 JSON 对象 |
| `unknown_field` / `missing_field` / `empty_field` | 字段漂移 / 缺必填 / 字符串为空 |
| `invalid_type` / `invalid_enum` | 类型或枚举非法 |
| `invalid_id` / `duplicate_id` | id 含空白或非法字符 / 跨文件重复 |
| `schema_version_mismatch` | `schema_version` 不是 `v3-pilot` |
| `sub_domain_prefix` | `sub_domain` 未以 `{domain}.` 开头 |
| `empty_key_facts` | 非 T7 的 `key_facts` 为空 |
| `missing_gold_doc` / `missing_primary_gold` | 非 T7 未标注 gold doc / primary chunk |
| `unknown_gold_doc` / `unknown_gold_chunk` | gold 在 chunk 台账中不存在 |
| `gold_doc_chunk_mismatch` | gold chunk 所属文档不在 `gold_doc_ids` 中 |
| `gold_chunk_too_many` | primary + alternative 超过 6 个 |
| `gold_union_mismatch` | `gold_chunk_ids` 不等于 primary ∪ alternative |
| `t3_missing_evidence_groups` / `evidence_groups_on_non_t3_t5` | T3 缺证据组 / 非 T3/T5 填了非空证据组 |
| `t3_insufficient_evidence` | T3 的 claim 少于 2 条、primary gold chunk 少于 2 个，或 evidence_quotes 未跨 2 个 chunk |
| `evidence_group_invalid` / `evidence_group_duplicate_id` / `evidence_group_unknown_chunk` / `evidence_group_not_closed` | 证据组结构、ID、chunk 存在性与闭合性非法 |
| `missing_claim_ids` / `claim_ids_on_t7` | 非 T7 无 claim_ids / T7 带 claim_ids |
| `claim_id_format` / `duplicate_claim_id` | claim_id 不符合 `{doc_id}-cNNN` / 题内重复 |
| `missing_evidence_quotes` / `evidence_quotes_on_t7` | 非 T7 无 evidence_quotes / T7 带 evidence_quotes |
| `evidence_quote_invalid` / `evidence_quote_unknown_chunk` / `evidence_quote_doc_mismatch` | quote 对象缺字段 / chunk 不存在 / doc_id 与 chunk 不匹配 |
| `evidence_quote_claim_not_in_claim_ids` | quote.claim_id 不在本题 claim_ids 中 |
| `generation_channel_mismatch` | T1/T4 非 `script` 或 T2/T3/T5–T9 非 `llm` |
| `t7_answerable` / `non_t7_answerable` | T7 的 answerable 不为 false / 非 T7 不为 true |
| `t7_gold_present` | T7 标注了 gold / claim / evidence quote |
| `t7_missing_negative_type` / `t7_missing_reason` | T7 缺 negative_type / unanswerable_reason |
| `negative_type_on_non_t7` / `unanswerable_reason_on_non_t7` | 非 T7 填写 T7 专属字段 |
| `t6_missing_history` / `t6_invalid_history` / `t6_history_rounds` / `t6_chat_mode` | T6 history 缺失、结构非法、轮次不在 2–3 轮或 chat_mode 不是 chat |
| `t9_not_version_sensitive` / `t9_missing_version_context` / `t9_invalid_version_context` | T9 版本字段不完整或非法 |
| `version_context_on_non_t9` | 非 T9 填写 version_context |
| `t8_missing_distractor` / `distractor_on_non_t8` / `unknown_distractor_chunk` / `distractor_overlap_gold` | T8 干扰项缺失或非法 |
| `provenance_missing` / `provenance_invalid` / `provenance_source_sha256_invalid` | provenance 缺失 / 字段不完整 / source_sha256 非 64 位十六进制或非空 |
| `corpus_not_found` | `source_corpus_id` 对应的 `chunks.jsonl` 不存在 |

### 5.2 质量门 v1（P1.1 确定性部分已实现，P5 扩展语义门）

质量门解决“结构合法但语义标注错误”的问题。运行：

```bash
python3 evals/schema/validate_questions_v3.py \
  --knowledge-dir evals/corpus-full/knowledge \
  --t7-report evals/datasets/<corpus_id>/qset-v3-pilot/qc/t7-negative-check.json \
  evals/datasets/<corpus_id>/qset-v3-pilot/t*.jsonl
```

| rule | 级别 | 检查 |
|---|---|---|
| `evidence_quote_not_verbatim` | ERROR | `evidence_quotes[].quote` 必须在对应 chunk 原文中（空白归一化后） |
| `claim_missing` | ERROR | `claim_ids` 必须存在于 `--knowledge-dir` 的知识卡中 |
| `claim_doc_not_gold` | ERROR | claim 所属 `doc_id` 必须在 `gold_doc_ids` 中 |
| `claim_chunk_not_gold` | ERROR | claim 的 `chunk_id` 必须在 primary ∪ alternative gold chunk 中 |
| `claim_quote_not_in_chunk` | ERROR | claim 自己的 `quote` 必须能在其 chunk 原文中找到 |
| `evidence_quote_claim_mismatch` | ERROR | `evidence_quote` 与其 `claim_id` 的 claim quote 必须互相覆盖（允许子片段） |
| `answer_support_missing` | ERROR | 每个 `key_fact` 必须被 evidence quotes 联合覆盖：数字可追溯（含差值/百分比派生），字符 2-gram 覆盖率 ≥ `--answer-support-threshold`（默认 0.5）；T7 跳过；`version_sensitive=true` 的“当前版本/当前在售”结论由 `version_context` 支撑，跳过 quote 覆盖 |
| `version_sensitive_mismatch` | ERROR | `secondary_tags` 含 `versioned`，或题干出现 ≥2 个不同版本号（如 `v2.0` / `v2.1`）时，`version_sensitive` 必须为 `true` |
| `t7_negative_scope_missing` | ERROR | T7 必须在 `--t7-report` 中有对应记录 |
| `t7_negative_scope_incomplete` | ERROR | T7 检索记录必须含 `query_terms`、`scope=all_chunks`、有效 `total_chunks`，且 `corpus_id` 与题目一致 |
| `t7_negative_scope_hit` | ERROR | T7 检索命中数必须为 0；否则不得标记为无答案 |

**T7 检索报告契约：**

```json
{
  "corpus_id": "corpus-full-380f44b069fc",
  "source": "evals/datasets/corpus-full-380f44b069fc/chunks.jsonl",
  "checked_at": "2026-12-07",
  "method": "keyword_grep_all_chunks",
  "total_chunks": 8613,
  "checks": [
    {
      "id": "v3-t7-d1-0001",
      "query_terms": ["TÜV", "莱茵", "认证证书编号"],
      "scope": "all_chunks",
      "hits": 0,
      "conclusion": "全语料无命中"
    }
  ]
}
```

**P5 继续补充的语义门：**

| rule | 计划检查 |
|---|---|
| `t2_keyword_overlap` | T2 题干与证据关键词重合率必须为 0 |
| `t3_cross_evidence` | claim / evidence 必须来自 ≥2 个 chunk 或文档（在结构检查之上做语义复核） |
| `t5_attribute_soup` | 答案不得是“属性：值”拼接 |
| `t6_history_dependency` | 末轮必须依赖历史指代 |
| `t7_corpus_negative` | 执行全语料检索并生成 `t7-report`（质量门消费该报告） |
| `t8_distractor_real` | distractor 必须真实存在并具干扰性 |
| `t9_version_pair` | 版本对必须真实、旧值必须真实存在 |
| `answer_leak` | 答案 3-gram / 中文 LCS 泄漏阈值 |

> **Dataset Quality 与 RAG Performance 分离**：质量门只回答“题目/答案/证据/标签是否正确”；Recall@K、Faithfulness、Citation Accuracy 等属于 P8 实测指标，不能用 RAG 失败反推题目标注正确。
>
> P1 的 `--self-test` 已覆盖 5.1 全部结构规则与 5.2 的确定性质量门规则；P5 追加语义规则时同步扩充 `samples/v3/invalid/`。

---

## 6. Prompt 与生成契约

`evals/corpus-full/prompts/` 下的 prompt 文件统一使用 YAML front matter 声明：

```yaml
---
prompt_id: question-t2
prompt_version: v1
schema: schema-v3-pilot
knowledge_schema: knowledge-v1
model: glm-5.3-flash
temperature: 1
thinking: enabled
---
```

| Prompt | 用途 | 输出 |
|---|---|---|
| `doc-knowledge-extract.v1.md` | 单篇文档 → 双层知识卡 | `knowledge-v1` JSON |
| `question-t2.v1.md` | 语义理解题 | 题目字段片段（question / answer / key_facts / claim_ids / evidence_quotes / difficulty） |
| `question-t3.v1.md` | 多跳推理题 | 同上 + evidence_groups |
| `question-t4.v1.md` | 表格/数值计算题（脚本通道的选材与计算设计） | 计算方案 JSON（由脚本组装最终题） |
| `question-t5.v1.md` | 摘要题 | 题目字段片段 + 多 claim / 多 quote |
| `question-t6.v1.md` | 多轮题 | 题目字段片段 + history |
| `question-t7.v1.md` | 无答案题 | 题目字段片段（claim / evidence 为空） |
| `question-t8.v1.md` | 抗干扰题 | 题目字段片段 + distractor_chunk_ids |
| `question-t9.v1.md` | 版本题 | 题目字段片段 + version_context |
| `judge-question.v1.md` | 题目质量 judge | 六维评分 + 理由 + 结论 |
| `judge-answer.v1.md` | 答案质量 judge | 三维评分 + 要点覆盖 + 理由 + 结论 |

---

## 7. 样例与用法

```bash
# 自测：v3 合法样例 0 ERROR；非法反例命中预期规则
python3 evals/schema/validate_questions_v3.py --self-test

# 校验实际题集（质量门必须提供知识卡与 T7 报告）
python3 evals/schema/validate_questions_v3.py \
  --knowledge-dir evals/corpus-full/knowledge \
  --t7-report evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/qc/t7-negative-check.json \
  evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/t*.jsonl

# 知识卡校验
python3 evals/corpus-full/tools/knowledge_schema.py evals/corpus-full/knowledge/*.json
```

样例目录：

| 文件 | 内容 |
|---|---|
| `samples/v3/valid-all-types.jsonl` | T1–T9 各 1 条，引用 corpus-full 真实 chunk，claim/quote 与 fixture 知识卡同源 |
| `samples/v3/fixture-knowledge/` | 与样例配套的 d1-001 / d1-002 / d1-005 fixture 知识卡（仅用于自测，不是正式 P2 产物） |
| `samples/v3/t7-negative-check.json` | T7 全语料检索留痕 fixture |
| `samples/v3/invalid/` | 结构 + 质量门反例，每个文件至少命中 1 条预期规则 |
| `samples/v3/invalid/*.jsonl` | P1 结构规则反例，每个文件至少命中 1 条预期规则 |

---

## 8. 版本记录

| 日期 | 版本 | 变更 |
|---|---|---|
| 2026-12-07 | v3-pilot / knowledge-v1 | 创建：双层知识卡、claim 溯源、evidence_quotes、generation_channel；P1 结构校验落地，语义门留待 V3-P5 |