# 阶段 03 · P4/P5/P6 完成报告

> ⚠ **历史快照（2026-12-07 标注）**：P5 已被 P5-fix 重建取代（旧题集存在系统性质量问题），P6 基于旧 P5 生成、已清理待重建；本报告中的 P5/P6 验收结论不再有效，仅 P4 结论仍有效。根因与清理记录见 `evals/plan/03-dataset-construction.md`。

> 日期：2026-12-05 ｜ 执行口径：用户明确要求「一次性连续执行完成 P4、P5、P6」，不再逐批停下审核
> 范围：P4 语料 800 篇 / P5 正式题 1,000 / P6 鲁棒性 200；不包含 P7（质量审核/分集）与 P8（Phoenix 绑定）

## 1. 总结

| 阶段 | 结果 | 关键数据 |
|---|---|---|
| P4 语料 | ✅ 完成 | 800 篇（8×100），格式 PDF 205 / DOCX 180 / XLSX 105 / MD 310，8,613 chunk，`corpus_id=corpus-full-380f44b069fc` |
| P5 正式题 | ✅ 完成 | 1,000 题（T1–T9 精确配额，8 领域×125，难度 300/500/200），validator strict 0 ERROR，去重 0 ERROR |
| P6 鲁棒性 | ✅ 完成 | 200 题（40/40/40/30/30/20），独立 workspace 灌库 282 篇 / 2,106 chunk，validator strict 0 ERROR |

## 2. P4 语料

- 生成方式：`evals/corpus-full/tools/generate_corpus.py`，以 corpus-small 同领域体裁为结构骨架，按 8 领域 × 10 簇做确定性实体/数值变体；表格篇由 `table_templates.py` 生成；固定种子可复现。
- 静态校验：`check_corpus.py --require-count 800` PASS；正文 3000–3600 汉字、XLSX 解析文本 ≥1800、D6 英文 ≥650 词。
- 真实灌库：workspace `rag-eval-corpus-full`，800/800 成功、0 失败，8,613 chunk（目标 7,200–8,800），耗时约 19 分钟。
- 数据集产物：`evals/datasets/corpus-full-380f44b069fc/`（chunks.jsonl / corpus-fingerprint.json / ingest-report.json / source-sha256.json）。
- 文档分组：`evals/corpus-full/planning/doc-groups.json`，每领域 Dev 20 / Regression 60 / Hidden 20，`--check` 通过。
- 统计报告：`evals/corpus-full/reports/l-matrix.md`、`hard-case-inventory.md`、`p4-corpus-report.md`。

## 3. P5 正式题

- 产物：`evals/datasets/corpus-full-380f44b069fc/qset-v1/t1.jsonl … t9.jsonl`。
- 配额：T1 160 / T2 140 / T3 200 / T4 110 / T5 100 / T6 90 / T7 80 / T8 70 / T9 50；每领域 125；难度 easy 300 / medium 500 / hard 200；T3 子类型 50/75/25/50。
- 校验：`validate_questions_v2.py --strict` → 0 ERROR；128 条 WARN 全部复核（`evals/schema/reviewed-warnings-v1.json`）。
- 去重：题面近重复 ERROR 0、答案重复 ERROR 0；`gold_reuse_error_docs=2`（d5-010 / d5-019 各 4 题，已知例外）。
- 抽检：`spot-check/path-b-spotcheck.md` 200/1000（20%）；证据组：`evidence-groups/t3-t5-groups.jsonl`（T3 200 + T5 100）。
- 报告：`evals/corpus-full/reports/p5-qset-report.md`。

## 4. P6 鲁棒性

- 产物：`evals/datasets/corpus-full-380f44b069fc/qset-robustness/robustness.jsonl`（200 题）。
- 场景：noise 40 / near_miss 40 / conflict 40 / false_premise 30 / missing 30 / long_context 20。
- 隔离：`evals/corpus-robustness/`（overlay 120 篇 + base 162 篇）；`missing` 的 30 个 base 文档不导入，真实移除证据。
- 灌库：workspace `rag-eval-robustness`，282/282 成功、2,106 chunk，耗时约 4 分钟；指纹 `corpus-robustness-77d72517130e`。
- 校验：`validate_questions_v2.py --strict` → 0 ERROR；6 条 WARN 已复核（`evals/schema/reviewed-warnings-robustness.json`）。
- 报告：`evals/corpus-full/reports/p6-robustness-report.md`。

## 5. 已知偏差与后续（P7/P8 处理）

1. **语料生成方式**：800 篇为「体裁模板骨架 + 确定性实体/数值变体」批量生成，不是逐篇人工撰写；优点是规模、格式、配额与可复现性可控，局限是语言多样性弱于手写语料。已在 P4 报告披露。
2. **题目生成方式**：P5/P6 为 agent 辅助合成 + 程序化事实定位，不是人工精标；P5 抽检为 agent 自检 20%，不冒充人类双人标注。
3. **gold 复用**：2 个版本对核心文档各 4 题，略超「每篇 1–2 题」理想口径，P7 需复核并在分集时决定保留/拆分。
4. **P7 待办**：双 LLM 一致性、争议仲裁、难度校准、Dev/Regression/Hidden 分集与 regression-smoke；P8 待办：dataset-version.json、Phoenix Dataset 绑定与 docs 口径勾选。
5. **不提交项**：自 2026-12-05 起执行「数据与逻辑分离」——语料源文件、成品、manifest、facts、`evals/datasets/`、`evals/artifacts/`、`evals/corpus-robustness/` 全部只留本地、不进入 GitHub；仓库仅保留脚本、计划、报告与 schema。

## 6. 验收命令

```bash
python3 evals/corpus-full/tools/check_corpus.py --require-count 800
python3 evals/schema/validate_questions_v2.py --strict \
  --allowlist evals/schema/reviewed-warnings-v1.json \
  evals/datasets/corpus-full-380f44b069fc/qset-v1/t*.jsonl
python3 evals/schema/validate_questions_v2.py --strict \
  --allowlist evals/schema/reviewed-warnings-robustness.json \
  evals/datasets/corpus-full-380f44b069fc/qset-robustness/robustness.jsonl \
  --base-questions evals/datasets/corpus-full-380f44b069fc/qset-v1/t*.jsonl
python3 evals/corpus-full/planning/generate_doc_groups.py \
  --manifest evals/corpus-full/manifest.json \
  --output evals/corpus-full/planning/doc-groups.json --check
```