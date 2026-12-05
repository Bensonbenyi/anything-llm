# 阶段 03：评测数据集与题集构建

> 所属：[实施计划索引](00-README.md) ｜ 上一阶段：[02 埋点与 Trace 接入](02-tracing-instrumentation.md) ｜ 下一阶段：[04 评分器与基线](04-evaluators-and-baseline.md)
> 对应方案：第 9 章 Phase 1、第 3 章全章
> 目标：产出一套**可判定、有区分度、有依据、无泄漏**的题集（PoC 160 题起步，8 领域 × 20 题，dev/test/regression ≈ 80/56/24），并完成语料指纹版本化与三集划分。题集是标尺，本阶段质量直接决定后续所有结论是否可信。

---

## 前置依赖

- 阶段 01/02 完成：摄取链路可用（能真实灌库）、chunk 与 trace 标识可读取（gold_chunk 标注要用）。

## 任务指令

### 1. 构建 corpus-small 语料池

1. 按第 3.2.1 节"8 大领域 × 两层子领域 + L1–L6 检索难点（两维正交）"组建 `corpus-small`：**8 个领域（D1 产品说明 / D2 法律合同 / D3 医疗健康 / D4 学术论文 / D5 小说文学 / D6 技术文档 / D7 财务商业 / D8 新闻博客）各 10 篇，合计 80 篇 / 约 400–640 chunk**；每篇 3000–5000 字。用"领域 × L1–L6"矩阵保证每个领域内部也有难度梯度（多跳落在子领域内多篇之间，跨域干扰由同名异义概念制造）。文档格式整体使用 **`.pdf` / `.docx` / `.xlsx` / `.md`** 四种真实格式，按领域特性分配、不要求每领域全上；**不用 `.html`**，`.doc` 老格式系统不支持统一用 `.docx`，CSV/TXT 二选一已定为 `.xlsx` 与 `.md`；二进制文件用"源 + 确定性生成脚本"管理（见第 3.2.2 节）。
2. 语料采用**真实领域 + 虚构内容**：领域可取真实场景，但品牌/型号/患者/合同主体/论文作者/DOI/小说人物/金额/条款全部虚构；医疗/法律/学术/小说严禁真实个人、判例、论文或作品，无 PII、无第三方 license 风险；**不使用 AnythingLLM 官方文档或其它真实公开文档**（避免预训练污染使"有依据"性质失真，见第 3.2.1 节）。
3. 通过**真实摄取链路**灌库（collector 解析 → TextSplitter `chunkSize=500` / `chunkOverlap=20`（按 bge-small-zh 512-token 窗口校准，见环境清单 K9）→ embedding → LanceDB）；不要使用绕过系统的私有灌库方式；记录 chunk_count、embed 总耗时、向量库大小（此即第 7.4 节 Step 3 的首次执行）。

### 2. 生成语料指纹

4. 按第 3.2.3 节生成语料指纹并入库：文件集合稳定哈希 + 切分参数 + embedding 模型 + chunk_count + 创建时间，得到 `corpus_id`。
5. 将"指纹变化即新基线、不可与旧结果直接比较"写入数据集元数据说明。

### 3. 造题（三路并进）

6. 按第 3.4 节 JSONL Schema 造题，**本阶段 PoC 总量 160 题（8 领域 × 20）**，覆盖 T1–T9 并尽量贴近第 3.3 节配比。字段要求：
   - T1–T6、T8、T9 必须标注 `gold_chunk_ids`（在灌库后的真实 chunk 中定位支撑段落），否则检索指标无从算起；T7 无 gold；
   - T7 标 `answerable=false` + 负样本类型 + "为什么语料无法回答"，绝对/近似/时效三类负样本都要在各领域分布覆盖（第 3.6 节）；
   - T6 带 `history` 前置对话，末轮依赖指代，用于度量 `fillSourceWindow` 回填价值（第 3.7 节）；评测执行时须用**同一 thread 连续发历史消息再发末轮**，才能真实触发回填；
   - 每题标 `domain`、`sub_domain`、`format`、`chat_mode`、`difficulty`、`version_sensitive`、`source_corpus_id`、`created_by` / `reviewed_by`。
7. **路径 A 人工精标**：用于 T6/T7/T8/T9 及种子集，保证判定口径可控。
8. **路径 B LLM 辅助合成**：用于 T1–T5 铺量；必须带答案泄漏检测（问题与答案 n-gram 重叠超阈值即拒）与 ≥20% 人工抽检，抽检错误率 >5% 则重做生成 prompt（第 3.5 节路径 B）。
9. **路径 C 难例挖掘（可选，推荐在阶段 05 前补一轮）**：收集系统答错/检索错的 case 回收为 T8/T3，构造"能区分两个版本"的敏感题。
10. 逐题自查六性质：可判定、有区分度、有依据、无泄漏、可复现、场景化（第 3.1 节）。

### 4. 质量控制与分集

11. test 集候选题由**两个不同 prompt / 模型的 LLM 各独立标注一遍**（question / answer / gold_chunk），计算 LLM–LLM 的 Cohen's κ，κ < 0.6 的题型先修订标注规范再重标；不一致的争议题由人工仲裁（第 3.5.1 节）。报告中**如实注明这是 LLM–LLM agreement + 人工仲裁，而非人类双人 κ**（单人项目不伪造双人标注）。
12. 按 **`domain × sub_domain × category`** 分层抽样划分 dev / test / regression（PoC 160 题，每领域 dev 10 / test 7 / regression 3，合计约 80/56/24）：三集同一语料指纹、同一领域/子领域/题型配比；**调参只看 dev，结论只看 test**，regression 集沉淀稳定且跑得快的题供 CI 使用（第 3.8 节）。
13. 将标注规范整理为 SOP 文档（可基于第 3.11 节摘要扩写为实际执行的版本）。

### 5. 入库与 Phoenix 集成

14. 题集 JSONL 按 `evals/datasets/<corpus_id>/` 目录入库 git 管理版本。
15. 将题集灌入 Phoenix Dataset（question 为 input，expected_answer / key_facts / gold_chunk_ids 为 reference 字段），Dataset 元数据绑定 `source_corpus_id` 与语料指纹（第 3.10 节）。

## 交付物

- `evals/datasets/<corpus_id>/*.jsonl`（dev/test/regression 三集）+ 语料指纹清单 + 标注 SOP。
- 语料池本体及其来源说明（大文件可用外部存储 + 指纹引用）。
- Phoenix Dataset（与语料指纹绑定）。
- LLM–LLM 交叉标注一致性（Cohen's κ）与人工仲裁记录（如实注明非人类双人 κ）。

## 完成标准（DoD）

- [ ] 每领域 T1–T9 各 ≥ 1 题且三难度齐全；整体每类 ≥ 10（T9 ≥ 8）；T1–T6/T8/T9 均有 gold_chunk；T7 均有不可回答原因；T6 均有 history；PDF/DOCX/XLSX/MD 四种格式均出现。
- [ ] 双 LLM 交叉标注的抽样 Cohen's κ ≥ 0.6（如实记为 LLM–LLM agreement），争议题有人工仲裁记录。
- [ ] 三集同指纹、按领域×子领域×题型分层同配比，dev/test 使用纪律已成文。
- [ ] 合成题通过泄漏检测与抽检；全部题目过六性质自查。
- [ ] Phoenix Dataset 可读取且与语料指纹绑定。

## 防坑提示

- 没有 gold_chunk 就没有检索指标，后续版本对比会直接失去归因能力——这是本阶段最容易欠的债。
- 警惕"假负样本"：语料里其实有答案却标成不可回答，会让拒答指标整体失真。
- 题集一旦用于调参（dev），就不能再拿它当结论证据（test）。