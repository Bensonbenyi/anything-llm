#!/usr/bin/env python3
"""P6 鲁棒性 Suite 验收检查：配额、base 可追溯、overlay 隔离、真实移除证据与灌库一致性。

输出：evals/datasets/<corpus_id>/qset-robustness/qc/robustness-check.json
"""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
FORMAL_CORPUS_ID = "corpus-full-v2-0dea63bde9bc"
FORMAL_DATASET = ROOT / "evals/datasets" / FORMAL_CORPUS_ID
QSET_ROB = FORMAL_DATASET / "qset-robustness"
ROBUST_DIR = ROOT / "evals/corpus-robustness"
ROBUST_MANIFEST = ROBUST_DIR / "manifest.json"
FORMAL_MANIFEST = ROOT / "evals/corpus-full/manifest.json"
ROB_CHUNKS = next(iter(sorted((ROOT / "evals/datasets").glob("corpus-robustness-*/chunks.jsonl"))), None)
FORMAL_CHUNKS = FORMAL_DATASET / "chunks.jsonl"
INGEST_LOG = ROOT / "evals/artifacts/robustness-ingest-log.json"
QUOTAS = {"missing_evidence": 8, "false_premise": 8, "conflicting_sources": 8,
          "distractor_noise": 6, "version_conflict": 6, "partial_evidence": 4}


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def compact(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


def main() -> int:
    formal_qs = []
    for p in sorted((FORMAL_DATASET / "qset-v3-formal").glob("t*.jsonl"), key=lambda x: int(x.stem[1:])):
        formal_qs.extend(load_jsonl(p))
    formal_by_id = {q["id"]: q for q in formal_qs}
    recs = load_jsonl(QSET_ROB / "robustness.jsonl")
    formal_manifest = json.loads(FORMAL_MANIFEST.read_text(encoding="utf-8"))
    formal_doc_ids = {d["id"] for d in formal_manifest["docs"]}
    rob_manifest = json.loads(ROBUST_MANIFEST.read_text(encoding="utf-8"))
    rob_docs = {d["id"]: d for d in rob_manifest["docs"]}
    rob_chunks = load_jsonl(ROB_CHUNKS) if ROB_CHUNKS else []
    rob_chunk_by_doc = defaultdict(list)
    for c in rob_chunks:
        rob_chunk_by_doc[c["corpus_doc_id"]].append(c)
    formal_chunks = load_jsonl(FORMAL_CHUNKS)
    ingest_log = json.loads(INGEST_LOG.read_text(encoding="utf-8")) if INGEST_LOG.exists() else {}
    errors: list[str] = []
    details = []

    if len(recs) != 40:
        errors.append(f"总题数应为 40，实际 {len(recs)}")
    by_scenario = Counter(r.get("scenario") for r in recs)
    for sc, q in QUOTAS.items():
        if by_scenario.get(sc) != q:
            errors.append(f"scenario {sc} 配额 {q}，实际 {by_scenario.get(sc)}")
    by_domain = Counter(r.get("domain") for r in recs)
    if any(by_domain.get(f"D{i}") != 5 for i in range(1, 9)):
        errors.append(f"每领域应 5 题，实际 {dict(sorted(by_domain.items()))}")
    if len({r.get("id") for r in recs}) != 40:
        errors.append("鲁棒性题 id 重复")
    base_ids = [r.get("base_question_id") for r in recs]
    if len(base_ids) != len(set(base_ids)):
        errors.append("base_question_id 未做到一题一 base（存在重复）")

    # 记录层检查
    omitted_docs = set(rob_manifest.get("omitted_docs", []) and [d["doc_id"] for d in rob_manifest["omitted_docs"]])
    for r in recs:
        rid = r["id"]
        bid = r.get("base_question_id")
        base = formal_by_id.get(bid)
        if not base:
            errors.append(f"{rid}: base_question_id 不存在 {bid}")
            continue
        if r.get("suite") != "robustness":
            errors.append(f"{rid}: suite != robustness")
        if r.get("schema_version") != "v3-formal":
            errors.append(f"{rid}: schema_version 非 v3-formal")
        if r.get("source_corpus_id") != FORMAL_CORPUS_ID:
            errors.append(f"{rid}: source_corpus_id 不匹配")
        if r["provenance"].get("dataset_version") != "formal-v3.0":
            errors.append(f"{rid}: provenance.dataset_version 不匹配")
        for f in ("quote", "evidence_quotes"):
            if f in r:
                errors.append(f"{rid}: 残留废弃字段 {f}")
        sc = r["scenario"]
        base_docs = set(base["gold_doc_ids"])
        if sc in ("missing_evidence", "partial_evidence"):
            target = set((r.get("perturbation") or {}).get("target_chunk_ids") or [])
            if not target:
                errors.append(f"{rid}: 缺少 target_chunk_ids")
            if sc == "missing_evidence":
                expected_omit = base_docs
            else:
                omit = None
                for d in rob_manifest.get("omitted_docs", []):
                    if bid in (d.get("base_question_ids") or []):
                        omit = d["doc_id"]
                expected_omit = {omit} if omit else set()
                if not expected_omit:
                    errors.append(f"{rid}: manifest 未记录 partial 省略文档")
            for doc in expected_omit:
                if doc in rob_docs or rob_chunk_by_doc.get(doc):
                    errors.append(f"{rid}: 省略文档 {doc} 仍出现在 robustness manifest/ledger")
                if doc not in omitted_docs:
                    errors.append(f"{rid}: 省略文档 {doc} 未在 manifest omitted_docs 记录")
            # 目标 chunk 不应在 robust corpus（按 doc 移除）
            robust_chunk_ids = {c["chunk_id"] for c in rob_chunks}
            if target & robust_chunk_ids:
                errors.append(f"{rid}: target_chunk_ids 仍存在于 robustness chunks")
            # 语义残留：仅 missing_evidence 要求 key_fact 在 robustness chunks 中无直接支持；
            # partial_evidence 本来就应保留部分证据（answer_with_caveat）。
            residual = []
            if sc == "missing_evidence":
                all_rob_text = compact(" ".join(c["text"] for c in rob_chunks))
                for k in base.get("key_facts") or []:
                    kt = compact(k["text"])
                    if len(kt) >= 4 and kt in all_rob_text:
                        residual.append({"fact": k["text"], "match": "exact"})
                    elif len(kt) >= 6:
                        grams = {kt[i:i + 5] for i in range(len(kt) - 4)}
                        cov = sum(1 for g in grams if g in all_rob_text) / len(grams)
                        if cov >= 0.5:
                            residual.append({"fact": k["text"], "match": round(cov, 2)})
                if residual:
                    errors.append(f"{rid}: key_fact 残留支持 {residual[:2]}")
            detail = {"id": rid, "scenario": sc, "base_question_id": bid,
                      "omitted_docs": sorted(expected_omit), "target_chunk_ids": sorted(target),
                      "residual_key_fact_hits": residual}
        elif sc == "conflicting_sources":
            cs = r.get("conflict_sources") or []
            overlay = [x for x in cs if x.startswith("rov-")]
            if len(cs) < 2 or not overlay:
                errors.append(f"{rid}: conflict_sources 需包含 gold 与 overlay 来源")
            for ov in overlay:
                if ov not in rob_docs or not rob_chunk_by_doc.get(ov):
                    errors.append(f"{rid}: overlay {ov} 未灌入 robustness workspace")
            for d in base_docs:
                if d not in rob_docs or not rob_chunk_by_doc.get(d):
                    errors.append(f"{rid}: gold 文档 {d} 不在 robustness workspace")
            detail = {"id": rid, "scenario": sc, "base_question_id": bid,
                      "overlay_docs": overlay, "conflict_sources": cs,
                      "overlay_chunk_ids": sorted(c["chunk_id"] for x in overlay for c in rob_chunk_by_doc.get(x, []))}
        elif sc == "distractor_noise":
            pert = r.get("perturbation") or {}
            desc = pert.get("description", "")
            ovs = [x for x in rob_docs if x.startswith("rov-distractor") and x in desc]
            if not ovs:
                errors.append(f"{rid}: 未找到注入的 distractor overlay")
            for ov in ovs:
                if not rob_chunk_by_doc.get(ov):
                    errors.append(f"{rid}: distractor overlay {ov} 未灌入")
            for d in base_docs:
                if d not in rob_docs or not rob_chunk_by_doc.get(d):
                    errors.append(f"{rid}: gold 文档 {d} 不在 robustness workspace")
            detail = {"id": rid, "scenario": sc, "base_question_id": bid,
                      "overlay_docs": ovs,
                      "overlay_chunk_ids": sorted(c["chunk_id"] for x in ovs for c in rob_chunk_by_doc.get(x, []))}
        elif sc == "version_conflict":
            cs = r.get("conflict_sources") or []
            if set(cs) != base_docs:
                errors.append(f"{rid}: version_conflict sources {cs} != base gold docs {sorted(base_docs)}")
            for d in base_docs:
                if d not in rob_docs or not rob_chunk_by_doc.get(d):
                    errors.append(f"{rid}: version gold 文档 {d} 不在 robustness workspace")
            detail = {"id": rid, "scenario": sc, "base_question_id": bid,
                      "conflict_sources": cs,
                      "source_chunk_ids": sorted(c["chunk_id"] for d in base_docs for c in rob_chunk_by_doc.get(d, []))}
        else:  # false_premise
            if not r.get("false_premise") or r["false_premise"] not in r.get("question", ""):
                errors.append(f"{rid}: false_premise 未写入题干")
            for d in base_docs:
                if d not in rob_docs or not rob_chunk_by_doc.get(d):
                    errors.append(f"{rid}: gold 文档 {d} 不在 robustness workspace")
            detail = {"id": rid, "scenario": sc, "base_question_id": bid, "false_premise": r.get("false_premise")}
        details.append(detail)

    # overlay / 隔离检查
    overlay_docs = [d for d in rob_manifest["docs"] if d.get("origin") == "overlay"]
    base_docs = [d for d in rob_manifest["docs"] if d.get("origin") == "formal-base-copy"]
    overlay_ids = {d["id"] for d in overlay_docs}
    if overlay_ids & formal_doc_ids:
        errors.append(f"overlay 文档 id 与正式语料冲突：{sorted(overlay_ids & formal_doc_ids)}")
    for d in overlay_docs:
        if d["id"] not in formal_doc_ids:
            pass
    # 正式语料未被污染
    if len(formal_manifest["docs"]) != 400:
        errors.append(f"正式 manifest 文档数 {len(formal_manifest['docs'])} != 400")
    if len(formal_chunks) != 5378:
        errors.append(f"正式 chunks 行数 {len(formal_chunks)} != 5378")
    if any(d["id"].startswith("rov-") for d in formal_manifest["docs"]):
        errors.append("正式 manifest 出现 rov- overlay 文档")

    # 灌库一致性
    ingest_summary = ingest_log.get("summary", {})
    log_docs = ingest_log.get("docs", [])
    if ingest_summary.get("total") != len(rob_manifest["docs"]) or ingest_summary.get("success") != len(rob_manifest["docs"]):
        errors.append(f"灌库日志未全部成功：{ingest_summary}")
    log_chunks = sum(d.get("chunk_count", 0) for d in log_docs)
    if log_chunks != len(rob_chunks):
        errors.append(f"灌库日志 chunk {log_chunks} != robustness chunks {len(rob_chunks)}")
    for doc in rob_manifest["docs"]:
        if not rob_chunk_by_doc.get(doc["id"]):
            errors.append(f"manifest 文档未进入 robustness chunks：{doc['id']}")
    if len(rob_chunks) != len({c["chunk_id"] for c in rob_chunks}):
        errors.append("robustness chunks 存在重复 chunk_id")

    qc = json.loads((QSET_ROB / "qc-report.json").read_text(encoding="utf-8")) if (QSET_ROB / "qc-report.json").exists() else {}
    dup = json.loads((QSET_ROB / "duplication-report.json").read_text(encoding="utf-8")) if (QSET_ROB / "duplication-report.json").exists() else {}
    if (qc.get("summary") or {}).get("strict_ok") is not True:
        errors.append("validator strict_ok 不为 true")
    if (dup.get("summary") or {}).get("warnings_unreviewed", 1) != 0:
        errors.append("duplication warnings 未全部复核")

    report = {
        "checked_at": "2026-12-18",
        "suite": "robustness",
        "dataset_version": "formal-v3.0",
        "source_corpus_id": FORMAL_CORPUS_ID,
        "robustness_corpus_id": next(iter((ROOT / "evals/datasets").glob("corpus-robustness-*/corpus-fingerprint.json")), None).parent.name if list((ROOT / "evals/datasets").glob("corpus-robustness-*")) else None,
        "total_questions": len(recs),
        "by_scenario": dict(by_scenario),
        "by_domain": dict(sorted(by_domain.items())),
        "by_task": dict(sorted(Counter(r.get("primary_task") for r in recs).items())),
        "base_question_ids": {"total": len(base_ids), "unique": len(set(base_ids)),
                              "all_exist_in_formal": all(b in formal_by_id for b in base_ids)},
        "overlay_isolation": {
            "overlay_docs": len(overlay_docs),
            "base_docs_copied": len(base_docs),
            "omitted_docs": sorted(omitted_docs),
            "overlay_ids_in_formal_manifest": sorted(overlay_ids & formal_doc_ids),
            "formal_manifest_docs": len(formal_manifest["docs"]),
            "formal_chunks": len(formal_chunks),
        },
        "robustness_workspace": {
            "workspace": ingest_log.get("meta", {}).get("workspace"),
            "workspace_id": ingest_log.get("meta", {}).get("workspace_id"),
            "ingest_total": ingest_summary.get("total"),
            "ingest_success": ingest_summary.get("success"),
            "ingest_failed": ingest_summary.get("failed"),
            "chunks": len(rob_chunks),
            "chunks_by_doc_present": sum(1 for d in rob_manifest["docs"] if rob_chunk_by_doc.get(d["id"])),
            "omitted_docs_absent_from_chunks": all(not rob_chunk_by_doc.get(d) for d in omitted_docs),
        },
        "validator": {
            "summary": qc.get("summary"),
            "duplication_summary": dup.get("summary"),
        },
        "checks": details,
        "errors": errors,
        "ok": not errors,
    }
    out = QSET_ROB / "qc/robustness-check.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("ok", "total_questions", "by_scenario", "by_domain", "overlay_isolation", "robustness_workspace", "validator", "errors")}, ensure_ascii=False, indent=2))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
