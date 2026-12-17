# 语料库 v2 源文档输出 Schema（corpus-doc-generate 输出契约）

> 所属：[阶段 03 正式计划](../../plan/03-dataset-construction.md) ｜ 方案依据：[RAG_EVAL_PLAN.md](../../../RAG_EVAL_PLAN.md) 第 3.2 节 ｜ 更新：2026-12-17
> 对应 Prompt：[`corpus-doc-generate.v1.md`](../prompts/corpus-doc-generate.v1.md) ｜ 审计 Prompt：[`corpus-doc-audit.v1.md`](../prompts/corpus-doc-audit.v1.md)
> 账本 Schema：[`cluster-ledger-schema.md`](cluster-ledger-schema.md)
> 校验工具：`python3 evals/corpus-full/tools/validate_corpus_v2.py --ledger <dir> --docs <dir>`

本 Schema 冻结 [`corpus-doc-generate.v1.md`](../prompts/corpus-doc-generate.v1.md) 的 JSON 输出契约：生成 Prompt 的输出字段必须与本文严格一致；任何字段增删都要升 Schema/Prompt 版本。

---

## 1. 两种输出形态

### 1.1 成功：`status = "ok"`

| 字段 | 类型 | 必填 | 约束与说明 |
|---|---|---|---|
| `status` | enum | ✅ | 固定 `"ok"` |
| `doc_id` | string | ✅ | 格式 `d{1-8}-{3位序号}`，必须出现在所属 Cluster Ledger 的 `documents` 中 |
| `format` | enum(pdf,docx,xlsx,md) | ✅ | 必须与账本 `documents[].format` 一致 |
| `metadata` | object | ✅ | 见 §2 |
| `entities_used` | object[] | ✅ | 非空；`{entity_id, name_used, role_in_doc}`；`entity_id` 必须在账本 `entities` 中，`name_used` 必须是该实体的规范名/简称/英文名/法定名/别名之一 |
| `numeric_facts_used` | object[] | ✅ | `{fact_id, value_text_used, location}`；`fact_id` 必须在账本 `numeric_facts` 中；`value_text_used` 必须包含账本数值数字与单位 |
| `version_changes_used` | object[] | ✅ | `{change_id, field, old_value, new_value}`；`change_id` 必须在账本 `version_changes` 中，且 `field/old_value/new_value` 与账本一致（无版本变更时为空数组） |
| `content` | string / object | ✅ | 见 §3；`format=xlsx` 时为 `{sheets:[...]}` 对象，其余格式为 Markdown 字符串 |
| `self_check` | object | ✅ | 见 §4 |

不允许出现 §1.1 之外的其他顶层字段（校验器报 `unknown_field`）。

### 1.2 失败：`status = "error"`

账本缺字段或约束无法同时满足时，只输出：

```json
{"status": "error", "code": "missing_ledger_field|constraint_conflict", "message": "缺什么字段或什么冲突"}
```

| 字段 | 类型 | 必填 | 约束 |
|---|---|---|---|
| `status` | enum | ✅ | 固定 `"error"` |
| `code` | enum | ✅ | `missing_ledger_field` 或 `constraint_conflict` |
| `message` | string | ✅ | 非空，说明需补充的账本字段或冲突原因 |

`error` 输出本身通过契约校验（它表示这篇文档需要回到账本补齐信息，不是可入库成品）。

---

## 2. `metadata`

| 字段 | 类型 | 必填 | 约束与说明 |
|---|---|---|---|
| `title` | string | ✅ | 文档完整标题 |
| `domain` | enum(D1–D8) | ✅ | 必须等于账本 `domain` |
| `sub_domain` | string | ✅ | 必须以 `{domain}.` 开头 |
| `version` | string | ✅ | 文档版本；非 `n/a` 时必须与账本 `documents[].version` 一致 |
| `doc_number` | string | ✅ | 虚构文档编号；簇内/跨簇不得重复 |
| `publish_date` | string | ✅ | `YYYY-MM` / `YYYY-MM-DD` / `not-stated`，必须是真实合法日期 |
| `fictional_disclaimer` | string | ✅ | 必须包含“虚构”且包含“RAG”或“评测”，如“本文为虚构语料，仅用于 RAG 评测，不构成任何建议。” |

---

## 3. `content`

### 3.1 Markdown（`format ∈ pdf/docx/md`）

- 非空字符串，包含 `#` / `##` 级标题（至少一个 `^#{1,6}\s` 标题）；
- 中文文档（D1–D5、D7、D8 的非 XLSX）：汉字数 **3000–3600**（按 `[一-鿿]` 计数）；
- D6 技术文档（英文）：英文单词数 **≥ 650** 且非空白字符 **≥ 3800**；
- 正文出现的事实、实体、数值、日期、版本差异全部来自账本；
- PDF/DOCX 由 Markdown 源确定性渲染，不依赖图片。

### 3.2 XLSX（`format = xlsx`）

`content` 必须是对象，只允许一个字段 `sheets`：

```json
{
  "sheets": [
    {
      "name": "整机参数",
      "headers": ["项目", "LF-X7A（v2.0）", "LF-X7C（v2.1）"],
      "rows": [["额定制冷量", "3500 W", "3600 W"]]
    }
  ]
}
```

- `sheets` 非空；每个 sheet 必须有非空 `name`、非空字符串数组 `headers`、非空数组 `rows`；
- 每行 `row` 是数组，列数必须等于 `headers` 长度；单元格只能是字符串或数字；
- 每行第一列必须是可识别的行标识（项目/实体/版本），不得为空白；
- 解析文本（title + 声明 + sheet 名 + 表头 + 所有单元格拼接）非空白字符 **≥ 1800**；
- 多 sheet 数据与正文、账本一致。

### 3.3 通用内容门

- 占位/模板残留：禁止 `{{` / `}}`、`XXX`、`某某`、`片片`、`returns 407, not 407`；
- 日期：禁止非法日期（如 `2025-12-35`、月份 >12、不存在的日历日期）；
- 不得出现账本之外的实体/数值/日期/版本变化（由独立审计 `corpus-doc-audit.v1` 与程序校验继续把关）；
- 合规：禁止真实品牌/人物/机构/PII/真实论文判例作品/真实密钥/攻击代码；域名仅用 `.example`。

---

## 4. `self_check`

| 字段 | 类型 | 必填 | 约束 |
|---|---|---|---|
| `entity_consistent` | boolean | ✅ | 必须为 `true` |
| `numeric_consistent` | boolean | ✅ | 必须为 `true` |
| `date_valid` | boolean | ✅ | 必须为 `true` |
| `version_consistent` | boolean | ✅ | 必须为 `true` |
| `no_duplicate_content` | boolean | ✅ | 必须为 `true` |
| `fictional_disclaimer_present` | boolean | ✅ | 必须为 `true` |
| `issues` | string[] | ✅ | 自检发现但已说明的问题列表；无则 `[]` |

任一布尔项不为 `true` 判 ERROR（`self_check_failed`），该篇不得进入审计/入库。

---

## 5. 校验规则（`validate_corpus_v2.py`）

| code | 触发条件 |
|---|---|
| `not_object` / `missing_field` / `empty_field` / `unknown_field` / `invalid_type` / `invalid_enum` | 结构契约不满足 |
| `doc_not_in_ledger` / `format_mismatch` / `domain_mismatch` / `version_mismatch` | 文档与所属 Cluster Ledger 不一致 |
| `entity_unknown` / `entity_name_mismatch` / `entities_used_empty` | 引用了账本外实体或非法称呼 |
| `numeric_fact_unknown` / `numeric_fact_value_mismatch` | 引用了账本外数值事实，或值与账本不符 |
| `version_change_unknown` / `version_change_mismatch` | 引用了账本外版本变更，或字段/新旧值与账本不符 |
| `xlsx_sheets_invalid` / `xlsx_sheet_invalid` / `xlsx_headers_invalid` / `xlsx_rows_invalid` / `xlsx_row_identifier_missing` | XLSX 结构不合约 |
| `content_empty` / `markdown_heading_missing` | Markdown 缺失/无标题 |
| `length_too_short` / `length_too_long` | 字数/字符量不达标或中文超 3600 字 |
| `residue_placeholder` / `illegal_date` | 模板占位残留 / 非法日期 |
| `disclaimer_invalid` / `self_check_failed` | 虚构声明不合规 / 自检未通过 |

> 契约校验通过 ≠ 语料合格：还需要 P2 程序校验（实体映射、数值复算、表格正文一致、重复检测等）+ `corpus-doc-audit.v1` 独立审计（ERROR=0）+ 人工抽检（≥30%，准确率 ≥95%）。流程见 [`annotation-sop-v3.md`](annotation-sop-v3.md)。
