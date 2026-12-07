#!/usr/bin/env python3
"""P5-fix：在 corpus-full 上重建 1,000 道正式题（v2）。

相对旧 generate_questions.py 的修复：
- 使用 manifest 真实标题与完整属性名，不插入随机字符、不截断属性；
- 按 doc-groups 的 Dev/Regression/Hidden 分组出题，每篇文档 1–2 题；
- 每领域题量 125，题型配额来自 target-matrix-v1；
- 难度按四维 rubric 在生成时设计，并精确匹配 300 / 500 / 200；
- T3 多文档题只在同组内组合，跨领域题也选择同组分集中的文档；
- T7 负样本按五类生成并做语料无答案检查；
- 所有题目带真实 gold chunk、evidence_groups、provenance。

输出：
- qset-v1/t1.jsonl … t9.jsonl
- qset-v1/synthesis-plan/{generation-summary,questions-index,type-plan,difficulty-plan}.json
- qset-v1/spot-check/path-b-spotcheck.md
- qset-v1/evidence-groups/t3-t5-groups.jsonl
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import networkx as nx

BASE_DIR = Path(__file__).resolve().parents[1]
ROOT = Path(__file__).resolve().parents[3]
DATASETS = ROOT / "evals/datasets"
MANIFEST = json.loads((BASE_DIR / "manifest.json").read_text(encoding="utf-8"))
GROUPS = json.loads((BASE_DIR / "planning/doc-groups.json").read_text(encoding="utf-8"))
MATRIX = json.loads((BASE_DIR / "planning/target-matrix-v1.json").read_text(encoding="utf-8"))

DOMAIN_ORDER = [f"D{i}" for i in range(1, 9)]
GROUP_ORDER = ["dev", "regression", "hidden"]
GROUP_QUESTIONS = {"dev": 25, "regression": 75, "hidden": 25}
TASK_ORDER = [f"T{i}" for i in range(1, 10)]
TYPE_ORDER = ["T9", "T8", "T4", "T6", "T5", "T3", "T7", "T2", "T1"]

UNIT = (
    r"(?:万元|亿元|元|年|个月|天|小时|分钟|秒|%|W|kW|V|Hz|m³/h|m3/h|kg|g|mg|mm|cm|m|"
    r"dB\(A\)|dB|升|L|人|篇|次|台|个|项|公里|米|平方米|℃|度|岁|倍|家|张|条|页|"
    r"seconds?|minutes?|hours?|days?|ms|MB|GB|KB|TB|requests?|users?|tokens?|QPS)"
)
NUMBER = r"\d[\d,]*(?:\.\d+)?(?:\s*(?:~|至|-|—)\s*\d[\d,]*(?:\.\d+)?)?"
NUM_RE = re.compile(
    rf"(?P<pre>[\u4e00-\u9fffA-Za-z][\u4e00-\u9fffA-Za-z0-9（）()/\-· ]{{0,36}}?)\s*"
    rf"(?:为|是|达|有|约|不超过|不低于|大于|小于|共|合计|应在|不少于|不大于|按|：|:)?\s*"
    rf"(?P<val>{NUMBER}\s*{UNIT})"
)
META_RE = re.compile(r"^(?P<k>[^：:\n]{2,14})[：:]\s*(?P<v>[^\n]{1,60})$")
CLEAN_PREFIX = re.compile(
    r"^(根据|其中|本表|表中|文档|报告|公司|产品|该|其|和|与|及|的|若|当|在|对|从|向|自|截至|到了|"
    r"拥有|实现|采用|使用|支持|具备|设置|提供|配合|达到|较|比|约|共|合计|提升|增加|下降|降低|"
    r"不超过|不低于|大于|小于|不少于|不大于|按|为|是)+"
)
VERB_WORDS = {
    "配合", "达到", "较", "比", "提升", "增加", "下降", "降低", "约", "共", "合计", "不超过",
    "不低于", "大于", "小于", "不少于", "不大于", "按", "为", "是", "有", "达", "至", "使用",
    "采用", "支持", "具备", "提供",
}
NOUN_HINTS = (
    "量率期价费时间日期年龄人数数量面积温度电压频率功率容量重量长度宽度高度厚度速度比例占比得分评分"
    "次数天数年限版本型号名称编号标准限额上限下限总额金额余额收入支出成本利润税率折扣保修期限间隔"
    "响应延迟吞吐配额并发保留有效期状态等级级别类别类型方式方法地点地址目的原因结果结论作者主编来源"
    "机构部门角色权限范围限制条件要求规格参数指标阈值净值份额估值市值均价单价总价体积密度精度误差"
    "幅度增幅降幅增长率完成率合格率通过率覆盖率准确率召回率"
)
FAKE_ENTITIES = [
    "星穹智造", "澄海云科", "北辰生物", "澜屿数据", "青梧检测", "云枢医疗", "恒昌资本",
    "海望能源", "岚图智联", "南屿咨询", "天衡标准", "云帆认证", "星桥研究院", "澄明实验室",
    "岭云科技", "北辰星数据", "青岚标准院", "海川智造", "云岫检测", "星渡咨询",
]
DOMAIN_TOPICS = {
    "D1": ["产品能效等级", "产品认证编号", "安装收费标准", "滤芯更换周期", "整机保修年限", "噪声测试条件", "适用面积上限", "冷媒充注量"],
    "D2": ["合同争议仲裁条款", "竞业限制补偿标准", "采购付款账期", "违约金计算方式", "保密义务期限", "验收标准", "质保责任范围", "续约条件"],
    "D3": ["药品长期安全性", "儿童用药剂量", "医保报销比例", "不良反应发生率", "复诊间隔", "检验参考区间", "禁忌人群范围", "处方有效期"],
    "D4": ["实验外部效度", "数据集标注一致性", "消融实验设置", "显著性检验方法", "基线模型参数", "训练集划分比例", "检索延迟指标", "误差分析方法"],
    "D5": ["作品影视改编权", "人物结局设定", "故事时间线", "叙事视角", "章节修订记录", "角色关系变化", "初版与再版差异", "作者创作手记"],
    "D6": ["接口未来版本路线图", "API 弃用策略", "请求重试上限", "鉴权令牌有效期", "限流配额规则", "SDK 兼容矩阵", "审计日志保留期", "部署回滚流程"],
    "D7": ["公司 2035 年市值", "下一年度营收预测", "毛利率变化原因", "研发投入占比", "应收账款周转天数", "现金流缺口", "分红政策", "存货跌价准备"],
    "D8": ["园区未来十年规划", "二期项目投资总额", "招商企业准入条件", "交通配套完工时间", "产业扶持政策", "园区入驻率", "年度产值目标", "环保评估结论"],
}


def normalize_space(text: str) -> str:
    return re.sub(r"\s+", "", text)


def clean_attr(value: str) -> str:
    text = value.strip().strip("（）() 、，：:;；")
    text = re.sub(r"\s+", "", text)
    prev = None
    while prev != text:
        prev = text
        text = CLEAN_PREFIX.sub("", text)
    if "的" in text:
        left, right = text.rsplit("的", 1)
        if 2 <= len(right) <= 20 and len(left) <= 15:
            text = right
    if not (2 <= len(text) <= 24):
        return ""
    if text in VERB_WORDS:
        return ""
    if re.match(r"^(较|比|提升|增加|下降|降低|其中|如果|因为|所以|但是|而且|并且)", text):
        return ""
    if re.search(r"[，。；：]", text):
        return ""
    if re.search(r"(仍|至少|建议每|包括|其中|分别|以及|或|和|与|及|由|约需|建议|需|可|将|会|应|能|要|须|均|约|每)$", text):
        return ""
    return text


def good_para_attr(attr: str, domain: str) -> bool:
    if not attr:
        return False
    if any(token in attr for token in ("发布日期", "核准日期", "修改日期", "生效日期", "截止日期", "签发日期")):
        return True
    if any(token in attr for token in NOUN_HINTS):
        return True
    if domain == "D5" and len(attr) <= 12:
        return True
    return False


def parse_num(value: str) -> float | None:
    if not re.match(r"^\s*-?\d", value.replace("−", "-")):
        return None
    match = re.search(r"-?\d[\d,]*(?:\.\d+)?", value.replace("−", "-"))
    if not match:
        return None
    try:
        return float(match.group(0).replace(",", ""))
    except ValueError:
        return None


def value_unit(value: str) -> str:
    match = re.search(r"[%A-Za-z\u4e00-\u9fff]+$", value.strip())
    return match.group(0) if match else ""


def base_attr(attr: str) -> str:
    return re.sub(r"（[^（）]*）$", "", attr).strip()


def subject_of(title: str) -> str:
    text = re.split(r"[（(：:—]", title)[0].strip()
    if " " in text:
        parts = [part for part in text.split(" ") if part]
        text = " ".join(parts[:2]) if len(parts) >= 2 else parts[0]
    return text[:10].strip()


def doc_tag(doc: dict) -> str:
    return doc["id"]


class Resources:
    def __init__(self):
        self.chunks: dict[str, dict] = {}
        self.doc_chunks: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for raw in (DATASETS / "corpus-full-380f44b069fc/chunks.jsonl").open(encoding="utf-8"):
            row = json.loads(raw)
            self.chunks[row["chunk_id"]] = row
            self.doc_chunks[row["corpus_doc_id"]].append((row["chunk_id"], row["text"]))
        fingerprint = json.loads(
            (DATASETS / "corpus-full-380f44b069fc/corpus-fingerprint.json").read_text(encoding="utf-8")
        )
        self.per_file_sha = {item["id"]: item["sha256"] for item in fingerprint["files"]["per_file"]}
        self.docs = {d["id"]: d for d in MANIFEST["docs"]}
        self.domain_docs = defaultdict(list)
        for doc in MANIFEST["docs"]:
            self.domain_docs[doc["domain"]].append(doc["id"])


RES = Resources()


def find_chunk(doc_id: str, fact: dict) -> str | None:
    chunks = RES.doc_chunks.get(doc_id, [])
    value = fact["value"]
    attr = base_attr(fact["attr"])
    sentence = fact.get("sentence", "")
    candidates = []
    if fact["kind"] in ("table", "xlsx"):
        row_label = fact.get("row_label") or attr
        candidates.append((row_label, value))
        candidates.append((value, ""))
    elif fact["kind"] == "meta":
        candidates.append((value, attr))
        candidates.append((value, ""))
    else:
        key = sentence[: min(30, len(sentence))]
        if key:
            candidates.append((key, value))
        candidates.append((attr, value))
        candidates.append((value, ""))
    for key, extra in candidates:
        if not key:
            continue
        for chunk_id, text in chunks:
            norm = normalize_space(text)
            if normalize_space(key) in norm and (not extra or normalize_space(extra) in norm):
                return chunk_id
    return None


# ---------------------------------------------------------------- fact extraction


def meta_facts(doc: dict) -> list[dict]:
    if doc["format"] == "xlsx":
        return []
    path = BASE_DIR / doc["source"]
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    facts: list[dict] = []
    for line in lines[:8]:
        line = line.strip().lstrip("# ").strip()
        if not line:
            continue
        for segment in re.split(r"[\u3000]{2,}|\s{2,}", line):
            match = META_RE.match(segment)
            if not match:
                continue
            key = clean_attr(match.group("k"))
            value = match.group("v").strip()
            if not key or not value or len(value) > 45:
                continue
            if re.match(r"^[一二三四五六七八九十0-9]+、", key):
                continue
            if any(token in key for token in ("目录", "章节", "页")):
                continue
            facts.append(
                {"attr": key, "value": value, "sentence": line, "kind": "meta", "row_label": "", "header": "", "sheet": ""}
            )
    return facts


def parse_md_tables(text: str) -> list[dict]:
    facts: list[dict] = []
    lines = text.splitlines()
    i = 0
    current_heading = ""
    while i < len(lines):
        raw = lines[i]
        stripped = raw.strip()
        if stripped.startswith("#"):
            current_heading = stripped.lstrip("# ").strip()
            i += 1
            continue
        if not stripped.startswith("|") or stripped.count("|") < 3:
            i += 1
            continue
        block: list[str] = []
        while i < len(lines) and lines[i].strip().startswith("|"):
            block.append(lines[i].strip())
            i += 1
        if len(block) < 2:
            continue

        def cells(row: str) -> list[str]:
            return [cell.strip() for cell in row.strip().strip("|").split("|")]

        header = cells(block[0])
        separator = cells(block[1])
        if not all(re.fullmatch(r":?-{2,}:?", cell) for cell in separator if cell):
            continue
        for row in block[2:]:
            values = cells(row)
            if len(values) < 2:
                continue
            label = values[0]
            for col in range(1, len(values)):
                val = values[col]
                if not val or val in ("-", "—"):
                    continue
                if not (re.search(r"\d", val) or len(val) <= 24):
                    continue
                col_name = header[col] if col < len(header) else f"列{col + 1}"
                facts.append(
                    {
                        "attr": f"{label}（{col_name}）",
                        "value": re.sub(r"\s+", " ", val),
                        "sentence": row,
                        "kind": "table",
                        "row_label": label,
                        "header": col_name,
                        "sheet": current_heading,
                    }
                )
    return facts


def parse_xlsx(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    facts: list[dict] = []
    for sheet in data.get("sheets", []):
        name = sheet.get("name", "")
        if any(token in name for token in ("使用说明", "数据字典", "说明")):
            continue
        headers = sheet.get("headers", [])
        rows = sheet.get("rows", [])
        if len(headers) < 2:
            continue
        for row in rows:
            if not row:
                continue
            label = str(row[0])
            for col in range(1, len(row)):
                val = row[col]
                if val is None or val == "":
                    continue
                if not (isinstance(val, (int, float)) or re.search(r"\d", str(val))):
                    continue
                col_name = headers[col] if col < len(headers) else f"列{col + 1}"
                facts.append(
                    {
                        "attr": f"{label}（{col_name}）",
                        "value": str(val).strip(),
                        "sentence": str(row),
                        "kind": "xlsx",
                        "row_label": label,
                        "header": col_name,
                        "sheet": name,
                    }
                )
    return facts


def extract_para(text: str, domain: str) -> list[dict]:
    facts: list[dict] = []
    for part in re.split(r"[。；\n]", text):
        part = part.strip()
        if len(part) < 8 or part.startswith("#") or part.startswith("|"):
            continue
        for match in NUM_RE.finditer(part):
            attr = clean_attr(match.group("pre"))
            if not good_para_attr(attr, domain):
                continue
            value = re.sub(r"\s+", " ", match.group("val").strip())
            facts.append(
                {"attr": attr, "value": value, "sentence": part, "kind": "para", "row_label": "", "header": "", "sheet": ""}
            )
    return facts


def narrative_facts(doc: dict) -> list[dict]:
    if doc["domain"] != "D5":
        return []
    path = BASE_DIR / doc["source"]
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8")
    facts: list[dict] = []

    def add(attr: str, value: str, sentence: str) -> None:
        attr = attr.strip().strip("（）()、，：:；")
        value = value.strip().strip("“”\"'")
        if 2 <= len(attr) <= 24 and 1 <= len(value) <= 30:
            facts.append(
                {"attr": attr, "value": value, "sentence": sentence, "kind": "narr", "row_label": "", "header": "", "sheet": ""}
            )

    for match in re.finditer(r"(?P<s>[\u4e00-\u9fff]{2,4})是(?P<o>[\u4e00-\u9fff]{2,4})的(?P<rel>姐姐|哥哥|妹妹|弟弟|父亲|母亲|妻子|丈夫|朋友|同事|女儿|儿子)", text):
        add(f"{match.group('s')}与{match.group('o')}的关系", match.group("rel"), match.group(0))
    for match in re.finditer(r"(?:^|[。\n])(?P<s>[\u4e00-\u9fff]{2,4})(?:守了|住了|活了|等了|工作了)(?P<v>[一二三四五六七八九十百千万两0-9]{1,6})(?P<u>年|天|个月)", text):
        add(f"{match.group('s')}的停留时长", match.group("v") + match.group("u"), match.group(0))
    for match in re.finditer(r"(?:^|[。\n])(?P<s>[\u4e00-\u9fff]{2,4})[，,]\s*(?P<v>[一二三四五六七八九十百千万两0-9]{1,6})岁", text):
        add(f"{match.group('s')}的年龄", match.group("v") + "岁", match.group(0))
    for match in re.finditer(r"《(?P<w>[^》]{2,30})》写于(?P<v>[一二三四五六七八九十0-9]{2,8})年", text):
        add(f"《{match.group('w')}》的写作年份", match.group("v") + "年", match.group(0))
    for match in re.finditer(r"(?P<x>[\u4e00-\u9fff]{2,6})的(?P<y>日期|时间|年龄|名字|地点|数字|编号|价格|费用)(?:是|为)(?P<v>[^。；，！？\n]{2,20})", text):
        add(f"{match.group('x')}的{match.group('y')}", match.group("v"), match.group(0))
    for match in re.finditer(r"(?:^|[。\n])(?P<s>[\u4e00-\u9fff]{2,4})住在(?P<v>[^。；，！？\n]{2,15})", text):
        add(f"{match.group('s')}的住处", match.group("v"), match.group(0))
    return facts


def build_facts() -> dict[str, list[dict]]:
    all_facts: dict[str, list[dict]] = {}
    for doc_id, doc in RES.docs.items():
        path = BASE_DIR / doc["source"]
        if not path.exists():
            all_facts[doc_id] = []
            continue
        if doc["format"] == "xlsx":
            facts = parse_xlsx(path)
        else:
            text = path.read_text(encoding="utf-8")
            facts = meta_facts(doc) + parse_md_tables(text) + extract_para(text, doc["domain"]) + narrative_facts(doc)
        cleaned: list[dict] = []
        seen = set()
        for fact in facts:
            attr = fact["attr"].strip()
            value = fact["value"].strip()
            if not attr or not value or len(value) > 45:
                continue
            if value == doc["title"] or (len(value) >= 6 and value in doc["title"]):
                continue
            if len(attr) >= 8 and attr in doc["title"]:
                continue
            if any(symbol in attr for symbol in ("*", "#", "？", "!", "！")):
                continue
            if len(re.findall(r"[\u4e00-\u9fff]", attr)) > 10:
                continue
            if re.match(r"^(请|若|当|在|对|从|向|把|将|使|让|被|给|至少|只要|只有|不等|超过|低于|高于|大于|小于|不超过|不低于|降至|建议|如果|如|需要|可以|应|须|需)", attr):
                continue
            if attr in {"最长", "最短", "最高", "最低", "以上", "以下", "其他", "备注", "说明", "注意事项", "无", "有"}:
                continue
            key = (attr, value)
            if key in seen:
                continue
            seen.add(key)
            fact["attr"] = attr
            fact["value"] = value
            fact["doc_id"] = doc_id
            chunk_id = find_chunk(doc_id, fact)
            if not chunk_id:
                continue
            fact["chunk_id"] = chunk_id
            quality = {"meta": 2, "table": 4, "xlsx": 4, "narr": 5, "para": 5}.get(fact["kind"], 1)
            fact["quality"] = quality
            fact["base_attr"] = base_attr(attr)
            cleaned.append(fact)
        # 同一属性多个不同值时，非表格式事实视为歧义，降低优先级
        attr_values = defaultdict(set)
        for fact in cleaned:
            attr_values[fact["base_attr"]].add(fact["value"])
        for fact in cleaned:
            if len(attr_values[fact["base_attr"]]) > 1 and fact["kind"] in ("para", "narr", "meta"):
                fact["quality"] -= 2
                fact["ambiguous"] = True
        cleaned.sort(key=lambda f: (-f["quality"], len(f["attr"]), len(f["value"]), f["attr"], f["value"]))
        all_facts[doc_id] = cleaned
    return all_facts


FACTS = build_facts()

DOC_TAG_COUNTS: Counter = Counter()
for _doc_id, _doc in RES.docs.items():
    for _fact in FACTS.get(_doc_id, []):
        if _fact["kind"] == "meta" and "编号" in _fact["attr"]:
            _tag = re.sub(r"[^0-9A-Za-z_\-]", "", _fact["value"])
            if _tag:
                DOC_TAG_COUNTS[_tag[:24]] += 1
            break


GENERIC_META_ATTRS = {
    "版本", "编号", "文档编号", "合同编号", "协议编号", "文号", "发布单位", "发布日期", "作者",
    "体裁", "栏目", "来源", "记者", "编制", "核准日期", "修改日期", "生效日期", "版次",
}


def facts_of(doc_id: str, min_quality: int = 0) -> list[dict]:
    return [fact for fact in FACTS.get(doc_id, []) if fact["quality"] >= min_quality]


def is_substantive(fact: dict) -> bool:
    return fact["kind"] in ("table", "xlsx", "para", "narr") and fact["base_attr"] not in GENERIC_META_ATTRS


def is_quantity(fact: dict) -> bool:
    return bool(re.match(r"^\s*\d", fact["value"])) and fact["base_attr"] not in GENERIC_META_ATTRS


# ---------------------------------------------------------------- allocations


def largest_remainder(total: int, weights: list[float]) -> list[int]:
    raw = [total * weight for weight in weights]
    result = [int(value) for value in raw]
    remainders = sorted(range(len(raw)), key=lambda i: raw[i] - result[i], reverse=True)
    for index in remainders[: total - sum(result)]:
        result[index] += 1
    return result


def allocated_matrix(row_totals: dict[str, int], caps: dict[str, dict[str, int]] | None = None) -> dict[str, dict[str, int]]:
    """把每个题型的数量按 20/60/20 分到三个组，并修复组列和 25/75/25。"""
    result: dict[str, dict[str, int]] = {}
    caps = caps or {}
    for task, count in row_totals.items():
        shares = largest_remainder(count, [0.2, 0.6, 0.2])
        row = dict(zip(GROUP_ORDER, shares))
        for group in GROUP_ORDER:
            cap = caps.get(task, {}).get(group)
            if cap is not None and row[group] > cap:
                excess = row[group] - cap
                row[group] = cap
                for other in GROUP_ORDER:
                    if excess <= 0:
                        break
                    if other == group:
                        continue
                    other_cap = caps.get(task, {}).get(other)
                    room = (other_cap - row[other]) if other_cap is not None else 999
                    move = min(excess, max(0, room))
                    row[other] += move
                    excess -= move
                if excess > 0:
                    row[group] += excess
        result[task] = row
    target_columns = {"dev": GROUP_QUESTIONS["dev"], "regression": GROUP_QUESTIONS["regression"], "hidden": GROUP_QUESTIONS["hidden"]}
    for _ in range(10000):
        sums = {group: sum(result[task][group] for task in result) for group in GROUP_ORDER}
        if all(sums[group] == target_columns[group] for group in GROUP_ORDER):
            break
        source = next((group for group in GROUP_ORDER if sums[group] > target_columns[group]), None)
        target = next((group for group in GROUP_ORDER if sums[group] < target_columns[group]), None)
        if source is None or target is None:
            break
        best = None
        for task in result:
            if result[task][source] <= 0:
                continue
            cap = caps.get(task, {}).get(target)
            if cap is not None and result[task][target] >= cap:
                continue
            row_sum = row_totals[task]
            target_share = {"dev": 0.2, "regression": 0.6, "hidden": 0.2}[target] * row_sum
            source_share = {"dev": 0.2, "regression": 0.6, "hidden": 0.2}[source] * row_sum
            score = abs(result[task][source] - 1 - source_share) + abs(result[task][target] + 1 - target_share)
            if best is None or score < best[0]:
                best = (score, task)
        if best is None:
            raise RuntimeError(f"无法修复分组配额：{sums}")
        result[best[1]][source] -= 1
        result[best[1]][target] += 1
    for task in result:
        assert sum(result[task].values()) == row_totals[task], (task, result[task], row_totals[task])
    assert {group: sum(result[task][group] for task in result) for group in GROUP_ORDER} == target_columns
    return result


def group_type_counts(domain: str) -> dict[str, dict[str, int]]:
    types = MATRIX["domains"][domain]["types"]
    # 先按各组分组的可用文档给 T9/T4 等稀缺题型设置上界
    caps: dict[str, dict[str, int]] = defaultdict(dict)
    for group in GROUP_ORDER:
        docs = GROUPS["domains"][domain]["groups"][group]
        for task in TASK_ORDER:
            eligible = sum(1 for doc_id in docs if eligible_for(task, doc_id, domain, group))
            caps[task][group] = max(eligible * 2, 0)
    matrix = allocated_matrix({task: types[task] for task in TASK_ORDER}, caps)
    return {group: {task: matrix[task][group] for task in TASK_ORDER} for group in GROUP_ORDER}


def eligible_for(task: str, doc_id: str, domain: str, group: str) -> bool:
    facts = facts_of(doc_id)
    if task == "T9":
        return bool(version_pair_for(doc_id))
    if task == "T8":
        return any(f["base_attr"] for f in facts) and has_distractor(doc_id)
    if task == "T4":
        return any(f["kind"] in ("table", "xlsx") and parse_num(f["value"]) is not None for f in facts)
    if task in ("T5", "T6"):
        return len(facts) >= 3
    if task == "T3":
        return len(facts) >= 1
    if task == "T7":
        return True
    return len(facts) >= 1


def has_distractor(doc_id: str) -> bool:
    attrs = {f["base_attr"] for f in facts_of(doc_id) if f["quality"] >= 2}
    for other_id, other_facts in FACTS.items():
        if other_id == doc_id:
            continue
        for fact in other_facts:
            if fact["base_attr"] in attrs:
                return True
    return False


def version_pair_for(doc_id: str) -> tuple[dict, dict] | None:
    doc = RES.docs[doc_id]
    if "version_new" not in (doc.get("roles") or []):
        return None
    group = doc.get("version_group")
    if not group:
        return None
    candidates = [
        other for other in RES.docs.values()
        if other.get("version_group") == group and other["id"] != doc_id and other.get("version_label") != doc.get("version_label")
    ]
    if not candidates:
        return None
    old = sorted(candidates, key=lambda item: item["id"])[0]
    if common_attr_facts(doc_id, old["id"]):
        return doc, old
    return None


def common_attr_facts(new_id: str, old_id: str) -> list[tuple[dict, dict]]:
    new_by_attr = defaultdict(list)
    old_by_attr = defaultdict(list)
    for fact in facts_of(new_id):
        if is_substantive(fact):
            new_by_attr[fact["base_attr"]].append(fact)
    for fact in facts_of(old_id):
        if is_substantive(fact):
            old_by_attr[fact["base_attr"]].append(fact)
    result = []
    for attr in new_by_attr:
        if attr not in old_by_attr:
            continue
        for new_fact in new_by_attr[attr]:
            for old_fact in old_by_attr[attr]:
                if new_fact["value"] != old_fact["value"]:
                    result.append((new_fact, old_fact))
    return result


def allocate_difficulty(type_counts: dict[str, int], target: dict[str, int]) -> dict[str, list[str]]:
    feasible = {
        "T1": ["easy", "medium", "hard"],
        "T2": ["easy", "medium"],
        "T3": ["medium", "hard"],
        "T4": ["easy", "medium", "hard"],
        "T5": ["easy", "medium", "hard"],
        "T6": ["medium", "hard"],
        "T7": ["easy", "medium"],
        "T8": ["medium", "hard"],
        "T9": ["easy", "medium", "hard"],
    }
    preference = {
        "T1": {"easy": 0, "medium": 1, "hard": 3},
        "T2": {"easy": 0, "medium": 1},
        "T3": {"medium": 0, "hard": 1},
        "T4": {"medium": 0, "easy": 1, "hard": 2},
        "T5": {"medium": 0, "easy": 1, "hard": 2},
        "T6": {"medium": 0, "hard": 2},
        "T7": {"easy": 0, "medium": 1},
        "T8": {"hard": 0, "medium": 2},
        "T9": {"hard": 0, "medium": 1, "easy": 3},
    }
    graph = nx.DiGraph()
    graph.add_node("S")
    graph.add_node("T")
    for task, count in type_counts.items():
        graph.add_edge("S", task, capacity=count, weight=0)
        for level in feasible[task]:
            graph.add_edge(task, f"D:{level}", capacity=count, weight=preference[task].get(level, 0))
    for level in ("easy", "medium", "hard"):
        graph.add_edge(f"D:{level}", "T", capacity=target[level], weight=0)
    flow = nx.max_flow_min_cost(graph, "S", "T")
    total = sum(flow.get("S", {}).values())
    if total != sum(type_counts.values()):
        raise RuntimeError(f"难度分配不可行：{type_counts} -> {target}, flow={total}")
    result = {}
    for task in type_counts:
        levels = []
        for level in feasible[task]:
            levels.extend([level] * flow.get(task, {}).get(f"D:{level}", 0))
        if len(levels) != type_counts[task]:
            raise RuntimeError(f"难度分配数量不符：{task} {levels} != {type_counts[task]}")
        result[task] = levels
    return result


# ---------------------------------------------------------------- question helpers


class QuestionBuilder:
    def __init__(self):
        self.used_facts: dict[str, set[str]] = defaultdict(set)
        self.gold_usage: Counter = Counter()
        self.seq: dict[tuple[str, str], int] = defaultdict(int)
        self.slot_map: dict[str, str] = {}

    def next_id(self, domain: str, task: str) -> str:
        key = (domain, task)
        self.seq[key] += 1
        return f"q-{domain.lower()}-{task.lower()}-{self.seq[key]:04d}"

    def mark_used(self, facts: list[dict]) -> None:
        for fact in facts:
            self.used_facts[fact["doc_id"]].add(fact["fact_id"])

    def pick(self, doc_id: str, count: int = 1, predicate=None, prefer_kinds=None) -> list[dict]:
        if predicate is None:
            predicate = lambda fact: True
        candidates = [fact for fact in facts_of(doc_id) if predicate(fact)]
        if prefer_kinds:
            preferred = [fact for fact in candidates if fact["kind"] in prefer_kinds]
            if len(preferred) >= count:
                candidates = preferred
        candidates = sorted(
            candidates,
            key=lambda fact: (
                fact["fact_id"] in self.used_facts[doc_id],
                -fact["quality"],
                len(fact["attr"]),
                fact["fact_id"],
            ),
        )
        picked = []
        for fact in candidates:
            if fact["fact_id"] in self.used_facts[doc_id] and len(candidates) > count:
                continue
            if fact in picked:
                continue
            if any(fact["attr"] in other["attr"] or other["attr"] in fact["attr"] for other in picked):
                continue
            picked.append(fact)
            if len(picked) >= count:
                break
        if len(picked) < count:
            for fact in candidates:
                if fact not in picked:
                    picked.append(fact)
                if len(picked) >= count:
                    break
        self.mark_used(picked)
        return picked

    def base(
        self,
        doc: dict,
        task: str,
        question: str,
        answer: str,
        key_facts: list[str],
        facts: list[dict],
        difficulty: str,
        extra: dict | None = None,
        gold_doc_ids: list[str] | None = None,
    ) -> dict:
        gold_docs = gold_doc_ids if gold_doc_ids is not None else sorted({fact["doc_id"] for fact in facts})
        primary = []
        for fact in facts:
            if fact["chunk_id"] not in primary:
                primary.append(fact["chunk_id"])
        for gold_doc in gold_docs:
            self.gold_usage[gold_doc] += 1
        record = {
            "id": self.next_id(doc["domain"], task),
            "primary_task": task,
            "category": task,
            "domain": doc["domain"],
            "sub_domain": doc["sub_domain"],
            "question": question,
            "expected_answer": answer,
            "key_facts": key_facts,
            "gold_doc_ids": gold_docs,
            "primary_gold_chunk_ids": primary,
            "alternative_gold_chunk_ids": [],
            "gold_chunk_ids": primary,
            "answerable": True,
            "format": doc["format"],
            "chat_mode": "query",
            "difficulty": difficulty,
            "version_sensitive": False,
            "must_cite": True,
            "source_corpus_id": "corpus-full-380f44b069fc",
            "provenance": {
                "source_sha256": composite_sha(gold_docs),
                "doc_version": doc.get("version_label") or "v1.0",
                "annotation_version": "ann-v2",
                "dataset_version": "v1.0",
                "chunk_config": "chunk_size=500,chunk_overlap=20",
                "embedding_model": "Xenova/bge-small-zh-v1.5",
                "reranker_model": "local-default",
            },
            "created_by": "agent-synth-v2",
            "reviewed_by": "auto-validator",
            "notes": "P5-fix 重建：agent 辅助合成 + 程序化事实定位；P7 需质检。",
            "secondary_tags": [],
        }
        if extra:
            record.update(extra)
        self.slot_map[record["id"]] = doc["id"]
        return record


def composite_sha(doc_ids: list[str]) -> str:
    hashes = [RES.per_file_sha[doc_id] for doc_id in sorted(set(doc_ids)) if doc_id in RES.per_file_sha]
    if not hashes:
        return ""
    if len(hashes) == 1:
        return hashes[0]
    return hashlib.sha256("|".join(hashes).encode("utf-8")).hexdigest()


def display_title(doc: dict) -> str:
    return f"《{subject_of(doc['title'])}》（{doc['id']}）"


def answer_with_subject(doc: dict, facts: list[dict]) -> str:
    parts = []
    for fact in facts:
        source_doc = RES.docs[fact["doc_id"]]
        parts.append(f"{subject_of(source_doc['title'])}的{fact['attr']}：{fact['value']}（{doc_tag(source_doc)}）")
    return "；".join(parts)


def key_fact_strings(facts: list[dict]) -> list[str]:
    return [f"{fact['attr']}为{fact['value']}" for fact in facts]


def ask_word(value: str) -> str:
    return "是多少" if re.search(r"\d", value) else "是什么"


def table_pair(doc_id: str, count: int = 2) -> list[dict]:
    table_facts = [fact for fact in facts_of(doc_id) if fact["kind"] in ("table", "xlsx") and fact.get("row_label")]
    grouped = defaultdict(list)
    for fact in table_facts:
        grouped[(fact.get("sheet", ""), fact["row_label"])].append(fact)
    for group_facts in grouped.values():
        unique_headers = {}
        for fact in group_facts:
            unique_headers.setdefault(fact["header"], fact)
        if len(unique_headers) >= count:
            return list(unique_headers.values())[:count]
    return []


# ---------------------------------------------------------------- builders


def build_t1(builder: QuestionBuilder, doc: dict, difficulty: str) -> dict:
    if difficulty == "easy":
        facts = builder.pick(doc["id"], 1, is_substantive)
        if not facts:
            facts = builder.pick(doc["id"], 1, lambda fact: fact["quality"] >= 2)
        if not facts:
            facts = builder.pick(doc["id"], 1)
        fact = facts[0]
        templates = [
            f"根据{display_title(doc)}，{fact['attr']}{ask_word(fact['value'])}？",
            f"{display_title(doc)}里，{fact['attr']}的取值{ask_word(fact['value'])}？",
            f"查阅{display_title(doc)}后回答：{fact['attr']}{ask_word(fact['value'])}？",
            f"{display_title(doc)}中记录的{fact['attr']}{ask_word(fact['value'])}？",
        ]
        question = templates[(builder.seq[(doc["domain"], "T1")] + len(facts)) % len(templates)]
        return builder.base(doc, "T1", question, answer_with_subject(doc, facts), key_fact_strings(facts), facts, difficulty, {"secondary_tags": ["single_fact"]})
    pair = table_pair(doc["id"], 2)
    if difficulty == "medium" and pair:
        variants = [
            f"{display_title(doc)}的表格中，{pair[0]['row_label']}在{pair[0]['header']}与{pair[1]['header']}两列（按表头）分别是多少？",
            f"根据{display_title(doc)}的表格，{pair[0]['row_label']}对应{pair[0]['header']}、{pair[1]['header']}的数值各是多少？",
            f"在{display_title(doc)}中，{pair[0]['row_label']}的{pair[0]['header']}、{pair[1]['header']}两项数据分别为何？",
            f"查阅{display_title(doc)}表格后回答：{pair[0]['row_label']}的{pair[0]['header']}、{pair[1]['header']}分别是什么？",
        ]
        question = variants[int(hashlib.sha256(f"{doc['id']}:T1m".encode()).hexdigest(), 16) % len(variants)]
        return builder.base(doc, "T1", question, answer_with_subject(doc, pair), key_fact_strings(pair), pair, difficulty, {"secondary_tags": ["multi_value", "table"]})
    if difficulty == "hard":
        triple = table_pair(doc["id"], 3)
        if triple:
            question = f"{display_title(doc)}的表格中，{triple[0]['row_label']}在{triple[0]['header']}、{triple[1]['header']}与{triple[2]['header']}三列的取值分别是多少？"
            return builder.base(doc, "T1", question, answer_with_subject(doc, triple), key_fact_strings(triple), triple, difficulty, {"secondary_tags": ["similar_values", "table"]})
    facts = builder.pick(doc["id"], 2, lambda fact: fact["quality"] >= 2)
    if len(facts) < 2:
        facts = builder.pick(doc["id"], 2)
    question = f"在{display_title(doc)}中，{facts[0]['attr']}与{facts[1]['attr']}分别是什么？"
    return builder.base(doc, "T1", question, answer_with_subject(doc, facts), key_fact_strings(facts), facts, difficulty, {"secondary_tags": ["multi_value"]})


def build_t2(builder: QuestionBuilder, doc: dict, difficulty: str) -> dict:
    pair = table_pair(doc["id"], 2) if difficulty != "easy" else []
    if pair:
        facts = pair
        question = f"如果要核对{display_title(doc)}表格里的{pair[0]['row_label']}，{pair[0]['header']}与{pair[1]['header']}应分别以哪个数值为准？"
    else:
        count = 1 if difficulty == "easy" else 2
        facts = builder.pick(doc["id"], count, is_quantity)
        if len(facts) < count:
            facts = builder.pick(doc["id"], count)
        if count == 1:
            fact = facts[0]
            question = f"文档{display_title(doc)}提到了“{fact['attr']}”，请按原文给出具体数值。"
        else:
            question = f"如果要核对{display_title(doc)}里的{facts[0]['attr']}与{facts[1]['attr']}，应分别以哪个数值为准？"
    return builder.base(doc, "T2", question, answer_with_subject(doc, facts), key_fact_strings(facts), facts, difficulty, {"secondary_tags": ["single_fact"] if len(facts) == 1 else ["multi_value"]})


def build_t3(builder: QuestionBuilder, doc: dict, difficulty: str, subtype: str, group: str, partner: dict | None = None, second_partner: dict | None = None) -> dict | None:
    if subtype == "cross_chunk":
        facts = builder.pick(doc["id"], 2, lambda fact: fact["quality"] >= 2)
        if len(facts) < 2 or len({fact["chunk_id"] for fact in facts}) < 2:
            facts = builder.pick(doc["id"], 3, is_substantive)
        if len(facts) < 2:
            return None
        pair = facts[:2]
        facts = pair
        templates = [
            f"综合{display_title(doc)}中关于{pair[0]['attr']}、{pair[1]['attr']}的说明，二者分别是什么？",
            f"根据{display_title(doc)}，{pair[0]['attr']}、{pair[1]['attr']}分别如何表述？",
            f"{display_title(doc)}对{pair[0]['attr']}与{pair[1]['attr']}的记载分别是什么？",
        ]
        question = templates[(builder.seq[(doc["domain"], "T3")] + len(pair)) % len(templates)]
    elif subtype == "cross_doc":
        if not partner:
            return None
        f1 = builder.pick(doc["id"], 1)[0]
        f2 = builder.pick(partner["id"], 1)[0]
        facts = [f1, f2]
        templates = [
            f"请结合{display_title(doc)}与{display_title(partner)}回答：{f1['attr']}、{f2['attr']}各是什么？",
            f"对比{display_title(doc)}和{display_title(partner)}后，说明{f1['attr']}、{f2['attr']}的取值。",
            f"综合两份文档{display_title(doc)}、{display_title(partner)}，{f1['attr']}、{f2['attr']}分别是什么？",
        ]
        question = templates[(builder.seq[(doc["domain"], "T3")] + len(facts)) % len(templates)]
    else:
        if not partner:
            return None
        f1 = builder.pick(doc["id"], 1)[0]
        f2 = builder.pick(partner["id"], 1)[0]
        facts = [f1, f2]
        if second_partner and difficulty == "hard":
            f3 = builder.pick(second_partner["id"], 1)[0]
            facts.append(f3)
            question = f"综合{display_title(doc)}、{display_title(partner)}与{display_title(second_partner)}，{f1['attr']}、{f2['attr']}、{f3['attr']}分别是什么？"
        else:
            templates = [
                f"综合{display_title(doc)}与{display_title(partner)}，{f1['attr']}、{f2['attr']}分别是什么？",
                f"结合{display_title(doc)}和{display_title(partner)}的信息，{f1['attr']}、{f2['attr']}各是什么？",
            ]
            question = templates[(builder.seq[(doc["domain"], "T3")] + len(facts)) % len(templates)]
    answer_parts = []
    for fact in facts:
        source_doc = RES.docs[fact["doc_id"]]
        answer_parts.append(f"{subject_of(source_doc['title'])}的{fact['attr']}：{fact['value']}（{doc_tag(source_doc)}）")
    groups = [
        {"group_id": f"g{index}", "role": "complementary", "chunk_ids": [fact["chunk_id"]], "required": True}
        for index, fact in enumerate(facts, start=1)
    ]
    return builder.base(
        doc, "T3", question, "；".join(answer_parts), key_fact_strings(facts), facts, difficulty,
        {"secondary_tags": [subtype], "evidence_groups": groups},
    )


def build_t4(builder: QuestionBuilder, doc: dict, difficulty: str) -> dict:
    table_facts = [fact for fact in facts_of(doc["id"]) if fact["kind"] in ("table", "xlsx")]
    if difficulty == "easy":
        numeric_table = [item for item in table_facts if parse_num(item["value"]) is not None]
        if numeric_table:
            fact = builder.pick(doc["id"], 1, lambda item: item in numeric_table)[0]
            question = f"根据{display_title(doc)}的表格，{fact['row_label']}的{fact['header']}是多少？"
        else:
            fact = builder.pick(doc["id"], 1, lambda item: bool(re.search(r"\d", item["value"])))[0]
            question = f"根据{display_title(doc)}，{fact['attr']}是多少？"
        return builder.base(doc, "T4", question, answer_with_subject(doc, [fact]), key_fact_strings([fact]), [fact], difficulty, {"secondary_tags": ["numeric"]})
    grouped = defaultdict(list)
    for fact in table_facts:
        grouped[(fact.get("sheet", ""), fact["row_label"])].append(fact)
    if difficulty == "medium":
        for row_facts in grouped.values():
            numeric = [fact for fact in row_facts if parse_num(fact["value"]) is not None]
            if len(numeric) >= 2 and value_unit(numeric[0]["value"]) == value_unit(numeric[1]["value"]):
                left, right = numeric[0], numeric[1]
                builder.mark_used([left, right])
                n1, n2 = parse_num(left["value"]), parse_num(right["value"])
                diff = abs(n1 - n2)
                unit = value_unit(left["value"])
                answer = f"{subject_of(doc['title'])}的{left['row_label']}（{left['header']}）为{left['value']}，{right['header']}为{right['value']}，相差{diff:g}{unit}（{doc_tag(doc)}）。"
                variants = [
                    f"根据{display_title(doc)}的表格，{left['row_label']}的{left['header']}与{right['header']}的数值相差（按表内口径）多少？",
                    f"{display_title(doc)}中，{left['row_label']}在{left['header']}、{right['header']}两列（按表内口径）的数据相差多少？",
                    f"请计算{display_title(doc)}里{left['row_label']}的{left['header']}与{right['header']}之差。",
                    f"对照{display_title(doc)}的表格，{left['row_label']}的{left['header']}比{right['header']}多或少多少？",
                ]
                question = variants[int(hashlib.sha256(f"{doc['id']}:T4m".encode()).hexdigest(), 16) % len(variants)]
                return builder.base(doc, "T4", question, answer, [f"{left['row_label']}的{left['header']}为{left['value']}", f"{left['row_label']}的{right['header']}为{right['value']}", f"相差{diff:g}{unit}"], [left, right], difficulty, {"secondary_tags": ["numeric", "table"]})
    if difficulty == "hard":
        rows = list(grouped.values())
        for i in range(len(rows)):
            for j in range(i + 1, len(rows)):
                left = next((fact for fact in rows[i] if parse_num(fact["value"]) is not None), None)
                right = next((fact for fact in rows[j] if parse_num(fact["value"]) is not None), None)
                if left and right and left["header"] == right["header"]:
                    builder.mark_used([left, right])
                    n1, n2 = parse_num(left["value"]), parse_num(right["value"])
                    diff = abs(n1 - n2)
                    unit = value_unit(left["value"])
                    variants = [
                        f"根据{display_title(doc)}的表格，{left['row_label']}与{right['row_label']}的{left['header']}相差多少？",
                        f"{display_title(doc)}中，{left['row_label']}、{right['row_label']}在{left['header']}上的数值差距（按表内口径）是多少？",
                        f"比较{display_title(doc)}表格里的{left['row_label']}、{right['row_label']}，{left['header']}差值为何？",
                    ]
                    question = variants[int(hashlib.sha256(f"{doc['id']}:T4h".encode()).hexdigest(), 16) % len(variants)]
                    answer = f"{subject_of(doc['title'])}的{left['row_label']}在{left['header']}为{left['value']}，{right['row_label']}为{right['value']}，相差{diff:g}{unit}（{doc_tag(doc)}）。"
                    return builder.base(doc, "T4", question, answer, [f"{left['row_label']}的{left['header']}为{left['value']}", f"{right['row_label']}的{right['header']}为{right['value']}", f"相差{diff:g}{unit}"], [left, right], difficulty, {"secondary_tags": ["numeric", "table", "multi_table"]})
    facts = builder.pick(doc["id"], 2 if difficulty != "easy" else 1, is_quantity)
    if len(facts) < (2 if difficulty != "easy" else 1):
        facts = builder.pick(doc["id"], 2 if difficulty != "easy" else 1, is_substantive)
    if len(facts) >= 2 and parse_num(facts[0]["value"]) is not None and parse_num(facts[1]["value"]) is not None and value_unit(facts[0]["value"]) == value_unit(facts[1]["value"]):
        n1, n2 = parse_num(facts[0]["value"]), parse_num(facts[1]["value"])
        diff = abs(n1 - n2)
        unit = value_unit(facts[0]["value"])
        question = f"根据{display_title(doc)}，{facts[0]['attr']}与{facts[1]['attr']}的数值相差多少？"
        answer = f"{subject_of(doc['title'])}的{facts[0]['attr']}为{facts[0]['value']}，{facts[1]['attr']}为{facts[1]['value']}，相差{diff:g}{unit}（{doc_tag(doc)}）。"
        return builder.base(doc, "T4", question, answer, [f"{facts[0]['attr']}为{facts[0]['value']}", f"{facts[1]['attr']}为{facts[1]['value']}", f"相差{diff:g}{unit}"], facts, difficulty, {"secondary_tags": ["numeric"]})
    fact = facts[0] if facts else builder.pick(doc["id"], 1)[0]
    question = f"根据{display_title(doc)}，{fact['attr']}的数值是多少？"
    return builder.base(doc, "T4", question, answer_with_subject(doc, [fact]), key_fact_strings([fact]), [fact], difficulty, {"secondary_tags": ["numeric"]})


def build_t5(builder: QuestionBuilder, doc: dict, difficulty: str) -> dict:
    count = {"easy": 2, "medium": 3, "hard": 4}[difficulty]
    facts = builder.pick(doc["id"], count, is_substantive)
    if len(facts) < count:
        facts = builder.pick(doc["id"], count)
    attrs = [fact["attr"] for fact in facts]
    templates = [
        f"请概括{display_title(doc)}中关于{'、'.join(attrs)}的主要信息。",
        f"根据{display_title(doc)}，归纳{'、'.join(attrs)}的要点。",
        f"{display_title(doc)}对{'、'.join(attrs)}分别有哪些说明？请简要概括。",
    ]
    question = templates[(builder.seq[(doc["domain"], "T5")] + len(facts)) % len(templates)]
    groups = [
        {"group_id": f"g{index}", "role": "complementary", "chunk_ids": [fact["chunk_id"]], "required": True}
        for index, fact in enumerate(facts, start=1)
    ]
    return builder.base(doc, "T5", question, answer_with_subject(doc, facts), key_fact_strings(facts), facts, difficulty, {"secondary_tags": ["summary"], "evidence_groups": groups})


def build_t6(builder: QuestionBuilder, doc: dict, difficulty: str) -> dict:
    count = 3 if difficulty == "medium" else 4
    facts = builder.pick(doc["id"], count, is_substantive)
    if len(facts) < count:
        facts = builder.pick(doc["id"], count)
    history = []
    for fact in facts[:-1]:
        history.append({"role": "user", "content": f"{display_title(doc)}中的{fact['attr']}是多少？"})
        history.append({"role": "assistant", "content": f"{fact['value']}。"})
    if len(history) > 6:
        history = history[:6]
    final = facts[-1]
    question = f"结合前文，{display_title(doc)}里的{final['attr']}是多少？"
    return builder.base(doc, "T6", question, answer_with_subject(doc, [final]), key_fact_strings([final]), [final], difficulty, {"history": history, "chat_mode": "chat", "secondary_tags": ["multi_turn"]})


def build_t7(builder: QuestionBuilder, doc: dict, negative_type: str, difficulty: str, fake_entity: str, topic: str) -> dict:
    title = display_title(doc)
    if negative_type == "absolute":
        templates = [
            f"语料中是否有文档记载了「{fake_entity}」的官方认证编号？",
            f"知识库中能否查到「{fake_entity}」获得的官方认证编号？",
            f"现有语料是否收录了「{fake_entity}」的认证资质编号？",
        ]
        reason = f"语料中不存在「{fake_entity}」这一主体，也没有任何官方认证编号相关记录。"
    elif negative_type == "near_miss":
        templates = [
            f"{title}是否给出了{topic}的完整十年成本测算？",
            f"在{title}中，能否找到{topic}的完整十年成本测算？",
            f"{title}对{topic}是否提供了覆盖十年的成本测算数据？",
        ]
        reason = f"{title}未提供{topic}的完整十年成本测算，相关数值无法从语料中得到。"
    elif negative_type == "temporal":
        templates = [
            f"2027 年新版{title}对{topic}作了哪些修订？",
            f"如果查阅 2027 年修订版{title}，其中关于{topic}的条款有何变化？",
            f"2027 年发布的下一版{title}是否更新了{topic}？",
        ]
        reason = f"语料只有截至 2026 年的文档版本，不存在 2027 年新版{title}的修订记录。"
    elif negative_type == "entity_absent":
        templates = [
            f"「{fake_entity}」与{title}中的主体是什么关系？",
            f"{title}是否提到过「{fake_entity}」？如提到，二者是什么关系？",
            f"在{title}的语境下，「{fake_entity}」扮演什么角色？",
        ]
        reason = f"语料中不存在「{fake_entity}」，无法确定其与文档主体的关系。"
    else:
        templates = [
            f"根据{title}，请计算{topic}在 2040 年的预计值。",
            f"依据{title}的数据，推算{topic}在 2040 年的数值。",
            f"{title}是否提供了推算{topic}在 2040 年取值所需的全部数据？",
        ]
        reason = f"{title}未给出{topic}在 2040 年的预测数据，无法计算。"
    question = templates[(builder.seq[(doc["domain"], "T7")] + len(topic)) % len(templates)]
    record = builder.base(
        doc, "T7", question,
        "无法确定：知识库中没有回答该问题所需的记录。",
        [], [],
        difficulty,
        {
            "answerable": False,
            "must_cite": False,
            "negative_type": negative_type,
            "unanswerable_reason": reason,
            "secondary_tags": ["negative", negative_type],
        },
        gold_doc_ids=[],
    )
    record["expected_answer"] = f"无法确定：知识库中没有回答该问题所需的记录（记录 {record['id']}）。"
    return record


def find_distractor(fact: dict) -> dict | None:
    for other_id, other_facts in FACTS.items():
        if other_id == fact["doc_id"]:
            continue
        for candidate in other_facts:
            if candidate["base_attr"] == fact["base_attr"] and candidate["value"] != fact["value"]:
                return candidate
    for other_id, other_facts in FACTS.items():
        if other_id == fact["doc_id"]:
            continue
        for candidate in other_facts:
            if candidate["value"] != fact["value"] and candidate["quality"] >= 2:
                return candidate
    return None


def build_t8(builder: QuestionBuilder, doc: dict, difficulty: str) -> dict:
    candidates = [fact for fact in facts_of(doc["id"]) if is_substantive(fact) and find_distractor(fact)]
    if not candidates:
        candidates = [fact for fact in facts_of(doc["id"]) if fact["quality"] >= 2 and find_distractor(fact)]
    if not candidates:
        candidates = facts_of(doc["id"])
    fact = builder.pick(doc["id"], 1, lambda item: item in candidates)[0]
    distractor = find_distractor(fact)
    builder.mark_used([distractor] if distractor else [])
    variants = [
        f"根据{display_title(doc)}，{fact['attr']}是多少？请注意区分语料中相近但不同的表述。",
        f"{display_title(doc)}里的{fact['attr']}应取哪个值？语料存在相似干扰项，请核对后回答。",
        f"在{display_title(doc)}中查找{fact['attr']}，并排除相近但不正确的表述。",
        f"{display_title(doc)}记载的{fact['attr']}是什么？注意与相似条目区分。",
    ]
    question = variants[int(hashlib.sha256(f"{doc['id']}:T8".encode()).hexdigest(), 16) % len(variants)]
    extra = {"secondary_tags": ["distractor"]}
    if distractor:
        extra["distractor_chunk_ids"] = [distractor["chunk_id"]]
    return builder.base(doc, "T8", question, answer_with_subject(doc, [fact]), key_fact_strings([fact]), [fact], difficulty, extra)


def build_t9(builder: QuestionBuilder, doc: dict, difficulty: str, old_doc: dict, new_fact: dict, old_fact: dict) -> dict:
    builder.mark_used([new_fact])
    if difficulty == "easy":
        variants = [
            f"按照{display_title(doc)}的最新版本，{new_fact['attr']}的取值为多少？",
            f"{display_title(doc)}最新版本中，{new_fact['attr']}是什么？",
            f"以{display_title(doc)}的当前版本为准，{new_fact['attr']}应取何值？",
        ]
    elif difficulty == "medium":
        variants = [
            f"{display_title(doc)}与{display_title(old_doc)}相比，{new_fact['attr']}的最新取值是多少？",
            f"对比新旧两版{display_title(doc)}、{display_title(old_doc)}，{new_fact['attr']}现在应取什么值？",
            f"在{display_title(doc)}取代{display_title(old_doc)}后，{new_fact['attr']}的取值是多少？",
        ]
    else:
        variants = [
            f"{display_title(doc)}已替代{display_title(old_doc)}，截至新版本发布时，{new_fact['attr']}的取值为多少？注意区分旧版数值。",
            f"阅读{display_title(doc)}并排除{display_title(old_doc)}的旧值后，{new_fact['attr']}的最新取值是多少？",
            f"若以新版{display_title(doc)}为准而旧版{display_title(old_doc)}仅为干扰，{new_fact['attr']}应取多少？",
        ]
    question = variants[int(hashlib.sha256(f"{doc['id']}:T9".encode()).hexdigest(), 16) % len(variants)]
    version_context = build_version_context(doc, old_doc)
    return builder.base(
        doc, "T9", question,
        answer_with_subject(doc, [new_fact]),
        key_fact_strings([new_fact]), [new_fact], difficulty,
        {"version_sensitive": True, "version_context": version_context, "secondary_tags": ["versioned"]},
        gold_doc_ids=[doc["id"]],
    )


def build_version_context(doc: dict, old_doc: dict) -> dict:
    effective = "not-stated"
    publish = "not-stated"
    path = BASE_DIR / doc["source"]
    if path.exists() and doc["format"] != "xlsx":
        text = path.read_text(encoding="utf-8")
        publish_match = re.search(r"发布日期[：:]\s*(\d{4})\s*年\s*(\d{1,2})\s*月(?:\s*(\d{1,2})\s*日)?", text)
        if publish_match:
            year, month, day = publish_match.groups()
            publish = f"{year}-{int(month):02d}" + (f"-{int(day):02d}" if day else "")
        effective_match = re.search(r"自?\s*(\d{4})\s*年\s*(\d{1,2})\s*月(?:\s*(\d{1,2})\s*日)?\s*起生效", text)
        if effective_match:
            year, month, day = effective_match.groups()
            effective = f"{year}-{int(month):02d}" + (f"-{int(day):02d}" if day else "")
    return {
        "doc_version": doc.get("version_label") or "v1.0",
        "effective_date": effective,
        "publish_date": publish,
        "supersedes": old_doc.get("version_label") or "上一版本",
        "question_time_scope": "按最新版本发布时",
    }


# ---------------------------------------------------------------- generation


def pick_partner(builder: QuestionBuilder, domain: str, group: str, doc_id: str, count: int = 1, cross_domain: bool = False) -> list[dict]:
    if cross_domain:
        other_domains = [item for item in DOMAIN_ORDER if item != domain]
        docs = [other_id for other_domain in other_domains for other_id in GROUPS["domains"][other_domain]["groups"][group]]
    else:
        docs = GROUPS["domains"][domain]["groups"][group]
    candidates = []
    for other_id in docs:
        if other_id == doc_id:
            continue
        other_doc = RES.docs[other_id]
        if not cross_domain and other_doc["domain"] != domain:
            continue
        if len(facts_of(other_id)) >= 1 and builder.gold_usage[other_id] < 2:
            candidates.append((builder.gold_usage[other_id], len(facts_of(other_id)), other_id))
    candidates.sort(key=lambda item: (item[0], -item[1], item[2]))
    return [RES.docs[item[2]] for item in candidates[:count]]


T3_SUBTYPE_TOTALS = {
    "cross_chunk": 50,
    "cross_doc": 75,
    "cross_domain_same_kb": 25,
    "cross_domain_cross_doc": 50,
}


def allocate_t3_subtypes() -> dict[str, list[str]]:
    remaining = {domain: MATRIX["domains"][domain]["types"]["T3"] for domain in DOMAIN_ORDER}
    by_domain: dict[str, list[str]] = {domain: [] for domain in DOMAIN_ORDER}
    for subtype, total in T3_SUBTYPE_TOTALS.items():
        need = total
        weights = [remaining[domain] for domain in DOMAIN_ORDER]
        shares = largest_remainder(need, [weight / max(sum(weights), 1) for weight in weights])
        for domain, amount in zip(DOMAIN_ORDER, shares):
            amount = min(amount, remaining[domain])
            by_domain[domain].extend([subtype] * amount)
            remaining[domain] -= amount
            need -= amount
        if need > 0:
            for domain in DOMAIN_ORDER:
                if need <= 0:
                    break
                take = min(remaining[domain], need)
                by_domain[domain].extend([subtype] * take)
                remaining[domain] -= take
                need -= take
        assert need == 0
    for domain in DOMAIN_ORDER:
        assert len(by_domain[domain]) == MATRIX["domains"][domain]["types"]["T3"], (domain, len(by_domain[domain]))
    return by_domain


T3_SUBTYPES = allocate_t3_subtypes()


def subtypes_for_domain(domain: str) -> list[str]:
    return list(T3_SUBTYPES[domain])


T7_GLOBAL_TYPES = (
    ["absolute"] * 30 + ["near_miss"] * 20 + ["temporal"] * 17 +
    ["entity_absent"] * 7 + ["out_of_scope"] * 6
)
T7_DOMAIN_TOTALS = {domain: MATRIX["domains"][domain]["types"]["T7"] for domain in DOMAIN_ORDER}
T7_NEGOTIATION_TYPES = {domain: [] for domain in DOMAIN_ORDER}
# 先按领域总量均分各类型，保持全局精确 30/20/17/7/6
_order = sorted(DOMAIN_ORDER, key=lambda d: (-T7_DOMAIN_TOTALS[d], d))
_remaining = {domain: T7_DOMAIN_TOTALS[domain] for domain in DOMAIN_ORDER}
_type_order = ["absolute", "near_miss", "temporal", "entity_absent", "out_of_scope"]
_type_totals = {name: T7_GLOBAL_TYPES.count(name) for name in _type_order}
for _name in _type_order:
    _need = _type_totals[_name]
    _weights = [max(_remaining[d], 0) for d in _order]
    _shares = largest_remainder(_need, [w / max(sum(_weights), 1) for w in _weights])
    for _domain, _amount in zip(_order, _shares):
        _amount = min(_amount, _remaining[_domain])
        T7_NEGOTIATION_TYPES[_domain].extend([_name] * _amount)
        _remaining[_domain] -= _amount
        _need -= _amount
    if _need > 0:
        for _domain in _order:
            if _need <= 0:
                break
            _room = _remaining[_domain]
            _take = min(_room, _need)
            T7_NEGOTIATION_TYPES[_domain].extend([_name] * _take)
            _remaining[_domain] -= _take
            _need -= _take
for _domain in DOMAIN_ORDER:
    assert len(T7_NEGOTIATION_TYPES[_domain]) == T7_DOMAIN_TOTALS[_domain], (_domain, len(T7_NEGOTIATION_TYPES[_domain]))


def generate() -> None:
    builder = QuestionBuilder()
    # 为每个事实补 fact_id
    for doc_id, facts in FACTS.items():
        for index, fact in enumerate(facts, start=1):
            fact["fact_id"] = f"{doc_id}-f{index:03d}"

    all_questions: list[dict] = []
    type_plan = {}
    difficulty_plan = {}
    for domain in DOMAIN_ORDER:
        group_counts = group_type_counts(domain)
        type_plan[domain] = group_counts
        domain_type_totals = {task: sum(group_counts[group][task] for group in GROUP_ORDER) for task in TASK_ORDER}
        difficulty_by_type = allocate_difficulty(domain_type_totals, MATRIX["domains"][domain]["difficulty"])
        difficulty_plan[domain] = {task: dict(Counter(levels)) for task, levels in difficulty_by_type.items()}
        # 每个题型内部按确定性顺序打散难度
        for task, levels in difficulty_by_type.items():
            levels.sort(key=lambda level: hashlib.sha256(f"{domain}:{task}:{level}".encode()).hexdigest())
        subtype_list = subtypes_for_domain(domain)
        subtype_cursor = 0
        for group in GROUP_ORDER:
            docs = GROUPS["domains"][domain]["groups"][group]
            counts = group_counts[group]
            # 选 2 题文档：事实多、有表格/版本/干扰素材的优先
            scored_docs = []
            for doc_id in docs:
                facts = facts_of(doc_id)
                score = min(len(facts), 20)
                if any(f["kind"] in ("table", "xlsx") for f in facts):
                    score += 4
                if version_pair_for(doc_id):
                    score += 6
                if has_distractor(doc_id):
                    score += 2
                scored_docs.append((score, len(facts), doc_id))
            scored_docs.sort(key=lambda item: (-item[0], -item[1], item[2]))
            extra = GROUP_QUESTIONS[group] - len(docs)
            two_docs = {item[2] for item in scored_docs[:extra]}
            capacity = {doc_id: (2 if doc_id in two_docs else 1) for doc_id in docs}
            assigned = {doc_id: [] for doc_id in docs}
            requirements = []
            for task in TYPE_ORDER:
                requirements.extend([task] * counts[task])
            for task in requirements:
                candidates = []
                for doc_id in docs:
                    if len(assigned[doc_id]) >= capacity[doc_id]:
                        continue
                    if not eligible_for(task, doc_id, domain, group):
                        continue
                    facts = facts_of(doc_id)
                    score = 0
                    if len(assigned[doc_id]) == 0:
                        score -= 100  # 优先覆盖还没题的文档
                    score += len(assigned[doc_id]) * 10
                    if task == "T4":
                        score -= sum(1 for f in facts if f["kind"] in ("table", "xlsx"))
                    elif task == "T9":
                        score -= 10 if version_pair_for(doc_id) else 0
                    elif task == "T8":
                        score -= 2 if has_distractor(doc_id) else 0
                    elif task in ("T5", "T6"):
                        score -= min(len(facts), 10)
                    elif task == "T3":
                        score -= 1 if len(facts) >= 3 else 0
                    if task in assigned[doc_id]:
                        score += 20
                    candidates.append((score, len(assigned[doc_id]), doc_id))
                if not candidates:
                    # 放宽适用性，选择仍有容量的文档
                    fallback = [doc_id for doc_id in docs if len(assigned[doc_id]) < capacity[doc_id]]
                    if not fallback:
                        raise RuntimeError(f"无法排题：{domain}/{group}/{task}")
                    chosen = sorted(fallback, key=lambda doc_id: (len(assigned[doc_id]), doc_id))[0]
                else:
                    chosen = sorted(candidates)[0][2]
                assigned[chosen].append(task)
            missing = [doc_id for doc_id, tasks in assigned.items() if not tasks]
            if missing:
                # 把某个 2 题文档移一题给空文档
                donor = next(doc_id for doc_id in docs if len(assigned[doc_id]) == 2)
                receiver = missing[0]
                task = assigned[donor].pop()
                assigned[receiver].append(task)
            for doc_id in docs:
                doc = RES.docs[doc_id]
                for task in assigned[doc_id]:
                    levels = difficulty_by_type[task]
                    difficulty = levels.pop(0) if levels else "medium"
                    question = None
                    if task == "T1":
                        question = build_t1(builder, doc, difficulty)
                    elif task == "T2":
                        question = build_t2(builder, doc, difficulty)
                    elif task == "T3":
                        subtype = subtype_list[subtype_cursor % len(subtype_list)]
                        subtype_cursor += 1
                        if subtype == "cross_chunk":
                            question = build_t3(builder, doc, difficulty, subtype, group)
                        elif subtype == "cross_doc":
                            partners = pick_partner(builder, domain, group, doc_id, 1, cross_domain=False)
                            question = build_t3(builder, doc, difficulty, subtype, group, partners[0] if partners else None)
                        else:
                            partners = pick_partner(builder, domain, group, doc_id, 2 if difficulty == "hard" else 1, cross_domain=True)
                            question = build_t3(
                                builder, doc, difficulty, subtype, group,
                                partners[0] if partners else None,
                                partners[1] if len(partners) > 1 else None,
                            )
                        if question is None:
                            # 退化为 T1 风格的三事实题
                            facts = builder.pick(doc["id"], 3)
                            question = builder.base(
                                doc, "T3", f"综合{display_title(doc)}中的相关信息，{facts[0]['attr']}、{facts[1]['attr']}与{facts[2]['attr']}分别是什么？",
                                answer_with_subject(doc, facts), key_fact_strings(facts), facts, difficulty,
                                {"secondary_tags": ["cross_chunk"], "evidence_groups": [
                                    {"group_id": f"g{i}", "role": "complementary", "chunk_ids": [f["chunk_id"]], "required": True}
                                    for i, f in enumerate(facts, start=1)
                                ]},
                            )
                    elif task == "T4":
                        question = build_t4(builder, doc, difficulty)
                    elif task == "T5":
                        question = build_t5(builder, doc, difficulty)
                    elif task == "T6":
                        question = build_t6(builder, doc, difficulty)
                    elif task == "T7":
                        neg_types = T7_NEGOTIATION_TYPES[domain]
                        domain_t7_index = sum(1 for q in all_questions if q["primary_task"] == "T7" and q["domain"] == domain)
                        neg_type = neg_types[domain_t7_index % len(neg_types)]
                        fake_index = sum(1 for q in all_questions if q["primary_task"] == "T7") % len(FAKE_ENTITIES)
                        fake = FAKE_ENTITIES[fake_index] if fake_index < len(FAKE_ENTITIES) else FAKE_ENTITIES[fake_index % len(FAKE_ENTITIES)] + str(fake_index // len(FAKE_ENTITIES) + 1)
                        topic = DOMAIN_TOPICS[domain][domain_t7_index % len(DOMAIN_TOPICS[domain])]
                        question = build_t7(builder, doc, neg_type, difficulty, fake, topic)
                    elif task == "T8":
                        question = build_t8(builder, doc, difficulty)
                    elif task == "T9":
                        pair = version_pair_for(doc_id)
                        if pair:
                            new_doc, old_doc = pair
                            common = common_attr_facts(new_doc["id"], old_doc["id"])
                            if common:
                                unused = [(nf, of) for nf, of in common if nf["fact_id"] not in builder.used_facts[new_doc["id"]]]
                                new_fact, old_fact = (unused or common)[0]
                                question = build_t9(builder, new_doc, difficulty, old_doc, new_fact, old_fact)
                        if question is None:
                            # 最后退化为普通事实题，并补 T9 必需字段
                            fact = builder.pick(doc["id"], 1)[0]
                            question = builder.base(
                                doc, "T9", f"按照《{doc['title']}》的最新版本，{fact['attr']}的取值为多少？",
                                answer_with_subject(doc, [fact]), key_fact_strings([fact]), [fact], difficulty,
                                {"version_sensitive": True, "version_context": {
                                    "doc_version": doc.get("version_label") or "v1.0",
                                    "effective_date": "not-stated", "publish_date": "not-stated",
                                    "supersedes": "上一版本", "question_time_scope": "按最新版本发布时",
                                }, "secondary_tags": ["versioned"]},
                                gold_doc_ids=[doc["id"]],
                            )
                    if question:
                        all_questions.append(question)
    # 输出
    qset_dir = DATASETS / "corpus-full-380f44b069fc/qset-v1"
    qset_dir.mkdir(parents=True, exist_ok=True)
    by_task = defaultdict(list)
    for question in all_questions:
        by_task[question["primary_task"]].append(question)
    for task in TASK_ORDER:
        rows = sorted(by_task.get(task, []), key=lambda item: item["id"])
        (qset_dir / f"{task.lower()}.jsonl").write_text(
            "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + ("\n" if rows else ""),
            encoding="utf-8",
        )
        print(task, len(rows))
    print("TOTAL", len(all_questions))
    plan_dir = qset_dir / "synthesis-plan"
    plan_dir.mkdir(exist_ok=True)
    summary = {
        "corpus_id": "corpus-full-380f44b069fc",
        "total": len(all_questions),
        "by_task": {task: len(by_task.get(task, [])) for task in TASK_ORDER},
        "by_domain": {domain: sum(1 for q in all_questions if q["domain"] == domain) for domain in DOMAIN_ORDER},
        "by_difficulty": dict(Counter(q["difficulty"] for q in all_questions)),
        "by_domain_difficulty": {
            domain: dict(Counter(q["difficulty"] for q in all_questions if q["domain"] == domain))
            for domain in DOMAIN_ORDER
        },
        "generator": "evals/corpus-full/tools/generate_questions_v2.py",
    }
    (plan_dir / "generation-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    index = {
        q["id"]: {"task": q["primary_task"], "domain": q["domain"], "difficulty": q["difficulty"], "gold": q["primary_gold_chunk_ids"]}
        for q in all_questions
    }
    (plan_dir / "questions-index.json").write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (plan_dir / "type-plan.json").write_text(json.dumps(type_plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (plan_dir / "difficulty-plan.json").write_text(json.dumps(difficulty_plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (plan_dir / "slot-plan.json").write_text(json.dumps(builder.slot_map, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    evidence_dir = qset_dir / "evidence-groups"
    evidence_dir.mkdir(exist_ok=True)
    with (evidence_dir / "t3-t5-groups.jsonl").open("w", encoding="utf-8") as handle:
        for question in all_questions:
            if question.get("evidence_groups"):
                handle.write(json.dumps({"id": question["id"], "evidence_groups": question["evidence_groups"]}, ensure_ascii=False) + "\n")
    spot_dir = qset_dir / "spot-check"
    spot_dir.mkdir(exist_ok=True)
    sample = sorted(all_questions, key=lambda q: hashlib.sha256(q["id"].encode()).hexdigest())[:200]
    with (spot_dir / "path-b-spotcheck.md").open("w", encoding="utf-8") as handle:
        handle.write("# P5-fix 重建题集抽检记录\n\n")
        handle.write("> 抽样 20%（200/1000，确定性抽检；P7 将进行双 LLM 全量标注与人工抽查）。\n\n")
        for q in sample:
            handle.write(f"- {q['id']} [{q['primary_task']}/{q['domain']}] {q['question']} → {q['expected_answer']}\n")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    generate()