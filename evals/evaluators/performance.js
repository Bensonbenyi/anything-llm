"use strict";

/**
 * L4 性能与成本指标：
 * 从 trace span 时间戳与 llm.generate / context.assemble 属性提取分阶段时延、token 与可选金额成本。
 */

const EVALUATOR_VERSION = "performance-v1";

const STAGE_SPAN_NAMES = [
  "embedding.query",
  "retrieval.vector_search",
  "retrieval.rerank",
  "retrieval.similarity_search",
  "context.backfill",
  "context.assemble",
  "llm.generate",
  "rag.chat",
];

function parseTime(value) {
  if (!value) return null;
  const t = Date.parse(value);
  return Number.isFinite(t) ? t : null;
}

function spanDurationMs(span) {
  const start = parseTime(span && (span.start_time || span.startTime));
  const end = parseTime(span && (span.end_time || span.endTime));
  if (start == null || end == null) return null;
  return Math.max(0, end - start);
}

function parseAttr(value) {
  if (value == null) return null;
  if (typeof value === "object") return value;
  if (typeof value === "string") {
    const s = value.trim();
    if (s.startsWith("{") || s.startsWith("[")) {
      try {
        return JSON.parse(s);
      } catch (_) {
        return value;
      }
    }
  }
  return value;
}

function extractPerformance({ trace = null, metrics = {}, wallLatencyMs = null, wallTtftMs = null } = {}) {
  const spans = (trace && trace.spans) || [];
  const byName = new Map();
  for (const sp of spans) {
    if (!sp || !sp.name) continue;
    if (!byName.has(sp.name)) byName.set(sp.name, []);
    byName.get(sp.name).push(sp);
  }
  const stage = {};
  for (const name of STAGE_SPAN_NAMES) {
    const list = byName.get(name) || [];
    stage[name] = list.length > 0 ? spanDurationMs(list[0]) : null;
  }
  const llmSpans = byName.get("llm.generate") || [];
  const llmAttrs = (llmSpans[0] && llmSpans[0].attributes) || {};
  const assembleAttrs = ((byName.get("context.assemble") || [])[0] || {}).attributes || {};
  const promptTokens = Number(
    llmAttrs["llm.prompt_tokens"] ?? metrics.prompt_tokens ?? 0
  ) || 0;
  const completionTokens = Number(
    llmAttrs["llm.completion_tokens"] ?? metrics.completion_tokens ?? 0
  ) || 0;
  const totalTokens = promptTokens + completionTokens;
  const ttftMs =
    Number(llmAttrs["llm.ttft_ms"] ?? metrics.ttft_ms ?? wallTtftMs ?? NaN);
  const contextTokens = Number(assembleAttrs["context.token_count"] ?? NaN);
  const inputPrice = Number(process.env.EVAL_PRICE_INPUT_PER_1M || NaN);
  const outputPrice = Number(process.env.EVAL_PRICE_OUTPUT_PER_1M || NaN);
  const estimatedCost =
    Number.isFinite(inputPrice) && Number.isFinite(outputPrice)
      ? (promptTokens * inputPrice + completionTokens * outputPrice) / 1e6
      : null;
  return {
    latency_ms: {
      e2e: wallLatencyMs,
      root_span: stage["rag.chat"],
      embedding_query: stage["embedding.query"],
      vector_search: stage["retrieval.vector_search"],
      rerank: stage["retrieval.rerank"],
      similarity_search: stage["retrieval.similarity_search"],
      backfill: stage["context.backfill"],
      assemble: stage["context.assemble"],
      llm_generate: stage["llm.generate"],
      ttft: Number.isFinite(ttftMs) ? ttftMs : null,
      wall_ttft: wallTtftMs,
    },
    tokens: {
      prompt_tokens: promptTokens,
      completion_tokens: completionTokens,
      total_tokens: totalTokens,
      context_token_count: Number.isFinite(contextTokens) ? contextTokens : null,
    },
    cost: {
      currency: estimatedCost == null ? null : "CNY/USD(由 EVAL_PRICE_* 配置决定)",
      estimated_cost_per_query: estimatedCost,
      pricing_configured: estimatedCost != null,
      note: estimatedCost == null ? "未配置 EVAL_PRICE_INPUT_PER_1M/EVAL_PRICE_OUTPUT_PER_1M，仅统计 token" : null,
    },
    model: llmAttrs["llm.model"] || metrics.model || null,
    temperature: llmAttrs["llm.temperature"] ?? null,
  };
}

module.exports = {
  EVALUATOR_VERSION,
  STAGE_SPAN_NAMES,
  spanDurationMs,
  parseAttr,
  extractPerformance,
};
