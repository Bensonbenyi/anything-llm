# Pilot-v3 闭环后续决策清单（V3-P9）


> **归档说明（2026-12-17）**：本报告对应的旧 corpus-full 800 篇、pilot 题集/chunks/artifacts 与旧 workspace 已因质量抽查不通过全量删除；本报告仅作为经验记录保留，其数据/产物链接不再指向现存数据。正式语料库 v2 重建与约束见 `evals/plan/03-dataset-construction.md` 与 `evals/corpus-full/planning/corpus-generation-rules.md`。
> 对应闭环报告：[pilot-v3-closure.md](pilot-v3-closure.md) ｜ 日期：2026-12-17
> 用途：把 pilot-v3.0 实测结论转成正式 P5/P6/P7/P8 需要拍板的事项。每项给出证据、选项与建议；**以下建议已于 2026-12-17 吸收进 [正式计划 03](../../plan/03-dataset-construction.md)**（400 正式 + 100 鲁棒性、V3 口径、judge-answer v2、T1 范围门等），本文保留为决策依据记录。

---

## 决策 1：是否按 V3 新架构重建正式题集（正式 P5；现已定 400 正式 + 100 鲁棒性）

**证据**
- 数据资产质量达标：知识卡 15/15、1,211 claims chunk 级支撑 0 ERROR，人工抽检 98.37%；P5 strict 0 ERROR/1 WARN 已复核；`key_facts` 与 `expected_answer` 双向一致 100%；去重/模板多样性达标。
- 但真实 RAG 暴露 3 道题集缺陷：`v3-t1-d5-0005`、`v3-t1-d8-0007`（T1 模板题缺文档/版本限定，多文档冲突值导致歧义）与 `v3-t7-d3-0002`（T7 near_miss 边界）；另有 T5 5-chunk 证据与基线 topN=4 的结构性失配（T5 0/6 pass）。

**选项**
- A. 直接按 V3 架构全量重建正式题集；
- B. **先小批量扩样验证（补 T1 限定门 + 修正 3 题）再全量生成**；
- C. 暂不重建，先解决检索/基线问题。

**建议：B（有条件通过；正式计划已定为 400 正式 + 100 鲁棒性 = 500 题）**
在正式 P5 的 validator 增加 T1/单点事实题“同实体多文档冲突值必须限定文档或版本”的语义门；修正/替换 3 道 pilot 已知问题题；T5 明确证据跨度并与评测 topN 对齐；先小批量扩样通过 P5 strict 与人工抽检（≥95%）后再全量生成 400 题。pilot 题不并入正式 400 题配额。

---

## 决策 2：正式 P7 审核流程与 judge 版本（正式 P6/P7）

**证据**
- P6 校准：judge-question verdict 9/10、key_fact 21/21；judge-answer reference 10/10、21/21；P9 真实回答 10 题抽查 10/10 verdict、21/21 key_point，T7 人工拒答判定 4/5（1 例题集问题）。
- 发现 judge-answer v1 输入契约缺口：只给 gold 证据时，真实 RAG 检索引用被判“引用失真”，T7 正确拒答因空证据被扣 citation；P9 用 `evidence_pool=gold+retrieved` 重跑后结果恢复可解释。
- 发现 AnythingLLM 自动附带全部检索 sources，`citation_accuracy` 混入检索噪声（正确拒答/全要点答案被判 borderline）。
- 校准集仅 10 题、金标为 assistant proxy，非人类双人。

**选项**
- A. 沿用 judge-question.v1 / judge-answer.v1，只做 10 题校准；
- B. **升级 judge-answer v2（显式拆分 gold evidence 与 retrieved context、拆分检索引用与模型显式引用），把校准集扩到 ≥50–100 题，执行双 LLM 交叉标注 κ + 人工仲裁**；
- C. 只在最终报告前做一次人工抽检，不扩校准集。

**建议：B**
- `judge-answer.v2` 输入：`QUESTION_JSON` + `GOLD_EVIDENCE_JSON`（正确性/key_facts）+ `RETRIEVED_CONTEXT_JSON`（忠实度/引用核验）+ `MODEL_ANSWER_JSON`；`citation_accuracy` 拆为“检索来源支持性”与“模型显式引用准确性”；T7 单独走拒答规则。
- prompt/rubric/model 任一变更即升评分器版本并重跑校准集；正式 P7 校准集至少 50 题（覆盖 T1–T9、D1–D8），金标采用“双 LLM 交叉标注 + 人工仲裁”，pilot 的 10 题作为起点保留。
- 全量题集流程：P5 全量 validator strict + 10% 分层人工抽检（≥100 题）+ 争议题仲裁，不把 LLM 自动通过冒充人工审核。

---

## 决策 3：P6 鲁棒性题集重建方式

**证据**
- pilot 明确不产出鲁棒性题；`qset-v1` 已删除；T7 五类负样本（absolute/near_miss/temporal/out_of_scope/entity_absent）在 pilot 已验证结构可用，但 near_miss `v3-t7-d3-0002` 暴露类别语义标注边界。

**选项**
- A. 沿用旧生成器重建 100 题鲁棒性题；
- B. **在正式 400 题冻结后，按 V3 schema（chunk 级证据 + 结构化 key_facts + evidence_groups + 无 quote）用 V3 生成/校验管线重建 100 题鲁棒性题，并复用 T7 五类负样本与类别语义复核**；
- C. 并入正式 400 题一起生成。

**建议：B（保持独立分批）**
正式 400 题冻结后再生成 100 题鲁棒性题；T7 每类负样本保留全语料检索留痕 + 人工/双 LLM 类别语义复核；为 T6/多轮、T8/干扰、版本冲突补充与本次 pilot 对应的回归反例；不沿用 `qset-v1` 任何产物，不与 pilot 题混用版本号。

---

## 决策 4：正式 P8 基线口径与检索优化策略

**证据**
- 基线配置：`topN=4`、`threshold=0.25`、`vectorSearchMode=default`、无 rerank、`glm-5.3-flash`、`max_tokens=8192`、`openAiTemp=1`、T6=chat/其余 query、T6 按 history 预置。
- 实测：45 可答题 gold chunk hit 31.1%、doc hit 53.3%、micro recall 17.6%；pass 10/45（22.2%）；34/37 非 pass/边界案例归因检索；D6 英文专名 0/8 可答 pass，T5 6 题 0 pass（5 chunks vs topN=4），T6 4/5 指代题检索失效。
- 默认 `max_tokens=1024` 曾导致 9/50 空回答，改 8192 后 50/50 完整回答。

**选项**
- A. **冻结当前 B0 作为正式基线，同时将 rerank/topN/embedding/query rewrite 作为阶段 05 单变量对比实验**；
- B. 先调检索参数（如 rerank=on、topN=8、threshold）再冻结新基线；
- C. 只修 max_tokens，不加入预检。

**建议：A + 预检强制**
- 把本次 `pilot-v3-p8-20261217-baseline` 配置冻结为 **B0**（记录 `max_tokens=8192`、`openAiTemp=1`、逐题 `chatMode`、history 隔离、tracing 开启、`reasoningEffort` 实际生效状态为 none）。
- 正式评测执行前强制预检：检查 `GENERIC_OPEN_AI_MAX_TOKENS`、首个 smoke 回答非空、`finish_reason != length`、workspace chunk 数与台账一致、每题 trace_id 存在；任何一项不满足即中止。
- 阶段 05 优先做检索改进实验：rerank on/off、topN 4/8、threshold、query rewrite（T6）、embedding 候选（英语专名/多语言）；T5 评测时明确 topN/证据跨度口径。不要修改被测系统业务代码来让 pilot 通过；优化实验走独立分支/配置。

---

## 决策 5：语料 `d5-010` 不一致与 T7 near_miss 处理

**证据**
- `d5-010` 对照表 chunk 写苏芮 27 岁/27 岁，修订版正文写二十八岁/植物学家；`v3-t8-d5-0003` 检索到对照表与相似作品干扰表后回答“资料矛盾”。pilot 语料冻结，未修改。
- `v3-t7-d3-0002` 的 `unanswerable_reason` 与语料中“其他曲坦类药物：禁止同期使用”条款存在张力。

**选项**
- A. 保持 corpus-full v1 冻结，仅在正式题集中避开冲突知识点；
- B. **在正式语料版本（corpus-full v2）修订前，记录为已知问题；正式 P5 出题时用 validator/人工复核避开冲突值，T7 near_miss 修订或替换**；
- C. 立即修改 corpus-full 并重新灌库（成本高，影响既有 8,613 chunks 与所有版本绑定）。

**建议：B**
pilot-v3.0 保持冻结不改；正式 P5/P6 前要么把 `d5-010` 对照表/正文不一致纳入语料修订计划（升 `corpus_version` 并重建 workspace），要么在题集层面避开/限定该知识点；T7 near_miss 建议改为问“是否提及血清素综合征风险”或换药，并纳入正式 T7 负样本复核清单。

---

## 建议的下一步顺序（待拍板）

1. 用户确认决策 1–5（尤其是 1/2/4）。
2. 修正 3 道 pilot 已知题集问题（或记录为正式题集规则），补 T1 限定门；冻结 pilot-v3.0 已知问题清单。
3. 设计正式 P5 的 100 题扩样验收与 judge-answer v2（如采纳决策 2）。
4. 进入正式阶段 05 的检索基线对比实验（rerank/topN/embedding/query rewrite），用 pilot 的 50 题作为快速回归探针，正式 400 题冻结后再做完整实验与回归。