# 标注 SOP v3（语料生成 / 审计 / 题集抽检 / judge 校准）

> 所属：[阶段 03 正式计划](../../plan/03-dataset-construction.md) ｜ 方案依据：[RAG_EVAL_PLAN.md](../../../RAG_EVAL_PLAN.md) 第 3、6 章 ｜ 更新：2026-12-17
> 适用范围：`corpus-full-v2`（400 篇）+ `formal-v3.0`（200 正式题 + 40 鲁棒性题）
> 相关工具与口径：[`corpus-generation-rules.md`](corpus-generation-rules.md)、[`cluster-ledger-schema.md`](cluster-ledger-schema.md)、[`corpus-v2-source-schema.md`](corpus-v2-source-schema.md)、[`../../schema/schema-v3.md`](../../schema/schema-v3.md)

本 SOP 规定四类人工/代理复核的步骤、抽检比例、通过线和留痕格式。**核心原则：AI 生成 + AI 审计 + 程序校验都不能冒充人工；由助手代做的复核必须如实标注为代理复核（proxy review），不冒充人类双人标注。**

---

## 1. 语料生成 SOP（P2）

### 1.1 流程

1. **冻结 Cluster Ledger**：每领域 10 簇 × 5 篇；先生成账本（实体/数值/版本），跑 `validate_corpus_v2.py --ledger` 0 ERROR 后才允许生成文档。
2. **逐篇生成**：用 `corpus-doc-generate.v1.md` + 账本生成单篇 JSON；输出必须是 `status=ok`（或 `status=error` 时补账本后重生成）。
3. **程序校验**：`validate_corpus_v2.py --ledger ... --docs ...` 0 ERROR；再跑 P2 的领域/重复/渲染校验（数值复算、表格正文一致、跨簇实体冲突、渲染可读性）。
4. **独立 AI 审计**：用 `corpus-doc-audit.v1.md`（只查错不重写）；`verdict=fail` 或任一 `error` 必须修复重生成并重跑步骤 3–4。
5. **批量停审**：每批 20 篇停下审核——人工/代理抽检 ≥3 篇（覆盖四格式），WARN 逐条复核。
6. **全量抽检**：400 篇完成后按领域/格式分层抽检 **≥30%（≥120 篇）**，事实/语义准确率 **≥95%** 才通过。
7. **真实灌库冻结**：一次性灌入 workspace `rag-eval-corpus-full-v2`，生成新 `corpus_id` / chunks / fingerprint / `ingest-report.json`；任何未通过文档不得带病入库。

### 1.2 放量前门禁（建议强制）

先完成 **1 个领域（D1，50 篇）** 走完 1–5 全部质量门，抽检 ≥15 篇且准确率 ≥95%，确认规则与 Prompt 无需修改后再铺其余 7 个领域。任一环节返工先改账本/规则/Prompt，不改已冻结口径来迁就生成结果。

### 1.3 失败处理

| 问题 | 处理 |
|---|---|
| 账本缺字段/冲突 | 生成输出 `status=error` → 补账本 → 重生成该簇受影响文档 |
| 程序校验 ERROR | 修账本或重生成；禁止手改正文绕过程序门 |
| 审计 ERROR | 重生成；同一簇同类错误 ≥2 次 → 暂停该簇，先修规则/Prompt |
| 人工抽检不合格 | 该批全部回炉；抽查发现系统性错误时扩大抽检并重跑审计 |
| 抽检准确率 <95% | 不通过，定位错误类型（实体/数值/日期/版本/重复/合规）后按批返工 |

### 1.4 留痕

每篇保留：生成 JSON（含 `self_check`）、校验报告、审计 JSON、失败重试记录。抽检记录结构：

```json
{
  "batch": "D1-batch-01",
  "sampled_doc_ids": ["d1-001", "..."],
  "reviewer": "proxy-review | human:<name>",
  "reviewed_at": "YYYY-MM-DD",
  "results": [{"doc_id": "d1-001", "fact_semantic_accuracy": "pass|fail", "notes": "..."}],
  "summary": {"sampled": 15, "passed": 15, "accuracy": 1.0}
}
```

---

## 2. 语料审计 SOP

- 审计者必须拿到**账本 + 文档规格 + 生成结果**三样输入，按 `corpus-doc-audit.v1.md` 8 步检查（实体、数值算术、日期与状态码、版本四处一致、唯一性/模板、领域格式、合规、账本外事实）；
- 判定：任一 `error` → `verdict=fail`；只有 `warn` → `pass`，但 WARN 必须记录复核结论；
- 审计只输出 JSON（`issues[]` + `checked` + `summary`），不重写文档；
- 审计 Prompt 与生成 Prompt 应使用独立上下文；生成模型与审计模型/配置改动必须记录在版本清单中。

---

## 3. 题集抽检 SOP（P5/P6）

### 3.1 自动质检先行

1. 题目生成后运行 `validate_questions_v3.py --strict`（需提供 `--knowledge-dir`、`--t7-report`、`--warnings-review`、`--qc-report`、`--duplication-report`），必须：**ERROR = 0、未复核 WARN = 0、去重/模板 ERROR = 0**；
2. 质量门覆盖：结构、证据闭环（key_facts ↔ expected_answer 双向一致）、版本敏感、T7 全语料留痕、T1 范围歧义、T2 关键词重合、T3 跨证据、T5 非拼接、T6 历史依赖/泄题、T7 拒答、T8 目标锁定/干扰真实性、T9 版本对、answer_leak、属性残句；
3. 所有 WARN 必须逐条写入 `--warnings-review`（键：validator 为 `rule|record_id|where`，duplication 为 `rule|doc_id` 或 `rule|a|b`），写明结论后 strict 才会通过；
4. 去重/模板门：近重复题、答案重复、gold 复用计数、题干 3-gram 重复率、6 字前缀占比（阈值见 `schema-v3.md` §5.2）。

### 3.2 人工/代理抽检

- 全量题集完成后做分层抽检 **≥10%**（200 题 → ≥20 题；覆盖 T1–T9、D1–D8 与 T7 五类，含 T7 `near_miss`）；
- 抽检内容：题干是否无歧义/无泄漏、expected_answer 是否正确且覆盖 required key_facts、证据 chunk 是否真实支撑、干扰/版本/历史是否成立；
- 抽检结果必须记录：`doc/question id`、检查结论、复核人（`human:<name>` 或 `proxy-review`）、日期；不把 LLM 自动通过写成人工审核；
- 任何 T7 `near_miss` 必须填写 `near_miss_review`（类别语义复核），由 `validate_questions_v3.py` 强制拦截缺失。

### 3.3 难度校准

按 `difficulty-rubric.md` 四维逐题判定（60 Easy / 100 Medium / 40 Hard = 30%/50%/20%）；先按 rubric 判，再用 P7 校准标注质量，禁止为凑配额反向改 rubric。

---

## 4. judge 校准 SOP

### 4.1 校准集

- 从正式题抽 **10%（20 题）**，分层覆盖 T1–T9 × D1–D8，T7 至少覆盖五类负样本各 1 题；
- 金标流程：**双 LLM 交叉标注 + 人工仲裁**；争议题必须记录正反理由与最终结论；如实报告 LLM–LLM agreement，不冒充人类双人 κ；
- 校准集冻结后 jsonl 记录每题 question_id、source split、标注结果、仲裁结论。

### 4.2 评分器版本

- 题目质量：`judge-question.v1`；答案质量：`judge-answer.v2`（拆分 `GOLD_EVIDENCE_JSON` 与 `RETRIEVED_CONTEXT_JSON`，引用准确率拆分为检索来源支持性/模型显式引用）；
- 温度 = 0、按模型推荐配置；Prompt/model/rubric 任一变更 → 升评分器版本并重跑校准集，不与旧版本混比。

### 4.3 通过标准

- judge 输出 JSON 合法率 100%；
- verdict 与金标一致率、key_fact/key_point 状态一致率达到校准记录中约定的阈值（以实际校准报告为准，不预填数字）；
- 校准报告落盘：`judge-calibration-report.json` + 逐题明细，经人工/代理复核签字。

---

## 5. 角色与如实声明

| 角色 | 职责 |
|---|---|
| 生成执行者（AI） | 按账本与 Prompt 生成语料/题目 |
| 独立审计（AI） | 只查错不重写，输出结构化 issues |
| 程序校验（脚本） | 契约、数值、证据闭合、语义启发式门 |
| 复核者（人/代理） | 抽检、WARN 复核、judge 校准仲裁 |

任何由助手代理完成的“人工抽检/复核”，在报告与记录中使用 `proxy-review` 标识并写明授权来源；**不得写成人类双人标注或人类 κ**。
