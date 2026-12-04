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

  sdk = new NodeSDK({
    resource: resourceFromAttributes({
      "service.name": resolvedServiceName,
      [SEMRESATTRS_PROJECT_NAME]: projectName,
    }),
    traceExporter: exporter,
  });
  sdk.start();
  tracer = trace.getTracer(resolvedServiceName);
  return sdk;
}

async function withSpan(name, ctx, attributes, fn) {
  if (!tracer) return fn();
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
};
