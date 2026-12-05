# Pilot 流程问题清单（P2）

> 所属：[阶段 03 · P2](../../../plan/03-dataset-construction.md#p2pilot-流程验证复用-168-题) ｜ 状态：已记录（2026-12-05）
> 用途：把 Pilot 暴露的 Schema / validator / 标注 SOP / 执行器接口缺口固化为清单，禁止带病进入 P4/P5。

| ID | 领域 | 问题 | 影响 | 处理 / 决策 | 状态 |
|---|---|---|---|---|---|
| I-1 | 执行顺序 | P2 的 v2 校验依赖 P3 的 `validate_questions_v2.py`，但计划顺序是 P2 → P3 | 若严格按文件顺序，P2 无法给出 v2 校验结果 | 先实现 P3 validator 与自测，再执行 P2 验证；P3 的其余能力（suggest/dedup/repro）同步完成。后续阶段按依赖执行，不机械按编号 | 已解决（流程记录） |
| I-2 | T9 日期 | 部分源文档只写“2025 修订版”，没有载明生效/发布日期 | 伪造日期会违反“禁止编造” | `version_context` 的 `effective_date` / `publish_date` 允许 `not-stated`，不编造；P5 新题必须从源文档核实，无法核实写 `not-stated` | 已解决（Schema 规则） |
| I-3 | Provenance | `provenance.source_sha256` 对多 gold 文档题没有天然单值 | 无法逐题复核来源 | 定义并实现：单文档取文件 SHA-256；多文档按 doc_id 排序拼接后再 SHA-256；T7 空字符串。P2 已用 80 个文件全量验证 | 已解决 |
| I-4 | Evidence Groups | T3/T5 的 `complementary` 组由迁移脚本按 gold chunk 自动生成，只代表“需要这些 chunk”，未逐题语义复核替代/互补关系 | 可能把本可替代的证据错标为互补 | P5 出题时必须逐题复核 T3/T5 证据组；P2 仅抽查 `seed-t3-d1-0001` 通过。T5 自动组视为初稿 | **P5 执行** |
| I-5 | 去重 | Pilot 168 题 / 80 篇 = 2.1 题/篇，18 个文档被 >3 题引用、14 个被 3 题引用 | Pilot 的 gold 复用偏高，可能造成同质化 | Pilot 不改；v1.0 按 `doc-groups.json` 控制 1–2 题/篇，P5 使用同款去重报告并设 0 近重复门禁 | **P5 执行** |
| I-6 | 候选替代证据 | `--suggest-alternatives` 输出 10 个候选，其中 1 个 `possible_leakage` 为跨文档通用维护话术误报 | 若自动补 alternative 会引入错误 gold | 工具只做候选提示，不自动改题；P5 人工复核候选；跨领域模板文本不补 alternative | 已解决（工具定位） |
| I-7 | T7 覆盖 | Pilot 只有 absolute / near_miss / temporal 三类，entity_absent / out_of_scope 无真实样本 | 五类校验虽有合法样例，但 Pilot 未验证真实场景 | P5 路径 A 按每领域 10 题的五类配比（absolute 3 / near_miss 2 / temporal 2 / entity_absent 1 / out_of_scope 2）补齐 | **P5 执行** |
| I-8 | WARN 白名单 | 46 条 WARN 依赖 `rule + id + numbers` 精确匹配，题面或答案数值改动会使旧条目失效 | 重标/改题后 strict 可能突然失败 | 每次改题后重跑 strict；新增/变化 WARN 必须人工复核后更新 `reviewed-warnings.json`；不得批量放行 | 持续执行 |
| I-9 | 候选替代扫描范围 | `--suggest-alternatives` 只扫描同领域 chunk，跨领域重复文本（如通用话术）不覆盖 | 可能漏掉跨领域重复证据 | 局限已写入 Schema v2 README；P5 辅以人工浏览与抽查 | 已记录 |
| I-10 | 版本口径 | Pilot 的 `dataset_version=pilot-v2`，与 v1.0 的 `v1.0` 不同；Pilot 的 168 题不得混入 v1.0 配额 | 混用会造成指标不可比 | 所有 Pilot 文件保留在 `corpus-small-0e483c54a04d`，v1.0 从 `corpus-full-v1` 重建；报告不得把 Pilot 数字当 v1.0 结果 | 持续执行 |
| I-11 | 双 LLM 契约 | P2 只能验证标注输入/输出字段可投影，无法执行真实 GLM/DeepSeek 双模型标注 | P2 的“评分器契约”是形状验证，不是一致性验证 | P7 执行真实双 LLM 标注 + κ + 人工仲裁；P2 的 `contract-check.json` 作为字段契约基线 | **P7 执行** |
| I-12 | Phoenix 上传 | P2 只验证 Dataset 记录可生成，未连接真实 Phoenix 实例灌入 | 上传层问题可能延后暴露 | P8 执行 Phoenix Dataset 实际灌入与读取验证；P2 仅确认字段映射 | **P8 执行** |

## 关闭标准

- I-4 / I-5 / I-7 / I-11 / I-12 必须在对应阶段输出可核查记录后关闭；
- 其余持续项在 P7/P8 阶段验收时逐项核对；
- 任何新增问题必须补入本表，不得只在会话中口头记录。