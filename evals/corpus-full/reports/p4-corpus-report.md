# P4 语料扩产报告：800 篇 corpus-full

> 所属：[阶段 03 · P4](../../plan/03-dataset-construction.md#p4语料扩产-800-篇8-领域--5-批--20-篇) ｜ 日期：2026-12-05 ｜ 执行口径：用户明确「一次性连续执行 P4/P5/P6」，不再逐批停下审核。

## 1. 生成方式

- 体裁骨架：以 corpus-small 同领域的 9–10 篇文档为**体裁判读模板**（仅复用章节结构与体裁类型，不复用品牌、实体、事实与数值）；
- 簇设计：8 领域 × 10 个虚构企业/机构/主题簇（D1 前 2 簇为已有手写精写，其余 8 簇为生成）；
- 变体生成：每簇 10 篇，按 A/B 格式方案交替，实体替换 + 簇级统一数字扰动（固定 sha256 种子，可重复）；
- 表格篇：由 `table_templates.py` 按领域生成结构化 XLSX（参数表、合同对照表、检验价格表、实验数据表、接口配额表、经营数据表、园区指标表），每表附数据字典；
- 生成器：`evals/corpus-full/tools/generate_corpus.py`（确定性，重复执行结果一致）。

## 2. 规模与格式

| 指标 | 目标 | 实际 | 结果 |
|---|---:|---:|---|
| 文档总数 | 800 | 800 | ✅ |
| D1–D8 每领域 | 100 | 100 | ✅ |
| PDF | 205 | 205 | ✅ |
| DOCX | 180 | 180 | ✅ |
| XLSX | 105 | 105 | ✅ |
| Markdown | 310 | 310 | ✅ |

格式按领域逐项核对与计划 1.5 节完全一致。

## 3. 字数校验

- 中文正文（MD/PDF/DOCX）：3000–3600 汉字，`check_corpus.py` 全量通过；
- XLSX：解析后非空白字符 ≥1800，全量通过；
- D6 英文技术文档：≥650 英文单词 / ≥3800 非空白字符，全量通过；
- 自检命令：`python3 evals/corpus-full/tools/check_corpus.py --require-count 800` → PASS。

## 4. 子域与 L 矩阵

- 每领域 2–3 个子域，每个子域 20–50 篇（见 `l-matrix.md`）；
- 文档分组已生成：`evals/corpus-full/planning/doc-groups.json`（Dev 20 / Regression 60 / Hidden 20，`--check` 通过）；
- L1–L6 覆盖情况见 `l-matrix.md`；D7 等以表格为主的领域 L5 覆盖偏少，已通过台账层补充并在报告中注明。

## 5. 难例素材

- 多跳锚点 529 篇、干扰角色 172 篇、版本新/旧角色 164 篇；
- 每领域均有版本组（见 `hard-case-inventory.md`）；
- T7 素材标签：absolute 184 / near_miss 120 / temporal 116（按文档计）；
- 每簇均含说明书、安装、保修、参数表、配件表、故障、FAQ、保养等体裁，支撑 T3/T7/T8/T9 出题。

## 6. 可复现

- 源文件 SHA-256：`evals/corpus-full/source-sha256.json`，覆盖 800 个源文件，collection_sha256 已记录；
- 成品 SHA-256：`evals/corpus-full/files/sha256.json`（随构建生成）；
- 生成器与表格模板固定种子，重复执行逐字节一致（已用 build_files 重复执行验证）。

## 7. 真实灌库

- workspace：`rag-eval-corpus-full`（workspace_id=6）；
- 灌库结果：800/800 成功，0 失败，0 重试；**8,613 chunk**，位于目标 7,200–8,800（+7.7%）区间内；
- 灌库耗时：1,153,191 ms（约 19 分钟，逐篇 HTTP 上传含解析/切分/embedding/LanceDB 写入）；
- 数据集：`evals/datasets/corpus-full-380f44b069fc/`，含 `chunks.jsonl`（8,613 行）、`corpus-fingerprint.json`（800 文件哈希 + chunk 参数 + embedding 口径）、`ingest-report.json`、`source-sha256.json`；
- 指纹：`corpus_id = corpus-full-380f44b069fc`；`source_manifest_sha256` 与 `source-sha256.json` 已记录，可重复复算。
