# 阶段 02：可观测性埋点与 Phoenix 接入

> 所属：[实施计划索引](00-README.md) ｜ 上一阶段：[01 环境构建](01-environment-setup.md) ｜ 下一阶段：[03 数据集构建](03-dataset-construction.md)
> 对应方案：第 9 章 Phase 0（下半）、第 5 章全章、第 4.7 节（指标↔trace 接口契约）
> 目标：让一次 RAG 请求的每个阶段都变成 Phoenix 里可下钻的 span，**且对生产路径零影响**。这是后续所有指标与实验的数据地基。

---

## 前置依赖

- 阶段 01 完成：AnythingLLM 可正常问答，Phoenix 已部署。

## 任务指令

### 1. Tracing 初始化模块（默认关闭）

1. 新增 tracing 初始化模块（建议位置 `server/utils/eval/tracing.js`，最终位置由执行者定），仅当 `EVAL_TRACING_ENABLED=true` 时才初始化 OpenTelemetry SDK 与 OTLP exporter；未启用时不加载任何相关依赖、不产生任何开销。
2. OTEL / OpenInference / Phoenix 相关依赖只加入 devDependencies，不进入生产运行时路径（第 5.3 节）。
3. 提供一个统一的 `withSpan` 风格包装函数：未启用时直接透传执行原函数；启用时负责属性写入、异常记录与 span 收尾。业务代码只允许通过这层包装接入，不得散落手写 span 逻辑。

### 2. 检索链路埋点（包装，不改业务主干）

4. 按第 5.4 节的 span 树完成埋点：`rag.chat` 根 span、`rag.routing`、`embedding.query`、`retrieval.similarity_search`（含 `retrieval.vector_search` 与 `retrieval.rerank` 子 span）、`context.backfill`、`context.assemble`、`llm.generate`。
5. 优先在调用侧用 wrapper 包装 `performSimilaritySearch` 等入口实现；确需进入 `rerankedSimilarityResponse` 内部拿 rerank 前后候选时，改动保持最小且同样走 `withSpan` 包装（第 5.6.2 节）。
6. **按第 5.5 节属性规范打全属性**，尤其以下"少一个就算不出指标"的关键项：
   - 全 span 公共属性：`eval.run_id`、`eval.case_id`、`eval.variant`、`eval.corpus_id`；
   - `retrieval.vector_search` 的 `retrieval.candidates`（**截断前**完整候选与分数）；
   - `retrieval.rerank` 的 `candidates_before/after` 与实际 `search_limit`；
   - `retrieval.similarity_search` 的 `retrieval.selected`（最终 sources）；
   - `context.backfill` 的 `backfilled[]`、`context.assemble` 的 `final_chunk_ids` 与 token 数；
   - `llm.generate` 的模型/温度/prompt 与 completion tokens/TTFT/回答与引用。
7. 对照第 4.7 节"指标 → 数据来源映射表"逐项自查：表里每个指标需要的数据，都必须能在 trace 里取到。

### 3. Harness 级 Tracing（L-c）

8. 为评测执行器预留 `eval.run` 根 span 能力：一次评测运行记录 git commit、数据集版本、语料指纹、variant 列表、评分器版本、硬件信息、依赖锁哈希（第 5.6.3 节）。本阶段只需机制可用，正式使用在阶段 04。

### 4. 脱敏与采样

9. 落实脱敏规则：API Key、用户 token 绝不入 span；长文本可截断或只存 id+score；评测场景采样率固定 100%（第 5.8 节）。

### 5. 最小闭环验证

10. 写一个手动触发脚本，在开启 tracing 的情况下发起一次真实检索问答，在 Phoenix UI 确认完整 span 树可见，并留存一条 trace 截图。
11. 关闭开关后再跑同一问答，确认行为与未埋点版本完全一致（返回值结构、引用、时延无明显变化）。自动化契约测试在阶段 06 补齐，本阶段先人工确认。

## 交付物

- tracing 初始化模块 + `withSpan` 包装 + 检索链路埋点（默认关闭）。
- Phoenix 中一条完整可见的 RAG trace（含截图），可看到 `retrieval.similarity_search` 的耗时与候选。
- 属性覆盖自查记录（对照第 4.7/5.5 节）。

## 完成标准（DoD）

- [ ] Phoenix 中可下钻一次请求的完整 span 树，各阶段耗时、候选、回填、最终上下文、token/TTFT 均可读。
- [ ] `retrieval.candidates` 等"截断前候选"已记录，能支撑 Recall@k / nDCG 计算。
- [ ] `EVAL_TRACING_ENABLED` 未开启时零加载、零行为变化。
- [ ] trace 中无任何密钥/敏感字段。

## 防坑提示

- 只记录最终 `sources` 会导致 nDCG 失真——必须保留精排前/截断前候选（第 5.5 节关键设计点）。
- span 命名一旦启用就不要再改，改名会破坏历史可比性。
- 埋点若改变了返回结构或时延特征，后续所有性能数字都会失真；行为等价是底线。
---

## 任务清单（执行拆分）

> 本阶段按下列 7 个小任务顺序推进，每次只完成一个任务并对照验收点确认。实现细节以 `evals/docs/05-observability-tracing.md` 为准。

**已确认的关键设计决策**

- 埋点侵入边界：允许在 `lance/index.js` 内部加薄 `withSpan`（仅 rerank/vector_search 相关方法），以取截断前候选与 rerank before/after。
- eval 上下文注入：显式参数 `evalContext`，由端点读 `x-eval-*` header 构造后逐层传入（`performSimilaritySearch` 入参含该字段，生产不传）。
- span 树层级：按代码真实嵌套，`embedding.query` 是 `retrieval.similarity_search` 的子 span。
- TTFT：在 `genericOpenAi` 的 `handleStream` 首个 token 处记 `stream.metrics.ttft_ms`，由 `llm.generate` span 读取。
- tracing 依赖仅入 `server` devDependencies；`EVAL_TRACING_ENABLED` 默认关闭，关闭时零加载、零行为变化。

### 任务 1：tracing 骨架（默认关闭）

- [x] 状态：已完成
- 落点：新增 `server/utils/eval/tracing.js`（`initTracing` / `withSpan(name, ctx, attrs, fn)` / `shutdownTracing`）；`server/package.json` devDependencies 加 OTEL/OpenInference 依赖；`server/index.js` 启动调用 `initTracing()`。
- 验收：未设开关时服务正常启动且不加载 OTEL；设 `EVAL_TRACING_ENABLED=true` 时 SDK 正常启动、能向 Phoenix OTLP 端点发 span。
- 验证记录：关闭态 `initTracing()` 返回 null、`require.cache` 中 OTEL/arizeai 模块数为 0；开启态 SDK `start()`/发 span/`shutdown()` 无报错，smoke span 使 `anythingllm-rag-eval` 项目 `traceCount` 由 0 变 1。关键坑：自托管 Phoenix 需用 resource attribute `openinference.project.name` 归类项目，仅靠 OTLP header `arize-project-name` 无效（修复前落 default）。

### 任务 2：eval 上下文参数 + 根 span + 路由 span

- [x] 状态：已完成（关闭态 + 开启态端到端均验证通过）
- 落点：`server/endpoints/chat.js` 两个 stream-chat 路由读 `x-eval-*` header 构造 `evalContext` 传入；`stream.js` 用薄包装开 `rag.chat`（含 4 公共属性），`resolveLLMConnector` 包 `rag.routing`。
- 验收：Phoenix 中可见 `rag.chat` → `rag.routing` 子树，公共属性正确。
- 验证记录：eslint / prettier / `node --check` 全绿；关闭态真实问答 SSE 正常（`textResponseChunk`/`finalizeResponseStream`/`sources` 齐全、无 abort）。开启态（`EVAL_TRACING_ENABLED=true` 临时重启）：Phoenix 中 `rag.chat`(kind=chain, 根) → `rag.routing`(kind=chain, parentId=rag.chat 的 spanId)，两者 attributes 均含 `eval.run_id/case_id/variant/corpus_id` 且取值正确；验证后已切回普通 dev server。

### 任务 3：检索链路埋点

- [x] 状态：已完成（关闭态直通 + 开启逻辑验证通过）
- 落点：`server/utils/chats/stream.js` 用 `withSpan("retrieval.similarity_search")` 包装 `performSimilaritySearch`（写入 `retrieval.selected`）并传 `evalContext`；`server/utils/vectorDbProviders/lance/index.js` 内 `embedding.query`（input.value/model/dim）、`retrieval.vector_search`（截断前 candidates）、`retrieval.rerank`（before/after、search_limit），均走薄 `withSpan`，层级按真实调用嵌套。
- 验收：候选数量、rerank 前后数量与 searchLimit 正确。
- 验证记录：`node --check` + 本地 eslint 通过；临时脚本以 mock 依赖加载真实 `lance/index.js` 跑通两路径——rerank 路径 `search_limit/top_k=50`、截断前 `candidates=50`、`candidates_before=50`、`candidates_after=topN=4`、最终 sources=4，`embedding.model/dim/input.value` 正确；plain 路径无 rerank span、`top_k=4`、candidates=4；关闭态真实 `withSpan` 直通返回原值。相关测试套件 8 suites/97 tests 全绿。真实 Phoenix span 截图留待任务 7 闭环。

### 任务 4：上下文链路埋点

- [x] 状态：已完成（关闭态直通 + 开启逻辑验证通过）
- 落点：`server/utils/chats/stream.js` 用 `withSpan("context.backfill")` 包装 `fillSourceWindow`（写 `context.backfilled[]`、`context.n_docs_target`）；`withSpan("context.assemble")` 包装 `chatPrompt`+`compressMessages`（写 `context.final_chunk_ids`、`context.token_count`，后者用 `LLMPerformanceMonitor.countTokens(messages)`）。`fillSourceWindow` 内新增返回 `backfilled[]`（含 `chunk_id`/`doc_id`/`score`/`turn` 来源轮次，turn=-1 为最近一轮），其余调用方解构不受影响。
- 验收：字段齐全、可算回填污染率与上下文 token。
- 验证记录：`node --check` + 本地 eslint 通过；临时脚本加载真实 `fillSourceWindow`——searchResults=[a]、nDocs=3 时回填 newest/middle，`backfilled`=`[{chunk_id:"newest",turn:-1},{chunk_id:"middle",turn:-2}]` 且含 doc_id/score，窗口已满时 `backfilled=[]`，关闭态 `withSpan` 直通仍含 backfilled；相关套件 8 suites/127 tests 全绿（含 fillSourceWindow 既有 40 用例与 #6228 回归）。`final_chunk_ids` 口径取最终进入上下文的检索/回填 chunk id（pinned/parsed 整篇文档不计 chunk）；若 context 超限触发 cannonball 压缩则为压缩前上界，评测语料 topN 小通常不触发。真实 Phoenix span 截图留待任务 7。

### 任务 5：生成链路埋点

- [ ] 状态：待开始
- 落点：`llm.generate`（model/temperature/prompt_tokens/completion_tokens/output/sources/ttft_ms）；`genericOpenAi` `handleStream` 首 token 记 `ttft_ms`。
- 验收：TTFT、token、回答、引用可在 trace 读取。

### 任务 6：脱敏 / 采样 / 属性自查

- [ ] 状态：待开始
- 落点：长文本截断、密钥过滤、评测 100% 采样；对照第 4.7/5.5 节逐项自查并留存记录。
- 验收：trace 无任何密钥/敏感字段；属性自查表全绿。

### 任务 7：最小闭环验证

- [ ] 状态：待开始
- 落点：手动脚本带 header 发起一次真实检索问答，Phoenix UI 确认完整 span 树并截图；关闭开关重跑同问答做等价对比。
- 验收：DoD 四条全达成，截图与等价对比记录留存。