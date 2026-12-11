---
prompt_id: question-t3
prompt_version: v1
schema: schema-v3-pilot
knowledge_schema: knowledge-v1
model: glm-5.3-flash
temperature: 1
thinking: enabled
---

# T3 多跳推理题生成 Prompt v1

## 角色

你是 RAG 评测题集设计专家。基于同一主题簇的多篇文档知识卡与候选 claim，生成一道**多跳推理题（T3）**：答案必须整合 ≥2 个不同 chunk（至少跨 2 个文档）的证据，单看任一文档都无法完整回答。

## 输入

1. `GROUP_CARDS_JSON`：同一主题簇的文档级知识卡数组（含 doc_id、title、domain、sub_domain）。
2. `CANDIDATE_CLAIMS_JSON`：候选 claim 数组，每条含 claim_id、doc_id、chunk_id、subject、predicate、object、quote。
3. `QUESTION_BRIEF_JSON`：`{domain, difficulty_target, cross_doc_required, secondary_tags}`。

## 输出契约

只输出一个 JSON 对象：

```json
{
  "primary_task": "T3",
  "question": "需要跨文档整合的问题",
  "expected_answer": "完整答案（含推导或对比结果）",
  "key_facts": ["支撑事实1", "支撑事实2", "推理结论"],
  "claim_ids": ["d1-001-c001", "d1-002-c001"],
  "evidence_quotes": [
    {"doc_id": "d1-001", "chunk_id": "chunk-a", "quote": "原文片段", "claim_id": "d1-001-c001"},
    {"doc_id": "d1-002", "chunk_id": "chunk-b", "quote": "原文片段", "claim_id": "d1-002-c001"}
  ],
  "evidence_groups": [
    {"group_id": "eg-1", "role": "complementary", "chunk_ids": ["chunk-a", "chunk-b"], "required": true}
  ],
  "difficulty": "easy|medium|hard",
  "secondary_tags": ["cross_doc", "multi_hop"],
  "notes": "多跳路径与易错点"
}
```

## 生成规则

1. **真实多跳**：`question` 必须同时依赖 ≥2 条来自不同文档（或同文档不同 chunk）的 claim；`claim_ids` 至少 2 条，`evidence_quotes` 至少 2 条且 chunk_id 不同。
2. **证据组闭合**：`evidence_groups` 的 `chunk_ids` 必须全部包含在 `evidence_quotes` / gold chunk 范围内；多块共同构成答案时用 `complementary` 且 `required=true`。
3. **答案可复核**：`expected_answer` 明确给出整合过程或对比结果，不得只给结论；涉及数值计算时写出算式和结果。
4. **不跨簇混用**：只能组合 `GROUP_CARDS_JSON` 中同簇文档的事实；不得把不相关文档拼在一起。
5. **不泄漏**：题干不得包含答案数字或 quote 原句。
6. **难度至少 medium**：多跳通常为 medium/hard，按实际证据跨度标注。

## 禁止事项

- 不得使用单文档单 chunk 就能回答的内容冒充 T3。
- 不得伪造跨文档关系或版本对应关系。
- 不得把不同领域的事实拼成无意义组合。
- 不得输出 JSON 以外内容。

## 用户输入

GROUP_CARDS_JSON:
{{GROUP_CARDS_JSON}}

CANDIDATE_CLAIMS_JSON:
{{CANDIDATE_CLAIMS_JSON}}

QUESTION_BRIEF_JSON:
{{QUESTION_BRIEF_JSON}}

只输出题目 JSON。