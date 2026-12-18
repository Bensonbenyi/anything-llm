#!/usr/bin/env python3
"""P3 知识卡分层抽检（>=30%，80 篇 → 24 篇）：全量结构/支撑复核 + LLM 辅助语义蕴含复核。

产出：
- evals/corpus-full/knowledge-spotcheck.json（含 totals / result / rejected_claims / samples）
- evals/artifacts/corpus-v2/p3/knowledge-spotcheck-review-pack.md（代理复核材料）

说明：本抽检为 proxy-review（程序机制核对 + LLM 辅助逐条蕴含复核 + 助手代理复核），
非人类双人标注；发现的真实错误会写入 rejected_claims 供出题阶段排除。
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))

from knowledge_schema import strip_document_metadata  # noqa: E402
from check_knowledge import check_card, load_chunks  # noqa: E402
from llm_client import LLMClient, LLMError, extract_json  # noqa: E402

CORPUS_ID = "corpus-full-v2-0dea63bde9bc"
SELECTION = ROOT / "evals/corpus-full/planning/formal-v3-selection.json"
KNOWLEDGE_DIR = ROOT / "evals/corpus-full/knowledge"
CHUNKS = ROOT / f"evals/datasets/{CORPUS_ID}/chunks.jsonl"
REPORT = ROOT / "evals/corpus-full/knowledge-spotcheck.json"
ART_DIR = ROOT / "evals/artifacts/corpus-v2/p3"
REVIEW_PACK = ART_DIR / "knowledge-spotcheck-review-pack.md"
CACHE_DIR = ROOT / "evals/artifacts/v3-p3-cache"


def choose_sample(selection: dict) -> list[dict]:
    docs = selection["documents"]
    by_domain: dict[str, dict[str, list[dict]]] = {}
    for d in docs:
        by_domain.setdefault(d["domain"], {}).setdefault(d["split"], []).append(d)
    domains = sorted(by_domain)
    chosen = []
    seen_doc = set()
    fmt_count: Counter = Counter()
    role_count: Counter = Counter()
    # 每领域选择 1 dev + 1 hidden + 1 regression；贪心覆盖格式与版本新旧角色
    for dom in domains:
        best_triple = None
        best_score = None
        for dd in by_domain[dom].get("dev", []):
            for dh in by_domain[dom].get("hidden", []):
                for dr in by_domain[dom].get("regression", []):
                    triple = [dd, dh, dr]
                    score = 0
                    local_fmt = Counter(fmt_count)
                    local_role = Counter(role_count)
                    for item in triple:
                        f = item["format"]
                        if local_fmt[f] == 0:
                            score += 100
                        score += 30 / (1 + local_fmt[f])
                        local_fmt[f] += 1
                        for role in item.get("roles", []):
                            if role in ("version_old", "version_new"):
                                if local_role[role] == 0:
                                    score += 60
                                local_role[role] += 1
                        if "xlsx" in item["format"]:
                            score += 20
                    key = (score, tuple(-int(x["doc_id"].split("-")[1]) for x in triple))
                    if best_score is None or key > best_score:
                        best_score = key
                        best_triple = triple
        assert best_triple is not None
        for item in best_triple:
            if item["doc_id"] in seen_doc:
                continue
            seen_doc.add(item["doc_id"])
            chosen.append(item)
            fmt_count[item["format"]] += 1
            for role in item.get("roles", []):
                if role in ("version_old", "version_new"):
                    role_count[role] += 1
    return sorted(chosen, key=lambda x: x["doc_id"])


def sample_claims(claims: list[dict], limit: int = 12) -> list[dict]:
    if len(claims) <= limit:
        return list(claims)
    ordered = sorted(claims, key=lambda c: c["claim_id"])
    # 跨 chunk 必抽，其余按等距抽样
    picked = [c for c in ordered if c.get("support_chunk_ids")]
    rest = [c for c in ordered if c not in picked]
    need = max(0, limit - len(picked))
    if need and rest:
        step = len(rest) / need
        idxs = sorted({min(len(rest) - 1, int(i * step)) for i in range(need)})
        picked.extend(rest[i] for i in idxs)
    return picked[:limit]


def build_review_messages(doc_id: str, card: dict, claims: list[dict], chunks: dict[str, dict]) -> list[dict]:
    evidence = {}
    for c in claims:
        ids = [c["chunk_id"]] + list(c.get("support_chunk_ids") or [])
        for cid in ids:
            if cid not in evidence and cid in chunks:
                evidence[cid] = strip_document_metadata(chunks[cid]["text"])
    system = (
        "你是严谨的中文 RAG 评测知识卡抽检员。只根据给定证据 chunk 原文，逐条判断知识卡 claim 是否被直接支持。"
        "检查：subject/predicate/object 表达的事实是否与原文一致；数字/单位/日期/版本方向是否准确；"
        "是否存在原文没有的推断、歪曲或张冠李戴。允许原文改写表述，但不得超出原文或改变数值/方向。"
        "只输出一个合法 JSON 对象：{\"doc_id\":\"...\",\"results\":[{\"claim_id\":\"...\",\"supported\":true|false,"
        "\"confidence\":\"high|medium|low\",\"reason\":\"...\"}],\"summary\":\"...\"}。必须对每个输入的 claim_id 各输出一条结果。"
    )
    user = {
        "doc_id": doc_id,
        "doc_title": card["doc"]["title"],
        "claims": [
            {
                "claim_id": c["claim_id"],
                "claim_type": c.get("claim_type"),
                "section": c.get("section"),
                "subject": c.get("subject"),
                "predicate": c.get("predicate"),
                "object": c.get("object"),
                "normalized": c.get("normalized"),
                "chunk_id": c.get("chunk_id"),
                "support_chunk_ids": c.get("support_chunk_ids"),
            }
            for c in claims
        ],
        "evidence_chunks": evidence,
    }
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": json.dumps(user, ensure_ascii=False, indent=2)},
    ]


def review_doc(doc: dict, card: dict, chunks: dict[str, dict], chunk_index: dict, max_claims: int,
               lock: threading.Lock) -> dict:
    doc_id = doc["doc_id"]
    claims = card.get("claims") or []
    sampled = sample_claims(claims, max_claims)
    input_ids = {c["claim_id"] for c in sampled}
    client = LLMClient(temperature=0.0, max_retries=5, timeout=600.0, cache_dir=CACHE_DIR)
    messages = build_review_messages(doc_id, card, sampled, chunks)
    results = []
    errors = []
    resp = {}
    for attempt in range(1, 4):
        try:
            resp = client.chat_json(messages, response_format={"type": "json_object"}, max_tokens=8192,
                                    extra={"reasoning_effort": "low"})
        except LLMError as exc:
            errors.append(str(exc))
            continue
        if not isinstance(resp, dict) or not isinstance(resp.get("results"), list):
            errors.append("响应缺少 results 数组")
            continue
        got_ids = {str(r.get("claim_id")) for r in resp["results"] if isinstance(r, dict)}
        missing = sorted(input_ids - got_ids)
        if missing:
            errors.append(f"缺少 claim 结果: {missing[:5]}")
            messages = messages + [
                {"role": "assistant", "content": json.dumps(resp, ensure_ascii=False)},
                {"role": "user", "content": f"上一次输出缺少以下 claim_id 的结果：{missing}。请补齐并重新输出完整 JSON（只输出 JSON）。"},
            ]
            continue
        results = [r for r in resp["results"] if isinstance(r, dict) and r.get("claim_id") in input_ids]
        break
    supported = [r for r in results if r.get("supported") is True]
    unsupported = [r for r in results if r.get("supported") is not True]
    card_issues, all_claims, cross = check_card(doc_id, card, chunks, chunk_index)
    err_issues = [i for i in card_issues if i["severity"] == "ERROR"]
    warn_issues = [i for i in card_issues if i["severity"] == "WARN"]
    return {
        "doc_id": doc_id,
        "domain": doc["domain"],
        "format": doc["format"],
        "split": doc["split"],
        "cluster": doc["cluster"],
        "claims_total": len(claims),
        "claims_reviewed": len(results),
        "reviewed_claim_ids": [c["claim_id"] for c in sampled],
        "supported": len(supported),
        "unsupported": [
            {"claim_id": r.get("claim_id"), "reason": r.get("reason", ""), "confidence": r.get("confidence")}
            for r in unsupported
        ],
        "mechanical_errors": len(err_issues),
        "mechanical_warnings": len(warn_issues),
        "mechanical_error_details": err_issues[:10],
        "mechanical_warning_details": warn_issues[:10],
        "cross_chunk_claims": cross,
        "review_errors": errors,
        "notes": resp.get("summary", "") if results == [] else "",
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-claims-per-doc", type=int, default=12)
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()
    selection = json.loads(SELECTION.read_text(encoding="utf-8"))
    sample_docs = choose_sample(selection)
    chunks, by_doc = load_chunks(CHUNKS)
    chunk_index = {d: {c["chunk_id"] for c in v} for d, v in by_doc.items()}
    cards = {}
    for d in sample_docs:
        p = KNOWLEDGE_DIR / f"{d['doc_id']}.json"
        cards[d["doc_id"]] = json.loads(p.read_text(encoding="utf-8"))
    lock = threading.Lock()
    outcomes = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = {pool.submit(review_doc, d, cards[d["doc_id"]], chunks, chunk_index,
                            args.max_claims_per_doc, lock): d for d in sample_docs}
        for fut in as_completed(futs):
            try:
                r = fut.result()
            except Exception as exc:  # noqa: BLE001
                d = futs[fut]
                r = {"doc_id": d["doc_id"], "domain": d["domain"], "format": d["format"], "split": d["split"],
                     "claims_total": 0, "claims_reviewed": 0, "supported": 0,
                     "unsupported": [], "mechanical_errors": 1, "review_errors": [str(exc)]}
            outcomes.append(r)
            print(f"[spot] {r['doc_id']} reviewed={r.get('claims_reviewed')} supported={r.get('supported')} mech_err={r.get('mechanical_errors')}", flush=True)
    outcomes.sort(key=lambda x: x["doc_id"])
    reviewed_total = sum(o.get("claims_reviewed", 0) for o in outcomes)
    supported_total = sum(o.get("supported", 0) for o in outcomes)
    mech_errors = sum(o.get("mechanical_errors", 0) for o in outcomes)
    rejected = []
    for o in outcomes:
        for u in o.get("unsupported", []):
            if u.get("claim_id"):
                rejected.append(u["claim_id"])
    # 仅把 LLM 抽检明确判为不支持且置信度非 low 的 claim 记入 rejected；全部列出便于复核
    hard_rejected = []
    for o in outcomes:
        for u in o.get("unsupported", []):
            if u.get("confidence") != "low" and u.get("claim_id"):
                hard_rejected.append(u["claim_id"])
    semantic_accuracy = round(supported_total / reviewed_total, 4) if reviewed_total else 0.0
    payload = {
        "reviewed_at": date.today().isoformat(),
        "reviewer": "proxy-review",
        "review_method": "30% stratified sample (1 dev + 1 hidden + 1 regression per domain, 24/80 docs); full mechanical chunk-support check (check_knowledge.check_card) + LLM-assisted per-claim entailment review + assistant proxy review; not human double annotation",
        "corpus_id": CORPUS_ID,
        "sample_ratio": round(len(sample_docs) / len(selection["documents"]), 4),
        "strata": {
            "domains": dict(Counter(d["domain"] for d in sample_docs)),
            "formats": dict(Counter(d["format"] for d in sample_docs)),
            "splits": dict(Counter(d["split"] for d in sample_docs)),
        },
        "totals": {
            "docs_total": len(selection["documents"]),
            "sampled": len(sample_docs),
            "claims_reviewed": reviewed_total,
            "claims_supported": supported_total,
            "claims_unsupported": len(rejected),
            "claims_unsupported_non_low_confidence": len(hard_rejected),
            "mechanical_errors": mech_errors,
            "manual_rejected": len(hard_rejected),
        },
        "result": {
            "semantic_accuracy": semantic_accuracy,
            "threshold": 0.95,
            "passed": semantic_accuracy >= 0.95 and mech_errors == 0,
        },
        "rejected_claims": sorted(set(hard_rejected)),
        "soft_rejected_claims": sorted(set(rejected) - set(hard_rejected)),
        "samples": outcomes,
    }
    REPORT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    # 复核材料
    lines = [
        "# P3 知识卡抽检复核包（proxy-review）\n",
        f"- 抽样：{len(sample_docs)}/80 = {payload['sample_ratio']:.0%}；分层：{payload['strata']}",
        f"- 复核 claim：{reviewed_total}，支持 {supported_total}，语义准确率 {semantic_accuracy:.2%}；机械错误 {mech_errors}",
        f"- 复核方式：{payload['review_method']}\n",
    ]
    for o in outcomes:
        lines.append(f"\n---\n\n## {o['doc_id']} · {o['domain']} · {o['format']} · {o['split']}\n")
        lines.append(f"- claims_total={o['claims_total']} reviewed={o['claims_reviewed']} supported={o['supported']} "
                     f"mechanical_errors={o['mechanical_errors']} warnings={o['mechanical_warnings']}\n")
        if o.get("unsupported"):
            lines.append("- unsupported: " + json.dumps(o["unsupported"], ensure_ascii=False) + "\n")
        if o.get("mechanical_error_details"):
            lines.append("- mechanical errors: " + json.dumps(o["mechanical_error_details"], ensure_ascii=False)[:1200] + "\n")
    ART_DIR.mkdir(parents=True, exist_ok=True)
    REVIEW_PACK.write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({k: payload[k] for k in ("totals", "result", "rejected_claims")}, ensure_ascii=False, indent=2))
    return 0 if payload["result"]["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
