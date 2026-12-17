# Cluster Ledger Schema（语料库 v2 · 簇级事实账本）

> 所属：[阶段 03 正式计划](../../plan/03-dataset-construction.md) ｜ 方案依据：[RAG_EVAL_PLAN.md](../../../RAG_EVAL_PLAN.md) 第 3.2 节 ｜ 更新：2026-12-17
> 生成规则：[`corpus-generation-rules.md`](corpus-generation-rules.md) 第 2 节 ｜ 生成 Prompt：[`corpus-doc-generate.v1.md`](../prompts/corpus-doc-generate.v1.md)
> 校验工具：`python3 evals/corpus-full/tools/validate_corpus_v2.py --ledger <file|dir>`

Cluster Ledger（簇级账本）是同一主题簇 5 篇文档的**唯一事实来源**：所有实体名、数值、日期、版本差异必须先冻结在账本里，文档只能引用账本内容，不能自造。语料 `corpus-full-v2` 的规模是 8 领域 × 10 簇 × 5 篇 = 400 篇（每领域 50 篇）。

---

## 1. 顶层结构

| 字段 | 类型 | 必填 | 约束与说明 |
|---|---|---|---|
| `cluster_id` | string | ✅ | 格式 `D{1-8}-c{1-2}`（如 `D1-c1`），前缀领域必须与 `domain` 一致 |
| `domain` | enum(D1–D8) | ✅ | 顶层领域 |
| `entities` | object[] | ✅ | 实体表，至少 1 条；见 §2 |
| `numeric_facts` | object[] | ✅ | 数值事实表，可为空数组（但正文出现的数字必须能在这里找到来源）；见 §3 |
| `version_changes` | object[] | ✅ | 版本变更表，可为空数组（无版本对的簇）；见 §4 |
| `documents` | object[] | ✅ | 本簇文档清单，至少 1 条；语料 v2 每簇应为 5 篇；见 §5 |

不允许出现上述之外的顶层字段（校验器报 `unknown_field`）。

---

## 2. `entities[]` 实体表

| 字段 | 类型 | 必填 | 约束与说明 |
|---|---|---|---|
| `entity_id` | string | ✅ | 簇内唯一（如 `E1`） |
| `kind` | enum | ✅ | `company / product / drug / person / place / api / work` |
| `canonical_name` | string | ✅ | 规范名；簇内所有文档必须使用同一规范名/别名；不得含重复后缀（如“片片”） |
| `short_name` | string | 否 | 简称；无则空字符串 |
| `english_name` | string | 否 | 英文名；无则空字符串 |
| `legal_name` | string | 否 | 法定名称（公司/机构类实体适用）；无则空字符串 |
| `aliases` | string[] | 否 | 别名/型号/编号；无则 `[]` |
| `version` | string | 否 | 实体版本（如 `v2.1`），无则 `"n/a"` |
| `attributes` | object | 否 | 扩展属性，如剂型、规格；无则 `{}` |

硬约束：
- 同一 `canonical_name` 在一个簇内不得重复（校验器 `duplicate_entity_name`）；
- 实体的规范名/简称/英文名/法定名/别名都算合法称呼；文档的 `entities_used[].name_used` 必须命中其中之一；
- 不同簇不得共用同一法定公司名、文档编号或人物/药品/产品实体（跨簇检查由 P2 批处理与审计负责）。

---

## 3. `numeric_facts[]` 数值事实表

| 字段 | 类型 | 必填 | 约束与说明 |
|---|---|---|---|
| `fact_id` | string | ✅ | 簇内唯一（如 `F1`） |
| `subject` | string | ✅ | 数值所属实体/对象（通常对应账本实体规范名） |
| `predicate` | string | ✅ | 指标/属性名，完整不截断（如 `额定制冷量`） |
| `value` | number / string | ✅ | 数值本体（推荐数字，如 `3600`；或带值字符串，如 `"18–28"`） |
| `unit` | string | 否 | 单位（如 `W`、`%`、`m³/h`）；无单位写 `""` |
| `source_doc` | string | 否 | 主要出处：`doc_id`（如 `d1-001`）或来源说明；若形如 `dN-NNN` 必须在 `documents` 中存在 |
| `derived_from` | string / null | 否 | 派生数值的公式/推导说明（如 `(1020 - 960) / 1020 * 100 = 5.9%`）；非派生写 `null` |

硬约束：
- 百分比必须在 0–100% 内、阈值区间严格有序、差值/合计可复算——这些检查在 P2 程序校验（`check_corpus.py` + 领域校验）中执行，但账本必须先把公式写进 `derived_from`；
- 表格与正文、摘要与结论中的同一指标必须与账本 `value`/`unit` 完全一致；
- 文档 `numeric_facts_used[].value_text_used` 必须包含账本数值数字与单位。

---

## 4. `version_changes[]` 版本变更表

| 字段 | 类型 | 必填 | 约束与说明 |
|---|---|---|---|
| `change_id` | string | ✅ | 簇内唯一（如 `C1`） |
| `old_version` | string | ✅ | 旧版本（如 `v2.0`） |
| `new_version` | string | ✅ | 新版本（如 `v2.1`），不得与 `old_version` 相同 |
| `field` | string | ✅ | 变化字段/属性（如 `额定制冷量`） |
| `old_value` | string / number | ✅ | 旧值（如 `3500 W`） |
| `new_value` | string / number | ✅ | 新值（如 `3600 W`），不得与 `old_value` 相同（防 `27→27` 占位残留） |

硬约束：
- 版本对文档只能按 `version_changes` 变化；头部修订摘要、正文修订说明、对照表、实际正文四处必须逐项一致；
- 文档 `version_changes_used[]` 的 `field / old_value / new_value` 必须与账本逐字（归一化空白后）一致。

---

## 5. `documents[]` 文档清单

| 字段 | 类型 | 必填 | 约束与说明 |
|---|---|---|---|
| `doc_id` | string | ✅ | 全局唯一，格式 `d{1-8}-{3位序号}`（如 `d1-001`），前缀领域与 ledger `domain` 一致 |
| `format` | enum(pdf,docx,xlsx,md) | ✅ | 与全局格式配额一致（400 篇：PDF 103 / DOCX 88 / XLSX 53 / MD 156） |
| `version` | string | ✅ | 文档版本；无版本写 `n/a` |
| `role` | string | ✅ | 文档角色（如 `manual_new` / `manual_old` / `spec_table` / `faq` / `warranty`） |

---

## 6. 最小示例

```json
{
  "cluster_id": "D1-c1",
  "domain": "D1",
  "entities": [
    {"entity_id": "E1", "kind": "product", "canonical_name": "岚风 X7",
     "short_name": "X7", "english_name": "Lanfeng X7", "legal_name": "",
     "aliases": ["LF-X7C"], "version": "v2.1", "attributes": {}}
  ],
  "numeric_facts": [
    {"fact_id": "F1", "subject": "岚风 X7", "predicate": "额定制冷量",
     "value": 3600, "unit": "W", "source_doc": "d1-001", "derived_from": null}
  ],
  "version_changes": [
    {"change_id": "C1", "old_version": "v2.0", "new_version": "v2.1",
     "field": "额定制冷量", "old_value": "3500 W", "new_value": "3600 W"}
  ],
  "documents": [
    {"doc_id": "d1-001", "format": "pdf", "version": "v2.1", "role": "manual_new"}
  ]
}
```

---

## 7. 校验规则（`validate_corpus_v2.py`）

| code | 级别 | 触发条件 |
|---|---|---|
| `not_object` / `missing_field` / `empty_field` / `unknown_field` / `invalid_type` / `invalid_enum` | ERROR | 结构契约不满足 |
| `invalid_id` / `cluster_domain_mismatch` / `invalid_doc_id` / `doc_domain_mismatch` / `duplicate_doc_id` | ERROR | ID 格式或归属错误 |
| `duplicate_entity_id` / `duplicate_entity_name` / `residue_suffix` | ERROR | 实体重复或含“片片”等重复后缀 |
| `duplicate_fact_id` / `unknown_source_doc` | ERROR | 数值事实重复或来源文档不存在 |
| `duplicate_change_id` / `version_change_noop` | ERROR | 版本变更重复，或 old=new（占位残留） |

账本校验通过只是第一步；单篇文档生成后还要按 [`corpus-v2-source-schema.md`](corpus-v2-source-schema.md) 逐篇校验。
