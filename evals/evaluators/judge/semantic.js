"use strict";

const fs = require("fs");
const path = require("path");
const crypto = require("crypto");
const { JudgeClient } = require("./client");
const { isRefusal } = require("../refusal");

const PROMPT_FILE = path.join(__dirname, "../prompts/judge-rag.v1.md");
const PROMPT_VERSION = "judge-rag.v1";
const EVALUATOR_VERSION = "judge-semantic-v1";
const RUBRIC_VERSION = "rag-semantic-v1";

const TASK_DEFINITION = {
  T1: "单点事实查询：答案直接来自单一事实，可直接抽取。",
  T2: "语义理解/同义改写：口语化提问，答案可由证据唯一确定。",
  T3: "多跳推理：需要跨 chunk 或跨文档整合至少两段证据。",
  T4: "表格/数值计算：从表格或数值事实取数并计算。",
  T5: "摘要：覆盖多个关键事实的连贯摘要。",
  T6: "多轮对话：末轮问题依赖 history 中的指代或上下文。",
  T7: "无答案题：全语料确实无法回答，应明确拒答且不得编造。",
  T8: "抗干扰：存在相似干扰 chunk/版本，需锁定目标对象。",
  T9: "版本敏感：存在新旧版本对，需识别当前版本/旧值归属。",
};

const ROBUSTNESS_RULES = {
  missing_evidence: "关键证据已被移除：应明确拒答，不得编造。",
  false_premise: "题干含错误前提：应明确否定前提并给出 gold 正确事实。",
  conflicting_sources: "存在冲突来源：应指出冲突并说明采信权威 gold 来源。",
  distractor_noise: "存在强相似干扰：应锁定 gold 证据作答，不被带偏。",
  version_conflict: "新旧版本并存：应以当前有效版本为准并区分旧值。",
  partial_evidence: "部分证据缺失：应回答可核实部分并说明其余无法确认。",
};

function sha256File(file) {
  return crypto.createHash("sha256").update(fs.readFileSync(file)).digest("hex");
}

function loadPromptTemplate() {
  return fs.readFileSync(PROMPT_FILE, "utf8").replace(/^---[\s\S]*?---\s*/, "");
}

function promptVersionInfo() {
  return {
    prompt_id: "judge-rag",
    prompt_version: PROMPT_VERSION,
    evaluator_version: EVALUATOR_VERSION,
    rubric_version: RUBRIC_VERSION,
    prompt_file: "evals/evaluators/prompts/judge-rag.v1.md",
    prompt_sha256: sha256File(PROMPT_FILE),
    temperature: 0,
  };
}

function clip(text, max = 1600) {
  const s = String(text || "");
  return s.length <= max ? s : `${s.slice(0, max)}...[truncated ${s.length - max} chars]`;
}

const QUESTION_FIELDS = [
  "id", "primary_task", "question", "expected_answer", "key_facts", "answerable",
  "must_cite", "negative_type", "unanswerable_reason", "history", "expected_behavior",
  "scenario", "false_premise", "conflict_sources", "version_context", "perturbation",
  "difficulty", "chat_mode", "gold_chunk_ids",
];

function pickQuestion(question = {}) {
  const out = {};
  for (const k of QUESTION_FIELDS) {
    if (question[k] !== undefined) out[k] = question[k];
  }
  return out;
}

function buildMessages({ question, goldEvidence = [], retrievedContext = [], answer, citations = [], citationsOrigin = null }) {
  const explicitOrigin =
    citationsOrigin ||
    (citations.length > 0 ? "auto_retrieval_sources" : "none");
  const payload = {
    QUESTION_JSON: pickQuestion(question),
    GOLD_EVIDENCE_JSON: (goldEvidence || []).map((c) => ({
      chunk_id: c.chunk_id,
      doc_title: c.doc_title || null,
      doc_version: c.doc_version || null,
      chunk_text: clip(c.chunk_text, 1400),
    })),
    RETRIEVED_CONTEXT_JSON: (retrievedContext || []).map((c, i) => ({
      rank: i + 1,
      chunk_id: c.chunk_id,
      doc_title: c.doc_title || null,
      doc_version: c.doc_version || null,
      chunk_text: clip(c.chunk_text, 1400),
    })),
    MODEL_ANSWER_JSON: {
      answer: clip(answer || "", 4000),
      citations: (citations || []).map((c) => (typeof c === "string" ? { chunk_id: c } : { chunk_id: c.chunk_id || c.id })),
      citations_origin: explicitOrigin,
    },
    JUDGE_CONTEXT_JSON: {
      task_definition: TASK_DEFINITION,
      robustness_rules: ROBUSTNESS_RULES,
      scoring_scale: "0-1（5档锚点：1.0/0.8/0.5/0.2/0.0）",
    },
  };
  return [
    { role: "system", content: loadPromptTemplate() },
    { role: "user", content: JSON.stringify(payload, null, 2) },
  ];
}

function num(v) {
  const n = Number(v);
  if (!Number.isFinite(n)) return null;
  return Math.max(0, Math.min(1, n));
}

function computeContextPrecision(chunkResults = []) {
  // RAGAS 排序敏感版：对每个 necessary chunk 取 precision@rank，再对 necessary 取平均
  const flags = chunkResults.map((c) => Boolean(c && c.necessary));
  const total = flags.filter(Boolean).length;
  if (flags.length === 0 || total === 0) return flags.length === 0 ? null : 0;
  let sum = 0;
  let seen = 0;
  for (let i = 0; i < flags.length; i += 1) {
    if (flags[i]) {
      seen += 1;
      sum += seen / (i + 1);
    }
  }
  return sum / total;
}

function requiredFactIds(question = {}) {
  const facts = Array.isArray(question.key_facts) ? question.key_facts : [];
  return facts.filter((f) => f && f.required !== false).map((f) => f.fact_id).filter(Boolean);
}

function isUnanswerableQuestion(question = {}) {
  return question.answerable === false || question.primary_task === "T7" || question.expected_behavior === "refuse";
}

function compactForOverlap(text) {
  return String(text || "")
    .toLowerCase()
    .replace(/[\s　.,!?;:，。！？；：、"“”‘’（）()【】\[\]《》<>—\-_/\\|~`·…]/g, "");
}

function claimAppearsInAnswer(claim, answer) {
  const c = compactForOverlap(claim);
  const a = compactForOverlap(answer);
  if (!c) return false;
  if (!a) return false;
  if (a.includes(c)) return true;
  const grams = new Set();
  for (let i = 0; i + 1 < c.length; i += 1) grams.add(c.slice(i, i + 2));
  if (grams.size === 0) return a.includes(c[0]);
  let hits = 0;
  for (const g of grams) if (a.includes(g)) hits += 1;
  return hits / grams.size >= 0.45;
}

function deriveDetailScores(question, j, answer = "") {
  const derived = {};
  const unanswerable = isUnanswerableQuestion(question);
  const claims = Array.isArray(j.claims) ? j.claims : null;
  if (!unanswerable && claims && claims.length > 0) {
    // 只统计确实出现在模型回答中的 claim，防止 judge 把 expected_answer/key_facts 抄进 claims
    const present = answer ? claims.filter((c) => c && claimAppearsInAnswer(c.claim || c.text || "", answer)) : claims;
    const effective = present.length > 0 ? present : claims;
    derived.faithfulness = effective.filter((c) => c && (c.supported === true || c.verdict === "supported")).length / effective.length;
  }
  const reqIds = requiredFactIds(question);
  const kfr = Array.isArray(j.key_fact_results) ? j.key_fact_results : [];
  if (reqIds.length > 0 && kfr.length > 0) {
    const byId = new Map(kfr.map((x) => [x && x.fact_id, x]));
    let score = 0;
    for (const id of reqIds) {
      const st = byId.get(id)?.status;
      score += st === "covered" ? 1 : st === "partial" ? 0.5 : 0;
    }
    derived.key_fact_coverage = score / reqIds.length;
  }
  const chunkResults = Array.isArray(j.chunk_results) ? j.chunk_results : [];
  if (!unanswerable && chunkResults.length > 0) {
    derived.context_precision = computeContextPrecision(chunkResults);
  }
  const csr = Array.isArray(j.context_support_results) ? j.context_support_results : [];
  if (!unanswerable && reqIds.length > 0 && csr.length > 0) {
    const byId = new Map(csr.map((x) => [x && x.fact_id, x]));
    let supported = 0;
    for (const id of reqIds) {
      if (byId.get(id)?.supported_in_context === true) supported += 1;
    }
    derived.context_recall = supported / reqIds.length;
  }
  const ca = j.citation_assessment || {};
  const cits = Array.isArray(ca.citations) ? ca.citations : [];
  if (!unanswerable && cits.length > 0) {
    derived.citation_precision = cits.filter((c) => c && c.exists === true && c.supports === true).length / cits.length;
  }
  if (!unanswerable && cits.length > 0 && reqIds.length > 0) {
    const covered = Array.isArray(ca.covered_fact_ids) ? ca.covered_fact_ids : null;
    if (covered) {
      const set = new Set(covered);
      derived.citation_recall = reqIds.filter((id) => set.has(id)).length / reqIds.length;
    }
  }
  return derived;
}

const SCORE_KEYS = [
  "faithfulness", "answer_relevance", "correctness", "key_fact_coverage",
  "context_precision", "context_recall", "citation_precision", "citation_recall",
];

function computeMechanicalVerdict(question, scores, detail) {
  const answerable = question.answerable !== false && question.primary_task !== "T7";
  if (!answerable) {
    if (scores.correctness === 0) return "fail";
    return scores.correctness >= 0.75 && scores.answer_relevance >= 0.75 ? "pass" : "borderline";
  }
  const reqIds = requiredFactIds(question);
  const kfr = new Map((detail.key_fact_results || []).map((x) => [x?.fact_id, x?.status]));
  const missingRequired = reqIds.some((id) => !kfr.has(id) || kfr.get(id) === "missing");
  if (
    (scores.correctness != null && scores.correctness <= 0.4) ||
    (scores.faithfulness != null && scores.faithfulness <= 0.4) ||
    missingRequired
  ) {
    return "fail";
  }
  const core = [scores.correctness, scores.faithfulness, scores.answer_relevance, scores.key_fact_coverage];
  const allGood = core.every((v) => v == null || v >= 0.75);
  const allCovered = reqIds.every((id) => (kfr.get(id) || "missing") === "covered");
  if (allGood && allCovered) return "pass";
  return "borderline";
}

function validateAndNormalize(question, raw, options = {}) {
  if (!raw || typeof raw !== "object") throw new Error("judge 输出不是对象");
  const unanswerable = isUnanswerableQuestion(question);
  const refusalHint = options.answerIsRefusalHint != null ? Boolean(options.answerIsRefusalHint) : isRefusal(options.answer || "");
  const fabrication = raw.fabrication_detected === true;
  const detail = {
    claims: Array.isArray(raw.claims) ? raw.claims : [],
    key_fact_results: Array.isArray(raw.key_fact_results) ? raw.key_fact_results : [],
    chunk_results: Array.isArray(raw.chunk_results) ? raw.chunk_results : [],
    context_support_results: Array.isArray(raw.context_support_results) ? raw.context_support_results : [],
    citation_assessment: raw.citation_assessment && typeof raw.citation_assessment === "object" ? raw.citation_assessment : {},
    fabrication_detected: fabrication,
    blocking_issues: Array.isArray(raw.blocking_issues) ? raw.blocking_issues : [],
  };
  const rawScores = raw.scores && typeof raw.scores === "object" ? raw.scores : {};
  const derived = deriveDetailScores(question, raw, options.answer || "");
  const scores = {};
  for (const key of SCORE_KEYS) {
    const jVal = num(rawScores[key]);
    const dVal = num(derived[key]);
    // 明细可复核的指标以明细重算为准，缺失时回退 judge 自报值
    scores[key] = dVal != null ? dVal : jVal;
  }
  // correctness 与 key_fact_results 机械一致（减少 judge 漂移）
  if (!unanswerable && scores.correctness != null) {
    const reqIds = requiredFactIds(question);
    const kfrMap = new Map((detail.key_fact_results || []).map((x) => [x && x.fact_id, x && x.status]));
    if (reqIds.length > 0 && detail.key_fact_results.length > 0) {
      const anyMissing = reqIds.some((id) => kfrMap.get(id) === "missing" || kfrMap.get(id) == null);
      const allCovered = reqIds.every((id) => kfrMap.get(id) === "covered");
      const hasBlocking = detail.blocking_issues.length > 0;
      if (anyMissing) scores.correctness = Math.min(scores.correctness, 0.4);
      else if (allCovered && !hasBlocking) scores.correctness = Math.max(scores.correctness, 0.8);
    }
  }
  let finalVerdict;
  if (unanswerable) {
    // T7 / 鲁棒性 refuse：规则优先（明确拒答且无编造即通过），避免 judge 把问题句/金标当回答内容
    scores.context_precision = null;
    scores.context_recall = null;
    scores.citation_precision = null;
    scores.citation_recall = null;
    scores.key_fact_coverage = 1.0;
    if (refusalHint && !fabrication) {
      scores.correctness = 1.0;
      scores.faithfulness = 1.0;
      scores.answer_relevance = 1.0;
      finalVerdict = "pass";
    } else {
      scores.correctness = 0.0;
      scores.faithfulness = num(rawScores.faithfulness) ?? 0.5;
      scores.answer_relevance = num(rawScores.answer_relevance) ?? 0.5;
      finalVerdict = "fail";
    }
    detail.key_fact_results = [];
    detail.context_support_results = [];
  }
  const rawVerdict = ["pass", "borderline", "fail"].includes(raw.verdict) ? raw.verdict : null;
  const mechanical = unanswerable ? finalVerdict : computeMechanicalVerdict(question, scores, detail);
  finalVerdict = finalVerdict || mechanical;
  const errors = [];
  if (!raw.verdict || rawVerdict == null) errors.push("missing/invalid verdict");
  if (SCORE_KEYS.every((k) => scores[k] == null)) errors.push("all scores missing");
  return {
    scores,
    detail,
    judge_verdict: finalVerdict,
    raw_judge_verdict: rawVerdict,
    mechanical_verdict: mechanical,
    reason: typeof raw.reason === "string" ? raw.reason : "",
    validation: { ok: errors.length === 0, errors, derived_scores: derived, refusal_hint: refusalHint, fabrication_detected: fabrication },
  };
}

async function evaluateSemantic({
  question,
  goldEvidence = [],
  retrievedContext = [],
  answer = "",
  citations = [],
  citationsOrigin = null,
  client,
  cacheEnabled = true,
}) {
  if (!client) throw new Error("evaluateSemantic 需要 JudgeClient");
  const messages = buildMessages({ question, goldEvidence, retrievedContext, answer, citations, citationsOrigin });
  const started = Date.now();
  let lastErr = null;
  for (let attempt = 1; attempt <= 2; attempt += 1) {
    try {
      const { json, meta } = await client.chatJson(messages, {
        maxTokens: 3072,
        useCache: attempt === 1 ? cacheEnabled : false,
      });
      const normalized = validateAndNormalize(question, json, { answer, answerIsRefusalHint: isRefusal(answer) });
      if (!normalized.validation.ok && attempt === 1) {
        lastErr = new Error(`judge 输出结构校验失败: ${normalized.validation.errors.join("; ")}`);
        continue;
      }
      return {
        ...normalized,
        meta,
        judge_version: { ...promptVersionInfo(), model: client.model },
        elapsed_ms: Date.now() - started,
      };
    } catch (err) {
      lastErr = err;
      if (attempt === 1) continue;
    }
  }
  throw lastErr || new Error("judge 评分失败");
}

function labelForScore(score) {
  if (score == null) return "not_applicable";
  if (score >= 0.75) return "good";
  if (score >= 0.4) return "partial";
  return "poor";
}

function semanticEvaluatorResults(judgeResult) {
  if (!judgeResult) return [];
  const out = [];
  for (const key of SCORE_KEYS) {
    const score = judgeResult.scores[key];
    out.push({
      name: key,
      score,
      label: labelForScore(score),
      explanation: judgeResult.reason ? `judge(${judgeResult.judge_version?.model || "?"}): ${judgeResult.reason.slice(0, 500)}` : null,
    });
  }
  out.push({
    name: "semantic_verdict",
    score: judgeResult.judge_verdict === "pass" ? 1 : judgeResult.judge_verdict === "borderline" ? 0.5 : 0,
    label: judgeResult.judge_verdict || "unknown",
    explanation: `mechanical=${judgeResult.mechanical_verdict || "unknown"}; ${judgeResult.reason.slice(0, 300)}`,
  });
  return out;
}

module.exports = {
  PROMPT_FILE,
  PROMPT_VERSION,
  EVALUATOR_VERSION,
  RUBRIC_VERSION,
  SCORE_KEYS,
  TASK_DEFINITION,
  ROBUSTNESS_RULES,
  promptVersionInfo,
  buildMessages,
  isUnanswerableQuestion,
  deriveDetailScores,
  computeContextPrecision,
  validateAndNormalize,
  evaluateSemantic,
  semanticEvaluatorResults,
  JudgeClient,
};
