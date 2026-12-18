#!/usr/bin/env node
/**
 * 从真实灌库结果生成 corpus-full chunk 台账、语料指纹与灌库报告。
 *
 * 数据来源（只读，不写向量库）：
 * - LanceDB 表（workspace slug）：真实 chunk（id / text / 元数据）
 * - SQLite workspace_documents + document_vectors：docId / vectorId 映射
 * - server/storage/vector-cache：同一文档 chunk 的原始顺序（用于稳定排序）
 * - evals/artifacts/04-ingest-log.json：逐篇灌库耗时与文档位置
 *
 * 用法：
 *   node evals/corpus-full/tools/finalize_ingest.mjs \
 *     --workspace rag-eval-corpus-full-v2 \
 *     --log evals/artifacts/04-ingest-log.json \
 *     --datasets-dir evals/datasets
 */
import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import { createRequire } from "node:module";
import { DatabaseSync } from "node:sqlite";

const ROOT = path.resolve(import.meta.dirname, "../../..");
const SERVER_REQUIRE = createRequire(path.resolve(ROOT, "server/package.json"));
const COLLECTOR_REQUIRE = createRequire(
  path.resolve(ROOT, "collector/package.json")
);
const lancedb = SERVER_REQUIRE("@lancedb/lancedb");
const { v5: uuidv5 } = SERVER_REQUIRE("uuid");
// 与 collector 相同口径：cl100k_base 对 chunk 文本重新计数。
// 注意：LanceDB 行里的 token_count_estimate 是整篇文档级值（collector 解析时写入，
// 被原样复制到每个 chunk），不能当 chunk 级 token 使用。
const { tokenizeString } = COLLECTOR_REQUIRE("./utils/tokenizer");

function parseArgs(argv) {
  const args = {
    workspace: "rag-eval-corpus-full-v2",
    log: "evals/artifacts/04-ingest-log.json",
    datasetsDir: "evals/datasets",
    db: "server/storage/anythingllm.db",
    manifest: "evals/corpus-full/manifest.json",
    corpusDir: "evals/corpus-full",
    vectorCache: "server/storage/vector-cache",
  };
  for (let i = 0; i < argv.length; i++) {
    if (!argv[i].startsWith("--")) continue;
    const name = argv[i]
      .slice(2)
      .replace(/-([a-z])/g, (_, char) => char.toUpperCase());
    args[name] = argv[++i];
    if (name === "corpus-dir") args.corpusDir = argv[i];
  }
  return args;
}

const args = parseArgs(process.argv.slice(2));
const manifest = JSON.parse(
  fs.readFileSync(path.resolve(ROOT, args.manifest), "utf8")
);
const ingestLog = JSON.parse(
  fs.readFileSync(path.resolve(ROOT, args.log), "utf8")
);
const db = new DatabaseSync(path.resolve(ROOT, args.db));

const workspace = db
  .prepare("SELECT id, slug FROM workspaces WHERE slug = ?")
  .get(args.workspace);
if (!workspace) throw new Error(`Workspace not found: ${args.workspace}`);

// 1. 读 LanceDB 全部 chunk 行
const lance = await lancedb.connect(path.resolve(ROOT, "server/storage/lancedb"));
const table = await lance.openTable(args.workspace);
const rows = await table.query().limit(100_000).toArray();
const rowById = new Map(rows.map((row) => [row.id, row]));

// 2. 读 SQLite 文档与向量映射
const docs = db
  .prepare(
    "SELECT docId, filename, docpath FROM workspace_documents WHERE workspaceId = ?"
  )
  .all(workspace.id);
const docByPath = new Map(docs.map((doc) => [doc.docpath, doc]));
const vectors = db
  .prepare("SELECT docId, vectorId FROM document_vectors")
  .all();
const vectorIdsByDoc = new Map();
for (const v of vectors) {
  if (!vectorIdsByDoc.has(v.docId)) vectorIdsByDoc.set(v.docId, []);
  vectorIdsByDoc.get(v.docId).push(v.vectorId);
}

// 3. 按 vector-cache 恢复文档内 chunk 顺序；缓存缺失时回退 LanceDB 行序
function cachedOrder(docpath) {
  const digest = uuidv5(docpath, uuidv5.URL);
  const file = path.resolve(ROOT, args.vectorCache, `${digest}.json`);
  if (!fs.existsSync(file)) return null;
  const batches = JSON.parse(fs.readFileSync(file, "utf8"));
  const ids = [];
  for (const batch of batches) for (const chunk of batch) ids.push(chunk.id);
  return ids;
}

// 4. 构建 location -> 语料条目映射
const logById = new Map(ingestLog.docs.map((d) => [d.id, d]));
const locToCorpus = new Map();
for (const doc of ingestLog.docs) {
  for (const location of doc.documents || []) {
    locToCorpus.set(location.location, doc.id);
  }
}
const manifestById = new Map(manifest.docs.map((d) => [d.id, d]));

// 5. 按 manifest 顺序导出 chunk 台账
const ledger = [];
const perCorpus = new Map();
const usedVectorIds = new Set();

for (const corpusDoc of manifest.docs) {
  const logDoc = logById.get(corpusDoc.id);
  if (!logDoc || logDoc.status !== "success") continue;
  let corpusChunks = 0;
  for (const location of logDoc.documents || []) {
    const doc = docByPath.get(location.location);
    if (!doc) throw new Error(`Missing workspace document: ${location.location}`);
    const vectorIds = vectorIdsByDoc.get(doc.docId) || [];
    const cached = cachedOrder(doc.docpath);
    const ordered = cached
      ? cached.filter((id) => rowById.has(id))
      : rows.filter((row) => vectorIds.includes(row.id)).map((row) => row.id);
    if (ordered.length !== vectorIds.length) {
      throw new Error(
        `Order mismatch for ${doc.docpath}: ordered=${ordered.length} db=${vectorIds.length}`
      );
    }
    ordered.forEach((chunkId, index) => {
      const row = rowById.get(chunkId);
      if (!row) throw new Error(`Missing chunk row: ${chunkId}`);
      const text = String(row.text || "");
      ledger.push({
        chunk_id: chunkId,
        doc_id: doc.docId,
        doc_path: doc.docpath,
        corpus_doc_id: corpusDoc.id,
        source_file: corpusDoc.output,
        domain: corpusDoc.domain,
        sub_domain: corpusDoc.sub_domain,
        format: corpusDoc.format,
        doc_title: corpusDoc.title,
        chunk_index: index,
        char_count: text.length,
        chunk_token_count_estimate: tokenizeString(text),
        source_doc_token_count_estimate: row.token_count_estimate ?? null,
        text,
      });
      usedVectorIds.add(chunkId);
      corpusChunks += 1;
    });
  }
  perCorpus.set(corpusDoc.id, corpusChunks);
}

// 6. 完整性校验：台账 == LanceDB 行 == 灌库日志 chunk 总数
const expectedChunks = ingestLog.docs.reduce(
  (sum, d) => sum + (d.chunk_count || 0),
  0
);
if (ledger.length !== rows.length)
  throw new Error(`Ledger rows ${ledger.length} != LanceDB rows ${rows.length}`);
if (ledger.length !== expectedChunks)
  throw new Error(`Ledger rows ${ledger.length} != ingest log ${expectedChunks}`);
if (usedVectorIds.size !== rows.length)
  throw new Error(`Duplicate or missing vector ids in ledger`);

// 7. 计算 400 篇成品文件哈希（语料指纹的稳定部分）
const fileHashes = manifest.docs
  .map((doc) => ({
    id: doc.id,
    path: doc.output,
    sha256: crypto
      .createHash("sha256")
      .update(fs.readFileSync(path.resolve(ROOT, args.corpusDir, doc.output)))
      .digest("hex"),
  }))
  .sort((a, b) => a.id.localeCompare(b.id));
const filesTotalHash = crypto
  .createHash("sha256")
  .update(fileHashes.map((f) => `${f.id}\0${f.sha256}\n`).join(""))
  .digest("hex");

const chunking = {
  splitter: "server/utils/TextSplitter (splitText + determineMaxChunkSize)",
  chunk_size: 500,
  chunk_overlap: 20,
  source:
    "embeddingMaxChunkLength=500 for Xenova/bge-small-zh-v1.5; no system_settings override",
};
const embedding = {
  engine: "native",
  model: "Xenova/bge-small-zh-v1.5",
  dimensions: 512,
  query_prefix:
    "为这个句子生成表示以用于检索相关文章：",
  passage_prefix: "",
};
const idPayload = JSON.stringify({
  files_total_sha256: filesTotalHash,
  chunking,
  embedding,
  chunk_count: ledger.length,
});
const corpusId =
  `${manifest.corpus || "corpus"}-` +
  crypto.createHash("sha256").update(idPayload).digest("hex").slice(0, 12);

// 8. 目录与产物
const outDir = path.resolve(ROOT, args.datasetsDir, corpusId);
fs.mkdirSync(outDir, { recursive: true });
fs.writeFileSync(
  path.join(outDir, "chunks.jsonl"),
  ledger.map((row) => JSON.stringify(row)).join("\n") + "\n",
  "utf8"
);

const perDomain = {};
const perFormat = {};
for (const doc of manifest.docs) {
  perDomain[doc.domain] ??= { docs: 0, chunks: 0 };
  perDomain[doc.domain].docs += 1;
  perDomain[doc.domain].chunks += perCorpus.get(doc.id) || 0;
  perFormat[doc.format] ??= { docs: 0, chunks: 0 };
  perFormat[doc.format].docs += 1;
  perFormat[doc.format].chunks += perCorpus.get(doc.id) || 0;
}

function dirSize(dir) {
  if (!fs.existsSync(dir)) return 0;
  let total = 0;
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, entry.name);
    if (entry.isDirectory()) total += dirSize(p);
    else total += fs.statSync(p).size;
  }
  return total;
}

const totalDocuments = ingestLog.docs.reduce(
  (sum, d) => sum + (d.documents?.length || 0),
  0
);
const xlsxWorkbooks = manifest.docs.filter((d) => d.format === "xlsx").length;
const elapsedMs = ingestLog.docs.reduce(
  (sum, d) => sum + (d.elapsed_ms || 0),
  0
);
const fingerprint = {
  corpus_id: corpusId,
  corpus: manifest.corpus || "corpus-full",
  corpus_version: manifest.corpus_version || "v1",
  created_at: new Date().toISOString(),
  id_recipe:
    "sha256(JSON.stringify({files_total_sha256, chunking, embedding, chunk_count})).slice(0,12); created_at is excluded so reruns with the same corpus and parameters stay stable",
  files_total_sha256: filesTotalHash,
  files: {
    count: fileHashes.length,
    per_file: fileHashes,
  },
  chunking,
  embedding,
  chunk_count: ledger.length,
  source_manifest: args.manifest,
  source_manifest_sha256: crypto
    .createHash("sha256")
    .update(fs.readFileSync(path.resolve(ROOT, args.manifest)))
    .digest("hex"),
};
fs.writeFileSync(
  path.join(outDir, "corpus-fingerprint.json"),
  JSON.stringify(fingerprint, null, 2) + "\n",
  "utf8"
);
const sourceShaPath = path.resolve(ROOT, args.corpusDir, "source-sha256.json");
if (fs.existsSync(sourceShaPath)) {
  fs.copyFileSync(sourceShaPath, path.join(outDir, "source-sha256.json"));
}

const report = {
  corpus_id: corpusId,
  corpus: manifest.corpus || "corpus-full",
  corpus_version: manifest.corpus_version || "v1",
  workspace: args.workspace,
  workspace_id: workspace.id,
  ingest_method:
    "POST /api/v1/document/upload (collector -> TextSplitter -> bge-small-zh-v1.5 -> LanceDB)",
  ingest_started_at: ingestLog.meta?.started_at || null,
  ingest_finished_at: ingestLog.summary?.finished_at || null,
  docs_total: manifest.docs.length,
  docs_success: ingestLog.docs.filter((d) => d.status === "success").length,
  docs_failed: ingestLog.docs.filter((d) => d.status !== "success").length,
  retries: ingestLog.docs.filter((d) => (d.attempts || 1) > 1).length,
  chunk_count: ledger.length,
  chunks_per_doc_mean: Number((ledger.length / manifest.docs.length).toFixed(2)),
  ingest_elapsed_ms_total: elapsedMs,
  ingest_elapsed_note:
    "逐篇 HTTP 上传耗时之和，含 collector 解析、切分、embedding 与 LanceDB 写入；不是单独的 embedding 耗时。",
  vector_store_size_bytes: dirSize(
    path.resolve(ROOT, "server/storage/lancedb")
  ),
  corpus_table_size_bytes: dirSize(
    path.resolve(ROOT, `server/storage/lancedb/${args.workspace}.lance`)
  ),
  document_count_in_workspace: totalDocuments,
  xlsx: {
    workbooks: xlsxWorkbooks,
    note:
      "collector 未启用 parseOnly 时按 sheet 拆分为独立文档；工作簿仍按语料 1 篇计数，chunk 按整簿汇总。",
  },
  per_domain: perDomain,
  per_format: perFormat,
  per_doc: manifest.docs.map((doc) => ({
    id: doc.id,
    domain: doc.domain,
    format: doc.format,
    documents: logById.get(doc.id)?.documents?.length || 0,
    chunk_count: perCorpus.get(doc.id) || 0,
    elapsed_ms: logById.get(doc.id)?.elapsed_ms || 0,
  })),
  deviation_note: "正式计划 v2 未设固定 chunk 总数目标；灌库完整性以 chunks.jsonl 行数 = LanceDB 行数 = ingest-log chunk 总数三方一致为准。XLSX 工作簿在 collector 中按 sheet 拆分，chunk 按整簿汇总。",
};
fs.writeFileSync(
  path.join(outDir, "ingest-report.json"),
  JSON.stringify(report, null, 2) + "\n",
  "utf8"
);

console.log(
  JSON.stringify(
    {
      corpus_id: corpusId,
      out_dir: path.relative(ROOT, outDir),
      chunks: ledger.length,
      docs: report.docs_success,
      chunks_per_doc_mean: report.chunks_per_doc_mean,
      per_domain: perDomain,
    },
    null,
    2
  )
);
db.close();