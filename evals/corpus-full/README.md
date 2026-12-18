# corpus-full：正式语料库 v2

> 所属：[阶段 03 评测数据集与题集构建](../plan/03-dataset-construction.md) ｜ 方案依据：[RAG_EVAL_PLAN.md](../../RAG_EVAL_PLAN.md) 第 3 章
> 状态（2026-12-18）：旧 800 篇 `corpus-full-380f44b069fc` 及全部派生数据（chunks、知识卡、pilot 题集、artifacts、旧 workspace）已全量删除且不再沿用。正式语料库 v2 已重建并真实灌库冻结：400 篇（8 领域 × 50），workspace `rag-eval-corpus-full-v2`，`corpus_id=corpus-full-v2-0dea63bde9bc`，5,378 chunks；200 正式题 + 40 鲁棒性题已冻结为 `formal-v3.0`，Phoenix 五个 Dataset 已绑定，阶段 DoD 10/10 通过；详见 `reports/p2-corpus-v2-ingest-report.md`、`reports/p6-robustness-report.md`、`reports/p7-p8-freeze-and-phoenix-report.md`。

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
2. 用 `corpus-doc-generate.v1.md` 逐篇生成 400 篇（8 领域 × 50；PDF 103 / DOCX 88 / XLSX 53 / MD 156）；
3. 程序校验（实体/数值/日期/版本/重复/格式/合规）+ `corpus-doc-audit.v1.md` 独立审计 + 人工抽检（≥30%）；
4. 真实灌库 `rag-eval-corpus-full-v2`，生成新 `corpus_id` / chunks / fingerprint，冻结后再进入知识卡与出题。

## 数据策略

语料源/成品/manifest/ledger/知识卡/数据集/artifacts 全部本地保留、gitignore；仓库只提交规则、prompt、脚本、计划与报告。
