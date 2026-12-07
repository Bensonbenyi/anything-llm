# P5-fix 正式题集重建报告

> **历史记录（2026-12-07）：本报告对应的 `qset-v1` 已废弃并删除，仅用于追溯 P5-fix 过程，不得作为当前题集或正式 P5 的验收依据。**
>
> 所属：阶段 03 · P5-fix（P7 前置返工）｜ 日期：2026-12-06 ｜ 数据集：`corpus-full-380f44b069fc` ｜ 生成脚本：`evals/corpus-full/tools/generate_questions_v2.py`

## 1. 背景

P5 旧题集（曾备份至 `qset-v1-pre-p5fix/`，已按本报告结论于 2026-12-07 清理）存在系统性质量问题：

- 1,000/1,000 题面含随机干支括号噪声，719/924 题的《标题》与 `manifest.json` 不一致；
- 1,000/1,000 答案带 6–10 位随机小写字母后缀；
- `clean_attr` 将属性名截断至末 8 字，出现“数据说明第”等无语义属性；
- 难度按题目 ID 哈希强制分配，与四维 rubric 启发式一致率仅约 37%；
- P5 生成器未使用 `doc-groups.json`，无法按冻结分组切出 200/600/200。

经用户授权，P5-fix 以新生成器重建 1,000 题。

## 2. 生成方法

1. **事实来源**：从 `evals/corpus-full/sources/` 的 Markdown/JSON 原文与 `chunks.jsonl` 重建事实库；元数据、Markdown 表格、XLSX sheet、段落数值事实、D5 叙事事实按质量分层；每个事实绑定真实 `chunk_id`。
2. **真实标题与完整属性**：题面使用从真实标题提取的短标题 + 文档 ID（解决同名文档歧义），答案使用完整属性名；不插入任何随机字符，不截断属性。
3. **按 `doc-groups.json` 出题**：每领域 Dev 20 文档/25 题、Regression 60/75、Hidden 20/25；每篇文档 1–2 题。
4. **题型配额**：按 `target-matrix-v1.json` 每领域 T1–T9 精确生成；T3 四子类型全局精确 50/75/25/50，跨领域 T3 的伙伴文档来自同一分集组。
5. **难度**：每道题按目标难度选择对应结构（单事实 / 多事实 / 多文档 / 多表计算 / 版本干扰），再按领域四维 rubric 目标 37–38/62–63/25 分配；全局精确 300/500/200。
6. **T7 负样本**：每道题从五类负样本中分配，全局 30/20/17/7/6；题面关键词（官方认证、十年成本、2027 年新版、2040 年）经全语料检索确认不存在，假实体不在语料中。
7. **T8 干扰**：每题 `distractor_chunk_ids` 来自同属性不同值的其他文档，且不与 gold 重叠。
8. **T9 版本**：从 `version_group` 的新旧版本对生成，`version_context` 五字段齐全；无法从原文解析日期时如实填 `not-stated`。

## 3. 产物

- `evals/datasets/corpus-full-380f44b069fc/qset-v1/t1.jsonl` … `t9.jsonl`（1,000 行）；
- `qset-v1/synthesis-plan/generation-summary.json`、`questions-index.json`、`type-plan.json`、`difficulty-plan.json`、`slot-plan.json`；
- `qset-v1/evidence-groups/t3-t5-groups.jsonl`；
- `qset-v1/duplication-report.json`；
- `qset-v1/spot-check/path-b-spotcheck.md`（200 题确定性抽检清单，供 P7 使用）；
- `evals/schema/reviewed-warnings-v1-p5fix.json`（985 条 WARN 复核白名单）。

## 4. 验收结果

| 检查项 | 结果 |
|---|---|
| 总题数 | 1,000 |
| T1–T9 | T1 160 / T2 140 / T3 200 / T4 110 / T5 100 / T6 90 / T7 80 / T8 70 / T9 50 |
| 领域 | D1–D8 各 125 |
| 难度 | easy 300 / medium 500 / hard 200；每领域分布与 target-matrix 完全一致 |
| T3 子类型 | cross_chunk 50 / cross_doc 75 / cross_domain_same_kb 25 / cross_domain_cross_doc 50 |
| T7 负样本 | absolute 30 / near_miss 20 / temporal 17 / entity_absent 7 / out_of_scope 6 |
| 分集（按 slot-plan） | Dev 200 / Regression 600 / Hidden 200；每领域 25 / 75 / 25 |
| 文档题量 | 800 篇全部覆盖，600 篇 1 题、200 篇 2 题；无 0 题或 3+ 题文档 |
| 随机噪声 | 题面干支噪声 0/1,000；答案随机后缀 0/1,000 |
| gold 完整性 | gold chunk / gold doc 全部存在；920/920 非 T7 题的答案数值可在 gold chunk 中找到 |
| T3 跨组 | gold 文档跨 Dev/Regression/Hidden 组 0 题 |
| validator v2 strict | 0 ERROR，985 WARN 全部复核（`reviewed-warnings-v1-p5fix.json`） |
| 去重 | 近重复题 0 ERROR（34 WARN）、重复答案 0 ERROR（316 WARN）、gold 过度复用 0 ERROR（74 WARN，均为 ≤3 次/篇） |

## 5. 已知限制

1. **事实抽取为程序化方法**：属性名来自规则抽取，仍可能出现“建议间隔”“待机功率”等不完整表述；P7 双 LLM 语义质检与人工抽查需继续处理。
2. **答案近重复 WARN 316 条**：同一模板/系列文档产生相似答案，但精确重复为 0；P7 去重复核继续跟踪。
3. **gold 复用 WARN 74 篇**：这些文档作为 T3 跨文档题的辅助证据被引用 3 次；按“主文档题量”统计仍是 1–2 题/篇。
4. **T9 日期**：42/50 题的 `effective_date` / `publish_date` 原文未明确，按 `not-stated` 如实记录。
5. **格式分布**：题目 format 严格与 gold 文档真实格式一致；整体题量按文档事实可用性分布，未强行为 target-matrix 的格式列凑数（符合“不得伪造格式/不合理表格题”的约束）。

## 6. 复现与校验命令

```bash
python3 evals/corpus-full/tools/generate_questions_v2.py

python3 evals/schema/validate_questions_v2.py --strict \
  --allowlist evals/schema/reviewed-warnings-v1-p5fix.json \
  --dedup-report evals/datasets/corpus-full-380f44b069fc/qset-v1/duplication-report.json --dedup-strict \
  evals/datasets/corpus-full-380f44b069fc/qset-v1/t*.jsonl
```

最近一次结果：`files=9 questions=1000 errors=0 warnings=985 reviewed_warnings=985`；严格模式通过；去重严格模式通过。