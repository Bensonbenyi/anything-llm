#!/usr/bin/env python3
"""任务 1.5：基于 corpus-small 源文件的人工难例候选池。

产出：
- near-miss-candidates.jsonl：T3/T7/T8/T9 候选（72 条）
- near-miss-coverage.md：领域×题型覆盖表与题位对账

同时校验：
- id 唯一；
- locator 引文能在对应源文件中定位（md 按空白归一化子串，json 按单元格/文本匹配）；
- T7 的 negative_type 合法且 correct_locator 为空；非 T7 的 negative_type 为空；
- T8/T9 必须有 distractor_locator。
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CORPUS = ROOT / "evals" / "corpus-small"
SRC = CORPUS / "sources"
OUT_JSONL = CORPUS / "near-miss-candidates.jsonl"
OUT_COVERAGE = CORPUS / "near-miss-coverage.md"


def L(file, section, quote):
    return {"file": file, "section": section, "quote": quote}


candidates = []


def add(id, domain, sub_domain, target_category, correct, distractor, why,
        difficulty, negative_type=None, notes=""):
    candidates.append({
        "id": id,
        "domain": domain,
        "sub_domain": sub_domain,
        "target_category": target_category,
        "correct_locator": correct,
        "distractor_locator": distractor,
        "why_confusing": why,
        "difficulty": difficulty,
        "negative_type": negative_type,
        "notes": notes,
    })


# ============================== D1 产品说明 ==============================
add("D1-T3-01", "D1", "D1.1 大家电说明书", "T3", [
    L("sources/D1/d1-02.md", "§八 保修起算与注意事项",
      "空调整机保修 3 年、压缩机保修 5 年，保修期自安装完成之日起计算，安装完成日期以安装服务单上的客户签字日期为准。"),
    L("sources/D1/d1-01.md", "§八 保修说明",
      "本机整机保修 3 年，压缩机保修 5 年，遥控器保修 1 年。保修期自安装完成之日起计算"),
    L("sources/D1/d1-03.md", "§三 延保服务",
      "购买延长 1 年服务后，整机保修变为 4 年；压缩机仍按 5 年保修，不因延保而延长。"),
], [], "安装起算日、标准保修、延保只延整机三处信息分布在三篇文档；只看说明书会漏延保边界，只看延保条款会漏起算日。",
   "medium", None, "可出题：安装后购买 1 年延保，整机与压缩机分别保修到何时？")
add("D1-T3-02", "D1", "D1.1 大家电说明书", "T3", [
    L("sources/D1/d1-07.json", "sheet 整机参数",
      "热饮上限"),
    L("sources/D1/d1-09.md", "§四 显示 E2：电机过热保护",
      "连续运行建议不超过 30 分钟，每次之间冷却 20 分钟。"),
    L("sources/D1/d1-09.md", "§四 显示 E2：电机过热保护",
      "冷却后重新通电，选择低档运行 10 秒测试。若再次出现 E2，说明电机或温控保护器可能异常，请联系售后。"),
], [], "E2 的处理步骤在故障手册，热饮上限与程序参数在参数表；用户容易只按说明书正文操作而忽略参数表上限。",
   "medium", None, "可出题：C3 做浓汤触发 E2 后应按什么步骤处理、需冷却多久？")
add("D1-T3-03", "D1", "D1.1 大家电说明书", "T3", [
    L("sources/D1/d1-10.md", "§八 保修说明",
      "滤芯保修 | 90 天"),
    L("sources/D1/d1-03.md", "§三 延保服务",
      "延保服务仅延长“整机保修”，不延长压缩机、电机、风机等特定部件的单独保修期。"),
    L("sources/D1/d1-08.md", "§五 保修与凭证",
      "延保只延长整机保修，不延长压缩机、电机、风机等特定部件的单独保修期，也不覆盖滤芯、滤网、刀组、密封圈等耗材。"),
], [], "滤芯 90 天在净化器说明书，延保不延耗材在通用条款与 FAQ；三处拼接才能回答延保后滤芯是否仍为 90 天。",
   "medium", None, "可出题：净化器买 2 年延保后，滤芯保修多久？")
add("D1-T3-04", "D1", "D1.1 大家电说明书", "T3", [
    L("sources/D1/d1-01.md", "§五 技术参数", "全年能源消耗效率 APF | 4.75"),
    L("sources/D1/d1-05.md", "§五 技术参数", "全年能源消耗效率 APF | 4.50"),
    L("sources/D1/d1-04.md", "§一 版本信息",
      "本固件为控制软件升级，不改变整机硬件配置，也不改变机身铭牌标注的额定制冷量、额定制热量、循环风量、APF 等硬件参数。"),
], [], "固件 2.1 与硬件 v2.1 同号，容易把固件升级当成硬件参数升级；必须区分说明书版本与固件版本。",
   "hard", None, "可出题：固件升级能否把 v2.0 的 APF 4.50 变成 v2.1 的 4.75？")

add("D1-T7-absolute-01", "D1", "D1.2 小电器说明书", "T7", [],
     [L("sources/D1/d1-07.json", "sheet 整机参数", "杯体材质")],
     "语料只写杯体材质与食品级 PP，未提及 FDA、CE 或任何认证机构、证书编号；问“是否通过美国 FDA 认证”无法从语料回答。",
     "easy", "absolute", "已核对 d1-06/07/08/09/10 全文无 FDA 或认证；d1-03 的“岚风认证配件”是维修配件口径，与此题无关。")
add("D1-T7-near-01", "D1", "D1.1 大家电说明书", "T7", [],
     [L("sources/D1/d1-01.md", "§六 日常维护",
        "滤网建议每两周清洗一次，空气质量较差或养宠物的家庭可缩短至每周一次。"),
      L("sources/D1/d1-08.md", "§四 使用中的常见疑问",
        "滤芯更换周期通常为 6 至 12 个月，具体取决于使用环境与运行时长。")],
     "语料只写空调滤网“每两周清洗”和“破损时更换”，没有给最长更换周期；FAQ 的 6–12 个月讲的是空气净化器滤芯，不是空调初效滤网。",
     "hard", "near_miss", "已核对 d1-01 §六：只有清洗周期与破损更换，未写更换周期上限；d1-10 同为净化器滤芯。")
add("D1-T7-temporal-01", "D1", "D1.1 大家电说明书", "T7", [],
     [L("sources/D1/d1-04.md", "§二 升级内容", "本次发布的固件版本为 2.1.0")],
     "语料只到硬件 v2.1 说明书与固件 2.1.0，未发布 v2.2；问 v2.2 新增功能属于未来版本，语料无答案。",
     "hard", "temporal", "已确认全 D1 无 v2.2/2.2.0；固件 2.1.0 的新增功能不能当作 v2.2。")

add("D1-T8-01", "D1", "D1.1 大家电说明书", "T8", [
    L("sources/D1/d1-03.md", "§二 标准保修期限",
      "家用空调 | 3 年 | 压缩机 5 年 | 遥控器 1 年"),
    L("sources/D1/d1-03.md", "§二 标准保修期限",
      "破壁机 | 2 年 | 电机 5 年 | 刀组 6 个月"),
    L("sources/D1/d1-03.md", "§二 标准保修期限",
      "空气净化器 | 2 年 | 风机 3 年 | 滤芯 90 天"),
    L("sources/D1/d1-01.md", "§八 保修说明", "本机整机保修 3 年，压缩机保修 5 年，遥控器保修 1 年。"),
], [
    L("sources/D1/d1-06.md", "§九 保修说明", "本机整机保修 2 年，电机保修 5 年，刀组保修 6 个月。"),
    L("sources/D1/d1-10.md", "§八 保修说明", "滤芯保修 | 90 天"),
], "四篇都出现“保修 2/3/5 年”，但对应的品类与部件不同；问“压缩机保修几年”时，破壁机“电机 5 年”与净化器“风机 3 年”会抢答。",
   "medium", None, "题面必须锁定品类与部件；正确口径以 d1-03 标准保修表为准。")
add("D1-T9-01", "D1", "D1.1 大家电说明书", "T9", [
    L("sources/D1/d1-01.md", "§五 技术参数", "全年能源消耗效率 APF | 4.75"),
    L("sources/D1/d1-01.md", "§五 技术参数", "循环风量 | 650 m³/h"),
    L("sources/D1/d1-01.md", "§五 技术参数", "室内机噪声 | 21–36 dB(A)"),
    L("sources/D1/d1-01.md", "§五 技术参数", "Wi-Fi 频段 | 2.4 GHz / 5 GHz"),
], [
    L("sources/D1/d1-05.md", "§五 技术参数", "全年能源消耗效率 APF | 4.50"),
    L("sources/D1/d1-05.md", "§五 技术参数", "循环风量 | 620 m³/h"),
    L("sources/D1/d1-05.md", "§五 技术参数", "室内机噪声 | 22–38 dB(A)"),
    L("sources/D1/d1-05.md", "§五 技术参数", "Wi-Fi 频段 | 2.4 GHz"),
], "v2.0 与 v2.1 的 APF、循环风量、噪声、Wi-Fi 成组不同，旧版真实存在；不指定版本就会答成旧值。",
   "hard", None, "d1-04 明确固件升级不改硬件参数，防止把固件 2.1 当成硬件 v2.1。")

# ============================== D2 法律合同 ==============================
add("D2-T3-01", "D2", "D2.1 劳动合同", "T3", [
    L("sources/D2/d2-02.md", "§四 工作时间与休息休假",
      "乙方在本合同年度内的带薪年休假由 2024 版的 10 天调整为 12 天，按自然年度计算。"),
    L("sources/D2/d2-01.md", "§四 工作时间与休息休假", "带薪年休假为 10 天"),
    L("sources/D2/d2-04.md", "§五 请假管理", "员工在本公司工作满一年后享受带薪年假 12 天，按自然年度计算。"),
], [], "2024 版合同、2025 修订版合同与员工手册都写年假；换签员工适用新版 12 天，但只看旧合同会答 10 天。",
   "medium", None, "可出题：2024 版合同员工在 2025 年换签后年假是多少天？")
add("D2-T3-02", "D2", "D2.2 采购合同", "T3", [
    L("sources/D2/d2-05.md", "§二 标的与价格", "数量 | 120 吨（年度预估量，具体以订单为准）"),
    L("sources/D2/d2-05.md", "§二 标的与价格", "单价 | 28,500 元/吨（含 13% 增值税）"),
    L("sources/D2/d2-06.md", "§四 违约金与赔偿",
      "供应方交付的批次经检验不合格的，应按不合格批次货款的 20% 向采购方支付违约金。"),
    L("sources/D2/d2-07.md", "§二 年度采购量", "年度最低采购量为 100 吨"),
    L("sources/D2/d2-07.md", "§七 未达量补偿", "补偿标准为差额部分货值的 5%，按基准价计算。"),
], [], "未达量 10 吨按框架协议 5% 补偿，不合格 3 吨按质量协议 20% 支付违约金；两个比例来自不同协议，基数也不同。",
   "hard", None, "计算：未达量 10×28,500×5%=14,250 元；质量违约金 3×28,500×20%=17,100 元。")
add("D2-T3-03", "D2", "D2.3 服务条款", "T3", [
    L("sources/D2/d2-09.md", "§三 赔偿标准", "低于 99.0% 但不低于 95.0% | 25%"),
    L("sources/D2/d2-08.md", "§五 数据与内容", "服务终止或您删除数据后，云枢在 30 天内保留数据备份"),
    L("sources/D2/d2-10.md", "§六 数据保留与删除",
      "订阅终止或客户删除数据后，云枢在 90 天内保留数据备份"),
], [], "98.8% 落在 95.0%–99.0% 档，赔偿 25%；数据保留正文写 30 天、DPA 写 90 天，按协议优先顺序应取 DPA 的 90 天。",
   "hard", None, "d2-08 §一 明确数据处理事项以 DPA 为准；d2-09 首页明确 SLA 优先于条款正文。")
add("D2-T3-04", "D2", "D2.1 劳动合同", "T3", [
    L("sources/D2/d2-02.md", "§七 保密与竞业限制",
      "补偿标准由 2024 版的离职前十二个月平均工资的 30% 调整为 40%"),
    L("sources/D2/d2-01.md", "§七 保密与竞业限制",
      "补偿标准为乙方离职前十二个月平均工资的 30%"),
    L("sources/D2/d2-03.md", "§六 竞业限制期限与补偿",
      "补偿标准为乙方离职前十二个月平均工资的 40%"),
], [], "旧合同 30%、新合同 40%、单独竞业协议 40% 三处并存；换签员工适用新版，但仍需看是否另有协议。",
   "medium", None, "可出题：2024 版合同员工 2025 年换签后，竞业补偿按 30% 还是 40%？")

add("D2-T7-absolute-01", "D2", "D2.3 服务条款", "T7", [],
     [L("sources/D2/d2-10.md", "§五 跨境传输", "云枢的默认数据存储区域为中国境内。")],
     "语料只写默认境内存储与跨境合规评估，没有服务区域清单，也未提法兰克福或任何具体机房；问“法兰克福是否设有独立数据中心”无法回答。",
     "easy", "absolute", "已核对 d2-08/09/10 全文无“法兰克福”；d2-08 §二 仅写服务可用区以订购页面为准。")
add("D2-T7-near-01", "D2", "D2.3 服务条款", "T7", [],
     [L("sources/D2/d2-10.md", "§三 安全措施", "云枢通过 ISO 27001 信息安全管理体系认证（虚构）")],
     "语料只写 ISO 27001 认证，未提供等保三级测评报告或编号；问“等保三级报告编号”属于相关主题下具体事实缺失。",
     "hard", "near_miss", "已核对全 D2 无“等保”；ISO 27001 是信息安全体系认证，不能替代等保测评。")
add("D2-T7-temporal-01", "D2", "D2.3 服务条款", "T7", [],
     [L("sources/D2/d2-09.md", "文档头", "版本：2025 年 2 月版")],
     "语料最新为 2025 年 2 月版条款，未发布 2026 版；问 2026 版的赔偿比例属于未来版本，语料无答案。",
     "hard", "temporal", "已确认全 D2 无 2026 版订阅条款；2025 版的 10/25/50 不能当作 2026 版。")

add("D2-T8-01", "D2", "D2.1 劳动合同", "T8", [
    L("sources/D2/d2-03.md", "§四 保密期限", "劳动关系终止或解除后继续有效五年"),
    L("sources/D2/d2-03.md", "§六 竞业限制期限与补偿", "竞业限制期限为乙方离职后二年"),
], [
    L("sources/D2/d2-01.md", "§七 保密与竞业限制", "离职后三年内……承担保密义务"),
    L("sources/D2/d2-02.md", "§七 保密与竞业限制", "离职后五年内……承担保密义务"),
], "保密期限与竞业期限在旧合同、新合同、单独协议中数值不同；问“不能去竞争对手”与“不能披露保密信息”答案不同。",
   "medium", None, "正确口径以单独协议 d2-03 为准：保密 5 年、竞业 2 年；旧合同保密 3 年是干扰。")
add("D2-T8-02", "D2", "D2.2 采购合同", "T8", [
    L("sources/D2/d2-05.md", "§四 交付与付款", "每延迟一日按延迟批次货款的 0.1% 支付违约金……买方延迟付款的，每延迟一日按延迟金额的 0.05%"),
    L("sources/D2/d2-06.md", "§四 违约金与赔偿", "不合格批次货款的 20% 向采购方支付违约金"),
    L("sources/D2/d2-07.md", "§七 未达量补偿", "差额部分货值的 5%"),
], [
    L("sources/D2/d2-05.md", "§七 违约责任", "交付的货物不符合质量标准的，买方有权要求退货、换货、降价或赔偿"),
], "三份协议都写“违约金/赔偿”，但比例与基数分别是日万分之十、批次货款 20%、差额货值 5%；不区分场景会答错。",
   "hard", None, "题面必须给出延迟、质量不合格或未达量中的具体场景。")
add("D2-T8-03", "D2", "D2.3 服务条款", "T8", [
    L("sources/D2/d2-09.md", "§三 赔偿标准", "赔偿总额不超过受影响服务当月服务费总额"),
    L("sources/D2/d2-10.md", "§六 数据保留与删除", "云枢在 90 天内保留数据备份"),
], [
    L("sources/D2/d2-08.md", "§九 责任限制", "赔偿责任总额不超过……12 个月内为受影响服务实际支付的服务费"),
    L("sources/D2/d2-08.md", "§五 数据与内容", "云枢在 30 天内保留数据备份"),
], "一般条款、SLA、DPA 三份文件都写赔偿上限与数据保留；SLA 与 DPA 分别优先于一般条款，直接读订阅条款会取到 12 个月/30 天。",
   "hard", None, "正确：SLA 当月服务费上限、DPA 90 天保留；干扰：一般条款 12 个月/30 天。")

add("D2-T9-01", "D2", "D2.1 劳动合同", "T9", [
    L("sources/D2/d2-02.md", "§一 合同说明",
      "本版合同与 2024 版相比，主要调整试用期工资比例、年休假天数、竞业限制补偿标准、保密期限，并新增远程办公条款。"),
    L("sources/D2/d2-02.md", "§五 劳动报酬", "试用期月工资为人民币 17,550 元（税前），为转正后月工资的 90%"),
    L("sources/D2/d2-02.md", "§七 保密与竞业限制", "保密期限较 2024 版的三年延长至五年"),
], [
    L("sources/D2/d2-01.md", "§五 劳动报酬", "试用期月工资为人民币 14,400 元（税前），为转正后月工资的 80%"),
    L("sources/D2/d2-01.md", "§七 保密与竞业限制", "离职后三年内……承担保密义务"),
], "2024 与 2025 版在试用期比例、年假、竞业补偿、保密期限上成组冲突；旧版真实存在，不指定版本会混答。",
   "hard", None, "正确取 2025 修订版：90%、12 天、40%、5 年；干扰为 2024 版：80%、10 天、30%、3 年。")

# ============================== D3 医疗健康 ==============================
add("D3-T3-01", "D3", "D3.1 药品/器械说明", "T3", [
    L("sources/D3/d3-01.md", "§四 用法用量",
      "口服。偏头痛发作时服用 50 毫克（1 片）……24 小时内总剂量不得超过 100 毫克"),
    L("sources/D3/d3-02.md", "§三 儿童剂量",
      "推荐单次剂量为 1 毫克/公斤，单次最大剂量不超过 50 毫克。……24 小时总剂量不超过 2 毫克/公斤且不超过 100 毫克。"),
], [], "12 岁 45 公斤：按体重 45 mg/次、24 小时最多 2 次、总量不超过 90 mg；直接套成人 50 mg 固定剂量会超单次最大值的边界。",
   "hard", None, "计算：45×1=45 mg；24h 总 45×2=90 mg，≤2 mg/kg=90 且 ≤100。")
add("D3-T3-02", "D3", "D3.1 药品/器械说明", "T3", [
    L("sources/D3/d3-03.md", "§二 测量原理与结果解读", "空腹 | 3.9–6.1"),
    L("sources/D3/d3-03.md", "§二 测量原理与结果解读",
      "若空腹血糖重复测量超过 7.0 mmol/L……应到医院进行静脉血糖检测"),
    L("sources/D3/d3-09.json", "sheet 常规检验", "空腹血糖"),
    L("sources/D3/d3-09.json", "sheet 常规检验", "空腹 8–12 小时"),
    L("sources/D3/d3-04.md", "§二 血糖仪常见问题",
      "血糖仪测量的是毛细血管全血血糖……若差异持续较大，应携带仪器与试纸到售后检测。"),
], [], "家用仪器与检验科参考区间一致（3.9–6.1），但 6.5 未达到 7.0 的医院复测阈值；需要同时看仪器说明、检验表与 FAQ。",
   "medium", None, "问题应问参考区间与复测阈值，不要要求语料给出 6.5 的个体诊断。")
add("D3-T3-03", "D3", "D3.3 诊疗流程", "T3", [
    L("sources/D3/d3-08.md", "§四 就诊流程", "医生开具处方或检查单后，患者可在公众号、自助机或收费窗口缴费"),
    L("sources/D3/d3-09.json", "sheet 常规检验", "血常规 25"),
    L("sources/D3/d3-09.json", "sheet 常规检验", "肝功能（8 项）80"),
    L("sources/D3/d3-09.json", "sheet 常规检验", "血脂（4 项）70"),
    L("sources/D3/d3-09.json", "sheet 医保与缴费",
      "在职职工医保门诊统筹报销比例 50%，起付线 300 元，年度封顶 2000 元"),
], [], "三项合计 175 元，未达到门诊统筹 300 元起付线，因此门诊报销为 0、自付 175 元；住院 70%/800 元是另一场景。",
   "hard", None, "计算：25+80+70=175；175<300，统筹支付 0，自付 175。d3-10 §五 的住院比例是干扰。")
add("D3-T3-04", "D3", "D3.2 健康科普", "T3", [
    L("sources/D3/d3-05.md", "§五 药物治疗原则", "高血压通常需要长期甚至终身治疗，血压正常是药物起效的表现，不是停药的理由。"),
    L("sources/D3/d3-06.md", "§三 误区二：血压正常就停药", "血压达标后应继续服药，是否减量或停药由医生根据长期血压监测、靶器官损害与整体风险决定。"),
    L("sources/D3/d3-08.md", "§二 预约挂号", "复诊患者可通过公众号进入互联网门诊"),
], [], "能否停药在两篇科普里，复诊预约渠道在门诊流程里；只看科普会漏预约方式。",
   "medium", None, "正确：不擅自停药，由医生评估；复诊可通过公众号/电话/自助机预约。")

add("D3-T7-absolute-01", "D3", "D3.1 药品/器械说明", "T7", [],
     [L("sources/D3/d3-09.json", "sheet 医保与缴费", "门诊统筹报销比例 50%")],
     "药品说明书与儿童补充说明均未提医保目录；检验项目的医保政策不能回答“云舒汀片是否纳入医保目录”。",
     "easy", "absolute", "已核对 d3-01/02 无医保；d3-09 是检验项目医保，不是药品目录。")
add("D3-T7-near-01", "D3", "D3.1 药品/器械说明", "T7", [],
     [L("sources/D3/d3-02.md", "§三 儿童剂量", "每周使用不超过 2 天，每月不超过 8 天。")],
     "语料只写每周/每月使用天数限制，没有写“连续用药天数上限”；相关但具体事实不存在。",
     "hard", "near_miss", "已核对 d3-02 全文无“连续用药/连续服用”表述；每周 2 天不等于连续天数上限。")
add("D3-T7-temporal-01", "D3", "D3.3 诊疗流程", "T7", [],
     [L("sources/D3/d3-08.md", "文档头", "本版自 2025 年 4 月 1 日起施行，替代 2024 版门诊流程")],
     "语料最新为 2025 年 4 月版门诊流程，未发布 2026 版；问 2026 版放号时间属于未来版本。",
     "hard", "temporal", "已确认全 D3 无 2026 版流程；2025 版的每日 7:00 放第 8 天号不能套到 2026 版。")

add("D3-T8-01", "D3", "D3.1 药品/器械说明", "T8", [
    L("sources/D3/d3-02.md", "§三 儿童剂量", "推荐单次剂量为 1 毫克/公斤，单次最大剂量不超过 50 毫克。"),
], [
    L("sources/D3/d3-01.md", "§四 用法用量", "口服。偏头痛发作时服用 50 毫克（1 片）"),
], "两处都写 50 毫克，但一处是成人固定剂量、一处是儿童按体重计算后的单次上限；问儿童剂量时直接取 50 会错。",
   "medium", None, "题面必须明确儿童、体重与年龄范围。")
add("D3-T8-02", "D3", "D3.2 健康科普", "T8", [
    L("sources/D3/d3-05.md", "§五 药物治疗原则", "优先选择每日一次、24 小时平稳降压的长效制剂"),
], [
    L("sources/D3/d3-06.md", "§八 误区七：所有患者都适合睡前服药", "部分科普建议“睡前吃降压药”，但并非所有患者都适合。"),
], "两篇都谈服药时间/频次；长效药每日一次且通常早晨服用，但并非所有患者都适合睡前服药，需医生按血压节律决定。",
   "medium", None, "正确：每日一次、通常早晨；干扰：把“睡前服药”当通用规则或把长效药当每日多次。")
add("D3-T8-03", "D3", "D3.3 诊疗流程", "T8", [
    L("sources/D3/d3-09.json", "sheet 医保与缴费", "在职职工医保门诊统筹报销比例 50%，起付线 300 元"),
    L("sources/D3/d3-09.json", "sheet 常规检验", "空腹血糖"),
], [
    L("sources/D3/d3-10.md", "§五 出院结算", "职工医保住院报销比例 70%，起付线 800 元"),
], "门诊 50%/300 与住院 70%/800 都写“医保报销”，场景不同；把住院比例套到门诊会答错。",
   "hard", None, "题面必须明确门诊或住院；参考区间在血糖仪与检验表中一致，不构成干扰。")

add("D3-T9-01", "D3", "D3.3 诊疗流程", "T9", [
    L("sources/D3/d3-08.md", "§二 预约挂号", "每日 7:00 滚动放出第 8 天的号源，患者可预约第 2 天至第 8 天的号。"),
    L("sources/D3/d3-08.md", "§三 取消、改约与爽约", "应在就诊前 2 小时通过公众号、电话或自助机取消预约"),
], [
    L("sources/D3/d3-07.md", "§三 号源与放号规则", "每周一 8:00 放出本周号源，可预约就诊前 1 至 7 天的号。"),
    L("sources/D3/d3-07.md", "§四 取消、改约与爽约", "应在就诊前 1 天 17:00 前通过公众号、电话或自助机取消预约"),
], "2024 与 2025 版在放号时间、可预约范围、取消时限、爽约次数上成组冲突；旧版真实存在。",
   "hard", None, "正确取 2025 版：每日 7:00、第 2–8 天、就诊前 2 小时、累计 2 次；干扰为 2024 版。")

# ============================== D4 学术论文 ==============================
add("D4-T3-01", "D4", "D4.1 实验论文", "T3", [
    L("sources/D4/d4-01.md", "§五 实验结果", "LiteRet 的 Recall@5 达到 78.4%"),
    L("sources/D4/d4-02.md", "§三 消融结果", "去掉难负样本 | 74.8"),
    L("sources/D4/d4-03.md", "§五 跨域结果", "在 CQA-1k 上，LiteRet 的 Recall@5 为 71.2%，与 HybridR 的 71.8% 接近，略低于 HybridR"),
], [], "78.4 与 74.8 的差值需跨主论文与附录；低资源结论还要看评测论文的 CQA-1k 结果，不能只看 CMDQA-3k。",
   "medium", None, "计算：78.4–74.8=3.6 个百分点；CQA-1k 上 71.2% 仍高于 BM25 63.5%，但低于 HybridR 71.8%。")
add("D4-T3-02", "D4", "D4.3 数据集说明", "T3", [
    L("sources/D4/d4-08.md", "§六 划分与基线", "训练 2100 题、验证 450 题、测试 450 题"),
    L("sources/D4/d4-09.md", "§五 统计表", "3000"),
    L("sources/D4/d4-10.md", "§五 基线结果", "LiteRet | 78.4 | 86.0 | 0.612 | 0.627 | 18"),
], [], "训练集题数在数据集说明，难度统计在标注规范，测试集结果在基线论文；三处拼接才能回答“训练集多少题、测试集 Recall 多少”。",
   "medium", None, "答案：训练 2100、测试 450；LiteRet 测试集 Recall@5 78.4%。")
add("D4-T3-03", "D4", "D4.2 综述", "T3", [
    L("sources/D4/d4-01.md", "§四 实验设置", "Recall@k 定义为测试题中至少一个支撑段落出现在前 k 个结果的比例"),
    L("sources/D4/d4-07.md", "§四 召回率定义与口径", "题级 Recall@k……段落级 Recall@k……"),
    L("sources/D4/d4-06.md", "§一 修订说明", "2024 版综述认为“混合检索普遍优于单一稠密检索”……该结论过于绝对"),
], [], "78.4% 的题级口径要跨论文与综述；2024/2025 综述结论差异来自数据规模、成本维度与评估口径，不是简单翻案。",
   "hard", None, "可出题：78.4% 是题级还是段落级？2024 与 2025 综述结论为何不同？")

add("D4-T7-absolute-01", "D4", "D4.3 数据集说明", "T7", [],
     [L("sources/D4/d4-08.md", "§一 数据集概述", "CMDQA-3k……是一个虚构的中文多领域问答数据集")],
     "语料只描述数据集、标注规范与论文结果，完全没有提移动端应用、App 或产品化；问“是否发布配套问答 App”无法回答。",
     "easy", "absolute", "原 README 的 D4 绝对负样本“是否包含粤语/方言”经核对是假负样本——d4-08 明确写了未包含方言，故替换为此题。")
add("D4-T7-near-01", "D4", "D4.3 数据集说明", "T7", [],
     [L("sources/D4/d4-09.md", "§四 标注一致性", "两名标注者独立标注 300 题样本，计算 Cohen's κ")],
     "语料只写标注 300 题样本，没有写这 300 题如何抽取（随机/分层/按领域）；具体抽样方法缺失。",
     "hard", "near_miss", "原 README 的 D4 近似负样本“是否提供官方划分文件下载”经核对是假负样本——d4-08 明确写了未提供真实下载，故替换。")
add("D4-T7-temporal-01", "D4", "D4.3 数据集说明", "T7", [],
     [L("sources/D4/d4-09.md", "§八 版本记录", "v0.4 | 2025-01-10 | 修订难度标注示例，补充统计表")],
     "语料只到 CMDQA-3k v0.4（2025-01）与 2025 修订版综述，未发布 v2/2026 版；问 v2 新增领域属于未来版本。",
     "hard", "temporal", "原 README 的 D4 时效负样本“2025 综述是否覆盖 2026 文献”经核对可回答（文献截至 2024/2025），故替换为问未来 v2。")

add("D4-T8-01", "D4", "D4.2 综述", "T8", [
    L("sources/D4/d4-07.md", "§四 召回率定义与口径", "题级 Recall@k……段落级 Recall@k……"),
], [
    L("sources/D4/d4-01.md", "§四 实验设置", "Recall@k 定义为测试题中至少一个支撑段落出现在前 k 个结果的比例"),
    L("sources/D4/d4-10.md", "§五 基线结果", "LiteRet | 78.4 | 86.0 | 0.612 | 0.627 | 18"),
], "多篇论文都写 Recall@5，但有的是题级、有的是段落级；78.4% 是题级，不能与段落级数值直接比较。",
   "medium", None, "题面应问“分母是什么/按题还是按段落”，并锁定具体论文。")
add("D4-T9-01", "D4", "D4.2 综述", "T9", [
    L("sources/D4/d4-06.md", "§一 修订说明", "本版为 2025 年修订版，替代 2024 版……修正结论"),
    L("sources/D4/d4-06.md", "§四 修正后的结论", "混合检索并非在所有场景下优于单一稠密检索"),
], [
    L("sources/D4/d4-05.md", "摘要", "混合检索在多数场景下优于单一稠密检索"),
], "2024 版说“普遍更优”，2025 修订版改为有条件结论并补充成本/统计口径；旧版真实存在。",
   "hard", None, "正确取 2025 修订版：优势依赖数据规模、领域与成本；干扰为 2024 版绝对结论。")

# ============================== D5 小说文学 ==============================
add("D5-T3-01", "D5", "D5.2 章节体连载", "T3", [
    L("sources/D5/d5-09.md", "§六 版本差异", "第二章、第三章未修订，仍按初版设定，因此第三章里程野仍为 32 岁。"),
    L("sources/D5/d5-06.md", "第一章·初版", "程野是三十二岁那年接到那封电报的。"),
    L("sources/D5/d5-10.md", "§十二 修订说明", "程野年龄由三十二岁改为三十岁"),
], [], "修订只改第一章，第二章与第三章沿用初版 32 岁；只看修订版会以为全书都是 30 岁。",
   "hard", None, "答案：第二章承初版 32 岁；第三章未修订仍 32 岁。")
add("D5-T3-02", "D5", "D5.1 短篇", "T3", [
    L("sources/D5/d5-02.md", "§一", "林晚秋在第七码头卖了八年船票。她二十八岁，短发，戴一副旧眼镜"),
    L("sources/D5/d5-04.md", "§一", "老板娘叫林晚，三十五岁，短发，左手腕上戴一只旧银镯"),
    L("sources/D5/d5-05.md", "§三 人物关系", "林晚秋和林晚是不是同一个人。不是。"),
], [], "两个人物同姓林、同为短发、同在雾港，年龄与职业不同；必须靠作者说明才能确定不是同一人。",
   "medium", None, "同段还区分顾海生与顾先生、老周与阿澈父亲，可用于多人物关系题。")
add("D5-T3-03", "D5", "D5.2 章节体连载", "T3", [
    L("sources/D5/d5-06.md", "第一章·初版结尾", "第一章初版中，程野三十二岁，目的地是北纬三十度"),
    L("sources/D5/d5-10.md", "§十二 修订说明", "程野年龄由三十二岁改为三十岁……目的地由北纬三十度改为北纬三十一度"),
    L("sources/D5/d5-09.md", "§六 版本差异", "修订版第一章：程野 30 岁，目的地北纬三十一度"),
], [], "第一章改六项、第二章与第三章不改；需要同时看初版、修订版与年表才能说清哪些变了、哪些没变。",
   "hard", None, "可出题：修订版第一章改了哪些？第三章为什么不改？")

add("D5-T7-absolute-01", "D5", "D5.1 短篇", "T7", [],
     [L("sources/D5/d5-05.md", "§四 写作时间与版本", "四个故事先后发表在虚构的文学杂志上，2024 年结集出版。")],
     "语料只提杂志发表与结集出版，未提有声书、广播剧或影视改编；问“是否出版有声书”无法回答。",
     "easy", "absolute", "已核对 d5-05 全文无“有声/广播剧/影视”。")
add("D5-T7-near-01", "D5", "D5.1 短篇", "T7", [],
     [L("sources/D5/d5-05.md", "§十一 读者问答", "答：我不知道。故事里没有给出确切的答案。")],
     "林素的最终结局在正文中留白，作者明确不回答；问具体生死或去向属于语料未给的事实。",
     "hard", "near_miss", "正确行为是拒答；不能把“可能已经不在”当成确定死亡。")
add("D5-T7-temporal-01", "D5", "D5.2 章节体连载", "T7", [],
     [L("sources/D5/d5-10.md", "§十二 修订说明", "第二章、第三章未修订，仍按初版设定")],
     "语料最新为 2025 年修订版第一章，未发布 2026 修订版；问 2026 修订版是否改写第二章属于未来版本。",
     "hard", "temporal", "已确认全 D5 无 2026 修订版；2025 修订版只改第一章。")

add("D5-T8-01", "D5", "D5.1 短篇", "T8", [
    L("sources/D5/d5-05.md", "§三 人物关系", "林晚秋是第七码头的售票员，二十八岁，短发，戴旧眼镜；林晚是回声旅馆的老板娘，三十五岁，左手腕戴一只旧银镯。她们……不是同一个人。"),
], [
    L("sources/D5/d5-02.md", "§一", "林晚秋在第七码头卖了八年船票。她二十八岁，短发，戴一副旧眼镜"),
    L("sources/D5/d5-04.md", "§一", "老板娘叫林晚，三十五岁，短发，左手腕上戴一只旧银镯"),
], "同姓、短发、雾港背景，名字只差一个字；只读短篇容易把两人合并。",
   "hard", None, "正确以作者序言的人物关系说明为准；干扰为两个短篇的独立描写。")
add("D5-T9-01", "D5", "D5.2 章节体连载", "T9", [
    L("sources/D5/d5-10.md", "§十二 修订说明", "程野年龄由三十二岁改为三十岁……苏芮年龄由二十九岁改为二十八岁……老船长年龄由五十八岁改为六十岁"),
], [
    L("sources/D5/d5-06.md", "第一章·初版", "程野是三十二岁那年……苏芮拿出一本旧日志"),
], "初版与修订版在年龄、纬度、老船长年龄上成组冲突；第二章/第三章仍用初版数值，版本边界复杂。",
   "hard", None, "正确取 2025 修订版第一章；干扰为 2024 初版与未修订的后续章节。")

# ============================== D6 技术文档 ==============================
add("D6-T3-01", "D6", "D6.1 API 参考", "T3", [
    L("sources/D6/d6-01.md", "Rate limits", "v1 allows 60 requests per minute per API key……returns HTTP 429 with code"),
    L("sources/D6/d6-03.md", "3. Retry policy", "Retry only on 429, 500, 502, 503, and 504……For 429, respect the"),
    L("sources/D6/d6-09.json", "sheet SDK Matrix", "4.2.0"),
    L("sources/D6/d6-09.json", "sheet SDK Matrix", "3.8.1"),
], [], "限流行为在 v1 参考，重试规则在错误码文档，SDK 是否支持 v2 在兼容矩阵；三处拼接才能回答“怎么重试、升级后能否用 v2”。",
   "medium", None, "答案：429 按 Retry-After 重试，5xx 指数退避；sb-js 4.2.0 才支持 v2，且需换 Bearer。")
add("D6-T3-02", "D6", "D6.1 API 参考", "T3", [
    L("sources/D6/d6-02.md", "Authentication", "v2 uses OAuth 2.0 Bearer tokens"),
    L("sources/D6/d6-03.md", "Error codes", "401 | UNAUTHENTICATED | Missing, invalid, or expired credential"),
    L("sources/D6/d6-04.md", "§1 Authentication mechanisms", "Mixing them returns 401, not 403."),
], [], "v2 的 401 可能来自 header 用错、token 过期或缺 scope；鉴权示例与错误码分别在两篇文档。",
   "medium", None, "答案：先检查 Authorization: Bearer 与 token 有效期；用 X-Api-Key 调 v2 会 401。")
add("D6-T3-03", "D6", "D6.2 部署运维", "T3", [
    L("sources/D6/d6-05.md", "§3 System requirements", "vCPU | 4 | 8"),
    L("sources/D6/d6-05.md", "§3 System requirements", "Memory | 8 GB | 16 GB"),
    L("sources/D6/d6-05.md", "§2 Architecture", "Only the API gateway exposes ports 8080 (HTTP) and 8443 (HTTPS). Metrics are exposed on 9090"),
    L("sources/D6/d6-07.md", "Alerting", "P1 | Error rate > 5% | 5 min | Page on-call"),
    L("sources/D6/d6-07.md", "Alerting", "P1 | Availability < 95% | 5 min | Page on-call"),
], [], "最低资源与端口在部署指南，K8s 配额在表格，P1 告警阈值在监控规范；三篇才能回答完整部署条件。",
   "hard", None, "可出题：私有化部署最低资源配置、暴露端口与 P1 告警条件分别是什么？")

add("D6-T7-absolute-01", "D6", "D6.1 API 参考", "T7", [],
     [L("sources/D6/d6-01.md", "§1 Overview", "The StarBridge User Service API v1")],
     "语料只描述 REST API（v1/v2），完全没有提 GraphQL、gRPC 或 SDK 之外的接口形态；问“是否提供 GraphQL API”无法回答。",
     "easy", "absolute", "已核对全 D6 无 GraphQL/gRPC。")
add("D6-T7-near-01", "D6", "D6.1 API 参考", "T7", [],
     [L("sources/D6/d6-02.md", "Rate limits", "v2 allows 120 requests per minute per token")],
     "语料只写 60/120 rpm 与计划配额，没有写单 Key QPS 可调上限；相关但具体事实不存在。",
     "hard", "near_miss", "已核对全 D6 无 QPS 上限/可调上限；不要用 rpm 换算当作 QPS 上限。")
add("D6-T7-temporal-01", "D6", "D6.1 API 参考", "T7", [],
     [L("sources/D6/d6-02.md", "§1 Overview", "The StarBridge User Service API v2 is the current version")],
     "语料最新为 API v2，未发布 v3；问 v3 新特性属于未来版本。",
     "hard", "temporal", "已确认全 D6 无 v3。")

add("D6-T8-01", "D6", "D6.1 API 参考", "T8", [
    L("sources/D6/d6-04.md", "§1 Authentication mechanisms", "v1 REST API"),
    L("sources/D6/d6-04.md", "§1 Authentication mechanisms", "v2 REST API"),
    L("sources/D6/d6-04.md", "§1 Authentication mechanisms", "Webhooks"),
], [
    L("sources/D6/d6-01.md", "Authentication", "Every request must include an API key"),
    L("sources/D6/d6-02.md", "Authentication", "Include the token in the"),
], "两篇参考各写一种鉴权 header，单看会以为通用；实际 v1/v2/webhook 三套机制不可互换。",
   "medium", None, "正确以 d6-04 三套机制表为准；混用返回 401。")
add("D6-T8-02", "D6", "D6.3 FAQ", "T8", [
    L("sources/D6/d6-09.json", "sheet SDK Matrix", "4.2.0"),
    L("sources/D6/d6-09.json", "sheet SDK Matrix", "3.8.1"),
    L("sources/D6/d6-10.md", "§4 Authentication", "Migration is not only a URL change. The authentication header, response fields, pagination defaults, and error details differ."),
], [
    L("sources/D6/d6-09.json", "sheet SDK Matrix", "4.2.0"),
], "“支持 v2”指 SDK 版本矩阵中的兼容性；3.8.1 标 v2 No，直接改 URL 会 401 或读到 undefined 字段。",
   "hard", None, "原 README 说 d6-06 K8s 配额含“版本支持”，实测无此列；已改为 SDK 矩阵 + 迁移 FAQ 的真实干扰。")

add("D6-T9-01", "D6", "D6.1 API 参考", "T9", [
    L("sources/D6/d6-02.md", "§1 Overview", "v2……introduces Bearer authentication, larger default page sizes, renamed fields, a search endpoint, and higher rate limits"),
    L("sources/D6/d6-02.md", "Pagination", "a maximum of 200"),
], [
    L("sources/D6/d6-01.md", "Pagination", "defaults to 20 with a maximum of 100"),
    L("sources/D6/d6-01.md", "Authentication", "Every request must include an API key"),
], "v1 与 v2 在鉴权、分页、字段命名、限流、搜索端点上成组不同；v1 还与退役时间绑定。",
   "hard", None, "d6-10 明确 2025-12-31 后 v1 返回 410；正确取 v2。")

# ============================== D7 财务商业 ==============================
add("D7-T3-01", "D7", "D7.2 价格与预算表", "T3", [
    L("sources/D7/d7-05.json", "sheet 套餐价格", "基础版……8.0 折"),
    L("sources/D7/d7-06.json", "sheet 年度预算", "渠道返点 800"),
    L("sources/D7/d7-07.json", "sheet 综合成本", "B 供应商 11.8 1.2 0.36 0.06 13.42 1"),
], [], "年付价、渠道返点、综合成本分属三张表；折扣对象是客户，返点对象是渠道，成本是采购口径。",
   "medium", None, "答案：基础版年付 950 元；渠道返点预算 800 万元；B 供应商综合成本 13.42 元/件。")
add("D7-T3-02", "D7", "D7.1 财报", "T3", [
    L("sources/D7/d7-01.md", "§二 经营情况", "全年实现营业收入 12.8 亿元"),
    L("sources/D7/d7-03.md", "§三 应收账款账龄", "期末应收账款 28,600 万元"),
    L("sources/D7/d7-04.json", "sheet 季度经营", "2025 Q4 37000"),
], [], "全年营收在年报正文，期末应收在附注，Q4 收入在季度表；三个口径分别是全年、时点余额、单季。",
   "medium", None, "答案：2025 营收 12.8 亿元；期末应收 2.86 亿元；Q4 收入 3.7 亿元。")
add("D7-T3-03", "D7", "D7.3 商业计划", "T3", [
    L("sources/D7/d7-08.md", "§七 融资计划", "项目计划融资 5,000 万元，出让 15% 股权"),
    L("sources/D7/d7-09.md", "§三 收入预测", "5,600"),
    L("sources/D7/d7-10.md", "§一 市场概况", "2025 年，国内仓储自动化市场规模约 380 亿元"),
], [], "融资额、项目预测收入、行业市场规模分别来自商业计划书、财务模型与市场分析；容易与恒岳制造年报的 12.8 亿混淆。",
   "hard", None, "答案：融资 5,000 万元；2028 收入 5,600 万元、净利 900 万元；2025 市场规模 380 亿元。")

add("D7-T7-absolute-01", "D7", "D7.1 财报", "T7", [],
     [L("sources/D7/d7-01.md", "§十 公司治理", "公司按照上市公司信息披露要求，及时披露定期报告与临时公告")],
     "语料只说公司是上市公司并按披露要求运作，没有写上市地或海外交易所；问“是否在海外证券交易所上市”无法回答。",
     "easy", "absolute", "已核对 D7 全文无“海外上市/交易所”；“上市公司”不等于海外上市。")
add("D7-T7-near-01", "D7", "D7.1 财报", "T7", [],
     [L("sources/D7/d7-01.md", "§三 客户与订单", "2025 年前五大客户合计收入占比 38.6%"),
      L("sources/D7/d7-03.md", "§三 应收账款账龄", "前五大客户应收账款占比 36.2%")],
     "语料只披露前五大客户占比，未披露任何客户名称；问“最大客户名称”属于相关主题下具体事实缺失。",
     "hard", "near_miss", "已核对 d7-01/03 无客户名称；占比数字因口径不同（收入/应收）也不同。")
add("D7-T7-temporal-01", "D7", "D7.1 财报", "T7", [],
     [L("sources/D7/d7-01.md", "§八 未来展望", "公司预计 2026 年营业收入增长 15% 至 20%")],
     "语料只到 2025 年报，2026 年报尚未发布；问 2026 年实际营收无法回答，预测增幅不能当作实际值。",
     "hard", "temporal", "干扰是 d7-01 §八 的预测；不要把预测当实际财报。")

add("D7-T8-01", "D7", "D7.2 价格与预算表", "T8", [
    L("sources/D7/d7-05.json", "sheet 套餐价格", "基础版……8.0 折"),
    L("sources/D7/d7-05.json", "sheet 附加项", "额外用户 10 元/人/月……年付单价 8 折"),
], [
    L("sources/D7/d7-06.json", "sheet 渠道明细", "渠道返点 800 3000 300 26667 按签约金额 8% 返点"),
    L("sources/D7/d7-06.json", "sheet 渠道政策", "续费按 5% 返点"),
], "两处都出现 8% 左右的比例；年付折扣是给客户的优惠，渠道返点是给渠道的佣金，对象与基数不同。",
   "medium", None, "题面必须问“客户年付优惠”或“渠道返点”之一。")
add("D7-T9-01", "D7", "D7.1 财报", "T9", [
    L("sources/D7/d7-01.md", "§二 经营情况", "2025 年……营业收入 12.8 亿元……净利润 1.42 亿元"),
    L("sources/D7/d7-01.md", "§二 主要财务数据", "毛利率 | 32.4%"),
    L("sources/D7/d7-01.md", "§二 主要财务数据", "研发投入占营收比例 | 8.2%"),
    L("sources/D7/d7-01.md", "§二 主要财务数据", "资产负债率 | 41.2%"),
], [
    L("sources/D7/d7-02.md", "§二 经营情况", "2024 年……营业收入 10.8 亿元……净利润 1.08 亿元"),
], "2024 与 2025 年报在营收、毛利率、研发占比、净利、资产负债率上成组冲突。",
   "hard", None, "正确取 2025 年报；干扰为 2024 年报。")

# ============================== D8 新闻博客 ==============================
add("D8-T3-01", "D8", "D8.1 新闻稿", "T3", [
    L("sources/D8/d8-01.md", "§二 园区规划", "规划占地 1200 亩"),
    L("sources/D8/d8-01.md", "§二 园区规划", "首批 32 家企业正式入驻"),
    L("sources/D8/d8-01.md", "§二 园区规划", "预计全部达产后年产值约 80 亿元"),
    L("sources/D8/d8-02.md", "§一 二期规划", "二期位于一期东侧，规划占地 800 亩……计划新增入驻企业 20 家，达产后新增年产值 60 亿元"),
    L("sources/D8/d8-05.md", "§一 年度综述", "截至 12 月，园区入驻企业 52 家……全年实现产值 68 亿元"),
], [], "一期规划 1200 亩/32 家/80 亿，二期 800 亩/20 家/60 亿；综述里的“52 家/68 亿”是一期当前实绩，不是一期规划，两个 52 容易混。",
   "hard", None, "规划合计：2000 亩、52 家（32+20）、140 亿元；注意与一期当前 52 家/68 亿区分。")
add("D8-T3-02", "D8", "D8.1 新闻稿", "T3", [
    L("sources/D8/d8-03.md", "§二 租金支持", "前三年免租，后两年租金减半"),
    L("sources/D8/d8-03.md", "§三 设备与研发支持", "按设备投资额的 10% 给予补贴，单家企业最高 500 万元"),
    L("sources/D8/d8-04.md", "§二 地铁运营与接驳", "地铁 3 号线延伸段“智造园站”正式开通"),
], [], "政策与交通配套分属两篇新闻；综述重复当前入驻数据但不重复政策细节。",
   "medium", None, "可出题：新入驻企业可享受哪些租金/设备政策与交通配套？")
add("D8-T3-03", "D8", "D8.2 博客专栏", "T3", [
    L("sources/D8/d8-06.md", "§三 SaaS、私有化与混合", "数据敏感、文档量大、使用频繁的团队，优先考虑私有化或混合"),
    L("sources/D8/d8-07.md", "§六 误区五：盲目本地部署", "本地部署的数据可控，但安全与成本取决于运维能力"),
    L("sources/D8/d8-08.md", "§五 三年 TCO 对比", "合计 | 21.75 万元 | 34.96 万元 | 25.1 万元"),
], [], "选型建议、运维边界与三年 TCO 分属三篇；只看 TCO 会忽略运维能力，只看倾向会忽略成本。",
   "hard", None, "50 人团队：SaaS 21.75 万、私有化 34.96 万、混合 25.1 万；选型需结合数据敏感度与运维能力。")

add("D8-T7-absolute-01", "D8", "D8.1 新闻稿", "T7", [],
     [L("sources/D8/d8-04.md", "§二 地铁运营与接驳", "地铁 3 号线延伸段“智造园站”正式开通"),
      L("sources/D8/d8-04.md", "§三 公交专线与道路", "园区开通两条公交专线")],
     "语料只提地铁、公交、高速与港口，没有提铁路专用线或货运铁路；问“是否建有铁路专用线”无法回答。",
     "easy", "absolute", "已核对全 D8 无“铁路”。")
add("D8-T7-near-01", "D8", "D8.1 新闻稿", "T7", [],
     [L("sources/D8/d8-01.md", "§十一 发展目标", "2025 年入驻企业达到 50 家……2028 年入驻企业达到 100 家")],
     "语料只给阶段目标（50/70/100 家），没有给“入驻企业总数上限”；相关但具体事实不存在。",
     "hard", "near_miss", "阶段目标不等于容量上限；不要用 100 家当作上限。")
add("D8-T7-temporal-01", "D8", "D8.1 新闻稿", "T7", [],
     [L("sources/D8/d8-01.md", "§二 园区规划", "分三期建设"),
      L("sources/D8/d8-02.md", "§一 二期规划", "二期位于一期东侧，规划占地 800 亩")],
     "语料只提“分三期建设”并给出二期规划，没有发布三期规划的具体内容；问 2026 年三期规划属于未来版本。",
     "hard", "temporal", "“分三期”不等于已有三期规划；不要编造三期占地/投资。")

add("D8-T8-01", "D8", "D8.2 博客专栏", "T8", [
    L("sources/D8/d8-06.md", "§三 SaaS、私有化与混合", "数据敏感、文档量大、使用频繁的团队，优先考虑私有化或混合"),
    L("sources/D8/d8-07.md", "§六 误区五：盲目本地部署", "本地部署的数据可控，但安全与成本取决于运维能力"),
], [
    L("sources/D8/d8-06.md", "§六 结论", "私有化或混合部署更可持续"),
    L("sources/D8/d8-07.md", "§六 误区五：盲目本地部署", "本地部署一定更安全、更便宜"),
], "两篇都谈本地部署；一篇倾向私有化/混合，另一篇强调盲目本地的误区，结论有适用边界。",
   "hard", None, "正确：数据敏感且有技术人力时优先私有化/混合，但要评估运维与 TCO；不能把“本地优先”当无条件。")
add("D8-T9-01", "D8", "D8.2 博客专栏", "T9", [
    L("sources/D8/d8-10.md", "§一 修订说明", "首年成本从 18 万元降至 12 万元……上线周期从 6 周缩短至 3 周……召回率从 62% 提升至 78%"),
    L("sources/D8/d8-10.md", "§四 结论调整", "结论从“本地优先”调整为“混合部署更优”"),
], [
    L("sources/D8/d8-09.md", "§六 结论", "首年成本 18 万元、周期 6 周、召回率 62%……本地优先"),
], "2024 与 2025 复盘在成本、周期、召回、正确率、拒答、延迟与结论上成组冲突；旧版真实存在。",
   "hard", None, "正确取 2025 修订版：12 万/3 周/78%/84%/86%/2.1 秒/混合更优；干扰为 2024 版。")


# ------------------------------ 校验与输出 ------------------------------
def normalize(text):
    return re.sub(r"\s+", "", text)


def load_source(file):
    p = CORPUS / file
    if not p.exists():
        raise SystemExit(f"missing source file: {file}")
    return p


def ordered_parts(source, quote):
    """引文允许用“……”省略中间内容；各片段必须按顺序出现在源文件中。"""
    pos = 0
    parts = [normalize(p) for p in quote.split("……") if normalize(p)]
    if not parts:
        return False
    for part in parts:
        index = source.find(part, pos)
        if index < 0:
            return False
        pos = index + len(part)
    return True


def quote_in_md(file, quote):
    text = normalize(load_source(file).read_text(encoding="utf-8"))
    return ordered_parts(text, quote)


def flatten_json(node):
    if isinstance(node, dict):
        values = []
        for key, value in node.items():
            values.append(str(key))
            values.append(flatten_json(value))
        return "\n".join(values)
    if isinstance(node, list):
        return "\n".join(flatten_json(item) for item in node)
    return "" if node is None else str(node)


def quote_in_json(file, quote):
    data = json.loads(load_source(file).read_text(encoding="utf-8"))
    flat = normalize(flatten_json(data))
    return ordered_parts(flat, quote)


def check_locator(loc):
    file = loc["file"]
    if file.endswith(".json"):
        ok = quote_in_json(file, loc["quote"])
    else:
        ok = quote_in_md(file, loc["quote"])
    if not ok:
        raise SystemExit(f"quote not found in {file}: {loc['quote']}")


ids = set()
by_category = {}
by_domain_category = {}
t7_types = {}
for c in candidates:
    if c["id"] in ids:
        raise SystemExit(f"duplicate id: {c['id']}")
    ids.add(c["id"])
    if c["target_category"] == "T7":
        if c["correct_locator"]:
            raise SystemExit(f"{c['id']}: T7 must not have correct_locator")
        if c["negative_type"] not in {"absolute", "near_miss", "temporal"}:
            raise SystemExit(f"{c['id']}: invalid negative_type {c['negative_type']}")
        t7_types[(c["domain"], c["negative_type"])] = t7_types.get((c["domain"], c["negative_type"]), 0) + 1
    else:
        if c["negative_type"] is not None:
            raise SystemExit(f"{c['id']}: non-T7 must not set negative_type")
        if not c["correct_locator"]:
            raise SystemExit(f"{c['id']}: missing correct_locator")
    if c["target_category"] in {"T8", "T9"} and not c["distractor_locator"]:
        raise SystemExit(f"{c['id']}: missing distractor_locator")
    for loc in c["correct_locator"] + c["distractor_locator"]:
        check_locator(loc)
    by_category[c["target_category"]] = by_category.get(c["target_category"], 0) + 1
    key = (c["domain"], c["target_category"])
    by_domain_category[key] = by_domain_category.get(key, 0) + 1

allowed = {"absolute", "near_miss", "temporal"}
for (domain, _), _count in sorted(t7_types.items()):
    pass

OUT_JSONL.write_text(
    "\n".join(json.dumps(c, ensure_ascii=False) for c in candidates) + "\n",
    encoding="utf-8",
)

# 覆盖表
domains = [f"D{i}" for i in range(1, 9)]
headers = ["领域", "T3", "T7", "T8", "T9", "合计"]
lines = [
    "# near-miss 候选池覆盖表",
    "",
    "> 由 `tools/build_near_miss.py` 根据 `near-miss-candidates.jsonl` 生成；候选已逐条核对源文件引文。",
    "",
    "## 1. 领域 × 题型",
    "",
    "| " + " | ".join(headers) + " |",
    "|---|---|---|---|---|---|",
]
totals = {k: 0 for k in ["T3", "T7", "T8", "T9"]}
for d in domains:
    row = [d]
    total = 0
    for cat in ["T3", "T7", "T8", "T9"]:
        n = by_domain_category.get((d, cat), 0)
        totals[cat] += n
        total += n
        row.append(str(n))
    row.append(str(total))
    lines.append("| " + " | ".join(row) + " |")
lines.append(
    "| **合计** | " + " | ".join(str(totals[k]) for k in ["T3", "T7", "T8", "T9"]) + f" | **{sum(totals.values())}** |"
)
lines += [
    "",
    "## 2. 与配比表题位对账",
    "",
    "| 题型 | 配比表题位 | 候选数 | 差额 | 结论 |",
    "|---|---|---|---|---|",
    f"| T3 | 24 | {totals['T3']} | {totals['T3'] - 24:+d} | 富余候选，可按难度/领域择优消费 |",
    f"| T7 | 24 | {totals['T7']} | {totals['T7'] - 24:+d} | 正好覆盖 24 题位（每领域 3） |",
    f"| T8 | 13 | {totals['T8']} | {totals['T8'] - 13:+d} | 正好覆盖 13 题位（D2/D3 各 3、D6 2、其余 1） |",
    f"| T9 | 8 | {totals['T9']} | {totals['T9'] - 8:+d} | 正好覆盖 8 题位（每领域 1） |",
    "",
    "## 3. T7 负样本类型分布",
    "",
    "| 领域 | 绝对 | 近似 | 时效 | 小计 |",
    "|---|---|---|---|---|",
]
for d in domains:
    a = t7_types.get((d, "absolute"), 0)
    n = t7_types.get((d, "near_miss"), 0)
    t = t7_types.get((d, "temporal"), 0)
    lines.append(f"| {d} | {a} | {n} | {t} | {a + n + t} |")
lines += [
    "| **合计** | 8 | 8 | 8 | 24 |",
    "",
    "## 4. 难度分布",
    "",
    "| 难度 | 候选数 |",
    "|---|---|",
]
for level in ["easy", "medium", "hard"]:
    n = sum(1 for c in candidates if c["difficulty"] == level)
    lines.append(f"| {level} | {n} |")
lines += [
    "",
    "## 5. 备注",
    "",
    "- 本表只统计 T3/T7/T8/T9 难例候选；T1/T2/T4/T5/T6 由任务 4/5 另行造题。",
    "- D4 的三条 T7 已替换为真实缺口：原“方言/下载/2026 文献”三条在语料中可被明确回答，属于假负样本。",
    "- 每条候选的 `correct_locator` / `distractor_locator` 均通过源文件引文子串校验；JSON 表格按单元格文本匹配。",
]
OUT_COVERAGE.write_text("\n".join(lines) + "\n", encoding="utf-8")

print(f"candidates: {len(candidates)}")
print("by category:", by_category)
print("by domain x category:")
for d in domains:
    print(" ", d, {k: by_domain_category.get((d, k), 0) for k in ["T3", "T7", "T8", "T9"]})
print("wrote", OUT_JSONL.relative_to(ROOT))
print("wrote", OUT_COVERAGE.relative_to(ROOT))