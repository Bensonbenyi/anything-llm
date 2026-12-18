#!/usr/bin/env node
"use strict";

/**
 * 基线可复现性对比：
 * - 确定性指标（检索/上下文命中/token/时延结构）应完全一致（本脚本比较 retrieval_metrics + context_hit + refusal）；
 * - judge 语义分数比较 mean_abs_diff / 容差（默认 0.15）/ 一致率。
 *
 * 用法：
 *   node evals/harness/compare-repro.js \
 *     --a evals/artifacts/p4/p4-baseline-200/runs.jsonl \
 *     --b evals/artifacts/p4/repro-smoke/runs.jsonl \
 *     --out evals/artifacts/p4/reproducibility.json
 */

const fs = require("fs");
const path = require("path");
const ROOT = path.resolve(__dirname, "../..");

function parseArgs(argv) {
  const args = {
    a: null,
    b: null,
    out: null,
    tolerance: 0.15,
    ids: null,
  };
  for (let i = 2; i < argv.length; i += 1) {
    const key = argv[i];
    if (key === "--a") args.a = path.resolve(ROOT, argv[++i]);
    else if (key === "--b") args.b = path.resolve(ROOT, argv[++i]);
    else if (key === "--out") args.out = path.resolve(ROOT, argv[++i]);
    else if (key === "--tolerance") args.tolerance = Number(argv[++i]);
    else if (key === "--ids") args.ids = new Set(argv[++i].split(",").map((s) => s.trim()));
    else throw new Error(`未知参数 ${key}`);
  }
  if (!args.a || !args.b) throw new Error("需要 --a 与 --b");
  return args;
}

function readJsonl(file) {
  const map = new Map();
  for (const l of fs.readFileSync(file, "utf8").split(/\r?\n/)) {
    if (!l.trim()) continue;
    const r = JSON.parse(l);
    map.set(r.question_id, r);
  }
  return map;
}

function approxEqual(a, b, eps = 1e-9) {
  if (a == null && b == null) return true;
  if (typeof a !== "number" || typeof b !== "number") return String(a) === String(b);
  return Math.abs(a - b) <= eps;
}

const DETERMINISTIC_FIELDS = [
  "hit_at_k", "recall_at_k", "precision_at_k", "mrr", "ndcg_at_k", "map_at_k",
  "candidate_recall_at_limit", "empty_recall",
];

function main() {
  const args = parseArgs(process.argv);
  const a = readJsonl(args.a);
  const b = readJsonl(args.b);
  const ids = [...a.keys()].filter((id) => b.has(id) && (!args.ids || args.ids.has(id)));
  const detRows = [];
  const refusalOutcomeDiff = [];
  const judgeDiffs = [];
  const judgeByDim = {};
  let detMismatch = 0;
  let retrievalMismatchIds = [];
  for (const id of ids) {
    const ra = a.get(id);
    const rb = b.get(id);
    if (ra.status !== rb.status) {
      detMismatch += 1;
      retrievalMismatchIds.push({ question_id: id, field: "status", a: ra.status, b: rb.status });
      continue;
    }
    if (ra.status !== "ok") continue;
    const mismatches = [];
    for (const f of DETERMINISTIC_FIELDS) {
      const va = ra.retrieval_metrics?.[f];
      const vb = rb.retrieval_metrics?.[f];
      if (!approxEqual(va, vb)) mismatches.push({ field: `retrieval.${f}`, a: va, b: vb });
    }
    if (!approxEqual(ra.context_hit?.hit, rb.context_hit?.hit)) {
      mismatches.push({ field: "context_hit", a: ra.context_hit?.hit, b: rb.context_hit?.hit });
    }
    if ((ra.refusal?.outcome || null) !== (rb.refusal?.outcome || null)) {
      // refusal 规则判定依赖生成回答（temperature=1 非确定性），单独统计，不混入检索确定性指标
      refusalOutcomeDiff.push({ question_id: id, a: ra.refusal?.outcome, b: rb.refusal?.outcome });
    }
    const sameRetrieved = JSON.stringify(ra.retrieved_chunk_ids || []) === JSON.stringify(rb.retrieved_chunk_ids || []);
    if (!sameRetrieved) mismatches.push({ field: "retrieved_chunk_ids", a: (ra.retrieved_chunk_ids || []).length, b: (rb.retrieved_chunk_ids || []).length });
    detRows.push({ question_id: id, deterministic_consistent: mismatches.length === 0, mismatches });
    if (mismatches.length > 0) {
      detMismatch += 1;
      retrievalMismatchIds.push({ question_id: id, mismatches });
    }
    if (ra.semantic?.scores && rb.semantic?.scores) {
      for (const dim of Object.keys(ra.semantic.scores)) {
        const va = ra.semantic.scores[dim];
        const vb = rb.semantic.scores[dim];
        if (typeof va === "number" && typeof vb === "number") {
          const diff = Math.abs(va - vb);
          judgeDiffs.push({ question_id: id, dimension: dim, a: va, b: vb, abs_diff: diff });
          if (!judgeByDim[dim]) judgeByDim[dim] = [];
          judgeByDim[dim].push(diff);
        }
      }
    }
  }
  const summaryByDim = {};
  for (const [dim, diffs] of Object.entries(judgeByDim)) {
    const mean = diffs.reduce((x, y) => x + y, 0) / diffs.length;
    const max = Math.max(...diffs);
    const within = diffs.filter((d) => d <= args.tolerance).length / diffs.length;
    summaryByDim[dim] = { n: diffs.length, mean_abs_diff: Number(mean.toFixed(4)), max_abs_diff: Number(max.toFixed(4)), within_tolerance_rate: Number(within.toFixed(4)) };
  }
  const allJudgeDiffs = judgeDiffs.map((d) => d.abs_diff);
  const meanJudgeDiff = allJudgeDiffs.length ? allJudgeDiffs.reduce((x, y) => x + y, 0) / allJudgeDiffs.length : null;
  const verdictAgreement = ids
    .filter((id) => a.get(id).semantic?.judge_verdict && b.get(id).semantic?.judge_verdict)
    .map((id) => a.get(id).semantic.judge_verdict === b.get(id).semantic.judge_verdict);
  const report = {
    compared_at: new Date().toISOString(),
    a: path.relative(ROOT, args.a),
    b: path.relative(ROOT, args.b),
    matched_question_ids: ids.length,
    deterministic: {
      compared: detRows.length,
      consistent: detMismatch === 0,
      mismatch_count: detMismatch,
      mismatches: retrievalMismatchIds,
    },
    model_output_dependent: {
      refusal_outcome_compared: detRows.length,
      refusal_outcome_diff_count: refusalOutcomeDiff.length,
      refusal_outcome_diffs: refusalOutcomeDiff,
      note: "refusal 规则由生成回答触发；生成温度=1 时同题回答措辞/是否拒答可出现随机差异，不属于检索确定性指标。",
    },
    judge: {
      tolerance: args.tolerance,
      compared_score_pairs: judgeDiffs.length,
      mean_abs_diff: meanJudgeDiff == null ? null : Number(meanJudgeDiff.toFixed(4)),
      by_dimension: summaryByDim,
      verdict_agreement_rate: verdictAgreement.length ? Number((verdictAgreement.filter(Boolean).length / verdictAgreement.length).toFixed(4)) : null,
      verdict_compared: verdictAgreement.length,
    },
    pass: detMismatch === 0,
  };
  const text = JSON.stringify(report, null, 2) + "\n";
  if (args.out) {
    fs.mkdirSync(path.dirname(args.out), { recursive: true });
    fs.writeFileSync(args.out, text);
  }
  console.log(text);
  process.exit(report.pass ? 0 : 1);
}

main();
