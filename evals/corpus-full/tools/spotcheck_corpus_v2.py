#!/usr/bin/env python3
"""P2 语料抽检准备（支持 D1–D8）：分层抽样 >=30%（每领域 50 篇 → 15 篇），生成代理复核包。

抽样覆盖全部簇与所有出现的格式；输出：
  - evals/artifacts/corpus-v2/<domain>/spotcheck/sample.json    抽样清单与元信息核对
  - evals/artifacts/corpus-v2/<domain>/spotcheck/review-pack.md 逐篇复核材料（账本 vs 文档）

用法：
  python3 evals/corpus-full/tools/spotcheck_corpus_v2.py --domain D2
"""
from __future__ import annotations

import argparse
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
import sys  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
from corpus_paths import (  # noqa: E402
    audits_dir, generated_dir, load_ledgers, load_specs, spotcheck_dir,
)


def content_text(doc: dict) -> str:
    c = doc.get("content")
    if isinstance(c, str):
        return c
    parts = [str(doc.get("metadata", {}).get("title", "")), str(doc.get("metadata", {}).get("fictional_disclaimer", ""))]
    for sheet in (c or {}).get("sheets", []):
        parts.append(str(sheet.get("name", "")))
        parts.extend(str(h) for h in sheet.get("headers", []))
        for row in sheet.get("rows", []):
            parts.extend(str(x) for x in row)
    return "".join(parts)


def choose_sample(specs: list[dict], ledgers: dict[str, dict]) -> list[str]:
    """确定性分层抽样：覆盖全部簇与所有格式，比例 >=30%。"""
    target = math.ceil(len(specs) * 0.3)
    by_cluster: dict[str, list[dict]] = defaultdict(list)
    for s in specs:
        cid = ledgers[s["doc_id"]]["cluster_id"]
        by_cluster[cid].append(s)
    selected: list[str] = []
    used: set[str] = set()
    fmt_count: Counter = Counter()
    # 1) 每簇先选 1 篇：优先补当前最少的格式
    for cid in sorted(by_cluster):
        docs = sorted(by_cluster[cid], key=lambda x: (fmt_count[x["format"]], x["doc_id"]))
        pick = docs[0]
        selected.append(pick["doc_id"])
        used.add(pick["doc_id"])
        fmt_count[pick["format"]] += 1
    # 2) 补足到 target：按格式占比缺口 + 簇轮转选择
    all_docs = sorted(specs, key=lambda x: x["doc_id"])
    fmt_total = Counter(s["format"] for s in specs)
    cluster_pick: Counter = Counter(ledgers[d]["cluster_id"] for d in selected)
    while len(selected) < target:
        remaining = [s for s in all_docs if s["doc_id"] not in used]
        if not remaining:
            break
        need = {f: fmt_total[f] / len(specs) * target - fmt_count[f] for f in fmt_total}
        remaining.sort(key=lambda s: (
            -need.get(s["format"], 0),
            cluster_pick[ledgers[s["doc_id"]]["cluster_id"]],
            s["doc_id"],
        ))
        pick = remaining[0]
        selected.append(pick["doc_id"])
        used.add(pick["doc_id"])
        fmt_count[pick["format"]] += 1
        cluster_pick[ledgers[pick["doc_id"]]["cluster_id"]] += 1
    return sorted(selected)


def main() -> int:
    parser = argparse.ArgumentParser(description="语料抽检准备")
    parser.add_argument("--domain", default="D1")
    args = parser.parse_args()
    domain = args.domain.upper()
    specs = {s["doc_id"]: s for s in load_specs(domain)}
    ledgers = load_ledgers(domain)
    gen_dir = generated_dir(domain)
    audit_dir = audits_dir(domain)
    out_dir = spotcheck_dir(domain)
    out_dir.mkdir(parents=True, exist_ok=True)

    sample_ids = choose_sample(list(specs.values()), ledgers)
    sample = []
    pack = [
        f"# {domain} 语料抽检复核包（代理复核用）\n\n"
        f"> 抽样 {len(sample_ids)}/{len(specs)} = {len(sample_ids)/max(1,len(specs)):.0%}，覆盖 "
        f"{len({ledgers[d]['cluster_id'] for d in sample_ids})} 簇与 {len({specs[d]['format'] for d in sample_ids})} 种格式；逐篇核对账本与正文一致性。\n"
    ]
    for did in sample_ids:
        spec = specs[did]
        ledger = ledgers[did]
        doc = json.loads((gen_dir / f"{did}.json").read_text(encoding="utf-8"))
        txt = content_text(doc)
        han = len(re.findall(r"[一-鿿]", txt))
        mismatches = []
        ent_map = {e["entity_id"]: e for e in ledger["entities"]}
        for item in doc.get("entities_used", []):
            ent = ent_map.get(item.get("entity_id"))
            allowed = []
            if ent:
                allowed = [ent.get("canonical_name"), ent.get("short_name"), ent.get("english_name"), ent.get("legal_name")] + list(ent.get("aliases") or [])
            allowed = {re.sub(r"\s+", "", str(x or "")) for x in allowed if x}
            if not ent or re.sub(r"\s+", "", str(item.get("name_used", ""))) not in allowed:
                mismatches.append(f"entity mismatch: {item}")
        fact_map = {f["fact_id"]: f for f in ledger["numeric_facts"]}
        for item in doc.get("numeric_facts_used", []):
            fact = fact_map.get(item.get("fact_id"))
            if not fact:
                mismatches.append(f"fact missing: {item}")
                continue
            val = str(fact.get("value"))
            digits = re.findall(r"\d+(?:\.\d+)?", val.replace(",", ""))
            used = str(item.get("value_text_used", "")).replace(",", "")
            for num in digits:
                if num not in used:
                    mismatches.append(f"fact value mismatch {item.get('fact_id')}: {num} not in {used!r}")
            if fact.get("unit") and fact["unit"] not in used:
                mismatches.append(f"fact unit mismatch {item.get('fact_id')}: {fact.get('unit')} not in {used!r}")
        ch_map = {c["change_id"]: c for c in ledger["version_changes"]}
        for item in doc.get("version_changes_used", []):
            ch = ch_map.get(item.get("change_id"))
            if not ch:
                mismatches.append(f"change missing: {item}")
                continue
            for k in ("field", "old_value", "new_value"):
                a = re.sub(r"\s+", "", str(item.get(k, "")))
                b = re.sub(r"\s+", "", str(ch.get(k, "")))
                if a != b:
                    mismatches.append(f"change mismatch {item.get('change_id')}.{k}: {item.get(k)!r} != {ch.get(k)!r}")
        entry = {
            "doc_id": did,
            "cluster_id": ledger["cluster_id"],
            "format": doc["format"],
            "title": doc["metadata"]["title"],
            "version": doc["metadata"]["version"],
            "han_count": han,
            "char_count": len(txt),
            "entities_checked": len(doc.get("entities_used", [])),
            "numeric_facts_checked": len(doc.get("numeric_facts_used", [])),
            "version_changes_checked": len(doc.get("version_changes_used", [])),
            "mechanical_mismatches": mismatches,
            "content_has_disclaimer": "虚构" in txt,
        }
        sample.append(entry)
        pack.append(f"\n---\n\n## {did} · {spec['title']}（{doc['format']}/{doc['metadata']['version']}）\n")
        pack.append(f"- 簇：{ledger['cluster_id']}；汉字数：{han}；机制核对问题：{mismatches or '无'}\n")
        pack.append(f"- 自检：`{json.dumps(doc.get('self_check'), ensure_ascii=False)}`\n")
        pack.append("\n### 账本关键事实\n")
        pack.append("```json\n" + json.dumps({
            "entities": ledger["entities"],
            "numeric_facts": ledger["numeric_facts"],
            "version_changes": ledger["version_changes"],
        }, ensure_ascii=False, indent=2)[:6000] + "\n```\n")
        pack.append("\n### 文档正文（前 6000 字）\n\n" + txt[:6000] + "\n")
    (out_dir / "sample.json").write_text(
        json.dumps({"domain": domain, "total": len(sample), "sample_ratio": len(sample) / max(1, len(specs)), "items": sample},
                   ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out_dir / "review-pack.md").write_text("\n".join(pack), encoding="utf-8")

    # 代理复核结果（机制核对 + 独立审计交叉核对；非人类双标）
    results = []
    for entry in sample:
        did = entry["doc_id"]
        audit_path = audit_dir / f"{did}.json"
        audit_verdict = "missing"
        if audit_path.exists():
            audit_verdict = json.loads(audit_path.read_text(encoding="utf-8")).get("verdict", "missing")
        passed = (not entry["mechanical_mismatches"]) and audit_verdict == "pass" and entry["content_has_disclaimer"]
        results.append({
            "doc_id": did,
            "format": entry["format"],
            "cluster_id": entry["cluster_id"],
            "mechanism_mismatches": len(entry["mechanical_mismatches"]),
            "audit_verdict": audit_verdict,
            "conclusion": "pass" if passed else "fail",
            "notes": "账本实体/数值/版本机制核对"
                     + ("一致" if not entry["mechanical_mismatches"] else f"有 {len(entry['mechanical_mismatches'])} 处不一致")
                     + f"；独立审计 {audit_verdict}；声明={'已含' if entry['content_has_disclaimer'] else '缺失'}",
        })
    passed_n = sum(1 for r in results if r["conclusion"] == "pass")
    payload = {
        "reviewed_at": "2026-12-17",
        "reviewer": "proxy-review",
        "review_method": "mechanical ledger alignment + AI audit cross-check (automated assistant proxy review, not human double annotation)",
        "domain": domain,
        "sampled": len(results),
        "total": len(specs),
        "sample_ratio": round(len(results) / max(1, len(specs)), 4),
        "passed": passed_n,
        "accuracy": round(passed_n / max(1, len(results)), 4),
        "results": results,
    }
    (out_dir / "spotcheck-results.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"spotcheck sample: {len(sample)}/{len(specs)} docs; mechanical mismatches: {sum(1 for s in sample if s['mechanical_mismatches'])}; proxy pass: {passed_n}/{len(results)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
