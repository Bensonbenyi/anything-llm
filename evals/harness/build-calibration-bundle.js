#!/usr/bin/env node
"use strict";

/**
 * 为 judge 校准生成可人工/代理审核的紧凑材料包：
 * 每题包含题干、标准答案、key_facts、gold 证据（截断）、baseline 回答、检索上下文摘要。
 *
 * 用法：
 *   node evals/harness/build-calibration-bundle.js \
 *     --records evals/artifacts/p4/calib-baseline/runs.jsonl \
 *     --out evals/artifacts/p4/calib-baseline/review-bundle.md \
 *     --json-out evals/artifacts/p4/calib-baseline/review-bundle.json
 */

const fs = require("fs");
const path = require("path");
const { loadQuestions, loadChunkMap, ROOT } = require("./lib/dataset");

function parseArgs(argv) {
  const args = {
    records: path.join(ROOT, "evals/artifacts/p4/calib-baseline/runs.jsonl"),
    out: path.join(ROOT, "evals/artifacts/p4/calib-baseline/review-bundle.md"),
    jsonOut: path.join(ROOT, "evals/artifacts/p4/calib-baseline/review-bundle.json"),
  };
  for (let i = 2; i < argv.length; i += 1) {
    const a = argv[i];
    if (a === "--records") args.records = path.resolve(ROOT, argv[++i]);
    else if (a === "--out") args.out = path.resolve(ROOT, argv[++i]);
    else if (a === "--json-out") args.jsonOut = path.resolve(ROOT, argv[++i]);
    else throw new Error(`未知参数 ${a}`);
  }
  return args;
}

function clip(s, n) {
  s = String(s || "").replace(/\s+/g, " ").trim();
  return s.length > n ? `${s.slice(0, n)}…` : s;
}

function main() {
  const args = parseArgs(process.argv);
  const { spec, questions } = loadQuestions("formal-v3-formal-200");
  const qById = new Map(questions.map((q) => [q.id, q]));
  const chunkMap = loadChunkMap(spec);
  const records = fs
    .readFileSync(args.records, "utf8")
    .split(/\r?\n/)
    .filter((l) => l.trim())
    .map((l) => JSON.parse(l));
  const bundle = [];
  for (const rec of records) {
    const q = qById.get(rec.question_id);
    if (!q) continue;
    const goldEvidence = (q.gold_chunk_ids || []).map((id) => chunkMap.get(id)).filter(Boolean).map((c) => ({
      chunk_id: c.chunk_id,
      text: clip(c.chunk_text, 900),
    }));
    const retrievedContext = (rec.context_chunk_ids || rec.retrieved_chunk_ids || [])
      .map((id) => chunkMap.get(id))
      .filter(Boolean)
      .map((c) => ({ chunk_id: c.chunk_id, text: clip(c.chunk_text, 500) }));
    bundle.push({
      question_id: rec.question_id,
      primary_task: q.primary_task,
      domain: q.domain,
      difficulty: q.difficulty,
      answerable: q.answerable,
      question: q.question,
      expected_answer: q.expected_answer,
      key_facts: (q.key_facts || []).map((f) => ({ fact_id: f.fact_id, required: f.required !== false, text: f.text })),
      gold_evidence: goldEvidence,
      retrieved_context: retrievedContext,
      answer: clip(rec.answer || "", 1800),
      status: rec.status,
      error: rec.error || null,
      refusal_outcome: rec.refusal?.outcome || null,
      retrieval_metrics: rec.retrieval_metrics,
    });
  }
  fs.mkdirSync(path.dirname(args.out), { recursive: true });
  fs.writeFileSync(args.jsonOut, JSON.stringify(bundle, null, 2) + "\n");
  const lines = [];
  for (const b of bundle) {
    lines.push(`## ${b.question_id} [${b.primary_task}/${b.domain}/${b.difficulty}] answerable=${b.answerable}`);
    lines.push(`- Q: ${b.question}`);
    lines.push(`- EXPECTED: ${b.expected_answer}`);
    lines.push(`- KEY_FACTS: ${b.key_facts.map((f) => `${f.fact_id}${f.required ? "*" : ""}: ${f.text}`).join(" || ")}`);
    lines.push(`- GOLD_EVIDENCE: ${b.gold_evidence.map((e) => `[${e.chunk_id.slice(0, 8)}] ${e.text}`).join(" || ") || "(空)"}`);
    lines.push(`- ANSWER: ${b.answer}`);
    lines.push(`- CONTEXT_CHUNKS: ${b.retrieved_context.map((e) => `[${e.chunk_id.slice(0, 8)}]`).join(", ")}`);
    lines.push(`- RETRIEVAL: hit=${b.retrieval_metrics?.hit_at_k} recall=${b.retrieval_metrics?.recall_at_k} refusal=${b.refusal_outcome}`);
    lines.push("");
  }
  fs.writeFileSync(args.out, lines.join("\n"));
  console.log(`bundle items=${bundle.length} -> ${args.out}`);
}

main();
