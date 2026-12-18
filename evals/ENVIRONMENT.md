# RAG 评测环境清单（Environment Manifest）

> 所属：[阶段 01 环境构建](plan/01-environment-setup.md) ｜ 生成时间：2026-12-04
> 性质：**冻结基线记录**。任何字段变更（模型、温度、依赖、commit）= 新基线，需重走对齐与受影响实验。
> 本文件内容将作为属性写入每次实验的 `eval.run` 根 span（见方案 5.6.3）。
>
> **2026-12-17 V3-P8 实测经验补充（pilot-v3.0；旧语料/旧 artifacts 已删除）**
> - 历史 pilot 基线配置（经验保留，供正式语料 v2 基线参考）：`topN=4`、`similarityThreshold=0.25`、`vectorSearchMode=default`、`openAiHistory=20`；请求时设 `openAiTemp=1`，按题目 `chat_mode` 逐题切换 `chatMode`（T6=chat，其余=query）；每题前后清空 `workspace_chats`，T6 按题目 `history` 预置 2 轮历史。
> - `server/.env.development` 已新增 `GENERIC_OPEN_AI_MAX_TOKENS=8192`（经验：默认 1024 时 thinking 耗尽输出预算导致 9/50 空回答；正式基线运行前必须预检空回答与 `finish_reason=length`）。
> - tracing：`EVAL_TRACING_ENABLED=true`、`PHOENIX_PROJECT_NAME=anythingllm-rag-eval`；请求体 `reasoningEffort=low` 被服务端能力检查判为不支持（记录为 `none`），模型默认 thinking 仍开启。
> - 旧 corpus-full 800 篇、旧 workspace `rag-eval-corpus-full`、pilot 数据集与 artifacts 已于 2026-12-17 全量删除；正式语料库 v2 重建按 `evals/plan/03-dataset-construction.md` 与 `evals/corpus-full/planning/corpus-generation-rules.md` 执行。

---

## 1. 硬件与操作系统

| 项 | 值 |
|---|---|
| 机型 | MacBook Air (M1, 2020) |
| CPU | Apple M1，8 核（4 性能 + 4 能效） |
| 内存 | 8 GB（无独立 GPU） |
| macOS | 26.3.1 |
| Node | v24.14.0（仓库要求 ≥18.12.1） |
| Docker | 29.2.1 |

**含义**：本地 Ollama 跑 LLM 基线不可行（内存上限 + 性能污染 + 地板效应），被测 LLM 与 judge 走云端。

## 2. 代码与依赖指纹

| 项 | 值 |
|---|---|
| git commit | `b01447009150507ae0cfd1304e3492fcaf2a92d8` |
| 分支 | `feat/eval`（个人 Fork 评测分支，所有评测改动仅留此分支） |
| server/yarn.lock md5 | `d2d827284b08ffecd28ba8f54326dbe7` |
| 数据库 | SQLite `server/storage/anythingllm.db`（2026-12-04 全新重置：users/workspaces/chats 均 0 起步） |
| 向量库 | LanceDB 本地（仓库默认，`VECTOR_DB` 未设置 → 兜底 lance） |

## 3. 模型供给（四席位定案）

| 席位 | 定案 | 接入方式 | 状态 |
|---|---|---|---|
| ① 被测 chat LLM | **glm-5.3-flash** | `LLM_PROVIDER=generic-openai`，basePath `https://open.bigmodel.cn/api/paas/v4` | 已实测（RAG 问答 2 轮成功） |
| ② LLM-judge | **glm-4-flash**（≠ 被测模型） | harness 直连同一 OpenAI 兼容端点（`temperature=0`、`response_format=json_object`） | 阶段 04 已冻结：prompt `judge-rag.v1` / rubric `rag-semantic-v1`；20 题校准 verdict κ=1.0、key_fact κ=0.9305、整体 Spearman=0.849（见 `evals/reports/judge-calibration.md` 与 `evals/evaluators/judge-version.json`） |
| ③ embedding | **Xenova/bge-small-zh-v1.5**（中文专用 BGE，本地 ONNX，512 维，chunkSize=500 字符） | native embedder（已在 `native/constants.js` 注册；queryPrefix=中文检索指令“为这个句子生成表示以用于检索相关文章：”，passage 不加前缀） | 已实测（白皮书 3 chunks；余弦相似度 0.59~0.75，较英文模型约翻倍） |
| ④ rerank | **Xenova/ms-marco-MiniLM-L-6-v2**（本地 ONNX，NativeEmbeddingReranker 默认） | 内置，vectorSearchMode=rerank 时启用 | 已实测（rerank 问答 1 轮成功） |

本地模型缓存目录（CI 复用）：`server/storage/models/Xenova/`
- `bge-small-zh-v1.5/`（23 MB，含 onnx/model_quantized.onnx）← **当前基线 embedder**
- `all-MiniLM-L6-v2/`（23 MB，旧基线英文模型，保留供“换 embedding”对比实验）
- `ms-marco-MiniLM-L-6-v2/`（23 MB，rerank）

> **基线变更（2026-12-04）**：embedding 由 `all-MiniLM-L6-v2`（英文）→ `bge-small-zh-v1.5`（中文专用）。原因：英文模型对中文语料区分度差、相似度挤在 0.3x 且贴近 0.25 阈值，会掩盖其他参数实验的差异（地板效应）。变更后须重建向量库（已执行：删 workspace → 重建 → 重灌），旧向量作废；旧阶段基准产物已随旧语料/产物清理删除。

## 4. 温度基线

- **当前状态**：workspace `openAiTemp=null` → `resolveTemperature` 返回 undefined → **请求不含 temperature 参数**，实际生效智谱服务端默认。
- **约束事实**：智谱 OpenAI 兼容接口 temperature 区间为 **(0,1) 开区间，0 不适用**（官方文档明确）；glm-5.3-flash 官方推荐 `temperature: 1`。
- **阶段 04 冻结决策**：
  - 生成：沿用 dataset-version 冻结配置 `temperature=1.0`（glm-5.3-flash 官方推荐值；workspace `openAiTemp=null` 时请求省略温度参数，服务端默认即推荐值；harness 不裁剪 thinking）；
  - judge：`temperature=0`（glm-4-flash，独立端点调用，prompt/rubric/模型版本冻结于 `evals/evaluators/judge-version.json`）。
  - 温度敏感性候选（0.01 vs 1）未在本阶段扩大为独立实验，原因是正式题集 `dataset-version.json` 已把生成模型/配置绑定为 `temperature=1.0`，任何温度变更都属于新基线/新 variant（阶段 05 单变量实验再评估）；此处如实记录未执行独立温度扫描。
- harness 配置面：`--judge-model` / `EVAL_JUDGE_MODEL` 控制 judge 模型（默认 glm-4-flash）；被测生成模型由 `GENERIC_OPEN_AI_MODEL_PREF` 固定为 glm-5.3-flash。

## 5. 思考内容行为（glm-5.3-flash 实测）

- thinking 无法关闭（`thinking.type` 仅支持 enabled）。
- **实测**：响应含 `reasoning_content`（本次 273 字符）；经 AnythingLLM `handleDefaultStreamResponseV2` 以 ASCII think 标签（字节序列 60,116,104,105,110,107,62，即左尖括号+t+h+i+n+k+右尖括号）包裹拼入正文开头，最终回答 = think 块 + 正文（机器验证：openTag 位于 0，closeTag 位于 265，见基准 JSON）。
- usage 含 `completion_tokens_details.reasoning_tokens`（思考 token 单独计数、计费）。
- **评测对策**（harness 侧，不改被测系统）：评分前剥离前导 think 块；TTFT 归因以 think 块结束点切分"思考期/正文期"。
- 阶段 01/02 基准留档已随旧语料/产物清理删除；截断/思考块处理规则保留在 harness 工具中。

### 5.1 引用与相似度字段语义（消除歧义）

- **chunk 引用标识 = `vectorId`**：sources 里的 `id`（LanceDB 的 id 列，UUID 形如 `ab2ee173-...`）。`chunkSource` **不是** chunk 标识——它是外部来源 URL 字段，仅 `link://`/`youtube://` 抓取的文档才有值，本地上传文件恒为空，**空不代表未引用 chunk**。
- **vectorId → 完整 chunk 文本映射**：由 `evals/datasets/<corpus_id>/chunks.jsonl` 提供（旧 01-chunk-map 已清理）。
- **`score` 是余弦相似度，不是质量得分**：AnythingLLM 内部字段名为 `score`，值是 `distanceToSimilarity(cosine_distance) = 1 - distance`，即检索相似度。为消除“score=得分”的歧义，评测资产统一记为 `cosine_similarity`。**rerank 模式下该字段会被 CrossEncoder 的 `rerank_score` 替换，rerank on/off 两 variant 不可直接比较此字段**（实测同一文档集：default 模式 cosine_similarity≈0.59~0.75，rerank 模式同字段显示为 rerank_score≈0.99，量纲完全不同）。

## 6. Phoenix（可观测后端）

| 项 | 值 |
|---|---|
| 实例 | 复用本机 Docker 容器 `phoenix`（`arizephoenix/phoenix:latest`，volume `phoenix_data`） |
| UI | http://localhost:6006（200 验证通过） |
| OTLP | 127.0.0.1:4317（TCP 连通验证通过） |
| 评测 project | `anythingllm-rag-eval`（已创建；与既有 `claude-code`、`default` 项目隔离） |
| 阶段 04 Experiment | 数据集 `formal-v3-formal-200`（200 题）/ `formal-v3-robustness`（40 题）；Experiment 名称 `baseline__formal-v3-formal-200__20261218` 等，写回 evaluations + 每题 trace_id 关联 |
| 持久化 | Docker volume `phoenix_data`（容器重启不丢）；阶段 04 产物索引见 `evals/reports/baseline-formal-200.md` 与 `evals/artifacts/p4/*/phoenix-sync.json` |

## 7. 关键环境变量（仅名称，值一律不入库不入 trace）

`LLM_PROVIDER`、`GENERIC_OPEN_AI_BASE_PATH`、`GENERIC_OPEN_AI_MODEL_PREF`、`GENERIC_OPEN_AI_MODEL_TOKEN_LIMIT`、`GENERIC_OPEN_AI_API_KEY`（值存于 `server/.env.development`，已被 server/.gitignore 忽略）、`DISABLE_TELEMETRY=true`（评测实例零遥测外发，日志已验证）。

API 限流：智谱按**账户×模型的并发数**限制（无固定 RPM 数字，账户实际额度见 bigmodel.cn 控制台 rate-limits 页）；错误码 1302（账户触顶）→ 降并发，1305（平台过载）→ 退避重试。harness 串行调用天然规避 1302。

## 8. 数据外发结论（方案 10.2 两问）

1. **成本可承受**：glm-5.3-flash 定价为 GLM-5.3 的 1/10（限时 1/20）；评测调用量（题集 × 实验轮 × judge 2~3 次/题）量级下成本可控。已实测两轮 RAG 问答正常返回。
2. **数据允许外发**：评测语料为**自建虚构内容**（阶段 03 扩展为多领域虚构语料集，种子为 `evals/corpus/guanlan-rag-whitepaper.md`；真实领域+虚构内容，无 PII、无真实企业数据、无第三方 license）→ chat/judge 外发合规。embedding 与 rerank 全本地 ONNX，语料文本不出域。trace 中禁止出现 API key 与密钥值（已遵守）。

## 9. 评测隔离规则

1. **workspace 隔离**：所有评测工作区命名前缀 `rag-eval-`（当前基线 `rag-eval-baseline`），与日常使用工作区物理区分。
2. **每轮可清空重建**：评测轮开始前/结束后通过 API 序列清场——
   - 删除 workspace（`DELETE /api/workspace/:slug`）连带删除其向量库分片与 workspace_documents；
   - 文档池残留（`custom-documents/`）与 collector 产物按需清理；
   - 重建后语料重灌走真实摄取链路（保留 chunk 指纹校验，见阶段 05 Step 3）。
3. **Phoenix 隔离**：仅写入 project `anythingllm-rag-eval`（OTLP header 指定），实验横向对比靠 Experiment 区分，不触碰本机其他 project。
4. **代码隔离**：评测代码全部在 `feat/eval` 分支；被测系统改动（阶段 05 代码级优化）在独立分支，评测代码不混入。
5. **环境隔离**：评测执行期间独占本机（性能指标采集时关闭无关高负载进程，见 7.4 纪律）。

## 10. 已知坑与观察点（实施实测沉淀）

| # | 现象 | 处置 |
|---|---|---|
| K1 | dotenv 对重复 key **取最后一行**：`server/.env.development` 原 150 行 `LLM_PROVIDER='zai'` 覆盖了 13 行 generic-openai，首轮问答实际走了 ZAiLLM+glm-4.7 | zai 段已注释（带 EVAL NOTE），教训：改 env 后必须核实实际生效 provider（看 finalizeResponseStream metrics） |
| K2 | nodemon 只监听 js/mjs/json，**改 .env.development 不会重启 server** | 改 env 后手动重启进程，再验证 /api/ping |
| K3 | 单用户模式下 API 免鉴权（validatedRequest 直接放行） | harness 可直接走 HTTP API；将来若开多用户需改用 API key |
| K4 | 新 workspace 默认 `chatMode=automatic`，HTTP SSE 问答会被切到 agent websocket | 评测 workspace 固定 `chatMode=chat`（基线）与 `query`（对比实验） |
| K5 | workspace `openAiTemp=null` 时 temperature 参数整体省略（非传 0） | 见第 4 节温度决策 |
| K6 | sources 随**首个** textResponseChunk 下发，不在 finalize 事件 | harness 解析 SSE 时从首个内容 chunk 取 sources |
| K7 | 全量 jest 有 WebsiteDepth flaky（仓库既有现象，net::ERR_CONNECTION_REFUSED 竞态） | 与评测无关，忽略 |
| K8 | 默认英文 embedding `all-MiniLM-L6-v2` 对中文语料区分度差（相似度挤在 0.3x、贴近 0.25 阈值），会掩盖其他参数实验的差异 | **已换成 `bge-small-zh-v1.5`**（中文专用，相似度升至 0.59~0.75）；同时 chunkSize 从 1000 降到 500（bge 512-token 窗口，避免中文长块被截断） |
| K9 | `embeddingMaxChunkLength` 实际决定摄入时的默认 chunkSize（`determineMaxChunkSize` 默认取它），并非编码期截断 | 换 embedding 模型时必须同步校准该值（本次 bge=500），否则中文长块超模型窗口 |

## 11. 复现速查

```bash
# 启动（两个终端）
cd server && yarn dev        # :3001
cd collector && yarn dev     # :8888

# 健康检查
curl -s localhost:3001/api/ping          # {"online":true}

# 重置数据库（清场）
yarn prisma:reset && yarn prisma:seed

# RAG 基准问答（SSE 留档）
curl -s -N -X POST localhost:3001/api/workspace/rag-eval-baseline/stream-chat \
  -H "Content-Type: application/json" \
  -d '{"message":"…"}' > run.sse
```

## 12. 交付物索引

- 当前生效：计划与规则见 `evals/plan/`、`RAG_EVAL_PLAN.md`、`evals/corpus-full/planning/`、`evals/corpus-full/prompts/`；工具见 `evals/corpus-full/tools/`；schema 见 `evals/schema/`。
- 旧 corpus-full 800 篇、pilot 数据、旧 artifacts 与旧 workspace 已于 2026-12-17 清理；正式语料库 v2 重建后生成新的本地数据与 `corpus_id`。