#!/usr/bin/env python3
"""批量修复缺失生成结果的篇目（调用 repair_contract_v2.py，按领域并发）。

用法：
  python3 evals/corpus-full/tools/fix_missing_docs.py --domains D3,D5 --workers 3
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
from corpus_paths import generated_dir, load_specs  # noqa: E402

PY = sys.executable


def missing_docs(domain: str) -> list[str]:
    specs = load_specs(domain)
    return [s["doc_id"] for s in specs if not (generated_dir(domain) / f"{s['doc_id']}.json").exists()]


def run_one(doc_id: str, domain: str, max_attempts: int) -> tuple[str, int]:
    proc = subprocess.run([PY, str(TOOLS / "repair_contract_v2.py"),
                           "--doc-id", doc_id, "--domain", domain,
                           "--max-attempts", str(max_attempts)])
    return doc_id, proc.returncode


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--domains", required=True)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--max-attempts", type=int, default=3)
    args = parser.parse_args()
    domains = [d.strip().upper() for d in args.domains.split(",") if d.strip()]
    for rnd in range(1, args.rounds + 1):
        work = []
        for d in domains:
            for did in missing_docs(d):
                work.append((d, did))
        if not work:
            break
        print(f"=== fix round {rnd}: {len(work)} missing docs ===", flush=True)
        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            futs = {pool.submit(run_one, did, d, args.max_attempts): (d, did) for d, did in work}
            for fut in as_completed(futs):
                did, rc = fut.result()
                print(f"[fix-missing] {did} rc={rc}", flush=True)
    remaining = {d: missing_docs(d) for d in domains}
    print(json.dumps({"remaining": remaining}, ensure_ascii=False, indent=2))
    return 0 if not any(remaining.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
