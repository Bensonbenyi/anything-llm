# AnythingLLM RAG 评测资产索引

> 评测对象：AnythingLLM RAG 检索 / 生成 / 拒答 / 版本链路 ｜ 平台：Arize Phoenix + OpenTelemetry（OpenInference）
> 当前状态（2026-12-18）：阶段 03（corpus-full-v2 400 篇 + formal-v3.0 200 正式题 + 40 鲁棒性题）、阶段 04（评分器全集、judge 校准、harness、基线快照与 Phoenix Experiment）与阶段 05（四个样板对比实验：rerank on/off、topN 扫描、代码优化 E1、提示词优化 concise-prompt）已完成。基线快照 `evals/baselines/baseline.json`；阶段 05 总览 `evals/reports/p5-summary.md`，分实验报告 `p5-exp1-rerank-on-off.md` / `p5-exp2-topn-sweep.md` / `p5-exp3-code-opt-e1.md` / `p5-exp4-prompt-opt.md`；Phoenix 评测页 http://localhost:6006/datasets/RGF0YXNldDo3/experiments/RXhwZXJpbWVudDox 。

## 核心文档

| 文档 | 说明 |
|---|---|
| [RAG_EVAL_PLAN.md](../RAG_EVAL_PLAN.md) | 完整评测方案（v2.1：语料库 v2 重建 + V3 题集口径 + 指标/trace/评分器/实验/自动化/路线图） |
| [plan/00-README.md](plan/00-README.md) | 分阶段实施计划索引（01 环境 → 02 埋点 → 03 数据集 → 04 评分器 → 05 对比实验 → 06 自动化 → 07 总验收） |
| [plan/03-dataset-construction.md](plan/03-dataset-construction.md) | 当前正式数据集计划（语料库 v2 重建 + 200 正式 + 40 鲁棒性 + 出题 80 篇池 + 防坑） |
| [corpus-full/planning/corpus-generation-rules.md](corpus-full/planning/corpus-generation-rules.md) | 语料库 v2 生成规则：Cluster Ledger、通用/分领域约束、质量门（来自旧语料审计教训） |
| [corpus-full/prompts/corpus-doc-generate.v1.md](corpus-full/prompts/corpus-doc-generate.v1.md) | 单篇语料生成 AI prompt（账本驱动输出契约） |
| [corpus-full/prompts/corpus-doc-audit.v1.md](corpus-full/prompts/corpus-doc-audit.v1.md) | 单篇语料独立审计 AI prompt |
| [ENVIRONMENT.md](ENVIRONMENT.md) | 环境与模型基线清单（max_tokens=8192 等经验） |
| [schema/schema-v3.md](schema/schema-v3.md) | V3 正式题集/知识卡字段口径（`schema-v3-formal`；含鲁棒性字段与 near_miss 复核） |
| [corpus-full/planning/corpus-v2-source-schema.md](corpus-full/planning/corpus-v2-source-schema.md) | 语料库 v2 单篇生成输出契约（对齐 corpus-doc-generate.v1） |
| [corpus-full/planning/cluster-ledger-schema.md](corpus-full/planning/cluster-ledger-schema.md) | 语料库 v2 簇级事实账本 Schema |
| [corpus-full/planning/annotation-sop-v3.md](corpus-full/planning/annotation-sop-v3.md) | 标注 SOP v3（语料生成/审计/题集抽检/judge 校准） |

## 目录结构

```
evals/
├── README.md / ENVIRONMENT.md / package.json
├── plan/                     # 分阶段实施计划（00–07）
├── schema/                   # schema-v3.md + validate_questions_v3.py + samples/v3/（含 fixture-corpus）
├── corpus-full/              # 逻辑与规则（语料数据本地生成、gitignore）
│   ├── planning/             # corpus-generation-rules.md、difficulty-rubric.md
│   ├── prompts/              # 语料生成/审计 prompt + V3 知识卡/出题/judge prompt
│   ├── tools/                # 生成/校验/渲染/灌库/知识卡/出题/judge/实测/分析/导入/冻结工具
│   ├── reports/              # 历史 pilot 经验报告（旧数据已删除，仅作经验记录）
│   └── ledgers/ sources/ files/ knowledge/ manifest.json source-sha256.json   # 语料 v2 重建后本地数据（❌ git）
├── datasets/                 # 本地数据集（❌ gitignore；语料 v2 重建后重新生成）
├── evaluators/               # 阶段 04 评分器：确定性 + LLM-judge（prompt/版本/校准）
├── harness/                  # 阶段 04 执行器：run.js / calibrate.js / lib
├── baselines/                # 基线快照 baseline.json（阶段 04，入库）
├── reports/                  # 阶段 04 基线报告与 judge 校准记录（入库）
└── artifacts/                # 本地实验产物（❌ gitignore）
```

## 当前口径要点

- **语料库 v2**：旧 corpus-full 800 篇（含 `corpus_id=corpus-full-380f44b069fc`）已删除；重新构建 `corpus-full-v2`（8 领域 × 50 篇；PDF 103 / DOCX 88 / XLSX 53 / MD 156；chunk 500/20；bge-small-zh-v1.5）。先生成 Cluster Ledger（实体/数值/版本账本），再用 `corpus-doc-generate.v1` 生成、程序校验 + `corpus-doc-audit.v1` 审计 + 人工抽检。
- **正式题量**：200 正式题（8 领域 × 25；T1 32/T2 28/T3 40/T4 22/T5 20/T6 18/T7 16/T8 14/T9 10）+ 40 鲁棒性题 = 240；出题文档池 80 篇（8×10）；分集 Dev 40 / Regression-full 120 / Hidden 40（smoke 约 20）。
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

# 阶段 04：评分器自测 + judge 校准复算（缓存命中，无 LLM 新调用）
node evals/evaluators/self-test.js
node evals/harness/calibrate.js --records evals/artifacts/p4/calib-baseline/runs.jsonl \
  --gold evals/evaluators/judge-calibration-gold.json \
  --out-dir evals/artifacts/p4-judge-calibration --judge-model glm-4-flash

# 阶段 04：基线报告/快照重聚合与复现性对比
node evals/harness/run.js --suite formal-v3-formal-200 --variant baseline \
  --run-id p4-baseline-200-20261218 --out-dir evals/artifacts/p4/p4-baseline-200 \
  --reaggregate --snapshot-out evals/baselines/baseline.json \
  --report-out evals/reports/baseline-formal-200.md
```
