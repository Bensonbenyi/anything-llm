"""corpus-full 领域生成配置：8 领域 × 10 簇，每簇 10 篇。

每簇是一个虚构企业/机构/主题包，10 篇文档沿用 corpus-small 同领域的体裁骨架，
实体、品牌、型号与关键数值全部替换；xlsx 角色由 table_templates 按领域生成。
"""

DOMAIN_NAMES = {
    "D1": "产品说明", "D2": "法律合同", "D3": "医疗健康", "D4": "学术论文",
    "D5": "小说文学", "D6": "技术文档", "D7": "财务商业", "D8": "新闻博客",
}

# 每领域每簇的替换表（顺序应用）。D1 前两簇为已有手写文档，不在此生成。
CLUSTERS = {
    "D1": [
        {"name": "峰岚/溪谷", "replacements": [["岚风", "峰岚"], ["沐川", "溪谷"], ["LF-", "FL-"], ["MC-", "XG-"], ["X7", "F7"], ["C3", "G3"], ["D5", "H5"]]},
        {"name": "岚图/木槿", "replacements": [["岚风", "岚图"], ["沐川", "木槿"], ["LF-", "LT-"], ["MC-", "MJ-"], ["X7", "T7"], ["C3", "M3"], ["D5", "N5"]]},
        {"name": "云栖/白石", "replacements": [["岚风", "云栖"], ["沐川", "白石"], ["LF-", "YQ-"], ["MC-", "BS-"], ["X7", "Q7"], ["C3", "B3"], ["D5", "S5"]]},
        {"name": "星野/麦田", "replacements": [["岚风", "星野"], ["沐川", "麦田"], ["LF-", "XY-"], ["MC-", "MT-"], ["X7", "Y7"], ["C3", "T3"], ["D5", "U5"]]},
        {"name": "山岚/青禾", "replacements": [["岚风", "山岚"], ["沐川", "青禾"], ["LF-", "SL-"], ["MC-", "QH-"], ["X7", "L7"], ["C3", "H3"], ["D5", "V5"]]},
        {"name": "海岚/禾木", "replacements": [["岚风", "海岚"], ["沐川", "禾木"], ["LF-", "HL-"], ["MC-", "HM-"], ["X7", "H7"], ["C3", "K3"], ["D5", "W5"]]},
        {"name": "松岚/小满", "replacements": [["岚风", "松岚"], ["沐川", "小满"], ["LF-", "SO-"], ["MC-", "XM-"], ["X7", "S7"], ["C3", "L3"], ["D5", "X5"]]},
        {"name": "月岚/鹿鸣", "replacements": [["岚风", "月岚"], ["沐川", "鹿鸣"], ["LF-", "YL-"], ["MC-", "LM-"], ["X7", "M7"], ["C3", "N3"], ["D5", "Y5"]]},
    ],
    "D2": [
        {"name": "峰岭/沃田/星枢", "replacements": [["云杉科技", "峰岭科技"], ["青禾食品", "沃田食品"], ["云枢", "星枢云"]]},
        {"name": "蓝湾/谷雨/天枢", "replacements": [["云杉科技", "蓝湾科技"], ["青禾食品", "谷雨食品"], ["云枢", "天枢云"]]},
        {"name": "拓野/禾丰/云帆", "replacements": [["云杉科技", "拓野科技"], ["青禾食品", "禾丰食品"], ["云枢", "云帆服务"]]},
        {"name": "睿林/沁园/极点", "replacements": [["云杉科技", "睿林科技"], ["青禾食品", "沁园食品"], ["云枢", "极点云"]]},
        {"name": "恒川/麦香/北辰", "replacements": [["云杉科技", "恒川科技"], ["青禾食品", "麦香食品"], ["云枢", "北辰云"]]},
        {"name": "启明/山海/云梯", "replacements": [["云杉科技", "启明科技"], ["青禾食品", "山海食品"], ["云枢", "云梯服务"]]},
        {"name": "卓远/稻香/星环", "replacements": [["云杉科技", "卓远科技"], ["青禾食品", "稻香食品"], ["云枢", "星环云"]]},
        {"name": "沐辰/绿源/云端", "replacements": [["云杉科技", "沐辰科技"], ["青禾食品", "绿源食品"], ["云枢", "云端服务"]]},
        {"name": "瀚海/良田/天幕", "replacements": [["云杉科技", "瀚海科技"], ["青禾食品", "良田食品"], ["云枢", "天幕云"]]},
        {"name": "嘉禾/晨光/极光", "replacements": [["云杉科技", "嘉禾科技"], ["青禾食品", "晨光食品"], ["云枢", "极光云"]]},
    ],
    "D3": [
        {"name": "宁舒汀/澜康G7", "replacements": [["云舒汀", "宁舒汀"], ["澜测 G5", "澜康 G7"], ["澜测", "澜康"], ["G5", "G7"]]},
        {"name": "康舒片/安测A3", "replacements": [["云舒汀", "康舒片"], ["澜测 G5", "安测 A3"], ["澜测", "安测"], ["G5", "A3"]]},
        {"name": "和舒片/泰测T5", "replacements": [["云舒汀", "和舒片"], ["澜测 G5", "泰测 T5"], ["澜测", "泰测"], ["G5", "T5"]]},
        {"name": "宁和片/瑞测R8", "replacements": [["云舒汀", "宁和片"], ["澜测 G5", "瑞测 R8"], ["澜测", "瑞测"], ["G5", "R8"]]},
        {"name": "安泰片/康测K2", "replacements": [["云舒汀", "安泰片"], ["澜测 G5", "康测 K2"], ["澜测", "康测"], ["G5", "K2"]]},
        {"name": "舒宁片/慧测H6", "replacements": [["云舒汀", "舒宁片"], ["澜测 G5", "慧测 H6"], ["澜测", "慧测"], ["G5", "H6"]]},
        {"name": "平舒片/泽测Z4", "replacements": [["云舒汀", "平舒片"], ["澜测 G5", "泽测 Z4"], ["澜测", "泽测"], ["G5", "Z4"]]},
        {"name": "泰宁片/博测B9", "replacements": [["云舒汀", "泰宁片"], ["澜测 G5", "博测 B9"], ["澜测", "博测"], ["G5", "B9"]]},
        {"name": "和宁片/新测X3", "replacements": [["云舒汀", "和宁片"], ["澜测 G5", "新测 X3"], ["澜测", "新测"], ["G5", "X3"]]},
        {"name": "康宁片/安澜L7", "replacements": [["云舒汀", "康宁片"], ["澜测 G5", "安澜 L7"], ["澜测", "安澜"], ["G5", "L7"]]},
    ],
    "D4": [
        {"name": "FastRet/CMQA-5k", "replacements": [["LiteRet", "FastRet"], ["CMDQA-3k", "CMQA-5k"]]},
        {"name": "TinyRAG/CNQA-4k", "replacements": [["LiteRet", "TinyRAG"], ["CMDQA-3k", "CNQA-4k"]]},
        {"name": "QuickRank/MQA-6k", "replacements": [["LiteRet", "QuickRank"], ["CMDQA-3k", "MQA-6k"]]},
        {"name": "LeanRet/ZHQA-8k", "replacements": [["LiteRet", "LeanRet"], ["CMDQA-3k", "ZHQA-8k"]]},
        {"name": "MicroSearch/DQA-10k", "replacements": [["LiteRet", "MicroSearch"], ["CMDQA-3k", "DQA-10k"]]},
        {"name": "RapidRet/CQA-7k", "replacements": [["LiteRet", "RapidRet"], ["CMDQA-3k", "CQA-7k"]]},
        {"name": "SlimRAG/LQA-9k", "replacements": [["LiteRet", "SlimRAG"], ["CMDQA-3k", "LQA-9k"]]},
        {"name": "BorderRet/HQA-12k", "replacements": [["LiteRet", "BorderRet"], ["CMDQA-3k", "HQA-12k"]]},
        {"name": "PocketRet/EQA-15k", "replacements": [["LiteRet", "PocketRet"], ["CMDQA-3k", "EQA-15k"]]},
        {"name": "EcoRet/TQA-20k", "replacements": [["LiteRet", "EcoRet"], ["CMDQA-3k", "TQA-20k"]]},
    ],
    "D5": [
        {"name": "雨港来信/沈砚", "replacements": [["雾港", "雨港"], ["北纬三十度", "东经一百二十度"], ["沈砚", "顾言"], ["林晚", "苏晴"]]},
        {"name": "第七渡口/程野", "replacements": [["雾港", "渡口"], ["北纬三十度", "南纬四十度"], ["沈砚", "程野"], ["林晚", "苏禾"]]},
        {"name": "星河守夜人/顾遥", "replacements": [["雾港", "星河港"], ["北纬三十度", "西经七十度"], ["沈砚", "顾遥"], ["林晚", "白露"]]},
        {"name": "潮声旅馆/江屿", "replacements": [["雾港", "潮声港"], ["北纬三十度", "北纬五十度"], ["沈砚", "江屿"], ["林晚", "林澈"]]},
        {"name": "雨港纪事/许南", "replacements": [["雾港", "雨港"], ["北纬三十度", "东经九十度"], ["沈砚", "许南"], ["林晚", "陈默"]]},
        {"name": "南纬四十度/陆远", "replacements": [["雾港", "远港"], ["北纬三十度", "南纬四十度"], ["沈砚", "陆远"], ["林晚", "沈知夏"]]},
        {"name": "北岸航线/周迟", "replacements": [["雾港", "北岸港"], ["北纬三十度", "北纬六十度"], ["沈砚", "周迟"], ["林晚", "叶棠"]]},
        {"name": "长夜将明/顾南", "replacements": [["雾港", "长夜港"], ["北纬三十度", "东经三十度"], ["沈砚", "顾南"], ["林晚", "宋岚"]]},
        {"name": "风从海上来/林深", "replacements": [["雾港", "海风港"], ["北纬三十度", "西经一百度"], ["沈砚", "林深"], ["林晚", "夏栀"]]},
        {"name": "归途列车/陈野", "replacements": [["雾港", "归途港"], ["北纬三十度", "东经六十度"], ["沈砚", "陈野"], ["林晚", "苏晚"]]},
    ],
    "D6": [
        {"name": "NovaBridge", "replacements": [["StarBridge", "NovaBridge"]]},
        {"name": "OrionAPI", "replacements": [["StarBridge", "OrionAPI"]]},
        {"name": "LumenGate", "replacements": [["StarBridge", "LumenGate"]]},
        {"name": "VertexAPI", "replacements": [["StarBridge", "VertexAPI"]]},
        {"name": "PolarisSDK", "replacements": [["StarBridge", "PolarisSDK"]]},
        {"name": "AtlasAPI", "replacements": [["StarBridge", "AtlasAPI"]]},
        {"name": "BeaconStack", "replacements": [["StarBridge", "BeaconStack"]]},
        {"name": "CedarAPI", "replacements": [["StarBridge", "CedarAPI"]]},
        {"name": "DeltaStack", "replacements": [["StarBridge", "DeltaStack"]]},
        {"name": "EchoAPI", "replacements": [["StarBridge", "EchoAPI"]]},
    ],
    "D7": [
        {"name": "峻岭/云栈/分拣", "replacements": [["恒岳制造", "峻岭制造"], ["云仓 SaaS", "云栈 SaaS"], ["智能仓储", "智能分拣"]]},
        {"name": "峰岳/云帆/配送", "replacements": [["恒岳制造", "峰岳制造"], ["云仓 SaaS", "云帆 SaaS"], ["智能仓储", "智能配送"]]},
        {"name": "泰岳/云台/盘点", "replacements": [["恒岳制造", "泰岳制造"], ["云仓 SaaS", "云台 SaaS"], ["智能仓储", "智能盘点"]]},
        {"name": "衡岳/云桥/调度", "replacements": [["恒岳制造", "衡岳制造"], ["云仓 SaaS", "云桥 SaaS"], ["智能仓储", "智能调度"]]},
        {"name": "华岳/云岭/包装", "replacements": [["恒岳制造", "华岳制造"], ["云仓 SaaS", "云岭 SaaS"], ["智能仓储", "智能包装"]]},
        {"name": "启岳/云帆数科/搬运", "replacements": [["恒岳制造", "启岳制造"], ["云仓 SaaS", "云帆数科"], ["智能仓储", "智能搬运"]]},
        {"name": "卓岳/云图/质检", "replacements": [["恒岳制造", "卓岳制造"], ["云仓 SaaS", "云图 SaaS"], ["智能仓储", "智能质检"]]},
        {"name": "润岳/云脉/补货", "replacements": [["恒岳制造", "润岳制造"], ["云仓 SaaS", "云脉 SaaS"], ["智能仓储", "智能补货"]]},
        {"name": "成岳/云峰/拣选", "replacements": [["恒岳制造", "成岳制造"], ["云仓 SaaS", "云峰 SaaS"], ["智能仓储", "智能拣选"]]},
        {"name": "安岳/云启/运输", "replacements": [["恒岳制造", "安岳制造"], ["云仓 SaaS", "云启 SaaS"], ["智能仓储", "智能运输"]]},
    ],
    "D8": [
        {"name": "澜海新区/知识库", "replacements": [["澄海新区", "澜海新区"], ["智能制造产业园", "数字装备产业园"]]},
        {"name": "云川新区/知识库", "replacements": [["澄海新区", "云川新区"], ["智能制造产业园", "云智产业园"]]},
        {"name": "星海新区/知识库", "replacements": [["澄海新区", "星海新区"], ["智能制造产业园", "星工产业园"]]},
        {"name": "临海新区/知识库", "replacements": [["澄海新区", "临海新区"], ["智能制造产业园", "临港产业园"]]},
        {"name": "青港新区/知识库", "replacements": [["澄海新区", "青港新区"], ["智能制造产业园", "青创产业园"]]},
        {"name": "海岳新区/知识库", "replacements": [["澄海新区", "海岳新区"], ["智能制造产业园", "海岳产业园"]]},
        {"name": "南湾新区/知识库", "replacements": [["澄海新区", "南湾新区"], ["智能制造产业园", "南湾产业园"]]},
        {"name": "北麓新区/知识库", "replacements": [["澄海新区", "北麓新区"], ["智能制造产业园", "北麓产业园"]]},
        {"name": "东澜新区/知识库", "replacements": [["澄海新区", "东澜新区"], ["智能制造产业园", "东澜产业园"]]},
        {"name": "西屿新区/知识库", "replacements": [["澄海新区", "西屿新区"], ["智能制造产业园", "西屿产业园"]]},
    ],
}

# 每领域每簇的 10 篇格式方案（A/B 交替），100 篇合计精确匹配 plan 目标。
FORMAT_PLANS = {
    "D1": {"A": ["pdf", "pdf", "pdf", "docx", "docx", "xlsx", "xlsx", "md", "md", "md"], "B": ["pdf", "pdf", "docx", "docx", "xlsx", "xlsx", "xlsx", "md", "md", "md"], "existing": 2},
    "D2": {"A": ["pdf", "pdf", "pdf", "pdf", "docx", "docx", "docx", "docx", "md", "md"], "B": ["pdf", "pdf", "pdf", "docx", "docx", "docx", "docx", "docx", "xlsx", "md"], "existing": 0},
    "D3": {"A": ["pdf", "pdf", "pdf", "docx", "docx", "docx", "xlsx", "md", "md", "md"], "B": ["pdf", "pdf", "pdf", "docx", "docx", "xlsx", "xlsx", "md", "md", "md"], "existing": 0},
    "D4": {"A": ["pdf", "pdf", "pdf", "pdf", "docx", "md", "md", "md", "md", "md"], "B": ["pdf", "pdf", "pdf", "pdf", "docx", "xlsx", "md", "md", "md", "md"], "existing": 0},
    "D5": {"A": ["pdf", "docx", "docx", "md", "md", "md", "md", "md", "md", "md"], "B": ["pdf", "docx", "docx", "docx", "md", "md", "md", "md", "md", "md"], "existing": 0},
    "D6": {"A": ["pdf", "pdf", "docx", "md", "md", "md", "md", "md", "md", "md"], "B": ["pdf", "pdf", "docx", "xlsx", "md", "md", "md", "md", "md", "md"], "existing": 0},
    "D7": {"A": ["pdf", "pdf", "docx", "docx", "xlsx", "xlsx", "xlsx", "xlsx", "xlsx", "md"], "B": ["pdf", "pdf", "docx", "docx", "docx", "xlsx", "xlsx", "xlsx", "xlsx", "md"], "existing": 0},
    "D8": {"A": ["pdf", "pdf", "pdf", "docx", "docx", "md", "md", "md", "md", "md"], "B": ["pdf", "pdf", "docx", "docx", "xlsx", "md", "md", "md", "md", "md"], "existing": 0},
}

# 各领域表格角色标题模板与 sheet 生成类型
TABLE_ROLE_TITLES = {
    "D1": ["{brand} 产品参数与能效表", "{brand} 配件与服务价格表", "{brand} 型号对比表"],
    "D2": ["{brand} 合同条款与金额对照表"],
    "D3": ["{brand} 检验项目价格与参考区间表", "{brand} 药品规格与用法表"],
    "D4": ["{brand} 实验数据与统计结果表"],
    "D6": ["{brand} 接口与配额参数表"],
    "D7": ["{brand} 季度经营数据表", "{brand} 产品价格与成本表", "{brand} 财务预测表", "{brand} 采购成本对比表", "{brand} 年度预算表"],
    "D8": ["{brand} 园区经济指标统计表"],
}