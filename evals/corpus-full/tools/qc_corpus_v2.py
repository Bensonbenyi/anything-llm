#!/usr/bin/env python3
"""P2 语料库 v2 程序质检（跨文档门：重复/实体冲突/内容一致性/合规/数字落文）。

依赖输入（支持 D1–D8）：
  - evals/corpus-full/ledgers/d<N>-c*.json
  - evals/artifacts/corpus-v2/d<N>/doc-specs.json
  - evals/artifacts/corpus-v2/d<N>/generated/<doc_id>.json
  - evals/corpus-full/sources/<doc_id>.{md,json}（可选，用于声明/长度核对）

输出：evals/artifacts/corpus-v2/d<N>/qc/program-check-report.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from corpus_v2_checks import (  # noqa: E402
    content_text, numbers_in_text, value_in_text,
)
from corpus_paths import (  # noqa: E402
    CORPUS_DIR, generated_dir, load_ledgers_list, qc_dir, specs_path,
)

PUNCT_RE = re.compile(r"[\s#>*\-_`|:：;；,，。.!！?？\"'“”‘’（）()\[\]【】、…·]+")


def norm_text(text: str) -> str:
    return PUNCT_RE.sub("", text or "").lower()


def load_ledgers(domain: str | None = None) -> list[dict]:
    return load_ledgers_list(domain)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--domain", default="D1")
    parser.add_argument("--specs", default="")
    parser.add_argument("--generated-dir", default="")
    parser.add_argument("--out", default="")
    args = parser.parse_args()

    domain = args.domain.upper()
    specs_file = Path(args.specs) if args.specs else specs_path(domain)
    gen_dir = Path(args.generated_dir) if args.generated_dir else generated_dir(domain)
    out_file = Path(args.out) if args.out else qc_dir(domain) / "program-check-report.json"
    specs = json.loads(specs_file.read_text(encoding="utf-8"))["docs"]
    specs = [s for s in specs if s.get("domain") == domain]
    ledgers = load_ledgers(domain)
    ledger_by_doc = {}
    for ld in ledgers:
        for d in ld.get("documents", []):
            ledger_by_doc[d["doc_id"]] = ld
    docs = {}
    errors = []
    warnings = []

    for spec in specs:
        did = spec["doc_id"]
        p = gen_dir / f"{did}.json"
        if not p.exists():
            errors.append({"code": "missing_doc", "doc_id": did, "message": "缺少生成结果"})
            continue
        docs[did] = json.loads(p.read_text(encoding="utf-8"))

    # 1) 跨簇实体冲突（canonical / legal / aliases / 文档编号）
    canonical_owner = {}
    legal_owner = {}
    alias_owner = {}
    for ledger in ledgers:
        cid = ledger["cluster_id"]
        for ent in ledger.get("entities", []):
            name = ent.get("canonical_name", "")
            if name in canonical_owner and canonical_owner[name] != cid:
                errors.append({"code": "cross_cluster_entity_conflict", "message": f"canonical_name {name} 跨簇重复: {canonical_owner[name]} / {cid}"})
            canonical_owner[name] = cid
            legal = ent.get("legal_name") or ""
            if legal:
                if legal in legal_owner and legal_owner[legal] != cid:
                    errors.append({"code": "cross_cluster_legal_conflict", "message": f"legal_name {legal} 跨簇重复: {legal_owner[legal]} / {cid}"})
                legal_owner[legal] = cid
            for alias in ent.get("aliases") or []:
                if alias in alias_owner and alias_owner[alias] != cid:
                    errors.append({"code": "cross_cluster_alias_conflict", "message": f"alias {alias} 跨簇重复: {alias_owner[alias]} / {cid}"})
                alias_owner[alias] = cid

    doc_number_owner = {}
    for did, d in docs.items():
        dn = (d.get("metadata") or {}).get("doc_number", "")
        if dn in doc_number_owner and doc_number_owner[dn] != did:
            errors.append({"code": "duplicate_doc_number", "doc_id": did, "message": f"doc_number {dn} 与 {doc_number_owner[dn]} 重复"})
        doc_number_owner[dn] = did
        if dn == did:
            warnings.append({"code": "doc_number_equals_doc_id", "doc_id": did, "message": "doc_number 直接使用了 doc_id（不违规，但编号形态偏弱）"})

    # 2) 归一化完全重复
    hashes = defaultdict(list)
    texts = {}
    for did, d in docs.items():
        txt = content_text(d)
        texts[did] = txt
        h = hashlib.sha256(norm_text(txt).encode("utf-8")).hexdigest()
        hashes[h].append(did)
    for h, ids in hashes.items():
        if len(ids) > 1:
            errors.append({"code": "duplicate_document", "doc_ids": ids, "message": "归一化后完全重复"})

    # 3) 长行重复率（>=20 字非标题长行；排除虚构声明/通用元信息）
    long_lines = {}
    for did, txt in texts.items():
        lines = []
        for raw in txt.splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "虚构" in line or "免责声明" in line:
                continue
            norm = norm_text(line)
            if len(norm) >= 20:
                lines.append(norm)
        long_lines[did] = set(lines)
    for a in long_lines:
        others = set().union(*(v for k, v in long_lines.items() if k != a))
        if not long_lines[a]:
            continue
        shared = long_lines[a] & others
        ratio = len(shared) / len(long_lines[a])
        if ratio > 0.35:
            errors.append({"code": "long_line_duplicate_rate", "doc_id": a, "message": f"与其他文档共享长行比例 {ratio:.2f} > 0.35"})

    # 4) 内容合规/声明/数字落文/版本变更落文
    for did, d in docs.items():
        txt = content_text(d)
        norm = norm_text(txt)
        if "虚构" not in txt:
            errors.append({"code": "disclaimer_missing_in_content", "doc_id": did, "message": "正文未包含虚构声明"})
        # 数字/数值落文（兼容中文数字/月份补零/常见单位别名）
        for item in d.get("numeric_facts_used") or []:
            val = str(item.get("value_text_used", ""))
            missing = numbers_in_text(txt, val)
            if missing:
                errors.append({"code": "numeric_value_not_in_content", "doc_id": did, "message": f"numeric_facts_used {item.get('fact_id')} 数值 {missing} 未出现在正文"})
        # 已声明的版本变更：old/new 均未出现才 ERROR；只缺一侧记为 WARN
        for item in d.get("version_changes_used") or []:
            old_ok = value_in_text(txt, item.get("old_value"))
            new_ok = value_in_text(txt, item.get("new_value"))
            if not old_ok and not new_ok:
                errors.append({"code": "version_change_not_in_content", "doc_id": did, "message": f"{item.get('change_id')} 新旧值均未出现在正文"})
            elif not old_ok or not new_ok:
                warnings.append({"code": "version_change_one_side_missing", "doc_id": did, "message": f"{item.get('change_id')} 仅出现 old/new 之一（old_ok={old_ok}, new_ok={new_ok}）"})
        # 实体使用名称检查（entities_used 非空且 name 出现）
        for item in d.get("entities_used") or []:
            name = norm_text(str(item.get("name_used", "")))
            if name and name not in norm:
                warnings.append({"code": "entity_name_not_in_content", "doc_id": did, "message": f"entities_used name_used {item.get('name_used')!r} 未在正文出现"})

    report = {
        "report_type": "corpus-v2-program-qc",
        "domain": domain,
        "docs_total": len(specs),
        "docs_found": len(docs),
        "errors_total": len(errors),
        "warnings_total": len(warnings),
        "errors": errors,
        "warnings": warnings,
    }
    out = out_file
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"program QC: docs={len(docs)}/{len(specs)} errors={len(errors)} warnings={len(warnings)} -> {out}")
    for e in errors[:20]:
        print("  -", e)
    return 0 if not errors and len(docs) == len(specs) else 1


if __name__ == "__main__":
    raise SystemExit(main())
