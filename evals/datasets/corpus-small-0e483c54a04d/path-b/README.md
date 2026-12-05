# 任务 5：路径 B LLM 合成铺量（T1–T5）

> 所属：[阶段 03 计划](../../../plan/03-dataset-construction.md) ｜ 语料：[corpus-small](../../../corpus-small/README.md) ｜ 灌库台账：[corpus-small-0e483c54a04d](../README.md)
> 状态：任务 5 已完成（2026-12-05）。本目录与 [`path-a/`](../path-a/) 合计 168 题，作为阶段 03 Pilot 题集；420 扩量已暂停，168 题保留为 Pilot 资产，不进入 v1.0 的 1,000 + 200 配额；v1.0 题集在 corpus-full 上重建。

---

## 1. 目录与文件

```
evals/datasets/corpus-small-0e483c54a04d/path-b/
├── README.md                    # 本文件：题量、生成方式披露、gold 定位、抽检与局限
├── synthesis-plan.json          # 70 题计划：id / 题型 / 领域 / 难度 / 目标文档 / T3 候选
├── raw/                         # 逐题原始草稿（d1.json…d8.json，含逐字 source_quotes）
├── synthesized-t1.jsonl         # T1 24 题
├── synthesized-t2.jsonl         # T2 11 题
├── synthesized-t3.jsonl         # T3 16 题
├── synthesized-t4.jsonl         # T4 11 题
├── synthesized-t5.jsonl         # T5 8 题
├── chunk-locator-report.json    # 每题引文校验、gold chunk 定位与匹配分数
└── spot-check.md                # 20 题人工抽检记录（含 2 处 gold 补全）
```

- 全部题绑定 `source_corpus_id=corpus-small-0e483c54a04d`；`gold_chunk_ids` 一律来自 [`../chunks.jsonl`](../chunks.jsonl) 的真实 `chunk_id`。
- `raw/` 保留生成过程的逐字引文，是审计与复现依据；`synthesized-*.jsonl` 是入库版本。

## 2. 题量与配比

本任务共 **70 题**，补齐任务 4 之后 T1–T5 的题位缺口：

| 题型 | 168 题目标 | 任务 4（种子） | 任务 5 合成 |
|---|---:|---:|---:|
| T1 | 32 | 8 | **24**（每域 3） |
| T2 | 19 | 8 | **11** |
| T3 | 24 | 8 | **16**（每域 2） |
| T4 | 19 | 8 | **11**（D3/D5 无缺口） |
| T5 | 16 | 8 | **8**（每域 1） |
| T6–T9 | 61 | 61 | 0 |
| **合计** | **168** | **98** | **70** |

**领域 × 题型（任务 5 合成部分）**

| 领域 | T1 | T2 | T3 | T4 | T5 | 合计 |
|---|---:|---:|---:|---:|---:|---:|
| D1 产品说明 | 3 | 2 | 2 | 2 | 1 | 10 |
| D2 法律合同 | 3 | 1 | 2 | 1 | 1 | 8 |
| D3 医疗健康 | 3 | 2 | 2 | 0 | 1 | 8 |
| D4 学术论文 | 3 | 3 | 2 | 1 | 1 | 10 |
| D5 小说文学 | 3 | 1 | 2 | 0 | 1 | 7 |
| D6 技术文档 | 3 | 0 | 2 | 3 | 1 | 9 |
| D7 财务商业 | 3 | 1 | 2 | 3 | 1 | 10 |
| D8 新闻博客 | 3 | 1 | 2 | 1 | 1 | 8 |
| **合计** | **24** | **11** | **16** | **11** | **8** | **70** |

**难度**

| 范围 | easy | medium | hard | 合计 |
|---|---:|---:|---:|---:|
| 任务 5 合成 | 31 | 23 | 16 | 70 |
| 任务 4 已有 | 17 | 41 | 40 | 98 |
| **168 题合计** | **48（28.6%）** | **64（38.1%）** | **56（33.3%）** | **168** |

每领域最终均为 easy 6 / medium 8 / hard 7，与计划配比一致。任务 5 的 T1 全部 easy，T3/T4 承担 hard，T2/T5 只少量 easy/medium，未硬凑难度。

**格式分布（任务 5 合成 70 题）**：pdf 27 / docx 19 / md 18 / xlsx 6。T4 合成题优先落在表格文档（D1 `d1-07`、D2 `d2-09`、D4 `d4-09`、D6 `d6-03/06/09`、D7 `d7-05/06/09`、D8 `d8-04`）；D3/D5 的 T4 缺口为 0，故无 xlsx 合成题。

**gold chunk 数量（任务 5）**：1 个 32 题、2 个 11 题、3 个 15 题、4 个 8 题、5 个 3 题、6 个 1 题；T3 每题均跨 ≥2 个 gold 文档，T5 摘要题允许 3–5 个支撑 chunk，未超硬上限 6。

## 3. 生成方式与可复现口径（必须如实披露）

本轮路径 B **由 CodeArts 代码智能体逐题直接生成，未调用外部 GLM 5.3 Flash API**（用户 2026-12-05 拍板）。因此：

- **没有**真实的模型 API 调用日志、token 用量与 temperature 记录，不能把它描述为"外部强 LLM 批量合成"；
- 可审计性由以下资产保证：
  1. `synthesis-plan.json` 固定 70 题的 id、题型、领域、难度、目标文档与 T3 候选，生成前后不漂移；
  2. `raw/*.json` 保留每题的 `source_quotes`（源文件逐字片段），答案必须由这些引文支撑；
  3. `build_path_b.py` 把引文映射到 `chunks.jsonl` 的真实 chunk，定位不上的题直接报错；
  4. 判定口径以 `path-a/` 的同领域同题型种子题为样板；
  5. 20 题人工抽检（28.6%）见 `spot-check.md`。

这属于"单人 + 代码智能体辅助"的路径 B 变体；本阶段报告与简历口径应写"agent 辅助合成 + 人工抽检"，不得写成"调用商用 LLM API 合成"。任务 6 仍按原计划做双 LLM 交叉标注（届时会真实调用 judge 模型）。

## 4. gold 定位与机器校验

`evals/corpus-small/tools/build_path_b.py` 的流程：

1. **引文逐字校验**：`source_quotes` 归一化（去空白与标点）后必须是源文件的子串；跨行/表格单元格差异会被归一化吸收，跨 chunk 的引文必须拆分，否则报错。
2. **chunk 定位**：按 `gold_doc_ids` 过滤台账，对每条引文用最长公共子串匹配 chunk；≥0.80 接受，0.80–0.95 记 WARN。
3. **约束检查**：T3 至少 2 个 gold 文档；每题 gold chunk ≤6；非 T3/T5 超过 4 个记 WARN。
4. **字段回填**：`format` 取主 gold 文档格式，`answerable=true`、`chat_mode=query`、`must_cite=true`、`created_by=path-b-agent-synthesizer`、`reviewed_by=path-b-auto-validator`。
5. 输出按题型拆分的 5 个 JSONL 与 `chunk-locator-report.json`。

本任务最终定位结果：**70 题，0 error，0 warning**；人工抽检时发现 2 题 gold 覆盖不足，已补引文并重新定位（见 `spot-check.md`）。

**校验结果**

```text
path-b 单跑：files=5 questions=70 errors=0 warnings=16（全为 answer_number_in_question，已逐条复核）
path-a + path-b 全量 strict：files=11 questions=168 errors=0 warnings=46 reviewed_warnings=46
严格模式：通过（WARN 均已复核或无需复核）
```

16 条 WARN 全部是题面条件或版本号（年龄/体重/测量值/年份/版本号/计算输入/错误码），不是答案数值泄漏；逐条理由已写入 [`evals/schema/reviewed-warnings.json`](../../../schema/reviewed-warnings.json)（现共 46 条 = path-a 30 + path-b 16）。

## 5. 人工抽检（20 题，28.6%）

- 抽样：每题型 4 题，覆盖 D1–D8；固定清单与逐题结论见 `spot-check.md`。
- 内容错误：**0 / 20 = 0%**（≤5%，无需重做 prompt）。
- gold 标注完备性：2 题在抽检中发现 gold 未覆盖答案中的部分事实，已补引文与 chunk，未改变问题/答案：
  - `syn-t2-d8-0001`：补 d8-07“价格隐形成本/迷信大模型”细节 chunk；
  - `syn-t5-d6-0001`：补 d6-02“X-Api-Key 调 v2 返回 401”的 chunk。
- 抽检结论：题目可判定、有依据、无泄漏；计算题（T4）逐个复算通过；T3 多跳均跨 ≥2 文档。

## 6. 与任务 4 的口径对齐

- 字段命名、`gold_doc_ids` 用 `corpus_doc_id`、`gold_chunk_ids` 用台账 `chunk_id`，与任务 4 完全一致；
- T1 单跳事实、T2 语义改写不含原文关键词、T3 跨文档、T4 表格数值、T5 摘要覆盖 ≥3 个 key facts，均以种子题为样板；
- T2 不使用 `distractor_chunk_ids`（仅 T8 使用）；T7 的负样本字段未在任务 5 出现；
- 合成题不直接进入 test：任务 6 质检、任务 7 分集后才能使用。

## 7. 已知局限

1. **生成方式**：见第 3 节，未调用外部 LLM API；任务 6 的双 LLM 一致性会使用真实模型，届时需在报告中区分两类"LLM 参与"。
2. **抽检覆盖**：20/70（28.6%）为人工抽检，其余题只有机器校验；任务 6 仍须全量复核六性质。
3. **难度主观性**：T2/T5 的 easy/medium 边界按出题时的检索成本判断；若任务 6 复核认为某题难度不符，可在任务 7 分集前调整，但须同步难度统计与 `reviewed-warnings`（如涉及）。
4. **T3 D8-01 的 medium 口径**：候选原标 hard，任务 5 只问“两期规划合计”，不要求区分“当前值 vs 规划值”，故降为 medium；该题仍跨 3 篇文档。
5. **T5 摘要题的 gold 上限**：`syn-t5-d6-0001` 为 5 个 gold chunk，仍在硬上限 6 内；任务 6 若认为检索指标受多 gold 影响，可在 SOP 中统一 T5 的 gold 口径。
6. **单人流程**：`reviewed_by=path-b-auto-validator` 只代表机器校验，不代表人类全量复核；20 题抽检的结论由项目负责人最终确认。

## 8. 复现

```bash
# 1) 重新组装（读取 raw/*.json，校验引文并定位 chunk）
python3 evals/corpus-small/tools/build_path_b.py

# 2) 单跑 path-b 校验
python3 evals/schema/validate_questions.py \
  evals/datasets/corpus-small-0e483c54a04d/path-b/synthesized-t*.jsonl

# 3) 与 path-a 合并做 strict 全量校验（定版前）
python3 evals/schema/validate_questions.py --strict \
  evals/datasets/corpus-small-0e483c54a04d/path-a/*.jsonl \
  evals/datasets/corpus-small-0e483c54a04d/path-b/synthesized-t*.jsonl
```

当前结果：`files=11 questions=168 errors=0 warnings=46 reviewed_warnings=46`，strict 通过。

## 9. 与后续任务的关系

- **任务 6（历史）**：原计划对 420 题做全量复核；420 扩量暂停后，本目录不再作为 v1.0 质检输入，仅保留 `raw/` 引文供追溯。
- **任务 7（历史）**：原计划按 dev/test/regression 200/160/60 抽样；v1.0 改为在 corpus-full 上按文档 20/60/20 分组划分 Dev/Regression/Hidden 200/600/200。
- **任务 8**：题集入 git、Phoenix Dataset 绑定；`source_corpus_id` 不变，任何题面/答案改动须升题集版本并重跑受影响基线。