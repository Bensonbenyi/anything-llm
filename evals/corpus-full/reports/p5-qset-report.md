# P5 正式题集 1,000 题报告

> ⚠ **已废弃（2026-12-07）**：本报告对应的 v1 题集存在系统性质量问题（题面干支噪声、答案随机后缀、属性截断、难度哈希分配、未使用冻结分组），已被 P5-fix 重建取代。根因与清理记录见 `evals/plan/03-dataset-construction.md` 的 P5 小节，新报告见 `p5-fix-report.md`。以下内容仅作历史存档。

> 所属：阶段 03 · P5 ｜ 数据集：`corpus-full-380f44b069fc` ｜ 日期：2026-12-05 ｜ 生成方式：agent 辅助合成 + 程序化事实定位（不冒充人工精标）

## 1. 配额核对

| 维度 | 结果 |
|---|---|
| 总题数 | 1,000 |
| T1–T9 | T1 160 / T2 140 / T3 200 / T4 110 / T5 100 / T6 90 / T7 80 / T8 70 / T9 50 |
| 领域 | D1–D8 各 125 |
| 难度 | easy 300 / medium 500 / hard 200 |
| T3 子类型 | cross_chunk 50 / cross_doc 75 / cross_domain_same_kb 25 / cross_domain_cross_doc 50 |

## 2. 路径 A / 路径 B 口径

- 路径 A 口径（规则精标，290 题）：T6 90 + T7 80 + T8 70 + T9 50；
- 路径 B 口径（事实抽取合成，710 题）：T1 160 + T2 140 + T3 200 + T4 110 + T5 100；
- 全部题目带 `key_facts` 来源事实、真实 chunk 定位、`provenance` 与难度标签；
- 抽检：`spot-check/path-b-spotcheck.md` 抽样 200/1000（20%），agent 自检记录。

## 3. 校验结果

- `validate_questions_v2.py --strict --allowlist evals/schema/reviewed-warnings-v1.json`：**0 ERROR，128 WARN 全部复核**；
- 去重报告：`near_duplicate_questions_error=0`、`duplicate_answers_error=0`、`near_duplicate_questions_warn=1`；
- `gold_reuse_error_docs=2`（d5-010 / d5-019 各 4 题，属版本对核心文档，作为已知例外记录，P7 复核）；
- 证据组：T3 200 题 + T5 100 题均填写 `evidence_groups`，见 `evidence-groups/t3-t5-groups.jsonl`。

## 4. 产物

- `qset-v1/t1.jsonl … t9.jsonl`（9 个文件，1,000 行）；
- `synthesis-plan/questions-index.json`、`generation-summary.json`；
- `spot-check/path-b-spotcheck.md`；
- `evidence-groups/t3-t5-groups.jsonl`；
- `duplication-report.json`。

## 5. 已知限制

- 语料为结构化模板变体，题目仍以事实型为主，T5 摘要与 T6 多轮的表达多样性有限；P7 需按六性质复核并做难度校准；
- 2 个文档的 gold 复用为 4 题，超出“每篇 1–2 题”理想口径，已作为例外记录；
- `provenance.source_sha256` 统一按 gold 文档成品哈希合成，validator 复算通过。