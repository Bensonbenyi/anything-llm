# corpus-full：正式语料库 v2（重建中）

> 所属：[阶段 03 评测数据集与题集构建](../plan/03-dataset-construction.md) ｜ 方案依据：[RAG_EVAL_PLAN.md](../../RAG_EVAL_PLAN.md) 第 3 章
> 状态（2026-12-17）：旧 800 篇 `corpus-full-380f44b069fc` 及全部派生数据（chunks、知识卡、pilot 题集、artifacts、旧 workspace）因质量抽查不通过已全量删除。当前目录只保留逻辑/规则/工具；正式语料库 v2 待按规则重建（800 篇，新 `corpus_id`）。

## 目录职责

| 路径 | 内容 | 是否进 git |
|---|---|---|
| `planning/corpus-generation-rules.md` | 语料 v2 生成规则（通用 + D1–D8 专项 + 质量门） | ✅ |
| `planning/difficulty-rubric.md` | 正式题难度四维 rubric | ✅ |
| `prompts/corpus-doc-generate.v1.md` | 单篇语料生成 AI prompt（账本驱动输出契约） | ✅ |
| `prompts/corpus-doc-audit.v1.md` | 单篇语料独立审计 AI prompt | ✅ |
| `prompts/` 其他 | V3 知识卡/出题/judge prompt | ✅ |
| `tools/` | 语料生成/校验/审计/渲染/灌库、知识卡、出题、校验、judge、实测、分析、Phoenix 导入、冻结工具 | ✅ |
| `reports/` | 历史 pilot 经验报告（旧数据已删除，仅作经验记录） | ✅ |
| `ledgers/` `sources/` `files/` `knowledge/` `manifest.json` `source-sha256.json` | 语料 v2 重建后生成的本地数据 | ❌ gitignore |

## 重建流程（摘要）

1. 生成每簇 Cluster Ledger（实体/数值/版本账本）；
2. 用 `corpus-doc-generate.v1.md` 逐篇生成 800 篇（8 领域 × 100；PDF 205 / DOCX 180 / XLSX 105 / MD 310）；
3. 程序校验（实体/数值/日期/版本/重复/格式/合规）+ `corpus-doc-audit.v1.md` 独立审计 + 人工抽检（≥30%）；
4. 真实灌库 `rag-eval-corpus-full-v2`，生成新 `corpus_id` / chunks / fingerprint，冻结后再进入知识卡与出题。

## 数据策略

语料源/成品/manifest/ledger/知识卡/数据集/artifacts 全部本地保留、gitignore；仓库只提交规则、prompt、脚本、计划与报告。
