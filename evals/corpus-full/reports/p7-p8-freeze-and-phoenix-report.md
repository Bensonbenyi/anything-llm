# 阶段 03 · P7 冻结（formal-v3.0）与 P8 Phoenix 绑定验收报告

> 所属：[阶段 03 正式计划](../../plan/03-dataset-construction.md) ｜ 日期：2026-12-18
> 数据集目录：`evals/datasets/corpus-full-v2-0dea63bde9bc/` ｜ 语料：`corpus-full-v2-0dea63bde9bc`（400 篇 / 5,378 chunks）
> 鲁棒性独立语料：`corpus-robustness-32bb3efd4807`（51 篇 / 511 chunks，workspace `rag-eval-robustness` id=9）

## 1. 结论

**P7/P8 完成：`formal-v3.0` 已冻结（200 正式题 + 40 鲁棒性题），分集、版本指纹、prompt/model 绑定与审核索引齐备；Phoenix 五个 Dataset 已灌入并可读、条数正确；阶段 DoD 10/10 项通过，未实测项如实记录。**

## 2. P7：分集、入库与版本化冻结

### 2.1 题集与分集文件

| 文件 | 条数 | SHA-256 |
|---|---:|---|
| `qset-v3-formal/questions-all.jsonl` | 200 | `a2e4ffa854d9e2f96ad469b76bb80b959bb18b1862309b1dd821e6d82efe1315` |
| `qset-v3-formal/dev.jsonl` | 40 | `c25646ee6eedaefa789b2239a4d6202982fde6f4f0d7067578b64dbb3df8ebfe` |
| `qset-v3-formal/regression-full.jsonl` | 120 | `25d5bedef6b106616cf1b93f8bd71821a7374af378d71ed0431418c3d72e3f1c` |
| `qset-v3-formal/regression-smoke.jsonl` | 20 | `36244647a17896292cc82bffa475ee458fe50054936db4e27ecf7a16e87b740f` |
| `qset-v3-formal/hidden.jsonl` | 40 | `2ca8a21041bb1ac56eba04d22fb06ceca73e8e0e5c1cd58a119d9da608fe8e83` |
| `qset-robustness/robustness.jsonl` | 40 | `f46fb48a4c057060caa44b46547960b0b992d0c85357e6e82e6395882910d0e1` |
| `qset-v3-formal/dataset-version.json` | — | `e4caddd8d15d90d4ccf4585d93f442867b7f72a4500bcb70047d2dec3f34c3f6` |

- 分集按 `qc/split-assignment.json` 输出：Dev 40 / Regression-full 120 / Regression-smoke 20 / Hidden 40；
- 文档隔离：Dev 16 篇、Regression 46 篇、Hidden 16 篇 gold 文档，三组两两交集 = 0；每领域 Dev/Regression/Hidden = 5/15/5 题；
- Regression-smoke：`prepare_regression_smoke.py` 确定性抽取 20 题，覆盖 T1–T9 全部（T1/T2 各 3，其余各 2）、D1–D8 全部（2–3 题/领域）、Easy 5 / Medium 9 / Hard 6、PDF 8 / DOCX 4 / XLSX 4 / MD 4；详见 `qc/regression-smoke-selection.json`。

### 2.2 `dataset-version.json` 关键字段

- 版本：`dataset_version=formal-v3.0`、`qset_version=qset-v3-formal-1`、`robustness_qset_version=qset-v3-robustness-1`、`schema_version=v3-formal`、`annotation_version=ann-v3`、`knowledge_schema_version=knowledge-v1`、`status=frozen`、`frozen_at=2026-12-18`；
- 语料绑定：`source_corpus_id=corpus-full-v2-0dea63bde9bc`；`files_total_sha256=46870de6934a44b737548120a1b3d54540615d8af16ab03d654db2102070d35c`；`source_sha256_collection=b3621d6e081f02b1273eba8ee3df0779b23ef85a51faba35a01f7e5f0bc33be8`；chunk 500/20；embedding `Xenova/bge-small-zh-v1.5`；reranker `Xenova/ms-marco-MiniLM-L-6-v2`；
- 鲁棒性独立语料：`corpus-robustness-32bb3efd4807`、workspace `rag-eval-robustness` id=9、37 篇 base 副本 + 14 篇 overlay = 51 篇 / 511 chunks、11 篇省略 gold/partial 文档；
- 模型/prompt：生成 `glm-5.3-flash`（temperature=1.0, reasoning_effort=low），judge `glm-5.3-flash`（temperature=0.0），双 LLM 标注 A=`glm-5.3-flash` / B=`glm-4-flash`；prompt 文件逐文件 SHA-256（knowledge extract、question t2–t9、judge-question.v1、judge-answer.v2）与 `judge-prompts-freeze.json` 一并冻结；
- 绑定校验：200 正式题 + 40 鲁棒性题逐题校验 `source_corpus_id` 与 `provenance.source_sha256`；`source_sha256_mismatches=0`、`corpus_id_mismatches=0`、`deprecated_field_records=0`、`robustness_base_question_ids_traceable=40/40`、`verified=true`；
- 版本策略：语料/指纹、schema/annotation/knowledge、生成/judge 模型或 prompt 内容、证据口径、任何冻结题目/答案/key_facts/gold、robustness overlay/omitted docs 任一变化都触发升版，不得静默覆盖。

### 2.3 冻结检查

```bash
python3 evals/corpus-full/tools/finalize_formal_v3.py
python3 evals/corpus-full/tools/finalize_formal_v3.py --check
# [OK] formal-v3.0 冻结状态一致：正式 200 + 鲁棒性 40 题；所有分集、README、dataset-version 与当前输入一致
```

## 3. P8：Phoenix Dataset 绑定

5 个 Dataset 已灌入本机 Phoenix（`http://localhost:6006`），`input={"question": ...}`，reference 含 `expected_answer` / `key_facts` / `gold_chunk_ids` / `evidence_groups` 等，metadata 绑定 `dataset_version`、`schema_version`、`annotation_version`、`split`、`source_corpus_id` 与题目切片信息（T6 history、T7 negative_type、T8 distractor、T9 version_context；鲁棒性题另带 scenario/base_question_id/expected_behavior/perturbation/conflict_sources/false_premise）。

| Phoenix Dataset | 条数 | Dataset ID | 校验 |
|---|---:|---|---|
| `formal-v3-dev` | 40 | `RGF0YXNldDoy` | 可读，example 集合与 `dev.jsonl` 一致，metadata 版本一致 |
| `formal-v3-regression-full` | 120 | `RGF0YXNldDoz` | 可读，与 `regression-full.jsonl` 一致 |
| `formal-v3-regression-smoke` | 20 | `RGF0YXNldDo0` | 可读，与 `regression-smoke.jsonl` 一致 |
| `formal-v3-hidden` | 40 | `RGF0YXNldDo1` | 可读，与 `hidden.jsonl` 一致 |
| `formal-v3-robustness` | 40 | `RGF0YXNldDo2` | 可读，与 `robustness.jsonl` 一致 |

- 绑定记录：`qset-v3-formal/qc/phoenix-dataset-bindings.json`（`all_ok=true`；SHA-256 `e7dbed50fa40acb98ba26010afafc965bbb6354907641534185b697eb7f63591`）；
- 复检命令：`python3 evals/corpus-full/tools/import_formal_v3_phoenix.py --check`；
- 说明：当前为纯 Dataset 绑定；尚无阶段 04 运行 trace，`span_ids` 为空；Phoenix 中仍保留历史的 `pilot-v3-50`（50 条，旧 pilot 语料已删除，不参与 formal-v3.0 任何统计或后续实验）。

## 4. 阶段 DoD 核对（`evals/artifacts/p8/dod-checklist.json`）

`check_p8_dod.py` 逐项程序化核验 **10/10 通过（all_passed=true）**：

| # | DoD 项 | 结果 | 证据摘要 |
|---:|---|---|---|
| 1 | 旧 800 篇/派生数据/旧 workspace/旧 artifacts 删除、新 corpus_id 无混用 | ✅ | `evals/datasets/` 仅 `corpus-full-v2-0dea63bde9bc` 与 `corpus-robustness-32bb3efd4807`；DB workspace 为 `rag-eval-baseline`(3) / `rag-eval-corpus-full-v2`(8) / `rag-eval-robustness`(9) |
| 2 | 语料 v2：400 篇、格式 103/88/53/156、程序校验/AI 审计/抽检/真实灌库 | ✅ | 400 篇、5,378 chunks；8 领域程序 QC 0 ERROR；400 份终审 audit 文件全 pass；代理抽检 120/120；P2 报告与 ingest-report 一致 |
| 3 | 80 篇选样冻结且文档隔离；80/80 知识卡、0 ERROR、抽检 ≥95% | ✅ | 选样 80；知识卡 80 份 / 5,744 claims / 0 ERROR；抽检 24 篇 / 288 条，语义准确率 99.65%（1 条 rejected） |
| 4 | 正式题 200 精确配额；8 领域×25；T3 子类型 10/15/5/10；T7 五类 5/3/3/2/3 | ✅ | `questions-all.jsonl` 200；任务/领域/子类型/负样本五类全部精确 |
| 5 | 难度 60/100/40，按 rubric 逐题判定，无题型硬映射 | ✅ | Easy 60 / Medium 100 / Hard 40；校准留痕 `qc/difficulty-calibration.json` |
| 6 | V3 Schema strict 0 ERROR、无 quote/evidence_quotes、T1 无歧义、key_facts 双向 100%、去重/模板达标 | ✅ | validator 0 ERROR / 15 WARN 全复核；484 key_facts（required 481）双向一致 100%；deprecated 残留 0；去重 0 ERROR |
| 7 | 鲁棒性 40 题（8/8/8/6/6/4）、独立 overlay/workspace、base 可追溯 | ✅ | `robustness-check.json` ok=true；40/40 base 可追溯；overlay 与正式 manifest 交集 0；省略文档真实不在 workspace |
| 8 | judge 校准 20 题；judge-question v1 / judge-answer v2 冻结；双 LLM agreement + 仲裁 | ✅ | calibration passed=true；question verdict 一致 19/20=95%；answer reference verdict 20/20；1 条仲裁记录（proxy-review） |
| 9 | 分集 Dev 40 / Regression-full 120 / Regression-smoke 20 / Hidden 40；文档隔离 | ✅ | 分集文件 40/120/20/40；gold 文档 16/46/16，交集 0；smoke 覆盖 8 领域 × 9 题型 × 3 难度 × 4 格式 |
| 10 | `formal-v3.0` 冻结；Phoenix 五个 Dataset 可读；未实测项如实记录 | ✅ | `finalize_formal_v3.py --check` rc=0；Phoenix 5 个 Dataset 实时可读且条数 40/120/20/40/40；DoD 记录中单列未实测项 |

## 5. 未实测项（如实记录）

以下属于阶段 04 基线/执行器工作，本阶段未声称已实测：

- 正式 200 题与鲁棒性 40 题在 AnythingLLM 上的端到端回答、judge 评分与 pass 率；
- 检索 Recall@K、faithfulness、citation accuracy、拒答/纠错/冲突识别的实际模型表现；
- 成对比较的 normal vs variant 指标差与鲁棒性损失；
- Phoenix trace/span 与 Dataset example 的运行时绑定（当前无运行 trace，`span_ids` 为空）；
- T6 query rewrite 弱项、D6 英文检索弱项等行为归因。

## 6. 产物索引

- 题集冻结与 README：`evals/datasets/corpus-full-v2-0dea63bde9bc/qset-v3-formal/`（`questions-all.jsonl`、四分集、`dataset-version.json`、`README.md`）
- 鲁棒性 Suite：`evals/datasets/corpus-full-v2-0dea63bde9bc/qset-robustness/`（`robustness.jsonl`、`qc-report.json`、`duplication-report.json`、`qc/robustness-check.json`、`qc/warnings-review.json`）
- Phoenix 绑定：`evals/datasets/corpus-full-v2-0dea63bde9bc/qset-v3-formal/qc/phoenix-dataset-bindings.json`
- DoD 核对：`evals/artifacts/p8/dod-checklist.json`
- 工具链：`evals/corpus-full/tools/build_robustness_v3.py`、`check_robustness_v3.py`、`prepare_regression_smoke.py`、`finalize_formal_v3.py`、`import_formal_v3_phoenix.py`、`check_p8_dod.py`
