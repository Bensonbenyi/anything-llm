"use strict";

const fs = require("fs");
const path = require("path");
const { DatabaseSync } = require("node:sqlite");
const { stripThink } = require("../../evaluators/answer_metrics");

const ROOT = path.resolve(__dirname, "../../..");
const DB_PATH = path.join(ROOT, "server/storage/anythingllm.db");

function envValues() {
  const envPath = path.join(ROOT, "server/.env.development");
  const values = {};
  if (!fs.existsSync(envPath)) return values;
  for (const raw of fs.readFileSync(envPath, "utf8").split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith("#") || !line.includes("=")) continue;
    const idx = line.indexOf("=");
    let key = line.slice(0, idx).trim();
    if (key.startsWith("export ")) key = key.slice(7).trim();
    let val = line.slice(idx + 1).trim();
    if (val.startsWith("'") || val.startsWith('"')) {
      const q = val[0];
      const end = val.indexOf(q, 1);
      if (end > 0) val = val.slice(1, end);
    } else {
      const hash = val.indexOf(" #");
      if (hash >= 0) val = val.slice(0, hash).trim();
    }
    values[key] = val;
  }
  return values;
}

function httpJson(method, url, payload = null, timeoutMs = 30000) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  const headers = { Accept: "application/json" };
  const init = { method, headers, signal: controller.signal };
  if (payload != null) {
    headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(payload);
  }
  return fetch(url, init)
    .then(async (res) => {
      const text = await res.text();
      if (!res.ok) throw new Error(`${method} ${url} -> HTTP ${res.status}: ${text.slice(0, 300)}`);
      return text.trim() ? JSON.parse(text) : {};
    })
    .finally(() => clearTimeout(timer));
}

async function ping(baseUrl) {
  const res = await httpJson("GET", `${baseUrl}/api/ping`, null, 5000);
  return Boolean(res && res.online);
}

function openDb() {
  const db = new DatabaseSync(DB_PATH);
  db.exec("PRAGMA busy_timeout = 5000");
  return db;
}

function getServerRssMb(baseUrl) {
  try {
    const port = new URL(baseUrl).port || "80";
    const pids = require("child_process")
      .execFileSync("lsof", ["-ti", `tcp:${port}`, "-sTCP:LISTEN"], { encoding: "utf8" })
      .trim()
      .split(/\s+/)
      .filter(Boolean);
    if (pids.length === 0) return null;
    const rssKb = Number(
      require("child_process").execFileSync("ps", ["-o", "rss=", "-p", pids[0]], { encoding: "utf8" }).trim()
    );
    return Number.isFinite(rssKb) ? Number((rssKb / 1024).toFixed(1)) : null;
  } catch (_) {
    return null;
  }
}

function workspaceIntegrity(slug, expectedChunks) {
  const db = openDb();
  try {
    const row = db.prepare("SELECT id, chatMode, openAiTemp, topN, similarityThreshold, vectorSearchMode, openAiHistory, chatModel, openAiPrompt FROM workspaces WHERE slug = ?").get(slug);
    if (!row) throw new Error(`workspace 不存在: ${slug}`);
    const wid = row.id;
    const chunks = db.prepare(
      `SELECT COUNT(*) AS c FROM document_vectors v
       JOIN workspace_documents d ON v.docId = d.docId
       WHERE d.workspaceId = ?`
    ).get(wid).c;
    const wdocs = db.prepare("SELECT COUNT(*) AS c FROM workspace_documents WHERE workspaceId = ?").get(wid).c;
    const knownIds = new Set(
      db.prepare(
        `SELECT v.vectorId AS id FROM document_vectors v
         JOIN workspace_documents d ON v.docId = d.docId
         WHERE d.workspaceId = ?`
      ).all(wid).map((r) => r.id)
    );
    return {
      workspace_id: Number(wid),
      workspace_slug: slug,
      chunks: Number(chunks),
      expected_chunks: Number(expectedChunks),
      chunks_match: Number(chunks) === Number(expectedChunks),
      workspace_documents: Number(wdocs),
      config: {
        chatMode: row.chatMode,
        openAiTemp: row.openAiTemp,
        topN: row.topN,
        similarityThreshold: row.similarityThreshold,
        vectorSearchMode: row.vectorSearchMode,
        openAiHistory: row.openAiHistory,
        chatModel: row.chatModel,
      },
      raw_prompt: row.openAiPrompt ?? null,
      known_vector_ids: knownIds,
    };
  } finally {
    db.close();
  }
}

function clearWorkspaceHistory(workspaceId) {
  const db = openDb();
  try {
    db.prepare("DELETE FROM workspace_chats WHERE workspaceId = ?").run(workspaceId);
  } finally {
    db.close();
  }
}

function seedHistory(workspaceId, history = []) {
  const db = openDb();
  try {
    db.prepare("DELETE FROM workspace_chats WHERE workspaceId = ?").run(workspaceId);
    const pairs = [];
    let pendingUser = null;
    for (const msg of history) {
      if (!msg) continue;
      if (msg.role === "user") pendingUser = msg.content ?? "";
      else if (msg.role === "assistant" && pendingUser != null) {
        pairs.push([pendingUser, msg.content ?? ""]);
        pendingUser = null;
      }
    }
    const baseMs = Date.now();
    const stmt = db.prepare(
      `INSERT INTO workspace_chats
        (workspaceId, prompt, response, include, user_id, createdAt, lastUpdatedAt, thread_id, api_session_id)
       VALUES (?, ?, ?, 1, NULL, ?, ?, NULL, NULL)`
    );
    pairs.forEach(([prompt, reply], i) => {
      const response = JSON.stringify({ text: reply, sources: [], type: "chat", attachments: [], metrics: {} });
      stmt.run(workspaceId, prompt, response, baseMs + i, baseMs + i);
    });
    return pairs.length;
  } finally {
    db.close();
  }
}

async function setChatMode(baseUrl, slug, mode) {
  const res = await httpJson("POST", `${baseUrl}/api/workspace/${slug}/update`, { chatMode: mode });
  const ws = res.workspace || {};
  if (ws.chatMode !== mode) {
    throw new Error(`设置 chatMode=${mode} 失败: ${JSON.stringify(res).slice(0, 200)}`);
  }
}

async function streamChat({
  baseUrl,
  slug,
  message,
  headers = {},
  timeoutMs = 300000,
}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  const started = Date.now();
  let firstContentMs = null;
  const chunks = [];
  let sources = [];
  let final = null;
  let nonStreamText = null;
  const eventTypes = {};
  try {
    const res = await fetch(`${baseUrl}/api/workspace/${slug}/stream-chat`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
        ...headers,
      },
      body: JSON.stringify({ message, attachments: [], reasoningEffort: "low" }),
      signal: controller.signal,
    });
    if (!res.ok) {
      const body = await res.text().catch(() => "");
      throw new Error(`stream-chat HTTP ${res.status}: ${body.slice(0, 300)}`);
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    const handleLine = (line) => {
      if (!line.startsWith("data: ")) return;
      let evt;
      try {
        evt = JSON.parse(line.slice(6));
      } catch (_) {
        return;
      }
      const type = evt.type || "unknown";
      eventTypes[type] = (eventTypes[type] || 0) + 1;
      if (type === "textResponseChunk") {
        const txt = evt.textResponse;
        if (typeof txt === "string" && txt) {
          if (firstContentMs == null) firstContentMs = Date.now() - started;
          chunks.push(txt);
        }
        if (Array.isArray(evt.sources) && evt.sources.length > 0) sources = evt.sources;
      } else if (type === "textResponse") {
        if (typeof evt.textResponse === "string") {
          nonStreamText = evt.textResponse;
          if (firstContentMs == null) firstContentMs = Date.now() - started;
        }
        if (Array.isArray(evt.sources) && evt.sources.length > 0) sources = evt.sources;
      } else if (type === "finalizeResponseStream" || type === "abort" || type === "error") {
        final = evt;
      }
    };
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let idx;
      while ((idx = buffer.indexOf("\n")) >= 0) {
        const line = buffer.slice(0, idx).replace(/\r$/, "");
        buffer = buffer.slice(idx + 1);
        handleLine(line);
      }
    }
    if (buffer.trim()) handleLine(buffer.trim());
  } finally {
    clearTimeout(timer);
  }
  const wallMs = Date.now() - started;
  const rawText = nonStreamText != null ? nonStreamText : chunks.join("");
  const { answer, thinkChars } = stripThinkWithCount(rawText);
  let error = null;
  let status = "ok";
  if (final && final.type === "abort") {
    error = final.error || "aborted";
    status = "error";
  } else if (!final && !rawText) {
    error = "no finalize event and no text";
    status = "error";
  } else if (!final) {
    status = "partial";
    error = "missing finalizeResponseStream";
  }
  if (status === "ok" && !answer.trim()) {
    status = "error";
    error = "empty answer after stripping think block";
  }
  return {
    status,
    error,
    raw_text: rawText,
    answer,
    think_chars: thinkChars,
    answer_chars: answer.length,
    sources,
    latency_ms: wallMs,
    wall_ttft_ms: firstContentMs,
    metrics: (final && final.metrics) || {},
    event_types: eventTypes,
    chat_id: (final && final.chatId) || null,
    finalize_error: (final && final.error) || null,
  };
}

function stripThinkWithCount(text) {
  if (!text) return { answer: "", thinkChars: 0 };
  const m = String(text).match(/^\s*<think>([\s\S]*?)<\/think>\s*/i);
  if (m) return { answer: String(text).slice(m[0].length).trim(), thinkChars: m[1].length };
  const m2 = String(text).match(/^\s*<think>([\s\S]*)$/i);
  if (m2) return { answer: "", thinkChars: m2[1].length };
  return { answer: stripThink(text), thinkChars: 0 };
}

module.exports = {
  ROOT,
  DB_PATH,
  envValues,
  httpJson,
  ping,
  workspaceIntegrity,
  clearWorkspaceHistory,
  seedHistory,
  setChatMode,
  streamChat,
  getServerRssMb,
};
