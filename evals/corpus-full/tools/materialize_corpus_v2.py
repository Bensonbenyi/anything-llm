#!/usr/bin/env python3
"""P2 把通过契约校验的生成结果落盘为语料源文件 + manifest（供 build_files / check_corpus / 灌库使用）。

- Markdown/PDF/DOCX：content 写入 sources/<doc_id>.md
- XLSX：content.sheets 写入 sources/<doc_id>.json（带 title/subtitle/version/publisher）
- manifest.json：保留其它领域的既有条目，替换当前领域的条目
- 可选 --render 调用 build_files.py 生成成品文件

用法：
  python3 evals/corpus-full/tools/materialize_corpus_v2.py --domain D1 --render
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from validate_corpus_v2 import validate_corpus_doc  # noqa: E402
from corpus_paths import (  # noqa: E402
    CORPUS_DIR, generated_dir, load_ledgers as _load_ledgers, specs_path,
)


def load_ledgers(domain: str | None = None) -> dict[str, dict]:
    return _load_ledgers(domain)


def main() -> int:
    parser = argparse.ArgumentParser(description="落盘语料 v2 源文件与 manifest")
    parser.add_argument("--domain", default="D1")
    parser.add_argument("--specs", default="")
    parser.add_argument("--generated-dir", default="")
    parser.add_argument("--corpus-dir", default=str(CORPUS_DIR))
    parser.add_argument("--render", action="store_true")
    args = parser.parse_args()

    domain = args.domain.upper()
    corpus_dir = Path(args.corpus_dir)
    specs_file = Path(args.specs) if args.specs else specs_path(domain)
    specs = json.loads(specs_file.read_text(encoding="utf-8"))["docs"]
    specs = [s for s in specs if s["domain"] == domain]
    ledgers = load_ledgers(domain)
    gen_dir = Path(args.generated_dir) if args.generated_dir else generated_dir(domain)
    (corpus_dir / "sources").mkdir(parents=True, exist_ok=True)

    errors = []
    entries = []
    materialized_log = []
    for spec in specs:
        doc_id = spec["doc_id"]
        gen_path = gen_dir / f"{doc_id}.json"
        if not gen_path.exists():
            errors.append(f"{doc_id}: 缺少生成结果 {gen_path}")
            continue
        doc = json.loads(gen_path.read_text(encoding="utf-8"))
        ledger = ledgers.get(doc_id)
        if ledger is None:
            errors.append(f"{doc_id}: 找不到所属 ledger")
            continue
        issues = validate_corpus_doc(doc, ledger)
        if issues:
            errors.append(f"{doc_id}: 契约校验失败 {[i['code'] for i in issues]}")
            continue
        meta = doc["metadata"]
        fmt = doc["format"]
        disclaimer = meta["fictional_disclaimer"]
        prepended = False
        if fmt == "xlsx":
            content = doc["content"]
            source_payload = {
                "title": meta["title"],
                "subtitle": f"虚构声明：{disclaimer}",
                "version": meta["version"],
                "publisher": meta.get("doc_number", ""),
                "sheets": content["sheets"],
            }
            source_rel = f"sources/{doc_id}.json"
            (corpus_dir / source_rel).write_text(
                json.dumps(source_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
        else:
            text = doc["content"]
            if "虚构" not in text:
                text = f"> **虚构声明**：{disclaimer}\n\n{text}"
                prepended = True
            source_rel = f"sources/{doc_id}.md"
            (corpus_dir / source_rel).write_text(text.rstrip() + "\n", encoding="utf-8")
        output_rel = f"files/{doc_id}.{fmt}"
        entries.append({
            "id": doc_id,
            "domain": meta["domain"],
            "format": fmt,
            "title": meta["title"],
            "sub_domain": meta["sub_domain"],
            "version": meta["version"],
            "role": spec.get("role", ""),
            "doc_number": meta.get("doc_number", ""),
            "source": source_rel,
            "output": output_rel,
            "l_primary": "L1",
            "l_layers": ["L1", "L2", "L3"],
        })
        materialized_log.append({"doc_id": doc_id, "prepended_disclaimer": prepended})

    if errors:
        print("[FAIL] materialize errors:")
        for e in errors:
            print("  -", e)
        return 1

    manifest_path = corpus_dir / "manifest.json"
    existing_docs = []
    if manifest_path.exists():
        try:
            existing = json.loads(manifest_path.read_text(encoding="utf-8"))
            existing_docs = [d for d in existing.get("docs", []) if d.get("domain") != args.domain]
        except (OSError, json.JSONDecodeError):
            existing_docs = []
    existing_segments = []
    if manifest_path.exists():
        try:
            existing_segments = json.loads(manifest_path.read_text(encoding="utf-8")).get("segments", [])
        except (OSError, json.JSONDecodeError):
            existing_segments = []
    segments = {seg for seg in existing_segments if seg not in ("other", f"{domain}-trial", domain)}
    if "D1-trial" in segments:
        segments.discard("D1-trial")
        segments.add("D1")
    segments.add(domain)
    manifest = {
        "corpus": "corpus-full-v2",
        "corpus_version": "v2",
        "segments": sorted(segments),
        "docs": sorted(existing_docs + entries, key=lambda d: d["id"]),
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (gen_dir / "materialize-report.json").write_text(
        json.dumps({"domain": domain, "docs": len(entries), "prepended_disclaimer": [m for m in materialized_log if m["prepended_disclaimer"]]}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"[ok] materialized {len(entries)} docs -> {manifest_path.relative_to(ROOT)}")

    if args.render:
        cmd = [sys.executable, str(Path(__file__).resolve().parent / "build_files.py")]
        only = ",".join(e["id"] for e in entries)
        cmd += ["--only", only]
        print("[render]", " ".join(cmd))
        proc = subprocess.run(cmd)
        if proc.returncode != 0:
            return proc.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
