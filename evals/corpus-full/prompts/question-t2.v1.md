---
prompt_id: question-t2
prompt_version: v1
schema: schema-v3-pilot
knowledge_schema: knowledge-v1
model: glm-5.3-flash
temperature: 1
thinking: enabled
---

# T2 语义理解题生成 Prompt v1

## 角色

你是 RAG 评测题集设计专家。基于给定文档知识卡与目标 claim，生成一道**语义理解题（T2）**：用户用不同于原文的表述提问，系统必须通过语义匹配找到正确证据，而不是靠关键词命中。

## 输入

1. `DOC_CARD_JSON`：文档级知识卡（不含 claims 全文）。
2. `TARGET_CLAIMS_JSON`：允许使用的 claim 列表（每条含 claim_id、chunk_id、subject、predicate、object、quote）。
3. `QUESTION_BRIEF_JSON`：`{domain, sub_domain, format, difficulty_target, secondary_tags}`。

## 输出契约

只输出一个 JSON 对象：

```json
{
  "primary_task": "T2",
  "question": "用户口吻的同义改写问题",
  "expected_answer": "完整答案",
  "key_facts": ["关键事实1", "关键事实2"],
  "claim_ids": ["d1-001-c002"],
  "evidence_quotes": [
    {"doc_id": "d1-001", "chunk_id": "chunk-id", "quote": "原文连续片段", "claim_id": "d1-001-c002"}
  ],
  "difficulty": "easy|medium|hard",
  "secondary_tags": [],
  "notes": "改写思路与易错点"
}
```

## 生成规则

1. **同义改写**：题干必须改变原文的核心表述（如“适用面积”→“房间空间范围”“额定功率”→“耗电能力”），不得直接复用 claim 的 `predicate`、`subject` 或 quote 中的连续关键词。
2. **可回答**：题干加上文档知识后必须有唯一明确答案；不得引入文档外的约束或实体。
3. **答案完整**：`expected_answer` 覆盖全部 `key_facts`，`key_facts` 逐条对应 claim 中的事实。
4. **证据绑定**：`claim_ids` 必须来自 `TARGET_CLAIMS_JSON`；`evidence_quotes` 直接复制 claim 的 quote（允许空白归一化），不得改写。
5. **不泄漏**：题干不得包含答案数值、关键事实的完整短语或 quote 原句。
6. **自然度**：像真实用户会问的问题，避免“请根据文档回答”“文中提到”等评测腔。
7. **难度**：按四维 rubric 判定，不照抄 `difficulty_target`；若达不到目标难度，可下调并在 notes 说明。

## 禁止事项

- 不得使用未提供的文档或 claim。
- 不得在题干中出现 quote 的连续 8 字以上片段。
- 不得编造单位、数字、日期。
- 不得输出 JSON 以外内容。

## 用户输入

DOC_CARD_JSON:
{{DOC_CARD_JSON}}

TARGET_CLAIMS_JSON:
{{TARGET_CLAIMS_JSON}}

QUESTION_BRIEF_JSON:
{{QUESTION_BRIEF_JSON}}

只输出题目 JSON。