let tracer = null;
let sdk = null;

function isTracingEnabled() {
  return process.env.EVAL_TRACING_ENABLED === "true";
}

function evalAttributes(ctx) {
  if (!ctx) return {};
  const attrs = {};
  if (ctx.runId != null) attrs["eval.run_id"] = String(ctx.runId);
  if (ctx.caseId != null) attrs["eval.case_id"] = String(ctx.caseId);
  if (ctx.variant != null) attrs["eval.variant"] = String(ctx.variant);
  if (ctx.corpusId != null) attrs["eval.corpus_id"] = String(ctx.corpusId);
  return attrs;
}

function truncateText(value, maxLength = 512) {
  if (value == null) return value;
  const text = String(value);
  if (text.length <= maxLength) return text;
  return `${text.slice(0, maxLength)}...[truncated ${
    text.length - maxLength
  } chars]`;
}

function buildSampler() {
  const raw = process.env.EVAL_TRACING_SAMPLE_RATE;
  if (raw == null || raw === "") return null;
  const rate = Number.parseFloat(raw);
  if (!Number.isFinite(rate) || rate < 0 || rate >= 1) return null;
  const {
    ParentBasedSampler,
    TraceIdRatioBasedSampler,
  } = require("@opentelemetry/sdk-trace");
  return new ParentBasedSampler({ root: new TraceIdRatioBasedSampler(rate) });
}

function initTracing({ serviceName } = {}) {
  if (!isTracingEnabled()) return null;
  if (sdk) return sdk;

  const { NodeSDK } = require("@opentelemetry/sdk-node");
  const {
    OTLPTraceExporter,
  } = require("@opentelemetry/exporter-trace-otlp-grpc");
  const { resourceFromAttributes } = require("@opentelemetry/resources");
  const {
    SEMRESATTRS_PROJECT_NAME,
  } = require("@arizeai/openinference-semantic-conventions");
  const { trace } = require("@opentelemetry/api");

  const resolvedServiceName =
    serviceName || process.env.OTEL_SERVICE_NAME || "anythingllm-rag-eval";
  const endpoint =
    process.env.PHOENIX_COLLECTOR_ENDPOINT || "http://localhost:4317";
  const projectName =
    process.env.PHOENIX_PROJECT_NAME || "anythingllm-rag-eval";

  const exporter = new OTLPTraceExporter({
    url: endpoint,
    headers: { "arize-project-name": projectName },
  });

  const sampler = buildSampler();
  sdk = new NodeSDK({
    resource: resourceFromAttributes({
      "service.name": resolvedServiceName,
      [SEMRESATTRS_PROJECT_NAME]: projectName,
    }),
    traceExporter: exporter,
    ...(sampler ? { sampler } : {}),
  });
  sdk.start();
  tracer = trace.getTracer(resolvedServiceName);
  return sdk;
}

const NOOP_SPAN = {
  setAttribute() {},
  setStatus() {},
  recordException() {},
  end() {},
};

async function withSpan(name, ctx, attributes, fn) {
  if (!tracer) return fn(NOOP_SPAN);
  return tracer.startActiveSpan(name, async (span) => {
    try {
      const all = { ...evalAttributes(ctx), ...(attributes || {}) };
      for (const [key, value] of Object.entries(all)) {
        if (value === undefined || value === null) continue;
        span.setAttribute(
          key,
          typeof value === "object" ? JSON.stringify(value) : value
        );
      }
      return await fn(span);
    } catch (error) {
      span.recordException(error);
      span.setStatus({ code: 2, message: error?.message });
      throw error;
    } finally {
      span.end();
    }
  });
}

async function shutdownTracing() {
  if (!sdk) return;
  try {
    await sdk.shutdown();
  } finally {
    sdk = null;
    tracer = null;
  }
}

module.exports = {
  initTracing,
  withSpan,
  shutdownTracing,
  isTracingEnabled,
  evalAttributes,
  truncateText,
};
