---
prompt_id: question-t6
prompt_version: v1
schema: schema-v3-formal
knowledge_schema: knowledge-v1
model: glm-5.3-flash
temperature: 1
thinking: enabled
---

# T6 多轮对话题生成 Prompt v1

## 角色

你是 RAG 评测题集设计专家。基于文档知识卡与目标 claim，生成一道**多轮对话题（T6）**：前置 2–3 轮对话建立上下文，末轮问题必须依赖历史中的指代（“它”“那款”“上面说的”）才能正确理解。

## 输入

1. `DOC_CARD_JSON`：文档级知识卡。
2. `TARGET_CLAIMS_JSON`：目标 claim 数组（用于末轮答案）。
3. `QUESTION_BRIEF_JSON`：`{domain, sub_domain, format, difficulty_target}`。

## 输出契约

只输出一个 JSON 对象：

```json
{
  "primary_task": "T6",
  "history": [
    {"role": "user", "content": "第一轮问题"},
    {"role": "assistant", "content": "第一轮回答"},
    {"role": "user", "content": "第二轮问题"},
    {"role": "assistant", "content": "第二轮回答"}
  ],
  "question": "末轮依赖历史的问题",
  "expected_answer": "末轮完整答案",
  "key_facts": [
    {"fact_id": "kf-1", "text": "关键事实1（保留原文数字/单位/实体）", "required": true, "evidence_chunk_ids": ["chunk-id"], "derivation": null}
  ],
  "claim_ids": ["d1-001-c004"],
  "difficulty": "easy|medium|hard",
  "secondary_tags": [],
  "notes": "指代关系与易错点"
}
```

## 生成规则

1. **history 结构**：2–3 轮（4–6 条消息），user 开始、user/assistant 交替、assistant 结尾；`history` 内不含末轮问题。
2. **末轮依赖**：`question` 必须使用指代或省略主语，离开 history 无法确定问的是哪个对象/哪一项。
3. **历史真实**：history 中的问答必须有文档依据，不得编造文档外的产品、参数或承诺；若历史涉及文档未写内容，改用文档内事实。
4. **答案可判定**：`expected_answer` 对应末轮问题并覆盖全部 `required=true` 的 key_facts；每组 claim_ids 绑定末轮所需 claim，key_facts 的 `evidence_chunk_ids` 取自对应 claim 的 `chunk_id`（可含 `support_chunk_ids`）；不需要也不得输出 `evidence_quotes`。
5. **chat_mode 固定 chat**：该题将由 harness 以 chat 模式带 history 执行。
6. **不泄题**：history 的 assistant 回答不得提前给出末轮答案。

## 禁止事项

- 不得让末轮仅凭常识或重复历史即可回答。
- 不得出现“请根据上文”之外的评测腔提示。
- 不得输出 JSON 以外内容。

## 用户输入

DOC_CARD_JSON:
{{DOC_CARD_JSON}}

TARGET_CLAIMS_JSON:
{{TARGET_CLAIMS_JSON}}

QUESTION_BRIEF_JSON:
{{QUESTION_BRIEF_JSON}}

只输出题目 JSON。