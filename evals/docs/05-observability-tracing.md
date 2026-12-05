> 所属：[AnythingLLM RAG 评测方案](../README.md) ｜ 上一章：[第 4 章 指标体系（检索 / 生成 / 端到端 / 性能）](04-metrics.md) ｜ 下一章：[第 6 章 评分器（Evaluator）设计与评测方法](06-evaluators.md)

---

## 第 5 章 可观测性与 Trace 设计（含 Arize Phoenix 接入）

> 没有 trace 的评测是"黑箱打分"：只知道分数，不知道为什么。本章的目标是让一次 RAG 请求的**每个阶段**（embed、检索、rerank、回填、组装、生成）都变成 Phoenix 里可点开、可下钻、可与数据集对齐的一条 span，从而既能做归因分析，又能驱动 L4 性能指标。

### 5.1 可观测性的三个层次

| 层次 | 观测对象 | 价值 |
|---|---|---|
| L-a 请求级 Trace | 单个用户请求内部的 span 树（阶段/耗时/输入输出） | 定位"慢在哪、错在哪、召回什么" |
| L-b 评测级 Experiment | 一次批量评测 run（N 题 × 每题一条 trace） | 横向对比版本、聚合指标、看失败样例 |
| L-c Harness 级 Tracing | 评测执行器自身（dataset 加载、调用、评分、上报） | 保证评测过程可复现、可调试（"评测的评测"） |

> 用户提到的 **Coding Harness Tracing** 对应 L-c：把"跑评测的脚本/harness"本身也纳入 trace，使"某次实验的分数"可回溯到"这次实验是怎么跑的、跑在哪个 commit、用了哪套题、哪个依赖版本"。这与 L-a/L-b 一起，构成"从单请求到整轮实验"的完整可观测闭环。

### 5.2 部署 Arize Phoenix（自托管，本地即可）

Phoenix 是开源可自托管的 LLM 可观测与评测平台，一条 Docker 命令即可起：

```bash
docker run -d --name phoenix \
  -p 6006:6006 \
  -p 4317:4317 \
  arizephoenix/phoenix:latest
# UI: http://localhost:6006   OTLP gRPC: 4317   OTLP HTTP: 6006/v1/traces
```

- 项目隔离用 `PHOENIX_PROJECT_NAME`（如 `anythingllm-rag-eval`）。
- 若用 Phoenix Cloud，则设置 `PHOENIX_COLLECTOR_ENDPOINT` 与 `PHOENIX_API_KEY`。
- **说明**：Phoenix 通过标准 **OTLP** 接入，AnythingLLM 只需充当标准 OpenTelemetry 生产者即可，不引入任何 Phoenix 私有协议。

### 5.3 接入架构（OpenInference + OTLP）

```
AnythingLLM(server)                    评测 harness
  │  @opentelemetry/sdk-node              │ 同一 OTEL 上下文
  │  @arizeai/openinference-*             │
  ▼                                       ▼
  OTLP exporter  ────────────────►  Arize Phoenix (local:6006)
                                       ├─ Traces（span 树）
                                       ├─ Datasets（第 3 章题集）
                                       └─ Experiments（评测 run + evaluator 分数）
```

**依赖（新增于评测环境，不进生产依赖树的运行时路径）**：

```
@opentelemetry/api
@opentelemetry/sdk-node
@opentelemetry/exporter-trace-otlp-grpc      # 或 -http
@arizeai/phoenix-otel                         # Phoenix 官方封装（register 自动配置）
@arizeai/openinference-semantic-conventions   # span 属性语义约定
```

> 落地原则（与"最小化改动"一致）：这些依赖放 `devDependencies`，tracing 初始化被 `EVAL_TRACING_ENABLED` 环境变量包裹，**默认关闭**，生产路径零影响。埋点通过"包装函数"实现，不侵入业务逻辑主体。

### 5.4 Span 树与命名规范

一次 RAG 聊天请求的标准 span 树（`span.kind` 采用 OpenInference 语义约定）：

```
rag.chat                                  [CHAIN]   根 span，一次请求
├─ rag.routing                            [CHAIN]   模型路由/连接器解析
├─ embedding.query                        [EMBEDDING]  query → 向量
├─ retrieval.similarity_search            [RETRIEVER]  performSimilaritySearch 整体
│   ├─ retrieval.vector_search            [RETRIEVER]  LanceDB cosine top-k
│   └─ retrieval.rerank                   [RERANKER]   CrossEncoder 精排
├─ context.backfill                       [CHAIN]   fillSourceWindow
├─ context.assemble                       [CHAIN]   chatPrompt + compressMessages
└─ llm.generate                           [LLM]     LLM 调用（含 TTFT/token）
```

命名规则：`<域>.<动作>`，全小写、点分隔、稳定不随实现细节乱改（改名会破坏历史可比性）。

### 5.5 Span 属性字段规范（关键）

每个 span 都必须带足够"能算第 4 章指标"的属性。约定如下（`*` 为必填）：

| Span | 属性 | 类型 | 说明 |
|---|---|---|---|
| 全部 | `eval.run_id`* | string | 本次评测 run 唯一标识（贯穿整个 trace 树，用于按 run 聚合） |
| 全部 | `eval.case_id`* | string | 对应题集 `id`，用于 join gold 答案 |
| 全部 | `eval.variant`* | string | 被测版本标识（如 `baseline` / `rerank-on` / `topn-8`），第 7 章对比核心维度 |
| 全部 | `eval.corpus_id`* | string | 语料指纹（第 3 章） |
| `embedding.query` | `input.value`* | string | 原始 query |
| `embedding.query` | `embedding.model`* | string | 引擎/模型名 |
| `embedding.query` | `embedding.dim` | int | 向量维度 |
| `retrieval.vector_search` | `retrieval.top_k`* | int | 请求的 k |
| `retrieval.vector_search` | `retrieval.threshold`* | float | 阈值 |
| `retrieval.vector_search` | `retrieval.candidates`* | json[] | 原始候选：`[{chunk_id, doc_id, score, rank}]` |
| `retrieval.rerank` | `rerank.model`* | string | rerank 模型 |
| `retrieval.rerank` | `retrieval.search_limit`* | int | searchLimit 实际值 |
| `retrieval.rerank` | `retrieval.candidates_before` / `after`* | json[] | rerank 前候选集 + rerank 后顺序（含 rerank_score） |
| `retrieval.similarity_search` | `retrieval.selected`* | json[] | 最终返回 sources（含 id/score/text 摘要） |
| `context.backfill` | `context.backfilled`* | json[] | 回填注入的 chunk（id + 来源轮次） |
| `context.backfill` | `context.n_docs_target` | int | nDocs 目标 |
| `context.assemble` | `context.final_chunk_ids`* | json[] | 最终进入模型的 chunk id 列表 |
| `context.assemble` | `context.token_count`* | int | 上下文 token 数 |
| `llm.generate` | `llm.model`* / `llm.temperature`* | string/float | 生成配置 |
| `llm.generate` | `llm.prompt_tokens` / `completion_tokens`* | int | token 成本 |
| `llm.generate` | `output.value`* | string | 最终回答（脱敏后） |
| `llm.generate` | `llm.ttft_ms`* | int | 首 token 时延 |
| `llm.generate` | `output.sources`* | json[] | 引用列表 |

> **关键设计点**：`retrieval.vector_search.retrieval.candidates` 与 `retrieval.rerank.candidates_before/after` 是"能算 L1 指标（Recall@k、nDCG）"的前提——它们保留了**截断前/精排前的完整候选与分数**，而最终 `sources` 只有 topN。仅记录 `sources` 会导致 nDCG 失真（看不到未入选的相关 chunk 落在哪个位置）。

### 5.6 埋点实现方案（最小侵入、可开关）

#### 5.6.1 tracing 初始化（评测环境专用）

`server/utils/eval/tracing.js`（新增，示意）：

```js
// 仅在 EVAL_TRACING_ENABLED=true 时启用；生产默认不加载
let tracer = null;
function initTracing({ serviceName = "anythingllm-rag-eval" } = {}) {
  if (process.env.EVAL_TRACING_ENABLED !== "true") return null;
  const { NodeSDK } = require("@opentelemetry/sdk-node");
  const { OTLPTraceExporter } = require("@opentelemetry/exporter-trace-otlp-grpc");
  const sdk = new NodeSDK({
    serviceName,
    traceExporter: new OTLPTraceExporter({
      url: process.env.PHOENIX_COLLECTOR_ENDPOINT || "http://localhost:4317",
    }),
  });
  sdk.start();
  tracer = require("@opentelemetry/api").trace.getTracer(serviceName);
  return sdk;
}

// 统一包装：withSpan(name, attrs, fn)
async function withSpan(name, attributes, fn) {
  if (!tracer) return fn(); // 未开启则直通，零开销
  return tracer.startActiveSpan(name, async (span) => {
    try {
      for (const [k, v] of Object.entries(attributes || {})) span.setAttribute(k, v);
      const out = await fn(span);       // 允许 fn 在过程中追加属性
      return out;
    } catch (e) {
      span.recordException(e);
      span.setStatus({ code: 2 });
      throw e;
    } finally {
      span.end();
    }
  });
}
module.exports = { initTracing, withSpan };
```

#### 5.6.2 在检索链路埋点（包装而非改业务）

最省侵入的方式是"包一层"：在 `VectorDb` 拿到实例后，用 wrapper 包 `performSimilaritySearch`，在内部记录候选。示意（伪代码，落在评测分支的一个薄适配层，不改动 `lance/index.js` 主体）：

```js
// 包装 performSimilaritySearch，捕获 candidates / selected
async function tracedSimilaritySearch(vectorDb, params, ctx) {
  return withSpan("retrieval.similarity_search", {
    "eval.run_id": ctx.runId, "eval.case_id": ctx.caseId, "eval.variant": ctx.variant,
    "retrieval.top_k": params.topN, "retrieval.threshold": params.similarityThreshold,
  }, async (span) => {
    const res = await vectorDb.performSimilaritySearch(params);
    span.setAttribute("retrieval.selected", JSON.stringify(
      (res.sources || []).map((s, i) => ({ chunk_id: s.id, doc_id: s.docId, score: s.score, rank: i }))
    ));
    return res;
  });
}
```

> 若要拿到"rerank 前候选"，可在 `rerankedSimilarityResponse` 内用同一 `withSpan("retrieval.rerank", …)` 包住 `reranker.rerank(...)`，记录 `candidates_before/after`。这类改动应在评测分支内完成，并用单测保护（见第 8 章）。

#### 5.6.3 Harness 级 Tracing（L-c）

评测脚本每次运行 `run_experiment` 时，开一个根 span `eval.run`，属性含：`git.commit`、`dataset.version`、`corpus.fingerprint`、`variants[]`、`evaluator_versions`、机器信息（CPU/内存）、依赖锁哈希。这样"某个分数"永远能回溯到"哪套代码 + 哪套题 + 哪个环境"。这是"评测可复现性"的工程抓手，也是简历里能讲出深度的点。

### 5.7 Phoenix Experiment：把题集变成可对比的 run

Phoenix 的 Experiment 机制天然适配"跑题集 + 评分"：

1. **Dataset**：把第 3 章 JSONL 上传为 Phoenix Dataset（每行一个 example）。
2. **Task（被测系统适配器）**：一个函数，输入 example 的 `question`，调用 AnythingLLM 的聊天接口（或直接调用 `streamChatWithWorkspace`），返回 `{answer, sources, retrieved_chunks, latency}`。**关键**：该函数在 trace 上下文内执行，因此每题自动生成一条 L-a 的 span 树，并挂在本次 Experiment 的 run 下。
3. **Evaluators（评分器）**：第 6 章定义的打分函数（如 faithfulness、context_recall、correctness），Phoenix 会对每个 example 跑 evaluator 并将分数写回 Experiment。
4. **对比**：不同 `variant` 各跑一个 Experiment，Phoenix 支持并排对比得分分布与逐题 diff。

伪代码：

```js
const { Client } = require("@arizeai/phoenix-client");
const phoenix = new Client({ baseUrl: "http://localhost:6006" });
const dataset = await phoenix.datasets.getDataset({ datasetName: "rag-eval-v1" });

await phoenix.experiments.runExperiment({
  dataset, experimentName: "rerank-on__commit-b01447",
  task: async (example) => {
    // 调用被测系统，trace 自动产生
    return await callAnythingLLMChat({
      question: example.input.question,
      chatMode: example.input.chat_mode,
      variant: "rerank-on",
    });
  },
  evaluators: [faithfulness, contextRecall, correctness], // 第 6 章
});
```

> 具体 API 以 `@arizeai/phoenix-client` 官方文档为准；这里给出的是"数据集→任务→评分→对比"的标准范式，面试时讲解的是范式而非 API 拼写。

### 5.8 隐私、脱敏、采样与留存

企业级评测必须处理数据合规：

| 事项 | 做法 |
|---|---|
| 脱敏 | 文档全文/回答在 span 中可截断（如只存前 512 字）或存哈希；敏感字段（API Key、用户 token）**绝不入 span** |
| 采样 | 生产可 `EVAL_TRACING_SAMPLE_RATE` 采样（如 10%）；评测必须 100% 采样（否则指标失真） |
| 留存 | Phoenix 本地默认存 SQLite；正式评测归档到对象存储，保留 raw trace 便于复现 |
| 隔离 | 评测环境独立 project（`PHOENIX_PROJECT_NAME`），不与线上 trace 混 |
| 成本 | trace 本身有存储成本；大语料时对 `candidates` 只存 id+score，不存全文 |

### 5.9 端到端 Trace 示例（一次"开启 rerank 的多跳题"）

```
rag.chat                          [CHAIN]  1.82s  case=t2-0003 variant=rerank-on
├─ rag.routing                    [CHAIN]  0.05s
├─ embedding.query                [EMBEDDING] 0.09s  model=Xenova/bge-small-zh-v1.5 dim=512
├─ retrieval.similarity_search    [RETRIEVER] 0.91s top_k=4 threshold=0.25
│   ├─ retrieval.vector_search    [RETRIEVER] 0.11s  candidates=24 (searchLimit=24)
│   └─ retrieval.rerank           [RERANKER]  0.78s  model=ms-marco-MiniLM-L-6-v2 before=21 after=4
├─ context.backfill               [CHAIN]  0.002s backfilled=1 (from turn -2)
├─ context.assemble               [CHAIN]  0.03s  final_chunk_ids=[a,b,c,d,e] tokens=1840
└─ llm.generate                   [LLM]    0.74s  ttft=320ms prompt_tokens=1902 completion_tokens=210
```

从这条 trace 可直接读出：
- rerank 是主要耗时（0.78s / 1.82s ≈ 43%），且把 21 个候选精排到 4 个 → 这是第 7 章"rerank 成本 vs 收益"的直接证据来源。
- 回填注入了 1 个历史 chunk → 用于算"回填污染率"，验证 T2/T5 是否被旧文档带偏。
- 最终 5 个 chunk 进模型（4 检索 + 1 回填）→ Context Recall 的输入。

