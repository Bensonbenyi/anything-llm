# Pilot 流程验证报告（P2）

> 所属：[阶段 03 · P2](../../../plan/03-dataset-construction.md#p2pilot-流程验证复用-168-题) ｜ 状态：**通过（2026-12-05）**
> 输入：`qset-v2-pilot/`（168 题）、`corpus-small`（80 篇 / 842 chunk）、Schema v2 / validator v2
> 结论：168 题 v2 strict 0 ERROR、46 条 WARN 全部复核；T6/T7/T8/T9 条件字段、Evidence Groups、可复现清单、评分器 / Phoenix Dataset 字段契约均在 Pilot 上验证通过。Pilot 不进入 v1.0 配额。

---

## 1. 验证环境与命令

```bash
# v2 全量 strict 校验（11 个 JSONL）
python3 evals/schema/validate_questions_v2.py --strict \
  evals/datasets/corpus-small-0e483c54a04d/qset-v2-pilot/path-a/*.jsonl \
  evals/datasets/corpus-small-0e483c54a04d/qset-v2-pilot/path-b/*.jsonl

# 可复现检查
python3 evals/schema/validate_questions_v2.py --check-reproducibility \
  --dataset-dir evals/datasets/corpus-small-0e483c54a04d \
  evals/datasets/corpus-small-0e483c54a04d/qset-v2-pilot/path-a/*.jsonl \
  evals/datasets/corpus-small-0e483c54a04d/qset-v2-pilot/path-b/*.jsonl

# 去重报告 / 候选 Alternative Gold
python3 evals/schema/validate_questions_v2.py --dedup-report \
  evals/datasets/corpus-small-0e483c54a04d/qset-v2-pilot/duplication-report.json \
  evals/datasets/corpus-small-0e483c54a04d/qset-v2-pilot/path-a/*.jsonl \
  evals/datasets/corpus-small-0e483c54a04d/qset-v2-pilot/path-b/*.jsonl

python3 evals/schema/validate_questions_v2.py --suggest-alternatives --suggest-report \
  evals/datasets/corpus-small-0e483c54a04d/qset-v2-pilot/alternative-gold-candidates.json \
  evals/datasets/corpus-small-0e483c54a04d/qset-v2-pilot/path-a/*.jsonl \
  evals/datasets/corpus-small-0e483c54a04d/qset-v2-pilot/path-b/*.jsonl

# 评分器 / Phoenix Dataset 契约检查
python3 evals/schema/check_dataset_contract.py \
  --dataset-dir evals/datasets/corpus-small-0e483c54a04d \
  --qset-dir evals/datasets/corpus-small-0e483c54a04d/qset-v2-pilot \
  --output evals/datasets/corpus-small-0e483c54a04d/qset-v2-pilot/contract-check.json
```

---

## 2. v2 Schema 校验结果

| 指标 | 结果 |
|---|---|
| 文件数 | 11（path-a 6 + path-b 5） |
| 题数 | **168** |
| ERROR | **0** |
| WARN | **46** |
| 已复核 WARN | **46 / 46**（strict 通过） |
| 题型 | T1 32 / T2 19 / T3 24 / T4 19 / T5 16 / T6 13 / T7 24 / T8 13 / T9 8 |

46 条 WARN 全部为 `answer_number_in_question`（30 条 path-a + 16 条 path-b），与 v1 的 `reviewed-warnings.json` 逐条匹配：迁移只补字段、未改题面/答案数值，因此白名单可复用。**没有任何新增未复核 WARN。**

---

## 3. Gold 定位一致性

| 指标 | 结果 |
|---|---:|
| primary gold chunk 引用次数 | 278 |
| 去重后 unique gold chunk | 181 |
| unique gold doc | 78 / 80 |
| `unknown_gold_chunk` | 0 |
| `unknown_gold_doc` | 0 |
| `gold_doc_chunk_mismatch` | 0 |
| `gold_union_mismatch` | 0 |

结论：168 题的 primary gold 全部能在 `chunks.jsonl` 中定位，且 chunk 所属文档均在 `gold_doc_ids` 内；T7 无 gold、T3/T5 多证据组均闭合。

---

## 4. 条件字段专项结果

### 4.1 T6 多轮

- 13 题全部带 `history`：7 题 2 轮（4 条消息）、6 题 3 轮（6 条消息）；
- 全部 user 开始、交替、assistant 结尾；无 `t6_history_rounds` / `t6_invalid_history`。

### 4.2 T7 负样本

| `negative_type` | Pilot 题数 |
|---|---:|
| absolute | 8 |
| near_miss | 8 |
| temporal | 8 |
| entity_absent | 0（Pilot 未覆盖，v2 校验器已支持） |
| out_of_scope | 0（Pilot 未覆盖，v2 校验器已支持） |

- 24 题全部 `answerable=false`、无 gold、`unanswerable_reason` 非空；
- `samples/v2/valid-t7-negative-types.jsonl` 已补五类各 1 条合法样例，自测覆盖五类枚举与结构。

### 4.3 T8 抗干扰

- 13 题全部带 `distractor_chunk_ids`：1 个干扰 chunk 的 8 题、2 个干扰的 5 题；
- 0 个 `unknown_distractor_chunk`、0 个 `distractor_overlap_gold`。

### 4.4 T9 版本时效

- 8 题全部 `version_sensitive=true`，`version_context` 五字段齐全；
- 源文档未载明日期时使用 `not-stated`（不编造）；生效日期可考的题（如 d2-02 的 2025-01-01、d3-08 的 2025-04-01）已如实填写；
- 0 个 `t9_missing_version_context` / `t9_invalid_version_context`。

### 4.5 Evidence Groups 抽样复核

- 共 39 题带证据组：T3 24 题 + T5 15 题；均为 `complementary` + `required=true`；
- 抽查 `seed-t3-d1-0001`（3 个 chunk、3 篇文档）：
  - `d1-02` 提供安装完成日期与安装服务单口径；
  - `d1-01` 提供整机 3 年 / 压缩机 5 年标准保修；
  - `d1-03` 提供延保只延长整机 1 年、压缩机不延长的条款；
  - 三条证据互补、缺一不可 → `complementary` 标注正确，证据组闭合；
- 其余 T3 题按同样规则自动生成 complementary 组，P5 出题时仍需逐题语义复核（见 `pilot-issues.md` I-4）；T5 的自动组仅作为初稿，P5 需按摘要覆盖的 key facts 人工确认。

---

## 5. 可复现检查

| 检查 | 结果 |
|---|---|
| `dataset-version.json` 必填字段 | 完整（dataset_version=pilot-v2 / qset_version=qset-v2-pilot / annotation_version=ann-v2 / corpus_id / chunk 参数 / embedding / reranker / seed） |
| `source-sha256.json` 条目 | 80 / 80 |
| 实际文件 SHA-256 核对 | 80 / 80 通过 |
| chunk_count 与 `chunks.jsonl` | 842 = 842 |
| chunk 参数与 fingerprint | 500 / 20 一致 |

---

## 6. 去重报告

文件：[`duplication-report.json`](duplication-report.json)

| 检查 | 结果 |
|---|---|
| 题面近重复（Jaccard ≥0.80） | 0 |
| 题面 ERROR 级近重复（≥0.90 或 LCS ≥20） | 0 |
| 答案完全重复 | 0 |
| 答案近重复（≥0.90） | 0 |
| gold 单文档复用 >3 题 | 18 个文档（Pilot 密度导致的已知现象） |
| gold 单文档复用 =3 题 | 14 个文档 |

说明：Pilot 为 168 题 / 80 篇 = 平均 2.1 题/篇，超过 v1.0 的 1.25 题/篇目标，因此 gold 复用偏高属 Pilot 规模限制，不是 Schema 问题。v1.0 的 P5 必须按 `doc-groups.json` 控制到每篇 1–2 题，并以本报告同款去重门禁复查。

---

## 7. 候选 Alternative Gold

文件：[`alternative-gold-candidates.json`](alternative-gold-candidates.json)

- 扫描 168 题，输出 10 个候选、1 个 `possible_leakage`；
- `possible_leakage` 案例：`syn-t1-d1-0003`（空气净化器预过滤网清洗周期）与 `d1-05`（空调安装文档）存在相同维护话术“滤网建议每两周清洗一次……”；
- 人工复核结论：d1-05 是空调文档，不能作为空气净化器题目的替代证据；该命中是跨文档通用模板表述导致的**工具误报**，不属于标注污染，不补 `alternative_gold_chunk_ids`；
- 结论：`--suggest-alternatives` 按设计只做“候选提示”，不自动判 ERROR；P5 需将候选进入人工复核队列。

---

## 8. 评分器 / Phoenix Dataset 契约

文件：[`contract-check.json`](contract-check.json) ｜ 契约说明：[`scorer-contract.md`](scorer-contract.md)

| 检查 | 结果 |
|---|---|
| 可投影为 Phoenix Dataset 记录的题数 | 168 / 168 |
| 可投影为双 LLM 标注输入的题数 | 168 / 168 |
| 缺失字段 | 0 |
| `passed` | true |

覆盖：`question` → input；`expected_answer / key_facts / primary_gold_chunk_ids / alternative_gold_chunk_ids / evidence_groups / gold_chunk_ids` → reference；`source_corpus_id / dataset_version / qset_version / annotation_version / primary_task / domain / sub_domain / format / difficulty` → metadata。T6/T7/T9 的条件字段在投影前已逐题检查。

---

## 9. P2 结论

- **P2 验收通过**：168 题 v2 strict 0 ERROR；46 WARN 全部复核；T6/T7/T8/T9、Evidence Groups、gold 定位、可复现清单与字段契约均可校验；
- Pilot 仅验证流程，不新增语料、不新增正式题，不进入 v1.0 配额；
- 发现的问题与后续动作见 [`pilot-issues.md`](pilot-issues.md)，其中 I-4/I-5/I-7 需在 P5/P7 执行时闭环。

> 执行顺序说明：P2 的 v2 校验依赖 P3 的 validator v2，实际执行时先完成 `validate_questions_v2.py` 再跑 P2 验证；该顺序调整记录于 `pilot-issues.md` I-1。