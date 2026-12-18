# 阶段 03 · P2 D2–D8 七领域批量展开报告

> 所属：[阶段 03 正式计划](../../plan/03-dataset-construction.md) ｜ 范围：D2–D8（7 领域 × 50 篇 = 350 篇）｜ 日期：2026-12-17
> 口径：[`corpus-generation-rules.md`](../planning/corpus-generation-rules.md) ／ [`cluster-ledger-schema.md`](../planning/cluster-ledger-schema.md) ／ [`corpus-v2-source-schema.md`](../planning/corpus-v2-source-schema.md)
> 说明：语料源/成品/账本/artifacts 均为本地数据（gitignore），不进 git；D1 试跑见 [`d1-trial-report.md`](d1-trial-report.md)。

## 1. 结论

**D2–D8 七个领域全部批量展开完成并逐领域通过质量门；连同 D1 试跑，corpus-full-v2 400/400 篇语料构建完成，待真实灌库冻结新 `corpus_id`。**

- 账本：7 领域 × 10 簇 = 70 份 Cluster Ledger，全部通过契约校验，跨簇/跨领域实体名与通用别名冲突均为 0；
- 文档规格：7 份 `doc-specs.json`，共 350 篇 DOC_SPEC，格式配额与正式计划精确一致；
- 生成与契约校验：350/350 篇通过 `validate_corpus_v2.py` + 内容一致性门；
- 程序质检：7 领域全部 0 ERROR（WARN 已逐条复核留痕）；
- 独立 AI 审计：350/350 `verdict=pass`、0 ERROR；
- 代理抽检：每领域 15/50 = 30%（覆盖 10 簇与全部格式），合计 105/105 pass，机制核对 + 审计交叉核对准确率 100%（`reviewer=proxy-review`，非人类双标）；
- 落盘/渲染：400/400 篇源文件 + 成品（PDF 103 / DOCX 88 / XLSX 53 / MD 156），`check_corpus.py --require-count 400` 通过；`source-sha256.json` 已生成（collection_sha256=`b3621d6e081f02b1273eba8ee3df0779b23ef85a51faba35a01f7e5f0bc33be8`）。

## 2. 逐领域结果

| 领域 | 簇/篇 | 格式（PDF/DOCX/XLSX/MD） | 审计 pass | 程序 QC ERROR / WARN | 抽检（代理） |
|---|---|---|---|---|---:|
| D2 法律合同 | 10 / 50 | 18 / 22 / 2 / 8 | 50/50 | 0 / 24 | 15/15（100%） |
| D3 医疗健康 | 10 / 50 | 15 / 12 / 8 / 15 | 50/50 | 0 / 38 | 15/15（100%） |
| D4 学术论文 | 10 / 50 | 20 / 5 / 2 / 23 | 50/50 | 0 / 55 | 15/15（100%） |
| D5 小说文学 | 10 / 50 | 5 / 12 / 0 / 33 | 50/50 | 0 / 56 | 15/15（100%） |
| D6 技术文档 | 10 / 50 | 10 / 5 / 3 / 32 | 50/50 | 0 / 51 | 15/15（100%） |
| D7 财务商业 | 10 / 50 | 10 / 12 / 23 / 5 | 50/50 | 0 / 27 | 15/15（100%） |
| D8 新闻博客 | 10 / 50 | 13 / 10 / 2 / 25 | 50/50 | 0 / 47 | 15/15（100%） |
| **合计（D2–D8）** | **70 / 350** | **91 / 78 / 38 / 141** | **350/350** | **0 / 298** | **105/105（100%）** |

审计 WARN：D2 65 / D3 62 / D4 58 / D5 60 / D6 48 / D7 57 / D8 65，均已写入各领域 `qc/warnings-review.json` 逐条复核（以口径/近似表述/弱声明为主，无 ERROR）。

账本规模：每领域 10 簇；实体 50–62 个、数值事实 307–369 条、版本变更 20–24 条（每领域 c1–c5 为版本对簇，含 old/new 版本文档）。

## 3. 产物清单（本地）

| 路径 | 内容 |
|---|---|
| `evals/corpus-full/ledgers/d{2..8}-c1..c10.json` | 70 份簇级账本 |
| `evals/artifacts/corpus-v2/d{2..8}/doc-specs.json` | 7 份 DOC_SPEC（各 50 篇） |
| `evals/artifacts/corpus-v2/d{2..8}/generated/` | 350 篇生成 JSON、重试/修复留痕与日志 |
| `evals/artifacts/corpus-v2/d{2..8}/audits/` | 350 份独立 AI 审计 JSON + 汇总/日志 |
| `evals/artifacts/corpus-v2/d{2..8}/qc/` | 程序质检报告、warnings 复核、doc_number 修复记录 |
| `evals/artifacts/corpus-v2/d{2..8}/spotcheck/` | 抽样清单、复核包、代理复核结果 |
| `evals/artifacts/corpus-v2/d{2..8}/batch-review/` | 每 20 篇批次的 ≥3 篇抽检留痕 |
| `evals/corpus-full/sources/`、`files/`、`manifest.json`、`source-sha256.json` | 全量 400 篇源文件、成品、清单与哈希 |

## 4. 流水线与本次沉淀的工具

- 生成规则：先 AI 起草 Cluster Ledger + DOC_SPEC（`prepare_domains_ledgers.py`，带契约/算术/配额/禁用名单校验与反馈重试），冻结后再逐篇生成；
- 文档生成与批处理：`generate_corpus_v2.py` → `audit_corpus_v2.py` → 失败修复 `repair_corpus_v2.py` → 每批 20 篇停审抽检 → `qc_corpus_v2.py` → `spotcheck_corpus_v2.py` → `materialize_corpus_v2.py --render` → `check_corpus.py`，由 `run_domain_pipeline.py` / `finalize_domain_corpus.py` 编排；
- 顽固篇目：`repair_contract_v2.py`（基于最近 attempt + 校验错误定向修复）与 `fix_missing_docs.py`；
- 质检问题修复：`fix_duplicate_doc_numbers.py`（重复 doc_number 只改 metadata 文档级编号，不改正文协议/批文号实体）；
- 工具缺陷修正：`extract_json` 先解析整体 JSON（避免 D6 正文 Markdown 代码块被误当围栏）、占位符 `{{...}}` 正则不再误伤嵌套 JSON 的 `}}`、英文说明型版本值改为关键实词 token 覆盖判定、XLSX 输出键与 sheet 名硬门、中文长度目标收窄。

## 5. 批量过程中发现并修复的问题（留痕）

| 领域 | 问题 | 处理 |
|---|---|---|
| 全局 | 7 组跨领域人物重名（如顾晚舟、沈砚清、陆望舒等） | 重生成 D4-c1/c2/c3/c5/c6、D7-c7（带全量禁用名单），跨领域 canonical/legal 冲突归零 |
| D7/D5/D3 | 跨簇通用别名重复（“董事长”“主角”“技术负责人”） | 从对应账本移除泛化别名，记录 `ledger-postfix-log.json` |
| D2 | 3 组 `doc_number` 重复（同簇主协议/档案共用编号） | metadata 文档编号改为唯一 doc_id 形态，重审 3 篇均 pass |
| D3 | 1 组 `doc_number` 重复（d3-012 与 d3-011 同批准文号） | 同上，重审 pass |
| D7 | 13 篇 `doc_number` 重复；d7-004 初版报告预载 v1.1 更正数值 | 修复编号并重审；d7-004 定向修复后重审 pass |
| D8 | d8-024 撰写时间 2024-10 引用 2024 全年数据；d8-003 编号重复 | 发布/撰写时间改为 2025-01 回望口径并重审 pass；编号修复重审 pass |
| D6 | 账本 D6-c1 F5（386→385 天）、F20（94.6%→94.4%）算术自相矛盾，5 篇文档沿用 | 修正账本并同步 d6-001..005（含 XLSX 单元格/自检备注），5 篇重审 pass |
| D6 | d6-038/d6-044 存在账本外弱声明导致审计 checked 不通过 | 删除/弱化该两处表述，重审 pass |
| D3/D4/D5/D6/D7/D8 | 少量反复失败篇目（长度越界、XLSX 行列数、数值落文、invalid_json） | 用契约定向修复补齐（约 19 篇）；其中 d4-027 定向精简至 3205 汉字 |

## 6. 下一步（P2 收尾）

1. 真实灌库新 workspace `rag-eval-corpus-full-v2`（chunk 500/20，`bge-small-zh-v1.5`），产出 `chunks.jsonl`、`corpus-fingerprint.json`、新 `corpus_id`、`ingest-report.json`；
2. 灌库后核对 chunk 总数与源文本一致、无旧 `corpus_id` 复用，再进入 P3（80 篇出题池选样与知识卡抽取）；
3. 抽检当前为 `proxy-review`（机制核对 + 审计交叉 + 代理抽检，非人类双标），最终验收前可按 `annotation-sop-v3.md` 补人类抽检记录。
