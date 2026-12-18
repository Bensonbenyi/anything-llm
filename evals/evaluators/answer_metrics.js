"use strict";

/**
 * 确定性答案/上下文评分器：
 * - EM/F1（规范化后词元匹配，中文按字 + 英文/数字按词）
 * - Context Hit（最终上下文是否包含 gold chunk）
 * - 回填污染率（backfill 引入的 chunk 中与 gold 无关的比例）
 * - 引用确定性命中（引用 chunk 是否落在最终上下文 / gold 中）
 */

const EVALUATOR_VERSION = "answer-metrics-v1";

function stripThink(text) {
  return String(text || "")
    .replace(/^\s*<think>[\s\S]*?<\/think>\s*/i, "")
    .replace(/<think>[\s\S]*?<\/think>/gi, "")
    .trim();
}

function normalizeText(text) {
  return stripThink(text)
    .toLowerCase()
    .normalize("NFKC")
    .replace(/[\s　]+/g, "")
    .replace(/[.,!?;:，。！？；：、"“”‘’（）()【】\[\]《》<>—\-_/\\|~`·…]/g, "")
    .trim();
}

function tokenize(text) {
  const norm = normalizeText(text);
  const tokens = norm.match(/[a-z0-9]+|[一-鿿]/g);
  return tokens || [];
}

function exactMatch(prediction, reference) {
  const p = normalizeText(prediction);
  const r = normalizeText(reference);
  if (!r) return 0;
  return p === r ? 1 : 0;
}

function f1Score(prediction, reference) {
  const p = tokenize(prediction);
  const r = tokenize(reference);
  if (p.length === 0 || r.length === 0) return 0;
  const counts = new Map();
  for (const t of r) counts.set(t, (counts.get(t) || 0) + 1);
  let overlap = 0;
  for (const t of p) {
    const c = counts.get(t) || 0;
    if (c > 0) {
      overlap += 1;
      counts.set(t, c - 1);
    }
  }
  if (overlap === 0) return 0;
  const precision = overlap / p.length;
  const recall = overlap / r.length;
  return (2 * precision * recall) / (precision + recall);
}

function contextHit({ finalChunkIds = [], goldChunkIds = [] } = {}) {
  const gold = new Set((goldChunkIds || []).filter((x) => typeof x === "string"));
  if (gold.size === 0) return null;
  const finalSet = new Set((finalChunkIds || []).filter((x) => typeof x === "string"));
  let hit = 0;
  for (const id of gold) if (finalSet.has(id)) hit += 1;
  return hit > 0 ? 1 : 0;
}

function contextHitDetail({ finalChunkIds = [], goldChunkIds = [] } = {}) {
  const gold = new Set((goldChunkIds || []).filter((x) => typeof x === "string"));
  if (gold.size === 0) {
    return { applicable: false, hit: null, hit_count: 0, gold_count: 0, recall: null };
  }
  const finalSet = new Set((finalChunkIds || []).filter((x) => typeof x === "string"));
  const hitCount = [...gold].filter((id) => finalSet.has(id)).length;
  return {
    applicable: true,
    hit: hitCount > 0 ? 1 : 0,
    hit_count: hitCount,
    gold_count: gold.size,
    recall: hitCount / gold.size,
  };
}

/**
 * 回填污染率 = (回填 chunk 数 - 相关回填 chunk 数) / 回填 chunk 数。
 * gold 为空的题不适用（返回 null）。
 */
function backfillPollution({ backfilled = [], goldChunkIds = [] } = {}) {
  const gold = new Set((goldChunkIds || []).filter((x) => typeof x === "string"));
  const backfilledIds = (backfilled || [])
    .map((b) => (typeof b === "string" ? b : b && (b.chunk_id || b.chunkId || b.id)))
    .filter((x) => typeof x === "string");
  if (gold.size === 0) {
    return { applicable: false, backfilled_count: backfilledIds.length, relevant_count: 0, pollution_rate: null };
  }
  if (backfilledIds.length === 0) {
    return { applicable: true, backfilled_count: 0, relevant_count: 0, pollution_rate: null };
  }
  const relevant = backfilledIds.filter((id) => gold.has(id)).length;
  return {
    applicable: true,
    backfilled_count: backfilledIds.length,
    relevant_count: relevant,
    pollution_rate: (backfilledIds.length - relevant) / backfilledIds.length,
  };
}

function deterministicCitationMetrics({ citedIds = [], contextIds = [], goldChunkIds = [] } = {}) {
  const cited = [...new Set((citedIds || []).filter((x) => typeof x === "string"))];
  const context = new Set((contextIds || []).filter((x) => typeof x === "string"));
  const gold = new Set((goldChunkIds || []).filter((x) => typeof x === "string"));
  if (cited.length === 0) {
    return {
      citation_exists_rate: null,
      citation_in_context_rate: null,
      citation_gold_precision: null,
      cited_count: 0,
    };
  }
  const inContext = cited.filter((id) => context.has(id)).length;
  const inGold = gold.size > 0 ? cited.filter((id) => gold.has(id)).length : null;
  return {
    citation_exists_rate: inContext / cited.length,
    citation_in_context_rate: inContext / cited.length,
    citation_gold_precision: inGold == null ? null : inGold / cited.length,
    cited_count: cited.length,
  };
}

function answerMetricsEvaluator({ input, output, expected, metadata } = {}) {
  const out = output || {};
  const exp = expected || {};
  const answer = stripThink(out.answer || "");
  const expectedAnswer = exp.expected_answer || "";
  const goldIds = exp.gold_chunk_ids || out.gold_chunk_ids || [];
  const finalIds = out.context_chunk_ids || out.final_chunk_ids || [];
  const backfill = backfillPollution({ backfilled: out.backfilled || [], goldChunkIds: goldIds });
  const ctx = contextHitDetail({ finalChunkIds: finalIds, goldChunkIds: goldIds });
  const results = [
    {
      name: "answer_exact_match",
      score: exp.expected_answer ? exactMatch(answer, expectedAnswer) : null,
      label: exp.expected_answer ? "computed" : "not_applicable",
      explanation: "规范化字符串完全匹配（辅助指标，不作为正确性主判据）",
    },
    {
      name: "answer_token_f1",
      score: exp.expected_answer ? f1Score(answer, expectedAnswer) : null,
      label: exp.expected_answer ? "computed" : "not_applicable",
      explanation: "规范化后词元级 F1（中文按字、英文数字按词）",
    },
    {
      name: "context_hit",
      score: ctx.hit,
      label: ctx.applicable ? (ctx.hit ? "hit" : "miss") : "not_applicable",
      explanation: ctx.applicable
        ? `最终上下文命中 gold chunk ${ctx.hit_count}/${ctx.gold_count}`
        : "无 gold chunk，不适用",
    },
  ];
  if (backfill.applicable && backfill.pollution_rate != null) {
    results.push({
      name: "backfill_pollution_rate",
      score: backfill.pollution_rate,
      label: backfill.pollution_rate > 0 ? "polluted" : "clean",
      explanation: `回填 ${backfill.backfilled_count} 条，其中与 gold 无关 ${backfill.backfilled_count - backfill.relevant_count} 条`,
    });
  }
  return results;
}

module.exports = {
  EVALUATOR_VERSION,
  stripThink,
  normalizeText,
  tokenize,
  exactMatch,
  f1Score,
  contextHit,
  contextHitDetail,
  backfillPollution,
  deterministicCitationMetrics,
  answerMetricsEvaluator,
};
