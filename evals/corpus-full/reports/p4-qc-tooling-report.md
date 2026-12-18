# 阶段 03 · P4 自动质检工具链与出题前校验报告

> 所属：[阶段 03 正式计划](../../plan/03-dataset-construction.md) ｜ 日期：2026-12-18
> 语料版本：`corpus-full-v2-0dea63bde9bc`（400 篇 / 5,378 chunks）｜选样：`formal-v3-selection.json`（80 篇）

## 1. 结论

**P4 完成：`validate_questions_v3.py` 严格模式、质量报告与语义门均已落地并通过自测；`--strict` 在合法样例 + WARN 逐条复核下返回 0 ERROR；语料 v2 契约/QC/渲染校验可复用于 P2 批处理。出题前置门就绪。**

- validator 自测：2 组合法样例（9+2 条）0 ERROR；30 个非法反例全部命中预期规则；strict 冒烟正向通过、未复核 WARN 负向被拒绝；
- strict 冒烟（9 条合法样例）：validator 0 ERROR / 0 WARN；duplication `errors_total=0`、模板前缀分散（9 个前缀，最大占比 0.1111）、`gold_reuse|d1-001` 1 条 WARN 已复核；`strict_ok=true`，CLI 退出码 0；
- 语料 v2：80/80 账本、400/400 最终生成 JSON 契约 0 ERROR；8 领域程序 QC 0 ERROR；`check_corpus.py --require-count 400` 通过；
- 知识卡与选样门：80/80 知识卡 0 ERROR、抽检语义准确率 99.65%、Dev/Regression/Hidden 文档集合严格不相交。

## 2. validator v3 工具能力（`evals/schema/validate_questions_v3.py`）

### 2.1 CLI 与严格模式

| 选项/能力 | 说明 |
|---|---|
| `--strict` | 必须 ERROR=0、未复核 WARN=0、去重/模板 ERROR=0、未复核去重 WARN=0 才返回 0 |
| `--qc-report` | 输出结构化 QC 报告（配额、语义门通过率、证据闭环率、WARN 复核清单、strict_ok） |
| `--duplication-report` | 输出去重/模板报告（近重复题、重复答案、gold 复用、3-gram 重复率、6 字前缀集中度） |
| `--warnings-review` | 读取 WARN 复核结论（validator 键 `rule\|record_id\|where`；duplication 键 `rule\|doc_id` / `rule\|a\|b` / `rule\|overall`） |
| `--self-test` | 合法样例 + 30 类非法反例 + strict 冒烟正/负向自测 |

### 2.2 语义门清单

| 题型 | 规则 code | 检查内容 |
|---|---|---|
| T1 | `t1_scope_ambiguous` | 同实体/属性在其他文档存在冲突取值时，题干必须含文档/版本/型号限定 |
| T2 | `t2_keyword_overlap` | 题干与证据关键词/原文不得直接重合 |
| T3 | `t3_cross_evidence` | 必须 ≥2 条不同 claim、≥2 个 primary gold chunk，证据组闭合 |
| T5 | `t5_attribute_soup` / `t5_multi_fact` | 非“属性：值；”拼接；≥2 个 required key_facts；答案与 key_facts 拼接重合 <0.90 |
| T6 | `t6_history_dependency` / `t6_history_leak` | 2–3 轮合法 history，末轮含指代依赖且无泄题 |
| T7 | `t7_expected_refusal` / `t7_reason_too_short` / `t7_negative_scope_*` / `t7_negative_recheck` / `t7_near_miss_*` | 明确拒答语义；`--t7-report` 全语料检索留痕 0 命中且可复算；near_miss 必须类别语义复核 |
| T8 | `t8_target_lock` / `t8_distractor_unrelated` | 题干版本/型号限定；distractor 同领域且与题干/目标重合度 ≥0.10 |
| T9 | `t9_version_pair` | ≥2 个 gold 文档真实新旧版本对；version_context 与知识卡 temporal 一致；key_facts 同时绑定当前/旧版证据 |
| 通用 | `answer_leak` / `attribute_fragment` | 题干泄漏阈值（3-gram ≥0.60 或中文 LCS ≥12）；属性残句/截断片段拦截 |
| 证据闭环 | `key_fact_chunk_support` / `key_fact_expected_answer_missing` 等 | key_facts 证据 chunk 支撑、数字可派生+derivation、required 被 expected_answer 覆盖、无 quote/evidence_quotes |

> 阈值常量与字段口径见 `evals/schema/schema-v3.md` §5.2；本题集阶段的质检报告由 P5 正式题集生成时输出到 `qset-v3-formal/`。

## 3. strict 冒烟与自测证据

新增 fixture：`evals/schema/samples/v3/strict-smoke.jsonl`（9 条 T1–T9 合法题，题干前缀互不相同）与 `strict-smoke-warnings-review.json`（复核 `gold_reuse|d1-001`）。

- 正向：`--strict` 退出码 0；qc summary `errors=0, warnings=0, strict_ok=true`；duplication summary `errors_total=0, warnings_total=1, warnings_reviewed=1, warnings_unreviewed=0, template_diversity_ok=true`；
- 负向：移除 warnings-review 后 strict 检出 1 条未复核 WARN 并拒绝（已纳入 `--self-test`）；
- `--self-test` 输出：合法样例 2 组通过、30 个非法反例全部命中、strict 冒烟通过与负向拒绝，退出码 0。

产物：`evals/artifacts/p4/strict-smoke-qc-report.json`、`evals/artifacts/p4/strict-smoke-duplication-report.json`。

## 4. 语料 v2 自动校验工具（P2 批处理复用）

| 工具 | 覆盖 | P4 复核结果 |
|---|---|---|
| `validate_corpus_v2.py` | 账本/源文档契约（字段、实体、数值、日期、版本、占位符、长度、XLSX 结构） | `--self-test` 通过；80/80 账本、400/400 最终生成 JSON 0 ERROR |
| `qc_corpus_v2.py` | 跨文档程序 QC（跨簇冲突、归一化重复、长行重复率、声明/数字/版本落文） | 8 领域均 0 ERROR（WARN 已逐条复核） |
| `corpus_v2_checks.py` | 中文数字/日期/单位归一化、数值落文、版本值落文 | 生成反馈门与 QC 共用，无报错 |
| `check_corpus.py` + `build_files.py` | manifest/源文件/成品存在性、格式配额、字数、渲染自检 | `--require-count 400` 通过（PDF 103 / DOCX 88 / XLSX 53 / MD 156） |
| `check_knowledge.py` / `spotcheck_knowledge.py` | 知识卡结构、chunk 级支撑、30% 分层抽检 | 80/80 卡 0 ERROR；抽检 288 条 claim，语义准确率 99.65% |

一键总检：`python3 evals/corpus-full/tools/run_p4_preflight.py` → `evals/artifacts/p4/p4-preflight-report.json`（`overall_ok=true`）。

## 5. 下一步

进入 P5：
1. 把下游出题/冻结工具中的旧 `corpus_id=corpus-full-380f44b069fc` 与旧 `pilot-v3-selection.json` 切换到 `corpus-full-v2-0dea63bde9bc`、5,378 chunks 与 `formal-v3-selection.json`；
2. 在 80 篇出题池与知识卡上生成 200 正式题（精确配额 8 领域 × 25、T1–T9），跑 validator v3 `--strict`（生成 `qc-report`/`duplication-report`/`warnings-review`）、T7 全语料留痕、难度校准与 judge 校准。
