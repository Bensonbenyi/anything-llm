"use strict";

const { httpJson } = require("./anythingllm");
const { parseAttr } = require("../../evaluators/performance");

async function findDataset(phoenixUrl, name) {
  const data = await httpJson(
    "GET",
    `${phoenixUrl}/v1/datasets?name=${encodeURIComponent(name)}&limit=100`
  );
  return (data.data || []).find((d) => d.name === name) || null;
}

async function fetchDatasetExamples(phoenixUrl, datasetId) {
  const data = await httpJson("GET", `${phoenixUrl}/v1/datasets/${encodeURIComponent(datasetId)}/examples`, null, 60000);
  const inner = data.data;
  if (inner && Array.isArray(inner.examples)) return inner.examples;
  if (Array.isArray(inner)) return inner;
  return [];
}

function buildDatasetPayload(name, split, questions, version) {
  const inputs = [];
  const outputs = [];
  const metadata = [];
  const exampleIds = [];
  for (const q of questions) {
    inputs.push({ question: q.question });
    const ref = {
      expected_answer: q.expected_answer,
      key_facts: q.key_facts || [],
      gold_chunk_ids: q.gold_chunk_ids || [],
      evidence_groups: q.evidence_groups || [],
      gold_doc_ids: q.gold_doc_ids || [],
      primary_gold_chunk_ids: q.primary_gold_chunk_ids || [],
      alternative_gold_chunk_ids: q.alternative_gold_chunk_ids || [],
      claim_ids: q.claim_ids || [],
      source_corpus_id: q.source_corpus_id,
      provenance: q.provenance || {},
    };
    for (const key of [
      "history", "version_context", "distractor_chunk_ids", "negative_type", "unanswerable_reason",
      "near_miss_review", "suite", "scenario", "base_question_id", "variant_type", "expected_behavior",
      "perturbation", "false_premise", "conflict_sources",
    ]) {
      if (q[key] != null) ref[key] = q[key];
    }
    outputs.push(ref);
    const meta = {
      id: q.id,
      primary_task: q.primary_task,
      secondary_tags: q.secondary_tags || [],
      domain: q.domain,
      sub_domain: q.sub_domain,
      difficulty: q.difficulty,
      format: q.format,
      chat_mode: q.chat_mode,
      answerable: q.answerable,
      must_cite: q.must_cite,
      version_sensitive: q.version_sensitive,
      source_corpus_id: q.source_corpus_id,
      dataset_version: version.dataset_version,
      qset_version: version.qset_version,
      schema_version: version.schema_version,
      annotation_version: version.annotation_version,
      split,
      dataset_name: name,
    };
    for (const key of ["suite", "scenario", "base_question_id", "variant_type", "expected_behavior", "negative_type", "unanswerable_reason"]) {
      if (q[key] != null) meta[key] = q[key];
    }
    if (q.history) meta.history = q.history;
    if (q.perturbation) meta.perturbation = q.perturbation;
    if (q.conflict_sources) meta.conflict_sources = q.conflict_sources;
    if (q.false_premise) meta.false_premise = q.false_premise;
    metadata.push(meta);
    exampleIds.push(q.id);
  }
  return {
    action: "create",
    name,
    description: `${version.dataset_version} / ${version.schema_version} / ${split}；source_corpus_id=${version.source_corpus_id}；阶段 04 baseline 评测用数据集；input=question；reference 含 expected_answer/key_facts/gold_chunk_ids 等。`,
    inputs,
    outputs,
    metadata,
    example_ids: exampleIds,
    span_ids: Array(questions.length).fill(null),
  };
}

async function ensureDataset({ phoenixUrl, name, questions, version, allowUpload = false }) {
  let ds = await findDataset(phoenixUrl, name);
  if (!ds) {
    if (!allowUpload) throw new Error(`Phoenix Dataset 不存在: ${name}`);
    const payload = buildDatasetPayload(name, "formal-200", questions, version);
    await httpJson("POST", `${phoenixUrl}/v1/datasets/upload?sync=true`, payload, 180000);
    ds = await findDataset(phoenixUrl, name);
    if (!ds) throw new Error(`上传后未找到 Phoenix Dataset: ${name}`);
  }
  const examples = await fetchDatasetExamples(phoenixUrl, ds.id);
  const byQuestionId = new Map();
  for (const ex of examples) {
    const qid = ex.id || (ex.metadata && ex.metadata.id) || ex.input?.id;
    const nodeId = ex.node_id || ex.id;
    if (qid) byQuestionId.set(String(qid), { ...ex, global_id: nodeId });
  }
  return { dataset: ds, examples, byQuestionId };
}

async function listExperiments(phoenixUrl, datasetId) {
  const out = [];
  let cursor = null;
  for (let page = 0; page < 20; page += 1) {
    const qs = new URLSearchParams({ limit: "100" });
    if (cursor) qs.set("cursor", cursor);
    const data = await httpJson("GET", `${phoenixUrl}/v1/datasets/${encodeURIComponent(datasetId)}/experiments?${qs}`);
    out.push(...(data.data || []));
    cursor = data.next_cursor;
    if (!cursor) break;
  }
  return out;
}

async function ensureExperiment({ phoenixUrl, datasetId, name, description, metadata }) {
  const experiments = await listExperiments(phoenixUrl, datasetId);
  const existing = experiments.find((e) => e.name === name);
  if (existing) return { experiment: existing, created: false };
  const res = await httpJson("POST", `${phoenixUrl}/v1/datasets/${encodeURIComponent(datasetId)}/experiments`, {
    name,
    description,
    metadata,
    repetitions: 1,
  });
  const experiment = res.data || res;
  return { experiment, created: true };
}

async function listRuns(phoenixUrl, experimentId) {
  const out = [];
  let cursor = null;
  for (let page = 0; page < 20; page += 1) {
    const qs = new URLSearchParams({ limit: "100" });
    if (cursor) qs.set("cursor", cursor);
    const data = await httpJson("GET", `${phoenixUrl}/v1/experiments/${encodeURIComponent(experimentId)}/runs?${qs}`);
    out.push(...(data.data || []));
    cursor = data.next_cursor;
    if (!cursor) break;
  }
  return out;
}

async function createRun({ phoenixUrl, experimentId, payload }) {
  const res = await httpJson("POST", `${phoenixUrl}/v1/experiments/${encodeURIComponent(experimentId)}/runs`, payload);
  return res.data || res;
}

async function createOrUpdateEvaluation({ phoenixUrl, runId, name, annotatorKind, result, traceId, startedAt, endedAt, metadata }) {
  const payload = {
    experiment_run_id: runId,
    name,
    annotator_kind: annotatorKind,
    start_time: startedAt || new Date().toISOString(),
    end_time: endedAt || new Date().toISOString(),
    result,
    metadata: metadata || {},
  };
  if (traceId) payload.trace_id = traceId;
  const res = await httpJson("POST", `${phoenixUrl}/v1/experiment_evaluations`, payload);
  return res.data || res;
}

async function findRagTrace({ phoenixUrl, project, runId, caseId, notBeforeIso, tries = 30, intervalMs = 500 }) {
  const qs = new URLSearchParams({ name: "rag.chat", limit: "500" });
  const url = `${phoenixUrl}/v1/projects/${encodeURIComponent(project)}/spans?${qs}`;
  const notBefore = notBeforeIso ? Date.parse(notBeforeIso) : null;
  for (let i = 0; i < tries; i += 1) {
    try {
      const data = await httpJson("GET", url, null, 10000);
      const matches = (data.data || []).filter((sp) => {
        const attrs = sp.attributes || {};
        if (attrs["eval.case_id"] !== caseId || attrs["eval.run_id"] !== runId) return false;
        if (notBefore != null && sp.start_time) {
          const t = Date.parse(sp.start_time);
          if (Number.isFinite(t) && t < notBefore - 5000) return false;
        }
        return true;
      });
      if (matches.length > 0) {
        matches.sort((a, b) => String(a.start_time).localeCompare(String(b.start_time)));
        const sp = matches[matches.length - 1];
        return {
          trace_id: sp.context?.trace_id || null,
          span_id: sp.context?.span_id || null,
          start_time: sp.start_time,
          end_time: sp.end_time,
          attributes: sp.attributes || {},
        };
      }
    } catch (_) {
      // retry
    }
    await new Promise((r) => setTimeout(r, intervalMs));
  }
  return null;
}

async function getTraceSpans({ phoenixUrl, project, traceId }) {
  const qs = new URLSearchParams({ trace_id: traceId, limit: "100" });
  const data = await httpJson(
    "GET",
    `${phoenixUrl}/v1/projects/${encodeURIComponent(project)}/spans?${qs}`,
    null,
    15000
  );
  const spans = (data.data || []).map((sp) => {
    const attrs = {};
    for (const [k, v] of Object.entries(sp.attributes || {})) {
      attrs[k] = parseAttr(v);
    }
    return { ...sp, attributes: attrs };
  });
  spans.sort((a, b) => String(a.start_time).localeCompare(String(b.start_time)));
  return {
    trace_id: traceId,
    span_count: spans.length,
    spans,
  };
}

async function listExperimentsByProject(phoenixUrl, projectName) {
  // 兜底：仅用于 UI 链接展示
  try {
    const data = await httpJson("GET", `${phoenixUrl}/v1/projects/${encodeURIComponent(projectName)}/traces?limit=1`);
    return data;
  } catch (_) {
    return null;
  }
}

module.exports = {
  findDataset,
  fetchDatasetExamples,
  buildDatasetPayload,
  ensureDataset,
  listExperiments,
  ensureExperiment,
  listRuns,
  createRun,
  createOrUpdateEvaluation,
  findRagTrace,
  getTraceSpans,
  listExperimentsByProject,
};
