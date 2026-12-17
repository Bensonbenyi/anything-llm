# corpus-full / planning 目录说明

> 所属：[阶段 03 · 正式计划](../../plan/03-dataset-construction.md) ｜ 更新：2026-12-17

本目录只保留当前有效的语料生成规则与难度规范；旧 1,000 题目标矩阵、v1.0 冻结/同步清单、旧分组脚本与领域蓝图、旧 pilot 选样均已删除。

| 文件 | 用途 |
|---|---|
| [`corpus-generation-rules.md`](corpus-generation-rules.md) | 正式语料库 v2 生成规则、Cluster Ledger 要求、D1–D8 专项约束与质量门 |
| [`difficulty-rubric.md`](difficulty-rubric.md) | formal-v3.0 200 题的难度四维 rubric（Easy 60 / Medium 100 / Hard 40） |
| [`cluster-ledger-schema.md`](cluster-ledger-schema.md) | 簇级事实账本 Schema（实体/数值/版本变更/文档清单） |
| [`corpus-v2-source-schema.md`](corpus-v2-source-schema.md) | 单篇生成输出契约（与 corpus-doc-generate.v1 一致） |
| [`annotation-sop-v3.md`](annotation-sop-v3.md) | 标注 SOP v3（语料生成、审计、题集抽检、judge 校准） |

语料 v2 冻结后，P3 将在此目录产出 `formal-v3-selection.json`（80 篇出题文档池与 Dev/Regression/Hidden 分组）；生成的选样/账本数据按本地数据 gitignore 处理。
