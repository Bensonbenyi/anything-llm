#!/usr/bin/env node
"use strict";

/**
 * 修复/重算鲁棒性套件确定性指标：
 * robustness workspace 的 base chunk vectorId 与 formal chunks.jsonl 不同，
 * 按 (corpus_doc_id, chunk_index) 把 gold_chunk_ids 映射到 robustness chunk_id，
 * 重算 retrieval/context_hit/backfill/citation 指标；并清空 judge 结果以便 --resume 重评。
 *
 * 用法：
 *   node evals/harness/recalc-robustness.js \
 *     --out-dir evals/artifacts/p4/p4-baseline-robustness
 */

const fs = require("fs");
const path = require("path");
const E = require("../evaluators");
const {
  ROOT,
  loadQuestions,
  loadChunkMap,
  buildRobustnessGoldMap,
  readJsonl,
} = require("./lib/dataset");

function parseArgs(argv) {
  const args = {
    outDir: path.join(ROOT, "evals/artifacts/p4/p4-baseline-robustness"),
    clearJudge: true,
  };
  for (let i = 2; i < argv.length; i += 1) {
    if (argv[i] === "--out-dir") args.outDir = path.resolve(ROOT, argv[++i]);
    else if (argv[i] === "--keep-judge") args.clearJudge = false;
    else throw new Error(`未知参数 ${argv[i]}`);
  }
  return args;
}

function main() {
  const args = parseArgs(process.argv);
  const { spec, questions } = loadQuestions("formal-v3-robustness");
  const qById = new Map(questions.map((q) => [q.id, q]));
  const chunkMap = loadChunkMap(spec);
  const goldMap = buildRobustnessGoldMap(spec);
  const runsPath = path.join(args.outDir, "runs.jsonl");
  const preflightPath = path.join(args.outDir, "preflight-report.json");
  const preflight = fs.existsSync(preflightPath) ? JSON.parse(fs.readFileSync(preflightPath, "utf8")) : {};
  const topN = Number(preflight.workspace?.config?.topN || 4);
  const records = readJsonl(runsPath);
  let updated = 0;
  let mappedGold = 0;
  let originalGold = 0;
  for (const rec of records) {
    const q = qById.get(rec.question_id);
    if (!q || rec.status !== "ok") continue;
    const original = q.gold_chunk_ids || [];
    originalGold += original.length;
    const resolved = [...new Set(original.map((id) => goldMap.get(id)).filter(Boolean))];
    mappedGold += resolved.length;
    const selectedIds = rec.retrieved_chunk_ids || [];
    const candidateIds = rec.candidate_chunk_ids || [];
    const contextChunkIds = rec.context_chunk_ids || selectedIds;
    const goldForMetrics = resolved;
    rec.gold_chunk_ids_original = original;
    rec.gold_chunk_ids = resolved;
    rec.retrieval_metrics = E.retrievalMetrics({
      selectedIds,
      candidateIds: candidateIds.length ? candidateIds : null,
      goldIds: goldForMetrics,
      k: topN,
      candidateK: candidateIds.length || null,
    });
    rec.context_hit = E.contextHitDetail({ finalChunkIds: contextChunkIds, goldChunkIds: goldForMetrics });
    rec.backfill_pollution = E.backfillPollution({ backfilled: rec.backfilled || [], goldChunkIds: goldForMetrics });
    rec.deterministic_citation = E.deterministicCitationMetrics({
      citedIds: (rec.citations || []).map((c) => c.chunk_id).filter(Boolean),
      contextIds: contextChunkIds,
      goldChunkIds: goldForMetrics,
    });
    if (args.clearJudge) {
      rec.judge_status = null;
      rec.judge_error = null;
      rec.semantic = null;
      rec.semantic_detail_file = undefined;
      rec.success = null;
      rec.success_score = null;
      rec.success_rule = undefined;
    }
    updated += 1;
  }
  const tmp = `${runsPath}.tmp`;
  fs.writeFileSync(tmp, records.map((r) => JSON.stringify(r)).join("\n") + "\n");
  fs.renameSync(tmp, runsPath);
  console.log(
    `[recalc-robustness] updated=${updated} gold_chunks original=${originalGold} mapped=${mappedGold} removed_or_absent=${originalGold - mappedGold} clear_judge=${args.clearJudge}`
  );
}

main();
