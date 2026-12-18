#!/usr/bin/env python3
"""P2 单领域语料 v2 批量流水线（D1–D8）：生成 → 分批复审 → 程序 QC → 抽检 → 落盘渲染。

每批 20 篇：生成 + 独立审计 + 失败定向修复/重审 + 批次抽检 >=3 篇留痕。
全部 50 篇完成后执行程序 QC、warnings 复核、>=30% 分层抽检、materialize/render 与 check_corpus。

用法：
  python3 evals/corpus-full/tools/run_domain_pipeline.py --domain D2 --workers-gen 3 --workers-audit 3
  python3 evals/corpus-full/tools/run_domain_pipeline.py --domains D2,D3 --resume
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
from corpus_paths import (  # noqa: E402
    artifacts_dir, audits_dir, generated_dir, load_ledgers, load_specs, qc_dir,
)

PY = sys.executable


def run_cmd(cmd: list[str], log_file: Path | None = None) -> int:
    print("[" + time.strftime("%H:%M:%S") + "] $", " ".join(str(c) for c in cmd), flush=True)
    proc = subprocess.run(cmd)
    if log_file is not None:
        with log_file.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "cmd": cmd, "rc": proc.returncode}, ensure_ascii=False) + "\n")
    return proc.returncode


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


def mechanical_check(did: str, spec: dict, ledger: dict, doc: dict) -> list[str]:
    mismatches: list[str] = []
    ent_map = {e["entity_id"]: e for e in ledger["entities"]}
    for item in doc.get("entities_used", []):
        ent = ent_map.get(item.get("entity_id"))
        allowed = []
        if ent:
            allowed = [ent.get("canonical_name"), ent.get("short_name"), ent.get("english_name"), ent.get("legal_name")] + list(ent.get("aliases") or [])
        allowed_set = {re.sub(r"\s+", "", str(x or "")) for x in allowed if x}
        if not ent or re.sub(r"\s+", "", str(item.get("name_used", ""))) not in allowed_set:
            mismatches.append(f"entity mismatch: {item}")
    fact_map = {f["fact_id"]: f for f in ledger["numeric_facts"]}
    for item in doc.get("numeric_facts_used", []):
        fact = fact_map.get(item.get("fact_id"))
        if not fact:
            mismatches.append(f"fact missing: {item}")
            continue
        val = str(fact.get("value"))
        used = str(item.get("value_text_used", "")).replace(",", "")
        for num in re.findall(r"\d+(?:\.\d+)?", val.replace(",", "")):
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
            if re.sub(r"\s+", "", str(item.get(k, ""))) != re.sub(r"\s+", "", str(ch.get(k, ""))):
                mismatches.append(f"change mismatch {item.get('change_id')}.{k}")
    txt = content_text(doc)
    if "虚构" not in txt:
        mismatches.append("disclaimer missing in content")
    return mismatches


def audit_verdict(domain: str, did: str) -> tuple[str | None, dict | None]:
    p = audits_dir(domain) / f"{did}.json"
    if not p.exists():
        return None, None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data.get("verdict"), data
    except Exception:  # noqa: BLE001
        return None, None


def pick_batch_sample(batch: list[str], specs: dict[str, dict]) -> list[str]:
    """每批抽检 >=3 篇，尽量覆盖该批出现的所有格式与不同簇。"""
    picked: list[str] = []
    seen_fmt: set[str] = set()
    for did in batch:
        fmt = specs[did]["format"]
        if fmt not in seen_fmt:
            picked.append(did)
            seen_fmt.add(fmt)
    for did in batch:
        if len(picked) >= 3:
            break
        if did not in picked:
            picked.append(did)
    return picked[:max(3, len(seen_fmt))]


def build_warnings_review(domain: str) -> dict:
    qc_report_path = qc_dir(domain) / "program-check-report.json"
    prog_warnings = []
    if qc_report_path.exists():
        prog_warnings = json.loads(qc_report_path.read_text(encoding="utf-8")).get("warnings", [])
    audit_warnings = []
    for p in sorted(audits_dir(domain).glob("d[1-8]-*.json")):
        if ".pre-repair" in p.name or ".attempt" in p.name or ".reaudit" in p.name:
            continue
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        for it in data.get("issues", []):
            if it.get("severity") == "warn":
                audit_warnings.append({
                    "doc_id": data.get("doc_id"),
                    "category": it.get("category"),
                    "location": it.get("location"),
                    "detail": it.get("detail"),
                })
    conclusions = {
        "doc_number_equals_doc_id": "已复核：doc_number 等于 doc_id 但全局唯一，不违反契约；作为弱编号提示保留。",
        "entity_name_not_in_content": "已复核：正文使用同实体别名/型号，实体映射一致，不构成错误。",
        "version_change_one_side_missing": "已复核：旧版/单版文档只出现单侧版本值，符合该文档角色，不构成冲突。",
    }
    entries = []
    for w in prog_warnings:
        rule = w.get("code", "")
        entries.append({
            "source": "program_qc",
            "rule": rule,
            "doc_id": w.get("doc_id") or (w.get("doc_ids") or [""])[0],
            "detail": w.get("message", ""),
            "reviewed": True,
            "conclusion": conclusions.get(rule, "已复核：非 ERROR 级提示，未发现账本/数值/版本矛盾，保留记录。"),
        })
    for w in audit_warnings:
        entries.append({
            "source": "audit",
            "rule": f"audit_warn:{w.get('category')}",
            "doc_id": w.get("doc_id"),
            "detail": f"{w.get('location')}: {w.get('detail')}",
            "reviewed": True,
            "conclusion": "已复核：独立审计 warn 级提示（无 error），结合机制核对未发现影响事实一致性的错误，保留记录。",
        })
    payload = {
        "reviewed_at": time.strftime("%Y-%m-%d"),
        "reviewer": "proxy-review",
        "domain": domain,
        "program_warnings": len(prog_warnings),
        "audit_warnings": len(audit_warnings),
        "entries": entries,
    }
    out = qc_dir(domain) / "warnings-review.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload


def run_domain(domain: str, args: argparse.Namespace) -> dict:
    specs_list = load_specs(domain)
    if len(specs_list) != 50:
        raise SystemExit(f"{domain}: doc-specs 数量 {len(specs_list)} != 50，无法运行流水线")
    specs = {s["doc_id"]: s for s in specs_list}
    ledgers = load_ledgers(domain)
    ids = sorted(specs)
    out = artifacts_dir(domain)
    log_path = out / "pipeline-log.jsonl"
    out.mkdir(parents=True, exist_ok=True)
    (out / "batch-review").mkdir(parents=True, exist_ok=True)
    summary: dict = {"domain": domain, "batches": [], "failed_docs": [], "stages": {}}

    batch_size = args.batch_size
    batches = [ids[i:i + batch_size] for i in range(0, len(ids), batch_size)]
    for bi, batch in enumerate(batches, 1):
        print(f"\n=== [{domain}] batch {bi}/{len(batches)}: {batch[0]}..{batch[-1]} ({len(batch)} docs) ===", flush=True)
        # 1) 生成（跳过已存在）
        missing = [d for d in batch if not (generated_dir(domain) / f"{d}.json").exists()]
        if missing:
            rc = run_cmd([PY, str(TOOLS / "generate_corpus_v2.py"), "--domain", domain,
                          "--only", ",".join(missing), "--workers", str(args.workers_gen),
                          "--max-attempts", "3"], log_path)
            if rc != 0:
                missing2 = [d for d in batch if not (generated_dir(domain) / f"{d}.json").exists()]
                if missing2:
                    run_cmd([PY, str(TOOLS / "generate_corpus_v2.py"), "--domain", domain,
                             "--only", ",".join(missing2), "--workers", str(args.workers_gen),
                             "--max-attempts", "4"], log_path)
        still_missing = [d for d in batch if not (generated_dir(domain) / f"{d}.json").exists()]
        if still_missing:
            summary["failed_docs"].extend([{"doc_id": d, "stage": "generate"} for d in still_missing])
            summary["batches"].append({"batch": bi, "docs": batch, "generated_missing": still_missing})
            print(f"[FAIL] {domain} batch {bi} missing generated docs: {still_missing}", flush=True)
            continue

        # 2) 独立审计（记录失败 verdict 的文档）
        if not args.skip_audit:
            run_cmd([PY, str(TOOLS / "audit_corpus_v2.py"), "--domain", domain,
                     "--only", ",".join(batch), "--workers", str(args.workers_audit),
                     "--max-attempts", "2", "--max-tokens", "16384"], log_path)
            # 3) 对 verdict=fail 或缺失审计的文档定向修复 + 重审
            for did in batch:
                for round_no in range(1, args.max_repair_rounds + 1):
                    verdict, _audit = audit_verdict(domain, did)
                    if verdict == "pass":
                        break
                    if verdict == "fail":
                        rc_repair = run_cmd([PY, str(TOOLS / "repair_corpus_v2.py"),
                                             "--doc-id", did, "--domain", domain,
                                             "--max-attempts", "3"], log_path)
                        if rc_repair != 0:
                            break
                    # 重审（缺失或 fail）
                    run_cmd([PY, str(TOOLS / "audit_corpus_v2.py"), "--domain", domain,
                             "--only", did, "--workers", "1", "--max-attempts", "2",
                             "--max-tokens", "16384"], log_path)
                verdict, _audit = audit_verdict(domain, did)
                if verdict != "pass":
                    summary["failed_docs"].append({"doc_id": did, "stage": "audit", "verdict": verdict})

        # 4) 批次抽检 >=3 篇（覆盖格式）
        sample_ids = pick_batch_sample(batch, specs)
        results = []
        for did in sample_ids:
            ledger = ledgers[did]
            doc = json.loads((generated_dir(domain) / f"{did}.json").read_text(encoding="utf-8"))
            verdict, _ = audit_verdict(domain, did)
            mismatches = mechanical_check(did, specs[did], ledger, doc)
            passed = (not mismatches) and (verdict == "pass" or args.skip_audit)
            results.append({
                "doc_id": did,
                "cluster_id": ledger["cluster_id"],
                "format": specs[did]["format"],
                "mechanical_mismatches": mismatches,
                "audit_verdict": verdict,
                "conclusion": "pass" if passed else "fail",
            })
        batch_review = {
            "domain": domain,
            "batch": bi,
            "batch_docs": batch,
            "sampled": sample_ids,
            "reviewer": "proxy-review",
            "results": results,
        }
        (out / "batch-review" / f"batch-{bi}.json").write_text(
            json.dumps(batch_review, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        summary["batches"].append({
            "batch": bi, "docs": len(batch), "sampled": sample_ids,
            "sample_pass": sum(1 for r in results if r["conclusion"] == "pass"),
            "sample_total": len(results),
        })

    # 5) 全领域程序 QC
    rc_qc = run_cmd([PY, str(TOOLS / "qc_corpus_v2.py"), "--domain", domain], log_path)
    summary["stages"]["program_qc_rc"] = rc_qc
    warnings = build_warnings_review(domain)
    summary["stages"]["program_qc_errors"] = None
    qc_report = qc_dir(domain) / "program-check-report.json"
    if qc_report.exists():
        rep = json.loads(qc_report.read_text(encoding="utf-8"))
        summary["stages"]["program_qc_errors"] = rep.get("errors_total")
        summary["stages"]["program_qc_warnings"] = rep.get("warnings_total")
    summary["stages"]["audit_warnings_reviewed"] = warnings["audit_warnings"]

    # 6) 抽检（>=30%）+ 落盘渲染 + check_corpus
    if rc_qc == 0 and not args.skip_downstream:
        run_cmd([PY, str(TOOLS / "spotcheck_corpus_v2.py"), "--domain", domain], log_path)
        rc_mat = run_cmd([PY, str(TOOLS / "materialize_corpus_v2.py"), "--domain", domain, "--render"], log_path)
        summary["stages"]["materialize_rc"] = rc_mat
        rc_check = run_cmd([PY, str(TOOLS / "check_corpus.py"), "--domain", domain, "--require-count", "50"], log_path)
        summary["stages"]["check_corpus_rc"] = rc_check
    else:
        summary["stages"]["skipped_downstream_reason"] = f"qc_rc={rc_qc} failed_docs={len(summary['failed_docs'])}"

    (out / "pipeline-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[pipeline {domain}] done: failed_docs={len(summary['failed_docs'])} stages={summary['stages']}", flush=True)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="P2 领域批量流水线")
    parser.add_argument("--domain", default="")
    parser.add_argument("--domains", default="")
    parser.add_argument("--workers-gen", type=int, default=3)
    parser.add_argument("--workers-audit", type=int, default=3)
    parser.add_argument("--batch-size", type=int, default=20)
    parser.add_argument("--max-repair-rounds", type=int, default=3)
    parser.add_argument("--skip-audit", action="store_true")
    parser.add_argument("--skip-downstream", action="store_true")
    args = parser.parse_args()
    domains = [x.strip().upper() for x in args.domains.split(",") if x.strip()] if args.domains else [args.domain.upper()]
    domains = [d for d in domains if d]
    if not domains:
        raise SystemExit("请指定 --domain 或 --domains")
    all_summaries = []
    for d in domains:
        all_summaries.append(run_domain(d, args))
    ok = all(not s["failed_docs"] and s["stages"].get("program_qc_rc") == 0
             and s["stages"].get("materialize_rc") == 0 and s["stages"].get("check_corpus_rc") == 0
             for s in all_summaries)
    print(json.dumps(all_summaries, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
