#!/usr/bin/env python3
"""P2 多领域账本与文档规格准备（D2–D8）：AI 起草 + 程序校验 + 反馈重试。

每个领域 10 个簇；每簇冻结 1 份 Cluster Ledger + 5 篇 DOC_SPEC。
输出：
  - evals/corpus-full/ledgers/d{N}-c{k}.json
  - evals/artifacts/corpus-v2/d{N}/doc-specs.json

用法：
  python3 evals/corpus-full/tools/prepare_domains_ledgers.py --domain D2 --workers 2
  python3 evals/corpus-full/tools/prepare_domains_ledgers.py --domains D2,D3,D4,D5,D6,D7,D8 --workers 3
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from llm_client import LLMClient, LLMError, extract_json  # noqa: E402
from validate_corpus_v2 import validate_ledger  # noqa: E402
from corpus_paths import LEDGER_DIR, artifacts_dir, specs_path  # noqa: E402

RULES_PATH = ROOT / "evals/corpus-full/planning/corpus-generation-rules.md"
DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")


def strip_front_matter(text: str) -> str:
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            return parts[2].strip()
    return text.strip()


def load_domain_rule(domain: str) -> str:
    text = RULES_PATH.read_text(encoding="utf-8")
    for line in text.splitlines():
        if line.startswith("| **") and f"{domain} " in line:
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            return cells[-1] if cells else line
    return f"遵守 {domain} 领域专项规则。"


# ---------------------------------------------------------------------------
# 领域配置：10 簇主题、子域、每簇 5 篇的格式槽位（严格匹配正式计划配额）
# ---------------------------------------------------------------------------
DOMAIN_CONFIGS: dict[str, dict] = {
    "D2": {
        "name": "法律合同",
        "sub_domains": ["D2.1 云服务与软件合同", "D2.2 采购与租赁合同", "D2.3 合作与合规协议"],
        "formats": [
            ["xlsx", "pdf", "docx", "docx", "md"],
            ["xlsx", "pdf", "docx", "docx", "md"],
            ["pdf", "pdf", "docx", "docx", "docx"],
            ["pdf", "pdf", "docx", "docx", "docx"],
            ["pdf", "pdf", "docx", "docx", "md"],
            ["pdf", "pdf", "docx", "docx", "md"],
            ["pdf", "pdf", "docx", "docx", "md"],
            ["pdf", "pdf", "docx", "docx", "md"],
            ["pdf", "pdf", "docx", "docx", "md"],
            ["pdf", "pdf", "docx", "docx", "md"],
        ],
        "clusters": [
            ("虚构云数据库服务主协议、SLA 与赔付阶梯（版本对：2024 版→2025 版；须含可用性/赔付比例/响应时限等数值与算例）", True, 0),
            ("虚构企业软件订阅许可协议（版本对：v3.0→v4.0；授权用户数、续费、超限费率等变化）", True, 0),
            ("虚构智能仓储设备采购与供货合同（版本对：2023 版→2024 版；交付验收、质保期、违约金）", True, 1),
            ("虚构商业物业租赁合同（版本对：2024 版→2025 版；租金、押金、免租期、递增比例）", True, 1),
            ("虚构技术开发委托合同（版本对：v1.0→v2.0；里程碑付款、验收标准、知识产权归属）", True, 1),
            ("虚构物流运输服务框架协议（单一版本；运价、时效、货损赔偿、结算周期）", False, 1),
            ("虚构数据委托处理协议 DPA（单一版本；数据处理目的、保存期限、审计与泄露通知时限）", False, 2),
            ("虚构品牌联名合作协议（单一版本；联名期限、分成比例、宣传审批、终止条款）", False, 2),
            ("虚构设备融资租赁合同（单一版本；租赁本金、利率、租期、留购价）", False, 1),
            ("虚构保密与竞业限制协议（单一版本；保密期限、补偿金、竞业范围与期限）", False, 2),
        ],
    },
    "D3": {
        "name": "医疗健康",
        "sub_domains": ["D3.1 处方药说明书", "D3.2 非处方药与健康产品", "D3.3 医疗器械与检测服务"],
        "formats": [
            ["pdf", "pdf", "docx", "md", "xlsx"],
            ["pdf", "pdf", "docx", "md", "xlsx"],
            ["pdf", "pdf", "docx", "md", "xlsx"],
            ["pdf", "pdf", "docx", "md", "xlsx"],
            ["pdf", "docx", "md", "md", "xlsx"],
            ["pdf", "docx", "md", "md", "xlsx"],
            ["pdf", "docx", "md", "md", "xlsx"],
            ["pdf", "docx", "md", "md", "xlsx"],
            ["pdf", "docx", "md", "md", "docx"],
            ["pdf", "pdf", "docx", "docx", "md"],
        ],
        "clusters": [
            ("虚构降压药缓释片（须虚构通用名/商品名/英文名/汉语拼音/生产企业/批准文号；版本对：v2.0→v3.0，规格或用法用量修订；主说明书与补充说明一致）", True, 0),
            ("虚构儿童退热口服混悬液（须虚构药名与生产厂家；版本对：v1.0→v1.1，年龄分段剂量或辅料修订；含儿童用药注意事项）", True, 0),
            ("虚构胃酸抑制剂肠溶胶囊（版本对：v1.0→v2.0，剂量与禁忌更新；含药物相互作用表）", True, 0),
            ("虚构口服降糖片（版本对：v2.1→v2.2，用法用量与不良反应修订；含合并用药说明）", True, 0),
            ("虚构吸入用支气管舒张剂（版本对：v1.0→v1.1，装置规格或维持剂量修订）", True, 0),
            ("虚构非处方感冒颗粒（单一版本；成分、适用症状、用法用量、禁忌与注意事项）", False, 1),
            ("虚构复合益生菌胶囊（单一版本；菌株、活菌数、储存条件、适宜人群）", False, 1),
            ("虚构医用远红外理疗贴（单一版本；适用范围、使用时长、禁忌、注册证编号）", False, 2),
            ("虚构家用电子血压计（单一版本；测量范围与精度、袖带规格、校准周期、使用步骤）", False, 2),
            ("虚构便携式雾化器（单一版本；雾化速率、颗粒粒径、清洁消毒周期、耗材更换）", False, 2),
        ],
    },
    "D4": {
        "name": "学术论文",
        "sub_domains": ["D4.1 信息检索与问答", "D4.2 机器学习与数据系统", "D4.3 评测方法与基准"],
        "formats": [
            ["pdf", "pdf", "docx", "md", "xlsx"],
            ["pdf", "pdf", "docx", "md", "xlsx"],
            ["pdf", "pdf", "md", "md", "md"],
            ["pdf", "pdf", "md", "md", "md"],
            ["pdf", "pdf", "md", "md", "md"],
            ["pdf", "pdf", "md", "md", "md"],
            ["pdf", "pdf", "md", "md", "md"],
            ["pdf", "pdf", "md", "md", "md"],
            ["pdf", "pdf", "md", "md", "md"],
            ["pdf", "pdf", "docx", "docx", "docx"],
        ],
        "clusters": [
            ("虚构论文：稀疏检索与稠密检索融合重排方法（预印本 v1.0→正式版 v2.0，修订数据集规模与主指标；全部作者/机构/方法/数据集名虚构且全簇唯一）", True, 0),
            ("虚构论文：中文长文档分块与重叠策略研究（版本对 v1.0→v2.0；Recall/nDCG/延迟指标与表格一致）", True, 0),
            ("虚构论文：多跳问答证据图构建方法（版本对 v1.0→v2.0；消融实验与参数量自洽）", True, 0),
            ("虚构论文：表格问答数值推理方法（版本对 v1.0→v2.0；准确率提升按表格复算）", True, 1),
            ("虚构论文：对话式检索查询改写（版本对 v1.0→v2.0；MRR/Recall/延迟变化）", True, 0),
            ("虚构论文：向量索引压缩与量化（单一版本；召回率-压缩比-内存占用权衡实验）", False, 1),
            ("虚构论文：文档去重与语料清洗方法（单一版本；重复率、覆盖率、人工准确率指标）", False, 1),
            ("虚构论文：低资源领域适应方法（单一版本；不同数据规模下的指标表）", False, 1),
            ("虚构论文：RAG 评测基准构建（单一版本；题目配额、难度分布、标注一致性指标）", False, 2),
            ("虚构论文：推理延迟优化与批处理调度（单一版本；P50/P95 延迟、吞吐、成本表）", False, 1),
        ],
    },
    "D5": {
        "name": "小说文学",
        "sub_domains": ["D5.1 长篇小说", "D5.2 中短篇与散文"],
        "formats": [
            ["pdf", "docx", "docx", "md", "md"],
            ["pdf", "docx", "docx", "md", "md"],
            ["pdf", "docx", "docx", "md", "md"],
            ["pdf", "docx", "docx", "md", "md"],
            ["pdf", "docx", "docx", "md", "md"],
            ["docx", "docx", "md", "md", "md"],
            ["md", "md", "md", "md", "md"],
            ["md", "md", "md", "md", "md"],
            ["md", "md", "md", "md", "md"],
            ["md", "md", "md", "md", "md"],
        ],
        "clusters": [
            ("虚构悬疑长篇小说《雾港旧信》（初版 v1.0→修订版 v2.0：人物年龄/职业/地点/章节标题等 3–5 项变化，四处修订说明一致）", True, 0),
            ("虚构科幻长篇小说《潮汐轨道》（版本对 v1.0→v2.0：主角职业、年龄、空间站名称或章节改动）", True, 0),
            ("虚构历史武侠长篇小说《铁马渡》（版本对 v1.0→v2.0：人物年龄/籍贯/章节调整）", True, 0),
            ("虚构都市家庭长篇小说《同福里十九号》（版本对 v1.0→v2.0：人物职业/居住楼层/章节调整）", True, 0),
            ("虚构奇幻冒险长篇小说《云上图鉴》（版本对 v1.0→v2.0：人物年龄/地点/章节调整）", True, 0),
            ("虚构科幻短篇集《锈色星图》（单一版本；3 个短篇的篇名/人物/字数统计）", False, 1),
            ("虚构悬疑中篇《第七码头》（单一版本；人物关系、时间线、章节）", False, 1),
            ("虚构乡土散文集《稻浪与炊烟》（单一版本；篇目、地点、年份）", False, 1),
            ("虚构童话寓言集《狐狸邮差》（单一版本；篇目、角色名、字数）", False, 1),
            ("虚构校园青春长篇《操场边的风》（单一版本；人物、社团、章节）", False, 0),
        ],
    },
    "D6": {
        "name": "技术文档",
        "sub_domains": ["D6.1 API Reference", "D6.2 Developer Guides", "D6.3 Operations and Release Notes"],
        "formats": [
            ["pdf", "pdf", "docx", "md", "xlsx"],
            ["pdf", "pdf", "docx", "md", "xlsx"],
            ["pdf", "docx", "md", "md", "xlsx"],
            ["pdf", "docx", "md", "md", "md"],
            ["pdf", "docx", "md", "md", "md"],
            ["pdf", "md", "md", "md", "md"],
            ["pdf", "md", "md", "md", "md"],
            ["pdf", "md", "md", "md", "md"],
            ["md", "md", "md", "md", "md"],
            ["md", "md", "md", "md", "md"],
        ],
        "clusters": [
            ("虚构 NimbusLedger 账本 API（版本对 v1.0→v2.0：认证方式、字段重命名、分页默认值、限流、弃用日期；英文文档）", True, 0),
            ("虚构 QuartzQueue 消息队列 API（版本对 v2.0→v3.0：端点、字段、默认重试次数、限流；英文文档）", True, 0),
            ("虚构 LumenAuth 身份认证 API（单一版本；OAuth 令牌、401/403/429 错误码、速率限制；英文文档）", False, 0),
            ("虚构 TerraSync 数据同步 API（版本对 v1.1→v2.0：同步模式、分页上限、字段重命名、弃用日期；英文文档）", True, 0),
            ("虚构 PulseMetrics 可观测性 API（版本对 v1.0→v2.0：查询参数、保留期限、采样默认值、限流；英文文档）", True, 2),
            ("虚构 CinderCache 缓存服务文档（单一版本；TTL、淘汰策略、连接限制；英文文档）", False, 1),
            ("虚构 AtlasSearch 检索 API（单一版本；索引字段、分页、排序、错误码；英文文档）", False, 0),
            ("虚构 VegaPay 沙箱支付 API（单一版本；测试卡号仅虚构占位、幂等键、回调签名、错误码；英文文档）", False, 0),
            ("虚构 OrbitNotify 通知 Webhook 指南（单一版本；签名验证、重试策略、事件类型；英文文档）", False, 1),
            ("虚构 FluxGraph 工作流 API（单一版本；节点类型、并发限制、状态码；英文文档）", False, 1),
        ],
    },
    "D7": {
        "name": "财务商业",
        "sub_domains": ["D7.1 上市公司年报", "D7.2 预算与商业计划", "D7.3 成本与经营分析"],
        "formats": [
            ["xlsx", "xlsx", "xlsx", "pdf", "docx"],
            ["xlsx", "xlsx", "xlsx", "pdf", "docx"],
            ["xlsx", "xlsx", "xlsx", "pdf", "docx"],
            ["xlsx", "xlsx", "xlsx", "pdf", "docx"],
            ["xlsx", "xlsx", "docx", "docx", "md"],
            ["xlsx", "xlsx", "docx", "docx", "md"],
            ["xlsx", "xlsx", "docx", "docx", "md"],
            ["xlsx", "xlsx", "docx", "docx", "md"],
            ["xlsx", "xlsx", "xlsx", "pdf", "md"],
            ["pdf", "pdf", "pdf", "pdf", "pdf"],
        ],
        "clusters": [
            ("虚构泓川智能仓储设备股份有限公司 2024 年年度报告（版本对：初版 v1.0→更正版 v1.1，修订营业收入/净利润/毛利率等；公司法定名/证券简称/报告编号每簇唯一；财务指标可复算）", True, 0),
            ("虚构曜石新能源材料股份有限公司 2024 年年度报告（版本对 v1.0→v1.1，修订收入/研发投入/资产负债率）", True, 0),
            ("虚构栖梧医疗器械股份有限公司 2024 年年度报告（版本对 v1.0→v1.1，修订营收/净利/现金流量）", True, 0),
            ("虚构麦岭餐饮连锁集团 2025 年度预算报告（版本对：初版→调整版，修订门店数/收入/成本/利润预算）", True, 1),
            ("虚构岚桥软件服务公司商业计划书（版本对 v1.0→v2.0，修订市场规模/收入预测/融资额/研发占比）", True, 1),
            ("虚构半导体封测成本分析报告（单一版本；单位成本/材料/人工/良率/产能利用率）", False, 2),
            ("虚构冷链物流服务定价与成本表（单一版本；线路、单价、油耗、毛利率）", False, 2),
            ("虚构光伏组件公司季度经营报告（单一版本；出货量、收入、毛利率、费用率）", False, 2),
            ("虚构跨境电商公司运营分析报告（单一版本；GMV、退货率、获客成本、复购率）", False, 2),
            ("虚构生物基材料公司融资计划书（单一版本；产能、投资额、估值、股权比例、回收期）", False, 1),
        ],
    },
    "D8": {
        "name": "新闻博客",
        "sub_domains": ["D8.1 地方与产业新闻", "D8.2 政策与园区报道", "D8.3 科技文化博客"],
        "formats": [
            ["pdf", "docx", "docx", "md", "md"],
            ["pdf", "docx", "docx", "md", "md"],
            ["pdf", "pdf", "docx", "md", "md"],
            ["pdf", "pdf", "docx", "md", "md"],
            ["pdf", "pdf", "docx", "md", "md"],
            ["pdf", "docx", "md", "md", "xlsx"],
            ["pdf", "docx", "md", "md", "xlsx"],
            ["pdf", "docx", "md", "md", "md"],
            ["pdf", "md", "md", "md", "md"],
            ["pdf", "md", "md", "md", "md"],
        ],
        "clusters": [
            ("虚构云栖智造园开园系列报道（版本对：2024 年政策原版→2025 年修订版；园区面积/入驻企业数/产值/就业/补贴比例在开园报道、政策、综述、博客间一致）", True, 1),
            ("虚构星澜新城智能制造产业政策发布与修订（版本对 2024→2025；补贴比例、申报门槛、兑现周期逐项一致）", True, 1),
            ("虚构清河市轨道交通 3 号线开通报道（版本对：规划版 2024→调整版 2025；里程、站点数、投资额、工期）", True, 0),
            ("虚构国际食品博览会系列报道（版本对：初版数据→更新版；参展企业数、成交额、观众人数）", True, 0),
            ("虚构青屿文旅小镇建设系列报道（版本对：2024 规划版→2025 修订版；投资额、游客量、民宿数、就业）", True, 1),
            ("虚构南岬新能源产业园招商报道（单一版本；签约项目数、总投资、达产产值）", False, 1),
            ("虚构东畴农业合作社丰收报道（单一版本；种植面积、亩产、总产量、农户数、增收比例）", False, 0),
            ("虚构瀚海数字经济峰会报道（单一版本；参会人数、签约额、分论坛数）", False, 0),
            ("虚构云州博物馆新展开幕报道（单一版本；展品数、展期、预约量、讲解场次）", False, 2),
            ("虚构滨江马拉松赛事报道（单一版本；参赛人数、赛道里程、完赛率、志愿者数）", False, 2),
        ],
    },
}


SYSTEM_PROMPT = """你是严谨的中文企业评测语料库架构师。任务：为一个“主题簇”冻结 Cluster Ledger（唯一事实来源）与 5 篇 DOC_SPEC，用于后续生成 RAG 评测文档（虚构内容、领域形态真实、事实完全自洽）。

## 输入
- DOMAIN / DOMAIN_NAME / DOMAIN_RULE
- CLUSTER_REQ：本簇主题、是否版本对、5 篇文档的固定 doc_id 与 format（必须严格照抄 doc_id 与 format）
- SUB_DOMAINS：允许使用的子域列表（每篇 spec 的 sub_domain 必须是其中之一）
- BANNED_NAMES：其他簇已使用的实体名/法定名/别名（不得复用）

## 输出契约（只输出一个合法 JSON 对象，不要解释文字）
{
  "ledger": {
    "cluster_id": "D2-c1",
    "domain": "D2",
    "entities": [
      {"entity_id": "E1", "kind": "company|product|drug|person|place|api|work",
       "canonical_name": "规范名", "short_name": "简称或空串", "english_name": "英文名或空串",
       "legal_name": "法定名（公司/机构适用，否则空串）", "aliases": ["别名/型号/编号"],
       "version": "版本或 n/a", "attributes": {"...": "..."}}
    ],
    "numeric_facts": [
      {"fact_id": "F1", "subject": "实体规范名或文档主题", "predicate": "指标/属性完整名称",
       "value": 3600, "unit": "W 或空串", "source_doc": "d2-001 或合法 doc_id", "derived_from": null}
    ],
    "version_changes": [
      {"change_id": "C1", "old_version": "v1.0", "new_version": "v2.0",
       "field": "变化字段", "old_value": "旧值", "new_value": "新值"}
    ],
    "documents": [
      {"doc_id": "d2-001", "format": "pdf", "version": "v2.0", "role": "文档角色英文标识"}
    ]
  },
  "specs": [
    {"doc_id": "d2-001", "sub_domain": "D2.1 ...", "title": "文档完整标题（可含版本号）", "sections": ["章节1", "章节2", "..."]}
  ]
}

## 硬性要求
1. 字段封闭：ledger 只允许上述 6 个顶层字段；entity 只允许 entity_id/kind/canonical_name/short_name/english_name/legal_name/aliases/version/attributes；numeric_fact 只允许 fact_id/subject/predicate/value/unit/source_doc/derived_from；version_change 只允许 change_id/old_version/new_version/field/old_value/new_value；document 只允许 doc_id/format/version/role。spec 只允许 doc_id/sub_domain/title/sections。
2. 实体 4–7 个，覆盖文档需要的全部主体（公司、核心对象、地点/人物/作品/API 等），名称全部虚构、彼此全簇唯一；kind 只能取枚举值。
3. attributes 要写足以支撑 5 篇 3000+ 字文档展开的**非数值事实材料**：如要点的简洁列表/映射（条款要点、适应症与禁忌、论证结构、人物小传与章节梗概、API 端点与错误语义、业务板块、事件时间线与引语主题等）。禁止把 attributes 写成空对象；也禁止只写一句话。
4. numeric_facts 每簇至少 18 条、至多 40 条；文档里将要出现的一切数字与日期都必须在此登记（value 用数字或字符串；日期用 "YYYY-MM-DD" 且真实合法）。subject 用实体规范名。source_doc 必须是本簇存在的 doc_id。
5. 派生数值（差值、合计、占比、增长率、可用性、满意度等）必须在 derived_from 写清楚算式，例如 "(1020 - 960) / 1020 * 100 = 5.9%"；value 必须与算式结果一致（保留 1–2 位小数）。百分比（单位 %）必须在 0–100 之间（明确“增幅/增长率”可超过 100% 但需合理）；阈值区间必须从小到大有序。
6. 日期全部合法（禁止 2025-12-35 等），报告期/生效日/失效日逻辑一致。
7. 版本对要求（CLUSTER_REQ.version_pair=true）：version_changes 至少 3 条、建议 3–5 条，同一 old_version→new_version；old_value 与 new_value 必须不同且具体；documents 中必须既有 old_version 文档（如初版/旧版/预印本）也有 new_version 文档，其余文档版本从二者选；所有变化字段在文档中可展开。version_pair=false：version_changes 必须为 []，5 篇文档使用同一个版本字符串（如 "2025" 或 "v1.0"）。
8. documents 必须恰好 5 条，doc_id 与 format 严格等于 CLUSTER_REQ.docs 给定值；role 是简明英文 snake_case（各篇角色明显不同，覆盖合同/说明书/论文/小说/API/财报/新闻等真实文体形态）。
9. specs 必须恰好 5 条，doc_id 与 ledger.documents 一一对应；sub_domain 必须来自 SUB_DOMAINS；title 全簇唯一、具体到主题与版本；sections 为该文档 4–8 个章节标题列表。
10. 合规：全部人名/公司/品牌/机构/产品/论文/判例/作品/园区/药品/API 必须虚构，严禁真实名称；联系方式用 .example；禁止“片片”等重复后缀；不同簇不得共用名称（参考 BANNED_NAMES）。
11. 领域规则：DOMAIN_RULE 全部遵守。D2 算例必须用 derived_from 预计算；D3 药品通用名/商品名/英文名/汉语拼音/生产企业全簇唯一；D4 所有指标与“提升”可复算；D5 初版/修订版差异严格落到 version_changes；D6 全英文文档、HTTP 状态码语义正确、日期合法；D7 法定名/证券简称/报告编号每簇唯一；D8 事件数据跨文一致。
12. 只输出 JSON 对象，不要代码围栏与解释。"""


def _norm(value: object) -> str:
    return re.sub(r"\s+", "", str(value or "")).lower()


def _safe_eval_expr(expr: str) -> float | None:
    expr = expr.replace("×", "*").replace("÷", "/").strip()
    if not expr or not re.fullmatch(r"[0-9+\-*/().\s]+", expr):
        return None
    try:
        tree = ast.parse(expr, mode="eval")
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant,
                                     ast.Add, ast.Sub, ast.Mult, ast.Div, ast.USub, ast.UAdd)):
                return None
            if isinstance(node, ast.Constant) and not isinstance(node.value, (int, float)):
                return None
        val = eval(compile(tree, "<ledger>", "eval"), {"__builtins__": {}}, {})  # noqa: S307
        return float(val) if isinstance(val, (int, float)) else None
    except Exception:  # noqa: BLE001
        return None


def _check_derived(fact: dict) -> str | None:
    derived = fact.get("derived_from")
    if not isinstance(derived, str) or "=" not in derived:
        return None
    lhs, rhs = derived.rsplit("=", 1)
    # rhs 可为 "5.9%" / "5.9 个百分点" / "1,280 万元"
    nums = re.findall(r"-?\d+(?:\.\d+)?", rhs.replace(",", ""))
    if not nums:
        return None
    try:
        stated = float(nums[-1])
    except ValueError:
        return None
    calc = _safe_eval_expr(lhs)
    if calc is None:
        return None
    value = fact.get("value")
    try:
        v = float(str(value).replace(",", "").replace("%", ""))
    except ValueError:
        return None
    # value 与算式结果应一致（并允许 rhs 四舍五入）
    tol = 0.15 if fact.get("unit") == "%" else max(0.15, abs(calc) * 0.005)
    if abs(v - calc) > tol:
        return f"derived_from 算式结果 {calc:.4g} 与 value {v} 不一致"
    if abs(stated - calc) > max(0.15, abs(calc) * 0.01):
        return f"derived_from 等号右侧 {stated} 与算式结果 {calc:.4g} 不一致"
    return None


def validate_payload(payload: object, config: dict, cluster_id: str, domain: str,
                     req: tuple, doc_slots: list[tuple[str, str]], banned: set[str]) -> tuple[dict, list[dict], list[dict]]:
    issues: list[dict] = []
    if not isinstance(payload, dict):
        return {}, [], [{"code": "not_object", "path": "$", "message": "输出必须是 JSON 对象"}]
    ledger = payload.get("ledger")
    specs = payload.get("specs")
    if not isinstance(ledger, dict):
        issues.append({"code": "missing_ledger", "path": "ledger", "message": "缺少 ledger 对象"})
        return {}, [], issues
    if not isinstance(specs, list):
        issues.append({"code": "missing_specs", "path": "specs", "message": "缺少 specs 数组"})
        specs = []

    issues.extend(validate_ledger(ledger))
    if not issues or all(i.get("code") != "invalid_id" for i in issues):
        if ledger.get("cluster_id") != cluster_id:
            issues.append({"code": "cluster_id_mismatch", "path": "ledger.cluster_id", "message": f"应为 {cluster_id}"})
        if ledger.get("domain") != domain:
            issues.append({"code": "domain_mismatch", "path": "ledger.domain", "message": f"应为 {domain}"})

    # 规范化实体可选字段
    for ent in ledger.get("entities", []) if isinstance(ledger.get("entities"), list) else []:
        if isinstance(ent, dict):
            ent.setdefault("short_name", "")
            ent.setdefault("english_name", "")
            ent.setdefault("legal_name", "")
            ent.setdefault("aliases", [])
            ent.setdefault("version", "n/a")
            ent.setdefault("attributes", {})

    entities = ledger.get("entities")
    entities = entities if isinstance(entities, list) else []
    facts = ledger.get("numeric_facts")
    facts = facts if isinstance(facts, list) else []
    changes = ledger.get("version_changes")
    changes = changes if isinstance(changes, list) else []
    docs = ledger.get("documents")
    docs = docs if isinstance(docs, list) else []
    topic, version_pair, _sub_idx = req

    if len(entities) < 3:
        issues.append({"code": "entities_too_few", "path": "ledger.entities", "message": f"实体数 {len(entities)} < 3"})
    if len(entities) > 8:
        issues.append({"code": "entities_too_many", "path": "ledger.entities", "message": f"实体数 {len(entities)} > 8"})
    for i, ent in enumerate(entities):
        if not isinstance(ent, dict):
            continue
        attrs = ent.get("attributes")
        if not isinstance(attrs, dict) or len(json.dumps(attrs, ensure_ascii=False)) < 80:
            issues.append({"code": "attributes_too_thin", "path": f"ledger.entities[{i}].attributes", "message": "attributes 需包含可支撑文档展开的丰富非数值材料"})
        for name in [ent.get("canonical_name"), ent.get("short_name"), ent.get("english_name"), ent.get("legal_name")] + list(ent.get("aliases") or []):
            if isinstance(name, str) and name.strip() and _norm(name) in banned:
                issues.append({"code": "cross_cluster_name_conflict", "path": f"ledger.entities[{i}]", "message": f"名称 {name!r} 已被其他簇使用"})

    if len(facts) < 18:
        issues.append({"code": "numeric_facts_too_few", "path": "ledger.numeric_facts", "message": f"numeric_facts 仅 {len(facts)} 条（需 >=18）"})
    doc_ids = {d.get("doc_id") for d in docs if isinstance(d, dict)}
    for i, fact in enumerate(facts):
        if not isinstance(fact, dict):
            continue
        if fact.get("source_doc") and fact.get("source_doc") not in doc_ids:
            issues.append({"code": "unknown_source_doc", "path": f"ledger.numeric_facts[{i}].source_doc", "message": f"source_doc {fact.get('source_doc')!r} 不在 documents"})
        val = fact.get("value")
        unit = str(fact.get("unit") or "")
        pred = str(fact.get("predicate") or "")
        if unit == "%" and isinstance(val, (int, float)) and not isinstance(val, bool):
            if val < 0:
                issues.append({"code": "percent_negative", "path": f"ledger.numeric_facts[{i}]", "message": "百分比为负"})
            if val > 100 and not any(k in pred for k in ("增", "涨", "成长", "同比", "环比")):
                issues.append({"code": "percent_over_100", "path": f"ledger.numeric_facts[{i}]", "message": f"百分比 {val} > 100 且非增幅类指标"})
        for text_field in (val, fact.get("predicate")):
            if isinstance(text_field, str):
                for a, b in re.findall(r"(\d+(?:\.\d+)?)\s*%\s*[–\-~至到]\s*(\d+(?:\.\d+)?)\s*%", text_field):
                    if float(a) > float(b):
                        issues.append({"code": "threshold_range_reversed", "path": f"ledger.numeric_facts[{i}]", "message": f"百分比区间倒置 {a}%–{b}%"})
                for a, b in re.findall(r"(\d+(?:\.\d+)?)\s*[–\-~至到]\s*(\d+(?:\.\d+)?)\s*%", text_field):
                    if float(a) > float(b):
                        issues.append({"code": "threshold_range_reversed", "path": f"ledger.numeric_facts[{i}]", "message": f"区间倒置 {a}–{b}%"})
        err = _check_derived(fact)
        if err:
            issues.append({"code": "derived_arithmetic_mismatch", "path": f"ledger.numeric_facts[{i}].derived_from", "message": err})

    if version_pair:
        if len(changes) < 3:
            issues.append({"code": "version_changes_too_few", "path": "ledger.version_changes", "message": f"版本对需 >=3 条 version_changes，当前 {len(changes)}"})
        if changes:
            olds = {c.get("old_version") for c in changes if isinstance(c, dict)}
            news = {c.get("new_version") for c in changes if isinstance(c, dict)}
            if len(olds) != 1 or len(news) != 1:
                issues.append({"code": "version_pair_inconsistent", "path": "ledger.version_changes", "message": f"版本对不唯一: old={olds} new={news}"})
            else:
                ov, nv = next(iter(olds)), next(iter(news))
                if ov == nv:
                    issues.append({"code": "version_change_noop", "path": "ledger.version_changes", "message": "old_version == new_version"})
                doc_versions = [d.get("version") for d in docs if isinstance(d, dict)]
                if ov not in doc_versions or nv not in doc_versions:
                    issues.append({"code": "version_docs_missing", "path": "ledger.documents", "message": f"documents 需同时包含旧版本 {ov!r} 与新版本 {nv!r}，实际 {doc_versions}"})
                if any(v not in (ov, nv, "n/a") for v in doc_versions):
                    issues.append({"code": "version_unknown_in_docs", "path": "ledger.documents", "message": f"文档版本必须在 {ov!r}/{nv!r} 中"})
    else:
        if changes:
            issues.append({"code": "version_changes_not_allowed", "path": "ledger.version_changes", "message": "非版本对簇 version_changes 必须为空数组"})
        doc_versions = {d.get("version") for d in docs if isinstance(d, dict)}
        if len(doc_versions) > 1:
            issues.append({"code": "non_version_docs_mismatch", "path": "ledger.documents", "message": f"非版本对簇 5 篇文档版本应一致，实际 {doc_versions}"})

    if len(docs) != 5:
        issues.append({"code": "documents_count", "path": "ledger.documents", "message": f"必须恰好 5 篇，当前 {len(docs)}"})
    actual_slots = [(d.get("doc_id"), d.get("format")) for d in docs if isinstance(d, dict)]
    if actual_slots != doc_slots:
        issues.append({"code": "doc_slots_mismatch", "path": "ledger.documents", "message": f"documents 必须严格为 {doc_slots}，实际 {actual_slots}"})

    # specs
    allowed_sub = set(config["sub_domains"])
    spec_by_id = {}
    if len(specs) != 5:
        issues.append({"code": "specs_count", "path": "specs", "message": f"specs 必须恰好 5 条，当前 {len(specs)}"})
    for i, sp in enumerate(specs):
        if not isinstance(sp, dict):
            issues.append({"code": "spec_not_object", "path": f"specs[{i}]", "message": "spec 必须是对象"})
            continue
        extra = set(sp) - {"doc_id", "sub_domain", "title", "sections"}
        if extra:
            issues.append({"code": "spec_unknown_field", "path": f"specs[{i}]", "message": f"未知字段 {sorted(extra)}"})
        if sp.get("doc_id") not in doc_ids:
            issues.append({"code": "spec_doc_unknown", "path": f"specs[{i}].doc_id", "message": f"doc_id {sp.get('doc_id')!r} 不在 ledger.documents"})
        if sp.get("sub_domain") not in allowed_sub:
            issues.append({"code": "spec_sub_domain_invalid", "path": f"specs[{i}].sub_domain", "message": f"sub_domain 必须是 {sorted(allowed_sub)} 之一"})
        if not isinstance(sp.get("title"), str) or len(sp["title"].strip()) < 4:
            issues.append({"code": "spec_title_invalid", "path": f"specs[{i}].title", "message": "title 不能为空且需具体"})
        sections = sp.get("sections")
        if not isinstance(sections, list) or not (4 <= len(sections) <= 8) or not all(isinstance(x, str) and x.strip() for x in sections):
            issues.append({"code": "spec_sections_invalid", "path": f"specs[{i}].sections", "message": "sections 必须是 4–8 个非空字符串"})
        spec_by_id[sp.get("doc_id")] = sp
    titles = [sp.get("title") for sp in specs if isinstance(sp, dict)]
    if len(set(titles)) != len(titles):
        issues.append({"code": "spec_title_duplicate", "path": "specs", "message": "簇内标题重复"})
    if set(spec_by_id) != doc_ids:
        issues.append({"code": "spec_docs_mismatch", "path": "specs", "message": "specs 与 ledger.documents 的 doc_id 集合不一致"})
    # 标题不得跨簇重名
    for title in titles:
        if isinstance(title, str) and _norm(title) in banned:
            issues.append({"code": "cross_cluster_title_conflict", "path": "specs", "message": f"标题 {title!r} 与其他簇重复"})

    # 全账本非法日期扫描
    blob = json.dumps(ledger, ensure_ascii=False)
    for m in DATE_RE.findall(blob):
        try:
            datetime.strptime(m, "%Y-%m-%d")
        except ValueError:
            issues.append({"code": "illegal_date_in_ledger", "path": "$", "message": f"非法日期 {m}"})

    # 归一化补齐 entities 字段（即使有少量 issue 也返回便于查看）
    norm_ledger = ledger if isinstance(ledger, dict) else {}
    return norm_ledger, specs, issues


def build_doc_specs(ledger: dict, specs: list[dict], config: dict, domain: str) -> list[dict]:
    spec_map = {s["doc_id"]: s for s in specs}
    docs = ledger["documents"]
    ids = [d["doc_id"] for d in docs]
    out = []
    for d in docs:
        sp = spec_map[d["doc_id"]]
        related = [{"doc_id": other, "relation": "同簇关联文档"} for other in ids if other != d["doc_id"]]
        entry = {
            "doc_id": d["doc_id"],
            "domain": domain,
            "sub_domain": sp["sub_domain"],
            "format": d["format"],
            "title": sp["title"],
            "version": d["version"],
            "role": d["role"],
            "length_target": ("3000-3600 汉字" if d["format"] != "xlsx" and domain != "D6"
                              else ("XLSX 解析文本 >=1800 非空白字符" if d["format"] == "xlsx"
                                    else "English >=650 words and >=3800 non-space chars")),
            "related_docs": related,
            "sections": sp.get("sections", []),
        }
        out.append(entry)
    return out


def generate_cluster(domain: str, c_idx: int, config: dict, banned: set[str], out_log: Path,
                     log_lock: threading.Lock, max_attempts: int, max_tokens: int) -> dict:
    domain_rule = load_domain_rule(domain)
    cluster_id = f"{domain}-c{c_idx}"
    topic, version_pair, sub_idx = config["clusters"][c_idx - 1]
    formats = config["formats"][c_idx - 1]
    start = (c_idx - 1) * 5 + 1
    doc_slots = [(f"d{domain[1:]}-{start + i:03d}", formats[i]) for i in range(5)]
    req = (topic, version_pair, sub_idx)
    cluster_req = {
        "cluster_id": cluster_id,
        "domain": domain,
        "domain_name": config["name"],
        "topic": topic,
        "version_pair": version_pair,
        "docs": [{"doc_id": did, "format": fmt} for did, fmt in doc_slots],
        "version_pair_note": (
            "必须提供 old_version→new_version 的 3–5 条 version_changes；documents 中至少 1 篇旧版本、1 篇新版本（角色如 old/初版/预印本 vs new/修订版/正式版）。"
            if version_pair else "version_changes 必须为 []；5 篇文档使用同一版本字符串。"
        ),
    }
    base_user = {
        "CLUSTER_REQ": cluster_req,
        "SUB_DOMAINS": config["sub_domains"],
        "DOMAIN_RULE": domain_rule,
        "BANNED_NAMES": sorted(banned)[:2500],
    }
    client = LLMClient(temperature=1.0, max_retries=8, timeout=900.0)
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": json.dumps(base_user, ensure_ascii=False, indent=2)},
    ]
    last_issues: list[dict] = []
    for attempt in range(1, max_attempts + 1):
        try:
            response = client.chat(
                messages,
                response_format={"type": "json_object"},
                max_tokens=max_tokens,
                extra={"reasoning_effort": "low"},
            )
        except LLMError as exc:
            last_issues = [{"code": "llm_error", "path": "$", "message": str(exc)}]
            with log_lock:
                with out_log.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"cluster_id": cluster_id, "attempt": attempt, "status": "llm_error", "error": str(exc)}, ensure_ascii=False) + "\n")
            continue
        choices = response.get("choices") or []
        msg = (choices[0].get("message") or {}) if choices else {}
        content = msg.get("content")
        if isinstance(content, list):
            content = "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in content)
        finish_reason = choices[0].get("finish_reason") if choices else None
        try:
            parsed = extract_json(content or "")
            parse_err = None
        except LLMError as exc:
            parsed = None
            parse_err = str(exc)
        if parsed is None:
            issues = [{"code": "invalid_json", "path": "$", "message": parse_err or "无法解析 JSON"}]
            ledger, specs = {}, []
        else:
            ledger, specs, issues = validate_payload(parsed, config, cluster_id, domain, req, doc_slots, banned)
        meta = {
            "cluster_id": cluster_id,
            "attempt": attempt,
            "status": "ok" if not issues else "invalid",
            "errors": [i["code"] for i in issues],
            "elapsed_s": (client.last_meta or {}).get("elapsed_s"),
            "finish_reason": finish_reason,
            "usage": response.get("usage"),
        }
        with log_lock:
            with out_log.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(meta, ensure_ascii=False) + "\n")
        if not issues:
            ledger_path = LEDGER_DIR / f"{cluster_id.lower()}.json"
            ledger_path.write_text(json.dumps(ledger, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            doc_specs = build_doc_specs(ledger, specs, config, domain)
            partial_dir = artifacts_dir(domain) / "cluster-specs"
            partial_dir.mkdir(parents=True, exist_ok=True)
            (partial_dir / f"{cluster_id.lower()}.json").write_text(
                json.dumps({"cluster_id": cluster_id, "docs": doc_specs}, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            print(f"[ledger ok] {cluster_id} entities={len(ledger['entities'])} facts={len(ledger['numeric_facts'])} changes={len(ledger['version_changes'])} (attempt {attempt})", flush=True)
            return {"cluster_id": cluster_id, "ok": True, "specs": doc_specs, "attempts": attempt}
        # 保存失败尝试便于排查
        attempts_dir = artifacts_dir(domain) / "ledger-attempts"
        attempts_dir.mkdir(parents=True, exist_ok=True)
        (attempts_dir / f"{cluster_id}.attempt{attempt}.json").write_text(
            json.dumps(parsed if parsed is not None else {"raw": content}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        last_issues = issues
        if attempt < max_attempts:
            feedback = "\n".join(f"- {i['code']} @ {i.get('path', '$')}: {i.get('message', '')}" for i in issues[:30])
            messages = messages + [
                {"role": "assistant", "content": content if isinstance(content, str) else json.dumps(parsed, ensure_ascii=False)},
                {"role": "user", "content": (
                    "上一次输出未通过账本契约校验，问题如下：\n" + feedback +
                    "\n\n请严格按输出契约重新输出完整 JSON 对象（只输出 JSON）："
                    "ledger 字段必须封闭；doc_id/format 严格照抄 CLUSTER_REQ；"
                    "numeric_facts >=18 且 derived_from 算式与 value 一致；"
                    "版本对规则（version_pair）严格满足；specs 5 条且 sub_domain 来自 SUB_DOMAINS；"
                    "实体/标题不得与 BANNED_NAMES 重复。"
                )},
            ]
    print(f"[ledger FAIL] {cluster_id}: {[i['code'] for i in last_issues]}", flush=True)
    return {"cluster_id": cluster_id, "ok": False, "errors": last_issues, "attempts": max_attempts}


def existing_banned(domain: str, exclude_cluster: str | None = None, include_all_domains: bool = False) -> set[str]:
    banned: set[str] = set()
    prefix = domain.lower() + "-"
    exclude_ids: set[str] = set()
    for path in sorted(LEDGER_DIR.glob("d[1-8]-c*.json")):
        if not include_all_domains and not path.name.startswith(prefix):
            continue
        ledger = json.loads(path.read_text(encoding="utf-8"))
        if exclude_cluster and ledger.get("cluster_id") == exclude_cluster:
            exclude_ids = {d.get("doc_id") for d in ledger.get("documents", []) if isinstance(d, dict)}
            continue
        for ent in ledger.get("entities", []):
            for key in ("canonical_name", "short_name", "english_name", "legal_name"):
                v = ent.get(key)
                if isinstance(v, str) and v.strip():
                    banned.add(_norm(v))
            for a in ent.get("aliases", []) or []:
                if isinstance(a, str) and a.strip():
                    banned.add(_norm(a))
    # 已存在的 specs 标题
    sp = specs_path(domain)
    if sp.exists():
        try:
            for d in json.loads(sp.read_text(encoding="utf-8")).get("docs", []):
                if isinstance(d.get("title"), str) and d.get("doc_id") not in exclude_ids:
                    banned.add(_norm(d["title"]))
        except Exception:  # noqa: BLE001
            pass
    return banned


def run_domain(domain: str, args, log_lock: threading.Lock) -> dict:
    config = DOMAIN_CONFIGS[domain]
    LEDGER_DIR.mkdir(parents=True, exist_ok=True)
    artifacts_dir(domain).mkdir(parents=True, exist_ok=True)
    log_path = artifacts_dir(domain) / "ledger-generation-log.jsonl"
    banned = existing_banned(domain)
    pending = []
    results = []
    for c_idx in range(1, 11):
        cid = f"{domain}-c{c_idx}"
        ledger_path = LEDGER_DIR / f"{cid.lower()}.json"
        if ledger_path.exists() and not args.overwrite:
            ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
            results.append({"cluster_id": cid, "ok": True, "skipped": True, "ledger": ledger})
            continue
        pending.append(c_idx)

    def _run_cluster(c_idx: int) -> dict:
        cid = f"{domain}-c{c_idx}"
        # 排除本簇自身已存在内容，避免 --overwrite 时自冲突
        cluster_banned = existing_banned(domain, exclude_cluster=cid)
        # 若本轮已有其他簇生成成功，其名称也加入禁用（运行时快照）
        cluster_banned |= {n for n in banned if n not in cluster_banned}
        return generate_cluster(domain, c_idx, config, cluster_banned, log_path,
                                log_lock, args.max_attempts, args.max_tokens)

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futs = {}
        for c_idx in pending:
            futs[pool.submit(_run_cluster, c_idx)] = c_idx
        for fut in as_completed(futs):
            try:
                results.append(fut.result())
            except Exception as exc:  # noqa: BLE001
                results.append({"cluster_id": f"{domain}-c{futs[fut]}", "ok": False, "errors": [str(exc)]})

    # 汇总所有 10 簇 specs：优先本轮结果，已跳过簇从 cluster-specs / doc-specs 恢复
    all_specs_by_id: dict[str, dict] = {}
    old_specs_by_id: dict[str, dict] = {}
    if specs_path(domain).exists():
        try:
            old_specs_by_id = {x["doc_id"]: x for x in json.loads(specs_path(domain).read_text(encoding="utf-8")).get("docs", [])}
        except Exception:  # noqa: BLE001
            old_specs_by_id = {}
    partial_dir = artifacts_dir(domain) / "cluster-specs"
    failed = [r for r in results if not r.get("ok")]
    for r in results:
        if not r.get("ok"):
            continue
        cid = r["cluster_id"]
        if r.get("specs"):
            for sp in r["specs"]:
                all_specs_by_id[sp["doc_id"]] = sp
        elif r.get("skipped"):
            partial = partial_dir / f"{cid.lower()}.json"
            if partial.exists():
                for sp in json.loads(partial.read_text(encoding="utf-8")).get("docs", []):
                    all_specs_by_id[sp["doc_id"]] = sp
            else:
                for d in r["ledger"].get("documents", []):
                    did = d.get("doc_id")
                    if did in old_specs_by_id:
                        all_specs_by_id[did] = old_specs_by_id[did]
                    else:
                        # 兼容早期单簇试跑：缺 specs 的簇需重跑
                        failed.append({"cluster_id": cid, "ok": False, "errors": [f"missing_specs_for_{did}"]})

    # 跨簇冲突检查（canonical/legal/alias/title）
    conflicts = []
    owners: dict[str, str] = {}
    all_ledgers = []
    for c_idx in range(1, 11):
        p = LEDGER_DIR / f"{domain}-c{c_idx}.json".lower().replace("d", "d", 1)
        p = LEDGER_DIR / f"{domain.lower()}-c{c_idx}.json"
        if p.exists():
            all_ledgers.append(json.loads(p.read_text(encoding="utf-8")))
    for ld in all_ledgers:
        cid = ld["cluster_id"]
        for ent in ld.get("entities", []):
            for key in ("canonical_name", "legal_name"):
                v = ent.get(key)
                if isinstance(v, str) and v.strip():
                    n = _norm(v)
                    if n in owners and owners[n] != cid:
                        conflicts.append(f"{key} {v!r} 同时出现在 {owners[n]} 与 {cid}")
                    owners[n] = cid
    title_owner: dict[str, str] = {}
    for did, sp in all_specs_by_id.items():
        t = _norm(sp.get("title"))
        if t in title_owner and title_owner[t] != did:
            conflicts.append(f"title {sp.get('title')!r} 重复: {title_owner[t]} / {did}")
        title_owner[t] = did

    all_specs = sorted(all_specs_by_id.values(), key=lambda x: x["doc_id"])
    if not failed and len(all_specs) == 50 and not conflicts:
        payload = {"domain": domain, "docs": all_specs}
        specs_path(domain).write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"[{domain}] specs written: {len(all_specs)} docs", flush=True)
    summary = {
        "domain": domain,
        "clusters_ok": sum(1 for r in results if r.get("ok")),
        "clusters_failed": failed,
        "specs_count": len(all_specs),
        "cross_cluster_conflicts": conflicts,
    }
    (artifacts_dir(domain) / "ledger-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="多领域账本与 DOC_SPEC 准备")
    parser.add_argument("--domain", default="", help="单个领域，如 D2")
    parser.add_argument("--domains", default="", help="逗号分隔多个领域，如 D2,D3")
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--max-attempts", type=int, default=3)
    parser.add_argument("--max-tokens", type=int, default=32768)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--only-cluster", default="", help="只生成指定簇，如 D2-c1")
    args = parser.parse_args()
    if args.only_cluster:
        # 单簇调试模式
        d = args.only_cluster.split("-")[0].upper()
        c_idx = int(args.only_cluster.split("-c")[1])
        if d not in DOMAIN_CONFIGS:
            raise SystemExit(f"不支持的领域 {d}（提供 D2–D8）")
        config = DOMAIN_CONFIGS[d]
        LEDGER_DIR.mkdir(parents=True, exist_ok=True)
        out_log = artifacts_dir(d) / "ledger-generation-log.jsonl"
        artifacts_dir(d).mkdir(parents=True, exist_ok=True)
        res = generate_cluster(d, c_idx, config, existing_banned(d, exclude_cluster=args.only_cluster, include_all_domains=True), out_log, threading.Lock(), args.max_attempts, args.max_tokens)
        print(json.dumps({k: v for k, v in res.items() if k != "specs"}, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1
    domains = []
    if args.domains:
        domains = [d.strip().upper() for d in args.domains.split(",") if d.strip()]
    elif args.domain:
        domains = [args.domain.upper()]
    else:
        raise SystemExit("请指定 --domain 或 --domains")
    for d in domains:
        if d not in DOMAIN_CONFIGS:
            raise SystemExit(f"不支持的领域 {d}（提供 D2–D8）")
    log_lock = threading.Lock()
    summaries = []
    for d in domains:
        summaries.append(run_domain(d, args, log_lock))
    print(json.dumps(summaries, ensure_ascii=False, indent=2))
    return 0 if all(s["clusters_ok"] == 10 and s["specs_count"] == 50 and not s.get("cross_cluster_conflicts") for s in summaries) else 1


if __name__ == "__main__":
    raise SystemExit(main())
