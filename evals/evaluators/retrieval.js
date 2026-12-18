"use strict";

/**
 * L1 检索层确定性评分器（方案 6.2.1）。
 * 纯函数 + Phoenix evaluator 形态封装（输入 example + output，输出 name/score/label/explanation）。
 */

const EVALUATOR_VERSION = "retrieval-v1";

function toIdSet(ids) {
  if (ids instanceof Set) return ids;
  if (!Array.isArray(ids)) return new Set();
  return new Set(ids.filter((id) => typeof id === "string" && id.length > 0));
}

function toIdList(ids) {
  if (!Array.isArray(ids)) return [];
  return ids.filter((id) => typeof id === "string" && id.length > 0);
}

function normalizeK(k, fallback) {
  const n = Number(k);
  if (!Number.isFinite(n) || n <= 0) return fallback;
  return Math.floor(n);
}

function hitAtK(retrievedIds, goldIds, k) {
  const gold = toIdSet(goldIds);
  const kk = normalizeK(k, 4);
  if (gold.size === 0) return 0;
  return toIdList(retrievedIds)
    .slice(0, kk)
    .some((id) => gold.has(id))
    ? 1
    : 0;
}

function recallAtK(retrievedIds, goldIds, k) {
  const gold = toIdSet(goldIds);
  const kk = normalizeK(k, 4);
  if (gold.size === 0) return 0;
  const topK = toIdList(retrievedIds).slice(0, kk);
  const hit = new Set(topK.filter((id) => gold.has(id))).size;
  return hit / gold.size;
}

function precisionAtK(retrievedIds, goldIds, k) {
  const gold = toIdSet(goldIds);
  const kk = normalizeK(k, 4);
  if (gold.size === 0) return 0;
  const topK = toIdList(retrievedIds).slice(0, kk);
  if (topK.length === 0) return 0;
  const hit = new Set(topK.filter((id) => gold.has(id))).size;
  return hit / Math.min(kk, topK.length);
}

function mrr(retrievedIds, goldIds) {
  const gold = toIdSet(goldIds);
  if (gold.size === 0) return 0;
  const list = toIdList(retrievedIds);
  for (let i = 0; i < list.length; i += 1) {
    if (gold.has(list[i])) return 1 / (i + 1);
  }
  return 0;
}

function ndcgAtK(retrievedIds, goldIds, k) {
  const gold = toIdSet(goldIds);
  const kk = normalizeK(k, 4);
  if (gold.size === 0) return 0;
  const topK = toIdList(retrievedIds).slice(0, kk);
  let dcg = 0;
  for (let i = 0; i < topK.length; i += 1) {
    const rel = gold.has(topK[i]) ? 1 : 0;
    if (rel) dcg += rel / Math.log2(i + 2);
  }
  const idealHits = Math.min(gold.size, kk);
  let idcg = 0;
  for (let i = 0; i < idealHits; i += 1) idcg += 1 / Math.log2(i + 2);
  return idcg === 0 ? 0 : dcg / idcg;
}

function mapAtK(retrievedIds, goldIds, k) {
  const gold = toIdSet(goldIds);
  const kk = normalizeK(k, 4);
  if (gold.size === 0) return 0;
  const topK = toIdList(retrievedIds).slice(0, kk);
  let hits = 0;
  let sumPrecisions = 0;
  for (let i = 0; i < topK.length; i += 1) {
    if (gold.has(topK[i])) {
      hits += 1;
      sumPrecisions += hits / (i + 1);
    }
  }
  const denom = Math.min(gold.size, kk);
  return denom === 0 ? 0 : sumPrecisions / denom;
}

/**
 * 计算完整检索指标集。
 * selectedIds: retrieval.similarity_search.selected 的最终 topN（按排名）。
 * candidateIds: retrieval.vector_search.retrieval.candidates 截断前候选（按分数/顺序）。
 * goldIds: 题集 gold_chunk_ids（Set 或数组）。
 */
function retrievalMetrics({
  selectedIds = [],
  candidateIds = null,
  goldIds = [],
  k = 4,
  candidateK = null,
} = {}) {
  const list = toIdList(selectedIds);
  const goldList = [...toIdSet(goldIds)];
  const kk = normalizeK(k, 4);
  if (goldList.length === 0) {
    return {
      applicable: false,
      k: kk,
      gold_count: 0,
      selected_count: list.length,
      candidate_count: Array.isArray(candidateIds) ? toIdList(candidateIds).length : null,
      candidate_k: candidateK ?? null,
      hit_at_k: null,
      recall_at_k: null,
      precision_at_k: null,
      mrr: null,
      ndcg_at_k: null,
      map_at_k: null,
      candidate_recall_at_limit: null,
      empty_recall: null,
    };
  }
  const metrics = {
    applicable: true,
    k: kk,
    gold_count: goldList.length,
    selected_count: list.length,
    candidate_count: Array.isArray(candidateIds) ? toIdList(candidateIds).length : null,
    candidate_k: candidateK ?? null,
    hit_at_k: hitAtK(list, goldList, kk),
    recall_at_k: recallAtK(list, goldList, kk),
    precision_at_k: precisionAtK(list, goldList, kk),
    mrr: mrr(list, goldList),
    ndcg_at_k: ndcgAtK(list, goldList, kk),
    map_at_k: mapAtK(list, goldList, kk),
    candidate_recall_at_limit: null,
    empty_recall: hitAtK(list, goldList, kk) === 0,
  };
  if (Array.isArray(candidateIds) && candidateIds.length > 0) {
    const ck = normalizeK(candidateK, candidateIds.length);
    metrics.candidate_k = ck;
    metrics.candidate_recall_at_limit = recallAtK(candidateIds, goldList, ck);
  }
  return metrics;
}

function labelForScore(score, thresholds = { good: 0.7, ok: 0.4 }) {
  if (score == null) return "not_applicable";
  if (score >= thresholds.good) return "good";
  if (score >= thresholds.ok) return "partial";
  return "poor";
}

/**
 * Phoenix evaluator 形态：输入 example + task output，返回评分结果数组。
 * expected 可以来自 dataset example.output，也可以由 harness 从题集补全。
 */
function retrievalEvaluator({ input, output, expected, metadata } = {}) {
  const exp = expected || {};
  const out = output || {};
  const meta = metadata || {};
  const goldIds = exp.gold_chunk_ids || out.gold_chunk_ids || [];
  const selectedIds =
    out.retrieved_chunk_ids ||
    (Array.isArray(out.sources)
      ? out.sources.map((s) => s.chunk_id || s.id).filter(Boolean)
      : []);
  const candidateIds = out.retrieval && Array.isArray(out.retrieval.candidates)
    ? out.retrieval.candidates.map((c) => (typeof c === "string" ? c : c.chunk_id || c.id))
    : null;
  const k = Number(meta.topN || out.top_n || 4);
  const candidateK = Number(meta.searchLimit || out.search_limit || (candidateIds ? candidateIds.length : 0)) || null;
  const m = retrievalMetrics({ selectedIds, candidateIds, goldIds, k, candidateK });
  if (!m.applicable) {
    return [
      {
        name: "retrieval_ndcg_at_k",
        score: null,
        label: "not_applicable",
        explanation: "T7/无 gold chunk 题目，不计算检索命中指标",
      },
    ];
  }
  const mk = (name, score, explanation) => ({
    name,
    score,
    label: labelForScore(score),
    explanation,
  });
  return [
    mk("retrieval_hit_at_k", m.hit_at_k, `top-${m.k} 是否至少命中1个 gold（gold=${m.gold_count}）`),
    mk("retrieval_recall_at_k", m.recall_at_k, `top-${m.k} 命中 gold 数 / gold 总数`),
    mk("retrieval_precision_at_k", m.precision_at_k, `top-${m.k} 中 gold 占比`),
    mk("retrieval_mrr", m.mrr, "首个 gold 排名倒数"),
    mk("retrieval_ndcg_at_k", m.ndcg_at_k, `top-${m.k} 位置折扣增益 / 理想排序`),
    mk("retrieval_map_at_k", m.map_at_k, `top-${m.k} 平均精度`),
    m.candidate_recall_at_limit == null
      ? mk("retrieval_candidate_recall_at_limit", null, "无截断前候选数据")
      : mk(
          "retrieval_candidate_recall_at_limit",
          m.candidate_recall_at_limit,
          `截断前候选 top-${m.candidate_k} 的召回上限`
        ),
    mk("retrieval_empty_recall", m.empty_recall ? 1 : 0, "是否空召回（1=空召回）"),
  ];
}

module.exports = {
  EVALUATOR_VERSION,
  hitAtK,
  recallAtK,
  precisionAtK,
  mrr,
  ndcgAtK,
  mapAtK,
  retrievalMetrics,
  retrievalEvaluator,
};
