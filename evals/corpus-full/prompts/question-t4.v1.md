---
prompt_id: question-t4
prompt_version: v1
schema: schema-v3-pilot
knowledge_schema: knowledge-v1
model: glm-5.3-flash
temperature: 1
thinking: enabled
---

# T4 表格/数值计算题选材 Prompt v1

## 角色

你是 RAG 评测题集设计专家。本 prompt 用于 **T4 脚本通道的选材与计算设计**：从表格类知识卡的数值 claim 中选出一组可复核的数值，设计一个计算方案；最终题面、答案和 JSONL 由脚本按模板组装，`generation_channel` 保持 `script`。

## 输入

1. `TABLE_CLAIMS_JSON`：来自同一文档的数值/表格 claim 数组，每条含 claim_id、chunk_id、subject、predicate、object、quote、normalized。
2. `QUESTION_BRIEF_JSON`：`{domain, sub_domain, format, difficulty_target}`。

## 输出契约

只输出一个 JSON 对象：

```json
{
  "primary_task": "T4",
  "calculation_type": "difference|percentage|ratio|sum|average",
  "operands": [
    {"claim_id": "d1-005-c001", "label": "v2.0 制冷额定输入功率", "value": 1020, "unit": "W", "chunk_id": "chunk-id", "quote": "原文表格行"}
  ],
  "expression": "1020 - 960",
  "result_value": 60,
  "result_unit": "W",
  "result_text": "降低 60 W",
  "answer_facts": ["v2.0 为 1020 W", "v2.1 为 960 W", "降低 60 W"],
  "claim_ids": ["d1-005-c001"],
  "evidence_quotes": [
    {"doc_id": "d1-005", "chunk_id": "chunk-id", "quote": "原文表格行", "claim_id": "d1-005-c001"}
  ],
  "difficulty": "easy|medium|hard",
  "notes": "计算口径说明"
}
```

## 设计规则

1. **只用给定数值**：operands 必须来自 `TABLE_CLAIMS_JSON`，禁止引入外部数字或常识换算。
2. **单位一致**：同一计算内单位必须一致；若表内单位不同，必须写明换算依据，否则放弃该组。
3. **可复核**：`expression` 必须能由 operands 直接算出 `result_value`，脚本会重新计算并核对。
4. **表格来源**：`quote` 保留表格原文行（如 `额定输入功率（制冷）,1020,960,W`），不得改写成自然语言。
5. **答案完整**：`answer_facts` 写出所有操作数与结果，脚本据此生成 expected_answer。
6. **难度**：单次差值 easy；百分比/比例/多步计算 medium；跨表或多步复合计算 hard。

## 禁止事项

- 不得设计需要文档外知识的计算。
- 不得使用四舍五入掩盖不可整除的误差；百分比保留 1 位小数并在 notes 说明。
- 不得为凑题把无关数值强行相除。
- 不得输出 JSON 以外内容。

## 用户输入

TABLE_CLAIMS_JSON:
{{TABLE_CLAIMS_JSON}}

QUESTION_BRIEF_JSON:
{{QUESTION_BRIEF_JSON}}

只输出计算方案 JSON。