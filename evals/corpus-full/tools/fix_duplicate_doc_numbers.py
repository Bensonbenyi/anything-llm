#!/usr/bin/env python3
"""确定性修复重复 doc_number：保留先出现的篇目编号，后续篇目追加版本/序号后缀并同步替换正文。

用法：
  python3 evals/corpus-full/tools/fix_duplicate_doc_numbers.py --domain D2
  python3 evals/corpus-full/tools/fix_duplicate_doc_numbers.py --all
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from corpus_paths import DOMAINS, generated_dir, load_ledgers, qc_dir, specs_path  # noqa: E402
from validate_corpus_v2 import validate_corpus_doc  # noqa: E402


def sanitize_suffix(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "", str(text or "")).upper() or "B"


def replace_in_content(doc: dict, old: str, new: str) -> int:
    """同步替换元信息之外的正文/表格中出现次数。"""
    count = 0
    content = doc.get("content")
    if isinstance(content, str):
        count = content.count(old)
        doc["content"] = content.replace(old, new)
    elif isinstance(content, dict):
        for sheet in content.get("sheets", []):
            for row in sheet.get("rows", []):
                for i, cell in enumerate(row):
                    if isinstance(cell, str) and old in cell:
                        count += cell.count(old)
                        row[i] = cell.replace(old, new)
    return count


def fix_domain(domain: str) -> dict:
    gen_dir = generated_dir(domain)
    ledgers = load_ledgers(domain)
    specs = json.loads(specs_path(domain).read_text(encoding="utf-8"))["docs"]
    docs: dict[str, dict] = {}
    for sp in specs:
        p = gen_dir / f"{sp['doc_id']}.json"
        if p.exists():
            docs[sp["doc_id"]] = json.loads(p.read_text(encoding="utf-8"))
    # 收集全局已用编号（跨域也一起避开）
    used: set[str] = set()
    all_paths = []
    for d in DOMAINS:
        pdir = generated_dir(d)
        if d == domain or not pdir.exists():
            continue
        for p in sorted(pdir.glob("d[1-8]-[0-9][0-9][0-9].json")):
            try:
                obj = json.loads(p.read_text(encoding="utf-8"))
                dn = (obj.get("metadata") or {}).get("doc_number")
                if isinstance(dn, str) and dn.strip():
                    used.add(dn.strip())
            except Exception:  # noqa: BLE001
                pass
    seen: dict[str, str] = {}
    fixes = []
    for did in sorted(docs):
        doc = docs[did]
        backup = gen_dir / f"{did}.before-docnum-fix.json"
        # 若此前按旧策略改过正文，先恢复原始正文，避免把协议编号当成文档编号篡改
        if backup.exists():
            orig = json.loads(backup.read_text(encoding="utf-8"))
            doc["content"] = orig["content"]
        cur_dn = str((doc.get("metadata") or {}).get("doc_number", "")).strip()
        if not cur_dn:
            continue
        # 已修复过的文档：metadata.doc_number == doc_id 时直接视为已占用
        if cur_dn not in seen and cur_dn not in used:
            seen[cur_dn] = did
            used.add(cur_dn)
            continue
        if cur_dn == did and did not in seen:
            seen[cur_dn] = did
            used.add(cur_dn)
            continue
        owner = seen.get(cur_dn, "existing")
        candidate = did
        idx = 2
        while candidate in used or candidate in seen:
            candidate = f"{did}-{idx}"
            idx += 1
        if not backup.exists():
            backup.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        # 只改 metadata.doc_number（文档级唯一标识），保持正文中的协议/合同编号实体不变
        doc["metadata"]["doc_number"] = candidate
        issues = validate_corpus_doc(doc, ledgers.get(did))
        if issues:
            doc["metadata"]["doc_number"] = cur_dn
            fixes.append({"doc_id": did, "status": "skipped_validation_failed", "errors": [i["code"] for i in issues]})
            continue
        (gen_dir / f"{did}.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        used.add(candidate)
        seen[candidate] = did
        fixes.append({"doc_id": did, "old_doc_number": cur_dn, "new_doc_number": candidate,
                      "duplicate_of": owner, "content_replacements": 0, "status": "fixed"})
    out = qc_dir(domain) / "doc-number-fix-log.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = {"domain": domain, "fixes": fixes}
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[{domain}] doc_number fixes: {sum(1 for f in fixes if f['status']=='fixed')} (issues: {sum(1 for f in fixes if f['status']!='fixed')})")
    return payload


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--domain", default="")
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args()
    domains = DOMAINS if args.all else [args.domain.upper()]
    if not domains or not domains[0]:
        raise SystemExit("请指定 --domain 或 --all")
    bad = False
    for d in domains:
        if not generated_dir(d).exists():
            continue
        res = fix_domain(d)
        if any(f["status"] != "fixed" for f in res["fixes"]):
            bad = True
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
