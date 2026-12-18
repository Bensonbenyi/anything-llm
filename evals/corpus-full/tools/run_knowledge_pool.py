#!/usr/bin/env python3
"""P3 知识卡并发抽取池：按 formal-v3-selection.json 的 80 篇逐篇调用 extract_knowledge.py。

每篇一个子进程 + 独立日志文件（artifacts/corpus-v2/p3/extract-logs/<doc_id>.json），
结束后合并为 evals/corpus-full/knowledge-extract-log.json。

用法：
  python3 evals/corpus-full/tools/run_knowledge_pool.py --workers 10
  python3 evals/corpus-full/tools/run_knowledge_pool.py --workers 10 --resume
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
from corpus_paths import load_specs  # noqa: E402

PY = sys.executable
SELECTION = ROOT / "evals/corpus-full/planning/formal-v3-selection.json"
KNOWLEDGE_DIR = ROOT / "evals/corpus-full/knowledge"
LOG_DIR = ROOT / "evals/artifacts/corpus-v2/p3/extract-logs"
MERGED_LOG = ROOT / "evals/corpus-full/knowledge-extract-log.json"
CACHE_DIR = ROOT / "evals/artifacts/v3-p3-cache"


def run_doc(doc_id: str, batch_size: int, resume: bool) -> tuple[str, int, str]:
    card_path = KNOWLEDGE_DIR / f"{doc_id}.json"
    log_path = LOG_DIR / f"{doc_id}.json"
    if resume and card_path.exists() and log_path.exists():
        try:
            log = json.loads(log_path.read_text(encoding="utf-8"))
            if any(d.get("doc_id") == doc_id and d.get("status") == "ok" for d in log.get("docs", [])):
                return doc_id, 0, "skipped"
        except Exception:  # noqa: BLE001
            pass
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    cmd = [
        PY, str(TOOLS / "extract_knowledge.py"),
        "--doc", doc_id,
        "--selection", str(SELECTION),
        "--batch-size", str(batch_size),
        "--max-tokens", "16384",
        "--max-retries", "2",
        "--output-dir", str(KNOWLEDGE_DIR),
        "--log", str(log_path),
        "--cache-dir", str(CACHE_DIR),
    ]
    out_path = LOG_DIR / f"{doc_id}.out.log"
    with out_path.open("w", encoding="utf-8") as fh:
        proc = subprocess.run(cmd, stdout=fh, stderr=subprocess.STDOUT)
    return doc_id, proc.returncode, "ok" if proc.returncode == 0 else "failed"


def merge_logs(doc_ids: list[str]) -> dict:
    calls = []
    docs = []
    for did in sorted(doc_ids):
        p = LOG_DIR / f"{did}.json"
        if not p.exists():
            docs.append({"doc_id": did, "status": "missing_log", "claims": 0, "errors": ["missing log"]})
            continue
        try:
            log = json.loads(p.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            docs.append({"doc_id": did, "status": "bad_log", "claims": 0, "errors": [str(exc)]})
            continue
        calls.extend(log.get("calls", []))
        for d in log.get("docs", []):
            docs.append(d)
    total_tokens = sum(((c.get("usage") or {}).get("total_tokens") or 0) for c in calls)
    merged = {
        "started_at": min((json.loads((LOG_DIR / f"{d}.json").read_text(encoding="utf-8")).get("started_at", "")
                           for d in doc_ids if (LOG_DIR / f"{d}.json").exists()), default=None),
        "finished_at": max((json.loads((LOG_DIR / f"{d}.json").read_text(encoding="utf-8")).get("finished_at", "")
                            for d in doc_ids if (LOG_DIR / f"{d}.json").exists()), default=None),
        "model": "glm-5.3-flash",
        "temperature": 1.0,
        "reasoning_effort": "low",
        "batch_size": 3,
        "max_tokens": 16384,
        "prompt": "evals/corpus-full/prompts/doc-knowledge-extract.v1.md",
        "selection": "evals/corpus-full/planning/formal-v3-selection.json",
        "calls": calls,
        "docs": sorted(docs, key=lambda x: x.get("doc_id", "")),
        "summary": {
            "docs_total": len(doc_ids),
            "docs_ok": sum(1 for d in docs if d.get("status") == "ok"),
            "calls_total": len(calls),
            "calls_ok": sum(1 for c in calls if c.get("status") == "ok"),
            "retries": sum(max(0, c.get("attempts", 1) - 1) for c in calls),
            "total_tokens": total_tokens,
            "claims_total": sum(d.get("claims", 0) for d in docs),
        },
    }
    MERGED_LOG.write_text(json.dumps(merged, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return merged["summary"]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=10)
    parser.add_argument("--batch-size", type=int, default=3)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--only", default="", help="逗号分隔 doc_id，仅抽指定篇")
    args = parser.parse_args()
    selection = json.loads(SELECTION.read_text(encoding="utf-8"))
    doc_ids = [d["doc_id"] for d in selection["documents"]]
    if args.only:
        wanted = {x.strip() for x in args.only.split(",") if x.strip()}
        doc_ids = [d for d in doc_ids if d in wanted]
    KNOWLEDGE_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    started = time.time()
    results = []
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futs = {pool.submit(run_doc, did, args.batch_size, args.resume): did for did in doc_ids}
        for fut in as_completed(futs):
            did, rc, status = fut.result()
            results.append({"doc_id": did, "rc": rc, "status": status})
            print(f"[pool] {did} rc={rc} {status} (elapsed {time.time()-started:.0f}s, done {len(results)}/{len(doc_ids)})", flush=True)
    if not args.only:
        summary = merge_logs([d["doc_id"] for d in selection["documents"]])
    else:
        summary = {"partial_only": args.only}
    failed = [r for r in results if r["rc"] != 0]
    print(json.dumps({"failed": failed, "summary": summary, "wall_s": round(time.time() - started, 1)}, ensure_ascii=False, indent=2))
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
