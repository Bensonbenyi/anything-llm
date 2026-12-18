#!/usr/bin/env node
"use strict";

/**
 * 阶段 04/05 配对对比：baseline vs 某个 variant（同题配对）。
 * 输出：均值、Δ、配对 bootstrap 95% CI、配对置换检验 p 值（success_rate 用 McNemar 精确检验），
 * 以及拒绝指标、按题型切片、成功状态变化样例。
 *
 * 用法：
 *   node evals/harness/compare-variants.js \
 *     --baseline evals/artifacts/p4/p4-baseline-200/runs.jsonl \
 *     --variant evals/artifacts/p4/p4-concise-prompt-dev40/runs.jsonl \
 *     --baseline-label baseline --variant-label concise-prompt \
 *     --out evals/artifacts/p4/p4-concise-prompt-dev40/comparison.json \
 *     --report evals/reports/concise-prompt-vs-baseline-dev40.md
 */

const fs = require("fs");
const path = require("path");
const ROOT = path.resolve(__dirname, "../..");
const { refusalAggregate } = require("../evaluators/refusal");

function parseArgs(argv) {
  const args = {
    baseline: path.join(ROOT, "evals/artifacts/p4/p4-baseline-200/runs.jsonl"),
    variant: null,
    baselineLabel: "baseline",
    variantLabel: "variant",
    out: null,
    report: null,
    ids: null,
    resamples: 5000,
    seed: 20261218,
  };
  for (let i = 2; i < argv.length; i += 1) {
    const a = argv[i];
    const next = () => argv[++i];
    if (a === "--baseline") args.baseline = path.resolve(ROOT, next());
    else if (a === "--variant") args.variant = path.resolve(ROOT, next());
    else if (a === "--baseline-label") args.baselineLabel = next();
    else if (a === "--variant-label") args.variantLabel = next();
    else if (a === "--out") args.out = path.resolve(ROOT, next());
    else if (a === "--report") args.report = path.resolve(ROOT, next());
    else if (a === "--ids") args.ids = new Set(next().split(",").map((s) => s.trim()).filter(Boolean));
    else if (a === "--resamples") args.resamples = Number(next());
    else if (a === "--seed") args.seed = Number(next());
    else if (a === "--help" || a === "-h") {
      console.log("用法见文件头注释");
      process.exit(0);
    } else throw new Error(`未知参数: ${a}`);
  }
  if (!args.variant) throw new Error("需要 --variant <runs.jsonl>");
  return args;
}

function readJsonl(file) {
  const out = new Map();
  for (const line of fs.readFileSync(file, "utf8").split(/\r?\n/)) {
    if (!line.trim()) continue;
    const rec = JSON.parse(line);
    out.set(rec.question_id, rec);
  }
  return out;
}

function mulberry32(seed) {
  let a = seed >>> 0;
  return function next() {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function mean(arr) {
  if (!arr.length) return null;
  return arr.reduce((a, b) => a + b, 0) / arr.length;
}

function bootstrapCI(diffs, resamples, seed) {
  if (!diffs.length) return [null, null];
  const rng = mulberry32(seed);
  const means = new Array(resamples);
  for (let r = 0; r < resamples; r += 1) {
    let s = 0;
    for (let i = 0; i < diffs.length; i += 1) s += diffs[Math.floor(rng() * diffs.length)];
    means[r] = s / diffs.length;
  }
  means.sort((a, b) => a - b);
  const lo = Math.floor(0.025 * resamples);
  const hi = Math.min(resamples - 1, Math.ceil(0.975 * resamples) - 1);
  return [Number(means[lo].toFixed(4)), Number(means[hi].toFixed(4))];
}

function permutationP(diffs, resamples, seed) {
  if (!diffs.length) return null;
  const n = diffs.length;
  const observed = Math.abs(mean(diffs));
  if (observed === 0) return 1;
  const rng = mulberry32(seed + 17);
  let exceed = 0;
  const iterations = Math.min(resamples, 10000);
  for (let r = 0; r < iterations; r += 1) {
    let s = 0;
    for (let i = 0; i < n; i += 1) s += rng() < 0.5 ? -diffs[i] : diffs[i];
    if (Math.abs(s / n) >= observed - 1e-12) exceed += 1;
  }
  return Number(((exceed + 1) / (iterations + 1)).toFixed(4));
}

function binomTwoSided(k, n) {
  // exact two-sided binomial test p=0.5
  if (n === 0) return 1;
  const logC = (nn, kk) => {
    let r = 0;
    for (let i = 1; i <= kk; i += 1) r += Math.log(nn - kk + i) - Math.log(i);
    return r;
  };
  const pmf = (i) => Math.exp(logC(n, i) - n * Math.log(2));
  const lower = Array.from({ length: k + 1 }, (_, i) => pmf(i)).reduce((a, b) => a + b, 0);
  const upper = Array.from({ length: n - k + 1 }, (_, i) => pmf(n - i)).reduce((a, b) => a + b, 0);
  return Math.min(1, 2 * Math.min(lower, upper));
}

function mcnemarExact(aVals, bVals) {
  let b = 0;
  let c = 0;
  for (let i = 0; i < aVals.length; i += 1) {
    if (aVals[i] === 1 && bVals[i] === 0) b += 1;
    if (aVals[i] === 0 && bVals[i] === 1) c += 1;
  }
  return { b, c, p: Number(binomTwoSided(Math.min(b, c), b + c).toFixed(4)) };
}

const CONTINUOUS_METRICS = {
  success_score: { layer: "L5", label: "success_score（加权）", get: (r) => r.success_score },
  success_rate: { layer: "L5", label: "success_rate（成功率）", binary: true, get: (r) => (r.success == null ? null : r.success ? 1 : 0) },
  correctness: { layer: "L3", label: "correctness（正确性）", get: (r) => r.semantic?.scores?.correctness },
  faithfulness: { layer: "L3", label: "faithfulness（忠实度）", get: (r) => r.semantic?.scores?.faithfulness },
  answer_relevance: { layer: "L3", label: "answer_relevance（相关性）", get: (r) => r.semantic?.scores?.answer_relevance },
  key_fact_coverage: { layer: "L3", label: "key_fact_coverage（关键事实覆盖）", get: (r) => r.semantic?.scores?.key_fact_coverage },
  citation_precision: { layer: "L3", label: "citation_precision（judge）", get: (r) => r.semantic?.scores?.citation_precision },
  citation_recall: { layer: "L3", label: "citation_recall（judge）", get: (r) => r.semantic?.scores?.citation_recall },
  context_precision: { layer: "L2", label: "context_precision（上下文精度）", get: (r) => r.semantic?.scores?.context_precision },
  context_recall: { layer: "L2", label: "context_recall（上下文召回）", get: (r) => r.semantic?.scores?.context_recall },
  retrieval_recall_at_k: { layer: "L1", label: "recall@4（检索召回）", get: (r) => r.retrieval_metrics?.recall_at_k },
  retrieval_ndcg_at_k: { layer: "L1", label: "ndcg@4（排序质量）", get: (r) => r.retrieval_metrics?.ndcg_at_k },
  token_f1: { layer: "L3", label: "token_f1（辅助）", get: (r) => r.answer_metrics?.token_f1 },
  answer_chars: { layer: "成本", label: "answer_chars（回答字数）", get: (r) => r.answer_chars },
  prompt_tokens: { layer: "成本", label: "prompt_tokens", get: (r) => r.performance?.tokens?.prompt_tokens },
  completion_tokens: { layer: "成本", label: "completion_tokens（含思考）", get: (r) => r.performance?.tokens?.completion_tokens },
  total_tokens: { layer: "成本", label: "total_tokens", get: (r) => r.performance?.tokens?.total_tokens },
  e2e_ms: { layer: "性能", label: "e2e_ms（端到端）", get: (r) => r.performance?.latency_ms?.e2e },
  llm_generate_ms: { layer: "性能", label: "llm_generate_ms（生成）", get: (r) => r.performance?.latency_ms?.llm_generate },
  wall_ttft_ms: { layer: "性能", label: "wall_ttft_ms（首字）", get: (r) => r.performance?.latency_ms?.wall_ttft },
};

function compareMetric(name, spec, aMap, bMap, ids, args) {
  const aVals = [];
  const bVals = [];
  const diffs = [];
  for (const id of ids) {
    const va = spec.get(aMap.get(id));
    const vb = spec.get(bMap.get(id));
    if (typeof va !== "number" || typeof vb !== "number" || !Number.isFinite(va) || !Number.isFinite(vb)) continue;
    aVals.push(va);
    bVals.push(vb);
    diffs.push(vb - va);
  }
  const n = diffs.length;
  const meanA = mean(aVals);
  const meanB = mean(bVals);
  const delta = n ? mean(diffs) : null;
  const ci95 = bootstrapCI(diffs, args.resamples, args.seed + name.length);
  let p;
  if (spec.binary) {
    p = n ? mcnemarExact(aVals, bVals).p : null;
  } else {
    p = n ? permutationP(diffs, args.resamples, args.seed + name.length) : null;
  }
  return {
    name,
    layer: spec.layer,
    label: spec.label || name,
    n,
    baseline_mean: meanA == null ? null : Number(meanA.toFixed(4)),
    variant_mean: meanB == null ? null : Number(meanB.toFixed(4)),
    delta: delta == null ? null : Number(delta.toFixed(4)),
    ci95_delta: ci95,
    p_value: p,
    significant: p != null ? p < 0.05 : null,
    note: n > 0 && n < 30 ? "样本量不足30，仅供参考" : null,
  };
}

function main() {
  const args = parseArgs(process.argv);
  const aMap = readJsonl(args.baseline);
  const bMap = readJsonl(args.variant);
  const matchedAll = [...aMap.keys()].filter((id) => bMap.has(id) && (!args.ids || args.ids.has(id))).sort();
  const ids = matchedAll.filter((id) => aMap.get(id).status === "ok" && bMap.get(id).status === "ok");
  const errorA = matchedAll.filter((id) => aMap.get(id).status !== "ok");
  const errorB = matchedAll.filter((id) => bMap.get(id).status !== "ok");
  const metrics = {};
  for (const [name, spec] of Object.entries(CONTINUOUS_METRICS)) {
    metrics[name] = compareMetric(name, spec, aMap, bMap, ids, args);
  }
  const aRecs = ids.map((id) => aMap.get(id));
  const bRecs = ids.map((id) => bMap.get(id));
  const refusalA = refusalAggregate(aRecs);
  const refusalB = refusalAggregate(bRecs);

  // 配对拒答指标（可配对部分：应拒答题 / 可回答题）
  function refusalPaired(getter) {
    const av = [];
    const bv = [];
    for (let i = 0; i < aRecs.length; i += 1) {
      const va = getter(aRecs[i]);
      const vb = getter(bRecs[i]);
      if (typeof va === "number" && typeof vb === "number") {
        av.push(va);
        bv.push(vb);
      }
    }
    const diffs = bv.map((v, i) => v - av[i]);
    return {
      n: diffs.length,
      baseline_mean: av.length ? Number(mean(av).toFixed(4)) : null,
      variant_mean: bv.length ? Number(mean(bv).toFixed(4)) : null,
      delta: diffs.length ? Number(mean(diffs).toFixed(4)) : null,
      ci95_delta: bootstrapCI(diffs, args.resamples, args.seed + 101),
      p_value: diffs.length ? permutationP(diffs, args.resamples, args.seed + 101) : null,
      significant: diffs.length ? permutationP(diffs, args.resamples, args.seed + 101) < 0.05 : null,
    };
  }
  const refusalPairedMetrics = {
    over_refusal_rate: refusalPaired((r) => {
      if (!r.refusal) return null;
      if (r.refusal.should_refuse) return null;
      if (!["over_refusal", "answered"].includes(r.refusal.outcome)) return null;
      return r.refusal.outcome === "over_refusal" ? 1 : 0;
    }),
    refusal_accuracy: refusalPaired((r) => {
      if (!r.refusal || !r.refusal.should_refuse) return null;
      return r.refusal.outcome === "correct_refusal" ? 1 : 0;
    }),
  };

  const byTask = {};
  for (const id of ids) {
    const ra = aMap.get(id);
    const rb = bMap.get(id);
    const task = ra.primary_task || "unknown";
    if (!byTask[task]) {
      byTask[task] = { n: 0, success_a: [], success_b: [], correctness_a: [], correctness_b: [], chars_a: [], chars_b: [], tokens_a: [], tokens_b: [] };
    }
    const g = byTask[task];
    g.n += 1;
    if (ra.success != null) g.success_a.push(ra.success ? 1 : 0);
    if (rb.success != null) g.success_b.push(rb.success ? 1 : 0);
    if (ra.semantic?.scores?.correctness != null) g.correctness_a.push(ra.semantic.scores.correctness);
    if (rb.semantic?.scores?.correctness != null) g.correctness_b.push(rb.semantic.scores.correctness);
    g.chars_a.push(ra.answer_chars || 0);
    g.chars_b.push(rb.answer_chars || 0);
    g.tokens_a.push(ra.performance?.tokens?.total_tokens || 0);
    g.tokens_b.push(rb.performance?.tokens?.total_tokens || 0);
  }
  const taskSlices = {};
  for (const [task, g] of Object.entries(byTask)) {
    taskSlices[task] = {
      n: g.n,
      success_rate_baseline: Number(mean(g.success_a).toFixed(4)),
      success_rate_variant: Number(mean(g.success_b).toFixed(4)),
      correctness_baseline: Number(mean(g.correctness_a).toFixed(4)),
      correctness_variant: Number(mean(g.correctness_b).toFixed(4)),
      mean_answer_chars_baseline: Number(mean(g.chars_a).toFixed(1)),
      mean_answer_chars_variant: Number(mean(g.chars_b).toFixed(1)),
      mean_total_tokens_baseline: Number(mean(g.tokens_a).toFixed(1)),
      mean_total_tokens_variant: Number(mean(g.tokens_b).toFixed(1)),
      note: g.n < 30 ? "样本量不足30，仅供参考" : null,
    };
  }

  const statusChanges = [];
  const perQuestion = [];
  for (const id of ids) {
    const ra = aMap.get(id);
    const rb = bMap.get(id);
    const changed = ra.success !== rb.success;
    if (changed) {
      statusChanges.push({
        question_id: id,
        primary_task: ra.primary_task,
        domain: ra.domain,
        baseline_success: ra.success,
        variant_success: rb.success,
        baseline_trace_id: ra.trace_id,
        variant_trace_id: rb.trace_id,
      });
    }
    perQuestion.push({
      question_id: id,
      primary_task: ra.primary_task,
      domain: ra.domain,
      difficulty: ra.difficulty,
      baseline_success: ra.success,
      variant_success: rb.success,
      baseline_correctness: ra.semantic?.scores?.correctness,
      variant_correctness: rb.semantic?.scores?.correctness,
      baseline_faithfulness: ra.semantic?.scores?.faithfulness,
      variant_faithfulness: rb.semantic?.scores?.faithfulness,
      baseline_answer_chars: ra.answer_chars,
      variant_answer_chars: rb.answer_chars,
      baseline_completion_tokens: ra.performance?.tokens?.completion_tokens,
      variant_completion_tokens: rb.performance?.tokens?.completion_tokens,
      baseline_trace_id: ra.trace_id,
      variant_trace_id: rb.trace_id,
    });
  }

  const result = {
    compared_at: new Date().toISOString(),
    baseline: { label: args.baselineLabel, file: path.relative(ROOT, args.baseline), total_records: aMap.size },
    variant: { label: args.variantLabel, file: path.relative(ROOT, args.variant), total_records: bMap.size },
    matched_questions: matchedAll.length,
    both_ok: ids.length,
    error_baseline: errorA,
    error_variant: errorB,
    metrics,
    refusal: {
      baseline: refusalA,
      variant: refusalB,
      paired: refusalPairedMetrics,
    },
    task_slices: taskSlices,
    status_changes: statusChanges,
    per_question: perQuestion,
  };

  if (args.out) {
    fs.mkdirSync(path.dirname(args.out), { recursive: true });
    fs.writeFileSync(args.out, JSON.stringify(result, null, 2) + "\n");
  }
  if (args.report) {
    fs.mkdirSync(path.dirname(args.report), { recursive: true });
    fs.writeFileSync(args.report, buildMarkdown(result, args));
  }
  const printKeys = ["success_rate", "correctness", "faithfulness", "key_fact_coverage", "answer_chars", "completion_tokens", "e2e_ms"];
  console.log(`matched=${ids.length}/${matchedAll.length} baseline=${args.baselineLabel} variant=${args.variantLabel}`);
  for (const k of printKeys) {
    const m = metrics[k];
    console.log(
      `${k}: ${m.baseline_mean} -> ${m.variant_mean} (Δ=${m.delta}, 95%CI=${JSON.stringify(m.ci95_delta)}, p=${m.p_value}, sig=${m.significant})`
    );
  }
  console.log(`refusal: baseline=${JSON.stringify(refusalA)} variant=${JSON.stringify(refusalB)}`);
  if (args.out) console.log(`JSON: ${path.relative(ROOT, args.out)}`);
  if (args.report) console.log(`Report: ${path.relative(ROOT, args.report)}`);
}

function fmt(v, digits = 4) {
  if (v == null) return "—";
  if (typeof v !== "number") return String(v);
  return Number(v.toFixed(digits)).toString();
}

function buildMarkdown(r, args) {
  const lines = [];
  lines.push(`# 配对对比报告：${r.variant.label} vs ${r.baseline.label}`);
  lines.push("");
  lines.push(`> 生成时间：${r.compared_at}`);
  lines.push(`> baseline：\`${r.baseline.file}\`（${r.baseline.total_records} 条记录）；variant：\`${r.variant.file}\`（${r.variant.total_records} 条记录）`);
  lines.push(`> 同题配对：${r.matched_questions} 题，其中双方均 ok：${r.both_ok} 题；error（baseline/variant）：${r.error_baseline.length}/${r.error_variant.length}`);
  lines.push("");
  lines.push("## 1. 结论摘要");
  lines.push("");
  const core = ["success_rate", "correctness", "key_fact_coverage", "faithfulness", "answer_chars", "completion_tokens", "e2e_ms"];
  for (const k of core) {
    const m = r.metrics[k];
    const dir = m.delta > 0 ? "上升" : m.delta < 0 ? "下降" : "持平";
    lines.push(
      `- **${m.label}**：${fmt(m.baseline_mean)} → ${fmt(m.variant_mean)}（${dir} ${fmt(Math.abs(m.delta || 0))}，95% CI [${fmt(m.ci95_delta[0])}, ${fmt(m.ci95_delta[1])}]，p=${fmt(m.p_value)}，${m.significant ? "统计显著" : "不显著"}）`
    );
  }
  lines.push("");
  lines.push("## 2. 效果指标（同题配对）");
  lines.push("");
  lines.push("| 层 | 指标 | n | baseline | variant | Δ | 95% CI(Δ) | p 值 | 显著 |");
  lines.push("|---|---|---:|---:|---:|---:|---|---:|---|");
  for (const m of Object.values(r.metrics)) {
    if (!["L1", "L2", "L3", "L5"].includes(m.layer)) continue;
    lines.push(
      `| ${m.layer} | ${m.label} | ${m.n} | ${fmt(m.baseline_mean)} | ${fmt(m.variant_mean)} | ${fmt(m.delta)} | [${fmt(m.ci95_delta[0])}, ${fmt(m.ci95_delta[1])}] | ${fmt(m.p_value)} | ${m.significant ? "是" : "否"}${m.note ? `（${m.note}）` : ""} |`
    );
  }
  lines.push("");
  lines.push("## 3. 成本与性能指标");
  lines.push("");
  lines.push("| 指标 | n | baseline | variant | Δ | 95% CI(Δ) | p 值 | 显著 |");
  lines.push("|---|---:|---:|---:|---:|---|---:|---|");
  for (const m of Object.values(r.metrics)) {
    if (!["成本", "性能"].includes(m.layer)) continue;
    lines.push(
      `| ${m.label} | ${m.n} | ${fmt(m.baseline_mean)} | ${fmt(m.variant_mean)} | ${fmt(m.delta)} | [${fmt(m.ci95_delta[0])}, ${fmt(m.ci95_delta[1])}] | ${fmt(m.p_value)} | ${m.significant ? "是" : "否"} |`
    );
  }
  lines.push("");
  lines.push("## 4. 拒答指标");
  lines.push("");
  lines.push("| 指标 | baseline | variant | 配对 Δ | 95% CI | p 值 |");
  lines.push("|---|---:|---:|---:|---|---:|");
  lines.push(`| 拒答正确率 | ${fmt(r.refusal.baseline.refusal_accuracy)} | ${fmt(r.refusal.variant.refusal_accuracy)} | ${fmt(r.refusal.paired.refusal_accuracy.delta)} | [${fmt(r.refusal.paired.refusal_accuracy.ci95_delta[0])}, ${fmt(r.refusal.paired.refusal_accuracy.ci95_delta[1])}] | ${fmt(r.refusal.paired.refusal_accuracy.p_value)} |`);
  lines.push(`| 误答率 | ${fmt(r.refusal.baseline.false_answer_rate)} | ${fmt(r.refusal.variant.false_answer_rate)} | —（见配对样本） | — | — |`);
  lines.push(`| 过度拒答率 | ${fmt(r.refusal.baseline.over_refusal_rate)} | ${fmt(r.refusal.variant.over_refusal_rate)} | ${fmt(r.refusal.paired.over_refusal_rate.delta)} | [${fmt(r.refusal.paired.over_refusal_rate.ci95_delta[0])}, ${fmt(r.refusal.paired.over_refusal_rate.ci95_delta[1])}] | ${fmt(r.refusal.paired.over_refusal_rate.p_value)} |`);
  lines.push("");
  lines.push("## 5. 按题型切片（仅供参考，小样本不宣称显著）");
  lines.push("");
  lines.push("| 题型 | n | 成功率 baseline→variant | correctness baseline→variant | 平均回答字数 | 平均 tokens | 备注 |");
  lines.push("|---|---:|---|---|---:|---:|---|");
  for (const [task, g] of Object.entries(r.task_slices)) {
    lines.push(
      `| ${task} | ${g.n} | ${fmt(g.success_rate_baseline)} → ${fmt(g.success_rate_variant)} | ${fmt(g.correctness_baseline)} → ${fmt(g.correctness_variant)} | ${g.mean_answer_chars_baseline} → ${g.mean_answer_chars_variant} | ${g.mean_total_tokens_baseline} → ${g.mean_total_tokens_variant} | ${g.note || ""} |`
    );
  }
  lines.push("");
  lines.push("## 6. 成功状态变化样例（逐题 trace 可追溯）");
  lines.push("");
  if (r.status_changes.length === 0) {
    lines.push("无单题成功状态翻转（all stable）。");
  } else {
    lines.push("| 题号 | 题型/领域 | baseline 成功 | variant 成功 | baseline trace | variant trace |");
    lines.push("|---|---|---|---|---|---|");
    for (const c of r.status_changes) {
      lines.push(`| ${c.question_id} | ${c.primary_task}/${c.domain} | ${c.baseline_success} | ${c.variant_success} | ${c.baseline_trace_id || "—"} | ${c.variant_trace_id || "—"} |`);
    }
  }
  lines.push("");
  lines.push("## 7. 说明");
  lines.push("");
  lines.push("- 配对差异 Δ = variant − baseline；连续指标用配对置换检验，success_rate 用 McNemar 精确检验；95% CI 为配对 bootstrap。");
  lines.push("- 本实验单变量：仅 System Prompt 追加简洁作答约束；检索配置（topN=4、similarityThreshold=0.25、vectorSearchMode=default）、题集、语料、模型、judge 版本均与冻结基线一致。");
  lines.push("- 小样本切片（n<30）只作趋势观察，不宣称统计显著。");
  lines.push("");
  return lines.join("\n");
}

main();
