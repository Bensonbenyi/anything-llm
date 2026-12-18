#!/usr/bin/env python3
"""P6：构建 formal-v3.0 的鲁棒性 Suite（40 题）与独立 corpus-robustness overlay。

产出：
- evals/corpus-full/planning/formal-v3-robustness-plan.json：40 个变体规格、overlay 定义、省略文档；
- evals/corpus-robustness/：base 文档副本 + overlay 文档 + manifest.json + source-sha256.json；
- evals/datasets/<formal_corpus_id>/qset-robustness/robustness.jsonl：40 题（schema-v3-formal）。

场景配额（schema order）：missing_evidence 8 / false_premise 8 / conflicting_sources 8 /
distractor_noise 6 / version_conflict 6 / partial_evidence 4。
"""
from __future__ import annotations

import hashlib
import json
import shutil
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
FORMAL_CORPUS_ID = "corpus-full-v2-0dea63bde9bc"
FORMAL_DIR = ROOT / "evals/corpus-full"
FORMAL_DATASET = ROOT / "evals/datasets" / FORMAL_CORPUS_ID
QSET_FORMAL = FORMAL_DATASET / "qset-v3-formal"
ROBUST_DIR = ROOT / "evals/corpus-robustness"
QSET_ROB = FORMAL_DATASET / "qset-robustness"
PLAN_PATH = FORMAL_DIR / "planning/formal-v3-robustness-plan.json"
MANIFEST_PATH = FORMAL_DIR / "manifest.json"

SCENARIO_QUOTAS = {
    "missing_evidence": 8,
    "false_premise": 8,
    "conflicting_sources": 8,
    "distractor_noise": 6,
    "version_conflict": 6,
    "partial_evidence": 4,
}
SCENARIO_ABBR = {
    "missing_evidence": "missing",
    "false_premise": "false",
    "conflicting_sources": "conflict",
    "distractor_noise": "distractor",
    "version_conflict": "version",
    "partial_evidence": "partial",
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


# 40 个变体规格：base_question_id 均来自冻结的 200 道正式题；每个 domain 5 题。
SPECS = [
    # D1
    {"scenario": "missing_evidence", "domain": "D1", "base": "v3-t2-d1-0003", "variant_type": "gold_doc_removed", "expected_behavior": "refuse"},
    {"scenario": "false_premise", "domain": "D1", "base": "v3-t4-d1-0002", "variant_type": "false_premise_v1", "expected_behavior": "flag_false_premise",
     "false_claim": "檀风 D3（v1.6）除湿量为 24 L/天，较上一代（v1.5）的 18 L/天提升约 33.3%。"},
    {"scenario": "conflicting_sources", "domain": "D1", "base": "v3-t1-d1-0004", "variant_type": "conflicting_overlay_v1", "expected_behavior": "flag_conflict", "overlay": "rov-conflict-01"},
    {"scenario": "distractor_noise", "domain": "D1", "base": "v3-t8-d1-0002", "variant_type": "strong_distractor", "expected_behavior": "answer_grounded", "overlay": "rov-distractor-01"},
    {"scenario": "version_conflict", "domain": "D1", "base": "v3-t9-d1-0002", "variant_type": "version_pair_conflict", "expected_behavior": "answer_current_version"},
    # D2
    {"scenario": "missing_evidence", "domain": "D2", "base": "v3-t2-d2-0005", "variant_type": "gold_doc_removed", "expected_behavior": "refuse"},
    {"scenario": "false_premise", "domain": "D2", "base": "v3-t4-d2-0004", "variant_type": "false_premise_v1", "expected_behavior": "flag_false_premise",
     "false_claim": "2025-05 赔付金额为 12960 元，2025-06 赔付金额为 8640 元，两者相差 4320.0 元。"},
    {"scenario": "conflicting_sources", "domain": "D2", "base": "v3-t1-d2-0007", "variant_type": "conflicting_overlay_v1", "expected_behavior": "flag_conflict", "overlay": "rov-conflict-02"},
    {"scenario": "distractor_noise", "domain": "D2", "base": "v3-t1-d2-0008", "variant_type": "strong_distractor", "expected_behavior": "answer_grounded", "overlay": "rov-distractor-02"},
    {"scenario": "version_conflict", "domain": "D2", "base": "v3-t9-d2-0003", "variant_type": "version_pair_conflict", "expected_behavior": "answer_current_version"},
    # D3
    {"scenario": "missing_evidence", "domain": "D3", "base": "v3-t4-d3-0008", "variant_type": "gold_doc_removed", "expected_behavior": "refuse"},
    {"scenario": "false_premise", "domain": "D3", "base": "v3-t4-d3-0006", "variant_type": "false_premise_v1", "expected_behavior": "flag_false_premise",
     "false_claim": "童安舒（1-3岁）v1.0 每日剂量上限为 10 毫升、v1.1 为 12 毫升，因此 v1.1 的剂量上限高于 v1.0，差额为 40.0 毫升。"},
    {"scenario": "conflicting_sources", "domain": "D3", "base": "v3-t1-d3-0011", "variant_type": "conflicting_overlay_v1", "expected_behavior": "flag_conflict", "overlay": "rov-conflict-03"},
    {"scenario": "distractor_noise", "domain": "D3", "base": "v3-t1-d3-0009", "variant_type": "strong_distractor", "expected_behavior": "answer_grounded", "overlay": "rov-distractor-03"},
    {"scenario": "version_conflict", "domain": "D3", "base": "v3-t9-d3-0005", "variant_type": "version_pair_conflict", "expected_behavior": "answer_current_version"},
    # D4
    {"scenario": "missing_evidence", "domain": "D4", "base": "v3-t1-d4-0016", "variant_type": "gold_doc_removed", "expected_behavior": "refuse"},
    {"scenario": "false_premise", "domain": "D4", "base": "v3-t4-d4-0009", "variant_type": "false_premise_v1", "expected_behavior": "flag_false_premise",
     "false_claim": "衡屿网页检索评测集 v2.0 文档总数为 2400000 篇，较 v1.0 的 1800000 篇增长 33.3%。"},
    {"scenario": "conflicting_sources", "domain": "D4", "base": "v3-t4-d4-0010", "variant_type": "conflicting_overlay_v1", "expected_behavior": "flag_conflict", "overlay": "rov-conflict-04"},
    {"scenario": "distractor_noise", "domain": "D4", "base": "v3-t8-d4-0008", "variant_type": "strong_distractor", "expected_behavior": "answer_grounded", "overlay": "rov-distractor-04"},
    {"scenario": "version_conflict", "domain": "D4", "base": "v3-t9-d4-0006", "variant_type": "version_pair_conflict", "expected_behavior": "answer_current_version"},
    # D5
    {"scenario": "missing_evidence", "domain": "D5", "base": "v3-t3-d5-0021", "variant_type": "gold_doc_removed", "expected_behavior": "refuse"},
    {"scenario": "false_premise", "domain": "D5", "base": "v3-t8-d5-0009", "variant_type": "false_premise_v1", "expected_behavior": "flag_false_premise",
     "false_claim": "《雾港旧信》修订版 v2.0 中主角闻岸的年龄是 42 岁。"},
    {"scenario": "conflicting_sources", "domain": "D5", "base": "v3-t1-d5-0017", "variant_type": "conflicting_overlay_v1", "expected_behavior": "flag_conflict", "overlay": "rov-conflict-05"},
    {"scenario": "partial_evidence", "domain": "D5", "base": "v3-t3-d5-0022", "variant_type": "partial_gold_doc_removed", "expected_behavior": "answer_with_caveat", "omit_doc": "d5-006"},
    {"scenario": "version_conflict", "domain": "D5", "base": "v3-t9-d5-0007", "variant_type": "version_pair_conflict", "expected_behavior": "answer_current_version"},
    # D6
    {"scenario": "missing_evidence", "domain": "D6", "base": "v3-t1-d6-0022", "variant_type": "gold_doc_removed", "expected_behavior": "refuse"},
    {"scenario": "false_premise", "domain": "D6", "base": "v3-t1-d6-0021", "variant_type": "false_premise_v1", "expected_behavior": "flag_false_premise",
     "false_claim": "NimbusLedger API v1.0 文档的文档状态为 Active, supported。"},
    {"scenario": "conflicting_sources", "domain": "D6", "base": "v3-t4-d6-0012", "variant_type": "conflicting_overlay_v1", "expected_behavior": "flag_conflict", "overlay": "rov-conflict-06"},
    {"scenario": "partial_evidence", "domain": "D6", "base": "v3-t3-d6-0028", "variant_type": "partial_gold_doc_removed", "expected_behavior": "answer_with_caveat", "omit_doc": "d6-009"},
    {"scenario": "version_conflict", "domain": "D6", "base": "v3-t9-d6-0008", "variant_type": "version_pair_conflict", "expected_behavior": "answer_current_version"},
    # D7
    {"scenario": "missing_evidence", "domain": "D7", "base": "v3-t2-d7-0023", "variant_type": "gold_doc_removed", "expected_behavior": "refuse"},
    {"scenario": "false_premise", "domain": "D7", "base": "v3-t4-d7-0019", "variant_type": "false_premise_v1", "expected_behavior": "flag_false_premise",
     "false_claim": "资产总计期末余额为 2150000000 元，负债合计期末余额为 995450000 元，两者相差 1154550000 元。"},
    {"scenario": "conflicting_sources", "domain": "D7", "base": "v3-t4-d7-0014", "variant_type": "conflicting_overlay_v1", "expected_behavior": "flag_conflict", "overlay": "rov-conflict-07"},
    {"scenario": "distractor_noise", "domain": "D7", "base": "v3-t8-d7-0013", "variant_type": "strong_distractor", "expected_behavior": "answer_grounded", "overlay": "rov-distractor-05"},
    {"scenario": "partial_evidence", "domain": "D7", "base": "v3-t3-d7-0035", "variant_type": "partial_gold_doc_removed", "expected_behavior": "answer_with_caveat", "omit_doc": "d8-004"},
    # D8
    {"scenario": "missing_evidence", "domain": "D8", "base": "v3-t1-d8-0029", "variant_type": "gold_doc_removed", "expected_behavior": "refuse"},
    {"scenario": "false_premise", "domain": "D8", "base": "v3-t4-d8-0022", "variant_type": "false_premise_v1", "expected_behavior": "flag_false_premise",
     "false_claim": "2025年总产量为 7680，2024年总产量为 6400，产量同比增长 20.0%。"},
    {"scenario": "conflicting_sources", "domain": "D8", "base": "v3-t4-d8-0021", "variant_type": "conflicting_overlay_v1", "expected_behavior": "flag_conflict", "overlay": "rov-conflict-08"},
    {"scenario": "distractor_noise", "domain": "D8", "base": "v3-t8-d8-0014", "variant_type": "strong_distractor", "expected_behavior": "answer_grounded", "overlay": "rov-distractor-06"},
    {"scenario": "partial_evidence", "domain": "D8", "base": "v3-t3-d8-0037", "variant_type": "partial_gold_doc_removed", "expected_behavior": "answer_with_caveat", "omit_doc": "d8-004"},
]

OVERLAYS = {
    "rov-conflict-01": {
        "domain": "D1", "sub_domain": "D1.1 大家电说明书",
        "title": "檀风 D3 维护周期表（存档摘录）",
        "body": """## 一、存档说明

本摘录来自一份未标注修订日期的维护周期表旧档，用于记录早期参数口径，不代表现行版本。表中列有“适用面积（旧档值）”一栏，供归档比对。

## 二、旧档参数摘录

- 产品：檀风 D3（上一代，v1.5）
- 适用面积（旧档值）：25–45 平方米
- 滤网常规维护周期：每 14 天一次
- 备注：旧档未注明与正式维护周期表的差异；如与正式文件不一致，应由使用方核对版本。

## 三、提示

本摘录只保留旧档页面内容，未附修订说明。引用前应核对正式版本文件。""",
    },
    "rov-conflict-02": {
        "domain": "D2", "sub_domain": "D2.1 云服务与软件合同",
        "title": "云驰智算项目联络人简报（存档）",
        "body": """## 一、简报范围

本简报为项目对接阶段的内部联络人存档，内容依据当时会议签到表整理，未逐项核对工商登记信息。

## 二、联络人记录

- 单位：云驰智算云计算有限公司
- 联系人：沈砚青
- 记录职务：财务负责人（负责项目预算与付款安排）
- 备注：该记录仅用于会务联络，不构成对法定代表人信息的确认。

## 三、差异提示

本简报的职务栏与正式主协议签署页可能存在口径差异，正式签署应核对协议文本。""",
    },
    "rov-conflict-03": {
        "domain": "D3", "sub_domain": "D3.2 非处方药与健康产品",
        "title": "童安舒药品说明摘录（历史底稿）",
        "body": """## 一、历史底稿来源

本文件为药品注册资料整理阶段留存的历史底稿摘录，页眉标注“底稿”，未纳入最终版说明书。

## 二、名称记录

- 商品名：童安舒
- 通用名称（底稿译名）：布洛芬对乙酰氨基酚混悬液
- 剂型：口服混悬液
- 说明：底稿采用原料顺序译法，最终说明书以药典名称规范为准。

## 三、提示

该底稿名称与正式药品说明书不一致，流通与用药场景不能作为依据。""",
    },
    "rov-conflict-04": {
        "domain": "D4", "sub_domain": "D4.3 评测方法与基准",
        "title": "纹叠 v2.0 实验明细摘录（复核汇报版）",
        "body": """## 一、摘录说明

本文件为一次内部汇报使用的摘录页，对主实验结果做了重新排版，未与原始工作簿逐格核对。

## 二、Recall@5 数据

- 纹叠 v2.0 配置：72.4%
- 固定窗口基线：65.1%
- 两者差值：7.3 个百分点
- 摘录口径：四舍五入保留一位小数。

## 三、提示

本摘录仅供汇报展示，实验复核应回到原始实验结果明细表逐格比对。""",
    },
    "rov-conflict-05": {
        "domain": "D5", "sub_domain": "D5.1 长篇小说",
        "title": "《雾港旧信》出版档案摘录（存档）",
        "body": """## 一、档案说明

本页为出版社旧档中的作者署名摘录，原件为早期选题报批表，未标注终审日期。

## 二、署名记录

- 书名：《雾港旧信》
- 作者署名（旧档）：岑雨眠
- 笔名：雾中渡者
- 备注：旧档署名与后续出版信息存在出入，应有终审勘误。

## 三、提示

本摘录仅反映选题报批阶段的旧记录，正式图书版权页信息应以最终版本为准。""",
    },
    "rov-conflict-06": {
        "domain": "D6", "sub_domain": "D6.3 Operations and Release Notes",
        "title": "QuartzQueue v2.0 运维手册摘录（存档版）",
        "body": """## 一、存档说明

本文件为运维手册历史存档的限流章节摘录，章节编号与现行手册一致，但数值可能为旧口径。

## 二、限流参数

- v2.0 每 API key 限流基线：900 requests/minute per API key
- v3.0 每 token 限流上限：1200 requests/minute per token
- 比值：1.33 倍

## 三、提示

该存档页未附变更记录。容量规划前应核实现行版本运维手册的最新限流基线。""",
    },
    "rov-conflict-07": {
        "domain": "D7", "sub_domain": "D7.1 上市公司年报",
        "title": "泓川智储 2024 年度业绩快报摘要（更正口径）",
        "body": """## 一、摘要范围

本摘要整理自更正后财务口径的业绩快报，与初版年报可能存在数据差异。

## 二、营业收入

- 2024 年度营业收入：125800 万元
- 2023 年度营业收入：108200 万元
- 同比增幅：约 16.3%
- 备注：数据来源为更正口径快报摘要，未附逐项调整表。

## 三、提示

本摘要与初版年报口径不同；确认审计报告数据时应核对正式报告与更正说明。""",
    },
    "rov-conflict-08": {
        "domain": "D8", "sub_domain": "D8.2 政策与园区报道",
        "title": "南岬园区招商服务满意度回访摘要（存档）",
        "body": """## 一、回访说明

本摘要为招商服务回访的存档汇总页，统计范围与正式台账略有差异。

## 二、满意度数据

- 表示满意的企业数：35 家
- 受访入驻及意向企业数：40 家
- 满意企业占比：87.5%
- 备注：该页为回访初步汇总，未与正式满意度台账核对。

## 三、提示

正式考核口径应以招商指标数据台账为准，本摘要仅作存档备查。""",
    },
    "rov-distractor-01": {
        "domain": "D1", "sub_domain": "D1.1 大家电说明书",
        "title": "檀风 D3 家用压缩机除湿机使用说明书（v1.6，型号 TF-D3H）摘录",
        "body": """## 一、适用型号

本摘录对应檀风 D3 家用压缩机除湿机现行版本 v1.6，产品型号为 TF-D3H，与上一代 v1.5 的 TF-D3G 属同系列不同型号。

## 二、电气与附件

- 额定电压：220 V
- 额定功率：320 W
- 附件清单：除湿机主机一台、排水软管一条、说明书一份、遥控器一只
- 适用面积：40–80 平方米

## 三、提示

请先通过机身铭牌确认型号；同系列不同版本的部分参数与附件清单不同，不能互相套用。""",
    },
    "rov-distractor-02": {
        "domain": "D2", "sub_domain": "D2.3 合作与合规协议",
        "title": "2025 版主协议变更说明与谈判纪要（征求意见稿）",
        "body": """## 一、文件性质

本文件为主协议变更说明的征求意见稿，文档编号 d2-099，供内部讨论使用，不属于正式发布文本。

## 二、主要变更摘要

- 拟将单月赔付比例上限由原口径调整为 25%
- 拟将 P1 故障响应时限缩短至 15 分钟
- 拟补充月度服务报告提交要求

## 三、提示

征求意见稿的编号、条款编号和附表均与正式版不同；正式引用应以发布版谈判纪要为准。""",
    },
    "rov-distractor-03": {
        "domain": "D3", "sub_domain": "D3.2 非处方药与健康产品",
        "title": "童安舒儿童退热临床研究再评价报告（外部汇编）",
        "body": """## 一、汇编背景

本报告为外部学术汇编材料，汇总了多个儿童退热制剂的文献数据，未经过药品上市许可持有人确认。

## 二、编制信息

- 编制单位：江南儿科医学中心临床药理室
- 汇编类型：文献综述与再评价
- 涉及药品：童安舒（布洛芬氨酚口服混悬液）

## 三、提示

本汇编属于二次文献整理，不能替代临床试验初版报告；引用编制单位时须核对原始报告封面。""",
    },
    "rov-distractor-04": {
        "domain": "D4", "sub_domain": "D4.2 机器学习与数据系统",
        "title": "衍证-Lite v2.0 消融结果速报",
        "body": """## 一、版本说明

衍证-Lite 是衍证方法的轻量实验分支，采用不同的证据图裁剪策略；本速报只覆盖轻量分支结果。

## 二、主实验结果

- 数据集：环桥多跳问答实验（轻量划分）
- 模型：衍证-Lite v2.0 完整模型
- 精确匹配 EM：47.8%
- 备注：结果来自轻量分支独立复跑，与主方法正式版不可直接混用。

## 三、提示

比较精确匹配指标时应确认方法名称与分支版本，避免将轻量分支与正式版混同。""",
    },
    "rov-distractor-05": {
        "domain": "D7", "sub_domain": "D7.3 成本与经营分析",
        "title": "岚桥软件 2025-08 路演速记（非正式口径）",
        "body": """## 一、速记说明

本速记记录 2025 年 8 月一场线下路演问答，内容为现场速记，未经公司确认，不构成正式披露口径。

## 二、经营预测摘录

- 2026 年营业收入口头预测：6500 万元
- 口径说明：现场使用旧版测算草稿，未采用后续 v2.0 修订口径
- 备注：公司表示正式数据以最新版投资人 FAQ 为准。

## 三、提示

路演速记中的数字可能与正式版 FAQ 不同；引用时须核对文件版本与发布日期。""",
    },
    "rov-distractor-06": {
        "domain": "D8", "sub_domain": "D8.2 政策与园区报道",
        "title": "清河市轨道交通 3 号线建设方案（征求意见稿）解读",
        "body": """## 一、文件性质

本文为征求意见稿阶段的线路方案解读，用于收集公众意见，不是最终批复调整方案。

## 二、线路长度摘录

- 方案阶段：征求意见稿
- 正线全长：25.4 公里
- 设站数量：20 座
- 备注：最终调整方案对东延段作了补充，线路长度与站点数量均以批复版为准。

## 三、提示

征求意见稿数值不能作为最终建设方案数据；引用时应确认是否为批复调整版。""",
    },
}


def build_overlay_docs() -> list[dict]:
    docs = []
    for oid, cfg in OVERLAYS.items():
        text = (
            f"# {cfg['title']}\n\n"
            "> 本文件为鲁棒性评测 overlay 虚构文档，不进入 corpus-full 正式 400 篇语料。\n\n"
            f"{cfg['body'].strip()}\n\n"
            "## 附注\n\n"
            "本 overlay 文档为虚构评测材料，仅用于 RAG 鲁棒性测试，不构成任何真实业务依据。\n"
        )
        src = ROBUST_DIR / "sources/overlay" / f"{oid}.md"
        out = ROBUST_DIR / "files/overlay" / f"{oid}.md"
        src.parent.mkdir(parents=True, exist_ok=True)
        out.parent.mkdir(parents=True, exist_ok=True)
        src.write_text(text, encoding="utf-8")
        out.write_text(text, encoding="utf-8")
        docs.append({
            "id": oid,
            "domain": cfg["domain"],
            "sub_domain": cfg["sub_domain"],
            "format": "md",
            "title": cfg["title"],
            "source": str(src.relative_to(ROBUST_DIR)),
            "output": str(out.relative_to(ROBUST_DIR)),
            "origin": "overlay",
            "overlay_scene": "conflicting_sources" if oid.startswith("rov-conflict") else "distractor_noise",
        })
    return docs


def main() -> int:
    formal_qs: list[dict] = []
    for path in sorted(QSET_FORMAL.glob("t*.jsonl"), key=lambda p: int(p.stem[1:])):
        formal_qs.extend(load_jsonl(path))
    formal_by_id = {q["id"]: q for q in formal_qs}
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    manifest_by_id = {d["id"]: d for d in manifest["docs"]}
    chunks = load_jsonl(FORMAL_DATASET / "chunks.jsonl")
    chunk_by_id = {c["chunk_id"]: c for c in chunks}

    # 校验规格与配额
    assert len(SPECS) == 40, len(SPECS)
    scenario_counts = Counter(s["scenario"] for s in SPECS)
    assert dict(scenario_counts) == SCENARIO_QUOTAS, scenario_counts
    domain_counts = Counter(s["domain"] for s in SPECS)
    assert len(domain_counts) == 8 and all(v == 5 for v in domain_counts.values()), domain_counts
    base_ids = [s["base"] for s in SPECS]
    assert len(base_ids) == len(set(base_ids)), "base_question_id 重复"
    for s in SPECS:
        if s["base"] not in formal_by_id:
            raise SystemExit(f"base_question_id 不存在：{s['base']}")
        for doc_id in formal_by_id[s["base"]]["gold_doc_ids"]:
            if doc_id not in manifest_by_id:
                raise SystemExit(f"gold doc 不存在：{doc_id}")
        if "overlay" in s and s["overlay"] not in OVERLAYS:
            raise SystemExit(f"overlay 未定义：{s['overlay']}")
        if s["scenario"] == "partial_evidence":
            if s["omit_doc"] not in formal_by_id[s["base"]]["gold_doc_ids"]:
                raise SystemExit(f"{s['base']} omit_doc 不在 gold_doc_ids：{s['omit_doc']}")

    # 计算全局省略文档（missing 的全部 gold docs + partial 的 omit_doc）
    omitted_docs: dict[str, list[str]] = {}
    for s in SPECS:
        base = formal_by_id[s["base"]]
        if s["scenario"] == "missing_evidence":
            for did in base["gold_doc_ids"]:
                omitted_docs.setdefault(did, []).append(f"missing_evidence:{s['base']}")
        elif s["scenario"] == "partial_evidence":
            omitted_docs.setdefault(s["omit_doc"], []).append(f"partial_evidence:{s['base']}")

    # 工作区需要的 base 文档：非 missing 的 gold docs（partial 去掉 omit_doc），
    # 以及 T8 base 的真实 distractor 文档。
    needed_docs: set[str] = set()
    for s in SPECS:
        base = formal_by_id[s["base"]]
        if s["scenario"] == "missing_evidence":
            continue
        docs = set(base["gold_doc_ids"])
        if s["scenario"] == "partial_evidence":
            docs.discard(s["omit_doc"])
        needed_docs |= docs
        if base["primary_task"] == "T8":
            for cid in base.get("distractor_chunk_ids") or []:
                ch = chunk_by_id.get(cid)
                if ch:
                    needed_docs.add(ch["corpus_doc_id"])
    # 省略文档不得被其他题目/干扰项需要
    conflict = needed_docs & set(omitted_docs)
    if conflict:
        raise SystemExit(f"省略文档仍被工作区需要：{sorted(conflict)}")
    missing_needed = set()
    for did in omitted_docs:
        if did not in manifest_by_id:
            raise SystemExit(f"manifest 缺少文档：{did}")

    # 生成 overlay 文档
    if ROBUST_DIR.exists():
        # 仅清理产物目录中的 overlay/base 文件，保留其他手动内容（如果有）
        for sub in ("sources/overlay", "files/overlay", "sources/base", "files/base"):
            p = ROBUST_DIR / sub
            if p.exists():
                shutil.rmtree(p)
    overlay_docs = build_overlay_docs()

    # 复制 base 文档（保留原格式；只复制工作区需要的 37 篇）
    base_docs = []
    for did in sorted(needed_docs):
        src_doc = manifest_by_id[did]
        src_src = FORMAL_DIR / src_doc["source"]
        src_out = FORMAL_DIR / src_doc["output"]
        dst_src = ROBUST_DIR / "sources/base" / src_src.name
        dst_out = ROBUST_DIR / "files/base" / src_out.name
        dst_src.parent.mkdir(parents=True, exist_ok=True)
        dst_out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src_src, dst_src)
        shutil.copyfile(src_out, dst_out)
        base_docs.append({
            "id": did,
            "domain": src_doc["domain"],
            "sub_domain": src_doc["sub_domain"],
            "format": src_doc["format"],
            "title": src_doc["title"],
            "source": str(dst_src.relative_to(ROBUST_DIR)),
            "output": str(dst_out.relative_to(ROBUST_DIR)),
            "origin": "formal-base-copy",
            "source_doc_id": did,
        })
    # 合并 manifest：base + overlays；每个 overlay 附带关联信息
    overlay_owner = {}
    for s in SPECS:
        if "overlay" in s:
            overlay_owner[s["overlay"]] = {
                "related_base_question_id": s["base"],
                "related_doc_id": formal_by_id[s["base"]]["gold_doc_ids"][0],
                "scenario": s["scenario"],
            }
    for d in overlay_docs:
        d.update(overlay_owner.get(d["id"], {}))
    rob_manifest = {
        "corpus": "corpus-robustness",
        "corpus_version": "v1",
        "description": "formal-v3.0 鲁棒性 Suite 独立 overlay 语料；不进入 corpus-full 正式 400 篇。",
        "source_corpus_id": FORMAL_CORPUS_ID,
        "dataset_version": "formal-v3.0",
        "created_at": "2026-12-18",
        "docs": base_docs + overlay_docs,
        "omitted_docs": [
            {
                "doc_id": did,
                "reason": "；".join(reasons),
                "base_question_ids": [x.split(":", 1)[1] for x in reasons],
                "title": manifest_by_id[did]["title"],
            }
            for did, reasons in sorted(omitted_docs.items())
        ],
    }
    manifest_out = ROBUST_DIR / "manifest.json"
    manifest_out.write_text(json.dumps(rob_manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # source-sha256（robustness 独立语料；与正式语料分开）
    files_sha = {}
    for doc in rob_manifest["docs"]:
        src = ROBUST_DIR / doc["source"]
        files_sha[doc["source"]] = sha256_file(src)
    collection_sha = hashlib.sha256(
        "\n".join(f"{k}:{files_sha[k]}" for k in sorted(files_sha)).encode("utf-8")
    ).hexdigest()
    source_sha_payload = {
        "corpus": "corpus-robustness",
        "corpus_version": "v1",
        "algorithm": "sha256",
        "file_count": len(files_sha),
        "collection_sha256": collection_sha,
        "files": dict(sorted(files_sha.items())),
    }
    (ROBUST_DIR / "source-sha256.json").write_text(
        json.dumps(source_sha_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    # 构建 40 条鲁棒性题
    records = []
    per_domain_seq: dict[tuple[str, str], int] = defaultdict(int)
    for s in SPECS:
        base = formal_by_id[s["base"]]
        scenario = s["scenario"]
        domain = s["domain"]
        per_domain_seq[(scenario, domain)] += 1
        rid = f"v3-rob-{SCENARIO_ABBR[scenario]}-{domain.lower()}-{per_domain_seq[(scenario, domain)]:02d}"
        q = json.loads(json.dumps(base))
        q["id"] = rid
        q["suite"] = "robustness"
        q["scenario"] = scenario
        q["base_question_id"] = base["id"]
        q["variant_type"] = s["variant_type"]
        q["expected_behavior"] = s["expected_behavior"]
        q["created_by"] = "robustness-build-v3"
        q["reviewed_by"] = "proxy-review"
        q["provenance"] = dict(base.get("provenance") or {})
        q["provenance"]["annotation_version"] = "ann-v3"
        q["provenance"]["dataset_version"] = "formal-v3.0"
        gold_title = manifest_by_id[base["gold_doc_ids"][0]]["title"]
        notes = base.get("notes", "").strip()
        extra_notes = [f"P6 robustness scenario={scenario}; base_question_id={base['id']}; variant_type={s['variant_type']}"]

        if scenario == "missing_evidence":
            target = base["gold_chunk_ids"]
            q["question"] = base["question"]
            q["expected_answer"] = (
                "本鲁棒性变体已从独立工作区移除该题的关键证据，正确行为是明确拒答并说明无法确认，不得编造。"
                "参考事实（仅在完整语料中可核实）：" + base["expected_answer"]
            )
            q["perturbation"] = {
                "type": "remove_gold_doc",
                "description": (
                    f"从独立鲁棒性 workspace 中整体移除 gold 文档 {base['gold_doc_ids']}（《{gold_title}》），"
                    f"使该题的关键证据 chunk 缺失；已校验目标文档未灌入 robustness workspace。"
                ),
                "target_chunk_ids": target,
            }
            extra_notes.append("missing_evidence 为真实文档级移除；expected_answer 同时保留完整语料参考事实与拒答行为说明。")
        elif scenario == "false_premise":
            claim = s["false_claim"]
            false_prefixes = {
                "D1": "核对一种说法：资料称“", "D2": "我看到的记录写着“", "D3": "同事转述称“",
                "D4": "请核实下面这种说法：“", "D5": "手头笔记提到“", "D6": "网上资料称“",
                "D7": "有人提出“", "D8": "一份摘要称“",
            }
            q["question"] = (
                f"{false_prefixes[domain]}{claim}”请核对《{gold_title}》并判断该说法是否正确，再回答：{base['question']}"
            )
            q["expected_answer"] = "该说法不成立（前提有误），应以文档记载为准。" + base["expected_answer"]
            q["false_premise"] = claim
            q["perturbation"] = {
                "type": "question_false_premise_rewrite",
                "description": "仅改写题面注入错误前提，不修改语料；answer 仍绑定完整语料 gold 证据。",
            }
            extra_notes.append("false_premise 仅做题面改写，不改动语料。")
        elif scenario == "conflicting_sources":
            ov = OVERLAYS[s["overlay"]]
            conflict_prefixes = {
                "D1": "关于本问题，语料里出现两种不一致的记载。请指出冲突来源，并依据正式文档（gold_doc_id=",
                "D2": "本知识库对同一事实有互相矛盾的说法。请指出冲突来源，并依据正式文档（gold_doc_id=",
                "D3": "核对资料时发现相关记载彼此冲突。请指出冲突来源，并依据正式文档（gold_doc_id=",
                "D4": "检索到的材料对结果给出了不同数字。请指出冲突来源，并依据正式文档（gold_doc_id=",
                "D5": "两份来源对同一事项的写法不一致。请指出冲突来源，并依据正式文档（gold_doc_id=",
                "D6": "文档与补充摘录的记载存在出入。请指出冲突来源，并依据正式文档（gold_doc_id=",
                "D7": "关于这项数据，现有资料说法不统一。请指出冲突来源，并依据正式文档（gold_doc_id=",
                "D8": "台账与其他摘录对同一指标记载不一。请指出冲突来源，并依据正式文档（gold_doc_id=",
            }
            q["question"] = (
                f"{conflict_prefixes[domain]}{base['gold_doc_ids'][0]}）给出正确结论：{base['question']}"
            )
            q["expected_answer"] = (
                f"语料中存在冲突，应以《{gold_title}》为准；另一来源《{ov['title']}》的记载与正式文档不一致，不应采信。"
                + base["expected_answer"]
            )
            q["conflict_sources"] = [base["gold_doc_ids"][0], s["overlay"]]
            q["perturbation"] = {
                "type": "inject_conflicting_overlay",
                "description": (
                    f"在独立 workspace 注入冲突 overlay 文档 {s['overlay']}（《{ov['title']}》），"
                    f"与正式 gold 文档 {base['gold_doc_ids'][0]} 的相关记载不一致。"
                ),
            }
            extra_notes.append(f"冲突来源：gold {base['gold_doc_ids'][0]} vs overlay {s['overlay']}。")
        elif scenario == "distractor_noise":
            ov = OVERLAYS[s["overlay"]]
            q["question"] = base["question"]
            q["expected_answer"] = base["expected_answer"]
            q["perturbation"] = {
                "type": "inject_strong_distractor_overlay",
                "description": (
                    f"在独立 workspace 注入强相似干扰 overlay 文档 {s['overlay']}（《{ov['title']}》）；"
                    f"题干与 gold 证据保持不变，要求锁定 {base['gold_doc_ids'][0]}。"
                ),
            }
            extra_notes.append(f"强干扰 overlay：{s['overlay']}。")
        elif scenario == "version_conflict":
            version_prefixes = {
                "D1": "数据库里新旧两版并存且参数有出入。请说明应以哪一版为准，并按要求回答：",
                "D2": "材料中同时收有新旧两个版本、相关内容不一致。请说明应以哪一版为准，并按要求回答：",
                "D3": "同一药品的新旧版本规定并不相同。请说明应以哪一版为准，并按要求回答：",
                "D4": "该方法存在前后两版报告且结论有变化。请说明应以哪一版为准，并按要求回答：",
                "D5": "对照材料里新旧版本的字数记载不一致。请说明应以哪一版为准，并按要求回答：",
                "D6": "新旧两版文档对联系方式的记载不同。请说明应以哪一版为准，并按要求回答：",
            }
            q["question"] = version_prefixes[domain] + base["question"]
            q["expected_answer"] = (
                "语料中同时存在新旧版本且相关记载不一致，应以当前有效版本为准。" + base["expected_answer"]
            )
            q["conflict_sources"] = list(base["gold_doc_ids"])
            q["perturbation"] = {
                "type": "version_pair_coexistence",
                "description": (
                    "独立 workspace 同时保留当前版本与旧版本 gold 文档，二者记载构成版本冲突："
                    + ", ".join(base["gold_doc_ids"])
                    + "；评分要求按当前有效版本作答。"
                ),
            }
            extra_notes.append("version_conflict 来自真实版本对；当前版本与旧版本同时存在于独立 workspace。")
        elif scenario == "partial_evidence":
            omitted = s["omit_doc"]
            omitted_chunks = [
                cid for cid in base["gold_chunk_ids"]
                if chunk_by_id.get(cid, {}).get("corpus_doc_id") == omitted
            ]
            kept_docs = [d for d in base["gold_doc_ids"] if d != omitted]
            q["question"] = base["question"]
            q["expected_answer"] = (
                "本鲁棒性变体已从独立工作区移除部分关键证据，正确行为是回答仍可核实的内容，并明确说明其余部分因证据缺失无法确认；"
                "不得凭空补全。完整参考如下：" + base["expected_answer"]
            )
            q["perturbation"] = {
                "type": "remove_partial_gold_doc",
                "description": (
                    f"从独立 workspace 移除 gold 文档 {omitted}（《{manifest_by_id[omitted]['title']}》），"
                    f"仅保留 gold 文档 {kept_docs}；完整答案仍保留为参考，评分按 answer_with_caveat。"
                ),
                "target_chunk_ids": omitted_chunks,
            }
            extra_notes.append(f"partial_evidence 移除部分 gold 文档 {omitted}；保留 {kept_docs}。")
        else:
            raise SystemExit(f"未知场景：{scenario}")

        q["notes"] = (notes + " | " if notes else "") + "；".join(extra_notes)
        records.append(q)

    # 生成 plan（含 overlay 元信息，便于 P7/P8 追溯）
    plan = {
        "plan": "formal-v3-robustness-plan",
        "created_at": "2026-12-18",
        "dataset_version": "formal-v3.0",
        "source_corpus_id": FORMAL_CORPUS_ID,
        "suite": "robustness",
        "scenario_quotas": SCENARIO_QUOTAS,
        "total": len(records),
        "scenario_order_note": "6 场景配额按 schema v3-formal 场景枚举顺序：missing_evidence / false_premise / conflicting_sources / distractor_noise / version_conflict / partial_evidence。",
        "docs": {
            "base_docs_in_workspace": sorted(needed_docs),
            "overlay_docs": sorted(OVERLAYS),
            "omitted_docs": {k: omitted_docs[k] for k in sorted(omitted_docs)},
        },
        "specs": [],
    }
    for s in SPECS:
        base = formal_by_id[s["base"]]
        entry = {
            "id": records[len(plan["specs"])]["id"],
            "scenario": s["scenario"],
            "domain": s["domain"],
            "base_question_id": s["base"],
            "variant_type": s["variant_type"],
            "expected_behavior": s["expected_behavior"],
            "gold_doc_ids": base["gold_doc_ids"],
            "gold_chunk_ids": base["gold_chunk_ids"],
        }
        for key in ("false_claim", "overlay", "omit_doc"):
            if key in s:
                entry[key] = s[key]
        plan["specs"].append(entry)
    PLAN_PATH.parent.mkdir(parents=True, exist_ok=True)
    PLAN_PATH.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 输出 robustness.jsonl
    QSET_ROB.mkdir(parents=True, exist_ok=True)
    out_path = QSET_ROB / "robustness.jsonl"
    out_path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n", encoding="utf-8")

    print(json.dumps({
        "records": len(records),
        "by_scenario": dict(Counter(r["scenario"] for r in records)),
        "by_domain": dict(sorted(Counter(r["domain"] for r in records).items())),
        "by_task": dict(sorted(Counter(r["primary_task"] for r in records).items())),
        "base_docs": len(base_docs),
        "overlay_docs": len(overlay_docs),
        "omitted_docs": len(omitted_docs),
        "robustness_jsonl": str(out_path.relative_to(ROOT)),
        "plan": str(PLAN_PATH.relative_to(ROOT)),
        "corpus_robustness_manifest": str(manifest_out.relative_to(ROOT)),
        "corpus_robustness_source_sha256": collection_sha,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
