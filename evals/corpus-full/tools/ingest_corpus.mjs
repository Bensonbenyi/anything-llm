#!/usr/bin/env node
/**
 * 任务 2：通过真实摄取链路把 corpus-small 灌入评测 workspace。
 *
 * 链路：POST /api/v1/document/upload -> collector 解析 -> TextSplitter -> embedding -> LanceDB。
 * 不绕过系统直接写向量库；本脚本只负责逐篇调用官方 HTTP API 并记录耗时与 chunk 数。
 *
 * 用法：
 *   EVAL_API_KEY=xxx node evals/corpus-full/tools/ingest_corpus.mjs \
 *     --workspace rag-eval-corpus-small \
 *     --log evals/artifacts/03-ingest-log.json
 *
 * 支持断点续跑：日志中 status=success 的 id 会被跳过。
 */
import fs from "node:fs";
import path from "node:path";
import { DatabaseSync } from "node:sqlite";

const ROOT = path.resolve(import.meta.dirname, "../../..");

function parseArgs(argv) {
  const args = {
    baseUrl: "http://localhost:3001",
    workspace: "rag-eval-corpus-full",
    manifest: "evals/corpus-full/manifest.json",
    log: "evals/artifacts/04-ingest-log.json",
    corpusDir: "evals/corpus-full",
    db: "server/storage/anythingllm.db",
    only: null,
    retries: 2,
  };
  for (let i = 0; i < argv.length; i++) {
    const key = argv[i];
    if (!key.startsWith("--")) continue;
    const name = key.slice(2);
    if (name === "only") args.only = argv[++i];
    else if (name === "corpus-dir") args.corpusDir = argv[++i];
    else if (name in args) args[name] = argv[++i];
    else throw new Error(`Unknown argument: ${key}`);
  }
  return args;
}

const args = parseArgs(process.argv.slice(2));
const apiKey = process.env.EVAL_API_KEY;
if (!apiKey) throw new Error("EVAL_API_KEY is required");

const manifestPath = path.resolve(ROOT, args.manifest);
const logPath = path.resolve(ROOT, args.log);
const dbPath = path.resolve(ROOT, args.db);
const manifest = JSON.parse(fs.readFileSync(manifestPath, "utf8"));
const db = new DatabaseSync(dbPath);

const workspace = db
  .prepare("SELECT id FROM workspaces WHERE slug = ?")
  .get(args.workspace);
if (!workspace) throw new Error(`Workspace not found: ${args.workspace}`);

const chunkCountStmt = db.prepare(`
  SELECT COUNT(*) AS count
  FROM document_vectors v
  JOIN workspace_documents d ON v.docId = d.docId
  WHERE d.workspaceId = ? AND d.docpath = ?
`);

function loadLog() {
  if (!fs.existsSync(logPath)) return { meta: {}, docs: [] };
  return JSON.parse(fs.readFileSync(logPath, "utf8"));
}

const log = loadLog();
log.meta = {
  workspace: args.workspace,
  workspace_id: workspace.id,
  ingest_method: "POST /api/v1/document/upload (addToWorkspaces)",
  started_at: log.meta?.started_at || new Date().toISOString(),
  base_url: args.baseUrl,
};
const done = new Set(
  log.docs.filter((d) => d.status === "success").map((d) => d.id)
);

function saveLog() {
  fs.mkdirSync(path.dirname(logPath), { recursive: true });
  fs.writeFileSync(logPath, JSON.stringify(log, null, 2) + "\n", "utf8");
}

async function uploadOne(doc, attempt) {
  const filePath = path.resolve(ROOT, args.corpusDir, doc.output);
  const bytes = fs.readFileSync(filePath);
  const form = new FormData();
  // multer 只暴露 file 之前追加的文本字段，顺序不能反
  form.append("addToWorkspaces", args.workspace);
  form.append(
    "file",
    new Blob([bytes], { type: "application/octet-stream" }),
    path.basename(filePath)
  );

  const startedAt = Date.now();
  const response = await fetch(
    `${args.baseUrl}/api/v1/document/upload`,
    {
      method: "POST",
      headers: { Authorization: `Bearer ${apiKey}` },
      body: form,
    }
  );
  const elapsedMs = Date.now() - startedAt;
  const body = await response.json().catch(() => null);
  if (!response.ok || !body?.success) {
    throw new Error(
      body?.error || `HTTP ${response.status} on attempt ${attempt}`
    );
  }
  const documents = (body.documents || []).map((d) => ({
    location: d.location,
    title: d.title,
    wordCount: d.wordCount,
  }));
  if (documents.length === 0) throw new Error("No documents returned");

  let chunkCount = 0;
  for (const d of documents) {
    const row = chunkCountStmt.get(workspace.id, d.location);
    d.chunk_count = Number(row?.count || 0);
    chunkCount += d.chunk_count;
  }
  return { elapsedMs, documents, chunkCount };
}

const targets = manifest.docs.filter(
  (d) => !args.only || d.id === args.only
);
console.log(
  `Ingest ${targets.length} docs into ${args.workspace} (workspace_id=${workspace.id})`
);

for (const doc of targets) {
  if (done.has(doc.id)) {
    console.log(`[skip] ${doc.id} already success`);
    continue;
  }

  const record = log.docs.find((d) => d.id === doc.id);
  const entry = record || {
    id: doc.id,
    domain: doc.domain,
    sub_domain: doc.sub_domain,
    format: doc.format,
    title: doc.title,
    file: doc.output,
    status: "pending",
    attempts: 0,
  };
  if (!record) log.docs.push(entry);

  for (let attempt = 1; attempt <= args.retries + 1; attempt++) {
    entry.attempts = attempt;
    try {
      const result = await uploadOne(doc, attempt);
      Object.assign(entry, {
        status: "success",
        elapsed_ms: result.elapsedMs,
        chunk_count: result.chunkCount,
        documents: result.documents,
        error: null,
        finished_at: new Date().toISOString(),
      });
      console.log(
        `[ok] ${doc.id} ${doc.format} chunks=${result.chunkCount} ` +
          `docs=${result.documents.length} ${result.elapsedMs}ms`
      );
      break;
    } catch (e) {
      entry.status = "failed";
      entry.error = e.message;
      console.error(`[fail] ${doc.id} attempt ${attempt}: ${e.message}`);
      if (attempt <= args.retries) await new Promise((r) => setTimeout(r, 3000));
    }
  }
  saveLog();
}

const summary = {
  total: log.docs.length,
  success: log.docs.filter((d) => d.status === "success").length,
  failed: log.docs.filter((d) => d.status === "failed").length,
  chunk_count: log.docs.reduce((sum, d) => sum + (d.chunk_count || 0), 0),
  elapsed_ms: log.docs.reduce((sum, d) => sum + (d.elapsed_ms || 0), 0),
  finished_at: new Date().toISOString(),
};
log.summary = summary;
saveLog();
console.log("SUMMARY", JSON.stringify(summary));
db.close();