"use strict";

const fs = require("fs");
const path = require("path");
const crypto = require("crypto");
const ROOT = path.resolve(__dirname, "../../..");
const { httpJson } = require("./anythingllm");

const VARIANTS_FILE = path.join(ROOT, "evals/harness/variants.json");

function sha256(text) {
  return crypto.createHash("sha256").update(String(text), "utf8").digest("hex");
}

function loadVariants() {
  return JSON.parse(fs.readFileSync(VARIANTS_FILE, "utf8"));
}

function loadVariant(name) {
  const all = loadVariants();
  const def = all[name];
  if (!def) {
    throw new Error(`未知 variant: ${name}（可用: ${Object.keys(all).join(", ")}）`);
  }
  const resolved = {
    name,
    version: def.version || `${name}-v1`,
    description: def.description || "",
    require_baseline_retrieval_config: def.require_baseline_retrieval_config !== false,
    workspace_overrides: def.workspace_overrides || {},
    server_env: def.server_env || {},
    notes: def.notes || null,
    system_prompt: def.system_prompt || { mode: "unchanged" },
  };
  if (resolved.system_prompt.mode === "append_file") {
    const rel = resolved.system_prompt.file;
    const abs = path.resolve(ROOT, rel);
    if (!fs.existsSync(abs)) throw new Error(`variant system prompt 文件不存在: ${rel}`);
    const appendText = fs.readFileSync(abs, "utf8").trim();
    resolved.system_prompt.appended_text = appendText;
    resolved.system_prompt.appended_sha256 = sha256(appendText);
    resolved.system_prompt.file_sha256 = sha256(fs.readFileSync(abs, "utf8"));
  } else if (resolved.system_prompt.mode !== "unchanged") {
    throw new Error(`不支持的 system_prompt.mode: ${resolved.system_prompt.mode}`);
  }
  return resolved;
}

function targetUnchanged(originalConfig) {
  return {
    topN: Number(originalConfig.topN),
    similarityThreshold: Number(originalConfig.similarityThreshold),
    vectorSearchMode: originalConfig.vectorSearchMode,
  };
}

function computeTarget({ variant, integrity }) {
  const original = {
    openAiPrompt: integrity.raw_prompt ?? null,
    topN: Number(integrity.config.topN),
    similarityThreshold: Number(integrity.config.similarityThreshold),
    vectorSearchMode: integrity.config.vectorSearchMode,
  };
  const overrides = variant.workspace_overrides || {};
  const targetConfig = {
    topN: Number(overrides.topN ?? original.topN),
    similarityThreshold: Number(overrides.similarityThreshold ?? original.similarityThreshold),
    vectorSearchMode: overrides.vectorSearchMode ?? original.vectorSearchMode,
  };
  let targetPrompt = original.openAiPrompt;
  let promptChanged = false;
  if (variant.system_prompt.mode === "append_file") {
    if (!original.openAiPrompt) {
      throw new Error("workspace openAiPrompt 为空，无法在其后追加 variant System Prompt");
    }
    targetPrompt = `${original.openAiPrompt.trimEnd()}\n\n${variant.system_prompt.appended_text}`;
    promptChanged = true;
  }
  return {
    original,
    targetConfig,
    targetPrompt,
    promptChanged,
    original_prompt_sha256: original.openAiPrompt ? sha256(original.openAiPrompt) : null,
    final_prompt_sha256: targetPrompt ? sha256(targetPrompt) : null,
  };
}

async function applyVariant({ baseUrl, slug, integrity, variant, targetInfo }) {
  const patch = {};
  if (targetInfo.promptChanged) patch.openAiPrompt = targetInfo.targetPrompt;
  if (targetInfo.targetConfig.topN !== targetInfo.original.topN) patch.topN = targetInfo.targetConfig.topN;
  if (targetInfo.targetConfig.similarityThreshold !== targetInfo.original.similarityThreshold) {
    patch.similarityThreshold = targetInfo.targetConfig.similarityThreshold;
  }
  if (targetInfo.targetConfig.vectorSearchMode !== targetInfo.original.vectorSearchMode) {
    patch.vectorSearchMode = targetInfo.targetConfig.vectorSearchMode;
  }
  if (Object.keys(patch).length === 0) {
    return { applied: false, patch_keys: [] };
  }
  const res = await httpJson("POST", `${baseUrl}/api/workspace/${slug}/update`, patch);
  const ws = res.workspace || {};
  if (patch.openAiPrompt != null && ws.openAiPrompt !== patch.openAiPrompt) {
    throw new Error("variant System Prompt 写入后校验失败");
  }
  if (patch.topN != null && Number(ws.topN) !== Number(patch.topN)) {
    throw new Error("variant topN 写入后校验失败");
  }
  if (patch.similarityThreshold != null && Number(ws.similarityThreshold) !== Number(patch.similarityThreshold)) {
    throw new Error("variant similarityThreshold 写入后校验失败");
  }
  if (patch.vectorSearchMode != null && ws.vectorSearchMode !== patch.vectorSearchMode) {
    throw new Error("variant vectorSearchMode 写入后校验失败");
  }
  return { applied: true, patch_keys: Object.keys(patch), applied_at: new Date().toISOString() };
}

async function restoreVariant({ baseUrl, slug, targetInfo, applied }) {
  if (!applied || !applied.applied) return { restored: false, reason: "no change applied" };
  const patch = {};
  if (targetInfo.promptChanged) patch.openAiPrompt = targetInfo.original.openAiPrompt;
  if (targetInfo.targetConfig.topN !== targetInfo.original.topN) patch.topN = targetInfo.original.topN;
  if (targetInfo.targetConfig.similarityThreshold !== targetInfo.original.similarityThreshold) {
    patch.similarityThreshold = targetInfo.original.similarityThreshold;
  }
  if (targetInfo.targetConfig.vectorSearchMode !== targetInfo.original.vectorSearchMode) {
    patch.vectorSearchMode = targetInfo.original.vectorSearchMode;
  }
  try {
    const res = await httpJson("POST", `${baseUrl}/api/workspace/${slug}/update`, patch);
    const ws = res.workspace || {};
    const ok =
      (patch.openAiPrompt == null || ws.openAiPrompt === patch.openAiPrompt) &&
      (patch.topN == null || Number(ws.topN) === Number(patch.topN)) &&
      (patch.similarityThreshold == null || Number(ws.similarityThreshold) === Number(patch.similarityThreshold)) &&
      (patch.vectorSearchMode == null || ws.vectorSearchMode === patch.vectorSearchMode);
    return { restored: ok, restored_at: new Date().toISOString() };
  } catch (err) {
    return { restored: false, error: String(err.message || err) };
  }
}

function variantInfoForRecord(variant, targetInfo) {
  return {
    variant_name: variant.name,
    variant_version: variant.version,
    variant_description: variant.description,
    variant_definition_file: "evals/harness/variants.json",
    system_prompt_mode: variant.system_prompt.mode,
    system_prompt_file: variant.system_prompt.file || null,
    system_prompt_file_sha256: variant.system_prompt.file_sha256 || null,
    original_prompt_sha256: targetInfo.original_prompt_sha256,
    final_prompt_sha256: targetInfo.final_prompt_sha256,
    workspace_overrides: variant.workspace_overrides || {},
    server_env: variant.server_env || {},
    notes: variant.notes || null,
    effective_config: targetInfo.targetConfig,
  };
}

module.exports = {
  VARIANTS_FILE,
  loadVariants,
  loadVariant,
  computeTarget,
  applyVariant,
  restoreVariant,
  variantInfoForRecord,
  sha256,
};
