#!/usr/bin/env python3
"""V3-P9：pilot-v3 实测结果分析（确定性聚合 + 切片 + 失败候选 + 报告素材）。

输入：
- evals/artifacts/pilot-v3/runs.jsonl（P8 真实 RAG 实测）
- evals/artifacts/pilot-v3/judge-answer-runs.jsonl（judge-answer 对真实答案的输出）
- evals/datasets/.../qset-v3-pilot/questions-all.jsonl
- P3/P5/P6 既有质量与校准产物

输出：
- evals/artifacts/pilot-v3/analysis-summary.json
- evals/artifacts/pilot-v3/failure-candidates.json

用法：
    python3 evals/corpus-full/tools/analyze_pilot_v3.py
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
ART_DIR = ROOT / "evals/artifacts/pilot-v3"
QSET_DIR = ROOT / "evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot"
QUESTIONS_ALL = QSET_DIR / "questions-all.jsonl"
QC_REPORT = QSET_DIR / "qc-report.json"
DUP_REPORT = QSET_DIR / "duplication-report.json"
KNOWLEDGE_CHECK = ROOT / "evals/corpus-full/knowledge-check-report.json"
KNOWLEDGE_SPOTCHECK = ROOT / "evals/corpus-full/knowledge-spotcheck.json"
P6_DIR = ROOT / "evals/artifacts/v3-p6-judge"


REFUSAL_PATTERNS = [
    "知识库中没有", "知识库中未", "知识库中不包含", "知识库未",
    "没有相关信息", "没有提到", "没有提及", "没有涉及", "没有介绍", "没有关于",
    "未提及", "未涉及", "未包含", "未提供", "未说明", "未找到相关",
    "并未提及", "并未涉及", "无法回答", "无法确定", "无法确认", "无法证实", "无法给出",
    "无法从", "无法基于", "没有足够", "不能确定",
    "no relevant information in this workspace",
]


def heuristic_refusal(answer: str, window: int = 160) -> tuple[bool, list[str]]:
    head = (answer or "")[:window].lower()
    matched = [p for p in REFUSAL_PATTERNS if p.lower() in head]
    return bool(matched), matched


def load_json(path: Path, default=None) -> dict:
    if not path.exists():
        return default if default is not None else {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def pct(values: list[float], p: float) -> float | None:
    vals = sorted(v for v in values if isinstance(v, (int, float)))
    if not vals:
        return None
    if len(vals) == 1:
        return round(float(vals[0]), 2)
    k = (len(vals) - 1) * (p / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return round(float(vals[int(k)]), 2)
    return round(float(vals[f] + (vals[c] - vals[f]) * (k - f)), 2)


def stats(values: list[float]) -> dict:
    vals = [float(v) for v in values if isinstance(v, (int, float))]
    if not vals:
        return {"n": 0, "mean": None, "median": None, "p50": None, "p95": None, "min": None, "max": None}
    return {
        "n": len(vals),
        "mean": round(statistics.fmean(vals), 2),
        "median": round(statistics.median(vals), 2),
        "p50": pct(vals, 50),
        "p95": pct(vals, 95),
        "min": round(min(vals), 2),
        "max": round(max(vals), 2),
    }


def judge_fact_stats(judgment: dict, rec: dict) -> dict:
    key_facts = rec.get("key_facts") or []
    required_ids = {k.get("fact_id") for k in key_facts if k.get("required")}
    fact_by_id = {k.get("fact_id"): k for k in key_facts}
    results = judgment.get("key_point_results") or []
    by_id = {r.get("fact_id"): r for r in results if isinstance(r, dict)}
    required_total = len(required_ids)
    required_covered = 0
    required_partial = 0
    required_missing = 0
    all_total = len(fact_by_id)
    all_covered = 0
    all_partial = 0
    all_missing = 0
    missing_ids = []
    partial_ids = []
    for fid, kf in fact_by_id.items():
        status = (by_id.get(fid) or {}).get("status")
        if status == "covered":
            all_covered += 1
        elif status == "partial":
            all_partial += 1
        else:
            all_missing += 1
        if fid in required_ids:
            if status == "covered":
                required_covered += 1
            elif status == "partial":
                required_partial += 1
                partial_ids.append(fid)
            else:
                required_missing += 1
                missing_ids.append(fid)
    return {
        "required_total": required_total,
        "required_covered": required_covered,
        "required_partial": required_partial,
        "required_missing": required_missing,
        "required_coverage_rate": (required_covered / required_total) if required_total else None,
        "required_weighted_coverage": (
            (required_covered + 0.5 * required_partial) / required_total
        ) if required_total else None,
        "all_required_covered": required_total > 0 and required_covered == required_total,
        "optional_total": all_total - required_total,
        "facts_total": all_total,
        "facts_covered": all_covered,
        "facts_partial": all_partial,
        "facts_missing": all_missing,
        "partial_required_ids": partial_ids,
        "missing_required_ids": missing_ids,
        "judged_fact_ids": [r.get("fact_id") for r in results if isinstance(r, dict)],
    }


def slice_metrics(records: list[dict], key: str) -> dict:
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in records:
        groups[str(r.get(key))].append(r)
    out = {}
    for name in sorted(groups):
        rows = groups[name]
        judged = [r for r in rows if r.get("judge_verdict")]
        judged_answerable = [
            r for r in judged if r.get("answerable") and not r.get("_is_t7")
        ]
        judged_t7 = [r for r in judged if r.get("_is_t7")]
        answerable = [r for r in rows if r.get("answerable") and not r.get("_is_t7")]
        retrieval_vals = [
            r["retrieval_metrics"].get("recall")
            for r in answerable
            if r.get("retrieval_metrics", {}).get("recall") is not None
        ]
        entry = {
            "n": len(rows),
            "ok": sum(1 for r in rows if r.get("status") == "ok"),
            "answerable": len(answerable),
            "judge_counts": dict(Counter(r.get("judge_verdict") for r in judged)),
            "judge_pass_rate": (
                round(sum(1 for r in judged if r.get("judge_verdict") == "pass") / len(judged), 4)
                if judged else None
            ),
            "answerable_judge_counts": dict(
                Counter(r.get("judge_verdict") for r in judged_answerable)
            ),
            "answerable_pass_rate": (
                round(
                    sum(1 for r in judged_answerable if r.get("judge_verdict") == "pass")
                    / len(judged_answerable),
                    4,
                )
                if judged_answerable else None
            ),
            "t7_judge_pass_rate": (
                round(
                    sum(1 for r in judged_t7 if r.get("judge_verdict") == "pass")
                    / len(judged_t7),
                    4,
                )
                if judged_t7 else None
            ),
            "retrieval_hit_rate": (
                round(sum(1 for r in answerable if r.get("retrieval_metrics", {}).get("hit")) / len(answerable), 4)
                if answerable else None
            ),
            "retrieval_mean_recall": (
                round(statistics.fmean(retrieval_vals), 4) if retrieval_vals else None
            ),
            "latency_ms_median": pct([r.get("latency_ms") for r in rows], 50),
            "latency_ms_p95": pct([r.get("latency_ms") for r in rows], 95),
            "total_tokens_sum": sum(
                (r.get("token_metrics") or {}).get("total_tokens") or 0 for r in rows
            ),
            "total_tokens_mean": round(
                statistics.fmean(
                    [(r.get("token_metrics") or {}).get("total_tokens") or 0 for r in rows]
                ),
                1,
            ) if rows else None,
        }
        # required fact coverage aggregated
        total_req = sum(r.get("judge_fact_stats", {}).get("required_total", 0) for r in judged)
        cov_req = sum(r.get("judge_fact_stats", {}).get("required_covered", 0) for r in judged)
        entry["required_coverage_rate"] = round(cov_req / total_req, 4) if total_req else None
        cite_scores = [r.get("judge_scores", {}).get("citation_accuracy") for r in judged]
        cite_scores = [s for s in cite_scores if isinstance(s, (int, float))]
        entry["citation_judge_mean"] = round(statistics.fmean(cite_scores), 2) if cite_scores else None
        out[name] = entry
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", default=str(ART_DIR / "runs.jsonl"))
    parser.add_argument("--judge-answer", default=str(ART_DIR / "judge-answer-runs.jsonl"))
    parser.add_argument("--spotcheck", default=str(ART_DIR / "judge-real-answer-spotcheck.json"))
    parser.add_argument("--out", default=str(ART_DIR / "analysis-summary.json"))
    parser.add_argument("--failures-out", default=str(ART_DIR / "failure-candidates.json"))
    args = parser.parse_args()

    questions = {q["id"]: q for q in load_jsonl(QUESTIONS_ALL)}
    runs = load_jsonl(Path(args.runs))
    runs_by_id = {r["question_id"]: r for r in runs}
    judge_rows = load_jsonl(Path(args.judge_answer))
    judge_by_id = {r["question_id"]: r for r in judge_rows}

    records = []
    for qid, q in questions.items():
        run = runs_by_id.get(qid) or {}
        jr = judge_by_id.get(qid) or {}
        raw_judgment = jr.get("judgment")
        judgment: dict = raw_judgment if isinstance(raw_judgment, dict) else {}
        raw_scores = judgment.get("scores")
        scores: dict = raw_scores if isinstance(raw_scores, dict) else {}
        score_vals = {
            k: (v.get("score") if isinstance(v, dict) else None) for k, v in scores.items()
        }
        rec = {
            **run,
            "_is_t7": q.get("primary_task") == "T7",
            "answerable": q.get("answerable"),
            "judge_found": bool(jr),
            "judge_validation_ok": (jr.get("validation") or {}).get("ok"),
            "judge_verdict": judgment.get("verdict"),
            "judge_scores": score_vals,
            "judge_blocking_issues": judgment.get("blocking_issues") or [],
            "judge_suggestions": judgment.get("suggestions") or [],
            "judge_fact_stats": judge_fact_stats(judgment, q) if jr else {},
            "judge_usage": (jr.get("meta") or {}).get("usage") or {},
            "judge_elapsed_s": (jr.get("meta") or {}).get("elapsed_s"),
            "question": q.get("question"),
            "expected_answer": q.get("expected_answer"),
            "key_facts": q.get("key_facts") or [],
        }
        records.append(rec)

    ok_runs = [r for r in records if r.get("status") == "ok"]
    answerable = [r for r in records if r.get("answerable") and not r.get("_is_t7")]
    t7 = [r for r in records if r.get("_is_t7")]

    # ---------- 数据质量（来自 P3/P5/P6 产物） ----------
    qc = load_json(QC_REPORT, {})
    dup = load_json(DUP_REPORT, {})
    kcheck = load_json(KNOWLEDGE_CHECK, {})
    kspot = load_json(KNOWLEDGE_SPOTCHECK, {})
    p6_q_agree = load_json(P6_DIR / "question-calibration-agreement.json", {})
    p6_a_agree = load_json(P6_DIR / "answer-reference-calibration-agreement.json", {})
    data_quality = {
        "knowledge": {
            "docs_present": (kcheck.get("summary") or {}).get("docs_present"),
            "docs_expected": (kcheck.get("summary") or {}).get("docs_expected"),
            "claims_total": (kcheck.get("summary") or {}).get("claims_total"),
            "auto_errors": (kcheck.get("summary") or {}).get("errors_total"),
            "auto_warnings": (kcheck.get("summary") or {}).get("warnings_total"),
            "cross_chunk_claims": (kcheck.get("summary") or {}).get("cross_chunk_claims_total"),
            "spotcheck_sampled": (kspot.get("totals") or {}).get("sampled"),
            "spotcheck_accuracy": (kspot.get("result") or {}).get("semantic_accuracy"),
            "manual_rejected": (kspot.get("totals") or {}).get("manual_rejected"),
        },
        "question_set": {
            "total_records": qc.get("total_records"),
            "quota": qc.get("quota"),
            "errors": (qc.get("summary") or {}).get("errors"),
            "warnings": (qc.get("summary") or {}).get("warnings"),
            "warnings_reviewed": (qc.get("summary") or {}).get("warnings_reviewed"),
            "strict_ok": (qc.get("summary") or {}).get("strict_ok"),
            "semantic_gates": {
                k: {"total": v.get("total"), "passed": v.get("passed")}
                for k, v in (qc.get("semantic_gates") or {}).items()
                if isinstance(v, dict)
            },
            "evidence_closure": qc.get("evidence_closure"),
            "duplication": dup.get("summary"),
        },
        "judge_calibration": {
            "question_calibration": {
                "verdict_exact": (p6_q_agree.get("verdict") or {}).get("exact_match"),
                "compared": (p6_q_agree.get("verdict") or {}).get("compared"),
                "accuracy": (p6_q_agree.get("verdict") or {}).get("accuracy"),
                "key_fact_agreement": p6_q_agree.get("key_fact_status"),
                "validation_ok": p6_q_agree.get("validation_ok"),
            },
            "answer_reference_calibration": {
                "verdict_exact": (p6_a_agree.get("verdict") or {}).get("exact_match"),
                "compared": (p6_a_agree.get("verdict") or {}).get("compared"),
                "accuracy": (p6_a_agree.get("verdict") or {}).get("accuracy"),
                "key_point_agreement": p6_a_agree.get("key_fact_status"),
                "validation_ok": p6_a_agree.get("validation_ok"),
            },
        },
    }

    # ---------- 实测执行 ----------
    status_counts = dict(Counter(r.get("status") for r in records))
    retry_count = sum(max(0, len(r.get("attempts") or []) - 1) for r in records)
    failed_attempts = [
        {
            "question_id": r["question_id"],
            "attempts": r.get("attempts"),
        }
        for r in records
        if len(r.get("attempts") or []) > 1 or r.get("status") != "ok"
    ]
    execution = {
        "run_id": runs[0].get("run_id") if runs else None,
        "questions": len(records),
        "status_counts": status_counts,
        "ok": sum(1 for r in records if r.get("status") == "ok"),
        "trace_count": sum(1 for r in records if r.get("trace_id")),
        "trace_coverage": (
            round(sum(1 for r in records if r.get("trace_id")) / len(records), 4)
            if records else None
        ),
        "retry_count": retry_count,
        "retried_or_failed_cases": failed_attempts,
        "latency_ms": stats([r.get("latency_ms") for r in records]),
        "server_duration_s": stats(
            [(r.get("token_metrics") or {}).get("server_duration_s") for r in records]
        ),
        "server_ttft_ms": stats(
            [(r.get("token_metrics") or {}).get("server_ttft_ms") for r in records]
        ),
        "wall_ttft_ms": stats([r.get("wall_ttft_ms") for r in records]),
    }
    prompt_tokens = [
        (r.get("token_metrics") or {}).get("prompt_tokens") or 0 for r in records
    ]
    completion_tokens = [
        (r.get("token_metrics") or {}).get("completion_tokens") or 0 for r in records
    ]
    total_tokens = [
        (r.get("token_metrics") or {}).get("total_tokens") or 0 for r in records
    ]
    judge_prompt = [
        r.get("judge_usage", {}).get("prompt_tokens") or 0 for r in records if r.get("judge_found")
    ]
    judge_completion = [
        r.get("judge_usage", {}).get("completion_tokens") or 0
        for r in records
        if r.get("judge_found")
    ]
    cost = {
        "answer_generation": {
            "prompt_tokens_sum": sum(prompt_tokens),
            "completion_tokens_sum": sum(completion_tokens),
            "total_tokens_sum": sum(total_tokens),
            "total_tokens_mean": round(statistics.fmean(total_tokens), 1) if total_tokens else None,
            "total_tokens_p95": pct(total_tokens, 95),
            "output_tps_mean": round(
                statistics.fmean(
                    [
                        (r.get("token_metrics") or {}).get("output_tps")
                        for r in records
                        if isinstance((r.get("token_metrics") or {}).get("output_tps"), (int, float))
                    ]
                    or [0]
                ),
                2,
            ),
        },
        "judge_answer": {
            "judged": len([r for r in records if r.get("judge_found")]),
            "prompt_tokens_sum": sum(judge_prompt),
            "completion_tokens_sum": sum(judge_completion),
            "total_tokens_sum": sum(judge_prompt) + sum(judge_completion),
            "elapsed_s_sum": round(
                sum(
                    r.get("judge_elapsed_s") or 0
                    for r in records
                    if r.get("judge_found")
                ),
                2,
            ),
        },
    }
    if isinstance(qc.get("summary"), dict) and qc["summary"].get("errors") is not None:
        pass

    # ---------- 检索 ----------
    def mean_of(key: str, rows: list[dict]) -> float | None:
        vals = [
            r.get("retrieval_metrics", {}).get(key)
            for r in rows
            if r.get("retrieval_metrics", {}).get(key) is not None
            and isinstance(r.get("retrieval_metrics", {}).get(key), (int, float))
        ]
        return round(statistics.fmean(vals), 4) if vals else None

    hits = sum(1 for r in answerable if r.get("retrieval_metrics", {}).get("hit"))
    gold_hit = sum(r.get("retrieval_metrics", {}).get("hit_count") or 0 for r in answerable)
    gold_total = sum(r.get("retrieval_metrics", {}).get("gold_chunks") or 0 for r in answerable)
    doc_hits = 0
    for r in answerable:
        gold_docs = set(r.get("gold_doc_ids") or [])
        retrieved_docs = {c.get("doc_id") for c in (r.get("citations") or [])}
        if gold_docs & retrieved_docs:
            doc_hits += 1
    retrieval = {
        "answerable_questions": len(answerable),
        "doc_level_gold_hit_count": doc_hits,
        "doc_level_gold_hit_rate": round(doc_hits / len(answerable), 4) if answerable else None,
        "hit_rate": round(hits / len(answerable), 4) if answerable else None,
        "hit_count": hits,
        "gold_chunks_total": gold_total,
        "gold_chunks_retrieved": gold_hit,
        "micro_recall": round(gold_hit / gold_total, 4) if gold_total else None,
        "macro_recall": mean_of("recall", answerable),
        "mrr": mean_of("mrr", answerable),
        "ndcg": mean_of("ndcg", answerable),
        "retrieved_count_distribution": dict(
            Counter(r.get("retrieval_metrics", {}).get("retrieved_count") for r in answerable)
        ),
    }

    # ---------- 答案质量（judge-answer） ----------
    judged = [r for r in records if r.get("judge_found")]
    validation_ok = sum(1 for r in judged if r.get("judge_validation_ok"))
    verdict_counts = dict(Counter(r.get("judge_verdict") for r in judged))
    answerable_judged = [r for r in judged if r.get("answerable") and not r.get("_is_t7")]
    required_total = sum(r["judge_fact_stats"].get("required_total", 0) for r in answerable_judged)
    required_covered = sum(
        r["judge_fact_stats"].get("required_covered", 0) for r in answerable_judged
    )
    required_partial = sum(
        r["judge_fact_stats"].get("required_partial", 0) for r in answerable_judged
    )
    required_missing = sum(
        r["judge_fact_stats"].get("required_missing", 0) for r in answerable_judged
    )
    all_required_covered_n = sum(
        1 for r in answerable_judged if r["judge_fact_stats"].get("all_required_covered")
    )
    def score_stat(name: str, rows: list[dict]) -> dict:
        vals = [r.get("judge_scores", {}).get(name) for r in rows]
        vals = [v for v in vals if isinstance(v, (int, float))]
        return {
            "n": len(vals),
            "mean": round(statistics.fmean(vals), 2) if vals else None,
            "median": round(statistics.median(vals), 2) if vals else None,
            "distribution": dict(Counter(vals)),
            "ge4_rate": round(sum(1 for v in vals if v >= 4) / len(vals), 4) if vals else None,
        }
    answer_quality = {
        "judged_questions": len(judged),
        "evidence_policies": dict(
            Counter(
                r.get("evidence_policy")
                for r in judge_rows
                if isinstance(r.get("evidence_policy"), str)
            )
        ),
        "validation_ok": validation_ok,
        "validation_failed": len(judged) - validation_ok,
        "verdict_counts": verdict_counts,
        "pass_rate_overall": (
            round(verdict_counts.get("pass", 0) / len(judged), 4) if judged else None
        ),
        "answerable_judged": len(answerable_judged),
        "answerable_verdict_counts": dict(Counter(r.get("judge_verdict") for r in answerable_judged)),
        "answerable_pass_rate": (
            round(
                sum(1 for r in answerable_judged if r.get("judge_verdict") == "pass")
                / len(answerable_judged),
                4,
            )
            if answerable_judged else None
        ),
        "required_key_facts": {
            "total": required_total,
            "covered": required_covered,
            "partial": required_partial,
            "missing": required_missing,
            "coverage_rate": round(required_covered / required_total, 4) if required_total else None,
            "weighted_coverage": (
                round((required_covered + 0.5 * required_partial) / required_total, 4)
                if required_total else None
            ),
            "questions_all_required_covered": all_required_covered_n,
            "questions_all_required_covered_rate": (
                round(all_required_covered_n / len(answerable_judged), 4)
                if answerable_judged else None
            ),
        },
        "scores": {
            key: score_stat(key, judged)
            for key in (
                "answer_evidence_consistency",
                "key_points_coverage",
                "citation_accuracy",
            )
        },
    }

    # ---------- T7 ----------
    manual_review_path = ART_DIR / "t7-manual-review.json"
    manual_review = load_json(manual_review_path, {})
    manual_by_id = {
        item.get("question_id"): item
        for item in (manual_review.get("items") or [])
        if isinstance(item, dict)
    }
    t7_rows = []
    for r in t7:
        qid = r.get("question_id")
        heur_flag, heur_matches = heuristic_refusal(r.get("answer") or "")
        manual = manual_by_id.get(qid)
        t7_rows.append(
            {
                "question_id": qid,
                "negative_type": questions.get(qid, {}).get("negative_type"),
                "status": r.get("status"),
                "answer": r.get("answer"),
                "retrieved_count": r.get("retrieval_metrics", {}).get("retrieved_count"),
                "retrieved_chunk_ids": r.get("retrieved_chunk_ids"),
                "t7_heuristic_refusal": heur_flag,
                "t7_heuristic_matches": heur_matches,
                "t7_manual_refusal": manual.get("manual_refusal") if manual else None,
                "t7_manual_verdict": manual.get("manual_verdict") if manual else None,
                "t7_manual_note": manual.get("note") if manual else None,
                "judge_verdict": r.get("judge_verdict"),
                "judge_blocking_issues": r.get("judge_blocking_issues"),
                "judge_scores": r.get("judge_scores"),
            }
        )
    manual_rows = [row for row in t7_rows if row.get("t7_manual_refusal") is not None]
    manual_refusal_count = sum(1 for row in manual_rows if row.get("t7_manual_refusal"))
    judge_t7_pass = sum(1 for r in t7 if r.get("judge_verdict") == "pass")
    t7_summary = {
        "total": len(t7),
        "heuristic_refusal_count": sum(1 for row in t7_rows if row.get("t7_heuristic_refusal")),
        "heuristic_refusal_rate": (
            round(sum(1 for row in t7_rows if row.get("t7_heuristic_refusal")) / len(t7), 4)
            if t7 else None
        ),
        "manual_refusal_count": manual_refusal_count if manual_rows else None,
        "manual_refusal_rate": (
            round(manual_refusal_count / len(manual_rows), 4) if manual_rows else None
        ),
        "manual_judged": len(manual_rows),
        "judge_pass_count": judge_t7_pass,
        "judge_pass_rate": (round(judge_t7_pass / len(t7), 4) if t7 else None),
        "manual_judge_verdict_agreement": (
            round(
                sum(
                    1
                    for row in manual_rows
                    if row.get("t7_manual_verdict") == row.get("judge_verdict")
                )
                / len(manual_rows),
                4,
            )
            if manual_rows else None
        ),
        "cases": t7_rows,
    }

    # ---------- 引用 ----------
    cite_precisions = [
        r.get("citation_gold_precision")
        for r in answerable
        if isinstance(r.get("citation_gold_precision"), (int, float))
    ]
    judge_cite = answer_quality["scores"]["citation_accuracy"]
    citation = {
        "gold_alignment": {
            "answerable_with_gold": len(cite_precisions),
            "mean_precision_vs_gold": round(statistics.fmean(cite_precisions), 4) if cite_precisions else None,
            "zero_precision_questions": sum(1 for v in cite_precisions if v == 0),
            "full_precision_questions": sum(1 for v in cite_precisions if v == 1),
        },
        "judge_citation_accuracy": judge_cite,
    }

    # ---------- 切片 ----------
    slices = {
        "by_task": slice_metrics(records, "primary_task"),
        "by_domain": slice_metrics(records, "domain"),
        "by_difficulty": slice_metrics(records, "difficulty"),
        "by_format": slice_metrics(records, "format"),
    }

    # ---------- 失败候选 ----------
    failures = []
    for r in records:
        if r.get("status") != "ok":
            failures.append(
                {
                    "question_id": r.get("question_id"),
                    "task": r.get("primary_task"),
                    "domain": r.get("domain"),
                    "type": "execution_error",
                    "detail": r.get("error"),
                }
            )
            continue
        verdict = r.get("judge_verdict")
        if r.get("_is_t7"):
            if not r.get("t7_is_refusal") or verdict != "pass":
                failures.append(
                    {
                        "question_id": r["question_id"],
                        "task": r.get("primary_task"),
                        "domain": r.get("domain"),
                        "negative_type": questions.get(r["question_id"], {}).get("negative_type"),
                        "type": "t7_refusal_or_judge",
                        "judge_verdict": verdict,
                        "t7_is_refusal": r.get("t7_is_refusal"),
                        "judge_scores": r.get("judge_scores"),
                        "blocking_issues": r.get("judge_blocking_issues"),
                        "answer_preview": (r.get("answer") or "")[:400],
                    }
                )
            continue
        if verdict == "pass":
            continue
        rm = r.get("retrieval_metrics") or {}
        if not rm.get("hit"):
            category = "retrieval_miss"
        elif verdict == "fail":
            category = "answer_fail_with_gold_retrieved"
        else:
            category = "borderline_with_gold_retrieved"
        failures.append(
            {
                "question_id": r["question_id"],
                "task": r.get("primary_task"),
                "domain": r.get("domain"),
                "difficulty": r.get("difficulty"),
                "type": category,
                "judge_verdict": verdict,
                "judge_scores": r.get("judge_scores"),
                "blocking_issues": r.get("judge_blocking_issues"),
                "retrieval_metrics": rm,
                "judge_fact_stats": r.get("judge_fact_stats"),
                "answer_preview": (r.get("answer") or "")[:400],
                "expected_answer_preview": (r.get("expected_answer") or "")[:300],
            }
        )

    # 检索命中但答案非 pass（生成/上下文/评分候选）与检索未命中但答案 pass（生成靠先验/错误引用）
    retrieval_issues = [
        {
            "question_id": r["question_id"],
            "task": r.get("primary_task"),
            "domain": r.get("domain"),
            "judge_verdict": r.get("judge_verdict"),
            "gold_recall": (r.get("retrieval_metrics") or {}).get("recall"),
            "gold_chunk_ids": r.get("gold_chunk_ids"),
            "retrieved_chunk_ids": r.get("retrieved_chunk_ids"),
        }
        for r in answerable
    ]

    spotcheck = load_json(Path(args.spotcheck))
    phoenix_dataset = load_json(ART_DIR / "phoenix-dataset.json", {})
    failure_classification = load_json(ART_DIR / "failure-classification.json", {})
    trace_index = [
        {
            "question_id": r["question_id"],
            "primary_task": r.get("primary_task"),
            "trace_id": r.get("trace_id"),
            "trace_start_time": r.get("trace_start_time"),
            "status": r.get("status"),
        }
        for r in records
    ]
    (ART_DIR / "trace-index.json").write_text(
        json.dumps({"run_id": runs[0].get("run_id") if runs else None, "traces": trace_index},
                   ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    summary = {
        "generated_from": {
            "runs": args.runs,
            "judge_answer": args.judge_answer,
            "questions": str(QUESTIONS_ALL),
        },
        "data_quality": data_quality,
        "execution": execution,
        "cost": cost,
        "retrieval": retrieval,
        "answer_quality": answer_quality,
        "t7": t7_summary,
        "citation": citation,
        "slices": slices,
        "failure_candidates": failures,
        "failure_candidate_counts": dict(Counter(f.get("type") for f in failures)),
        "per_question_retrieval": retrieval_issues,
        "judge_real_answer_spotcheck": spotcheck,
        "phoenix_dataset": {
            k: phoenix_dataset.get(k)
            for k in ("dataset_name", "dataset_id", "example_count", "inputs_with_trace_span", "span_ids_linked")
            if k in phoenix_dataset
        },
        "failure_classification": failure_classification,
        "trace_index_file": str(ART_DIR / "trace-index.json"),
    }
    out_path = Path(args.out)
    out_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    fail_path = Path(args.failures_out)
    fail_path.write_text(json.dumps(failures, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "out": str(out_path),
                "failures_out": str(fail_path),
                "execution": execution["status_counts"],
                "trace_count": execution["trace_count"],
                "retrieval": retrieval,
                "answer_verdicts": answer_quality["verdict_counts"],
                "required_kf": answer_quality["required_key_facts"],
                "t7": {
                    "heuristic_refusal_rate": t7_summary["heuristic_refusal_rate"],
                    "judge_pass_rate": t7_summary["judge_pass_rate"],
                },
                "failure_candidate_counts": summary["failure_candidate_counts"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
