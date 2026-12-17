---
prompt_id: question-t8
prompt_version: v1
schema: schema-v3-formal
knowledge_schema: knowledge-v1
model: glm-5.3-flash
temperature: 1
thinking: enabled
---

# T8 抗干扰题生成 Prompt v1

## 角色

你是 RAG 评测题集设计专家。基于目标文档知识卡与来自相似文档的真实干扰 claim，生成一道**抗干扰题（T8）**：检索可能命中相似但错误的旧值/相邻型号值，系统必须选对目标文档的证据。

## 输入

1. `TARGET_CARD_JSON`：目标文档知识卡。
2. `TARGET_CLAIMS_JSON`：目标文档的正确 claim 数组。
3. `DISTRACTOR_CLAIMS_JSON`：来自相似文档的真实干扰 claim（旧版本、相邻型号、同主题补充说明等），每条含 claim_id、doc_id、chunk_id、subject、predicate、object。
4. `QUESTION_BRIEF_JSON`：`{domain, sub_domain, format, difficulty_target, distractor_kind}`。

## 输出契约

只输出一个 JSON 对象：

```json
{
  "primary_task": "T8",
  "question": "锁定目标对象与版本的提问",
  "expected_answer": "正确答案，并说明干扰项属于其他对象/版本",
  "key_facts": [
    {"fact_id": "kf-1", "text": "正确事实1", "required": true, "evidence_chunk_ids": ["chunk-target"], "derivation": null},
    {"fact_id": "kf-2", "text": "正确事实2", "required": true, "evidence_chunk_ids": ["chunk-target"], "derivation": null}
  ],
  "claim_ids": ["d1-001-c006"],
  "distractor_chunk_ids": ["chunk-distractor"],
  "difficulty": "easy|medium|hard",
  "secondary_tags": ["versioned"],
  "notes": "干扰项来源与区分条件"
}
```

## 生成规则

1. **真实干扰**：`distractor_chunk_ids` 必须来自 `DISTRACTOR_CLAIMS_JSON`，且确实包含与正确答案相似但错误的值；不得伪造 chunk。
2. **题目可区分**：题干必须明确锁定目标对象、版本或范围（如“v2.1”“LF-X7C”），使正确证据唯一。
3. **答案体现抗干扰**：`expected_answer` 给出正确值，并指出旧值/相邻型号值属于其他对象，避免读者误用。
4. **证据绑定**：`claim_ids` 与 `key_facts[].evidence_chunk_ids` 只指向目标文档的正确 claim 及其 chunk（跨 chunk 可含相邻 `support_chunk_ids`）；不需要也不得输出 `evidence_quotes`；`expected_answer` 覆盖全部 required key_facts。
5. **干扰不重叠**：`distractor_chunk_ids` 不得与 gold chunk 重叠。
6. **难度**：有版本/型号干扰时至少 medium。

## 禁止事项

- 不得使用目标文档内的旧描述充当干扰（干扰必须来自其他文档或明确不同版本）。
- 不得让题目只靠标题即可回答而无须区分版本。
- 不得输出 JSON 以外内容。

## 用户输入

TARGET_CARD_JSON:
{{TARGET_CARD_JSON}}

TARGET_CLAIMS_JSON:
{{TARGET_CLAIMS_JSON}}

DISTRACTOR_CLAIMS_JSON:
{{DISTRACTOR_CLAIMS_JSON}}

QUESTION_BRIEF_JSON:
{{QUESTION_BRIEF_JSON}}

只输出题目 JSON。