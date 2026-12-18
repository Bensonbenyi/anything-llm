#!/usr/bin/env node
"use strict";

/**
 * 阶段 04 judge 校准执行器。
 * 在正式 judge 校准集（20 题：Hidden 4 + T1–T9/D1–D8 分层，含 T7 五类）上运行新 judge，
 * 与人工/代理按同一 rubric 标注的金标比较：分类报 Cohen's κ，连续分报 Spearman / MAE。
 *
 * 用法：
 *   node evals/harness/calibrate.js \
 *     --records evals/artifacts/p4/calib-baseline/runs.jsonl \
 *     --gold evals/artifacts/p4/judge-calibration-gold.json \
 *     --out-dir evals/artifacts/p4-judge-calibration
 */

const fs = require("fs");
const path = require("path");
const { loadQuestions, loadChunkMap, loadDatasetVersion, ROOT } = require("./lib/dataset");
const { evaluateSemantic, JudgeClient, promptVersionInfo, SCORE_KEYS, semanticEvaluatorResults } = require("../evaluators/judge/semantic");

function parseArgs(argv) {
  const args = {
    records: path.join(ROOT, "evals/artifacts/p4/calib-baseline/runs.jsonl"),
    gold: path.join(ROOT, "evals/artifacts/p4/judge-calibration-gold.json"),
    outDir: path.join(ROOT, "evals/artifacts/p4-judge-calibration"),
    judgeModel: process.env.EVAL_JUDGE_MODEL || "glm-4-flash",
    concurrency: 4,
    referenceMode: false,
  };
  for (let i = 2; i < argv.length; i += 1) {
    const a = argv[i];
    const next = () => argv[++i];
    if (a === "--records") args.records = path.resolve(ROOT, next());
    else if (a === "--gold") args.gold = path.resolve(ROOT, next());
    else if (a === "--out-dir") args.outDir = path.resolve(ROOT, next());
    else if (a === "--judge-model") args.judgeModel = next();
    else if (a === "--concurrency") args.concurrency = Number(next());
    else if (a === "--reference-mode") args.referenceMode = true;
    else if (a === "--help" || a === "-h") {
      console.log("用法见文件头注释");
      process.exit(0);
    } else throw new Error(`未知参数: ${a}`);
  }
  return args;
}

function readJsonl(file) {
  return fs.readFileSync(file, "utf8").split(/\r?\n/).filter((l) => l.trim()).map((l) => JSON.parse(l));
}

function cohenKappa(gold, pred) {
  const n = gold.length;
  if (n === 0) return { kappa: null, accuracy: null, n: 0 };
  const labels = [...new Set([...gold, ...pred])];
  let agree = 0;
  for (let i = 0; i < n; i += 1) if (gold[i] === pred[i]) agree += 1;
  const po = agree / n;
  const gc = {};
  const pc = {};
  for (const l of labels) {
    gc[l] = gold.filter((x) => x === l).length / n;
    pc[l] = pred.filter((x) => x === l).length / n;
  }
  const pe = labels.reduce((sum, l) => sum + gc[l] * pc[l], 0);
  let kappa;
  if (pe >= 1) kappa = po === 1 ? 1 : 0;
  else kappa = (po - pe) / (1 - pe);
  return { kappa: Number(kappa.toFixed(4)), accuracy: Number(po.toFixed(4)), n };
}

function ranks(values) {
  const indexed = values.map((v, i) => [v, i]).sort((a, b) => a[0] - b[0]);
  const out = new Array(values.length);
  let i = 0;
  while (i < indexed.length) {
    let j = i;
    while (j + 1 < indexed.length && indexed[j + 1][0] === indexed[i][0]) j += 1;
    const avg = (i + j) / 2 + 1;
    for (let k = i; k <= j; k += 1) out[indexed[k][1]] = avg;
    i = j + 1;
  }
  return out;
}

function spearman(x, y) {
  const pairs = [];
  for (let i = 0; i < x.length; i += 1) {
    if (typeof x[i] === "number" && typeof y[i] === "number" && Number.isFinite(x[i]) && Number.isFinite(y[i])) {
      pairs.push([x[i], y[i]]);
    }
  }
  if (pairs.length < 3) return None7(pairs.length);
  const rx = ranks(pairs.map((p) => p[0]));
  const ry = ranks(pairs.map((p) => p[1]));
  const mx = rx.reduce((a, b) => a + b, 0) / rx.length;
  const my = ry.reduce((a, b) => a + b, 0) / ry.length;
  let num = 0;
  let dx = 0;
  let dy = 0;
  for (let i = 0; i < rx.length; i += 1) {
    num += (rx[i] - mx) * (ry[i] - my);
    dx += (rx[i] - mx) ** 2;
    dy += (ry[i] - my) ** 2;
  }
  if (dx === 0 || dy === 0) return { spearman: null, n: pairs.length, note: "并列值导致方差为0，Spearman 无法计算" };
  return { spearman: Number((num / Math.sqrt(dx * dy)).toFixed(4)), n: pairs.length };
}
function None7(n) {
  return { spearman: null, n, note: "样本量不足3" };
}

function meanAbsDiff(x, y) {
  const pairs = [];
  for (let i = 0; i < x.length; i += 1) {
    if (typeof x[i] === "number" && typeof y[i] === "number") pairs.push(Math.abs(x[i] - y[i]));
  }
  if (pairs.length === 0) return null;
  return Number((pairs.reduce((a, b) => a + b, 0) / pairs.length).toFixed(4));
}

function pickEvidence(question, chunkMap) {
  return (question.gold_chunk_ids || [])
    .map((id) => chunkMap.get(id))
    .filter(Boolean)
    .map((c) => ({ chunk_id: c.chunk_id, doc_title: c.doc_title, doc_version: null, chunk_text: c.chunk_text }));
}

function pickContext(record, chunkMap) {
  const ids = record.context_chunk_ids || record.retrieved_chunk_ids || [];
  return ids
    .map((id) => chunkMap.get(id))
    .filter(Boolean)
    .map((c) => ({ chunk_id: c.chunk_id, doc_title: c.doc_title, doc_version: null, chunk_text: c.chunk_text }));
}

async function main() {
  const args = parseArgs(process.argv);
  fs.mkdirSync(args.outDir, { recursive: true });
  fs.mkdirSync(path.join(args.outDir, "judge"), { recursive: true });
  const { spec, questions: allQuestions } = loadQuestions("formal-v3-formal-200");
  const qById = new Map(allQuestions.map((q) => [q.id, q]));
  const chunkMap = loadChunkMap(spec);
  const records = readJsonl(args.records);
  let goldMap;
  if (args.referenceMode) {
    const calPath = path.join(ROOT, "evals/datasets/corpus-full-v2-0dea63bde9bc/qset-v3-formal/judge-calibration-set.jsonl");
    const cal = readJsonl(calPath);
    goldMap = {};
    for (const c of cal) {
      const g = c.reference_answer_control.gold_answer_judgment;
      const scores = {
        faithfulness: (g.scores.answer_evidence_consistency?.score ?? 5) / 5,
        answer_relevance: (g.scores.citation_source_support?.score ?? 5) / 5,
        correctness: (g.scores.key_points_coverage?.score ?? 5) / 5,
        key_fact_coverage: (g.scores.key_points_coverage?.score ?? 5) / 5,
        citation_precision: (g.scores.citation_explicit_accuracy?.score ?? 5) / 5,
        citation_recall: (g.scores.citation_explicit_accuracy?.score ?? 5) / 5,
        context_precision: null,
        context_recall: null,
      };
      goldMap[c.question_id] = {
        verdict: g.verdict,
        scores,
        key_fact_results: (g.key_point_results || []).map((x) => ({ fact_id: x.fact_id, status: x.status })),
        note: "reference_answer_control (stage 03 proxy gold)",
      };
    }
  } else {
    goldMap = JSON.parse(fs.readFileSync(args.gold, "utf8"));
    if (goldMap.gold) goldMap = goldMap.gold;
  }

  const client = new JudgeClient({ model: args.judgeModel, cacheDir: path.join(args.outDir, "judge-cache") });
  const pending = records.filter((r) => r.status === "ok" && goldMap[r.question_id]);
  console.log(`[calibrate] model=${client.model} records=${pending.length} gold=${Object.keys(goldMap).length}`);
  let cursor = 0;
  let done = 0;
  const outputs = new Map();
  async function worker() {
    while (true) {
      const idx = cursor;
      cursor += 1;
      if (idx >= pending.length) break;
      const rec = pending[idx];
      const q = qById.get(rec.question_id);
      if (!q) {
        console.warn(`[calibrate] 缺少题目 ${rec.question_id}`);
        continue;
      }
      const isReference = args.referenceMode;
      const result = await evaluateSemantic({
        question: q,
        goldEvidence: pickEvidence(q, chunkMap),
        retrievedContext: isReference ? pickEvidence(q, chunkMap) : pickContext(rec, chunkMap),
        answer: isReference ? q.expected_answer : rec.answer || "",
        citations: isReference ? q.gold_chunk_ids || [] : (rec.citations || []).map((c) => c.chunk_id).filter(Boolean),
        citationsOrigin: isReference ? "explicit_model" : ((rec.citations || []).length ? "auto_retrieval_sources" : "none"),
        client,
        cacheEnabled: true,
      });
      fs.writeFileSync(
        path.join(args.outDir, "judge", `${rec.question_id}.json`),
        JSON.stringify({ question_id: rec.question_id, ...result }, null, 2)
      );
      outputs.set(rec.question_id, result);
      done += 1;
      console.log(`[calibrate] ${done}/${pending.length} ${rec.question_id} verdict=${result.judge_verdict} scores=${JSON.stringify(result.scores)}`);
    }
  }
  await Promise.all(Array.from({ length: Math.max(1, args.concurrency) }, () => worker()));

  const ids = [...outputs.keys()];
  const goldVerdicts = ids.map((id) => goldMap[id].verdict);
  const predVerdicts = ids.map((id) => outputs.get(id).judge_verdict);
  const goldPass = goldVerdicts.map((v) => (v === "pass" ? "pass" : "not_pass"));
  const predPass = predVerdicts.map((v) => (v === "pass" ? "pass" : "not_pass"));

  const goldFacts = [];
  const predFacts = [];
  const goldFactsBin = [];
  const predFactsBin = [];
  const factDisagreements = [];
  let factTotal = 0;
  for (const id of ids) {
    const g = goldMap[id].key_fact_results || [];
    const p = outputs.get(id).detail.key_fact_results || [];
    const pMap = new Map(p.map((x) => [x.fact_id, x.status]));
    for (const gf of g) {
      const ps = pMap.get(gf.fact_id) || "missing";
      factTotal += 1;
      goldFacts.push(gf.status);
      predFacts.push(ps);
      goldFactsBin.push(gf.status === "covered" ? "covered" : "not_covered");
      predFactsBin.push(ps === "covered" ? "covered" : "not_covered");
      if (gf.status !== ps) factDisagreements.push({ question_id: id, fact_id: gf.fact_id, gold: gf.status, judge: ps });
    }
  }

  const scoreMetrics = {};
  for (const key of SCORE_KEYS) {
    const gv = ids.map((id) => goldMap[id].scores?.[key]);
    const pv = ids.map((id) => outputs.get(id).scores?.[key]);
    const sp = spearman(gv, pv);
    scoreMetrics[key] = {
      n: sp.n,
      spearman: sp.spearman,
      note: sp.note || null,
      mean_abs_diff: meanAbsDiff(gv, pv),
      gold_mean: gv.filter((x) => typeof x === "number").length ? Number((gv.filter((x) => typeof x === "number").reduce((a, b) => a + b, 0) / gv.filter((x) => typeof x === "number").length).toFixed(4)) : null,
      judge_mean: pv.filter((x) => typeof x === "number").length ? Number((pv.filter((x) => typeof x === "number").reduce((a, b) => a + b, 0) / pv.filter((x) => typeof x === "number").length).toFixed(4)) : null,
    };
  }
  // 总体连续分：所有有金标数值的维度拼接相关性（去中心化比较）
  const overallGold = [];
  const overallPred = [];
  for (const id of ids) {
    const gvals = [];
    const pvals = [];
    for (const key of SCORE_KEYS) {
      const gv = goldMap[id].scores?.[key];
      const pv = outputs.get(id).scores?.[key];
      if (typeof gv === "number" && typeof pv === "number") {
        gvals.push(gv);
        pvals.push(pv);
      }
    }
    if (gvals.length) {
      overallGold.push(gvals.reduce((a, b) => a + b, 0) / gvals.length);
      overallPred.push(pvals.reduce((a, b) => a + b, 0) / pvals.length);
    }
  }
  const verdictKappa = cohenKappa(goldVerdicts, predVerdicts);
  const passKappa = cohenKappa(goldPass, predPass);
  const factKappa3 = cohenKappa(goldFacts, predFacts);
  const factKappaBin = cohenKappa(goldFactsBin, predFactsBin);
  const overallSpearman = spearman(overallGold, overallPred);
  const spearmanValues = Object.values(scoreMetrics).map((m) => m.spearman).filter((x) => typeof x === "number");
  const avgSpearman = spearmanValues.length ? Number((spearmanValues.reduce((a, b) => a + b, 0) / spearmanValues.length).toFixed(4)) : null;
  const targetMet = {
    verdict_kappa_gte_0_7: verdictKappa.kappa != null ? verdictKappa.kappa >= 0.7 : null,
    pass_kappa_gte_0_7: passKappa.kappa != null ? passKappa.kappa >= 0.7 : null,
    fact_kappa_gte_0_7: factKappaBin.kappa != null ? factKappaBin.kappa >= 0.7 : null,
    overall_spearman_gte_0_7: overallSpearman.spearman != null ? overallSpearman.spearman >= 0.7 : null,
    mean_dimension_spearman_gte_0_7: avgSpearman != null ? avgSpearman >= 0.7 : null,
  };
  const anyTargetMet = Object.values(targetMet).some((v) => v === true);
  const report = {
    calibrated_at: new Date().toISOString(),
    mode: args.referenceMode ? "reference_answer_control" : "baseline_model_answers",
    judge_version: { ...promptVersionInfo(), model: client.model },
    calibration_set_size: ids.length,
    calibration_question_ids: ids,
    gold_path: args.gold ? path.relative(ROOT, args.gold) : null,
    records_path: path.relative(ROOT, args.records),
    verdict: {
      gold_distribution: countBy(goldVerdicts),
      judge_distribution: countBy(predVerdicts),
      agreement: verdictKappa,
      pass_vs_not_pass: passKappa,
      disagreements: ids
        .map((id, i) => ({ question_id: id, gold: goldVerdicts[i], judge: predVerdicts[i] }))
        .filter((x) => x.gold !== x.judge),
    },
    key_facts: {
      total: factTotal,
      agreement_rate: factTotal ? Number(((factTotal - factDisagreements.length) / factTotal).toFixed(4)) : null,
      kappa_3class: factKappa3,
      kappa_covered_vs_not: factKappaBin,
      disagreements: factDisagreements,
    },
    scores: scoreMetrics,
    overall_continuous: {
      ...overallSpearman,
      mean_abs_diff: meanAbsDiff(overallGold, overallPred),
      mean_dimension_spearman: avgSpearman,
    },
    targets: { ...targetMet, any_target_met: anyTargetMet },
    notes: [
      "分类判定目标 κ ≥ 0.7；连续分目标 Spearman ≥ 0.7。",
      args.referenceMode
        ? "本模式使用 stage 03 reference_answer_control 金标（expected_answer + gold stack 正向对照）。"
        : "本模式使用 baseline 真实模型回答；金标由 assistant 按同一 rubric 代理审核（proxy-review），不冒充人类双人标注。",
    ],
  };
  const outPath = path.join(args.outDir, "calibration-report.json");
  fs.writeFileSync(outPath, JSON.stringify(report, null, 2) + "\n");
  console.log(JSON.stringify({
    out: path.relative(ROOT, outPath),
    size: ids.length,
    verdict_kappa: verdictKappa.kappa,
    pass_kappa: passKappa.kappa,
    fact_kappa: factKappaBin.kappa,
    overall_spearman: overallSpearman.spearman,
    mean_dimension_spearman: avgSpearman,
    targets: report.targets,
  }, null, 2));
}

function countBy(arr) {
  const out = {};
  for (const x of arr) out[x] = (out[x] || 0) + 1;
  return out;
}

main().catch((err) => {
  console.error(err && err.stack ? err.stack : err);
  process.exit(1);
});
