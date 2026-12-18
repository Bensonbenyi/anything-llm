#!/usr/bin/env python3
"""领域收尾：程序 QC（必要时修复 doc_number 重复）→ warnings 复核 → 抽检 → 落盘渲染 → check_corpus。

用法：
  python3 evals/corpus-full/tools/finalize_domain_corpus.py --domain D2
  python3 evals/corpus-full/tools/finalize_domain_corpus.py --domains D2,D3
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
from corpus_paths import artifacts_dir, generated_dir, qc_dir, specs_path  # noqa: E402
from run_domain_pipeline import build_warnings_review  # noqa: E402

PY = sys.executable


def run(cmd: list[str]) -> int:
    print("[" + time.strftime("%H:%M:%S") + "] $", " ".join(str(c) for c in cmd), flush=True)
    return subprocess.run(cmd).returncode


def finalize(domain: str) -> dict:
    out = artifacts_dir(domain)
    specs = json.loads(specs_path(domain).read_text(encoding="utf-8"))["docs"]
    missing = [s["doc_id"] for s in specs if not (generated_dir(domain) / f"{s['doc_id']}.json").exists()]
    summary: dict = {"domain": domain, "missing_generated": missing}
    if missing:
        summary["status"] = "missing_generated"
        (out / "finalize-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"[{domain}] missing generated docs: {missing}")
        return summary

    rc = run([PY, str(TOOLS / "qc_corpus_v2.py"), "--domain", domain])
    report_path = qc_dir(domain) / "program-check-report.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    if rc != 0 and report.get("errors"):
        feh = [e for e in report["errors"] if isinstance(e, dict)]
        if all(e.get("code") == "duplicate_doc_number" for e in feh):
            run([PY, str(TOOLS / "fix_duplicate_doc_numbers.py"), "--domain", domain])
            rc = run([PY, str(TOOLS / "qc_corpus_v2.py"), "--domain", domain])
            report = json.loads(report_path.read_text(encoding="utf-8"))
    summary["program_qc_rc"] = rc
    summary["program_qc_errors"] = report.get("errors_total")
    summary["program_qc_error_codes"] = sorted({e.get("code") for e in report.get("errors", []) if isinstance(e, dict)})
    summary["program_qc_warnings"] = report.get("warnings_total")
    if rc != 0:
        summary["status"] = "qc_failed"
        (out / "finalize-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"[{domain}] QC failed: {summary['program_qc_error_codes']}")
        return summary

    warnings = build_warnings_review(domain)
    summary["audit_warnings_reviewed"] = warnings.get("audit_warnings", 0)
    run([PY, str(TOOLS / "spotcheck_corpus_v2.py"), "--domain", domain])
    rc_mat = run([PY, str(TOOLS / "materialize_corpus_v2.py"), "--domain", domain, "--render"])
    summary["materialize_rc"] = rc_mat
    rc_check = -1
    if rc_mat == 0:
        rc_check = run([PY, str(TOOLS / "check_corpus.py"), "--domain", domain, "--require-count", "50"])
    summary["check_corpus_rc"] = rc_check
    summary["status"] = "ok" if (rc_mat == 0 and rc_check == 0) else "finalize_failed"
    (out / "finalize-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[{domain}] finalize: {summary['status']}")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--domain", default="")
    parser.add_argument("--domains", default="")
    args = parser.parse_args()
    domains = [x.strip().upper() for x in args.domains.split(",")] if args.domains else [args.domain.upper()]
    domains = [d for d in domains if d]
    if not domains:
        raise SystemExit("请指定 --domain 或 --domains")
    res = [finalize(d) for d in domains]
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if all(r.get("status") == "ok" for r in res) else 1


if __name__ == "__main__":
    raise SystemExit(main())
