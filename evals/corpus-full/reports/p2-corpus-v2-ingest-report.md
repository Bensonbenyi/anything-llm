# 阶段 03 · P2 语料库 v2 真实灌库与冻结报告

> 所属：[阶段 03 正式计划](../../plan/03-dataset-construction.md) ｜ 日期：2026-12-18
> 范围：`corpus-full-v2` 全部 400 篇真实灌库 → workspace `rag-eval-corpus-full-v2` → 新 `corpus_id` 与指纹冻结
> 前置报告：[`d1-trial-report.md`](d1-trial-report.md)、[`d2-d8-batch-report.md`](d2-d8-batch-report.md)

## 1. 结论

**400 篇语料已通过官方真实摄取链路一次性灌库成功，冻结新语料版本 `corpus-full-v2-0dea63bde9bc`（5,378 chunks）。**

- 灌库：400/400 篇成功、0 失败、0 重试；耗时合计约 10.5 分钟；
- chunk：5,378 个真实 chunk（来自 LanceDB 表与 SQLite vector 映射），台账、向量库、灌库日志三方数量严格一致；
- 参数：`chunk_size=500` / `chunk_overlap=20`，embedding `Xenova/bge-small-zh-v1.5`（native，512 维），LanceDB；
- workspace：`rag-eval-corpus-full-v2`（id=8，`similarityThreshold=0.25`、`topN=4`、`openAiHistory=20`、`chatMode=chat`、`vectorSearchMode=default`）；
- 隔离：仅保留 `rag-eval-baseline` 与新建 `rag-eval-corpus-full-v2` 两个 workspace；旧 `corpus_id=corpus-full-380f44b069fc` 与旧 workspace/数据未复用。

## 2. 关键标识与指纹

| 项 | 值 |
|---|---|
| `corpus_id` | `corpus-full-v2-0dea63bde9bc` |
| dataset 目录 | `evals/datasets/corpus-full-v2-0dea63bde9bc/` |
| workspace | `rag-eval-corpus-full-v2`（id=8） |
| chunk 数 | 5,378 |
| 篇均 chunk | 13.45 |
| workspace_documents 行 | 677（400 篇中 53 个 XLSX 工作簿被 collector 按 sheet 拆成 330 个文档，其余 347 篇各 1 个文档） |
| `files_total_sha256` | `46870de6934a44b737548120a1b3d54540615d8af16ab03d654db2102070d35c` |
| `source_manifest_sha256` | `f643de317eccc512b5825334a295f663dba1dc893ec490f990c0dcb2249f6b48` |
| 语料源集合哈希（`source-sha256.json`） | `b3621d6e081f02b1273eba8ee3df0779b23ef85a51faba35a01f7e5f0bc33be8` |

## 3. 灌库链路

1. 启动 collector（`node collector/index.js`，端口 8888，启动时清空 hotdir/tmp）；
2. 通过 API 创建 workspace `rag-eval-corpus-full-v2` 并核对参数；
3. `ingest_corpus.mjs` 对 `manifest.json` 中 400 篇逐篇调用
   `POST /api/v1/document/upload`（`addToWorkspaces`）→ collector 解析（PDF/DOCX/XLSX/MD）→ TextSplitter（500/20）→ bge-small-zh-v1.5 embedding → LanceDB；
4. `finalize_ingest.mjs` 从 LanceDB + SQLite + `vector-cache` 还原 chunk 顺序，校验三方数量一致后生成 `chunks.jsonl`、`corpus-fingerprint.json`、`ingest-report.json`，并复制 `source-sha256.json`。

## 4. 分布与完整性校验

| 领域 | 文档数 | chunk 数 |
|---|---:|---:|
| D1 产品说明 | 50 | 569 |
| D2 法律合同 | 50 | 580 |
| D3 医疗健康 | 50 | 605 |
| D4 学术论文 | 50 | 663 |
| D5 小说文学 | 50 | 547 |
| D6 技术文档 | 50 | 1,252 |
| D7 财务商业 | 50 | 641 |
| D8 新闻博客 | 50 | 521 |
| **合计** | **400** | **5,378** |

| 格式 | 文档数 | chunk 数 |
|---|---:|---:|
| PDF | 103 | 1,268 |
| DOCX | 88 | 1,054 |
| XLSX | 53 | 704 |
| MD | 156 | 2,352 |

完整性核对（全部通过）：

- `chunks.jsonl` 5,378 行 = LanceDB `rag-eval-corpus-full-v2` 行数 = ingest-log `chunk_count` 合计；SQLite 该 workspace 的 `document_vectors` 也是 5,378；
- 400/400 篇语料均至少 1 个 chunk，chunk 覆盖文档数 400，chunk_id 全局唯一（5,378）；空文本 chunk = 0；
- 单 chunk 字符数 min 107 / 平均 478.8 / max 636（500 正文 + chunk 头部 `<document_metadata>`）；
- 每篇文档内 `chunk_index` 连续覆盖 0..n-1；
- `corpus-fingerprint.json` 记录 files.count=400、`chunking` 500/20、`embedding` bge-small-zh-v1.5/512 维、chunk_count=5,378；
- dataset 内 `source-sha256.json` 与 `evals/corpus-full/source-sha256.json` 内容一致；
- 向量检索冒烟：查询“泠杉 L5 额定制冷量”返回 D1 相关真实 chunk；
- 旧版本隔离：`evals/datasets/` 下只有 `corpus-full-v2-0dea63bde9bc`；LanceDB 仅 `rag-eval-baseline` 与 `rag-eval-corpus-full-v2`；DB 中无旧 corpus workspace。

## 5. 产物

| 路径 | 内容 |
|---|---|
| `evals/artifacts/04-ingest-log.json` | 400 篇逐篇灌库日志（状态/耗时/chunk/文档位置） |
| `evals/datasets/corpus-full-v2-0dea63bde9bc/chunks.jsonl` | 5,378 chunk 台账（含 vectorId、doc_id、domain、chunk_index、text 等） |
| `evals/datasets/corpus-full-v2-0dea63bde9bc/corpus-fingerprint.json` | 语料指纹与 `corpus_id` |
| `evals/datasets/corpus-full-v2-0dea63bde9bc/ingest-report.json` | 灌库报告（分布/完整性/大小） |
| `evals/datasets/corpus-full-v2-0dea63bde9bc/source-sha256.json` | 源文件哈希副本 |

## 6. 下一步

P2 语料重建与真实灌库已完成，进入 P3：从冻结的 400 篇语料中选择 80 篇出题文档池（8 领域 × 10 篇，Dev/Regression/Hidden 文档隔离），抽取 80 份知识卡并做 chunk 级支撑校验与抽检。
