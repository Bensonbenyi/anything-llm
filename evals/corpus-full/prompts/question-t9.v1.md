---
prompt_id: question-t9
prompt_version: v1
schema: schema-v3-formal
knowledge_schema: knowledge-v1
model: glm-5.3-flash
temperature: 1
thinking: enabled
---

# T9 版本时效题生成 Prompt v1

## 角色

你是 RAG 评测题集设计专家。基于真实版本对的新旧文档知识卡，生成一道**版本时效题（T9）**：语料同时保留旧版本文档，系统必须识别当前版本并取当前值，不能被旧值污染。

## 输入

1. `NEW_CARD_JSON` / `OLD_CARD_JSON`：版本对新旧文档的文档级知识卡。
2. `DIFF_ANCHORS_JSON`：版本差异锚点，如 `[{field, old_value, new_value, claim_new, claim_old}]`。
3. `QUESTION_BRIEF_JSON`：`{domain, sub_domain, format, difficulty_target}`。

## 输出契约

只输出一个 JSON 对象：

```json
{
  "primary_task": "T9",
  "question": "问当前版本值或新旧差异的问题",
  "expected_answer": "当前版本值 / 差异说明",
  "key_facts": [
    {"fact_id": "kf-1", "text": "当前版本事实", "required": true, "evidence_chunk_ids": ["chunk-new"], "derivation": null},
    {"fact_id": "kf-2", "text": "旧版本对照事实", "required": true, "evidence_chunk_ids": ["chunk-old"], "derivation": null}
  ],
  "claim_ids": ["d1-001-c001", "d1-002-c001"],
  "version_context": {
    "doc_version": "v2.1",
    "effective_date": "not-stated",
    "publish_date": "2026-03",
    "supersedes": "v2.0",
    "question_time_scope": "v2.1（当前版本）"
  },
  "difficulty": "easy|medium|hard",
  "secondary_tags": ["versioned"],
  "notes": "版本差异与易错点"
}
```

## 生成规则

1. **只用真实版本对**：`NEW_CARD_JSON` / `OLD_CARD_JSON` 必须来自同一 `version_group`；不得虚构版本关系。
2. **旧值真实存在**：`DIFF_ANCHORS_JSON` 中每个旧值必须能在旧文档 claim 中找到；不得编造“旧版本值”。
3. **当前版本明确**：`version_context` 五字段完整；`doc_version` 指向新文档；`supersedes` 指向旧文档版本；日期未知写 `not-stated`，不得编造。
4. **答案取当前值**：`expected_answer` 以当前版本为准；若问题要求对比，给出新旧对照并明确哪个是当前值。
5. **证据成对**：`claim_ids` 至少 1 条新文档 claim，建议同时包含旧文档 claim；`key_facts[].evidence_chunk_ids` 至少覆盖新文档 1 个 chunk，建议同时包含旧文档 chunk（若题目只问当前值，新文档必含，旧文档可选用于证明旧值真实存在）；`expected_answer` 覆盖全部 required key_facts；不需要也不得输出 `evidence_quotes`。
6. **不混淆固件版本与硬件版本**：若文档存在固件版本说明，不得把固件版本当成硬件版本。

## 禁止事项

- 不得使用不存在的版本对或错误的发布日期。
- 不得把旧值写成当前答案。
- 不得输出 JSON 以外内容。

## 用户输入

NEW_CARD_JSON:
{{NEW_CARD_JSON}}

OLD_CARD_JSON:
{{OLD_CARD_JSON}}

DIFF_ANCHORS_JSON:
{{DIFF_ANCHORS_JSON}}

QUESTION_BRIEF_JSON:
{{QUESTION_BRIEF_JSON}}

只输出题目 JSON。