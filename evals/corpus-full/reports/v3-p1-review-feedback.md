# V3-P1 样例人工审核反馈与修复记录（2026-12-07）

> 对象：`evals/schema/samples/v3/valid-all-types.jsonl` 的 T1–T9 结构样例。
> 定位说明：这 9 条是 P1 validator fixtures，不是 P2 的正式 50 题产出；但审核发现的证据闭环问题对 P2/P4 同样适用，因此在本轮（P1.1）一并修复并固化质量门。

---

## 1. 审核结论采纳情况

| 审核点 | 判断 | 处理 |
|---|---|---|
| T2 答案含“西晒、顶层、玻璃窗”建议，但 evidence quote 未覆盖 | 成立 | 新增 `d1-001-c004` fixture claim 与第二段 quote |
| T3 `version_sensitive=false` | 成立（非结构错误） | 改为 `true`，补 `versioned` 标签；validator 增加一致性规则 |
| T4 evidence quote 缺表头，版本列不可辨 | 成立 | 增加表头 quote `项目,LF-X7A（v2.0）,LF-X7C（v2.1）,单位/说明` |
| T4 `version_sensitive=false` | 成立 | 改为 `true`，补 `versioned` 标签 |
| T5 缺“阴干、禁止暴晒/热风烘干”证据 | 成立 | 增加 `d1-001-c007` 与对应 quote |
| T6 缺清洗后注意事项证据 | 成立 | 增加 `d1-001-c007` 与对应 quote |
| T7 `source_sha256` 为空 | 部分成立：schema 允许 T7 为空 | 不放宽负样本证明：新增 `t7-negative-check.json`，记录 8,613 chunk 全量检索、`TÜV/莱茵` 0 命中；validator 强制 T7 报告 |
| T8 `d1-001-c001` 关联错误 | 成立且更严重：样例 claim_id 全是手工占位 | 全部样例改用 fixture 知识卡真实 claim_id；T8 改为 `d1-001-c008`（循环风量）/`c009`（自清洁温度） |
| T8 答案额外包含旧版本数值 | 成立 | 标准答案收敛为 v2.1 两个值；旧值只保留在 `distractor_chunk_ids` |
| T9 与 T3 功能区分 | 合理、非缺陷 | 保留；T3 继续做版本数值比较，T9 做当前版本判定 |

---

## 2. 本轮实际改动

- `evals/schema/samples/v3/valid-all-types.jsonl`：9 条样例全部与 fixture 知识卡同源，补/改 claim_ids、evidence_quotes、version_sensitive、T8 答案与 T7 留痕说明。
- `evals/schema/samples/v3/fixture-knowledge/`：新增 d1-001 / d1-002 / d1-005 三份 fixture 知识卡（真实 chunk、真实 quote，仅用于自测）。
- `evals/schema/samples/v3/t7-negative-check.json`：T7 全语料检索留痕 fixture。
- `evals/schema/validate_questions_v3.py`：质量门 v1 确定性规则落地（见下）。
- `evals/schema/samples/v3/invalid/`：新增 answer-support / claim-missing / claim-quote-mismatch / version-sensitive / T7 scope / evidence-verbatim 六类反例。
- `evals/corpus-full/tools/extract_knowledge.py`：P2 方案 C 分 batch 抽取器（2–3 chunk/批、失败二分重试、日志留痕）。
- `evals/schema/schema-v3-pilot.md` 第 5.2 节：质量门规则与 T7 报告契约。
- `evals/plan/08-pilot-v3-minimal-closure.md`：P1.1 记录、P2 方案 C 口径、P5 分工说明。

---

## 3. 质量门 v1（确定性部分）

`validate_questions_v3.py` 新增：

- `evidence_quote_not_verbatim`：evidence quote 必须在对应 chunk 原文中；
- `claim_missing` / `claim_doc_not_gold` / `claim_chunk_not_gold` / `claim_quote_not_in_chunk`：claim 级溯源闭环；
- `evidence_quote_claim_mismatch`：evidence quote 与 claim quote 必须互相覆盖；
- `answer_support_missing`：每个 key fact 必须有 evidence quote 覆盖（数字支持差值/百分比派生，字符 2-gram 覆盖率默认 ≥0.5）；
- `version_sensitive_mismatch`：含 `versioned` 标签或题干出现 ≥2 个版本号时必须 `version_sensitive=true`；
- `t7_negative_scope_missing` / `incomplete` / `hit`：T7 必须有全语料检索报告且 hits=0。

P5 继续补充纯语义规则：T2 关键词重合、T3 深层跨证据、T5 非拼接、T6 历史依赖、T8 distractor 真实性、T9 版本对真实性、答案 3-gram/LCS 泄漏。

---

## 4. 经验条目

1. **样例必须与真实知识卡同源**：fixture 可以精简，但 claim_id、chunk_id、quote 不能是占位值，否则会把“结构自测通过”误当成“数据质量合格”。
2. **答案-证据四层闭环**：`expected_answer → key_facts → claim_ids → evidence_quotes → chunk`，每一层都要自动可追溯；关键事实至少一条 quote 覆盖。
3. **版本敏感题自动判定**：题干涉及多个版本、版本差异或新旧对比时，必须 `version_sensitive=true` 且补 `versioned` 标签，不依赖人工记忆。
4. **负样本必须可审计**：T7 的“全语料无答案”要保存检索关键词、检索范围、命中数、语料指纹，不能只凭一次检索或口头结论。
5. **Dataset Quality 与 RAG Performance 分离**：先证明题目、答案、证据、标签正确，再评价 Recall@K、Faithfulness；否则标注错误会被误判为检索器问题。
6. **单题不能证明稳定性**：9 道样例只能证明流程跑通，不能证明 LLM 稳定产出九种题型；P2 的 15 篇知识卡与 P4 的 50 题必须继续自动质检 + 人工抽检。

---

## 5. P2 抽取方案（方案 C）

- 每篇文档按 `--batch-size 2`（可选 3）拆成多个 chunk batch；
- 每批单独调用 `glm-5.3-flash`，记录 `finish_reason` / usage / elapsed / attempts；
- `finish_reason=length` 或 JSON 畸形时自动二分拆小重试；
- 合并后统一重编号 claim_id，并校验 quote 与 chunk 归属；
- 任何 batch 失败或知识卡校验失败都写入 `knowledge-extract-log.json`，不静默补全。

命令：

```bash
# 预览 batch 计划（不调用 API）
python3 evals/corpus-full/tools/extract_knowledge.py --doc d1-001 --batch-size 2 --dry-run

# P2 正式抽取 15 篇（待执行）
python3 evals/corpus-full/tools/extract_knowledge.py --all --batch-size 2
```