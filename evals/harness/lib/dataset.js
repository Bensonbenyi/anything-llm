"use strict";

const fs = require("fs");
const path = require("path");

const ROOT = path.resolve(__dirname, "../../..");
const CORPUS_ID = "corpus-full-v2-0dea63bde9bc";
const ROBUSTNESS_CORPUS_ID = "corpus-robustness-32bb3efd4807";
const FORMAL_DIR = path.join(ROOT, "evals/datasets", CORPUS_ID, "qset-v3-formal");
const ROBUSTNESS_DIR = path.join(ROOT, "evals/datasets", CORPUS_ID, "qset-robustness");
const ROBUSTNESS_CHUNKS = path.join(ROOT, "evals/datasets", ROBUSTNESS_CORPUS_ID, "chunks.jsonl");
const FORMAL_CHUNKS = path.join(ROOT, "evals/datasets", CORPUS_ID, "chunks.jsonl");

const SUITES = {
  "formal-v3-dev": {
    file: path.join(FORMAL_DIR, "dev.jsonl"),
    phoenixDataset: "formal-v3-dev",
    workspaceSlug: "rag-eval-corpus-full-v2",
    corpusId: CORPUS_ID,
    chunksPath: FORMAL_CHUNKS,
    expectedChunks: 5378,
    split: "dev",
  },
  "formal-v3-regression-full": {
    file: path.join(FORMAL_DIR, "regression-full.jsonl"),
    phoenixDataset: "formal-v3-regression-full",
    workspaceSlug: "rag-eval-corpus-full-v2",
    corpusId: CORPUS_ID,
    chunksPath: FORMAL_CHUNKS,
    expectedChunks: 5378,
    split: "regression-full",
  },
  "formal-v3-regression-smoke": {
    file: path.join(FORMAL_DIR, "regression-smoke.jsonl"),
    phoenixDataset: "formal-v3-regression-smoke",
    workspaceSlug: "rag-eval-corpus-full-v2",
    corpusId: CORPUS_ID,
    chunksPath: FORMAL_CHUNKS,
    expectedChunks: 5378,
    split: "regression-smoke",
  },
  "formal-v3-hidden": {
    file: path.join(FORMAL_DIR, "hidden.jsonl"),
    phoenixDataset: "formal-v3-hidden",
    workspaceSlug: "rag-eval-corpus-full-v2",
    corpusId: CORPUS_ID,
    chunksPath: FORMAL_CHUNKS,
    expectedChunks: 5378,
    split: "hidden",
  },
  "formal-v3-formal-200": {
    file: path.join(FORMAL_DIR, "questions-all.jsonl"),
    phoenixDataset: "formal-v3-formal-200",
    uploadDataset: true,
    workspaceSlug: "rag-eval-corpus-full-v2",
    corpusId: CORPUS_ID,
    chunksPath: FORMAL_CHUNKS,
    expectedChunks: 5378,
    split: "formal-200",
  },
  "formal-v3-robustness": {
    file: path.join(ROBUSTNESS_DIR, "robustness.jsonl"),
    phoenixDataset: "formal-v3-robustness",
    workspaceSlug: "rag-eval-robustness",
    corpusId: ROBUSTNESS_CORPUS_ID,
    chunksPath: ROBUSTNESS_CHUNKS,
    expectedChunks: 511,
    extraChunksPath: FORMAL_CHUNKS,
    split: "robustness",
  },
};

function readJsonl(file) {
  if (!fs.existsSync(file)) throw new Error(`文件不存在: ${file}`);
  return fs
    .readFileSync(file, "utf8")
    .split(/\r?\n/)
    .filter((l) => l.trim())
    .map((l) => JSON.parse(l));
}

function loadQuestions(suiteName) {
  const spec = SUITES[suiteName];
  if (!spec) {
    throw new Error(`未知 suite: ${suiteName}（可选: ${Object.keys(SUITES).join(", ")}）`);
  }
  return { spec, questions: readJsonl(spec.file) };
}

function stripDocumentMetadata(text) {
  return String(text || "")
    .replace(/<document_metadata>[\s\S]*?<\/document_metadata>/g, "")
    .trim();
}

function loadChunkMap(spec) {
  const map = new Map();
  const paths = [spec.extraChunksPath, spec.chunksPath].filter(Boolean);
  for (const p of paths) {
    for (const rec of readJsonl(p)) {
      if (!map.has(rec.chunk_id)) {
        map.set(rec.chunk_id, {
          chunk_id: rec.chunk_id,
          doc_id: rec.corpus_doc_id || rec.doc_id,
          doc_title: rec.doc_title || null,
          chunk_index: rec.chunk_index ?? null,
          chunk_text: stripDocumentMetadata(rec.text),
          corpus_id: rec.source_file?.includes("corpus-robustness") ? ROBUSTNESS_CORPUS_ID : CORPUS_ID,
          source_file: rec.source_file || null,
        });
      }
    }
  }
  return map;
}

function loadDatasetVersion() {
  return JSON.parse(fs.readFileSync(path.join(FORMAL_DIR, "dataset-version.json"), "utf8"));
}

/**
 * 鲁棒性套件 gold_chunk_ids 指向正式语料 chunk_id；独立 robustness workspace 重新灌库后
 * 同一 base 文档的 chunk 获得新的 vectorId。按 (corpus_doc_id, chunk_index) 建立映射，
 * 被真实移除的文档（missing/partial 场景）自然没有映射。
 */
function buildRobustnessGoldMap(spec) {
  const formalKeyById = new Map();
  for (const rec of readJsonl(spec.extraChunksPath)) {
    formalKeyById.set(rec.chunk_id, `${rec.corpus_doc_id || rec.doc_id}::${rec.chunk_index}`);
  }
  const robByKey = new Map();
  for (const rec of readJsonl(spec.chunksPath)) {
    const key = `${rec.corpus_doc_id || rec.doc_id}::${rec.chunk_index}`;
    if (!robByKey.has(key)) robByKey.set(key, rec.chunk_id);
  }
  const map = new Map();
  for (const [formalId, key] of formalKeyById.entries()) {
    if (robByKey.has(key)) map.set(formalId, robByKey.get(key));
  }
  return map;
}

module.exports = {
  ROOT,
  CORPUS_ID,
  ROBUSTNESS_CORPUS_ID,
  SUITES,
  FORMAL_DIR,
  ROBUSTNESS_DIR,
  FORMAL_CHUNKS,
  ROBUSTNESS_CHUNKS,
  readJsonl,
  loadQuestions,
  loadChunkMap,
  loadDatasetVersion,
  buildRobustnessGoldMap,
};
