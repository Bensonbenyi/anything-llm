# 阶段 03 · P3 出题池选样与知识卡抽取报告

> 所属：[阶段 03 正式计划](../../plan/03-dataset-construction.md) ｜ 日期：2026-12-18
> 语料版本：`corpus-full-v2-0dea63bde9bc`（400 篇 / 5,378 chunks，workspace `rag-eval-corpus-full-v2`）
> 前置报告：[`p2-corpus-v2-ingest-report.md`](p2-corpus-v2-ingest-report.md)

## 1. 结论

**P3 完成：80 篇出题文档池已冻结并完成 Dev / Regression / Hidden 文档隔离；80/80 知识卡通过结构、chunk 归属与 chunk 原文支撑校验（0 ERROR），分层抽检语义准确率 99.65%（≥95%）。**

- 选样：8 领域 × 10 篇 = 80 篇；Dev 16 / Regression 48 / Hidden 16（每领域 2 / 6 / 2），三组 doc_id 互不重叠；
- 知识卡：80 份 `knowledge/<doc_id>.json`，共 **5,744 条 claim**（每篇 44–123 条，均 ≥8）；全部无 `quote` 字段；
- 自动校验：80/80 卡通过，chunk 级支撑 **0 ERROR**，12 条 WARN（10 条 object 低重合/改写、2 条 predicate 过长）；
- 分类抽检：24/80 = 30%（每领域 Dev/Hidden/Regression 各 1 篇，覆盖 8 领域、4 格式、3 分集），复核 288 条 claim，287 条支持，语义准确率 **99.65%**；1 条张冠李戴 claim 标记 `rejected`。

## 2. 选样（`formal-v3-selection.json`）

- 来源：`evals/corpus-full/manifest.json` + 新 chunks（`evals/datasets/corpus-full-v2-0dea63bde9bc/chunks.jsonl`），只读不改语料；
- 每领域 10 篇构成：Dev 2 篇（同簇真实版本对 old/new）、Hidden 2 篇（另一簇版本对）、Regression 6 篇（第三簇版本对 + 4 篇同簇兄弟/表格/补充文档）；
- 覆盖：4 种格式齐（PDF 22 / DOCX 20 / XLSX 19 / MD 19；D5 无 XLSX）；24 组版本对（每领域 3 组）；同簇跨文档组 24+ 组；同域相似文档；有 XLSX 的领域按表格需求保底（D7 选 5 篇表格文档）；
- 分集：`dev` 16（每领域 2）、`regression` 48（每领域 6）、`hidden` 16（每领域 2），文档级互斥（后续题集按文档隔离分集）。

| 领域 | 选样篇数 | 格式分布 | 版本对簇 | Dev / Reg / Hidden |
|---|---:|---|---|---|
| D1 产品说明 | 10 | PDF 2 / DOCX 3 / XLSX 3 / MD 2 | D1-c1, c9, c10 | 2 / 6 / 2 |
| D2 法律合同 | 10 | PDF 3 / DOCX 3 / XLSX 2 / MD 2 | D2-c1, c2, c3 | 2 / 6 / 2 |
| D3 医疗健康 | 10 | PDF 2 / DOCX 2 / XLSX 3 / MD 3 | D3-c2, c3, c5 | 2 / 6 / 2 |
| D4 学术论文 | 10 | PDF 3 / DOCX 2 / XLSX 2 / MD 3 | D4-c1, c3, c4 | 2 / 6 / 2 |
| D5 小说文学 | 10 | PDF 3 / DOCX 4 / MD 3 | D5-c1, c2, c3 | 2 / 6 / 2 |
| D6 技术文档 | 10 | PDF 3 / DOCX 2 / XLSX 2 / MD 3 | D6-c1, c2, c4 | 2 / 6 / 2 |
| D7 财务商业 | 10 | PDF 2 / DOCX 2 / XLSX 5 / MD 1 | D7-c1, c2, c5 | 2 / 6 / 2 |
| D8 新闻博客 | 10 | PDF 4 / DOCX 2 / XLSX 2 / MD 2 | D8-c1, c2, c3 | 2 / 6 / 2 |

产物：`evals/corpus-full/planning/formal-v3-selection.json`（含每篇 roles / selection_reason / material_for_types / split / chunk_count）。

## 3. 知识卡抽取

- 模型：`glm-5.3-flash`，temperature=1，reasoning_effort=low；prompt：`doc-knowledge-extract.v1.md`；按文档 3 chunk/batch 并发抽取（10 路），batch 独立产出后合并；
- 规模：80/80 成功；387 次调用全部成功（0 retry），消耗 1,893,422 tokens，墙钟约 19 分钟；
- 结构：每篇含 `summary / topics / entities / temporal（四字段）/ sections（heading + chunk_ids）`；claim 含 `chunk_id`，无 `quote`；跨 chunk claim 46 条均带相邻 `support_chunk_ids`（差值均为 ±1）；
- 领域分布：

| 领域 | 文档 | claim 数 | 跨 chunk claim | 每篇 claim 范围 |
|---|---:|---:|---:|---|
| D1 | 10 | 615 | 6 | 48–83 |
| D2 | 10 | 734 | 4 | 50–101 |
| D3 | 10 | 756 | 1 | 63–104 |
| D4 | 10 | 779 | 7 | 51–114 |
| D5 | 10 | 657 | 1 | 55–79 |
| D6 | 10 | 946 | 17 | 71–123 |
| D7 | 10 | 667 | 3 | 44–89 |
| D8 | 10 | 590 | 7 | 49–73 |
| **合计** | **80** | **5,744** | **46** | 44–123 |

> 说明：prompt 建议每篇 8–15 条 claim，但按批抽取使模型每批输出约 10–20 条，合并后每篇 44–123 条（均满足“≥8 条 claim”下限）。多出的均为可由 chunk 原文直接支撑的事实，保留以增加后续出题可选题材；出题阶段可按需筛选。

## 4. 校验与抽检

### 4.1 自动校验（`knowledge-check-report.json`）

- 80/80 卡结构通过（knowledge-v1、doc 字段/claims/claim_id 唯一/无 quote/无废弃字段）；
- chunk 归属 100%，chunk 原文支撑 100%（数字、单位、object 文本 2-gram/字符覆盖）；
- `errors_total=0`；`warnings_total=12`（`value_text_low_overlap` 10、`predicate_too_long` 2），均为改写表述或谓词偏长提示，无事实错误；
- 跨 chunk 支撑均落在同文档相邻 chunk。

### 4.2 分层抽检（`knowledge-spotcheck.json`）

- 抽样 24/80 = 30%：每领域 3 篇（Dev 1 + Hidden 1 + Regression 1）；覆盖 8 领域、4 格式（PDF 4 / DOCX 4 / XLSX 13 / MD 3）、3 分集各 8 篇；
- 每篇抽 12 条 claim（跨 chunk claim 必抽，其余按等距抽样），共复核 288 条；
- 复核方式：机械 chunk 支撑复核 + LLM 辅助逐条蕴含复核（只依据绑定 chunk 原文判断是否直接支持）+ 助手代理复核；复核人 `proxy-review`（非人类双标）；
- 结果：287/288 支持，**语义准确率 99.65%（≥95%，通过）**；
- 发现并 `rejected`：`d8-030-c048`（将“复算四”的 1.5/3.6 km² 公式误标为“复算五”）；已写入 `knowledge-spotcheck.json.rejected_claims`，出题阶段读取 `knowledge-check-report.json` 与 `knowledge-spotcheck.json` 的 `rejected_claims` 自动排除。

## 5. 产物清单

| 路径 | 内容 |
|---|---|
| `evals/corpus-full/planning/formal-v3-selection.json` | 80 篇选样与 Dev/Regression/Hidden 分组、覆盖摘要 |
| `evals/corpus-full/knowledge/d1-001.json … d8-035.json` | 80 份 knowledge-v1 知识卡 |
| `evals/corpus-full/knowledge-extract-log.json` | 合并抽取日志（80 篇/387 次调用/token） |
| `evals/artifacts/corpus-v2/p3/extract-logs/` | 逐篇抽取日志与输出留痕 |
| `evals/corpus-full/knowledge-check-report.json` | 结构 + chunk 级支撑校验报告（0 ERROR） |
| `evals/corpus-full/knowledge-spotcheck.json` | 30% 分层抽检结果与 `rejected_claims` |
| `evals/artifacts/corpus-v2/p3/knowledge-spotcheck-review-pack.md` | 抽检复核材料 |

## 6. 下一步

进入 P4：validator v3 严格模式、语义门与质量报告工具链（为 P5 200 题出题做前置门）；同时需将下游出题/冻结工具中的旧 `corpus_id` / 旧 selection 路径切换到 `corpus-full-v2-0dea63bde9bc` 与 `formal-v3-selection.json`。
