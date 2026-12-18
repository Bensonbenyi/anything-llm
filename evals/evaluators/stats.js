"use strict";

/**
 * 统计与聚合：
 * - 均值 + 95% bootstrap 置信区间（固定种子可复现）
 * - 分位数（P50/P95/P99）
 * - 切片聚合（category × difficulty × chat_mode 等）
 * - 单题成功判定（权重冻结，见 versions.json）
 */

const EVALUATOR_VERSION = "stats-v1";

function isNum(v) {
  return typeof v === "number" && Number.isFinite(v);
}

function mean(values) {
  const arr = values.filter(isNum);
  if (arr.length === 0) return null;
  return arr.reduce((a, b) => a + b, 0) / arr.length;
}

function percentile(values, p) {
  const arr = values.filter(isNum).sort((a, b) => a - b);
  if (arr.length === 0) return null;
  if (arr.length === 1) return arr[0];
  const rank = (p / 100) * (arr.length - 1);
  const lo = Math.floor(rank);
  const hi = Math.ceil(rank);
  if (lo === hi) return arr[lo];
  const frac = rank - lo;
  return arr[lo] * (1 - frac) + arr[hi] * frac;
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

function bootstrapCI(values, { resamples = 2000, alpha = 0.05, seed = 20260401 } = {}) {
  const arr = values.filter(isNum);
  const point = mean(arr);
  if (arr.length === 0) return { mean: null, ci95: [null, null], n: 0 };
  if (arr.length === 1) return { mean: point, ci95: [point, point], n: 1 };
  const rng = mulberry32(seed);
  const means = new Array(resamples);
  for (let r = 0; r < resamples; r += 1) {
    let sum = 0;
    for (let i = 0; i < arr.length; i += 1) {
      sum += arr[Math.floor(rng() * arr.length)];
    }
    means[r] = sum / arr.length;
  }
  means.sort((a, b) => a - b);
  const loIdx = Math.floor((alpha / 2) * resamples);
  const hiIdx = Math.min(resamples - 1, Math.ceil((1 - alpha / 2) * resamples) - 1);
  return {
    mean: point,
    ci95: [means[loIdx], means[hiIdx]],
    n: arr.length,
  };
}

function summarizeMetric(values, options = {}) {
  const arr = values.filter(isNum);
  const boot = bootstrapCI(arr, options);
  return {
    n: arr.length,
    mean: boot.mean,
    ci95: boot.ci95,
    p50: percentile(arr, 50),
    p95: percentile(arr, 95),
    small_sample: arr.length > 0 && arr.length < 30,
    note: arr.length > 0 && arr.length < 30 ? "样本量不足30，仅供参考" : null,
  };
}

const SUCCESS_WEIGHTS = Object.freeze({
  version: "success-v1",
  threshold: 0.7,
  weights: { correctness: 0.4, faithfulness: 0.3, citation_precision: 0.2, answer_relevance: 0.1 },
});

function successScore(semantic = {}) {
  const w = SUCCESS_WEIGHTS.weights;
  const parts = Object.keys(w);
  if (parts.some((k) => !isNum(semantic[k]))) return { success_score: null, success: null };
  let score = 0;
  for (const k of parts) score += w[k] * semantic[k];
  return { success_score: score, success: score >= SUCCESS_WEIGHTS.threshold };
}

function groupBy(records, keyFn) {
  const groups = new Map();
  for (const rec of records) {
    const key = keyFn(rec);
    if (key == null) continue;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(rec);
  }
  return groups;
}

module.exports = {
  EVALUATOR_VERSION,
  SUCCESS_WEIGHTS,
  isNum,
  mean,
  percentile,
  bootstrapCI,
  summarizeMetric,
  successScore,
  groupBy,
};
