"use strict";

const {
  summarizeMetric,
  percentile,
  mean,
  successScore,
  SUCCESS_WEIGHTS,
} = require("../../evaluators/stats");
const { refusalAggregate } = require("../../evaluators/refusal");

function okRecords(records) {
  return records.filter((r) => r && r.status === "ok");
}

function metricValues(records, getter) {
  const vals = [];
  for (const r of records) {
    let v = getter(r);
    if (typeof v === "boolean") v = v ? 1 : 0;
    if (typeof v === "number" && Number.isFinite(v)) vals.push(v);
  }
  return vals;
}

const SCALAR_METRICS = {
  retrieval_hit_at_k: (r) => r.retrieval_metrics?.hit_at_k,
  retrieval_recall_at_k: (r) => r.retrieval_metrics?.recall_at_k,
  retrieval_precision_at_k: (r) => r.retrieval_metrics?.precision_at_k,
  retrieval_mrr: (r) => r.retrieval_metrics?.mrr,
  retrieval_ndcg_at_k: (r) => r.retrieval_metrics?.ndcg_at_k,
  retrieval_map_at_k: (r) => r.retrieval_metrics?.map_at_k,
  retrieval_candidate_recall_at_limit: (r) => r.retrieval_metrics?.candidate_recall_at_limit,
  retrieval_empty_recall_rate: (r) =>
    r.retrieval_metrics?.empty_recall == null ? null : r.retrieval_metrics.empty_recall ? 1 : 0,
  context_hit: (r) => r.context_hit?.hit,
  context_recall: (r) => r.semantic?.scores?.context_recall,
  context_precision: (r) => r.semantic?.scores?.context_precision,
  backfill_pollution_rate: (r) => (r.backfill_pollution?.backfilled_count > 0 ? r.backfill_pollution.pollution_rate : null),
  faithfulness: (r) => r.semantic?.scores?.faithfulness,
  answer_relevance: (r) => r.semantic?.scores?.answer_relevance,
  correctness: (r) => r.semantic?.scores?.correctness,
  key_fact_coverage: (r) => r.semantic?.scores?.key_fact_coverage,
  citation_precision: (r) => r.semantic?.scores?.citation_precision,
  citation_recall: (r) => r.semantic?.scores?.citation_recall,
  exact_match: (r) => r.answer_metrics?.exact_match,
  token_f1: (r) => r.answer_metrics?.token_f1,
  citation_in_context_rate: (r) => r.deterministic_citation?.citation_in_context_rate,
  citation_gold_precision: (r) => r.deterministic_citation?.citation_gold_precision,
  success_rate: (r) => (r.success == null ? null : r.success ? 1 : 0),
  success_score: (r) => r.success_score,
};

function summarizeMetrics(records, { bootstrap = true } = {}) {
  const out = {};
  for (const [name, getter] of Object.entries(SCALAR_METRICS)) {
    const vals = metricValues(records, getter);
    if (vals.length === 0) {
      out[name] = { n: 0, mean: null, ci95: [null, null], small_sample: vals.length > 0 && vals.length < 30, note: null };
    } else if (bootstrap) {
      out[name] = summarizeMetric(vals);
    } else {
      out[name] = { n: vals.length, mean: mean(vals), ci95: null, small_sample: vals.length < 30, note: vals.length < 30 ? "样本量不足30，仅供参考" : null };
    }
  }
  return out;
}

const LATENCY_PATHS = {
  e2e_ms: (r) => r.performance?.latency_ms?.e2e,
  root_span_ms: (r) => r.performance?.latency_ms?.root_span,
  embedding_query_ms: (r) => r.performance?.latency_ms?.embedding_query,
  vector_search_ms: (r) => r.performance?.latency_ms?.vector_search,
  rerank_ms: (r) => r.performance?.latency_ms?.rerank,
  similarity_search_ms: (r) => r.performance?.latency_ms?.similarity_search,
  backfill_ms: (r) => r.performance?.latency_ms?.backfill,
  assemble_ms: (r) => r.performance?.latency_ms?.assemble,
  llm_generate_ms: (r) => r.performance?.latency_ms?.llm_generate,
  ttft_ms: (r) => r.performance?.latency_ms?.ttft,
  wall_ttft_ms: (r) => r.performance?.latency_ms?.wall_ttft,
};

function summarizePerformance(records) {
  const out = { latencies: {}, tokens: {}, cost: {} };
  for (const [name, getter] of Object.entries(LATENCY_PATHS)) {
    const vals = metricValues(records, getter);
    out.latencies[name] = {
      n: vals.length,
      mean: mean(vals),
      p50: percentile(vals, 50),
      p95: percentile(vals, 95),
      p99: percentile(vals, 99),
    };
  }
  const prompt = metricValues(records, (r) => r.performance?.tokens?.prompt_tokens);
  const completion = metricValues(records, (r) => r.performance?.tokens?.completion_tokens);
  const total = metricValues(records, (r) => r.performance?.tokens?.total_tokens);
  out.tokens = {
    prompt_total: prompt.reduce((a, b) => a + b, 0),
    completion_total: completion.reduce((a, b) => a + b, 0),
    total_tokens: total.reduce((a, b) => a + b, 0),
    mean_prompt_tokens: mean(prompt),
    mean_completion_tokens: mean(completion),
    mean_total_tokens: mean(total),
  };
  const costs = metricValues(records, (r) => r.performance?.cost?.estimated_cost_per_query);
  out.cost = {
    pricing_configured: costs.length > 0,
    mean_cost_per_query: mean(costs),
    total_cost: costs.length > 0 ? costs.reduce((a, b) => a + b, 0) : null,
    note: costs.length > 0 ? null : "未配置 EVAL_PRICE_INPUT_PER_1M / EVAL_PRICE_OUTPUT_PER_1M；仅统计 token 成本口径",
  };
  return out;
}

function sliceReport(records, groupLabel, keyFn, keyMetricNames = null) {
  const groups = new Map();
  for (const r of records) {
    const key = keyFn(r) || "unknown";
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(r);
  }
  const out = {};
  for (const [key, list] of [...groups.entries()].sort(([a], [b]) => String(a).localeCompare(String(b)))) {
    const allMetrics = summarizeMetrics(list, { bootstrap: false });
    if (keyMetricNames) {
      const picked = {};
      for (const m of keyMetricNames) picked[m] = allMetrics[m];
      out[key] = { n: list.length, small_sample: list.length < 30, note: list.length < 30 ? "样本量不足30，仅供参考" : null, metrics: picked };
    } else {
      out[key] = { n: list.length, small_sample: list.length < 30, note: list.length < 30 ? "样本量不足30，仅供参考" : null, metrics: allMetrics };
    }
  }
  return { slice_by: groupLabel, groups: out };
}

function aggregateRecords(records, { suite = null } = {}) {
  const oks = okRecords(records);
  const errors = records.filter((r) => !r || r.status !== "ok");
  const judgeErrors = oks.filter((r) => r.judge_status && r.judge_status !== "ok");
  const metrics = summarizeMetrics(oks);
  const refusal = refusalAggregate(records);
  const performance = summarizePerformance(oks);
  const keyMetrics = [
    "success_rate", "correctness", "faithfulness", "answer_relevance",
    "key_fact_coverage", "context_recall", "context_precision",
    "retrieval_recall_at_k", "retrieval_ndcg_at_k", "citation_precision", "citation_recall",
  ];
  const slices = {
    by_task: sliceReport(oks, "primary_task", (r) => r.primary_task, keyMetrics),
    by_domain: sliceReport(oks, "domain", (r) => r.domain, keyMetrics),
    by_difficulty: sliceReport(oks, "difficulty", (r) => r.difficulty, keyMetrics),
    by_chat_mode: sliceReport(oks, "chat_mode", (r) => r.chat_mode, keyMetrics),
    by_format: sliceReport(oks, "format", (r) => r.format, ["success_rate", "correctness", "faithfulness", "retrieval_ndcg_at_k"]),
    by_task_difficulty_chat_mode: sliceReport(
      oks,
      "primary_task|difficulty|chat_mode",
      (r) => `${r.primary_task}|${r.difficulty}|${r.chat_mode}`,
      keyMetrics
    ),
  };
  if (oks.some((r) => r.scenario)) {
    slices.by_scenario = sliceReport(oks, "scenario", (r) => r.scenario, keyMetrics);
  }
  return {
    suite,
    total_questions: records.length,
    ok_count: oks.length,
    error_count: errors.length,
    error_rate: records.length ? errors.length / records.length : null,
    judge_error_count: judgeErrors.length,
    judge_error_rate: oks.length ? judgeErrors.length / oks.length : null,
    quality_denominator: oks.length,
    metrics,
    refusal,
    performance,
    slices,
    success_definition: SUCCESS_WEIGHTS,
    errors: errors.map((r) => ({
      question_id: r.question_id,
      status: r.status,
      error: r.error,
      attempts: (r.attempts || []).length,
      last_attempt_error: (r.attempts || []).slice(-1)[0]?.error || null,
    })),
  };
}

function classifyFailure(record) {
  const reasons = [];
  if (record.status !== "ok") {
    reasons.push(`error:${record.error || "unknown"}`);
    return reasons;
  }
  if (record.refusal?.outcome === "false_answer") reasons.push("refusal_false_answer");
  if (record.refusal?.outcome === "over_refusal") reasons.push("over_refusal");
  if (record.retrieval_metrics?.applicable && record.retrieval_metrics.hit_at_k === 0) reasons.push("retrieval_miss");
  if (record.semantic) {
    const s = record.semantic.scores || {};
    if (s.correctness != null && s.correctness < 0.75) reasons.push("correctness_low");
    if (s.faithfulness != null && s.faithfulness < 0.75) reasons.push("faithfulness_low");
    if (record.semantic.judge_verdict === "fail") reasons.push("judge_fail");
    if (record.success === false) reasons.push("success_false");
  } else if (record.judge_status && record.judge_status !== "ok") {
    reasons.push(`judge_${record.judge_status}`);
  }
  return [...new Set(reasons)];
}

function buildFailureSamples(records) {
  const out = [];
  for (const r of records) {
    const reasons = classifyFailure(r);
    if (reasons.length === 0) continue;
    out.push({
      question_id: r.question_id,
      primary_task: r.primary_task,
      domain: r.domain,
      difficulty: r.difficulty,
      chat_mode: r.chat_mode,
      scenario: r.scenario || null,
      failure_types: reasons,
      question: r.question,
      expected_answer: r.expected_answer,
      actual_answer: r.status === "ok" ? String(r.answer || "").slice(0, 800) : null,
      status: r.status,
      error: r.error || null,
      gold_chunk_ids: r.gold_chunk_ids,
      retrieved_chunk_ids: r.retrieved_chunk_ids || [],
      context_chunk_ids: r.context_chunk_ids || [],
      retrieval_metrics: r.retrieval_metrics || null,
      semantic_scores: r.semantic?.scores || null,
      semantic_verdict: r.semantic?.judge_verdict || null,
      refusal_outcome: r.refusal?.outcome || null,
      trace_id: r.trace_id || null,
    });
  }
  return out;
}

module.exports = {
  SCALAR_METRICS,
  summarizeMetrics,
  summarizePerformance,
  aggregateRecords,
  buildFailureSamples,
  classifyFailure,
};
