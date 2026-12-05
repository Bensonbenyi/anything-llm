# corpus-full：v1.0 800 篇企业级评测语料

> 所属：[阶段 03 评测数据集与题集构建](../plan/03-dataset-construction.md) ｜ 方案依据：[第 3.2 节](../docs/03-dataset-design.md) ｜ 状态：**P4 已完成（800 篇 / 8,613 chunk / `corpus_id=corpus-full-380f44b069fc`）**
> 目标：8 领域 × 100 篇 = 800 篇中文虚构文档，每篇 3000–3600 汉字，覆盖 PDF / DOCX / XLSX / Markdown 四种格式；全部通过静态校验后一次性真实灌库，冻结 `corpus-full-v1`。

---

## 1. 存储策略（P4 开始前固定）

| 资产 | 存储方式 | 是否进 git |
|---|---|---|
| `sources/`（md 正文 / json 表格源） | 本地权威源文本 | ❌ 不提交（`.gitignore` 忽略） |
| `manifest.json` / `source-sha256.json` | 本地文档台账与源哈希 | ❌ 不提交 |
| `facts/` | 本地事实候选池 | ❌ 不提交 |
| `files/`（pdf / docx / xlsx / md 成品） | 由 `tools/build_files.py` 从源确定性生成 | ❌ 不提交 |
| `planning/doc-groups.json` | 本地分组结果（由脚本生成） | ❌ 不提交 |
| `tools/`（确定性转换、生成、自检脚本） | 生成逻辑，可重复执行 | ✅ 提交 |
| `planning/`（目标矩阵、规则、蓝图文档） | 配额与规划逻辑 | ✅ 提交 |
| `reports/` | 生成与校验报告 | ✅ 提交 |
| `README.md` | 本文件 | ✅ 提交 |

- 2026-12-05 起执行「数据与逻辑分离」：800 篇源文件、成品、manifest、facts、数据集与灌库日志全部只留本地，不进入 GitHub；仓库只保留脚本、计划、报告与 schema。
- 同一源重复执行 `python3 tools/build_files.py` 必须得到逐字节一致的成品；脚本固定字体、固定文档属性、归一化 zip 时间戳。

## 2. 目录结构

```
evals/corpus-full/
├── README.md                       # 本文件
├── manifest.json                   # 文档台账（分批追加，全部 800 篇最终登记）
├── planning/
│   └── domain-blueprints/          # D1–D8 各 100 篇的批次与文档蓝图
├── sources/                        # 源文本（md / json）
│   └── D1/
├── files/                          # 成品（不进 git，脚本生成）
├── tools/
│   ├── build_files.py              # md→pdf/docx、json→xlsx、md 直出
│   ├── check_corpus.py             # manifest / 源 / 成品 / 字数 / 格式自检
│   ├── refresh_manifest_counts.py  # 回填 char_count_han / char_count_nonspace
│   └── make_source_sha256.py      # 生成 source-sha256.json（800 篇全量后执行）
└── reports/                        # 每批生成与自检记录
```

## 3. 虚构声明

- 语料采用**真实领域 + 虚构内容**：产品说明书、合同、医疗科普、论文、小说、技术文档、财报、新闻均取自真实场景，但品牌、型号、机构、人物、金额、条款、DOI、判例、作品全部虚构。
- 无 PII、无真实个人、无真实判例 / 论文 / 作品、无第三方 license 风险。
- **未使用** AnythingLLM 官方文档或任何真实公开文档，避免预训练污染使"有依据"性质失真。
- 联系方式、热线、价格、认证信息均为虚构占位，不得用于真实业务。

## 4. 格式总分配（800 篇）

| 领域 | PDF | DOCX | XLSX | Markdown | 合计 |
|---|---:|---:|---:|---:|---:|
| D1 产品说明 | 25 | 20 | 25 | 30 | 100 |
| D2 法律合同 | 35 | 45 | 5 | 15 | 100 |
| D3 医疗健康 | 30 | 25 | 15 | 30 | 100 |
| D4 学术论文 | 40 | 10 | 5 | 45 | 100 |
| D5 小说文学 | 10 | 25 | 0 | 65 | 100 |
| D6 技术文档 | 20 | 10 | 5 | 65 | 100 |
| D7 财务商业 | 20 | 25 | 45 | 10 | 100 |
| D8 新闻博客 | 25 | 20 | 5 | 50 | 100 |
| **合计** | **205** | **180** | **105** | **310** | **800** |

## 5. 批次规则

- 每领域 5 批 × 20 篇 = 40 批；每批 = 1 个大家电/主领域产品簇（10 篇）+ 1 个次级产品簇（10 篇），格式统一为 PDF 5 / DOCX 4 / XLSX 5 / MD 6。
- 每批完成后执行 `build_files.py` 与 `check_corpus.py`，记录到 `reports/batch-XX.md`，停下审核；审核通过才进入下一批。
- 同一批禁止全是同一模板：每批由两个不同子领域的产品簇组成，文档形态包含说明书、安装、保修、参数表、配件表、故障手册、FAQ、版本说明、保养手册等。
- 800 篇全部通过静态校验后，一次性走真实摄取链路灌库冻结 `corpus-full-v1`；不允许边生成边改已冻结文档。

## 6. 字数口径

| 类型 | 口径 | 阈值 |
|---|---|---|
| 中文正文（MD/PDF/DOCX） | CJK 汉字数 | 3000–3600 |
| XLSX 表格 | 解析后文本非空白字符数（标题 + sheet 名 + 表头 + 单元格） | ≥1800 |
| D6 英文技术文档 | 英文单词数 / 非空白字符数 | ≥650 词 / ≥3800 字符 |

## 7. 生成与校验

```bash
# 生成全部已登记文档的成品（md 直出；pdf/docx/xlsx 确定性转换）
python3 evals/corpus-full/tools/build_files.py

# 只生成某批
python3 evals/corpus-full/tools/build_files.py --only d1-001,d1-002

# 自检（默认检查 manifest 全部条目）
python3 evals/corpus-full/tools/check_corpus.py --require-count 20

# 回填字数台账
python3 evals/corpus-full/tools/refresh_manifest_counts.py
```

## 8. 批次状态

| 批次 | 领域 / 产品簇 | 文档 | 状态 |
|---|---|---|---|
| 第 1–40 批 | D1–D8 全量 800 篇（每领域 10 簇 × 10 篇） | d1-001 ~ d8-100 | ✅ 生成 / 静态校验 / 真实灌库全部完成 |


> 注：历史 corpus-small（80 篇）是 Pilot 资产，与本目录完全隔离，不混入 corpus-full。