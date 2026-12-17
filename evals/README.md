# AnythingLLM RAG 评测资产索引

> 评测对象：AnythingLLM RAG 检索 / 生成 / 拒答 / 版本链路 ｜ 平台：Arize Phoenix + OpenTelemetry（OpenInference）
> 当前状态（2026-12-17）：旧 corpus-full 800 篇因质量抽查不通过已全量删除（含派生数据/旧 workspace/旧 artifacts）。当前进入**正式语料库 v2 重建**：800 篇（8 领域 × 100）+ formal-v3.0 题集（400 正式 + 100 鲁棒性 = 500 题）。

## 核心文档

| 文档 | 说明 |
|---|---|
| [RAG_EVAL_PLAN.md](../RAG_EVAL_PLAN.md) | 完整评测方案（v2.1：语料库 v2 重建 + V3 题集口径 + 指标/trace/评分器/实验/自动化/路线图） |
| [plan/00-README.md](plan/00-README.md) | 分阶段实施计划索引（01 环境 → 02 埋点 → 03 数据集 → 04 评分器 → 05 对比实验 → 06 自动化 → 07 总验收） |
| [plan/03-dataset-construction.md](plan/03-dataset-construction.md) | 当前正式数据集计划（语料库 v2 重建 + 400 正式 + 100 鲁棒性 + 出题 160 篇池 + 防坑） |
| [corpus-full/planning/corpus-generation-rules.md](corpus-full/planning/corpus-generation-rules.md) | 语料库 v2 生成规则：Cluster Ledger、通用/分领域约束、质量门（来自旧语料审计教训） |
| [corpus-full/prompts/corpus-doc-generate.v1.md](corpus-full/prompts/corpus-doc-generate.v1.md) | 单篇语料生成 AI prompt（账本驱动输出契约） |
| [corpus-full/prompts/corpus-doc-audit.v1.md](corpus-full/prompts/corpus-doc-audit.v1.md) | 单篇语料独立审计 AI prompt |
| [ENVIRONMENT.md](ENVIRONMENT.md) | 环境与模型基线清单（max_tokens=8192 等经验） |
| [schema/schema-v3-pilot.md](schema/schema-v3-pilot.md) | V3 题集/知识卡字段口径（正式 P1 固化为 `schema-v3`） |

## 目录结构

```
evals/
├── README.md / ENVIRONMENT.md
├── plan/                     # 分阶段实施计划（00–07）
├── schema/                   # schema-v3-pilot.md + validate_questions_v3.py + samples/v3/
├── corpus-full/              # 逻辑与规则（语料数据本地生成、gitignore）
│   ├── planning/             # corpus-generation-rules.md、difficulty-rubric.md
│   ├── prompts/              # 语料生成/审计 prompt + V3 知识卡/出题/judge prompt
│   ├── tools/                # 生成/校验/渲染/灌库/知识卡/出题/judge/实测/分析/导入/冻结工具
│   ├── reports/              # 历史 pilot 经验报告（旧数据已删除，仅作经验记录）
│   └── ledgers/ sources/ files/ knowledge/ manifest.json source-sha256.json   # 语料 v2 重建后本地数据（❌ git）
├── datasets/                 # 本地数据集（❌ gitignore；语料 v2 重建后重新生成）
└── artifacts/                # 本地实验产物（❌ gitignore）
```

## 当前口径要点

- **语料库 v2**：旧 corpus-full 800 篇（含 `corpus_id=corpus-full-380f44b069fc`）已删除；重新构建 `corpus-full-v2`（8 领域 × 100 篇；PDF 205 / DOCX 180 / XLSX 105 / MD 310；chunk 500/20；bge-small-zh-v1.5）。先生成 Cluster Ledger（实体/数值/版本账本），再用 `corpus-doc-generate.v1` 生成、程序校验 + `corpus-doc-audit.v1` 审计 + 人工抽检。
- **正式题量**：400 正式题（8 领域 × 50；T1 64/T2 56/T3 80/T4 44/T5 40/T6 36/T7 32/T8 28/T9 20）+ 100 鲁棒性题 = 500；出题文档池 160 篇（8×20）；分集 Dev 80 / Regression-full 240 / Hidden 80（smoke 约 40）。
- **V3 证据口径**：无 `claim.quote` / `evidence_quotes`；证据以 chunk 原文为准；`key_facts` 结构化并与 `expected_answer` 双向一致；judge-answer v2 拆分 gold evidence 与 retrieved context。
- **旧资产已清理**：corpus-small/168 题/420 题/1,000 题旧计划、qset-v1/v2、Schema v1/v2、旧语料/旧数据/旧 artifacts/旧 workspace 均已删除。
- **数据不进 git**：语料源/成品/ledger/manifest/知识卡/数据集/artifacts 本地保留并 gitignore；仓库只提交规则、prompt、脚本、计划与 report/schema。

## 复现入口

```bash
# V3 校验器自测
python3 evals/schema/validate_questions_v3.py --self-test

# 语料 v2 规则/提示词
ls evals/corpus-full/planning/corpus-generation-rules.md \
   evals/corpus-full/prompts/corpus-doc-generate.v1.md \
   evals/corpus-full/prompts/corpus-doc-audit.v1.md

# 旧语料相关检查确认已清空（应无输出/目录不存在）
ls evals/corpus-full/sources evals/corpus-full/files evals/datasets 2>/dev/null || true
```
