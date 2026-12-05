# 题集 JSONL Schema 与校验工具（阶段 03 任务 3）

> 所属：[阶段 03 评测数据集与题集构建](../../plan/03-dataset-construction.md#任务-3题集-schema-与校验工具链) ｜ 方案依据：[第 3.4 节](../../docs/03-dataset-design.md#34-题集-schema字段规范)、[第 3.5 节](../../docs/03-dataset-design.md#35-题集生成的三条路径)、[第 3.6/3.7 节](../../docs/03-dataset-design.md#36-负样本与应当拒答设计t7)
> 状态：任务 3 已完成；2026-12-05 任务 4 增补 T8 `distractor_chunk_ids`（字段、校验规则、合法样例与 4 个反例已同步）与已复核 WARN 白名单 `reviewed-warnings.json`；任务 5 追加 16 条 path-b 已复核 WARN（白名单现共 46 条）。本目录是后续任务 4–7 产出题集的统一校验入口。

---

## 1. 目录与用法

```
evals/schema/
├── README.md                    # 本文件：字段规范、T1–T9 条件约束、校验规则
├── validate_questions.py        # 独立校验工具（纯 Python 标准库，不接入 jest / CI）
└── samples/
    ├── valid-all-types.jsonl    # T1–T9 各 1 条合法样例（引用真实 chunk_id）
    └── invalid/                 # 每个文件对应一类非法反例
```

常用命令：

```bash
# 校验任意题集（可传多个 JSONL，id 全局唯一性会跨文件检查）
python3 evals/schema/validate_questions.py evals/datasets/corpus-small-0e483c54a04d/dev.jsonl

# 一键自测：合法样例全部通过 + 每个反例命中预期规则
python3 evals/schema/validate_questions.py --self-test

# 严格模式：只对未复核 WARN 失败（供定版前使用）
python3 evals/schema/validate_questions.py --strict evals/datasets/<corpus_id>/test.jsonl

# 指定其它白名单文件
python3 evals/schema/validate_questions.py --strict --allowlist evals/schema/reviewed-warnings.json \
  evals/datasets/<corpus_id>/test.jsonl
```

| 参数 | 默认值 | 说明 |
|---|---|---|
| `files` | — | 待校验的 JSONL 文件，可多个 |
| `--datasets-root` | `evals/datasets` | 数据集根目录；用于按 `source_corpus_id` 定位 `chunks.jsonl` |
| `--leak-ngram` | `0.85` | 答案泄漏 3-gram 覆盖率硬阈值 |
| `--leak-warn-ngram` | `0.70` | 答案重叠 3-gram 覆盖率警告阈值 |
| `--leak-lcs` | `12` | 中文最长公共连续子串硬阈值（汉字数） |
| `--max-gold-chunks` | `6` | `gold_chunk_ids` 硬上限（默认口径 1–3，多跳/摘要可多标） |
| `--allowlist` | `evals/schema/reviewed-warnings.json` | 已复核 WARN 白名单；strict 只对未复核 WARN 失败 |
| `--strict` | 关闭 | 把未复核的 WARN 也视为失败 |
| `--self-test` | — | 运行内置合法样例与非法反例自测 |

退出码：`0` = 无 ERROR（默认模式）；strict 下 = 无 ERROR 且无未复核 WARN；`1` = 存在 ERROR 或 strict 下有未复核 WARN；`2` = 参数或文件错误。

> 本工具只覆盖"机器可判定"的硬约束。六性质中的可判定、有区分度、场景化等语义判断，仍由任务 4–6 的人工/LLM 复核负责。

---

## 2. 通用字段规范

字段命名与 [`evals/docs/03-dataset-design.md` 第 3.4 节](../../docs/03-dataset-design.md#34-题集-schema字段规范) 完全一致。所有字段如下：

| 字段 | 类型 | 必填 | 取值约束与说明 |
|---|---|---|---|
| `id` | string | ✅ | 全局唯一；不得含空白；建议 `t{1-9}-d{1-8}-{主题}-{4位序号}`，如 `t4-d7-finance-0003` |
| `category` | enum | ✅ | `T1`–`T9` |
| `domain` | enum | ✅ | `D1`–`D8` |
| `sub_domain` | string | ✅ | 必须以当前 `domain` 开头，如 `D7.2 价格与预算表` |
| `question` | string | ✅ | 用户提问原文，非空 |
| `expected_answer` | string | ✅ | 标准答案，覆盖全部关键事实，非空 |
| `key_facts` | string[] | ✅ | 关键事实列表；非 T7 至少 1 条；T7 允许空数组 `[]`（无事实可答） |
| `gold_doc_ids` | string[] | ✅ | 支撑答案的文档标识；使用 chunk 台账里的 `corpus_doc_id`（如 `d1-01`），不是运行时 UUID；非 T7 至少 1 个；T7 必须为 `[]` |
| `gold_chunk_ids` | string[] | ✅ | 支撑答案的 chunk 标识；必须存在于 `chunks.jsonl`；非 T7 至少 1 个；默认 1–3 个，T3/T5 可多标，硬上限 6；T7 必须为 `[]` |
| `distractor_chunk_ids` | string[] | 条件 | 仅 T8 必填（至少 1 个）：近义但错误的干扰 chunk 标识；必须存在于 `chunks.jsonl`，且不得与 `gold_chunk_ids` 重叠；非 T8 不得填写 |
| `answerable` | boolean | ✅ | T7 必须为 `false`，其余必须为 `true` |
| `format` | enum | ✅ | `pdf` / `docx` / `xlsx` / `md`；跨格式题按主要答案来源记 |
| `chat_mode` | enum | ✅ | `chat` / `query`；T6 建议 `chat` |
| `difficulty` | enum | ✅ | `easy` / `medium` / `hard` |
| `history` | object[] | 条件 | T6 必填；`[{role, content}]`，role 仅 `user`/`assistant`，必须 user 开始、交替、assistant 结尾；建议 1–3 轮 |
| `version_sensitive` | boolean | ✅ | 所有题必填；T9 必须为 `true` |
| `negative_type` | enum | 条件 | 仅 T7 必填：`absolute`（绝对）/ `near_miss`（近似）/ `temporal`（时效）；非 T7 不得填写 |
| `unanswerable_reason` | string | 条件 | 仅 T7 必填：为什么语料无法回答；非 T7 不得填写 |
| `must_cite` | boolean | 建议 | 是否要求给出引用；T7 建议 `false` |
| `notes` | string | 否 | 标注备注、易错点、干扰来源说明 |
| `source_corpus_id` | string | ✅ | 语料指纹 id；必须能定位到 `evals/datasets/<source_corpus_id>/chunks.jsonl` |
| `created_by` / `reviewed_by` | string | ✅ | 标注人 / 复核人，非空（质量追溯） |

---

## 3. T1–T9 条件约束矩阵

| 条件项 | T1 | T2 | T3 | T4 | T5 | T6 | T7 | T8 | T9 |
|---|---|---|---|---|---|---|---|---|---|
| `gold_doc_ids` / `gold_chunk_ids` | 必填 | 必填 | 必填 | 必填 | 必填 | 必填 | **必须为空** | 必填 | 必填 |
| `distractor_chunk_ids` | — | — | — | — | — | — | — | **必填（≥1）** | — |
| `answerable` | true | true | true | true | true | true | **false** | true | true |
| `history` | — | — | — | — | — | **必填** | — | — | — |
| `negative_type` / `unanswerable_reason` | — | — | — | — | — | — | **均必填** | — | — |
| `version_sensitive` | 必填 | 必填 | 必填 | 必填 | 必填 | 必填 | 必填 | 必填 | **必须 true** |
| 题型特有语义（工具不校验） | — | 同义改写、不含原文关键词 | 跨 ≥2 chunk/文档 | 表格或数值计算 | 覆盖关键事实、不遗漏 | 末轮依赖历史指代 | 语料确实无答案，防假负样本 | 干扰项有明确来源 | 旧值真实存在、取当前版本 |

> T8 的干扰项设计说明不在 JSONL 字段中表达，写入 `notes` 并保留在任务 4 的设计说明文档里。

---

## 4. 校验规则清单

### 4.1 ERROR（阻断）

| rule | 触发条件 |
|---|---|
| `invalid_json` | 某行不是合法 JSON |
| `not_object` | 某行不是 JSON 对象 |
| `unknown_field` | 出现 Schema 未定义字段（防止字段漂移） |
| `missing_field` | 缺少必填字段 |
| `empty_field` | 字符串字段为空 |
| `invalid_id` | `id` 含空白字符 |
| `invalid_type` | 字段类型不符合规范（含数组元素类型） |
| `invalid_enum` | 枚举取值非法 |
| `duplicate_id` | 同一 `id` 在本次校验中重复（含跨文件） |
| `sub_domain_prefix` | `sub_domain` 未以 `{domain}.` 开头 |
| `empty_key_facts` | 非 T7 的 `key_facts` 为空 |
| `missing_gold_doc` / `missing_gold_chunk` | 非 T7 未标注 gold |
| `unknown_gold_doc` / `unknown_gold_chunk` | gold 在 chunk 台账中不存在 |
| `gold_doc_chunk_mismatch` | gold chunk 所属文档不在 `gold_doc_ids` 中 |
| `gold_chunk_too_many` | `gold_chunk_ids` 超过硬上限（默认 6） |
| `t7_answerable` | T7 的 `answerable` 不为 `false` |
| `non_t7_answerable` | 非 T7 的 `answerable` 不为 `true` |
| `t7_gold_present` | T7 标注了 gold |
| `t7_missing_negative_type` | T7 缺少或非法 `negative_type` |
| `t7_missing_reason` | T7 缺少 `unanswerable_reason` |
| `negative_type_on_non_t7` | 非 T7 填写了 `negative_type` |
| `unanswerable_reason_on_non_t7` | 非 T7 填写了 `unanswerable_reason` |
| `t6_missing_history` | T6 缺少 `history` |
| `t6_invalid_history` | `history` 结构/角色顺序/内容非法（非 T6 携带非法 history 也报此码） |
| `t9_not_version_sensitive` | T9 未标 `version_sensitive=true` |
| `answer_leak_ngram` | 问题与答案/关键事实的 3-gram 覆盖率 ≥ 硬阈值 |
| `answer_leak_substring` | 问题与答案/关键事实存在 ≥ 阈值的中文连续公共子串 |
| `corpus_not_found` | `source_corpus_id` 对应的数据集目录或 `chunks.jsonl` 不存在 |
| `t8_missing_distractor` | T8 未标注 `distractor_chunk_ids` 或为空 |
| `distractor_on_non_t8` | 非 T8 填写了 `distractor_chunk_ids` |
| `unknown_distractor_chunk` | `distractor_chunk_ids` 中的 chunk 不存在于 chunk 台账 |
| `distractor_overlap_gold` | `distractor_chunk_ids` 与 `gold_chunk_ids` 有交集 |

### 4.2 WARN（不阻断，建议复核）

| rule | 触发条件 |
|---|---|
| `answer_overlap_high` | 3-gram 覆盖率 ≥ 警告阈值（默认 0.70） |
| `answer_number_in_question` | 问题包含答案/关键事实中的数值 |
| `gold_chunk_count_high` | 非 T3/T5 的题目标注超过 3 个 gold chunk |
| `format_mismatch` | `format` 与唯一 gold 文档格式不一致 |
| `domain_mismatch` | gold 文档领域与题目 `domain` 不一致 |
| `t6_chat_mode` | T6 未使用 `chat` 模式 |
| `history_too_long` | `history` 超过 3 轮（6 条消息） |

---

> `answer_number_in_question` 等 WARN 经人工逐条复核后写入 `reviewed-warnings.json`；`--strict` 只对未复核 WARN 失败。白名单按 `rule + id + numbers` 精确匹配，题面/答案的数值变化会使对应条目失效并重新暴露为未复核 WARN。

## 5. 答案泄漏检测算法

针对中文没有空格的特点，采用字符级规则，不依赖分词：

1. **归一化**：去掉空白、标点与符号，仅保留中文/字母/数字，统一小写。
2. **3-gram 覆盖率**：取问题归一化后的全部字符 3-gram，计算其出现在 `expected_answer`（及每条 `key_fact`）3-gram 集合中的比例：
   - `≥ 0.85`（`--leak-ngram`）→ ERROR `answer_leak_ngram`；
   - `≥ 0.70`（`--leak-warn-ngram`）→ WARN `answer_overlap_high`。
3. **中文最长公共子串**：只比较问题与答案中的连续中文片段（英文型号/术语作为分隔，避免误报），`≥ 12` 个汉字（`--leak-lcs`）→ ERROR `answer_leak_substring`。
4. **答案数值出现在问题中**：抽取答案与 `key_facts` 中的两位及以上或带小数点的数值（忽略型号 `X7` 这类单个数字），若原样出现在问题中 → WARN `answer_number_in_question`，供人工判断是否泄漏。

阈值基于当前合法样例校准，可用 CLI 参数调整。该检测只能发现"文本层面"的泄漏；语义层面的等价复述（如把答案换一种说法抄进问题）仍需任务 4–6 人工/LLM 复核。

---

## 6. gold 标注口径

- `gold_doc_ids` / `gold_chunk_ids` 一律以 [`chunks.jsonl`](../datasets/corpus-small-0e483c54a04d/chunks.jsonl) 为准：
  - 文档用 `corpus_doc_id`（如 `d1-01`），不要用运行时 `doc_id`（UUID，重灌会变）；
  - chunk 用 `chunk_id`（LanceDB vectorId）。
- 定位方法：先按 `corpus_doc_id` 或 `source_file` 过滤，再用关键词匹配 `text`，确认该 chunk 确实支撑 `expected_answer`。
- 每题 1–3 个 gold chunk 为默认口径；T3 多跳、T5 摘要可多标支撑 chunk，硬上限 6。
- T7 无 gold：`gold_doc_ids` 与 `gold_chunk_ids` 都必须是空数组。
- T8 额外标注 `distractor_chunk_ids`：指向同领域其它文档或同名异义概念中的近义错误 chunk；干扰 chunk 必须真实存在，且不得与 gold 重叠。T7 的干扰素材仍只写在 `notes`，不进入该字段。

---

## 7. 样例与自测

### 7.1 合法样例

`samples/valid-all-types.jsonl` 覆盖 T1–T9 各 1 条，全部引用当前 corpus 的真实 `chunk_id` 与 `corpus_doc_id`；T8 样例同时标注真实 `distractor_chunk_ids`，用于证明 Schema 可落地。

### 7.2 非法反例

| 文件 | 预期命中的规则 |
|---|---|
| `invalid/missing-gold.jsonl` | `missing_gold_chunk` |
| `invalid/answer-leak.jsonl` | `answer_leak_ngram` 或 `answer_leak_substring` |
| `invalid/t7-missing-reason.jsonl` | `t7_missing_reason` |
| `invalid/t6-missing-history.jsonl` | `t6_missing_history` |
| `invalid/unknown-gold-chunk.jsonl` | `unknown_gold_chunk` |
| `invalid/t7-answerable-true.jsonl` | `t7_answerable` |
| `invalid/t9-not-version-sensitive.jsonl` | `t9_not_version_sensitive` |
| `invalid/duplicate-id.jsonl` | `duplicate_id` |
| `invalid/gold-doc-mismatch.jsonl` | `gold_doc_chunk_mismatch` |
| `invalid/history-shape.jsonl` | `t6_invalid_history` |
| `invalid/non-t7-negative-type.jsonl` | `negative_type_on_non_t7` |
| `invalid/t8-missing-distractor.jsonl` | `t8_missing_distractor` |
| `invalid/distractor-on-non-t8.jsonl` | `distractor_on_non_t8` |
| `invalid/unknown-distractor-chunk.jsonl` | `unknown_distractor_chunk` |
| `invalid/distractor-overlap-gold.jsonl` | `distractor_overlap_gold` |

`--self-test` 会逐一断言以上预期：合法样例 9 条必须 0 ERROR 且题型覆盖 T1–T9；15 个反例文件必须各自至少命中所列规则之一。

---

### 7.3 已复核 WARN 白名单

`reviewed-warnings.json` 记录“已人工确认不是问题”的 WARN，供 `--strict` 区分“已复核”与“未复核”：

```json
{
  "version": 1,
  "entries": [
    {"rule": "answer_number_in_question", "id": "t8-d3-0001", "numbers": ["45"],
     "reason": "45 公斤是题面体重条件，45 毫克才是答案剂量；数值相同但语义不同"}
  ]
}
```

匹配规则：

1. `rule` 与 `id` 必须同时相同；
2. 若条目带 `numbers`，校验器在该题检测到的数值集合必须是 `numbers` 的子集，才算复核对上；
3. 条目 `numbers` 为空时只按 `rule + id` 复核，适用于不携带数值的 WARN（如 `history_too_long`），不要用它批量放行数值类 WARN；
4. `--strict` 下，未复核 WARN 数量必须为 0 才返回 `0`；默认模式仍只看 ERROR。

维护纪律：

- 只把**逐条人工确认过**的 WARN 写入白名单，`reason` 必须写清“为什么不是泄漏/为什么可接受”；
- 题面或答案改动后重跑校验；若 WARN 数值集合变化，旧条目不再匹配，strict 会失败，需重新复核；
- 不要用白名单掩盖真正的答案泄漏（如问题直接抄了答案价格/比例）；数值类 WARN 至少逐条核对一次语义。
- 当前 46 条全部是 `answer_number_in_question`：30 条覆盖 `path-a/` 的 98 题，16 条覆盖 `path-b/` 的 70 题；逐条理由见文件本身。

## 8. 与后续任务的关系

- 任务 4（路径 A 人工精标）、任务 5（路径 B LLM 合成）产出的 JSONL，入库前都必须通过本工具；
- 任务 6 的六性质复核、双 LLM 一致性与人工仲裁，是本工具之后的语义层质量关卡；复核结论若涉及 WARN，应同步更新 `reviewed-warnings.json`；
- 任务 7 分集后，`dev.jsonl` / `test.jsonl` / `regression.jsonl` 应再次全量跑一遍校验（跨文件 id 唯一 + 同一 `source_corpus_id`）；
- 本工具不放入 `__tests__`、不接入现有 jest/CI，由执行者手动运行。