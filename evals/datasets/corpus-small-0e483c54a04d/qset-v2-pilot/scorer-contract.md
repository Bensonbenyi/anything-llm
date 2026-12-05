# 评分器 / Phoenix Dataset 字段契约（Pilot 验证版）

> 所属：[阶段 03 · P2](../../../plan/03-dataset-construction.md#p2pilot-流程验证复用-168-题) ｜ 状态：契约已确认（2026-12-05）
> 验证证据：[`contract-check.json`](contract-check.json)（168/168 题可投影，`missing_fields=0`，`passed=true`）

---

## 1. 目的

P7 的双 LLM 标注与 P8 的 Phoenix Dataset 绑定必须直接消费 v2 JSONL 字段，**不得在执行器中做二次映射或临时补字段**。本契约把输入、输出与 Dataset 映射固定下来，Pilot 168 题已用 `check_dataset_contract.py` 全量验证。

---

## 2. 双 LLM 标注输入契约

每个标注器（GLM 5.3 Flash 与 DeepSeek V4.1 Flash，不同 prompt）拿到的单题输入：

| 字段 | 来源 | 说明 |
|---|---|---|
| `question_id` | `id` | 题号 |
| `question` | `question` | 用户问题原文 |
| `expected_answer` | `expected_answer` | 标准答案（标注器用于核对 key facts / gold 是否充分） |
| `key_facts` | `key_facts` | 关键事实列表 |
| `gold_doc_ids` | `gold_doc_ids` | 支撑文档 |
| `format` / `domain` | 同名字段 | 题面元数据 |
| 候选 chunk | `chunks.jsonl` + `gold_doc_ids` | 标注器可查看文档 chunk 与相邻 chunk，判断证据是否充分 |

> 标注器**不得修改** `question` / `expected_answer` / `key_facts`；只能对 `answerable` / `key_facts_complete` / `gold_sufficient` / `primary_gold_chunk_ids` / `alternative_gold_chunk_ids` / `evidence_groups` / `notes` 给出独立判断。

---

## 3. 双 LLM 标注输出契约

| 字段 | 类型 | 说明 |
|---|---|---|
| `answerable` | boolean | 语料是否足以回答；T7 应为 false |
| `key_facts_complete` | boolean | `key_facts` 是否覆盖标准答案全部关键事实 |
| `gold_sufficient` | boolean | 现有 gold 是否足以支撑答案 |
| `primary_gold_chunk_ids` | string[] | 标注器认为的主要证据 chunk |
| `alternative_gold_chunk_ids` | string[] | 可独立支持答案的替代证据 |
| `evidence_groups` | object[] | 与 Schema v2 同结构 |
| `notes` | string | 判断理由、争议点 |

一致性检验口径：`answerable` / `key_facts_complete` / `gold_sufficient` 三个布尔字段分别计算 Cohen's κ；κ < 0.6 的题型修订标注规范后重标；不一致题进入人工仲裁。报告必须写明 "LLM–LLM agreement + 人工仲裁"，不得冒充人类双人 κ。

---

## 4. Phoenix Dataset 映射契约

| Phoenix 位置 | 字段 |
|---|---|
| `input` | `question` |
| `reference` | `expected_answer`、`key_facts`、`primary_gold_chunk_ids`、`alternative_gold_chunk_ids`、`evidence_groups`、`gold_chunk_ids` |
| `metadata` | `question_id`、`primary_task`、`domain`、`sub_domain`、`format`、`difficulty`、`answerable`、`version_sensitive`、`source_corpus_id`、`dataset_version`、`qset_version`、`annotation_version` |

附加规则：

1. `source_corpus_id` 必须能在 `evals/datasets/<id>/` 找到对应语料；
2. `dataset_version` / `qset_version` / `annotation_version` 来自 `dataset-version.json`，同一 Dataset 内必须一致；
3. `gold_chunk_ids` 是兼容并集，评分器优先使用 `primary_gold_chunk_ids` / `alternative_gold_chunk_ids` / `evidence_groups`；
4. 鲁棒性题的 `robustness` 字段进入 metadata（`scenario` / `variant_type` / `expected_behavior` / `base_question_id`），P6/P8 单独建 Dataset。

---

## 5. 验证结果（Pilot）

```json
{
  "contract_version": "pilot-contract-v1",
  "questions": 168,
  "phoenix_records": 168,
  "annotation_inputs": 168,
  "missing_fields": [],
  "passed": true
}
```

- 覆盖全部 T1–T9（T1 32 / T2 19 / T3 24 / T4 19 / T5 16 / T6 13 / T7 24 / T8 13 / T9 8）；
- T6 history、T7 五类结构、T9 version_context、T8 distractor、T3 evidence_groups 均通过契约检查；
- 本契约只验证“可投影”，真实双 LLM 标注在 P7 执行、真实 Phoenix 灌入在 P8 执行。

---

## 6. 使用方式

- P7：把 `qset-v1/*.jsonl` 按第 2 节投影为标注输入，按第 3 节收集输出并计算 κ；
- P8：把 `qset-v1/*.jsonl` 按第 4 节投影为 Phoenix Dataset 记录；
- 任何字段新增/改名，先改 Schema v2 README 与本契约，再改 P7/P8 执行器；不得在代码中私自定义映射。