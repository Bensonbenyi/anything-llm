# 阶段 03 · P2 D1 领域 50 篇试跑报告

> 所属：[阶段 03 正式计划](../../plan/03-dataset-construction.md) ｜ 范围：D1 产品说明 ｜ 日期：2026-12-17
> 口径：[`corpus-generation-rules.md`](../planning/corpus-generation-rules.md) ／ [`cluster-ledger-schema.md`](../planning/cluster-ledger-schema.md) ／ [`corpus-v2-source-schema.md`](../planning/corpus-v2-source-schema.md) ／ [`annotation-sop-v3.md`](../planning/annotation-sop-v3.md)
> 说明：本报告数字全部来自本地实测产物（`evals/artifacts/corpus-v2/d1/`）；语料源/成品/账本/artifacts 均为本地数据（gitignore），不进 git。

## 1. 结论

**D1 50 篇试跑通过全部质量门，可进入其余 7 个领域的批量铺开。**

- 账本：10/10 簇（每簇 5 篇）通过 Cluster Ledger 契约校验，0 ERROR；
- 生成：50/50 篇通过 `validate_corpus_v2.py` 契约校验，格式配额精确：PDF 12 / DOCX 10 / XLSX 13 / MD 15；字数门 50/50 通过；
- 程序质检：0 ERROR；41 条 WARN 已逐条复核并记录（`qc/warnings-review.json`）；
- 独立 AI 审计：50/50 `verdict=pass`、0 ERROR；55 条 WARN 已逐条复核并记录；
- 人工/代理抽检：15/50 = 30%（覆盖 10 簇 × 4 格式），15/15 通过，准确率 100%（≥95%），机制核对不一致 0 条；
- 落盘/渲染：50/50 源文件 + 成品生成成功，`check_corpus.py --domain D1 --require-count 50` 通过。

## 2. 产物清单（本地）

| 路径 | 内容 |
|---|---|
| `evals/corpus-full/ledgers/d1-c1.json … d1-c10.json` | 10 个 D1 簇级账本 |
| `evals/artifacts/corpus-v2/d1/doc-specs.json` | 50 篇 DOC_SPEC |
| `evals/artifacts/corpus-v2/d1/generated/` | 50 篇生成 JSON + generation-log/summary + attempt 留痕 |
| `evals/corpus-full/sources/`、`files/`、`manifest.json` | 50 篇源文件、成品与 manifest（D1 片段） |
| `evals/artifacts/corpus-v2/d1/audits/` | 50 份独立审计 JSON + audit-summary/log |
| `evals/artifacts/corpus-v2/d1/qc/` | `program-check-report.json`、`warnings-review.json` |
| `evals/artifacts/corpus-v2/d1/spotcheck/` | `sample.json`、`review-pack.md`、`spotcheck-results.json` |

## 3. 生成与校验过程

### 3.1 流水线

1. `prepare_d1_trial.py` 生成 10 个 Cluster Ledger（10 簇 × 5 篇）+ 50 篇 DOC_SPEC；
2. `generate_corpus_v2.py` 用 `corpus-doc-generate.v1` 逐篇生成；带契约+内容一致性反馈重试（reasoning_effort=low，max_tokens=32768）；
3. `validate_corpus_v2.py` 逐篇契约校验（字段、账本引用、格式/字数/日期/占位/自检）；
4. `qc_corpus_v2.py` 跨文档程序质检（跨簇实体冲突、归一化重复、长行重复率、虚构声明、数值/版本值落文）；
5. `audit_corpus_v2.py` 独立 AI 审计（`corpus-doc-audit.v1`，只查错不重写）；
6. `spotcheck_corpus_v2.py` 分层抽检 → 代理复核记录；
7. `materialize_corpus_v2.py --render` 落盘源文件 + manifest → `build_files.py` 渲染 → `check_corpus.py` 自检。

### 3.2 试跑中发现并修正的问题（已沉淀进工具门）

| 问题 | 处理 |
|---|---|
| 初次生成 thinking 耗尽 token、正文为空 | 传 `reasoning_effort=low` 并把输出预算设为 32768 |
| 中文正文长度在 3000–3600 边界漂移 | 提示目标收窄到 3200–3400 汉字；重试反馈带当前字数 |
| XLSX sheet 名含 `/`、`:` 导致 openpyxl 渲染失败（d1-013、d1-033） | 契约校验器新增 sheet 名非法字符门并重生成 |
| 模型声明了未在正文出现的数值事实（d1-012） | 新增数字落文门（支持中文数字/月份补零/单位别名）并重生成 |
| 独立审计发现真实错误：d1-016 章节交叉引用编号错 + 账本外表述；d1-033 v4.0 临时密码自相矛盾 | `repair_corpus_v2.py` 按审计错误定向修复后重审均 pass |
| 审计员自相矛盾（d1-010 唯一 error 在 evidence 中自行更正为无错误） | 带复核提醒重审，确认原文档正确 |
| d1-013 模板元信息残留、d1-006/d1-042/d1-044/d1-047 账本外延伸等 WARN | 按审计 WARN 定向修复并重审 pass |

修复留痕：`generated/*.before-repair.json`、`repair-log.jsonl`、`audits/*.pre-repair.json`/`*.reaudit-attempt1.json`。

## 4. 质量门结果

| 门 | 结果 |
|---|---|
| Cluster Ledger 契约 | 10/10 通过，0 ERROR |
| 源文档契约（`validate_corpus_v2.py`） | 50/50 通过，0 ERROR |
| 程序质检（`qc_corpus_v2.py`） | 50/50；0 ERROR / 41 WARN（全部已复核） |
| 独立 AI 审计 | 50/50 pass；0 ERROR / 55 WARN（全部已复核） |
| 代理抽检 | 15/15 通过（30%）；准确率 100%；机制不一致 0；`reviewer=proxy-review`（非人类双标，如实标注） |
| 渲染/语料自检 | 50/50 成品；`check_corpus.py --domain D1 --require-count 50` 通过 |

**WARN 复核摘要**：程序 WARN 41 条 = `doc_number_equals_doc_id` 30（编号直接用 doc_id，全局唯一不违规）+ `entity_name_not_in_content` 8（正文使用同实体别名/型号）+ `version_change_one_side_missing` 3（旧版说明书只含旧值）；审计 WARN 55 条以排版空格、章节超集、派生值/近似表述、轻微账本外延伸为主，逐条结论见 `qc/warnings-review.json`。

## 5. 下一步

1. 按同一流水线铺开其余 7 个领域（D2–D8，350 篇；每领域 50 篇、10 簇 × 5 篇、格式配额按正式计划表）；每批 20 篇停审；
2. 全部 400 篇完成后重新执行程序质检 + 独立审计 + ≥30% 抽检（≥120 篇），通过后真实灌库 `rag-eval-corpus-full-v2` 并冻结新 `corpus_id`；
3. 试跑新增工具需与正式 P2 产物一起留档；本次仅完成 D1 试跑，P2 尚未全量完成。
