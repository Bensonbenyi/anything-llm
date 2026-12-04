# 阶段 03：评测数据集与题集构建

> 所属：[实施计划索引](00-README.md) ｜ 上一阶段：[02 埋点与 Trace 接入](02-tracing-instrumentation.md) ｜ 下一阶段：[04 评分器与基线](04-evaluators-and-baseline.md)
> 对应方案：第 9 章 Phase 1、第 3 章全章
> 目标：产出一套**可判定、有区分度、有依据、无泄漏**的题集（120~200 题起步），并完成语料指纹版本化与 dev/test/regression 三集划分。题集是标尺，本阶段质量直接决定后续所有结论是否可信。

---

## 前置依赖

- 阶段 01/02 完成：摄取链路可用（能真实灌库）、chunk 与 trace 标识可读取（gold_chunk 标注要用）。

## 任务指令

### 1. 构建 corpus-small 语料池

1. 按第 3.2.1 节分层语料池组建 `corpus-small`（约 20–50 篇、数百到数千 chunk）：优先用 AnythingLLM 自身公开文档与 README 覆盖 L1/L2；补充少量表格/数值密集文档（L3）、同主题多文档（L4）、近义干扰文档（L5）与新旧版本文档（L6）。
2. 语料必须可公开或已脱敏，第三方数据集需检查 license（第 10.2 节）。
3. 通过**真实摄取链路**灌库（collector 解析 → TextSplitter 默认 chunkSize=1000 / chunkOverlap=20 → embedding → LanceDB），不要使用绕过系统的私有灌库方式；记录 chunk_count、embed 总耗时、向量库大小（此即第 7.4 节 Step 3 的首次执行）。

### 2. 生成语料指纹

4. 按第 3.2.3 节生成语料指纹并入库：文件集合稳定哈希 + 切分参数 + embedding 模型 + chunk_count + 创建时间，得到 `corpus_id`。
5. 将"指纹变化即新基线、不可与旧结果直接比较"写入数据集元数据说明。

### 3. 造题（三路并进）

6. 按第 3.4 节 JSONL Schema 造题，总量 120~200 题，覆盖 T1–T7 并尽量贴近第 3.3 节配比。字段要求：
   - T1–T5 必须标注 `gold_chunk_ids`（在灌库后的真实 chunk 中定位支撑段落），否则检索指标无从算起；
   - T6 标 `answerable=false` + 负样本类型 + "为什么语料无法回答"，覆盖绝对/近似/时效三类负样本（第 3.6 节）；
   - T5 带 `history` 前置对话，末轮依赖指代，用于度量 `fillSourceWindow` 回填价值（第 3.7 节）；
   - 每题标 `chat_mode`、`difficulty`、`source_corpus_id`、`created_by` / `reviewed_by`。
7. **路径 A 人工精标**：用于 T5/T6/T7 及种子集，保证判定口径可控。
8. **路径 B LLM 辅助合成**：用于 T1–T4 铺量；必须带答案泄漏检测（问题与答案 n-gram 重叠超阈值即拒）与 ≥20% 人工抽检，抽检错误率 >5% 则重做生成 prompt（第 3.5 节路径 B）。
9. **路径 C 难例挖掘（可选，推荐在阶段 05 前补一轮）**：收集系统答错/检索错的 case 回收为 T7/T2，构造"能区分两个版本"的敏感题。
10. 逐题自查六性质：可判定、有区分度、有依据、无泄漏、可复现、场景化（第 3.1 节）。

### 4. 质量控制与分集

11. test 集候选题全部双人独立标注（question / answer / gold_chunk），主观项计算 Cohen's κ，κ < 0.6 的题型先修订标注规范再重标；争议题第三人仲裁（第 3.5.1 节）。
12. 按分层抽样划分 dev / test / regression（起步规模约 60/40/20）：三集同一语料指纹、同一分类配比；**调参只看 dev，结论只看 test**，regression 集沉淀稳定且跑得快的题供 CI 使用（第 3.8 节）。
13. 将标注规范整理为 SOP 文档（可基于第 3.11 节摘要扩写为实际执行的版本）。

### 5. 入库与 Phoenix 集成

14. 题集 JSONL 按 `evals/datasets/<corpus_id>/` 目录入库 git 管理版本。
15. 将题集灌入 Phoenix Dataset（question 为 input，expected_answer / key_facts / gold_chunk_ids 为 reference 字段），Dataset 元数据绑定 `source_corpus_id` 与语料指纹（第 3.10 节）。

## 交付物

- `evals/datasets/<corpus_id>/*.jsonl`（dev/test/regression 三集）+ 语料指纹清单 + 标注 SOP。
- 语料池本体及其来源说明（大文件可用外部存储 + 指纹引用）。
- Phoenix Dataset（与语料指纹绑定）。
- 双人标注与 κ 检验记录。

## 完成标准（DoD）

- [ ] 每类题型 ≥ 15 题；T1–T5 均有 gold_chunk；T6 均有不可回答原因；T5 均有 history。
- [ ] 抽样 Cohen's κ ≥ 0.6，争议题有仲裁记录。
- [ ] 三集同指纹、同配比，dev/test 使用纪律已成文。
- [ ] 合成题通过泄漏检测与抽检；全部题目过六性质自查。
- [ ] Phoenix Dataset 可读取且与语料指纹绑定。

## 防坑提示

- 没有 gold_chunk 就没有检索指标，后续版本对比会直接失去归因能力——这是本阶段最容易欠的债。
- 警惕"假负样本"：语料里其实有答案却标成不可回答，会让拒答指标整体失真。
- 题集一旦用于调参（dev），就不能再拿它当结论证据（test）。