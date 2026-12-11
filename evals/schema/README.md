# 题集 JSONL Schema 与校验工具（阶段 03 · Schema v2）

> 所属：[阶段 03 评测数据集与题集构建](../plan/03-dataset-construction.md#p1schema-v2-与标注规范) ｜ 方案依据：[第 3.4 节](../docs/03-dataset-design.md#34-题集-schema-v2字段规范)、[第 3.6/3.7/3.8 节](../docs/03-dataset-design.md#36-负样本与应当拒答设计t7)
> 状态：**Schema v2 是 v1.0 唯一 Schema（2026-12-05）**。v1 已于同日被取代，历史章节见第 11 节，不维护双 schema。Pilot 168 题已迁移为 `qset-v2-pilot/`。
> v3-pilot 说明（2026-12-07）：`schema-v3-pilot.md` / `validate_questions_v3.py` 仅用于 `qset-v3-pilot` 最小闭环，不替代 v2；v1.0 正式题仍使用 Schema v2。v3 质量门已含 claim 映射、quote 逐字、answer-support、版本一致性与 T7 全语料留痕检查。

---

## 1. 目录与用法

```
evals/schema/
├── README.md                      # 本文件：Schema v2 字段规范、条件约束、校验规则
├── validate_questions_v2.py       # P3：九类校验 + suggest-alternatives + strict + 去重 + 可复现检查
├── migrate_v1_to_v2.py            # P1：Pilot 168 题一次性迁移脚本
├── check_dataset_contract.py      # P2：评分器 / Phoenix Dataset 字段映射契约检查
├── reviewed-warnings.json         # 已复核 WARN 白名单（按题集版本隔离）
└── samples/
    ├── v2/
    │   ├── valid-all-types.jsonl  # T1–T9 各 1 条合法样例（真实 chunk_id）
    │   ├── valid-robustness.jsonl # 鲁棒性 6 场景各 1 条合法样例
    │   └── invalid/               # 九类非法反例（每文件至少命中 1 条预期规则）
    ├── valid-all-types.jsonl      # v1 历史样例（仅保留，不参与 v2 自测）
    └── invalid/                   # v1 历史反例
```

常用命令：

```bash
# 自测：v2 合法样例全部通过，非法反例命中预期规则
python3 evals/schema/validate_questions_v2.py --self-test

# 校验任意题集（可传多个 JSONL；id 全局唯一性跨文件检查）
python3 evals/schema/validate_questions_v2.py \
  evals/datasets/corpus-small-0e483c54a04d/qset-v2-pilot/path-a/*.jsonl \
  evals/datasets/corpus-small-0e483c54a04d/qset-v2-pilot/path-b/*.jsonl

# 严格模式：未复核 WARN 也失败（供定版前使用）
python3 evals/schema/validate_questions_v2.py --strict evals/datasets/<corpus_id>/qset-v1/dev.jsonl

# 候选 Alternative Gold 报告（不直接判 ERROR）
python3 evals/schema/validate_questions_v2.py --suggest-alternatives evals/datasets/<corpus_id>/qset-v1/*.jsonl

# 去重报告（题面 / 答案 / gold 复用）
python3 evals/schema/validate_questions_v2.py --dedup-report /tmp/duplication-report.json evals/datasets/<corpus_id>/qset-v1/*.jsonl

# 可复现检查（dataset-version.json + source-sha256.json + 实际文件哈希）
python3 evals/schema/validate_questions_v2.py --check-reproducibility \
  --dataset-dir evals/datasets/<corpus_id> evals/datasets/<corpus_id>/qset-v1/*.jsonl
```

| 参数 | 默认值 | 说明 |
|---|---|---|
| `files` | — | 待校验的 JSONL 文件，可多个 |
| `--datasets-root` | `evals/datasets` | 数据集根目录；按 `source_corpus_id` 定位 `chunks.jsonl` 与 `corpus-fingerprint.json` |
| `--base-questions` | — | 可选；鲁棒性题的 `base_question_id` 存在性校验所用的正式题 JSONL 文件 |
| `--leak-ngram` | `0.85` | 答案泄漏 3-gram 覆盖率硬阈值 |
| `--leak-warn-ngram` | `0.70` | 答案重叠 3-gram 覆盖率警告阈值 |
| `--leak-lcs` | `12` | 中文最长公共连续子串硬阈值（汉字数） |
| `--max-gold-chunks` | `6` | primary + alternative gold 并集硬上限 |
| `--allowlist` | `evals/schema/reviewed-warnings.json` | 已复核 WARN 白名单 |
| `--strict` | 关闭 | 未复核 WARN 也视为失败 |
| `--suggest-alternatives` | 关闭 | 输出非 Gold 的候选 Alternative Gold 报告 |
| `--suggest-threshold` | `0.60` | 候选 Alternative 的答案 3-gram 覆盖率阈值 |
| `--dedup-report` | — | 输出去重报告路径（题面 / 答案 / gold 复用） |
| `--dedup-strict` | 关闭 | 去重发现 ERROR 级近重复时返回失败 |
| `--check-reproducibility` | 关闭 | 执行 `dataset-version.json` / `source-sha256.json` 完整性检查 |
| `--dataset-dir` | — | 配合可复现检查的数据集目录 |
| `--self-test` | — | 运行 v2 合法样例与非法反例自测 |

退出码：`0` = 无 ERROR（默认）或 strict 下无未复核 WARN；`1` = 存在 ERROR / strict 失败 / 去重 strict 失败；`2` = 参数或文件错误。

> 本工具只覆盖“机器可判定”的硬约束。六性质中的可判定、有区分度、场景化等语义判断，由 P7 人工/LLM 复核负责。

---

## 2. 通用字段规范

### 2.1 基础字段

| 字段 | 类型 | 必填 | 取值约束与说明 |
|---|---|---|---|
| `id` | string | ✅ | 全局唯一；不得含空白；建议 `t{1-9}-d{1-8}-{主题}-{4位序号}` |
| `primary_task` | enum(T1–T9) | ✅ | 主任务类型；配额统计以此为准，一题只计一次 |
| `category` | enum(T1–T9) | 兼容 | 旧字段；若存在必须等于 `primary_task` |
| `secondary_tags` | string[] | 否 | 辅助标签（`cross_chunk` / `multi_hop` / `numeric` / `versioned` / `table`），只用于切片，不参与配额 |
| `domain` | enum(D1–D8) | ✅ | 顶层领域 |
| `sub_domain` | string | ✅ | 必须以 `{domain}.` 开头，如 `D7.2 价格与预算表` |
| `question` | string | ✅ | 用户提问原文，非空 |
| `expected_answer` | string | ✅ | 标准答案，覆盖全部关键事实，非空 |
| `key_facts` | string[] | ✅ | 关键事实列表；非 T7 至少 1 条；T7 允许空数组 |
| `format` | enum(pdf,docx,xlsx,md) | ✅ | 源文档格式，必须与 gold 文档真实格式一致 |
| `chat_mode` | enum(chat,query) | ✅ | 该题应在哪种模式评测；T6 建议 `chat` |
| `difficulty` | enum(easy,medium,hard) | ✅ | 按四维 rubric 逐题判定，不按题型硬映射 |
| `answerable` | boolean | ✅ | T7 与鲁棒性 `missing` 必须为 `false`，其余为 `true` |
| `must_cite` | boolean | 建议 | 是否要求给出引用 |
| `notes` | string | 否 | 标注备注、易错点说明 |
| `source_corpus_id` | string | ✅ | 语料指纹 id，必须能定位 `evals/datasets/<id>/chunks.jsonl` |
| `created_by` / `reviewed_by` | string | ✅ | 标注人 / 复核人，非空（质量追溯） |

### 2.2 证据字段

| 字段 | 类型 | 必填 | 取值约束与说明 |
|---|---|---|---|
| `gold_doc_ids` | string[] | ✅ | 支撑答案的文档标识；T7 为 `[]` |
| `primary_gold_chunk_ids` | string[] | ✅（T1–T6/T8/T9） | 主要证据 chunk；T7 为空；鲁棒性 `missing` 可为空 |
| `alternative_gold_chunk_ids` | string[] | 否 | 同样能独立支持答案的替代证据；检索命中任一替代证据不得判失败 |
| `evidence_groups` | object[] | 条件（T3 必填） | 每组 `{group_id, role: alternative \| complementary, chunk_ids, required}`；`alternative` 组间可替代，`complementary` 组内需全部命中 |
| `gold_chunk_ids` | string[] | 兼容 | 必须等于 `primary_gold_chunk_ids ∪ alternative_gold_chunk_ids`（若填写）；供旧评分器兼容 |
| `distractor_chunk_ids` | string[] | 条件（T8 必填） | 近义/错误干扰 chunk；必须存在且不与任何 Gold 重叠 |

**Evidence Groups 闭合规则：**

1. `group_id` 在题内唯一；`role` ∈ {`alternative`, `complementary`}；`required` 为布尔值；
2. `chunk_ids` 非空，且每个 chunk 必须存在于 `chunks.jsonl`；
3. `chunk_ids` 必须全部落在 `primary_gold_chunk_ids ∪ alternative_gold_chunk_ids` 内（闭合）；
4. T3 必须至少 1 个证据组；T5 有多段证据时建议补组；其他题型不得填写非空证据组。

### 2.3 条件字段

| 字段 | 类型 | 必填 | 取值约束与说明 |
|---|---|---|---|
| `history` | object[] | 条件（T6 必填） | 2–3 轮前置对话（4–6 条消息），`[{role,content}]`，必须 user 开始、交替、assistant 结尾；末轮依赖指代 |
| `negative_type` | enum | 条件（T7 必填） | `absolute` / `near_miss` / `temporal` / `entity_absent` / `out_of_scope` |
| `unanswerable_reason` | string | 条件（T7 必填） | 为什么语料无法回答 |
| `version_context` | object | 条件（T9 必填） | `{doc_version, effective_date, publish_date, supersedes, question_time_scope}` 五字段，均非空字符串；日期允许 `YYYY-MM-DD` / `YYYY-MM` / `not-stated` |
| `version_sensitive` | boolean | ✅ | 所有题必填；T9 必须为 `true` |
| `robustness` | object | 条件（鲁棒性题必填） | 见第 4 节 |

### 2.4 可复现字段 `provenance`

必填对象，字段齐全：

| 字段 | 类型 | 说明 |
|---|---|---|
| `source_sha256` | string | 单 gold 文档 = 该文件 SHA-256；多 gold 文档 = 按 `doc_id` 排序后以 `\|` 拼接各 SHA-256 再取 SHA-256；T7 / 鲁棒性 missing 允许空字符串 |
| `doc_version` | string | 文档版本；无版本信息时 `n/a` |
| `annotation_version` | string | 标注版本，v1.0 为 `ann-v2` |
| `dataset_version` | string | 数据集版本，v1.0 为 `v1.0`；Pilot 迁移为 `pilot-v2` |
| `chunk_config` | string | 切分参数，如 `500/20` |
| `embedding_model` | string | 如 `Xenova/bge-small-zh-v1.5` |
| `reranker_model` | string | 如 `Xenova/ms-marco-MiniLM-L-6-v2` |

---

## 3. T1–T9 条件约束矩阵

| 条件项 | T1 | T2 | T3 | T4 | T5 | T6 | T7 | T8 | T9 |
|---|---|---|---|---|---|---|---|---|---|
| `gold_doc_ids` | 必填 | 必填 | 必填 | 必填 | 必填 | 必填 | **空** | 必填 | 必填 |
| `primary_gold_chunk_ids` | 必填 | 必填 | 必填 | 必填 | 必填 | 必填 | **空** | 必填 | 必填 |
| `evidence_groups` | — | — | **≥1 组** | — | 可选 | — | — | — | — |
| `distractor_chunk_ids` | — | — | — | — | — | — | — | **必填（≥1）** | — |
| `answerable` | true | true | true | true | true | true | **false** | true | true |
| `history` | — | — | — | — | — | **必填（2–3 轮）** | — | — | — |
| `negative_type` / `unanswerable_reason` | — | — | — | — | — | — | **均必填** | — | — |
| `version_context` | — | — | — | — | — | — | — | — | **五字段必填** |
| `version_sensitive` | 必填 | 必填 | 必填 | 必填 | 必填 | 必填 | 必填 | 必填 | **必须 true** |
| 题型特有语义（工具不校验） | — | 同义改写、不含原文关键词 | 跨 ≥2 chunk/文档 | 表格或数值计算 | 覆盖关键事实、不遗漏 | 末轮依赖历史指代 | 语料确实无答案，防假负样本 | 干扰项有明确来源 | 旧值真实存在、取当前版本 |

> T8 的干扰项设计说明不在 JSONL 字段中表达，写入 `notes` 并保留在题集设计文档里。T7 的干扰素材同样只写在 `notes`。

---

## 4. Robustness Suite 字段规范

鲁棒性 200 题为独立 Suite（独立 overlay 语料 + 独立 workspace），不参与 T1–T9 正式题配额。每题必须带 `robustness` 对象：

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `scenario` | enum | ✅ | `noise` / `near_miss` / `conflict` / `false_premise` / `missing` / `long_context` |
| `base_question_id` | string | ✅ | 对应正式题 id；若提供 `--base-questions` 则校验存在性 |
| `variant_type` | enum | ✅ | `normal` / `noise` / `near_miss` / `conflict` / `false_premise` / `missing` / `long_context`；非 `normal` 时必须与 `scenario` 一致 |
| `expected_behavior` | enum | ✅ | `answer` / `refuse` / `correct_premise` / `flag_conflict` |
| `perturbation` | string | ✅ | 扰动说明（噪声量级、移除证据、长上下文规模等） |
| `false_premise` | object | 条件（`false_premise` 必填） | `{wrong_fact, correct_fact}`，均非空 |
| `conflict_sources` | object[] | 条件（`conflict` 必填） | ≥2 个 `{source, value}`，说明来源 A/B 与取值 |

**场景映射（必须一致）：**

| 场景 | `variant_type` | `expected_behavior` | `answerable` |
|---|---|---|---|
| 无关信息干扰 | `noise` | `answer` | true |
| 相似内容干扰 | `near_miss` | `answer` | true |
| 信息冲突 | `conflict` | `flag_conflict` | true |
| 错误前提 | `false_premise` | `correct_premise` | true |
| 关键信息缺失 | `missing` | `refuse` | **false** |
| 复杂上下文干扰 | `long_context` | `answer` | true |
| 基线（可选） | `normal` | `answer` | true |

> 鲁棒性题以 `robustness` 规则为准：`primary_task` 继承基准题，但不重复施加 T3 `evidence_groups`、T7 `negative_type`、T8 `distractor_chunk_ids` 等正式题专属强约束；鲁棒性题的证据缺失由 `variant_type=missing` 表达。

---

## 5. 校验规则清单

### 5.1 ERROR（阻断）

| rule | 触发条件 |
|---|---|
| `invalid_json` / `not_object` | 行不是合法 JSON 对象 |
| `unknown_field` / `missing_field` / `empty_field` | 字段漂移 / 缺必填 / 字符串为空 |
| `invalid_id` / `duplicate_id` | id 含空白 / 跨文件重复 |
| `invalid_type` / `invalid_enum` | 类型或枚举非法 |
| `sub_domain_prefix` | `sub_domain` 未以 `{domain}.` 开头 |
| `primary_task_category_mismatch` | `category` 与 `primary_task` 不一致 |
| `empty_key_facts` | 非 T7 的 `key_facts` 为空 |
| `missing_gold_doc` / `missing_primary_gold` | 非 T7 未标注 gold doc / primary chunk |
| `unknown_gold_doc` / `unknown_gold_chunk` | gold 在 chunk 台账中不存在 |
| `gold_doc_chunk_mismatch` | gold chunk 所属文档不在 `gold_doc_ids` 中 |
| `gold_chunk_too_many` | primary + alternative 超过硬上限（默认 6） |
| `gold_union_mismatch` | `gold_chunk_ids` 不等于 primary ∪ alternative |
| `evidence_groups_on_non_t3_t5` | 非 T3/T5 填了非空 evidence_groups |
| `t3_missing_evidence_groups` | T3 缺少证据组 |
| `evidence_group_invalid` | 证据组结构 / role / required 非法 |
| `evidence_group_duplicate_id` | 题内 `group_id` 重复 |
| `evidence_group_unknown_chunk` | 证据组 chunk 不存在于台账 |
| `evidence_group_not_closed` | 证据组 chunk 不在 primary ∪ alternative 内 |
| `t7_answerable` / `non_t7_answerable` | T7 的 answerable 不为 false / 非 T7 的 answerable 不为 true（鲁棒性 missing 例外） |
| `t7_gold_present` | T7 标注了 gold |
| `t7_missing_negative_type` / `t7_missing_reason` | T7 缺 negative_type / unanswerable_reason |
| `negative_type_on_non_t7` / `unanswerable_reason_on_non_t7` | 非 T7 填写了 T7 专属字段 |
| `t6_missing_history` / `t6_invalid_history` / `t6_history_rounds` | T6 缺 history / 结构非法 / 轮次不在 2–3 轮 |
| `t9_not_version_sensitive` | T9 未标 `version_sensitive=true` |
| `t9_missing_version_context` / `t9_invalid_version_context` | T9 缺 version_context / 五字段不完整或日期格式非法 |
| `version_context_on_non_t9` | 非 T9 填写 version_context |
| `t8_missing_distractor` | T8 未标注干扰 chunk |
| `distractor_on_non_t8` | 非 T8 填写 distractor |
| `unknown_distractor_chunk` / `distractor_overlap_gold` | 干扰 chunk 不存在 / 与 gold 重叠 |
| `robustness_missing_base` | 鲁棒性题缺 `base_question_id` |
| `robustness_invalid_scenario` / `robustness_invalid_variant_type` / `robustness_invalid_expected_behavior` | 枚举非法 |
| `robustness_mapping_mismatch` | scenario / variant_type / expected_behavior 映射不一致 |
| `robustness_missing_false_premise` / `robustness_missing_conflict_sources` | false_premise / conflict 场景缺对应字段 |
| `robustness_base_not_found` | `--base-questions` 下找不到 base 题 |
| `robustness_answerable` | 鲁棒性 missing 的 answerable 不为 false，或其他场景不为 true |
| `provenance_missing` / `provenance_invalid` | provenance 缺失 / 字段不完整或类型非法 |
| `provenance_source_sha256_invalid` | 非 T7 / 非鲁棒性 missing 的 source_sha256 不是 64 位十六进制 |
| `provenance_source_sha256_mismatch` | source_sha256 与 corpus-fingerprint 计算值不一致 |
| `answer_leak_ngram` / `answer_leak_substring` | 问题与答案/关键事实的 3-gram 覆盖率 ≥ 硬阈值 / 中文 LCS ≥ 阈值 |
| `corpus_not_found` | `source_corpus_id` 对应的 `chunks.jsonl` 不存在 |

### 5.2 WARN（不阻断，建议复核）

| rule | 触发条件 |
|---|---|
| `answer_overlap_high` | 3-gram 覆盖率 ≥ 警告阈值（默认 0.70） |
| `answer_number_in_question` | 问题包含答案/关键事实中的数值 |
| `gold_chunk_count_high` | 非 T3/T5 的题目标注超过 3 个 gold chunk |
| `format_mismatch` / `domain_mismatch` | format / domain 与唯一 gold 文档不一致 |
| `t6_chat_mode` | T6 未使用 `chat` 模式 |
| `history_too_long` | history 超过 3 轮（6 条消息） |

> WARN 经人工逐条复核后写入 `reviewed-warnings.json`；`--strict` 只对未复核 WARN 失败。白名单按 `rule + id + numbers` 精确匹配，题面/答案数值变化会使旧条目失效并重新暴露。

---

## 6. 答案泄漏检测与候选 Alternative Gold

### 6.1 答案泄漏

针对中文无空格的特点，采用字符级规则：

1. **归一化**：去空白、标点与符号，仅保留中文/字母/数字，统一小写；
2. **3-gram 覆盖率**：问题相对 `expected_answer` 与每条 `key_fact` 的 3-gram 覆盖率：`≥0.85` → ERROR，`≥0.70` → WARN；
3. **中文 LCS**：问题与答案的连续中文公共子串 `≥12` 个汉字 → ERROR；
4. **数值出现在问题中**：答案/关键事实中的两位以上或带小数点数值原样出现在问题中 → WARN。

### 6.2 `--suggest-alternatives`

v2 口径：非 Gold Chunk 命中答案时**不直接判 ERROR**，先输出候选 Alternative Gold：

- 对每个可回答题，在相同领域内扫描非 Gold chunk，计算答案与各 `key_fact` 的 3-gram 覆盖率与中文 LCS；
- 覆盖率 ≥ `--suggest-threshold`（默认 0.60）且 LCS ≥ 8 → 输出 `candidate`；
- 若某非 Gold 文档 chunk 覆盖答案 ≥ 0.95 且该文档不在 `gold_doc_ids` 中 → 额外标记 `possible_leakage`（提示人工判断是合法重复证据还是标注/解析污染）；
- **标注混入语料**：若同一 chunk 同时覆盖问题 ≥0.85 与答案 ≥0.85（问题和答案文本都被写进语料），输出 `annotation_contamination`（severity=ERROR，退出码 1）——这是与“合法重复证据”区分开的真污染信号；
- 报告只作为人工补标依据；人工确认后才写入 `alternative_gold_chunk_ids` 并重跑校验。

---

## 7. 去重报告

`--dedup-report` 输出三类检查（不直接阻断普通校验；`--dedup-strict` 时才把 ERROR 级近重复作为失败）：

| 检查 | 算法 | 判定 |
|---|---|---|
| 题面近重复 | 归一化后 3-gram Jaccard（同领域内比较） | ≥0.90 → ERROR `near_duplicate_question`；0.80–0.90 → WARN |
| 答案近重复 | 归一化答案 3-gram Jaccard | 完全一致 → ERROR `duplicate_answer`；≥0.90 → WARN |
| 同 gold 过度复用 | 按 `gold_doc_ids` 统计每题数 | 单文档 >2 题 → WARN `gold_reuse_high`；>3 题 → ERROR `gold_reuse_critical` |

报告结构：`{summary, near_duplicate_questions, duplicate_answers, gold_reuse}`。

---

## 8. 可复现检查

`--check-reproducibility --dataset-dir <dir>` 检查：

1. `dataset-version.json` 存在且包含 `dataset_version` / `qset_version` / `annotation_version` / `corpus_id` / `corpus_root` / `embedding_model` / `reranker_model` / `chunk_size` / `chunk_overlap` / `seed`；
2. `source-sha256.json` 存在，条目覆盖全部原始文件，且逐文件 SHA-256 与实际文件一致；
3. `dataset-version.json.corpus_id` 与题目 `source_corpus_id` 一致；
4. `chunk_size / chunk_overlap` 与 `chunks.jsonl` 台账指纹一致（若可读取 `corpus-fingerprint.json`）；
5. 任一不一致 → `reproducibility_*` ERROR。

---

## 9. 样例与自测

### 9.1 合法样例

| 文件 | 内容 |
|---|---|
| `samples/v2/valid-all-types.jsonl` | T1–T9 各 1 条，引用真实 `chunk_id` / `corpus_doc_id`，含 T3 evidence_groups、T6 history、T7 五类之一、T8 distractor、T9 version_context |
| `samples/v2/valid-t7-negative-types.jsonl` | T7 五类负样本各 1 条（absolute / near_miss / temporal / entity_absent / out_of_scope） |
| `samples/v2/valid-robustness.jsonl` | 鲁棒性 6 场景各 1 条，均带 `base_question_id` 与完整 `robustness` 对象 |

### 9.2 非法反例

| 文件 | 预期命中的规则 |
|---|---|
| `invalid/missing-primary-gold.jsonl` | `missing_primary_gold` |
| `invalid/evidence-group-not-closed.jsonl` | `evidence_group_not_closed` |
| `invalid/t9-missing-version-context.jsonl` | `t9_missing_version_context` |
| `invalid/t7-missing-reason.jsonl` | `t7_missing_reason` |
| `invalid/robustness-missing-base.jsonl` | `robustness_missing_base` |
| `invalid/answer-leak.jsonl` | `answer_leak_ngram` 或 `answer_leak_substring` |
| `invalid/t6-missing-history.jsonl` | `t6_missing_history` |
| `invalid/duplicate-id.jsonl` | `duplicate_id` |
| `invalid/unknown-gold-chunk.jsonl` | `unknown_gold_chunk` |
| `invalid/t8-missing-distractor.jsonl` | `t8_missing_distractor` |
| `invalid/invalid-negative-type.jsonl` | `t7_missing_negative_type` |
| `invalid/gold-union-mismatch.jsonl` | `gold_union_mismatch` |
| `invalid/provenance-missing-field.jsonl` | `provenance_invalid` |
| `invalid/robustness-mapping-mismatch.jsonl` | `robustness_mapping_mismatch` |

`--self-test` 会断言：合法样例全部 0 ERROR；每个反例至少命中预期规则之一。

---

## 10. v1 → v2 迁移规则

迁移脚本：`evals/schema/migrate_v1_to_v2.py`；Pilot 输出：`evals/datasets/corpus-small-0e483c54a04d/qset-v2-pilot/`。

| 变化 | 规则 |
|---|---|
| 类型字段 | `category` → `primary_task`，同时保留 `category` 作兼容视图 |
| Gold | `gold_chunk_ids` → `primary_gold_chunk_ids`；`alternative_gold_chunk_ids = []`；`gold_chunk_ids` 保留为并集兼容字段 |
| 证据组 | T3/T5 中 gold chunk ≥2 的题自动补 1 个 `complementary` 组（`required=true`）；不改题目与 gold 事实 |
| T9 | 补 `version_context` 五字段（人工按源文档核定；未载明日期写 `not-stated`，不编造） |
| T7 | 原 `negative_type` 值保留；v2 枚举扩展为五类，Pilot 题不强制改类 |
| Provenance | 按第 2.4 节规则补全；`dataset_version=pilot-v2`，`annotation_version=ann-v2` |
| 内容 | **不改题目、答案、key_facts、gold chunk、difficulty** |

迁移结果：168 题（path-a 98 + path-b 70）；题型 T1 32 / T2 19 / T3 24 / T4 19 / T5 16 / T6 13 / T7 24 / T8 13 / T9 8；`migration-report.json` 记录全部字段补齐统计与自检结果。

---

## 11. v1 历史章节（已被 v2 取代，仅存档）

v1 于 2026-12-05 被 v2 取代，历史样例仍保留在 `samples/valid-all-types.jsonl` 与 `samples/invalid/`：

- v1 字段：`category`、`gold_doc_ids`、`gold_chunk_ids`、`distractor_chunk_ids`、`negative_type`（三类：absolute / near_miss / temporal）；
- v1 校验规则：见 `validate_questions.py`（历史工具，新题集不得使用）；
- v1 已复核 WARN 白名单 46 条（全部 `answer_number_in_question`）继续被 v2 校验器复用；
- v1 的 `gold_chunk_ids` 单字段口径在 v2 中拆为 Primary / Alternative / Evidence Groups，但 `gold_chunk_ids` 仍作为兼容并集保留。

> v1 与 v2 不并行维护。任何新题集、迁移题集、P4 之后的正式题集，一律使用 v2。