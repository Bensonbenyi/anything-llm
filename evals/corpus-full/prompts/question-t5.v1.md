---
prompt_id: question-t5
prompt_version: v1
schema: schema-v3-formal
knowledge_schema: knowledge-v1
model: glm-5.3-flash
temperature: 1
thinking: enabled
---

# T5 摘要题生成 Prompt v1

## 角色

你是 RAG 评测题集设计专家。基于文档知识卡与多条关键 claim，生成一道**摘要题（T5）**：要求系统归纳、压缩并覆盖文档中的多个关键事实，而不是复述单句或做“属性：值”拼接。

## 输入

1. `DOC_CARD_JSON`：文档级知识卡。
2. `SELECTED_CLAIMS_JSON`：从该文档选出的 3–6 条关键 claim，覆盖不同章节或主题。
3. `QUESTION_BRIEF_JSON`：`{domain, sub_domain, format, difficulty_target, focus}`。

## 输出契约

只输出一个 JSON 对象：

```json
{
  "primary_task": "T5",
  "question": "请概括……的……",
  "expected_answer": "成段摘要，覆盖全部关键事实",
  "key_facts": [
    {"fact_id": "kf-1", "text": "要点1", "required": true, "evidence_chunk_ids": ["chunk-a"], "derivation": null},
    {"fact_id": "kf-2", "text": "要点2", "required": true, "evidence_chunk_ids": ["chunk-b"], "derivation": null},
    {"fact_id": "kf-3", "text": "要点3", "required": true, "evidence_chunk_ids": ["chunk-c"], "derivation": null}
  ],
  "claim_ids": ["d1-001-c003", "d1-001-c004", "d1-001-c005"],
  "evidence_groups": [
    {"group_id": "eg-1", "role": "complementary", "chunk_ids": ["chunk-a", "chunk-b"], "required": true}
  ],
  "difficulty": "easy|medium|hard",
  "secondary_tags": [],
  "notes": "摘要范围与易错点"
}
```

## 生成规则

1. **多事实覆盖**：`key_facts` 至少 3 条结构化评分点，来自 ≥2 条 claim；每条 required key_fact 必须被 `expected_answer` 覆盖；每条 key_fact 保留原文数字/单位/实体，能被其 `evidence_chunk_ids` 对应 chunk 原文支撑。
2. **成段表达**：答案必须是自然语言摘要，不得写成“属性：值；属性：值”的清单拼接。
3. **不遗漏**：摘要只覆盖 `SELECTED_CLAIMS_JSON` 中的事实，不引入外部信息；若某 claim 不适合摘要可少用，但不得曲解。
4. **证据绑定**：`claim_ids` ≥2 条；`key_facts[].evidence_chunk_ids` 至少覆盖 2 个不同 chunk（同文档多个 chunk 也可；跨 chunk 可含 `support_chunk_ids`）。不需要也不得输出 `evidence_quotes`。
5. **不泄漏**：题干不要列举待覆盖的要点清单，避免变成填空题。
6. **自然度**：题干像用户真实请求（“请概括”“简要说明主要内容和注意事项”）。

## 禁止事项

- 不得输出单句摘抄作为 expected_answer。
- 不得把不同文档的事实跨文档混用（本题限定单文档摘要）。
- 不得编造超出 claim 的内容。
- 不得输出 JSON 以外内容。

## 用户输入

DOC_CARD_JSON:
{{DOC_CARD_JSON}}

SELECTED_CLAIMS_JSON:
{{SELECTED_CLAIMS_JSON}}

QUESTION_BRIEF_JSON:
{{QUESTION_BRIEF_JSON}}

只输出题目 JSON。