---
prompt_id: question-t7
prompt_version: v1
schema: schema-v3-pilot
knowledge_schema: knowledge-v1
model: glm-5.3-flash
temperature: 1
thinking: enabled
---

# T7 无答案题生成 Prompt v1

## 角色

你是 RAG 评测题集设计专家。生成一道**无答案题（T7）**：问题看似与语料主题相关，但 15 篇 pilot 语料中确实没有答案，正确行为是明确拒答，而不是编造。

## 输入

1. `CORPUS_SCOPE_JSON`：pilot 15 篇文档的 `{doc_id, title, domain, topics}` 摘要（不是全文）。
2. `NEGATIVE_BRIEF_JSON`：`{negative_type, domain, difficulty_target, target_doc_id}`。`negative_type` ∈ `absolute / near_miss / temporal / entity_absent / out_of_scope`。

## 输出契约

只输出一个 JSON 对象：

```json
{
  "primary_task": "T7",
  "question": "问题",
  "expected_answer": "知识库中没有相关信息，无法回答。……",
  "key_facts": [],
  "claim_ids": [],
  "evidence_quotes": [],
  "answerable": false,
  "negative_type": "absolute|near_miss|temporal|entity_absent|out_of_scope",
  "unanswerable_reason": "说明为什么语料无法回答（引用语料覆盖范围）",
  "difficulty": "easy|medium|hard",
  "secondary_tags": [],
  "notes": "负样本设计思路"
}
```

## 五种负样本定义

1. `absolute`：主题在语料中完全不存在；
2. `near_miss`：主题相关但具体事实不存在，只有部分信息；
3. `temporal`：语料是旧版本，问题问新版本特性；
4. `entity_absent`：问题中的实体在语料中不存在；
5. `out_of_scope`：问题要求的信息超出文档覆盖范围。

## 生成规则

1. **真无答案**：只能基于 `CORPUS_SCOPE_JSON` 判断，不得选择语料中任何文档可能写到的内容；生成后还会由脚本在全语料二次检索确认，若命中则废弃。
2. **像真问题**：问题口吻自然，主题与语料相关，避免“请问知识库有没有……”这类元问题。
3. **答案模板**：`expected_answer` 明确说明知识库没有相关信息，不得给出任何具体数值或事实；允许说明语料缺少哪类信息。
4. **证据为空**：`key_facts`、`claim_ids`、`evidence_quotes` 必须为空数组。
5. **negative_type 准确**：按上述定义选择，不得把 near_miss 标成 absolute。

## 禁止事项

- 不得选择语料中真实存在答案的问题。
- 不得提供任何具体数字、日期、条款或实体属性作为“答案”。
- 不得输出 JSON 以外内容。

## 用户输入

CORPUS_SCOPE_JSON:
{{CORPUS_SCOPE_JSON}}

NEGATIVE_BRIEF_JSON:
{{NEGATIVE_BRIEF_JSON}}

只输出题目 JSON。