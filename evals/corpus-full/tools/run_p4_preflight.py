#!/usr/bin/env python3
"""P4 出题前校验总检：validator strict 自测/冒烟 + 语料 v2 契约/QC/渲染 + 知识卡门。

产出：evals/artifacts/p4/p4-preflight-report.json
用法：
  python3 evals/corpus-full/tools/run_p4_preflight.py
"""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / "evals/corpus-full/tools"
SCHEMA = ROOT / "evals/schema"
sys.path.insert(0, str(TOOLS))
from validate_corpus_v2 import validate_corpus_doc, validate_ledger  # noqa: E402
from corpus_paths import DOMAINS, load_ledgers_list  # noqa: E402

PY = sys.executable
OUT = ROOT / "evals/artifacts/p4/p4-preflight-report.json"


def run(cmd: list[str]) -> tuple[int, str]:
    proc = subprocess.run(cmd, capture_output=True, text=True)
    return proc.returncode, (proc.stdout + proc.stderr)


def main() -> int:
    report: dict = {"generated_at": datetime.now(timezone.utc).isoformat(), "checks": {}}
    ok = True

    # 1) validator --self-test
    rc, out = run([PY, str(SCHEMA / "validate_questions_v3.py"), "--self-test"])
    report["checks"]["validator_self_test"] = {"rc": rc, "tail": out.strip().splitlines()[-3:]}
    ok &= rc == 0

    # 2) strict 冒烟（合法样例 + WARN 复核；0 ERROR / 0 未复核 WARN / 0 去重错误）
    qc_p = ROOT / "evals/artifacts/p4/strict-smoke-qc-report.json"
    dup_p = ROOT / "evals/artifacts/p4/strict-smoke-duplication-report.json"
    rc, out = run([
        PY, str(SCHEMA / "validate_questions_v3.py"),
        "--datasets-root", str(SCHEMA / "samples/v3/fixture-corpus"),
        "--knowledge-dir", str(SCHEMA / "samples/v3/fixture-knowledge"),
        "--t7-report", str(SCHEMA / "samples/v3/t7-negative-check.json"),
        "--warnings-review", str(SCHEMA / "samples/v3/strict-smoke-warnings-review.json"),
        "--qc-report", str(qc_p), "--duplication-report", str(dup_p), "--strict",
        str(SCHEMA / "samples/v3/strict-smoke.jsonl"),
    ])
    qc = json.loads(qc_p.read_text(encoding="utf-8")) if qc_p.exists() else {}
    dup = json.loads(dup_p.read_text(encoding="utf-8")) if dup_p.exists() else {}
    strict_ok = (rc == 0 and qc.get("summary", {}).get("strict_ok") is True
                 and dup.get("summary", {}).get("errors_total") == 0
                 and dup.get("summary", {}).get("warnings_unreviewed") == 0)
    report["checks"]["validator_strict_smoke"] = {
        "rc": rc, "strict_ok": strict_ok,
        "qc_summary": qc.get("summary"), "dup_summary": dup.get("summary"),
    }
    ok &= strict_ok

    # 3) 语料 v2 契约：80 份账本 + 400 篇最终生成 JSON
    ledgers = load_ledgers_list()
    ledger_errors = []
    ledger_map = {}
    for ledger in ledgers:
        errs = validate_ledger(ledger)
        if errs:
            ledger_errors.append({"cluster_id": ledger.get("cluster_id"), "errors": errs[:5]})
        for d in ledger.get("documents", []):
            ledger_map[d["doc_id"]] = ledger
    manifest = json.loads((ROOT / "evals/corpus-full/manifest.json").read_text(encoding="utf-8"))
    doc_errors = []
    for d in manifest["docs"]:
        did = d["id"]
        p = ROOT / f"evals/artifacts/corpus-v2/{d['domain'].lower()}/generated/{did}.json"
        if not p.exists():
            doc_errors.append({"doc_id": did, "errors": ["missing_generated"]})
            continue
        issues = validate_corpus_doc(json.loads(p.read_text(encoding="utf-8")), ledger_map.get(did))
        if issues:
            doc_errors.append({"doc_id": did, "errors": [i["code"] for i in issues[:5]]})
    report["checks"]["corpus_v2_contract"] = {
        "ledgers_total": len(ledgers), "ledger_errors": len(ledger_errors),
        "docs_total": len(manifest["docs"]), "doc_errors": len(doc_errors),
        "sample_errors": (ledger_errors + doc_errors)[:5],
    }
    ok &= not ledger_errors and not doc_errors

    # 4) 程序 QC 报告（8 领域 0 ERROR）与 check_corpus 全量自检
    qc_errors = {}
    for dom in DOMAINS:
        p = ROOT / f"evals/artifacts/corpus-v2/{dom.lower()}/qc/program-check-report.json"
        qc_errors[dom] = json.loads(p.read_text(encoding="utf-8")).get("errors_total") if p.exists() else None
    rc, out = run([PY, str(TOOLS / "check_corpus.py"), "--require-count", "400"])
    report["checks"]["corpus_v2_qc_and_render"] = {
        "program_qc_errors_by_domain": qc_errors,
        "check_corpus_rc": rc,
        "check_corpus_tail": out.strip().splitlines()[-2:],
    }
    ok &= rc == 0 and all(v == 0 for v in qc_errors.values())

    # 5) 知识卡门（check 0 ERROR；spotcheck 通过）与选样隔离
    kc = json.loads((ROOT / "evals/corpus-full/knowledge-check-report.json").read_text(encoding="utf-8"))
    ks = json.loads((ROOT / "evals/corpus-full/knowledge-spotcheck.json").read_text(encoding="utf-8"))
    sel = json.loads((ROOT / "evals/corpus-full/planning/formal-v3-selection.json").read_text(encoding="utf-8"))
    split_ids = {k: set(v["doc_ids"]) for k, v in sel["splits"].items()}
    disjoint = not (split_ids["dev"] & split_ids["regression"] or split_ids["dev"] & split_ids["hidden"]
                    or split_ids["regression"] & split_ids["hidden"])
    knowledge_ok = (
        kc.get("summary", {}).get("docs_ok") == 80
        and kc.get("summary", {}).get("errors_total") == 0
        and ks.get("result", {}).get("passed") is True
        and len(sel.get("documents", [])) == 80
        and disjoint
    )
    report["checks"]["knowledge_and_selection"] = {
        "knowledge_summary": kc.get("summary"),
        "spotcheck_result": ks.get("result"),
        "selection_docs": len(sel.get("documents", [])),
        "split_disjoint": disjoint,
    }
    ok &= knowledge_ok

    report["overall_ok"] = bool(ok)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "overall_ok": report["overall_ok"],
        "validator_self_test_rc": report["checks"]["validator_self_test"]["rc"],
        "validator_strict_smoke_ok": strict_ok,
        "ledgers": f"{len(ledgers)} errors={len(ledger_errors)}",
        "docs": f"{len(manifest['docs'])} errors={len(doc_errors)}",
        "check_corpus_rc": report["checks"]["corpus_v2_qc_and_render"]["check_corpus_rc"],
        "knowledge_ok": knowledge_ok,
    }, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
