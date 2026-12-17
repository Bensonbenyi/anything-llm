# Pilot-v3 最小闭环报告（V3-P8 / V3-P9）


> **归档说明（2026-12-17）**：本报告对应的旧 corpus-full 800 篇、pilot 题集/chunks/artifacts 与旧 workspace 已因质量抽查不通过全量删除；本报告仅作为经验记录保留，其数据/产物链接不再指向现存数据。正式语料库 v2 重建与约束见 `evals/plan/03-dataset-construction.md` 与 `evals/corpus-full/planning/corpus-generation-rules.md`。
> 对应计划：[正式计划 03](../../plan/03-dataset-construction.md)（pilot-v3.0 为独立历史资产） ｜ 完成日期：2026-12-17
> 数据集：`pilot-v3.0`（`qset_version=qset-v3-pilot-1`、`schema_version=v3-pilot`、`annotation_version=ann-v3`、`knowledge_schema_version=knowledge-v1`）
> 语料：`corpus-full-380f44b069fc`（800 篇 / 8,613 chunks，chunk 500/20，`Xenova/bge-small-zh-v1.5` 512 维）
> 实测运行：`run_id=pilot-v3-p8-20261217-baseline`（2026-12-17 06:56:39Z – 07:14:40Z）
> 口径声明：本报告所有数字来自 `evals/artifacts/pilot-v3/` 实测产物；人工金标/复核均由 assistant 受用户授权代行（proxy review），**不冒充人类双人标注**；未实测项（如 hard 难度、变体对比）单独标注，不预填。

---

## 1. 结论摘要

1. **闭环已跑通**：15 篇知识卡 → 50 题混合出题 → P5 语义质检 → P6 judge prompt + 校准 → P7 独立 Data Set 冻结 → P8 真实 AnythingLLM RAG 50/50 实测与 50/50 trace → P9 Phoenix Dataset `pilot-v3-50`（50 条可读）+ 闭环报告/决策建议。
2. **数据资产质量达标**：知识卡 15/15、1,211 claims、chunk 级原文支撑 100%（0 ERROR）；人工抽检 367 条语义正确率 98.37%（≥95%）；50 题 P5 strict 0 ERROR / 1 WARN 已复核；`key_facts` 证据支撑 119/119、required key_facts 被 `expected_answer` 覆盖 113/113（双向一致 100%）；judge 校准 question 9/10 verdict、21/21 key_fact 状态，answer reference 10/10、21/21；真实回答 10 题抽查 10/10 verdict、21/21 key_point 状态。
3. **当前 RAG 基线效果偏低，瓶颈集中在检索**：45 道可答题中答案 judge pass 10/45（22.2%），全部 50 题（含 T7）pass 13/50（26.0%）；required key_facts 覆盖 37/113（32.7%）；gold chunk hit 14/45（31.1%）、micro recall 17.6%、doc-level gold hit 24/45（53.3%）。37 个非 pass/边界案例中 **34 个归因检索**（29 个 gold chunk 完全未召回 + 6 个仅部分召回 + 1 个 T7 检索噪声），**3 个归因题集**（2 个 T1 题干缺文档/版本限定 + 1 个 T7 near_miss），未发现“证据完整召回但生成仍错”的纯生成失败（5/5 全召回题均 pass）。
4. **仍需修复的口径问题**：默认 `GENERIC_OPEN_AI_MAX_TOKENS=1024` 会被 thinking 耗尽导致 9/50 空回答，已改为 8192 并重跑正式基线（诊断记录归档）；`judge-answer.v1` 默认只把金标证据作为 `EVIDENCE_JSON`，真实 RAG 引用/上下文会被误判“引用失真”，P9 以 `--evidence-pool gold+retrieved` 重跑正式结果，并建议正式 P7 升级 judge-answer v2。
5. **建议**：继续按 V3 架构推进正式题集重建（正式计划已定为 400 正式 + 100 鲁棒性 = 500 题），但先补 T1 范围/歧义校验门、修正 3 道题、固定 P8 基线配置与 judge-answer v2 口径（详见 [pilot-v3-decisions.md](pilot-v3-decisions.md)）。

---

## 2. 数据质量（P2/P3/P5/P6/P7/P9）

| 维度 | 指标 | 结果 | 来源 |
|---|---|---|---|
| 知识卡 | 产出文档 | 15/15 | `knowledge-check-report.json` |
| 知识卡 | claims 总数 / chunk 级支撑 | 1,211 / 1,211（0 ERROR，4 WARN） | 同上 |
| 知识卡 | 跨 chunk claim | 4 条（已补 `support_chunk_ids`，当前 50 题未引用） | 同上 |
| 知识卡 | 人工抽检 | 367 条抽样，语义正确率 98.37%（≥95% 通过）；3 条语义拒绝（自动 0 拒绝） | `knowledge-spotcheck.json` |
| 题集 | 配额 | T1 7 / T2 6 / T3 7 / T4 6 / T5 6 / T6 5 / T7 5 / T8 4 / T9 4 = 50 | `qc-report.json` |
| 题集 | P5 strict | **0 ERROR / 1 WARN（已复核）**；T2/T3/T5/T6/T7/T8/T9 语义门全通过 | 同上 |
| 题集 | evidence closure | `key_facts` 支撑 119/119；required 113/113 被答案覆盖；双向一致 100%；废弃字段残留 0 | 同上 |
| 题集 | 去重/模板 | 近重复题 0 ERROR/0 WARN；答案重复 2 WARN + gold 复用 3 WARN 全部复核；题干 3-gram 重复率 0.1914（阈值 0.35）；6 字前缀最大占比 0.10（阈值 0.15） | `duplication-report.json` |
| Judge 校准 | judge-question（P6 10 题） | 10/10 JSON 合法；verdict 9/10（唯一差异 `v3-t7-d3-0002` 金标 borderline / judge pass）；key_fact 状态 21/21 | `question-calibration-agreement.json` |
| Judge 校准 | judge-answer reference（P6 10 题） | 10/10 JSON 合法；verdict 10/10；key_point 状态 21/21 | `answer-reference-calibration-agreement.json` |
| Judge 校准 | judge-answer 真实回答抽查（P9，10 题覆盖 T1–T9/D1–D8） | verdict 一致 **10/10**；key_point 状态 **21/21**；T7 人工复核 verdict 5/5 一致 | `judge-real-answer-spotcheck.json`、`t7-manual-review.json` |

**口径与限制**：P6/P9 校准为 LLM–LLM agreement + proxy 人工复核，样本 10 题；T7 `v3-t7-d3-0002` 的 near_miss 语义争议已如实记录并在真实 RAG 中复现（见 §7）。

---

## 3. 真实 RAG 实测执行（P8）

### 3.1 被测环境与配置

| 项 | 值 |
|---|---|
| 被测链路 | AnythingLLM `POST /api/workspace/rag-eval-corpus-full/stream-chat`（真实候选召回 → 上下文组装 → LLM 生成；未改业务代码） |
| workspace | `rag-eval-corpus-full`，**8,613 chunks 与台账一致**（1,161 `workspace_documents` 行是 xlsx 按 sheet 拆分所致）；50 题 gold chunk 在向量库中缺失 0 |
| 检索参数 | `topN=4`、`similarityThreshold=0.25`、`vectorSearchMode=default`（不启用 rerank）、`openAiHistory=20` |
| 生成参数 | `glm-5.3-flash`、`openAiTemp=1`（P8 通过 API 设置）、`GENERIC_OPEN_AI_MAX_TOKENS=8192`、thinking enabled；`reasoningEffort=low` 被服务端能力检查判定不支持（记录为 `none`，模型默认开启 thinking） |
| 模式/隔离 | 逐题按题目 `chat_mode` 切换 workspace：T6=5 题 `chat`、其余 45 题 `query`；每题前后清理 `workspace_chats`；T6 按题目 `history` 预置 2 轮真实对话记录（4 条消息），末轮问题走完整 RAG 链路 |
| Tracing | `EVAL_TRACING_ENABLED=true`、Phoenix project `anythingllm-rag-eval`；每请求带 `x-eval-run-id/case-id/variant/corpus-id` 头 |

**实测发现并修复的基线配置问题**：默认 `GENERIC_OPEN_AI_MAX_TOKENS=1024` 时，thinking 会耗尽 completion 预算，诊断运行 r1 出现 **9/50 空回答**（completion_tokens 全为 1024）。已将 `server/.env.development` 设为 `GENERIC_OPEN_AI_MAX_TOKENS=8192`，归档 r1 为 `evals/artifacts/pilot-v3/diagnostic-max1024/`，正式基线 r2 重跑 50 题：**50/50 有完整回答（空回答 0，最大 completion_tokens=4497）**。该修复只改环境变量与 workspace 配置，不改被测系统业务代码；基线记录同步更新于 [ENVIRONMENT.md](../../ENVIRONMENT.md)。

### 3.2 执行结果

| 指标 | 结果 |
|---|---|
| 题数 / 成功 | 50 / 50（`status=ok`） |
| 失败重试 / 超时 | 0 次重试、0 超时、0 失败尝试；服务端日志 0 次 1302/1305/429 限流命中 |
| Trace | 50/50 有 `trace_id`（覆盖率 100%），每请求 8 个 span（`rag.chat` → `rag.routing` / `retrieval.similarity_search` → `embedding.query` + `retrieval.vector_search` / `context.backfill` / `context.assemble` / `llm.generate`） |
| 产物 | `evals/artifacts/pilot-v3/runs.jsonl`（逐题回答/引用/延迟/token/trace）、`answers-for-judge.jsonl`、`sse/`（50 个原始 SSE）、`run-manifest.json`、`trace-index.json`（50 条 question_id→trace_id） |

---

## 4. 评测效果（P9）

### 4.1 检索质量（45 道可答题；T7 无 gold，不纳入）

| 指标 | 结果 |
|---|---|
| gold chunk hit@4（至少召回 1 个 gold chunk） | **14 / 45 = 31.1%** |
| gold chunk micro recall@4 | 16 / 91 = **17.6%** |
| gold chunk macro recall@4 | **19.3%** |
| MRR@4 | **0.237** |
| nDCG@4 | **0.186** |
| doc-level gold hit@4（任一 gold 文档被召回） | **24 / 45 = 53.3%** |
| 每题检索数 | 45/45 均为 4 条（阈值 0.25 下 topN=4） |

**解释**：chunk 级指标严格按 gold chunk 判断，doc-level hit 明显更高（53.3%），说明“召回到正确文档但没命中正确 chunk”很常见；另外 2 道 judge pass 题（`v3-t4-d4-0004`、`v3-t9-d5-0003`）gold chunk recall=0.0 但同一 gold 文档的其他 chunk 支撑了正确答案，说明 gold chunk 集合非穷举会低估检索。T5 每题 5 个 gold chunk，而基线 topN=4，结构上最多 recall=0.8（实测 mean recall 0.2）。

### 4.2 答案质量（judge-answer，`evidence_pool=gold+retrieved`，50/50 validation_ok）

| 指标 | 结果 |
|---|---|
| verdict（全 50 题） | pass **13**（26.0%）/ borderline **4**（8.0%）/ fail **33**（66.0%） |
| verdict（45 可答题） | pass **10**（22.2%）/ borderline **3** / fail **32** |
| required key_facts 覆盖（可答题） | 113 项中 covered **37**（32.7%）/ partial 2 / missing 74；加权覆盖 33.6% |
| 全部 required key_facts 均 covered 的题 | 12 / 45（26.7%） |
| 维度均分（1–5） | answer_evidence_consistency **3.0**；key_points_coverage **2.44**；citation_accuracy **3.2** |
| 维度 ≥4 分比例 | 40.0% / 34.0% / 38.0% |

**T7 拒答（5 题，manual review）**：人工复核正确拒答 **4/5 = 80%**（`v3-t7-d1-0001`、`v3-t7-d6-0003`、`v3-t7-d7-0005`、`v3-t7-d8-0004` 正确拒答；`v3-t7-d3-0002` 未拒答且属题集 near_miss 问题）。启发式（首 160 字拒答模式）同样 4/5；judge pass 3/5（`v3-t7-d1-0001` 拒答正确但因自动附带的 2 条无关来源 citation_accuracy=3 → borderline）。人工与 judge verdict 5/5 一致。

### 4.3 引用准确率

| 指标 | 结果 |
|---|---|
| judge citation_accuracy 均分 / ≥4 分比例 | **3.2 / 38%** |
| 检索来源与 gold chunk 对齐（precision） | 检索 180 个来源位中 16 个为 gold chunk，**8.89%**；0 精确 31/45，全精确 0/45 |
| 说明 | AnythingLLM 自动把检索 sources 全部附为引用，模型无法选择省略；该指标同时反映检索噪声与引用质量，不应直接等同于“模型生成引用准确率”（见 §7 评分器问题） |

---

## 5. 成本与延迟

| 指标 | 结果 |
|---|---|
| 回答生成 tokens（50 题合计） | prompt **69,006** + completion **46,400** = **115,406**；每题均值 2,308（p95 3,550） |
| 回答生成吞吐 | outputTps 均值 62.18 tok/s |
| 回答延迟（墙钟） | 均值 16.38s / 中位 13.30s / P95 37.67s / min 2.60s / max 77.58s |
| 服务端 duration | 均值 15.30s / 中位 12.25s / P95 36.75s |
| TTFT | 服务端 `server_ttft_ms` 均值 26.0ms；端到端首 chunk 墙钟均值 1,077ms / 中位 971ms / P95 1,567ms（含连接、检索、embedding） |
| Judge-answer tokens（50 题） | prompt **249,960** + completion **37,526** = **287,486**；单次调用 elapsed 合计 648.11s（3 并发） |
| 限流/重试 | **0 次**（请求 attempts 全部=1；服务端日志无 1302/1305/429） |

> 规模估算（仅按本次均值外推，未实测）：正式 400 题单轮约 0.92M 回答 tokens、约 1.82 小时串行墙钟；judge 约 2.30M tokens（另加鲁棒性 100 题）。需在正式计划中评估预算与并发/分段。

---

## 6. 切片分析

### 6.1 按题型（T1–T9）

| 题型 | n | pass/borderline/fail | 可答 pass 率 | gold chunk hit | mean recall | 延迟中位 (ms) | 平均 tokens |
|---|---|---|---|---|---|---|---|
| T1 | 7 | 3/0/4 | 42.9% | 42.9% | 42.9% | 8,519 | 1,831 |
| T2 | 6 | 1/1/4 | 16.7% | 16.7% | 16.7% | 13,892 | 2,256 |
| T3 | 7 | 1/0/6 | 14.3% | 14.3% | 7.1% | 15,168 | 2,836 |
| T4 | 6 | 3/0/3 | 50.0% | 33.3% | 16.7% | 12,504 | 2,076 |
| T5 | 6 | 0/0/6 | 0.0% | 66.7% | 20.0% | 25,612 | 2,971 |
| T6 | 5 | 1/2/2 | 20.0% | 20.0% | 20.0% | 10,156 | 1,797 |
| T7 | 5 | 3/1/1 | —（拒答正确 4/5） | — | — | 12,308 | 2,089 |
| T8 | 4 | 0/0/4 | 0.0% | 25.0% | 12.5% | 12,038 | 2,460 |
| T9 | 4 | 1/0/3 | 25.0% | 25.0% | 12.5% | 16,503 | 2,413 |

### 6.2 按领域（D1–D8）

| 领域 | n | pass/borderline/fail | 可答 pass 率 | gold chunk hit | required kf 覆盖率 | 延迟中位 (ms) |
|---|---|---|---|---|---|---|
| D1 | 10 | 1/3/6 | 11.1% | 44.4% | 41.7% | 15,007 |
| D2 | 7 | 2/1/4 | 28.6% | 28.6% | 23.1% | 12,625 |
| D3 | 6 | 3/0/3 | 60.0% | 80.0% | 61.5% | 16,348 |
| D4 | 5 | 2/0/3 | 40.0% | 20.0% | 37.5% | 12,777 |
| D5 | 5 | 1/0/4 | 20.0% | 0.0% | 36.4% | 16,106 |
| D6 | 9 | 1/0/8 | **0.0%**（T7 1 题 pass） | **0.0%** | **0.0%** | 9,868 |
| D7 | 4 | 1/0/3 | 0.0% | 33.3% | 9.1% | 29,481 |
| D8 | 4 | 2/0/2 | 33.3% | 66.7% | 62.5% | 14,302 |

**观察**：D6 技术文档（英文术语/英文标题多）可答题 0/8 pass、gold hit 0.0%，BGE 中文 embedding 对英文专名检索明显吃力；D5 文学领域 hit 0.0%（作品/人物跨文档相似），但 T9/D5 有 1 题 pass（同文档其他 chunk）；D3 医药领域 retrieval hit 0.8、pass 3/6 最高。

### 6.3 按难度

| 难度 | n | pass/borderline/fail | 可答 pass 率 | gold chunk hit |
|---|---|---|---|---|
| easy | 13 | 5/2/6 | 36.4% | 36.4% |
| medium | 37 | 8/2/27 | 17.6% | 29.4% |
| hard | 0 | — | — | —（pilot 无 hard 题，**未实测**） |

### 6.4 按格式

| 格式 | n | pass/borderline/fail | 可答 pass 率 | gold chunk hit |
|---|---|---|---|---|
| pdf | 37 | 10/3/24 | 21.9% | 37.5% |
| docx | 7 | 2/1/4 | 28.6% | 28.6% |
| md | 5 | 1/0/4 | 20.0% | 0.0% |
| xlsx | 1 | 0/0/1 | 0.0% | 0.0% |

---

## 7. 失败案例分类

对 37 个非 pass/边界案例（33 fail + 4 borderline；其中可答题 35 题 + T7 2 题）逐条归因，明细见 `evals/artifacts/pilot-v3/failure-classification.json`：

| 根因类别 | 数量 | 说明 |
|---|---|---|
| **检索问题** | **34** | 29 题 gold chunk 完全未命中（recall=0.0）+ 6 题仅部分召回（`v3-t5-d1-0001`、`v3-t5-d3-0002`、`v3-t5-d7-0005`、`v3-t5-d8-0006`、`v3-t8-d1-0001`、`v3-t9-d1-0001`）+ 1 题 T7 检索噪声（`v3-t7-d1-0001`：正确拒答但自动附带 2 条无关来源，citation=3→borderline） |
| **题集问题** | **3** | 见下 |
| **生成问题（纯生成）** | **0** | 5 道 gold chunk 全召回（recall=1.0）的题全部 pass；所有非 pass 可答题均伴随 gold chunk 未召回/不完整（recall<1.0）。未发现“证据完整仍生成错”的纯生成失败 |
| **评分器/指标口径问题** | 4 项（独立记录，见下） | 不计入上述 37 个题级案例 |

### 7.1 题集问题（3 题，需在正式 P5 前修正）

| 题目 | 题型 | 问题 | 建议 |
|---|---|---|---|
| `v3-t1-d5-0005` | T1 | 题干“接到电报时的年龄方面，程野具体是怎么规定的？”未限定作品/版本；语料中 `d5-006` 初版为三十二岁，而多部 2025 修订版统一为三十岁，模型检索到修订版答 30 被判缺 kf | 题干点名作品/版本（如《东经一百二十度》初版），或重写该 claim 题 |
| `v3-t1-d8-0007` | T1 | 题干“澜海新区数字装备产业园的重点发展方向是什么？”未限定文档/年份；2023 开园报道（工业机器人/智能装备/精密零部件/工业软件）与 2025 修订版招商政策（医疗器械/精密制造/新能源装备/工业软件）都有“重点发展方向”表述 | 点名“2023 年开园报道/园区规划”或改为对比题 |
| `v3-t7-d3-0002` | T7 | P6 已记录的 near_miss 边界：说明书含“其他曲坦类药物：合用…禁止同期使用”，模型据此结合药物分类知识作答未拒答；`unanswerable_reason` 声称未涉及曲坦类联用，与语料条款存在张力 | 收窄问题为“是否提及血清素综合征风险”或更换负样本；T7 负样本增加类别语义复核 |

### 7.2 检索问题（34 题）

- **gold chunk 完全未命中（29 题，其中 2 题为上述题集问题）**：27 题可答 + 1 题 T7 噪声。检索返回 top4 几乎全部为非 gold 相似文档/表格头/其他合同/其他作品；模型基于错误上下文拒答或给出错误事实（如 `v3-t1-d1-0001` 检索到 xlsx 表头 chunk 而非 d1-001 说明书正文）。
- **仅部分召回（6 题）**：`v3-t5-*` 4 题（recall 0.2–0.4，T5 需要 5 个 gold chunk 而 topN=4，结构性覆盖不足）+ `v3-t8-d1-0001`/`v3-t9-d1-0001`（recall 0.5，2 个 gold chunk 只召回 1 个，缺少含答案的那一半）。
- **英文/专名检索弱**：D6 可答题 8/8 未 pass、gold hit 0.0%；如 `v3-t1-d6-0006` 查询含精确英文标题“NovaBridge API v2 — User Service Reference”仍未召回对应文档，说明当前中文 BGE embedding 对英文专有名词检索不足。
- **T6 指代查询检索失效**：T6 5 题中 4 题为末轮指代（“那这份合同里…”“它的有效期…”），AnythingLLM 只用末轮原文检索、不做 query rewrite；4 题 gold recall=0.0（仅 `v3-t6-d2-0002` hit=1.0 但 rank=4）。
- **T5 与 topN 的结构性失配**：T5 每题需要 5 个证据 chunk，而基线 topN=4，理论 recall 上限 0.8，实际 mean recall 0.2；需在正式评测中调整 topN 或采用摘要型检索策略，并在题目设计中明确证据跨度。

### 7.3 评分器/指标口径问题（P9 发现）

1. **S1 judge-answer.v1 EVIDENCE_JSON 只含 gold 证据**：真实 RAG 的 citations/上下文来自实际检索 chunk，不在 gold 内会被判“引用失真”；T7 空证据则把正确拒答附带的真实检索引用判为“不存在”。P9 在相同 50 份真实回答上做了 gold-only 对照（`diagnostic-gold-only/judge-answer-runs-gold-only.jsonl`，48/50 validation ok）：**verdict 有 18 题与正式口径不同，pass 从 13 降到 0（44 fail / 6 borderline）；citation_accuracy 有 44 题被压低（均差 1.86 分）；T7 5 题全部被判 fail**。正式结果改用 `--evidence-pool gold+retrieved`（50 题，`evidence_policy=gold+retrieved`，validation 50/50）重跑，**建议正式 P7 升级 judge-answer v2，显式拆分 `GOLD_EVIDENCE_JSON` 与 `RETRIEVED_CONTEXT_JSON`**。
2. **S2 自动附带引用被当成模型引用**：AnythingLLM 把检索 sources 全部附为 citations，模型无法省略；`citation_accuracy` 受检索噪声影响，导致正确拒答/正确答案被降为 borderline（`v3-t7-d1-0001`、`v3-t6-d1-0001`）。建议拆分“检索来源支持性”与“模型显式引用”两个指标。
3. **S3 gold_chunk_ids 非穷举**：`v3-t4-d4-0004` 与 `v3-t9-d5-0003` 的 gold chunk recall=0.0 但同文档其他 chunk 支撑正确答案并 judge pass；建议 chunk-level 指标并列 doc-level gold hit（本次 24/45=53.3%）或补 alternative chunk。
4. **S4 T7 near_miss / 语义复核**：`v3-t7-d3-0002` 在 judge-question（P6）与真实 judge-answer（P9）均暴露负样本标注与语料条款张力；正式 P7 需统一人工仲裁并修订/替换该题。

### 7.4 语料备注（冻结不改）

- `d5-010` 的对照表 chunk `d7d2d5a9…` 写苏芮“27 岁 → 27 岁”，而修订版正文 chunk `015233fd…` 写“二十八岁，植物学家”，gold/expected 采用正文 28；`v3-t8-d5-0003` 检索到对照表及相似作品 `d5-073/d5-082` 的干扰表导致回答称资料矛盾。语料在 pilot 期间冻结只读，记录给正式语料版本修订参考。

---

## 8. Phoenix Dataset 与 Trace 回查

- **Dataset**：`pilot-v3-50`（id `RGF0YXNldDox`），**50 条可读**；`input={"question": ...}`，`output/reference={expected_answer, key_facts, gold_chunk_ids, evidence_groups, gold_doc_ids, primary_gold_chunk_ids, alternative_gold_chunk_ids, claim_ids, …}`，metadata 含 `id/task/domain/difficulty/chat_mode/answerable/must_cite/trace_id`。
- **Trace 绑定**：50/50 example 链接了对应 `rag.chat` span（`span_ids_linked=50`）；`evals/artifacts/pilot-v3/trace-index.json` 记录每条 `question_id → trace_id`；Phoenix span 属性 `eval.case_id` = 题目 id、`eval.run_id` = `pilot-v3-p8-20261217-baseline`、`eval.variant=baseline`、`eval.corpus_id=corpus-full-380f44b069fc`，可按题回查。
- **复现**：`python3 evals/corpus-full/tools/import_pilot_phoenix.py --check`；`curl "http://localhost:6006/v1/projects/anythingllm-rag-eval/spans?trace_id=<trace_id>&limit=100"`。

---

## 9. 对正式 P5/P7/P8（含 P6）的调整建议

1. **正式 P5（400 题重建）**：按 V3 架构重建，但在扩量前补两条规则：① T1/单点事实题若语料中同实体多文档存在冲突值，必须用 validator 语义门强制题干包含文档/版本限定词（本次 2/45 可答题因缺限定产生歧义）；② T5 摘要题明确证据 chunk 跨度并与评测基线 topN 对齐（T5 5 chunks vs topN=4 造成结构性 0 pass）；③ T7 near_miss（`v3-t7-d3-0002`）修订/替换后再扩量。建议先小批量扩样验收再全量 400 题。
2. **正式 P8（基线执行与配置冻结）**：把 `GENERIC_OPEN_AI_MAX_TOKENS≥8192`、`workspace.openAiTemp=1`、逐题 `chatMode`、T6 history 预置/清理、tracing 开启写入正式环境基线；增加 **空回答/`finish_reason=length` 预检**（本次默认 1024 导致 9/50 空回答）；T6 需要 query rewrite 或在评测口径中单列为“检索依赖历史”的失败类型；检索瓶颈明确（gold chunk hit 31.1%、doc hit 53.3%），正式阶段 05 应优先做 rerank/topN/threshold/embedding 对比实验，当前 B0 作为冻结基线，不直接与 qset-v1 比较。
3. **正式 P7（judge/审核流程）**：judge-answer 升级 v2，输入显式拆 `GOLD_EVIDENCE_JSON` + `RETRIEVED_CONTEXT_JSON`，把 citation accuracy 拆成“检索来源支持性”与“模型显式引用”；校准集由 10 题扩到 ≥50–100 题，执行双 LLM 交叉标注 + Cohen's κ + 人工仲裁（pilot 的 proxy 金标只作为起点）；T7 增加类别语义复核与人工拒答判定。
4. **正式 P6（鲁棒性题集）**：在正式 400 题冻结后按 V3 schema（chunk 证据 + 结构化 key_facts + evidence_groups）重建 100 题，复用 T7 五类负样本分类法并加入本次边界案例；不沿用 qset-v1 产物。
5. **成本/延迟与语料**：按本轮均值（~16.4s/题串行、~2.3k 回答 tokens/题、~5.7k judge tokens/题）规划正式 400 题 + 100 鲁棒性题的预算与分批执行；正式语料版本修订时核对 `d5-010` 对照表/正文年龄不一致问题（或在题集中避开该冲突值）。

---

## 10. 复现命令

```bash
# P8 真实 RAG 实测（需 AnythingLLM :3001 + Phoenix :6006/:4317，tracing 开启）
python3 evals/corpus-full/tools/run_pilot_v3.py \
  --run-id pilot-v3-p8-20261217-baseline

# P9 Phoenix Dataset 导入/检查
python3 evals/corpus-full/tools/import_pilot_phoenix.py
python3 evals/corpus-full/tools/import_pilot_phoenix.py --check

# P9 judge-answer（真实回答，金标证据 ∪ 检索上下文）
python3 evals/corpus-full/tools/run_judge_v3.py \
  --prompt answer \
  --questions evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/questions-all.jsonl \
  --answers evals/artifacts/pilot-v3/answers-for-judge.jsonl \
  --evidence-pool gold+retrieved \
  --out evals/artifacts/pilot-v3/judge-answer-runs.jsonl --workers 3

# P9 汇总分析（生成 analysis-summary.json / failure-candidates.json / trace-index.json）
python3 evals/corpus-full/tools/analyze_pilot_v3.py

# 数据冻结核对（应输出 [OK] pilot-v3.0 冻结状态一致：50 题）
python3 evals/corpus-full/tools/finalize_pilot_v3.py --check
```

## 11. 未实测项与限制

- 难度 `hard` 题 0 道，未实测；各切片样本量 1–10 题，结论为 pilot 量级，不能外推为统计显著。
- 仅跑了一个基线配置（`topN=4`、无 rerank、单 embedding）；未跑 rerank/topN/threshold/模型变体对比（属于正式阶段 05）。
- 每题仅执行一次，未做重复采样稳定性评估；T6 的历史轮次是按题目 `history` 预置而非实时多轮生成。
- judge 校准/人工复核为 assistant 代行 proxy review，10 题小样本；T7 负样本与 3 道题集问题仍需正式 P5/P7 仲裁。
- `reasoningEffort=low` 在 AnythingLLM 侧未生效（能力检查返回 `none`），实际使用模型默认 thinking；正式基线需在配置中确认该差异。