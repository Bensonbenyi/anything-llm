# corpus-small 灌库数据集（corpus_id: `corpus-small-0e483c54a04d`）

> 所属：[阶段 03 计划](../../plan/03-dataset-construction.md) ｜ 语料：[corpus-small](../../corpus-small/README.md) ｜ 方案依据：[第 3.2.3 节](../../docs/03-dataset-design.md)
> 状态：任务 2 已完成（80/80 篇灌库成功，实测 842 chunk）；任务 4/5 题集已产出（path-a 98 + path-b 70 = 168 题 Pilot 子集）。2026-12-05 拍板：420 扩量暂停，阶段 03 转向 v1.0（800 篇 corpus-full / 1,000 正式 + 200 鲁棒性）；本目录的 168 题保留为 Pilot 流程验证资产，不进入 v1.0 配额。

---

## 1. 目录与文件

```
evals/datasets/corpus-small-0e483c54a04d/
├── README.md                  # 本文件：灌库记录、指纹口径、变更纪律、偏差记录
├── chunks.jsonl               # 842 行 chunk 台账（真实 LanceDB chunk）
├── corpus-fingerprint.json    # 语料指纹（文件集合哈希 + 切分参数 + embedding + chunk_count）
├── ingest-report.json         # 逐篇耗时/chunk 数、领域与格式汇总、向量库大小
├── path-a/                    # 任务 4：路径 A 人工精标（种子集 + T6/T7/T8/T9，共 98 题）
├── path-b/                    # 任务 5：路径 B 合成（T1–T5，共 70 题）
└── scaling/                   # 任务 5.5：420 扩量配额（已暂停，冻结为历史记录）
```

> 题集总量：`path-a/` 98 题 + `path-b/` 70 题 = **168 题**（8 领域 × 21，Pilot 阶段）；420 扩量已暂停，`scaling/` 仅作历史记录；v1.0 的 1,000 + 200 题在 corpus-full 数据集上重建，不复用本目录题集配额。

- 台账字段：`chunk_id`（LanceDB vectorId）、`doc_id`（workspace_documents.docId）、`doc_path`、`corpus_doc_id`（d1-01…）、`source_file`、`domain`、`sub_domain`、`format`、`doc_title`、`chunk_index`（文档内顺序）、`char_count`、`chunk_token_count_estimate`（按该 chunk 文本用 cl100k_base 重算）、`source_doc_token_count_estimate`（整篇文档级参考值，来自 collector，勿当 chunk 级使用）、`text`（含 `<document_metadata>` 头的完整 chunk 文本）。
- 字段修正（2026-12-05）：早期台账把 collector 的文档级 `token_count_estimate` 原样复制到每个 chunk（首行 566 字符的 chunk 显示 4592，而真实 chunk token 为 521），会高估 chunk token 约 9 倍；现已改为 chunk 级重算并保留文档级字段。`corpus_id` 与指纹不受影响。
- 台账顺序：按 manifest 的语料顺序、文档 location、文档内 chunk 顺序排列；文档内顺序由 `server/storage/vector-cache` 的原始切分顺序恢复，并与 LanceDB 行逐 id 校验。
- 定位 gold：用 `corpus_doc_id` 或 `source_file` 过滤，再用关键词在 `text` 中匹配；`chunk_id` 可直接写入题集 `gold_chunk_ids`。

## 2. 灌库方式（真实链路）

- workspace：`rag-eval-corpus-small`（workspace_id=5，`chatMode=chat`，`vectorSearchMode=default`，`similarityThreshold=0.25`，`topN=4`）。
- 链路：`POST /api/v1/document/upload` → collector 解析 → `TextSplitter`（chunkSize=500 / chunkOverlap=20）→ `Xenova/bge-small-zh-v1.5`（native ONNX，512 维）→ LanceDB（`server/storage/lancedb/rag-eval-corpus-small.lance`）。未使用任何绕过系统的私有灌库方式。
- 80 篇全部成功，失败 0、重试 0；逐篇 HTTP 耗时合计约 79.4 秒（含解析、切分、embedding 与写库，不是单独的 embedding 耗时）。
- 向量库大小：整个 `server/storage/lancedb` 约 4.09 MB，其中 `rag-eval-corpus-small.lance` 约 4.08 MB。
- 文档数：workspace 内 120 个解析文档。8 个 XLSX 工作簿在 collector 未启用 `parseOnly` 时按 sheet 拆为独立文档（共 48 个 sheet 文档），但语料口径仍按 **1 个工作簿 = 1 篇**，chunk 按整簿汇总。
- 逐篇 chunk/耗时数据见 `ingest-report.json` 的 `per_doc`；分领域 chunk：D1 100 / D2 90 / D3 97 / D4 115 / D5 98 / D6 137 / D7 106 / D8 99。

## 3. 语料指纹口径

`corpus_id` 由以下四项的 canonical JSON 做 sha256，取前 12 位十六进制：

```
files_total_sha256   # 80 个成品文件按 id 排序的 "id\0sha256\n" 拼接后再 sha256
chunking             # splitter / chunk_size=500 / chunk_overlap=20
embedding            # native / Xenova/bge-small-zh-v1.5 / 512 维 / prefix 约定
chunk_count          # 真实灌库 842
```

- **`created_at` 不参与 `corpus_id`**：同一语料与参数重跑必须得到同一 id。本次已实测：连续两次执行 `finalize_ingest.mjs`，`created_at` 不同而 `corpus_id` 均为 `corpus-small-0e483c54a04d`，`chunk_count` 均为 842。
- `corpus-fingerprint.json` 同时保存每文件 sha256、manifest sha256 与 `id_recipe`，可按 recipe 复算。
- 反过来说，**任一成品文件、切分参数、embedding 模型或 chunk_count 变化，`corpus_id` 必变**；即使 `chunk_count` 因切分实现升级而变化，也会触发新 id。

### 3.1 指纹变更纪律（必须遵守）

1. **指纹变化即新基线**：新 `corpus_id` 下的题集与旧题集、旧评测结果不可直接比较。
2. 题集 JSONL 的 `source_corpus_id` 与 Phoenix Dataset 的元数据必须绑定本 `corpus_id`；任何一侧改动必须同步升级另一侧。
3. 语料源文件与成品文件是权威资产；不得为了让指标好看而修改语料后沿用旧 `corpus_id`。
4. `chunk_count` 与 `created_at` 必须如实记录，不得预估或回填。
5. 向量库与 SQLite 属运行态，不入 git；本目录的台账/指纹/报告入 git，作为可审计快照。

## 4. chunk 总量偏差记录（不静默接受）

- 目标区间：**480–850**（2026-12-05 任务 2 后口径；任务 1 阶段曾为 480–800）。
- 实测：**842**，位于修订后区间内；相对原 800 上限多 42 个（5.25%），按用户拍板“允许小幅偏差、可改 Docs/Plan 对齐文件描述口径”处理，不视为验收失败。
- 分解：
  - 任务 1 脚本预估 836（当时相对 800 超 36 个、约 4.5%），结论是"不削减，保留多跳/干扰/版本素材"。
  - 真实灌库比预估多 6 个，**全部来自 D7**（100 → 106）。D7 的 4 个多 sheet XLSX（季度经营、价格表、预算表、采购成本表）在真实上传时按 sheet 拆为独立文档，每个 sheet 的标题与边界行产生额外 chunk。其余 D1–D6、D8 与任务 1 预估逐一相等。
- 是否调整语料：**本轮不调整**，理由与任务 1 一致——削减会压缩多跳、干扰、表格计算与版本冲突所需的信息量，842 与 800 的 5.25% 偏差不影响检索/生成评测的有效性。`evals/docs/03-dataset-design.md`、`evals/plan/03-dataset-construction.md` 与语料 README 已同步为 480–850。
- 若后续必须严格 ≤800：优先方案是合并 D6 英文长篇与 D7 多 sheet 工作簿（预计可减 30–40 chunk），但这会改变语料语义与 T4/T3 素材，须作为**新语料版本**重走任务 1–2 并生成新 `corpus_id`，不得在旧基线上静默裁剪。

## 5. 复现

前置：server（:3001）与 collector（:8888）运行；`.env.development` 使用 native `Xenova/bge-small-zh-v1.5`（`embeddingMaxChunkLength=500`）；API key 通过环境变量传入，不入库。

```bash
# 1) 清空并重建评测 workspace（示例，按需执行）
KEY=...  # 本地生成的 API key，不提交
curl -s -X DELETE -H "Authorization: Bearer $KEY" \
  localhost:3001/api/v1/workspace/rag-eval-corpus-small
curl -s -X POST -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' \
  localhost:3001/api/v1/workspace/new \
  -d '{"name":"rag-eval-corpus-small","chatMode":"chat","vectorSearchMode":"default","similarityThreshold":0.25,"topN":4}'
curl -s -X POST -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' \
  localhost:3001/api/v1/workspace/rag-eval-corpus-small/update \
  -d '{"chatMode":"chat"}'

# 2) 逐篇真实上传并嵌入（支持断点续跑）
EVAL_API_KEY=$KEY node evals/corpus-small/tools/ingest_corpus.mjs

# 3) 生成台账、指纹与报告
node evals/corpus-small/tools/finalize_ingest.mjs
```

> 若重跑得到不同 `corpus_id`，先检查成品文件哈希、chunk 参数、embedding 模型与 `chunk_count` 是否变化；不要直接覆盖旧数据集目录。