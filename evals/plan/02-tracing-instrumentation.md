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