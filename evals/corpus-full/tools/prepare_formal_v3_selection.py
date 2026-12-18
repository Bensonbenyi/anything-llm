#!/usr/bin/env python3
"""P3：从冻结的 corpus-full-v2 400 篇中确定选出 80 篇出题文档池（8 领域 × 10 篇）。

选样规则（确定性搜索 + 评分）：
- 每领域 10 篇：Dev 2 / Regression 6 / Hidden 2 → 全体 Dev 16 / Regression 48 / Hidden 16；
- Dev/Hidden/Regression 各含一组真实版本对（old_version 文档 + new_version 文档，同簇）；
- 覆盖该领域全部格式（有 XLSX 的领域达到 XLSX 下限，D7 多选表格文档）；
- Regression 额外 4 篇优先选同簇/同域相似文档与表格文档，形成跨文档组与干扰素材；
- 文档级隔离：Dev / Regression / Hidden 三组 doc_id 互不重叠。

输出：evals/corpus-full/planning/formal-v3-selection.json

用法：
  python3 evals/corpus-full/tools/prepare_formal_v3_selection.py
"""
from __future__ import annotations

import json
from collections import Counter
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CORPUS_ID = "corpus-full-v2-0dea63bde9bc"
MANIFEST = ROOT / "evals/corpus-full/manifest.json"
LEDGER_DIR = ROOT / "evals/corpus-full/ledgers"
CHUNKS = ROOT / "evals/datasets" / CORPUS_ID / "chunks.jsonl"
OUT = ROOT / "evals/corpus-full/planning/formal-v3-selection.json"

DOMAIN_NAMES = {
    "D1": "产品说明", "D2": "法律合同", "D3": "医疗健康", "D4": "学术论文",
    "D5": "小说文学", "D6": "技术文档", "D7": "财务商业", "D8": "新闻博客",
}
# 每领域选样中 XLSX 的最低数量（D5 无 XLSX；D7 表格题主力）
XLSX_MIN = {"D1": 2, "D2": 2, "D3": 2, "D4": 2, "D5": 0, "D6": 2, "D7": 5, "D8": 2}


def load_manifest() -> dict[str, dict]:
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    out = {}
    for d in data["docs"]:
        if d["domain"] == "D1" or d["domain"]:
            out[d["id"]] = d
    return out


def load_chunk_counts() -> Counter:
    counts: Counter = Counter()
    with CHUNKS.open(encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            rec = json.loads(line)
            counts[rec["corpus_doc_id"]] += 1
    return counts


def load_domain(domain: str, manifest: dict[str, dict]) -> tuple[dict[str, dict], list[dict]]:
    """返回 (cluster_id -> ledger, 文档记录列表)。"""
    clusters: dict[str, dict] = {}
    docs: list[dict] = []
    for c in range(1, 11):
        p = LEDGER_DIR / f"{domain.lower()}-c{c}.json"
        if not p.exists():
            raise SystemExit(f"缺少账本 {p}")
        ledger = json.loads(p.read_text(encoding="utf-8"))
        clusters[ledger["cluster_id"]] = ledger
        for d in ledger["documents"]:
            m = manifest[d["doc_id"]]
            docs.append({
                "doc_id": d["doc_id"],
                "cluster": ledger["cluster_id"],
                "format": d["format"],
                "version": d["version"],
                "role": d["role"],
                "title": m["title"],
                "domain": m["domain"],
                "sub_domain": m["sub_domain"],
                "source": m["source"],
                "output": m["output"],
            })
    return clusters, docs


def cluster_version_info(ledger: dict) -> tuple[str, str] | None:
    changes = ledger.get("version_changes") or []
    if not changes:
        return None
    olds = {c["old_version"] for c in changes}
    news = {c["new_version"] for c in changes}
    if len(olds) != 1 or len(news) != 1:
        return None
    return next(iter(olds)), next(iter(news))


def pair_options(ledger: dict, docs: list[dict]) -> list[tuple[dict, dict]]:
    info = cluster_version_info(ledger)
    if not info:
        return []
    old_v, new_v = info
    cid = ledger["cluster_id"]
    old_docs = [d for d in docs if d["cluster"] == cid and d["version"] == old_v]
    new_docs = [d for d in docs if d["cluster"] == cid and d["version"] == new_v]
    return [(o, n) for o in old_docs for n in new_docs if o["doc_id"] != n["doc_id"]]


def pick_extras(selected: list[dict], docs: list[dict], chosen_clusters: set[str],
                xlsx_min: int, domain_formats: set[str]) -> list[dict]:
    chosen_ids = {d["doc_id"] for d in selected}
    pool = [d for d in docs if d["doc_id"] not in chosen_ids]
    fmt_count = Counter(d["format"] for d in selected)
    extras: list[dict] = []
    for _ in range(4):
        best = None
        best_score = None
        for cand in pool:
            if cand["doc_id"] in chosen_ids:
                continue
            fmt = cand["format"]
            score = 0
            if fmt == "xlsx" and fmt_count["xlsx"] < xlsx_min:
                score += 300
            if fmt not in fmt_count:
                score += 150
            # 格式均衡：优先补当前最少的格式
            score += 50 * (min(fmt_count[f] for f in domain_formats) - fmt_count[fmt])
            if cand["cluster"] in chosen_clusters:
                score += 40  # 同簇兄弟文档：跨文档组 + 同域相似干扰
            if cand["role"] and any(k in cand["role"] for k in ("table", "annex", "appendix", "schedule", "worksheet", "data", "memo", "faq")):
                score += 8
            if cand["format"] == "md":
                score += 5
            key = (score, -int(cand["doc_id"].split("-")[1]))
            if best_score is None or key > best_score:
                best_score = key
                best = cand
        if best is None:
            break
        extras.append(best)
        chosen_ids.add(best["doc_id"])
        fmt_count[best["format"]] += 1
    return extras


def evaluate(selected: list[dict], splits: dict[str, list[dict]], domain_formats: set[str], xlsx_min: int) -> float | None:
    fmt_count = Counter(d["format"] for d in selected)
    for f in domain_formats:
        if fmt_count[f] < 1:
            return None
    if fmt_count["xlsx"] < xlsx_min:
        return None
    score = 0.0
    # 版本对：每组都有 old/new 已由构造保证
    dev_fmts = {d["format"] for d in splits["dev"]}
    hid_fmts = {d["format"] for d in splits["hidden"]}
    reg_fmts = {d["format"] for d in splits["regression"]}
    score += 300 * len(dev_fmts) + 300 * len(hid_fmts)
    score += 120 * len(reg_fmts)
    if xlsx_min > 0 and "xlsx" in reg_fmts:
        score += 250
    if xlsx_min > 0 and "xlsx" in dev_fmts:
        score += 60
    if xlsx_min > 0 and "xlsx" in hid_fmts:
        score += 60
    # 格式覆盖均衡
    for f in domain_formats:
        c = fmt_count[f]
        score += 80 * min(c, 2)
    # 每格式至少 1，xlsx 达到下限
    score += 500 * fmt_count["xlsx"]
    # 跨文档组：选中簇内 ≥2 篇
    cluster_counts = Counter(d["cluster"] for d in selected)
    score += 100 * sum(1 for c in cluster_counts.values() if c >= 2)
    # 子域多样性（不过度集中）
    sub_counts = Counter(d["sub_domain"] for d in selected)
    score += 20 * len(sub_counts)
    # 略偏好同簇兄弟在 Regression
    reg_clusters = Counter(d["cluster"] for d in splits["regression"])
    score += 30 * sum(1 for c in reg_clusters.values() if c >= 2)
    return score


def select_domain(domain: str, manifest: dict[str, dict], chunk_counts: Counter) -> list[dict]:
    clusters, docs = load_domain(domain, manifest)
    domain_formats = {d["format"] for d in docs}
    xlsx_min = XLSX_MIN[domain]
    version_clusters = [cid for cid, l in clusters.items() if cluster_version_info(l)]
    if len(version_clusters) < 3:
        raise SystemExit(f"{domain}: 版本对簇不足 3 个")
    opts = {cid: pair_options(clusters[cid], docs) for cid in version_clusters}
    best = None
    best_score = None
    best_meta = None
    for a in version_clusters:
        for b in version_clusters:
            if b == a:
                continue
            for c in version_clusters:
                if c in (a, b):
                    continue
                for pa in opts[a]:
                    for pb in opts[b]:
                        for pc in opts[c]:
                            chosen_clusters = {a, b, c}
                            base = [pa[0], pa[1], pb[0], pb[1], pc[0], pc[1]]
                            extras = pick_extras(base, docs, chosen_clusters, xlsx_min, domain_formats)
                            if len(extras) != 4:
                                continue
                            selected = base + extras
                            splits = {
                                "dev": [pa[0], pa[1]],
                                "hidden": [pb[0], pb[1]],
                                "regression": [pc[0], pc[1]] + extras,
                            }
                            score = evaluate(selected, splits, domain_formats, xlsx_min)
                            if score is None:
                                continue
                            tie = tuple(d["doc_id"] for d in sorted(selected, key=lambda x: x["doc_id"]))
                            key = (score, tuple(-int(x.split("-")[1]) for x in tie))
                            if best_score is None or key > best_score:
                                best_score = key
                                best = selected
                                best_meta = (splits, a, b, c)
    if best is None:
        raise SystemExit(f"{domain}: 未找到满足约束的选样")
    assert best_meta is not None
    splits, a, b, c = best_meta
    # 生成条目
    version_info = {cid: cluster_version_info(clusters[cid]) for cid in clusters}
    entries = []
    split_of = {}
    for split_name, items in splits.items():
        for d in items:
            split_of[d["doc_id"]] = split_name
    cluster_counts = Counter(d["cluster"] for d in best)
    for d in sorted(best, key=lambda x: x["doc_id"]):
        split_name = split_of[d["doc_id"]]
        info = version_info.get(d["cluster"])
        roles = []
        if info:
            old_v, new_v = info
            if d["version"] == old_v:
                roles.append("version_old")
            elif d["version"] == new_v:
                roles.append("version_new")
        if d["format"] == "xlsx":
            roles.append("table_source")
        if cluster_counts[d["cluster"]] >= 2:
            roles.append("cross_doc_group")
        if d["cluster"] in (a, b, c):
            roles.append("similar_domain_doc")
        if "version_old" in roles:
            roles.append("distractor_candidate")
        mat = ["T1", "T2", "T5", "T6", "T7", "T8"]
        if "cross_doc_group" in roles:
            mat.append("T3")
        if d["format"] == "xlsx":
            mat.append("T4")
        if "version_old" in roles or "version_new" in roles:
            mat.append("T9")
        if d["format"] == "xlsx" or "table_source" in roles:
            pass
        reason_bits = [
            f"{DOMAIN_NAMES[domain]} {d['cluster']} {'新版本' if d['version'] == (info[1] if info else '') else ('旧版本' if info else '单版本')} {d['format']} 文档",
        ]
        if "table_source" in roles:
            reason_bits.append("表格数值/计算素材")
        if "version_old" in roles:
            reason_bits.append("旧版值与版本干扰")
        if "version_new" in roles:
            reason_bits.append("新版值")
        if "cross_doc_group" in roles:
            reason_bits.append("同簇跨文档组")
        if d["cluster"] not in (a, b, c):
            reason_bits.append("补充格式/同域素材")
        entries.append({
            "doc_id": d["doc_id"],
            "title": d["title"],
            "domain": domain,
            "domain_name": DOMAIN_NAMES[domain],
            "sub_domain": d["sub_domain"],
            "format": d["format"],
            "source": d["source"],
            "output": d["output"],
            "chunk_count": chunk_counts[d["doc_id"]],
            "cluster": d["cluster"],
            "version_group": d["cluster"] if info else None,
            "version_label": d["version"],
            "roles": roles,
            "selection_reason": "；".join(reason_bits) + "。",
            "material_for_types": mat,
            "split": split_name,
        })
    return entries


def main() -> int:
    manifest = load_manifest()
    chunk_counts = load_chunk_counts()
    all_entries = []
    per_domain = {}
    for domain in [f"D{i}" for i in range(1, 9)]:
        entries = select_domain(domain, manifest, chunk_counts)
        all_entries.extend(entries)
        per_domain[domain] = {
            "docs": [e["doc_id"] for e in entries],
            "dev": [e["doc_id"] for e in entries if e["split"] == "dev"],
            "regression": [e["doc_id"] for e in entries if e["split"] == "regression"],
            "hidden": [e["doc_id"] for e in entries if e["split"] == "hidden"],
            "formats": dict(Counter(e["format"] for e in entries)),
            "clusters": sorted({e["cluster"] for e in entries}),
            "version_pairs": sorted(
                {e["cluster"] for e in entries if "version_old" in e["roles"]}
                & {e["cluster"] for e in entries if "version_new" in e["roles"]}
            ),
        }
    assert len(all_entries) == 80
    assert len({e["doc_id"] for e in all_entries}) == 80
    for d, info in per_domain.items():
        assert len(info["docs"]) == 10 and len(info["dev"]) == 2 and len(info["regression"]) == 6 and len(info["hidden"]) == 2
    selection = {
        "selection_version": "formal-v3-selection-v1",
        "dataset_version": "formal-v3.0",
        "created_at": date.today().isoformat(),
        "source": {
            "corpus": "corpus-full-v2",
            "corpus_id": CORPUS_ID,
            "manifest": "evals/corpus-full/manifest.json",
            "chunks": f"evals/datasets/{CORPUS_ID}/chunks.jsonl",
            "corpus_fingerprint": f"evals/datasets/{CORPUS_ID}/corpus-fingerprint.json",
            "documents_total": 400,
            "chunks_total": 5378,
            "read_only": True,
            "corpus_modified": False,
        },
        "selection_principles": [
            "8 领域 × 10 篇 = 80 篇；每领域 Dev 2 / Regression 6 / Hidden 2 篇（全体 Dev 16 / Regression 48 / Hidden 16）",
            "每领域覆盖全部可用格式（PDF/DOCX/XLSX/MD；D5 无 XLSX）；有 XLSX 的领域按表格需求下限选取（D7 至少 5 篇表格文档）",
            "Dev / Hidden / Regression 各含一组真实版本对（同簇 old_version + new_version 文档）",
            "Regression 额外 4 篇优先同簇兄弟文档与表格/补充材料，形成跨文档组、同域相似文档与干扰素材",
            "文档级隔离：Dev / Regression / Hidden 三组 doc_id 互不重叠；其余 320 篇保留在检索 workspace 作为真实干扰",
        ],
        "splits": {
            "dev": {"documents": 16, "per_domain": 2, "doc_ids": [e["doc_id"] for e in all_entries if e["split"] == "dev"]},
            "regression": {"documents": 48, "per_domain": 6, "doc_ids": [e["doc_id"] for e in all_entries if e["split"] == "regression"]},
            "hidden": {"documents": 16, "per_domain": 2, "doc_ids": [e["doc_id"] for e in all_entries if e["split"] == "hidden"]},
        },
        "coverage": {
            "domains": {d: len(v["docs"]) for d, v in per_domain.items()},
            "formats": dict(Counter(e["format"] for e in all_entries)),
            "version_pairs_total": sum(len(v["version_pairs"]) for v in per_domain.values()),
            "cross_doc_groups": sorted({e["cluster"] for e in all_entries if e["cluster"] in per_domain[e["domain"]]["clusters"]}),
            "per_domain": per_domain,
        },
        "documents": sorted(all_entries, key=lambda x: x["doc_id"]),
    }
    OUT.write_text(json.dumps(selection, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[ok] selection written: {OUT} ({len(all_entries)} docs)")
    for d, info in per_domain.items():
        print(f"{d}: formats={info['formats']} clusters={info['clusters']} pairs={info['version_pairs']}")
        for split in ("dev", "hidden", "regression"):
            ids = info[split]
            detail = []
            for did in ids:
                e = next(x for x in all_entries if x["doc_id"] == did)
                detail.append(f"{did}({e['format']},{e['version_label']},{e['cluster']})")
            print(f"   {split:10}: {', '.join(detail)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
