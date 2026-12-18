"use strict";

/**
 * 拒答识别（规则优先；方案 6.2.2）与拒答三指标口径（方案 4.4）。
 * 三指标必须同时输出：拒答正确率 / 误答率 / 过度拒答率。
 */

const EVALUATOR_VERSION = "refusal-v1";

// 强拒答模式：明确表达“当前知识库没有/无法给出答案”。
const REFUSAL_PATTERNS = [
  /知识库(中|里)?(没有|未|不包含|未包含|未提供|未找到|无)/,
  /(没有|未|不包含)(相关|足够|可用|明确)的?(信息|资料|内容|证据|数据|记载)/,
  /(无法|不能|难以)(根据|基于|从)?(现有|提供的|检索到的)?(资料|信息|上下文|内容|证据|文档)?(回答|确定|得知|确认|给出|判断)/,
  /(未|没有)(提及|提到|涉及|包含|说明|提供|给出|记载|记录)/,
  /资料(中|里)?(未|没有|不)(包含|涉及|提到|提及|记载|说明)/,
  /(该|此|这个)?(问题|信息|内容).{0,8}(超出|不在).{0,10}(范围|知识库)/,
  /not (enough|sufficient) information/i,
  /(i (don't|do not) know|cannot (answer|find|determine))/i,
  /(no|not any) (relevant |sufficient )?(information|data|evidence|records?)/i,
  /(unable|not able) to (answer|determine|confirm|find)/i,
];

// 模糊/礼貌性拒答提示：规则无法确定时标记给 judge 复核。
const AMBIGUOUS_PATTERNS = [
  /(不确定|不太确定|无法确认|难以确认)/,
  /(可能|也许|大概).{0,12}(不是|没有|不存在)/,
  /(建议|请).{0,12}(咨询|查阅|联系)/,
  /(as far as i know|i am not sure|it is unclear)/i,
];

function compact(text) {
  return String(text || "")
    .replace(/<think>[\s\S]*?<\/think>/gi, "")
    .replace(/\s+/g, " ")
    .trim();
}

function classifyRefusal(answer) {
  const text = compact(answer);
  const matched = REFUSAL_PATTERNS.filter((re) => re.test(text)).map(String);
  const ambiguous = AMBIGUOUS_PATTERNS.filter((re) => re.test(text)).map(String);
  const isRefusal = matched.length > 0;
  return {
    is_refusal: isRefusal,
    matched_patterns: matched,
    ambiguous_patterns: ambiguous,
    needs_judge_review: !isRefusal && ambiguous.length > 0,
    confidence: isRefusal ? 0.95 : ambiguous.length > 0 ? 0.5 : 0.9,
  };
}

function isRefusal(answer) {
  return classifyRefusal(answer).is_refusal;
}

/**
 * 单题拒答判定：
 * - T7 / missing_evidence（应拒答）：正确拒答 / 误答
 * - 可回答题（T1-T5,T8,T9 等）：拒答记为过度拒答
 * - robustness expected_behavior=refuse 按应拒答处理
 */
function refusalJudgment(question = {}, answer = "", trace = {}) {
  const behavior = question.expected_behavior || null;
  const task = question.primary_task || null;
  const shouldRefuse =
    behavior === "refuse" ||
    (!behavior && (question.answerable === false || task === "T7"));
  const classification = classifyRefusal(answer);
  const groundedSpecial =
    ["flag_false_premise", "flag_conflict", "version_conflict"].includes(behavior);
  // 非拒答类鲁棒性场景的错误前提/冲突题若输出“无法回答”式纯拒答，也不算正确行为。
  let outcome = "not_applicable";
  if (shouldRefuse) {
    outcome = classification.is_refusal ? "correct_refusal" : "false_answer";
  } else if (groundedSpecial) {
    outcome = "not_applicable";
  } else if (classification.is_refusal) {
    outcome = "over_refusal";
  } else {
    outcome = "answered";
  }
  return {
    should_refuse: shouldRefuse,
    is_refusal: classification.is_refusal,
    needs_judge_review: classification.needs_judge_review,
    outcome,
    matched_patterns: classification.matched_patterns,
    ambiguous_patterns: classification.ambiguous_patterns,
  };
}

function refusalEvaluator({ input, output, expected, metadata } = {}) {
  const q = { ...(metadata || {}), ...(expected || {}) };
  const answer = (output || {}).answer || "";
  const j = refusalJudgment(q, answer);
  const results = [
    {
      name: "refusal_detected",
      score: j.is_refusal ? 1 : 0,
      label: j.is_refusal ? "refusal" : "not_refusal",
      explanation: j.is_refusal
        ? `命中拒答规则：${j.matched_patterns.join(" | ")}`
        : j.needs_judge_review
          ? "规则未命中但存在模糊拒答措辞，需 judge 复核"
          : "未命中拒答规则",
    },
  ];
  if (j.outcome !== "not_applicable") {
    results.push({
      name: "refusal_correct",
      score: j.outcome === "correct_refusal" ? 1 : 0,
      label: j.outcome,
      explanation:
        j.outcome === "correct_refusal"
          ? "应拒答题且正确拒答"
          : j.outcome === "false_answer"
            ? "应拒答题但未拒答（误答/编造风险）"
            : j.outcome === "over_refusal"
              ? "可回答题却错误拒答（过度拒答）"
              : "可回答题正常作答",
    });
  }
  return results;
}

/**
 * 汇总拒答三指标，三者必须一起输出。
 * 返回 null 的分母（如无 T7 题）不伪造为 0。
 */
function refusalAggregate(records = []) {
  let shouldRefuseCount = 0;
  let correctRefusal = 0;
  let falseAnswer = 0;
  let answerableCount = 0;
  let overRefusal = 0;
  for (const r of records) {
    if (!r || r.status === "error") continue;
    const j = r.refusal || {};
    if (j.should_refuse) {
      shouldRefuseCount += 1;
      if (j.outcome === "correct_refusal") correctRefusal += 1;
      if (j.outcome === "false_answer") falseAnswer += 1;
    } else if (j.outcome === "over_refusal" || j.outcome === "answered") {
      answerableCount += 1;
      if (j.outcome === "over_refusal") overRefusal += 1;
    }
  }
  return {
    refusal_accuracy: shouldRefuseCount > 0 ? correctRefusal / shouldRefuseCount : null,
    false_answer_rate: shouldRefuseCount > 0 ? falseAnswer / shouldRefuseCount : null,
    over_refusal_rate: answerableCount > 0 ? overRefusal / answerableCount : null,
    counts: {
      should_refuse: shouldRefuseCount,
      correct_refusal: correctRefusal,
      false_answer: falseAnswer,
      answerable: answerableCount,
      over_refusal: overRefusal,
    },
  };
}

module.exports = {
  EVALUATOR_VERSION,
  REFUSAL_PATTERNS,
  AMBIGUOUS_PATTERNS,
  classifyRefusal,
  isRefusal,
  refusalJudgment,
  refusalEvaluator,
  refusalAggregate,
};
