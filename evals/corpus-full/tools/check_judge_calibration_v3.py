#!/usr/bin/env python3
"""V3-P6：把 judge 输出与 judge-calibration-set.jsonl 金标对齐，计算一致率。

口径说明：金标由 assistant（受用户授权代行审核）按同一 rubric 标注；本脚本计算的是
“LLM judge 输出 vs 金标”的一致率（分类判定报 Cohen's κ，连续分报 Spearman/精确一致率）。
项目口径为 LLM–LLM agreement + 人工仲裁，不冒充人类双人标注；10 题样本量小，仅作校准准备参考。

用法：
    python3 evals/corpus-full/tools/check_judge_calibration_v3.py \
      --kind question \
      --calibration evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/judge-calibration-set.jsonl \
      --judge-output evals/artifacts/v3-p6-judge/judge-question-calibration.jsonl \
      --out evals/artifacts/v3-p6-judge/question-calibration-agreement.json
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from pathlib import Path

DEFAULT_CALIBRATION = (
    Path(__file__).resolve().parents[3]
    / "evals/datasets/corpus-full-v2-0dea63bde9bc/qset-v3-formal/judge-calibration-set.jsonl"
)


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def cohen_kappa(gold: list[str], pred: list[str]) -> float | None:
    n = len(gold)
    if n == 0:
        return None
    labels = sorted(set(gold) | set(pred))
    po = sum(1 for a, b in zip(gold, pred) if a == b) / n
    gold_counts = Counter(gold)
    pred_counts = Counter(pred)
    pe = sum((gold_counts[l] / n) * (pred_counts[l] / n) for l in labels)
    if pe >= 1.0:
        return 1.0 if po == 1.0 else 0.0
    return round((po - pe) / (1 - pe), 4)


def _ranks(values: list[float]) -> list[float]:
    indexed = sorted(enumerate(values), key=lambda x: x[1])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(indexed):
        j = i
        while j + 1 < len(indexed) and indexed[j + 1][1] == indexed[i][1]:
            j += 1
        avg_rank = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[indexed[k][0]] = avg_rank
        i = j + 1
    return ranks


def spearman(x: list[float], y: list[float]) -> float | None:
    if len(x) != len(y) or len(x) < 2:
        return None
    rx, ry = _ranks(x), _ranks(y)
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = math.sqrt(sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry))
    if den == 0:
        return None
    return round(num / den, 4)


def get_gold(kind: str, cal: dict) -> dict:
    if kind == "question":
        return cal.get("gold_question_judgment") or {}
    return (cal.get("reference_answer_control") or {}).get("gold_answer_judgment") or {}


def score_dims(kind: str) -> list[str]:
    if kind == "question":
        return [
            "correctness", "answerability", "evidence_sufficiency",
            "task_fit", "naturalness", "difficulty_accuracy",
        ]
    return ["answer_evidence_consistency", "key_points_coverage", "citation_source_support", "citation_explicit_accuracy"]


def fact_ids_and_status(kind: str, judgment: dict) -> dict[str, str]:
    if kind == "question":
        items = judgment.get("key_fact_support") or []
    else:
        items = judgment.get("key_point_results") or []
    out: dict[str, str] = {}
    for item in items:
        if isinstance(item, dict) and isinstance(item.get("fact_id"), str):
            out[item["fact_id"]] = str(item.get("status"))
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="V3-P6 judge 校准一致率计算")
    parser.add_argument("--kind", choices=["question", "answer"], required=True)
    parser.add_argument("--calibration", default=str(DEFAULT_CALIBRATION))
    parser.add_argument("--judge-output", required=True)
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    calibration = load_jsonl(Path(args.calibration))
    gold_by_id = {c["question_id"]: get_gold(args.kind, c) for c in calibration}
    judge_records = load_jsonl(Path(args.judge_output))
    judge_by_id = {r.get("question_id"): r for r in judge_records if isinstance(r, dict)}

    ids = [c["question_id"] for c in calibration]
    gold_verdicts, pred_verdicts = [], []
    dim_stats: dict[str, dict] = {d: {"gold": [], "pred": [], "exact": 0, "within1": 0, "total": 0} for d in score_dims(args.kind)}
    fact_total = fact_exact = 0
    fact_disagreements: list[dict] = []
    verdict_disagreements: list[dict] = []
    validation_errors: list[dict] = []
    missing: list[str] = []
    for qid in ids:
        if qid not in judge_by_id:
            missing.append(qid)
            continue
        jr = judge_by_id[qid]
        judgment = jr.get("judgment") or {}
        gold = gold_by_id[qid]
        gv, pv = gold.get("verdict"), judgment.get("verdict")
        if isinstance(gv, str) and isinstance(pv, str):
            gold_verdicts.append(gv)
            pred_verdicts.append(pv)
            if gv != pv:
                verdict_disagreements.append({"question_id": qid, "gold": gv, "judge": pv})
        validation = jr.get("validation") or {}
        if not validation.get("ok", False):
            validation_errors.append({"question_id": qid, "errors": validation.get("errors") or []})
        for dim in score_dims(args.kind):
            gs = (gold.get("scores") or {}).get(dim, {}).get("score")
            ps = (judgment.get("scores") or {}).get(dim, {}).get("score")
            if isinstance(gs, int) and isinstance(ps, int):
                st = dim_stats[dim]
                st["gold"].append(gs)
                st["pred"].append(ps)
                st["total"] += 1
                if gs == ps:
                    st["exact"] += 1
                if abs(gs - ps) <= 1:
                    st["within1"] += 1
        gold_facts = fact_ids_and_status(args.kind, gold)
        pred_facts = fact_ids_and_status(args.kind, judgment)
        for fid, gs in gold_facts.items():
            fact_total += 1
            ps = pred_facts.get(fid)
            if ps == gs:
                fact_exact += 1
            else:
                fact_disagreements.append({"question_id": qid, "fact_id": fid, "gold": gs, "judge": ps})

    dim_summary = {}
    for dim, st in dim_stats.items():
        dim_summary[dim] = {
            "compared": st["total"],
            "exact_match": st["exact"],
            "exact_match_rate": round(st["exact"] / st["total"], 4) if st["total"] else None,
            "within_1_rate": round(st["within1"] / st["total"], 4) if st["total"] else None,
            "spearman": spearman(st["gold"], st["pred"]),
            "mean_abs_diff": round(sum(abs(a - b) for a, b in zip(st["gold"], st["pred"])) / st["total"], 4) if st["total"] else None,
        }
    n = len(gold_verdicts)
    exact_verdict = sum(1 for a, b in zip(gold_verdicts, pred_verdicts) if a == b)
    summary = {
        "kind": args.kind,
        "calibration_questions": len(calibration),
        "judge_outputs": len(judge_records),
        "matched": n,
        "missing_question_ids": missing,
        "validation_ok": len(judge_records) - len(validation_errors),
        "validation_failed": len(validation_errors),
        "validation_errors": validation_errors,
        "verdict": {
            "compared": n,
            "exact_match": exact_verdict,
            "accuracy": round(exact_verdict / n, 4) if n else None,
            "cohen_kappa": cohen_kappa(gold_verdicts, pred_verdicts),
            "gold_distribution": dict(Counter(gold_verdicts)),
            "judge_distribution": dict(Counter(pred_verdicts)),
            "disagreements": verdict_disagreements,
        },
        "scores": dim_summary,
        "key_fact_status": {
            "compared": fact_total,
            "exact_match": fact_exact,
            "agreement_rate": round(fact_exact / fact_total, 4) if fact_total else None,
            "disagreements": fact_disagreements,
        },
        "notes": [
            "10 题校准集样本量小，κ/相关仅作 prompt 质量与可对齐性检查，不替代正式 P7 双 LLM 校准。",
            "口径为 LLM–LLM agreement + 人工仲裁；金标由 assistant 受用户授权按 rubric 代标，不冒充人类双人标注。",
        ],
    }
    text = json.dumps(summary, ensure_ascii=False, indent=2)
    print(text)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
    return 0 if not missing and not validation_errors else 1


if __name__ == "__main__":
    sys.exit(main())
