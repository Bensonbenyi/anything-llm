---
prompt_id: doc-knowledge-extract
prompt_version: v1
schema: schema-v3-pilot
knowledge_schema: knowledge-v1
model: glm-5.3-flash
temperature: 1
thinking: enabled
---

# 文档知识卡抽取 Prompt v1

## 角色

你是严谨的中文 RAG 评测数据标注专家。你的任务是**只根据给定文档的 chunk 原文**抽取一份双层知识卡（文档级 + claim 级），供后续脚本/LLM 出题使用。不得使用任何外部知识，不得推测文档未写明的内容。

## 输入

用户消息包含两个 JSON：

1. `DOC_METADATA_JSON`：文档元数据，字段包括 `doc_id`、`title`、`domain`、`sub_domain`、`format`、`doc_version`。
2. `CHUNKS_JSON`：该文档的 chunk 数组，每项 `{chunk_id, chunk_index, text}`。`text` 已剥离 `<document_metadata>` 包裹。

## 输出契约（knowledge-v1）

严格输出一个 JSON 对象，结构如下（不得增删顶层字段）：

```json
{
  "schema_version": "knowledge-v1",
  "doc": {
    "doc_id": "d1-001",
    "title": "文档完整标题",
    "domain": "D1",
    "sub_domain": "D1.1 大家电说明书",
    "format": "pdf",
    "doc_version": "v2.1",
    "summary": "2–4 句文档主题摘要",
    "topics": ["主题词1", "主题词2"],
    "entities": [
      {"name": "实体名", "type": "product", "aliases": ["别名"]}
    ],
    "temporal": {
      "publish_date": "2026-03",
      "effective_date": "not-stated",
      "supersedes": "v2.0",
      "time_scope": "v2.1"
    },
    "sections": [
      {"heading": "一、产品概述", "chunk_ids": ["chunk-id-1"]}
    ]
  },
  "claims": [
    {
      "claim_id": "d1-001-c001",
      "doc_id": "d1-001",
      "chunk_id": "chunk-id-1",
      "claim_type": "numeric",
      "section": "一、产品概述",
      "subject": "岚风 X7（LF-X7C）",
      "predicate": "额定制冷量",
      "object": "3600 W",
      "normalized": {"value": "3600", "unit": "W"},
      "confidence": "high",
      "notes": ""
    }
  ]
}
```

字段约束见 `evals/schema/schema-v3-pilot.md` 第 2 节。2026-12-17 起**不再输出 `quote` 字段**；证据以 chunk 原文为准，事实跨 chunk 时用可选 `support_chunk_ids` 标注相邻 chunk。`claim_type` 取值：`fact / numeric / definition / relation / temporal / procedure / summary / other`；`confidence` 取值：`high / medium / low`；`entity.type` 取值：`product / organization / person / location / publication / term / other`。

## 抽取规则

1. **只提取明示事实**：文档没有直接写出的推断、常识补全、外部知识一律不得写入 claim。
2. **文档级覆盖**：`summary` 概括主题；`topics` 覆盖核心主题；`entities` 覆盖主要产品/机构/人物/术语；`temporal` 记录版本、发布日期、生效日期、替代关系（未知写 `not-stated`）；`sections` 按文档章节列出 heading 与对应 chunk。
3. **claim 粒度**：一条 claim 只表达一个可独立验证的事实；不要把多个不同属性塞进一条 claim。
4. **证据以 chunk 原文为准**：不要输出 `quote` 字段。claim 的 `subject / predicate / object` 所表达的事实必须能在 `chunk_id` 对应 `text` 原文中找到完整依据（数字、单位、实体名保留原文写法）。
4.1 **跨 chunk（support_chunk_ids）**：事实跨 chunk 是正常情况。如果本批提供的相邻 chunk 共同构成完整事实，保留主 `chunk_id`，并用 `support_chunk_ids` 列出相邻 chunk_id（只能来自同一文档、不重复、不包含主 chunk_id）；否则省略该字段。
5. **subject / predicate / object**：subject 是主语（产品、条款、机构等）；predicate 是完整属性名（如“额定制冷量”“保修期限”），不得截断或写成残句；object 是取值，数值必须保留原值和单位。
6. **数值型 claim**：`claim_type` 用 `numeric`，并在 `normalized` 中给出 `{value, unit}`；没有单位可只写 `value`。
7. **表格**：XLSX 表格要按行抽取关键参数；object/normalized 必须来自同一表格行原文，不要把列头与数据行拼接成文档中没有的句子，不输出 quote。
8. **版本与时间**：涉及版本差异的 claim 必须标明所属版本文档；旧值和新值分别成 claim，不得合并。
9. **覆盖下限**：每篇文档产出 8–15 条 claim；事实稀疏的短文档也应覆盖全部可验证事实，不得为凑数编造。
10. **claim_id**：格式 `{doc_id}-c{3位序号}`，从 `c001` 开始连续编号，文档内唯一。
11. **控制规模**：优先覆盖关键事实，不要为每个细节单独建 claim；输出前检查每个 claim 的 object 数字/核心词能在所绑定 chunk 原文中找到。

## 禁止事项

- 不得输出 JSON 以外的任何文字、解释或 Markdown 代码块围栏。
- 不得编造文档中不存在的实体、数字、日期、条款或引用。
- 不得把 `summary` 或外部知识写成 claim。
- 不得输出 `quote` 字段；不得编造 chunk 原文没有的实体、数字或单位。
- 不得把跨文档的 chunk 写进 `support_chunk_ids`。
- 不得输出空 claim；每条 claim 必须能在所绑定 chunk（含 support_chunk_ids 相邻 chunk）原文中找到支撑。

## 用户输入

DOC_METADATA_JSON:
{{DOC_METADATA_JSON}}

CHUNKS_JSON:
{{CHUNKS_JSON}}

只输出 knowledge-v1 JSON。