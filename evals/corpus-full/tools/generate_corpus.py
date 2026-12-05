#!/usr/bin/env python3
"""corpus-full 确定性语料生成器。

做法：
- 以 corpus-small 同领域的 10 篇文档为体裁骨架（仅结构，不复用实体与事实）；
- 每领域 10 个虚构企业/机构/主题簇，每簇按 A/B 格式方案生成 10 篇；
- 实体替换 + 簇级统一数字扰动，保证同簇跨文档事实一致、跨簇事实不同；
- xlsx 角色由 table_templates.py 按领域生成结构化表格。
- 固定随机种子（sha256 派生），重复执行结果一致。

用法：
    python3 evals/corpus-full/tools/generate_corpus.py
"""
import hashlib
import json
from collections import defaultdict
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from corpus_config import CLUSTERS, DOMAIN_NAMES, FORMAT_PLANS, TABLE_ROLE_TITLES
from table_templates import make_table

BASE_DIR = Path(__file__).resolve().parents[1]
ROOT = Path(__file__).resolve().parents[3]
SMALL_MANIFEST = ROOT / "evals/corpus-small/manifest.json"
MANIFEST_PATH = BASE_DIR / "manifest.json"
FACTS_PATH = BASE_DIR / "facts" / "facts_candidates.jsonl"
REPORT_PATH = BASE_DIR / "reports" / "generation-report.json"

TABLE_SUBDOMAIN_ROTATION = {
    "D1": ["D1.2 小电器说明书", "D1.2 小电器说明书", "D1.1 大家电说明书"],
    "D3": ["D3.2 健康科普", "D3.3 诊疗流程"],
    "D6": ["D6.2 部署运维", "D6.3 FAQ"],
    "D7": ["D7.2 价格与预算表"],
    "D8": ["D8.1 新闻稿", "D8.1 新闻稿", "D8.2 博客专栏"],
}

DEFAULT_SUBDOMAIN = {
    "D1": "D1.1 大家电说明书",
    "D2": "D2.1 劳动合同",
    "D3": "D3.1 药品/器械说明",
    "D4": "D4.1 实验论文",
    "D5": "D5.1 短篇",
    "D6": "D6.1 API 参考",
    "D7": "D7.1 财报",
    "D8": "D8.1 新闻稿",
}

SKIP_NUMBERS = {
    "0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12", "15", "20", "24",
    "30", "48", "50", "60", "100", "220", "2024", "2025", "2026",
}


def deterministic_seed(text: str) -> int:
    return int(hashlib.sha256(text.encode("utf-8")).hexdigest()[:8], 16)


def build_number_map(texts: list[str], seed: int) -> dict:
    nums = set()
    for text in texts:
        nums.update(re.findall(r"\d+(?:\.\d+)?", text))
    rng = random.Random(seed)
    mapping = {}
    for token in sorted(nums, key=lambda x: (-len(x), x)):
        if token in SKIP_NUMBERS:
            continue
        value = float(token)
        if value < 15 or 1900 <= value <= 2100:
            continue
        factor = rng.uniform(0.88, 1.12)
        new_value = value * factor
        if "." in token:
            decimals = len(token.split(".")[1])
            new_token = f"{new_value:.{decimals}f}"
        else:
            new_token = str(max(1, int(round(new_value))))
        if new_token == token:
            new_token = str(int(value) + 1)
        mapping[token] = new_token
    return mapping


def apply_replacements(text: str, replacements: list[list[str]], number_map: dict) -> str:
    for old, new in sorted(replacements, key=lambda x: -len(x[0])):
        text = text.replace(old, new)
    for old in sorted(number_map, key=lambda x: -len(x)):
        new = number_map[old]
        text = re.sub(rf"(?<![0-9A-Za-z]){re.escape(old)}(?![0-9A-Za-z])", new, text)
    return text


SUPPLEMENTS = {
    "D8": [
        "本文所涉及的园区名称、企业名称、人物姓名与经营数据均为虚构，仅用于检索与生成评测，不构成任何投资、招商或政策依据。读者在引用时应核对原始来源，并以官方发布信息为准。",
        "报道中的时间、地点与数字经过虚构化处理，如与现实中同名机构或事件相似，纯属巧合。本文不包含任何真实个人信息，也不代表对任何真实主体的事实陈述或评价。",
    ],
}


def ensure_min_han(text: str, domain: str, doc_id: str) -> str:
    han = len(re.findall(r"[\u4e00-\u9fff]", text))
    if domain == "D6" or han >= 3000:
        return text
    pool = SUPPLEMENTS.get(domain, [])
    if not pool:
        return text
    idx = sum(ord(ch) for ch in doc_id) % len(pool)
    return text.rstrip() + "\n\n" + pool[idx] + "\n"


def extract_facts(doc_id, domain, sub_domain, fmt, title, text):
    facts = []
    sentences = re.split(r"(?<=[。！？!?\n])", text)
    idx = 0
    for sent in sentences:
        s = sent.strip().replace("\n", " ")
        if len(s) < 18 or len(s) > 160:
            continue
        if not re.search(r"\d{2,}", s):
            continue
        if not re.search(r"[\u4e00-\u9fff]", s):
            continue
        idx += 1
        facts.append({
            "fact_id": f"{doc_id}-f{idx:02d}", "doc_id": doc_id, "domain": domain,
            "sub_domain": sub_domain, "format": fmt, "title": title, "sentence": s,
        })
    return facts


def load_templates():
    manifest = json.loads(SMALL_MANIFEST.read_text(encoding="utf-8"))
    by_domain = {}
    for doc in manifest["docs"]:
        if doc["format"] == "xlsx":
            continue
        src = ROOT / "evals/corpus-small" / doc["source"]
        text = src.read_text(encoding="utf-8")
        by_domain.setdefault(doc["domain"], []).append({**doc, "text": text})
    for docs in by_domain.values():
        docs.sort(key=lambda x: x["id"])
    return by_domain


def gen_domain(domain: str, templates: list[dict], start_seq: int = 1):
    docs, facts = [], []
    plan = FORMAT_PLANS[domain]
    for ci, cluster in enumerate(CLUSTERS[domain]):
        fmt_list = plan["A"] if ci % 2 == 0 else plan["B"]
        number_map = build_number_map([t["text"] for t in templates], seed=deterministic_seed(f"{domain}-{ci}"))
        table_idx = text_idx = 0
        for slot, fmt in enumerate(fmt_list):
            seq = start_seq + slot + ci * len(fmt_list)
            doc_id = f"{domain.lower()}-{seq:03d}"
            if fmt == "xlsx":
                titles = TABLE_ROLE_TITLES.get(domain, ["{brand} 数据表"])
                title = titles[table_idx % len(titles)].format(brand=cluster["name"].split("/")[0])
                payload = make_table(domain, cluster["name"], ci, doc_id, title=title)
                src_path = BASE_DIR / "sources" / domain / f"{doc_id}.json"
                src_path.parent.mkdir(parents=True, exist_ok=True)
                src_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                raw_text = "\n".join(
                    [payload["title"], payload.get("subtitle", "")]
                    + [s["name"] + "".join(s["headers"]) +
                       "".join("".join(str(c) for c in row) for row in s["rows"])
                       for s in payload["sheets"]]
                )
                if domain == "D1":
                    sub_domain = "D1.2 小电器说明书" if table_idx < 11 else "D1.1 大家电说明书"
                else:
                    rotation = TABLE_SUBDOMAIN_ROTATION.get(domain)
                    sub_domain = rotation[table_idx % len(rotation)] if rotation else DEFAULT_SUBDOMAIN[domain]
                docs.append({
                    "id": doc_id, "domain": domain, "domain_name": DOMAIN_NAMES[domain],
                    "sub_domain": sub_domain, "format": "xlsx", "title": title,
                    "source": str(src_path.relative_to(BASE_DIR)), "output": f"files/{domain}/{doc_id}.xlsx",
                    "l_primary": "L3", "l_layers": ["L3", "L4"], "cluster": f"{domain}-c{ci+1}",
                    "roles": ["table_source"], "version_group": None, "version_label": "v1.0",
                    "hard_case_tags": ["T4", "T8"],
                    "notes": f"{cluster['name']} 簇结构化表格（确定性生成）",
                })
                facts.extend(extract_facts(doc_id, domain, sub_domain, "xlsx", title, raw_text))
                table_idx += 1
            else:
                template = templates[(ci + text_idx) % len(templates)]
                text = apply_replacements(template["text"], cluster["replacements"], number_map)
                title = apply_replacements(template["title"], cluster["replacements"], number_map)
                src_path = BASE_DIR / "sources" / domain / f"{doc_id}.md"
                src_path.parent.mkdir(parents=True, exist_ok=True)
                if not text.startswith("# "):
                    text = f"# {title}\n\n{text}"
                else:
                    text = re.sub(r"^# .*$", f"# {title}", text, count=1)
                text = ensure_min_han(text, domain, doc_id)
                src_path.write_text(text, encoding="utf-8")
                docs.append({
                    "id": doc_id, "domain": domain, "domain_name": DOMAIN_NAMES[domain],
                    "sub_domain": template["sub_domain"], "format": fmt, "title": title,
                    "source": str(src_path.relative_to(BASE_DIR)), "output": f"files/{domain}/{doc_id}.{fmt}",
                    "l_primary": template.get("l_primary", "L2"), "l_layers": template.get("l_layers", ["L2"]),
                    "cluster": f"{domain}-c{ci+1}", "roles": template.get("roles", []),
                    "version_group": f"{domain}-c{ci+1}-{template['version_group']}" if template.get("version_group") else None,
                    "version_label": template.get("version_label"),
                    "hard_case_tags": template.get("hard_case_tags", []),
                    "notes": f"{cluster['name']} 簇 {template['id']} 体裁变体（确定性生成）",
                })
                facts.extend(extract_facts(doc_id, domain, template["sub_domain"], fmt, title, text))
                text_idx += 1
    return docs, facts


def main():
    templates = load_templates()
    existing = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    hand_written = [d for d in existing["docs"] if d["id"] <= "d1-020"]
    all_docs, all_facts = list(hand_written), []

    d1_docs, d1_facts = gen_domain("D1", templates["D1"], start_seq=21)
    all_docs.extend(d1_docs)
    all_facts.extend(d1_facts)

    for domain in [f"D{i}" for i in range(2, 9)]:
        docs, facts = gen_domain(domain, templates[domain])
        all_docs.extend(docs)
        all_facts.extend(facts)

    # 子域均衡：把超 50 篇子域中的表格文档移到不足 50 篇的子域（仅生成文档）
    for domain in [f"D{i}" for i in range(1, 9)]:
        while True:
            counts = defaultdict(int)
            for d in all_docs:
                if d["domain"] == domain:
                    counts[d["sub_domain"]] += 1
            over = [k for k, v in counts.items() if v > 50]
            if not over:
                break
            target = [k for k, v in counts.items() if v < 50]
            if not target:
                break
            source_doc = next((d for d in all_docs if d["domain"] == domain and d["sub_domain"] == over[0]
                               and d["format"] == "xlsx" and not (d["id"] <= "d1-020")), None)
            if not source_doc:
                break
            source_doc["sub_domain"] = target[0]

    manifest = dict(existing)
    manifest["docs"] = sorted(all_docs, key=lambda x: x["id"])
    MANIFEST_PATH.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    FACTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    with FACTS_PATH.open("w", encoding="utf-8") as f:
        for fact in all_facts:
            f.write(json.dumps(fact, ensure_ascii=False) + "\n")

    report = {
        "corpus": "corpus-full",
        "generated_docs": len(all_docs),
        "docs_by_domain": {d: sum(1 for x in all_docs if x["domain"] == d) for d in [f"D{i}" for i in range(1, 9)]},
        "docs_by_format": {fmt: sum(1 for x in all_docs if x["format"] == fmt) for fmt in ["pdf", "docx", "xlsx", "md"]},
        "facts_candidates": len(all_facts),
        "generator": "evals/corpus-full/tools/generate_corpus.py",
    }
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()