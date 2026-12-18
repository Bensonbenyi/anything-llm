"use strict";

const retrieval = require("./retrieval");
const refusal = require("./refusal");
const answerMetrics = require("./answer_metrics");
const performance = require("./performance");
const stats = require("./stats");
const semantic = require("./judge/semantic");

const VERSIONS = Object.freeze({
  retrieval: retrieval.EVALUATOR_VERSION,
  refusal: refusal.EVALUATOR_VERSION,
  answer_metrics: answerMetrics.EVALUATOR_VERSION,
  performance: performance.EVALUATOR_VERSION,
  stats: stats.EVALUATOR_VERSION,
  judge_semantic: semantic.EVALUATOR_VERSION,
  judge_prompt: semantic.PROMPT_VERSION,
  judge_rubric: semantic.RUBRIC_VERSION,
  success_weights: stats.SUCCESS_WEIGHTS.version,
});

module.exports = {
  ...retrieval,
  ...refusal,
  ...answerMetrics,
  ...performance,
  ...stats,
  ...semantic,
  evaluationModules: { retrieval, refusal, answerMetrics, performance, stats, semantic },
  VERSIONS,
};
