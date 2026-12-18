"use strict";

const fs = require("fs");
const path = require("path");
const crypto = require("crypto");

const ROOT = path.resolve(__dirname, "../../..");
const DEFAULT_ENV_FILE = path.join(ROOT, "server/.env.development");
const DEFAULT_CACHE_DIR = path.join(ROOT, "evals/artifacts/p4-judge-cache");
const RETRYABLE_HTTP = new Set([429, 500, 502, 503, 504]);
const RETRYABLE_CODES = new Set([1302, 1305]);

function loadEnvFile(file = DEFAULT_ENV_FILE) {
  const values = {};
  if (!fs.existsSync(file)) return values;
  for (const rawLine of fs.readFileSync(file, "utf8").split(/\r?\n/)) {
    let line = rawLine.trim();
    if (!line || line.startsWith("#") || !line.includes("=")) continue;
    const idx = line.indexOf("=");
    let key = line.slice(0, idx).trim();
    if (key.startsWith("export ")) key = key.slice(7).trim();
    let value = line.slice(idx + 1).trim();
    // 去掉未加引号的行尾注释（仅空格+#）与成对引号
    if (
      (value.startsWith("'") && value.includes("'", 1)) ||
      (value.startsWith('"') && value.includes('"', 1))
    ) {
      const quote = value[0];
      const end = value.indexOf(quote, 1);
      value = value.slice(1, end);
    } else {
      const hash = value.indexOf(" #");
      if (hash >= 0) value = value.slice(0, hash).trim();
    }
    values[key] = value;
  }
  return values;
}

function extractJson(text) {
  if (typeof text !== "string" || !text.trim()) throw new Error("judge 返回内容为空");
  const cleaned = text.trim().replace(/^\s*<think>[\s\S]*?<\/think>\s*/i, "");
  try {
    const direct = JSON.parse(cleaned);
    if (direct && typeof direct === "object" && !Array.isArray(direct)) return direct;
  } catch (_) {
    // continue
  }
  const start = cleaned.indexOf("{");
  const end = cleaned.lastIndexOf("}");
  if (start >= 0 && end > start) {
    try {
      const parsed = JSON.parse(cleaned.slice(start, end + 1));
      if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) return parsed;
    } catch (err) {
      throw new Error(`judge 输出不是合法 JSON: ${err.message}; 原文前300字: ${cleaned.slice(0, 300)}`);
    }
  }
  throw new Error(`judge 输出中未找到 JSON 对象: ${cleaned.slice(0, 300)}`);
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

class JudgeClient {
  constructor(options = {}) {
    const env = loadEnvFile(options.envFile || DEFAULT_ENV_FILE);
    this.apiKey =
      options.apiKey ||
      env.GENERIC_OPEN_AI_API_KEY ||
      process.env.GENERIC_OPEN_AI_API_KEY;
    if (!this.apiKey) throw new Error("未找到 API key（GENERIC_OPEN_AI_API_KEY）");
    this.baseUrl = (
      options.baseUrl ||
      env.GENERIC_OPEN_AI_BASE_PATH ||
      process.env.GENERIC_OPEN_AI_BASE_PATH ||
      "https://open.bigmodel.cn/api/paas/v4"
    ).replace(/\/+$/, "");
    // 方案 6.4：judge 模型必须 ≠ 被测生成模型（generation=glm-5.3-flash）
    this.model =
      options.model ||
      process.env.EVAL_JUDGE_MODEL ||
      env.EVAL_JUDGE_MODEL ||
      "glm-4-flash";
    this.temperature = 0;
    this.timeoutMs = options.timeoutMs || 180000;
    this.maxRetries = options.maxRetries ?? 4;
    this.cacheEnabled = options.cacheEnabled !== false;
    this.cacheDir = options.cacheDir || DEFAULT_CACHE_DIR;
    if (this.cacheEnabled) fs.mkdirSync(this.cacheDir, { recursive: true });
    this.callLog = [];
  }

  cachePath(payload) {
    const material = JSON.stringify({ model: payload.model, messages: payload.messages, temperature: payload.temperature, response_format: payload.response_format, max_tokens: payload.max_tokens });
    const hash = crypto.createHash("sha256").update(material).digest("hex");
    return path.join(this.cacheDir, `${hash}.json`);
  }

  async chat(payload, { useCache = true } = {}) {
    const cachePath = this.cachePath(payload);
    if (this.cacheEnabled && useCache && fs.existsSync(cachePath)) {
      const cached = JSON.parse(fs.readFileSync(cachePath, "utf8"));
      this.callLog.push({ ...cached.meta, cached: true });
      return { response: cached.response, meta: { ...cached.meta, cached: true } };
    }
    let attempt = 0;
    let lastErr = null;
    while (attempt <= this.maxRetries) {
      attempt += 1;
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), this.timeoutMs);
      const started = Date.now();
      try {
        const res = await fetch(`${this.baseUrl}/chat/completions`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${this.apiKey}`,
            Accept: "application/json",
          },
          body: JSON.stringify(payload),
          signal: controller.signal,
        });
        const text = await res.text();
        let json = null;
        try { json = JSON.parse(text); } catch (_) { /* keep null */ }
        if (!res.ok) {
          const code = json?.error?.code ?? json?.code;
          const retryable = RETRYABLE_HTTP.has(res.status) || RETRYABLE_CODES.has(Number(code));
          const err = new Error(`HTTP ${res.status} code=${code}: ${text.slice(0, 300)}`);
          if (retryable) { lastErr = err; } else { throw err; }
        } else {
          const meta = {
            model: payload.model,
            temperature: payload.temperature,
            elapsed_ms: Date.now() - started,
            usage: json.usage || {},
            finish_reason: json?.choices?.[0]?.finish_reason ?? null,
            cache_key: path.basename(cachePath, ".json"),
            cached: false,
            created_at: new Date().toISOString(),
          };
          if (this.cacheEnabled) {
            fs.writeFileSync(cachePath, JSON.stringify({ meta, request: payload, response: json }, null, 2));
          }
          this.callLog.push(meta);
          return { response: json, meta };
        }
      } catch (err) {
        if (err.name === "AbortError") lastErr = new Error(`judge 请求超时（${this.timeoutMs}ms）`);
        else if (/^HTTP \d+/.test(err.message)) throw err;
        else lastErr = err;
      } finally {
        clearTimeout(timer);
      }
      const delay = Math.min(30000, 1500 * 2 ** attempt) + Math.floor(Math.random() * 500);
      await sleep(delay);
    }
    throw lastErr || new Error("judge 调用失败");
  }

  async chatJson(messages, { maxTokens = 4096, useCache = true } = {}) {
    const payload = {
      model: this.model,
      messages,
      temperature: this.temperature,
      response_format: { type: "json_object" },
      max_tokens: maxTokens,
    };
    const { response, meta } = await this.chat(payload, { useCache });
    const choice = (response.choices || [])[0] || {};
    let content = choice.message?.content ?? "";
    if (Array.isArray(content)) {
      content = content.map((p) => (typeof p === "string" ? p : p.text || "")).join("");
    }
    return { json: extractJson(content), raw: content, meta };
  }
}

module.exports = { JudgeClient, loadEnvFile, extractJson, DEFAULT_ENV_FILE, ROOT };
