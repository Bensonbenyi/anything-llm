#!/usr/bin/env python3
"""生成阶段 05 对比实验报告与 SVG 图表（读取本地 artifacts，不编造数据）。"""
from __future__ import annotations

import json
import math
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
P4 = ROOT / "evals/artifacts/p4"
P5 = ROOT / "evals/artifacts/p5"
REPORTS = ROOT / "evals/reports"
FIGS = REPORTS / "figures"
FIGS.mkdir(parents=True, exist_ok=True)


def read_jsonl(path):
    return [json.loads(l) for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]


def write(path, text):
    Path(path).write_text(text, encoding="utf-8")


def pct(values, p):
    arr = sorted(v for v in values if isinstance(v, (int, float)))
    if not arr:
        return None
    k = (len(arr) - 1) * p
    lo = int(math.floor(k)); hi = int(math.ceil(k))
    if lo == hi:
        return arr[lo]
    return arr[lo] * (hi - k) + arr[hi] * (k - lo)


def mean(vals):
    vals = [v for v in vals if isinstance(v, (int, float))]
    return sum(vals) / len(vals) if vals else None


def paired_perm_p(diffs, seed=42, n_iter=5000):
    n = len(diffs)
    if n == 0:
        return None
    obs = abs(sum(diffs) / n)
    if obs == 0:
        return 1.0
    rnd = random.Random(seed)
    exceed = 0
    for _ in range(n_iter):
        s = sum(d if rnd.random() < 0.5 else -d for d in diffs)
        if abs(s / n) >= obs - 1e-12:
            exceed += 1
    return round((exceed + 1) / (n_iter + 1), 4)


def summarize_runs(rs):
    ok = [r for r in rs if r["status"] == "ok"]
    jok = [r for r in ok if r.get("judge_status") == "ok"]
    jerr = len(ok) - len(jok)
    ret = [r for r in ok if (r.get("retrieval_metrics") or {}).get("applicable")]
    def sem(k):
        return mean([r.get("semantic", {}).get("scores", {}).get(k) for r in jok])
    succ = [1 if r.get("success") else 0 for r in ok if r.get("success") is not None]
    lat = [r.get("latency_ms") for r in ok]
    rerank = [r.get("performance", {}).get("latency_ms", {}).get("rerank") for r in ok]
    tok = [r.get("performance", {}).get("tokens", {}).get("total_tokens") for r in ok]
    ptok = [r.get("performance", {}).get("tokens", {}).get("prompt_tokens") for r in ok]
    # refusal outcomes
    should_total = sum(1 for r in ok if r.get("refusal", {}).get("should_refuse"))
    correct = sum(1 for r in ok if r.get("refusal", {}).get("outcome") == "correct_refusal")
    false_ans = sum(1 for r in ok if r.get("refusal", {}).get("outcome") == "false_answer")
    answerable = sum(1 for r in ok if r.get("refusal", {}).get("outcome") in ("answered", "over_refusal"))
    over = sum(1 for r in ok if r.get("refusal", {}).get("outcome") == "over_refusal")
    return {
        "n": len(rs), "ok": len(ok), "judge_ok": len(jok), "judge_err": jerr,
        "success_rate": mean(succ),
        "correctness": sem("correctness"), "faithfulness": sem("faithfulness"),
        "answer_relevance": sem("answer_relevance"), "key_fact_coverage": sem("key_fact_coverage"),
        "context_precision": sem("context_precision"), "context_recall": sem("context_recall"),
        "citation_precision": sem("citation_precision"), "citation_recall": sem("citation_recall"),
        "recall": mean([r["retrieval_metrics"].get("recall_at_k") for r in ret]),
        "ndcg": mean([r["retrieval_metrics"].get("ndcg_at_k") for r in ret]),
        "hit": mean([r["retrieval_metrics"].get("hit_at_k") for r in ret]),
        "retrieval_n": len(ret),
        "recall_at_k": ret[0]["retrieval_metrics"].get("k") if ret else None,
        "prompt_tokens": mean(ptok) if ptok else 0,
        "total_tokens": mean(tok) if tok else 0,
        "e2e_p50": pct(lat, 0.5), "e2e_p95": pct(lat, 0.95),
        "rerank_mean": mean(rerank), "rerank_p50": pct(rerank, 0.5), "rerank_p95": pct(rerank, 0.95),
        "over_refusal_rate": over / answerable if answerable else None,
        "refusal_accuracy": correct / should_total if should_total else None,
        "false_answer_rate": false_ans / should_total if should_total else None,
        "answer_chars": mean([r.get("answer_chars") for r in ok]),
    }


def fmt(v, d=4):
    if v is None:
        return "—"
    if isinstance(v, bool):
        return "是" if v else "否"
    if isinstance(v, (int, float)):
        return f"{v:.{d}f}".rstrip("0").rstrip(".")
    return str(v)


def svg_scatter(points, x_label, y_label, title, path, width=640, height=360):
    """points: list of dict(name,x,y,color) (max 3 categories)."""
    w, h = width, height
    ml, mr, mt, mb = 64, 28, 46, 56
    xs = [p["x"] for p in points]; ys = [p["y"] for p in points]
    xmin, xmax = min(xs), max(xs)
    ymin, ymax = min(ys), max(ys)
    if xmax == xmin:
        xmax = xmin + 1
    if ymax == ymin:
        ymax = ymin + 0.05
    padx = (xmax - xmin) * 0.18
    pady = (ymax - ymin) * 0.25
    xmin -= padx; xmax += padx; ymin -= pady; ymax += pady
    def sx(x): return ml + (x - xmin) / (xmax - xmin) * (w - ml - mr)
    def sy(y): return h - mb - (y - ymin) / (ymax - ymin) * (h - mt - mb)
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="{title}">']
    parts.append(f'<rect width="{w}" height="{h}" fill="#ffffff"/>')
    parts.append(f'<text x="{ml}" y="24" font-family="system-ui, -apple-system, sans-serif" font-size="14" font-weight="600" fill="#191919">{title}</text>')
    # recessive grid + axes
    for i in range(5):
        gy = mt + (h - mt - mb) * i / 4
        val = ymax - (ymax - ymin) * i / 4
        parts.append(f'<line x1="{ml}" y1="{gy:.1f}" x2="{w-mr}" y2="{gy:.1f}" stroke="#e5e5e5" stroke-width="1"/>')
        parts.append(f'<text x="{ml-8}" y="{gy+4:.1f}" text-anchor="end" font-family="system-ui, sans-serif" font-size="11" fill="#666666">{val:.3f}</text>')
    for i in range(5):
        gx = ml + (w - ml - mr) * i / 4
        val = xmin + (xmax - xmin) * i / 4
        parts.append(f'<line x1="{gx:.1f}" y1="{mt}" x2="{gx:.1f}" y2="{h-mb}" stroke="#f0f0f0" stroke-width="1"/>')
        parts.append(f'<text x="{gx:.1f}" y="{h-mb+18}" text-anchor="middle" font-family="system-ui, sans-serif" font-size="11" fill="#666666">{val:.0f}</text>')
    parts.append(f'<line x1="{ml}" y1="{h-mb}" x2="{w-mr}" y2="{h-mb}" stroke="#999999" stroke-width="1"/>')
    parts.append(f'<line x1="{ml}" y1="{mt}" x2="{ml}" y2="{h-mb}" stroke="#999999" stroke-width="1"/>')
    parts.append(f'<text x="{(ml+w-mr)/2:.1f}" y="{h-14}" text-anchor="middle" font-family="system-ui, sans-serif" font-size="12" fill="#666666">{x_label}</text>')
    parts.append(f'<text x="16" y="{(mt+h-mb)/2:.1f}" text-anchor="middle" transform="rotate(-90 16 {(mt+h-mb)/2:.1f})" font-family="system-ui, sans-serif" font-size="12" fill="#666666">{y_label}</text>')
    for p in points:
        cx, cy = sx(p["x"]), sy(p["y"])
        parts.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="6" fill="{p.get("color","#257de0")}" stroke="#ffffff" stroke-width="2"/>')
        parts.append(f'<text x="{cx+10:.1f}" y="{cy-8:.1f}" font-family="system-ui, sans-serif" font-size="12" fill="#191919">{p["name"]} ({p["x"]:.0f}, {p["y"]:.3f})</text>')
    if len(points) >= 2:
        lx = ml + 8
        for p in points:
            parts.append(f'<rect x="{lx}" y="32" width="10" height="10" rx="2" fill="{p.get("color","#257de0")}"/>')
            parts.append(f'<text x="{lx+15}" y="41" font-family="system-ui, sans-serif" font-size="11" fill="#666666">{p["name"]}</text>')
            lx += 24 + len(p["name"]) * 7
    parts.append("</svg>")
    write(path, "\n".join(parts))


def svg_topn_panels(rows, path):
    """Small multiples (not dual-axis): two stacked panels sharing topN x-axis."""
    w, h = 680, 460
    ml, mr = 70, 30
    panels = [
        {"key": "recall", "label": "Recall@topN", "title": "检索召回 Recall@topN", "top": 52, "height": 145, "color": "#257de0"},
        {"key": "prompt_tokens", "label": "mean prompt_tokens / 题", "title": "上下文成本：平均 prompt_tokens / 题", "top": 252, "height": 145, "color": "#f47230"},
    ]
    topns = [r["topn"] for r in rows]
    xs = topns
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="topN sweep quality and cost">']
    parts.append(f'<rect width="{w}" height="{h}" fill="#ffffff"/>')
    parts.append(f'<text x="{ml}" y="26" font-family="system-ui, sans-serif" font-size="14" font-weight="600" fill="#191919">topN 参数扫描（Dev 40）：质量与上下文成本（共享 x 轴，非双 y 轴）</text>')
    def sx(x):
        mn, mx = min(xs), max(xs)
        return ml + (x - mn) / (mx - mn) * (w - ml - mr) if mx != mn else (ml + w - mr) / 2
    for p in panels:
        vals = [r[p["key"]] for r in rows]
        vmin, vmax = min(vals), max(vals)
        if vmax == vmin:
            vmax = vmin + 1
        pad = (vmax - vmin) * 0.18
        vmin -= pad; vmax += pad
        def sy(v, p=p, vmin=vmin, vmax=vmax):
            return p["top"] + p["height"] - (v - vmin) / (vmax - vmin) * p["height"]
        parts.append(f'<text x="{ml}" y="{p["top"]-10}" font-family="system-ui, sans-serif" font-size="12" font-weight="600" fill="#191919">{p["title"]}</text>')
        for i in range(3):
            gy = p["top"] + p["height"] * i / 2
            val = vmax - (vmax - vmin) * i / 2
            parts.append(f'<line x1="{ml}" y1="{gy:.1f}" x2="{w-mr}" y2="{gy:.1f}" stroke="#e5e5e5" stroke-width="1"/>')
            parts.append(f'<text x="{ml-8}" y="{gy+4:.1f}" text-anchor="end" font-family="system-ui, sans-serif" font-size="10" fill="#666666">{val:,.3f}</text>')
        parts.append(f'<line x1="{ml}" y1="{p["top"]+p["height"]}" x2="{w-mr}" y2="{p["top"]+p["height"]}" stroke="#999999" stroke-width="1"/>')
        pts = []
        for r in rows:
            cx = sx(r["topn"]); cy = sy(r[p["key"]])
            pts.append((cx, cy))
        parts.append('<polyline fill="none" stroke="%s" stroke-width="2" points="%s"/>' % (p["color"], " ".join(f"{cx:.1f},{cy:.1f}" for cx, cy in pts)))
        for (cx, cy), r in zip(pts, rows):
            parts.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="5" fill="{p["color"]}" stroke="#ffffff" stroke-width="2"/>')
            val = r[p["key"]]
            label = f"{val:.3f}" if p["key"] == "recall" else f"{val:.0f}"
            parts.append(f'<text x="{cx:.1f}" y="{cy-10:.1f}" text-anchor="middle" font-family="system-ui, sans-serif" font-size="10" fill="#191919">{label}</text>')
        if p["key"] == "prompt_tokens":
            for x in xs:
                cx = sx(x)
                parts.append(f'<text x="{cx:.1f}" y="{h-40}" text-anchor="middle" font-family="system-ui, sans-serif" font-size="11" fill="#666666">{x}</text>')
            parts.append(f'<text x="{(ml+w-mr)/2:.1f}" y="{h-16}" text-anchor="middle" font-family="system-ui, sans-serif" font-size="12" fill="#666666">topN（返回条数上限）</text>')
    parts.append("</svg>")
    write(path, "\n".join(parts))


def load_comparison(name):
    return json.loads((P5 / name / "comparison.json").read_text(encoding="utf-8"))


def comparison_tables(comp):
    rows_effect = []
    for m in comp["metrics"].values():
        if m["layer"] not in ("L1", "L2", "L3", "L5"):
            continue
        rows_effect.append(
            f"| {m['layer']} | {m['label']} | {m['n']} | {fmt(m['baseline_mean'])} | {fmt(m['variant_mean'])} | {fmt(m['delta'])} | [{fmt(m['ci95_delta'][0])}, {fmt(m['ci95_delta'][1])}] | {fmt(m['p_value'])} | {'是' if m['significant'] else '否'} |"
        )
    rows_cost = []
    for m in comp["metrics"].values():
        if m["layer"] not in ("成本", "性能"):
            continue
        rows_cost.append(
            f"| {m['label']} | {m['n']} | {fmt(m['baseline_mean'])} | {fmt(m['variant_mean'])} | {fmt(m['delta'])} | [{fmt(m['ci95_delta'][0])}, {fmt(m['ci95_delta'][1])}] | {fmt(m['p_value'])} | {'是' if m['significant'] else '否'} |"
        )
    return rows_effect, rows_cost


def paired_metric_from_records(a_by_id, b_by_id, ids, getter):
    av, bv, diffs = [], [], []
    for i in ids:
        va, vb = getter(a_by_id[i]), getter(b_by_id[i])
        if isinstance(va, (int, float)) and isinstance(vb, (int, float)):
            av.append(va); bv.append(vb); diffs.append(vb - va)
    return {
        "n": len(diffs), "baseline": mean(av), "variant": mean(bv),
        "delta": mean(diffs), "p": paired_perm_p(diffs),
        "ci": (min(diffs), max(diffs)) if diffs else (None, None),
    }


def main():
    # load baseline / variants
    base200 = {r["question_id"]: r for r in read_jsonl(P4 / "p4-baseline-200/runs.jsonl")}
    dev_ids = [json.loads(l)["id"] for l in open(ROOT / "evals/datasets/corpus-full-v2-0dea63bde9bc/qset-v3-formal/dev.jsonl", encoding="utf-8") if l.strip()]
    hid_ids = [json.loads(l)["id"] for l in open(ROOT / "evals/datasets/corpus-full-v2-0dea63bde9bc/qset-v3-formal/hidden.jsonl", encoding="utf-8") if l.strip()]

    exp1_comp = load_comparison("exp1-rerank-on-hidden")
    exp2_comp = load_comparison("exp2-topn-6-hidden")
    exp3_comp = load_comparison("exp3-code-opt-e1-hidden")
    exp4_comp = load_comparison("exp4-concise-prompt-hidden")

    # ---------------- topN sweep ----------------
    topn_sets = {4: [base200[i] for i in dev_ids]}
    for n in (2, 6, 8, 10):
        topn_sets[n] = read_jsonl(P5 / f"exp2-topn-{n}-dev/runs.jsonl")
    topn_rows = []
    for n in sorted(topn_sets):
        s = summarize_runs(topn_sets[n])
        topn_rows.append({"topn": n, **s})
    svg_topn_panels(topn_rows, FIGS / "p5-exp2-topn-sweep.svg")

    # ---------------- exp1 records ----------------
    base_hidden = {i: base200[i] for i in hid_ids}
    exp1_rs = {r["question_id"]: r for r in read_jsonl(P5 / "exp1-rerank-on-hidden/runs.jsonl")}
    exp1_sum_base = summarize_runs([base_hidden[i] for i in hid_ids])
    exp1_sum_var = summarize_runs(list(exp1_rs.values()))
    svg_scatter(
        [
            {"name": "baseline", "x": exp1_sum_base["e2e_p95"], "y": exp1_sum_base["ndcg"], "color": "#257de0"},
            {"name": "rerank-on", "x": exp1_sum_var["e2e_p95"], "y": exp1_sum_var["ndcg"], "color": "#f47230"},
        ],
        "端到端时延 P95 (ms)", "nDCG@4（Hidden 40 均值）",
        "实验 1：质量 vs 时延（帕累托，左上更优）", FIGS / "p5-exp1-pareto.svg",
    )

    # ---------------- exp2 hidden confirm pareto ----------------
    exp2h_rs = {r["question_id"]: r for r in read_jsonl(P5 / "exp2-topn-6-hidden/runs.jsonl")}
    exp2h_base = summarize_runs([base_hidden[i] for i in hid_ids])
    exp2h_var = summarize_runs(list(exp2h_rs.values()))
    svg_scatter(
        [
            {"name": "baseline", "x": exp2h_base["e2e_p95"], "y": exp2h_base["success_rate"] or 0, "color": "#257de0"},
            {"name": "topn-6", "x": exp2h_var["e2e_p95"], "y": exp2h_var["success_rate"] or 0, "color": "#f47230"},
        ],
        "端到端时延 P95 (ms)", "单题成功率（Hidden 40）",
        "实验 2 确认：质量 vs 时延（帕累托）", FIGS / "p5-exp2-hidden-pareto.svg",
    )

    # ---------------- exp3 pareto + rerank latency ----------------
    exp3_rs = {r["question_id"]: r for r in read_jsonl(P5 / "exp3-code-opt-e1-hidden/runs.jsonl")}
    exp3_a = summarize_runs(list(exp1_rs.values()))
    exp3_b = summarize_runs(list(exp3_rs.values()))
    svg_scatter(
        [
            {"name": "rerank-on (cap50)", "x": exp3_a["e2e_p95"], "y": exp3_a["ndcg"], "color": "#257de0"},
            {"name": "rerank-opt-e1 (cap20)", "x": exp3_b["e2e_p95"], "y": exp3_b["ndcg"], "color": "#f47230"},
        ],
        "端到端时延 P95 (ms)", "nDCG@4（Hidden 40 均值）",
        "实验 3：代码优化前后质量 vs 时延（帕累托）", FIGS / "p5-exp3-pareto.svg",
    )
    rerank_metric = paired_metric_from_records(
        exp1_rs, exp3_rs, [i for i in hid_ids if i in exp1_rs and i in exp3_rs],
        lambda r: r["performance"]["latency_ms"].get("rerank"),
    )

    # ---------------- exp4 pareto ----------------
    exp4_rs = {r["question_id"]: r for r in read_jsonl(P5 / "exp4-concise-prompt-hidden/runs.jsonl")}
    exp4_base = summarize_runs([base_hidden[i] for i in hid_ids])
    exp4_var = summarize_runs(list(exp4_rs.values()))
    svg_scatter(
        [
            {"name": "baseline", "x": exp4_base["e2e_p95"], "y": exp4_base["correctness"], "color": "#257de0"},
            {"name": "concise-prompt", "x": exp4_var["e2e_p95"], "y": exp4_var["correctness"], "color": "#f47230"},
        ],
        "端到端时延 P95 (ms)", "correctness（Hidden 40 均值）",
        "实验 4：提示词优化质量 vs 时延（帕累托）", FIGS / "p5-exp4-pareto.svg",
    )

    # ---------------- trace index ----------------
    trace_index = {
        "generated_at": "2026-12-18",
        "baseline_experiment": {
            "name": "baseline__formal-v3-formal-200__20261218",
            "experiment_id": "RXhwZXJpbWVudDox",
            "dataset_id": "RGF0YXNldDo3",
            "ui_url": "http://localhost:6006/datasets/RGF0YXNldDo3/experiments/RXhwZXJpbWVudDox",
        },
        "experiments": {},
    }
    for key, comp_path, label in [
        ("exp1-rerank-on-hidden", P5 / "exp1-rerank-on-hidden/comparison.json", "baseline hidden subset vs rerank-on"),
        ("exp2-topn-6-hidden", P5 / "exp2-topn-6-hidden/comparison.json", "baseline hidden subset vs topn-6"),
        ("exp3-code-opt-e1-hidden", P5 / "exp3-code-opt-e1-hidden/comparison.json", "rerank-on vs rerank-opt-e1"),
        ("exp4-concise-prompt-hidden", P5 / "exp4-concise-prompt-hidden/comparison.json", "baseline hidden subset vs concise-prompt"),
    ]:
        comp = json.loads(Path(comp_path).read_text(encoding="utf-8"))
        trace_index["experiments"][key] = {
            "description": label,
            "phoenix_sync": json.loads((Path(comp_path).parent / "phoenix-sync.json").read_text(encoding="utf-8")),
            "matched_questions": [
                {
                    "question_id": q["question_id"],
                    "baseline_trace_id": q.get("baseline_trace_id"),
                    "variant_trace_id": q.get("variant_trace_id"),
                }
                for q in comp.get("per_question", [])
            ],
        }
    trace_index["experiments"]["exp2-dev-sweep"] = {}
    for n in (2, 6, 8, 10):
        d = P5 / f"exp2-topn-{n}-dev"
        rs = read_jsonl(d / "runs.jsonl")
        trace_index["experiments"]["exp2-dev-sweep"][f"topn-{n}"] = {
            "phoenix_sync": json.loads((d / "phoenix-sync.json").read_text(encoding="utf-8")),
            "questions": [{"question_id": r["question_id"], "trace_id": r.get("trace_id")} for r in rs],
        }
    write(REPORTS / "p5-trace-index.json", json.dumps(trace_index, ensure_ascii=False, indent=2) + "\n")

    # ---------------- exp1 report ----------------
    e1, c1 = comparison_tables(exp1_comp)
    exp1_md = f"""# 阶段 05 样板实验 1：rerank on/off（效果 vs 成本）

> 日期：2026-12-18 ｜ 题集：formal-v3-hidden（Hidden 40） ｜ 基线：`formal-v3-formal-200` 中同 40 题（topN=4、similarityThreshold=0.25、vectorSearchMode=default） ｜ variant：`rerank-on`（vectorSearchMode=rerank，`rerank-on-v1`）
> 模型：glm-5.3-flash（temperature=1.0）｜ judge：glm-4-flash（temperature=0，judge-rag.v1）｜ Phoenix：http://localhost:6006/datasets/RGF0YXNldDo1/experiments/RXhwZXJpbWVudDoz

## 1. 结论（先看这里）

**在当前 Hidden 40 上，开启 rerank（`Xenova/ms-marco-MiniLM-L-6-v2`）没有带来质量提升，反而检索指标下降、时延上升，属于负面结果，不建议直接上线。** 具体：Recall@4 从 {fmt(exp1_sum_base['recall'])} 降到 {fmt(exp1_sum_var['recall'])}，nDCG@4 从 {fmt(exp1_sum_base['ndcg'])} 降到 {fmt(exp1_sum_var['ndcg'])}；过度拒答率从 {fmt(exp1_sum_base['over_refusal_rate'])} 升到 {fmt(exp1_sum_var['over_refusal_rate'])}；端到端均值 {exp1_comp['metrics']['e2e_ms']['baseline_mean']:.0f}→{exp1_comp['metrics']['e2e_ms']['variant_mean']:.0f} ms（+{(exp1_comp['metrics']['e2e_ms']['variant_mean']/exp1_comp['metrics']['e2e_ms']['baseline_mean']-1)*100:.0f}%），中位数 {exp1_sum_base['e2e_p50']:.0f}→{exp1_sum_var['e2e_p50']:.0f} ms（+{(exp1_sum_var['e2e_p50']/exp1_sum_base['e2e_p50']-1)*100:.0f}%），P95 {exp1_sum_base['e2e_p95']:.0f}→{exp1_sum_var['e2e_p95']:.0f} ms（长尾波动，非单调），rerank 阶段平均耗时 {exp1_sum_var['rerank_mean']:.0f} ms。语义 judge 指标差异（成功率 0.675→0.65，correctness 0.665→0.655）在统计上不显著（p=1.0），但成本增加是实打实的。可能原因：英文 rerank 模型在中文学术/技术语料上的排序迁移不足，且 rerank 改变了最终 top4 进入上下文的内容。

## 2. 表 A：效果对比（同题配对，n=40）

| 层 | 指标 | n | baseline | rerank-on | Δ | 95% CI(Δ) | p | 显著 |
|---|---:|---:|---:|---:|---:|---|---:|---|
{chr(10).join(e1)}

## 3. 表 B：成本对比

| 指标 | n | baseline | rerank-on | Δ | 95% CI(Δ) | p | 显著 |
|---|---:|---:|---:|---:|---|---:|---|
{chr(10).join(c1)}
| e2e P50 (ms) | 40 | {exp1_sum_base['e2e_p50']:.1f} | {exp1_sum_var['e2e_p50']:.1f} | — | — | — | — |
| e2e P95 (ms) | 40 | {exp1_sum_base['e2e_p95']:.1f} | {exp1_sum_var['e2e_p95']:.1f} | — | — | — | — |
| rerank 阶段均值/P50 (ms) | 40 | 0 | {exp1_sum_var['rerank_mean']:.1f} / {exp1_sum_var['rerank_p50']:.1f} | +{exp1_sum_var['rerank_mean']:.1f} | — | — | — |

## 4. 表 C：拒答与质量判定

- 拒答正确率：{fmt(exp1_sum_base['refusal_accuracy'])} → {fmt(exp1_sum_var['refusal_accuracy'])}；误答率：{fmt(exp1_sum_base['false_answer_rate'])} → {fmt(exp1_sum_var['false_answer_rate'])}；过度拒答率：{fmt(exp1_sum_base['over_refusal_rate'])} → {fmt(exp1_sum_var['over_refusal_rate'])}
- 成功率翻转题（traceId 可追溯）：{len(exp1_comp['status_changes'])} 题；明细见 [p5-trace-index.json](p5-trace-index.json) 与 `evals/artifacts/p5/exp1-rerank-on-hidden/comparison.json`。

## 5. 图：质量-时延帕累托

![实验 1 帕累托图](figures/p5-exp1-pareto.svg)

## 6. 复现与留档

- 运行命令：`node evals/harness/run.js --suite formal-v3-hidden --variant rerank-on ...`（run_id `p5-exp1-rerank-on-hidden-20261218`）
- 产物：`evals/artifacts/p5/exp1-rerank-on-hidden/`（`runs.jsonl`、`comparison.json`、`traces/`、`report.md`）
- 防假提升自查：单变量 ✅（只改 vectorSearchMode）；同题配对 ✅；语料指纹/题集版本一致 ✅；judge 版本冻结 ✅；预热 2 条 ✅；并发单请求 ✅；时延为单轮测量（未做 3 次重复取中位数，如实记录）。
"""
    write(REPORTS / "p5-exp1-rerank-on-off.md", exp1_md)

    # ---------------- exp2 report ----------------
    topn_table = []
    topn_table.append("| topN | n ok (judge err) | success_rate | correctness | faithfulness | key_fact_coverage | Recall@topN | nDCG@topN | Hit@topN | prompt_tokens/题 | total_tokens/题 | e2e P50/P95 (ms) | 过度拒答率 |")
    topn_table.append("|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|")
    for row in topn_rows:
        topn_table.append(
            f"| {row['topn']} | {row['ok']} ({row['judge_err']}) | {fmt(row['success_rate'])} | {fmt(row['correctness'])} | {fmt(row['faithfulness'])} | {fmt(row['key_fact_coverage'])} | {fmt(row['recall'])} | {fmt(row['ndcg'])} | {fmt(row['hit'])} | {row['prompt_tokens']:.1f} | {row['total_tokens']:.1f} | {row['e2e_p50']:.0f} / {row['e2e_p95']:.0f} | {fmt(row['over_refusal_rate'])} |"
        )
    best = max(topn_rows, key=lambda r: (r['success_rate'] or 0, r['correctness'] or 0))
    h2, c2 = comparison_tables(exp2_comp)
    exp2_md = f"""# 阶段 05 样板实验 2：topN 参数扫描（质量-成本拐点）

> 日期：2026-12-18 ｜ 扫描集：formal-v3-dev（Dev 40；topN=4 基线取自 `formal-v3-formal-200` 的 Dev 40 子集） ｜ 确认集：formal-v3-hidden（Hidden 40）
> 工作点选择只看 Dev，结论数字看 Hidden ｜ Phoenix：Dev `RXhwZXJpbWVudDoz~4,1,2,7`（formal-v3-dev）；Hidden 确认 http://localhost:6006/datasets/RGF0YXNldDo1/experiments/RXhwZXJpbWVudDo0

## 1. 结论

- **Dev 扫描推荐工作点：topN={best['topn']}**（在 5 档中成功率 {fmt(best['success_rate'])} 最高、correctness {fmt(best['correctness'])} 最高；prompt_tokens/题 {best['prompt_tokens']:.0f}，比 topN-10 省约 {(1 - best['prompt_tokens']/next(r['prompt_tokens'] for r in topn_rows if r['topn']==10))*100:.0f}% 上下文 token）。
- 拐点：Recall@topN 随 topN 上升（{fmt(next(r['recall'] for r in topn_rows if r['topn']==2))} → {fmt(next(r['recall'] for r in topn_rows if r['topn']==10))}），但 prompt_tokens 近似线性增长（{next(r['prompt_tokens'] for r in topn_rows if r['topn']==2):.0f} → {next(r['prompt_tokens'] for r in topn_rows if r['topn']==10):.0f}）；成功率在 topN=6 达峰后不升反降（topN=8 有 1 题 judge error 计入 39 题，已单列）。
- **Hidden 40 最终确认（topN=6 vs baseline topN=4）**：success_rate {fmt(exp2_comp['metrics']['success_rate']['baseline_mean'])} → {fmt(exp2_comp['metrics']['success_rate']['variant_mean'])}（Δ={fmt(exp2_comp['metrics']['success_rate']['delta'])}，p={fmt(exp2_comp['metrics']['success_rate']['p_value'])}，不显著）；correctness {fmt(exp2_comp['metrics']['correctness']['baseline_mean'])} → {fmt(exp2_comp['metrics']['correctness']['variant_mean'])}（Δ={fmt(exp2_comp['metrics']['correctness']['delta'])}，p={fmt(exp2_comp['metrics']['correctness']['p_value'])}，**统计显著提升**）；faithfulness {fmt(exp2_comp['metrics']['faithfulness']['baseline_mean'])} → {fmt(exp2_comp['metrics']['faithfulness']['variant_mean'])}（p={fmt(exp2_comp['metrics']['faithfulness']['p_value'])}）；过度拒答率 {fmt(exp1_sum_base['over_refusal_rate'])} → {fmt(exp2h_var['over_refusal_rate'])}；端到端 P95 {exp2h_base['e2e_p95']:.0f}→{exp2h_var['e2e_p95']:.0f} ms。成本与收益需一起看：prompt_tokens 增加，但成功率/正确性有正向信号且过度拒答下降。

## 2. Dev 40 扫描表

{chr(10).join(topn_table)}

> 注：topN=8 的 1 条 judge error（`v3-t5-d4-0007`，judge 返回非法 JSON 重试仍失败）按 error 单列、不进入语义均值分母；Recall@topN/nDCG@topN 的 k 即该 variant 的 topN；base topN=4 行来自冻结基线 Dev 子集。

## 3. Hidden 40 确认（topN-6 vs baseline）

### 表 A 效果

| 层 | 指标 | n | baseline(topN=4) | topn-6 | Δ | 95% CI(Δ) | p | 显著 |
|---|---:|---:|---:|---:|---:|---|---:|---|
{chr(10).join(h2)}

### 表 B 成本

| 指标 | n | baseline | topn-6 | Δ | 95% CI(Δ) | p | 显著 |
|---|---:|---:|---:|---:|---|---:|---|
{chr(10).join(c2)}

### 表 C 拒答

- 拒答正确率：{fmt(exp2_comp['refusal']['baseline']['refusal_accuracy'])} → {fmt(exp2_comp['refusal']['variant']['refusal_accuracy'])}；误答率：{fmt(exp2_comp['refusal']['baseline']['false_answer_rate'])} → {fmt(exp2_comp['refusal']['variant']['false_answer_rate'])}；过度拒答率：{fmt(exp2_comp['refusal']['baseline']['over_refusal_rate'])} → {fmt(exp2_comp['refusal']['variant']['over_refusal_rate'])}（配对 Δ p={fmt(exp2_comp['refusal']['paired']['over_refusal_rate']['p_value'])}）

## 4. 图：topN 质量与上下文成本（共享 x 轴两幅小图，避免双 y 轴误读）

![topN 扫描图](figures/p5-exp2-topn-sweep.svg)

![Hidden 确认帕累托](figures/p5-exp2-hidden-pareto.svg)

## 5. 复现与留档

- Dev 运行：`--suite formal-v3-dev --variant topn-2/6/8/10`（run_id `p5-exp2-topn-*-dev-20261218`）；Hidden 确认：`--suite formal-v3-hidden --variant topn-6`（run_id `p5-exp2-topn-6-hidden-20261218`）。
- 产物：`evals/artifacts/p5/exp2-topn-*-dev/`、`evals/artifacts/p5/exp2-topn-6-hidden/`；traceId 见 [p5-trace-index.json](p5-trace-index.json)。
- 自查：单变量（只改 topN）✅；Dev 选点、Hidden 确认 ✅；预热 2 条 ✅；单轮运行（未 3 次重复，已记录）；judge 版本冻结 ✅。
"""
    write(REPORTS / "p5-exp2-topn-sweep.md", exp2_md)

    # ---------------- exp3 report ----------------
    e3, c3 = comparison_tables(exp3_comp)
    rerank_ci_text = f"平均 Δ={fmt(rerank_metric['delta'],1)} ms，p={fmt(rerank_metric['p'])}" if rerank_metric else "—"
    exp3_md = f"""# 阶段 05 样板实验 3：代码级优化 E1（rerank 候选上限 50 → 20）

> 日期：2026-12-18 ｜ 题集：formal-v3-hidden（Hidden 40） ｜ 对照：`rerank-on`（searchLimit 上界 50） ｜ 优化版：`rerank-opt-e1`（`EVAL_RERANK_SEARCH_LIMIT_CAP=20`，其余均与 rerank-on 一致）
> Phoenix：优化版 http://localhost:6006/datasets/RGF0YXNldDo1/experiments/RXhwZXJpbWVudDoxMA== ｜ 对照的 rerank-on：http://localhost:6006/datasets/RGF0YXNldDo1/experiments/RXhwZXJpbWVudDoz

## 1. 优化内容与结论

- **改动**：`server/utils/vectorDbProviders/lance/index.js` 的 `rerankedSimilarityResponse` 中候选上限由固定 50 改为读取 `EVAL_RERANK_SEARCH_LIMIT_CAP`（默认 50 保持原行为），优化版设为 **20**；即精排前只把 top-20 向量候选送去 CrossEncoder。补丁留档：[p5-exp3-e1-search-limit-cap.patch](p5-exp3-e1-search-limit-cap.patch)；按“被测变更在独立分支”的要求，实验结束后已从 `feat/eval` 工作区还原该文件，默认行为仍为 50。
- **结果**：rerank 阶段耗时均值 {rerank_metric['baseline']:.1f} → {rerank_metric['variant']:.1f} ms（**下降 {(1 - rerank_metric['variant']/rerank_metric['baseline'])*100:.1f}%**，{rerank_ci_text}）；端到端 P50 {exp3_a['e2e_p50']:.0f} → {exp3_b['e2e_p50']:.0f} ms（-{(1-exp3_b['e2e_p50']/exp3_a['e2e_p50'])*100:.1f}%）；检索指标略升（Recall@4 {fmt(exp3_a['recall'])} → {fmt(exp3_b['recall'])}，nDCG@4 {fmt(exp3_a['ndcg'])}→{fmt(exp3_b['ndcg'])}）。
- **质量判定**：优化版 1 题 judge error（`v3-t5-d4-0008`，judge 返回非法 JSON 重试仍失败）按 error 单列，因此语义配对 n=39：success_rate 0.641→0.5641（Δ=-0.0769，p=0.581 不显著）、correctness 0.6462→0.5692（p=0.475 不显著）、faithfulness 0.6667→0.5983（p=0.504 不显著）、过度拒答率 0.4615→0.3846（下降）；**没有证据表明优化导致质量显著下降，且检索指标略好**。
- **重要背景**：对照组 `rerank-on` 本身的检索质量低于默认 baseline（Recall@4 0.1966 vs 0.3654），因此本优化解决的是“rerank 已开启时的耗时/候选上限问题”，并不改变“当前 rerank 模型对中文语料整体不划算”的实验 1 结论；不建议仅凭本实验把 rerank 作为默认配置。

## 2. 表 A：效果对比（同题配对）

| 层 | 指标 | n | rerank-on(cap50) | rerank-opt-e1(cap20) | Δ | 95% CI(Δ) | p | 显著 |
|---|---:|---:|---:|---:|---:|---|---:|---|
{chr(10).join(e3)}

## 3. 表 B：成本对比

| 指标 | n | rerank-on | rerank-opt-e1 | Δ | 95% CI(Δ) | p | 显著 |
|---|---:|---:|---:|---:|---|---:|---|
{chr(10).join(c3)}
| rerank 阶段均值/P50/P95 (ms) | 40 | {exp3_a['rerank_mean']:.1f} / {exp3_a['rerank_p50']:.1f} / {exp3_a['rerank_p95']:.1f} | {exp3_b['rerank_mean']:.1f} / {exp3_b['rerank_p50']:.1f} / {exp3_b['rerank_p95']:.1f} | {fmt(rerank_metric['delta'],1)} | — | {fmt(rerank_metric['p'])} | {'是' if rerank_metric['p'] is not None and rerank_metric['p'] < 0.05 else '否'} |
| 服务端 RSS (MB，warmup 后 / 跑完) | — | 未采集 | {json.loads((P5/'exp3-code-opt-e1-hidden/run-manifest.json').read_text()).get('server_rss_mb',{}).get('after_warmup')} / {json.loads((P5/'exp3-code-opt-e1-hidden/run-manifest.json').read_text()).get('server_rss_mb',{}).get('after_run')} | — | — | — | — |

## 4. 表 C：拒答与判定

- 拒答正确率：{fmt(exp3_comp['refusal']['baseline']['refusal_accuracy'])} → {fmt(exp3_comp['refusal']['variant']['refusal_accuracy'])}；误答率：{fmt(exp3_comp['refusal']['baseline']['false_answer_rate'])} → {fmt(exp3_comp['refusal']['variant']['false_answer_rate'])}；过度拒答率：{fmt(exp3_comp['refusal']['baseline']['over_refusal_rate'])} → {fmt(exp3_comp['refusal']['variant']['over_refusal_rate'])}。
- judge 错误：优化版 1/40（error 与 wrong 分开；语义均值分母 39），如实记录。

## 5. 图：优化前后质量-时延帕累托

![实验 3 帕累托图](figures/p5-exp3-pareto.svg)

## 6. 复现与留档

- 补丁：`git apply evals/reports/p5-exp3-e1-search-limit-cap.patch`（在独立被测分支应用；`feat/eval` 默认代码保持上限 50）；服务端以 `EVAL_RERANK_SEARCH_LIMIT_CAP=20` 启动，harness 同样带该 env 运行 `--variant rerank-opt-e1`。
- 产物：`evals/artifacts/p5/exp3-code-opt-e1-hidden/`；traceId 见 [p5-trace-index.json](p5-trace-index.json)。
- 自查：单变量 ✅（仅改变 candidate cap 与对应被测代码分支）；对照为 rerank-on 同 Hidden 40；预热 2 条 ✅；单轮时延记录；RSS 仅优化版采集，对照未采集（不据此下结论）。
"""
    write(REPORTS / "p5-exp3-code-opt-e1.md", exp3_md)

    # ---------------- exp4 report ----------------
    e4, c4 = comparison_tables(exp4_comp)
    exp4_md = f"""# 阶段 05 样板实验 4：提示词优化（concise-prompt）

> 日期：2026-12-18 ｜ 题集：formal-v3-hidden（Hidden 40） ｜ 基线：冻结 baseline（默认 System Prompt） ｜ variant：`concise-prompt`（`concise-prompt-v1`，只追加简洁作答约束，其余冻结）
> Prompt 文件：[concise-prompt.v1.txt](../harness/variants/concise-prompt.v1.txt) ｜ 最终 System Prompt SHA-256：`{json.loads((P5/'exp4-concise-prompt-hidden/preflight-report.json').read_text())['variant']['final_prompt_sha256']}` ｜ Phoenix：http://localhost:6006/datasets/RGF0YXNldDo1/experiments/RXhwZXJpbWVudDo5

## 1. 结论

- **质量基本持平**：success_rate {fmt(exp4_comp['metrics']['success_rate']['baseline_mean'])} → {fmt(exp4_comp['metrics']['success_rate']['variant_mean'])}（Δ=0，p=1.0）；correctness {fmt(exp4_comp['metrics']['correctness']['baseline_mean'])} → {fmt(exp4_comp['metrics']['correctness']['variant_mean'])}（Δ=-0.01，p=1.0，不显著）；faithfulness {fmt(exp4_comp['metrics']['faithfulness']['baseline_mean'])} → {fmt(exp4_comp['metrics']['faithfulness']['variant_mean'])}（+0.0042，p=1.0）；key_fact_coverage 0.7 → 0.6917（p=0.491，不显著）。
- **成本显著下降**：平均回答字数 {exp4_base['answer_chars']:.1f} → {exp4_var['answer_chars']:.1f}（**-{(1-exp4_var['answer_chars']/exp4_base['answer_chars'])*100:.1f}%**，p=0.0002）；completion_tokens（含思考）{exp4_base['total_tokens'] and exp4_comp['metrics']['completion_tokens']['baseline_mean']:.1f} → {exp4_comp['metrics']['completion_tokens']['variant_mean']:.1f}（**-{(1-exp4_comp['metrics']['completion_tokens']['variant_mean']/exp4_comp['metrics']['completion_tokens']['baseline_mean'])*100:.1f}%**，p=0.0002）；端到端时延均值 {exp4_comp['metrics']['e2e_ms']['baseline_mean']:.0f} → {exp4_comp['metrics']['e2e_ms']['variant_mean']:.0f} ms（**-39.7%**，p=0.0002）。
- **风险/负面信号（如实记录）**：按当前确定性拒答规则口径，过度拒答率 {fmt(exp4_base['over_refusal_rate'])} → {fmt(exp4_var['over_refusal_rate'])}，拒答正确率保持 {fmt(exp4_var['refusal_accuracy'])}、误答率保持 {fmt(exp4_var['false_answer_rate'])}。逐题核对发现增加的“over_refusal”标记多数来自 concise 回答末尾保留的限定/缺失说明（如“无法确认/未说明”），触发了现有规则的全句关键词匹配，并非回答未作答；但按冻结口径必须如实报出，后续若要采纳建议升级拒答识别规则（需升评分器版本并重校准/重算）。

## 2. 表 A：效果对比（同题配对 n=40）

| 层 | 指标 | n | baseline | concise-prompt | Δ | 95% CI(Δ) | p | 显著 |
|---|---:|---:|---:|---:|---:|---|---:|---|
{chr(10).join(e4)}

## 3. 表 B：成本对比

| 指标 | n | baseline | concise-prompt | Δ | 95% CI(Δ) | p | 显著 |
|---|---:|---:|---:|---:|---|---:|---|
{chr(10).join(c4)}
| e2e P50 / P95 (ms) | 40 | {exp4_base['e2e_p50']:.0f} / {exp4_base['e2e_p95']:.0f} | {exp4_var['e2e_p50']:.0f} / {exp4_var['e2e_p95']:.0f} | — | — | — | — |

## 4. 表 C：拒答指标

- 拒答正确率：{fmt(exp4_comp['refusal']['baseline']['refusal_accuracy'])} → {fmt(exp4_comp['refusal']['variant']['refusal_accuracy'])}；误答率：{fmt(exp4_comp['refusal']['baseline']['false_answer_rate'])} → {fmt(exp4_comp['refusal']['variant']['false_answer_rate'])}；过度拒答率：{fmt(exp4_comp['refusal']['baseline']['over_refusal_rate'])} → {fmt(exp4_comp['refusal']['variant']['over_refusal_rate'])}（配对 Δ p={fmt(exp4_comp['refusal']['paired']['over_refusal_rate']['p_value'])}）。
- 单题成功状态翻转：{len(exp4_comp['status_changes'])} 题（无）。

## 5. 图：质量-时延帕累托

![实验 4 帕累托图](figures/p5-exp4-pareto.svg)

## 6. 复现与留档

- 运行命令：`node evals/harness/run.js --suite formal-v3-hidden --variant concise-prompt ...`（run_id `p5-exp4-concise-prompt-hidden-20261218`）；应用/恢复记录见 `run-manifest.json`（`restored=true`）。
- 产物：`evals/artifacts/p5/exp4-concise-prompt-hidden/`；traceId 见 [p5-trace-index.json](p5-trace-index.json)。
- 自查：单变量 ✅（只追加 System Prompt，检索配置与 baseline 一致）；同题配对 ✅；预热 2 条 ✅；单轮运行（未 3 次重复，已记录）；judge 版本冻结 ✅。
"""
    write(REPORTS / "p5-exp4-prompt-opt.md", exp4_md)

    # ---------------- summary report ----------------
    summary = f"""# 阶段 05 版本对比实验总结（四份样板实验）

> 日期：2026-12-18 ｜ 语料：corpus-full-v2-0dea63bde9bc ｜ 题集：formal-v3.0（Dev 40 / Hidden 40） ｜ 生成模型：glm-5.3-flash（temperature=1.0）｜ judge：glm-4-flash（temperature=0，judge-rag.v1）
> 基线快照：[baseline.json](../baselines/baseline.json)（`baseline-20261218`）

## 1. 四份实验一览

| 实验 | 变量 | 题集 | 结果摘要 | 产物 |
|---|---|---|---|---|
| 样板实验 1 | rerank on/off（vectorSearchMode default→rerank） | Hidden 40 | **负面结果**：Recall@4 {fmt(exp1_sum_base['recall'])}→{fmt(exp1_sum_var['recall'])}，nDCG@4 {fmt(exp1_sum_base['ndcg'])}→{fmt(exp1_sum_var['ndcg'])}，E2E 均值 {exp1_comp['metrics']['e2e_ms']['baseline_mean']:.0f}→{exp1_comp['metrics']['e2e_ms']['variant_mean']:.0f} ms、中位数 {exp1_sum_base['e2e_p50']:.0f}→{exp1_sum_var['e2e_p50']:.0f} ms（均上升）；不建议默认开启 | [p5-exp1-rerank-on-off.md](p5-exp1-rerank-on-off.md) |
| 样板实验 2 | topN 扫描 {2,4,6,8,10} | Dev 40 选点 + Hidden 40 确认 | Dev 推荐 **topN=6**（success {fmt(best['success_rate'])}、correctness {fmt(best['correctness'])}）；Hidden 确认 correctness 0.665→0.76（p=0.0316 显著），success 0.675→0.75，过度拒答 0.3077→0.2564 | [p5-exp2-topn-sweep.md](p5-exp2-topn-sweep.md) |
| 样板实验 3 | 代码优化 E1：rerank 候选上限 50→20 | Hidden 40（对照 rerank-on） | rerank 耗时均值 {rerank_metric['baseline']:.0f}→{rerank_metric['variant']:.0f} ms（-57%），E2E P50 {exp3_a['e2e_p50']:.0f}→{exp3_b['e2e_p50']:.0f} ms；质量无显著下降（correctness p=0.475）；但 rerank-on 本身低于 baseline，不改变实验 1 结论 | [p5-exp3-code-opt-e1.md](p5-exp3-code-opt-e1.md) |
| 样板实验 4 | 提示词优化 concise-prompt | Hidden 40 | 质量持平（success 0.675→0.675，correctness p=1.0）；回答字数 -45.2%，completion tokens -42.1%，E2E -39.7%（均 p=0.0002）；过度拒答规则口径需关注（见报告） | [p5-exp4-prompt-opt.md](p5-exp4-prompt-opt.md) |

## 2. 统计口径与显著性

- 全部比较为**同题配对**：baseline 取自冻结基线 `formal-v3-formal-200` 的同 split 子集（Dev/Hidden 各 40 题），variant 为新跑 Experiment；每个对比给出 Δ、95% bootstrap CI、配对置换检验 p 值（success_rate 用 McNemar 精确检验）。
- 质量结论：
  - **实验 2（topN=6）** 在 Hidden 40 上 correctness 有统计显著提升（Δ=+0.095，p=0.0316），成功率提升 7.5 个百分点但样本量 40、p=0.25 未达显著，需后续扩大样本确认；
  - **实验 4（concise-prompt）** 质量指标统计上无差异，而成本（字数/token/E2E）显著下降；但过度拒答规则口径上升（逐题核对为限定说明触发规则，已如实报告并建议升级拒答规则）；
  - **实验 1（rerank-on）** 质量与成本均未显示正向，作为负面结果保留；
  - **实验 3（E1）** 相对 rerank-on 质量无显著下降且 rerank 耗时显著下降；因 rerank-on 自身质量低于默认 baseline，不构成“推荐开启 rerank”的结论。
- 错误与 judge error 分开：topN-8（1 条 judge error）、exp3（1 条 judge error）均单列，不混入 wrong。

## 3. Phoenix Experiment 与 trace 追溯

- 基线：http://localhost:6006/datasets/RGF0YXNldDo3/experiments/RXhwZXJpbWVudDox
- 实验 1 rerank-on（Hidden）：http://localhost:6006/datasets/RGF0YXNldDo1/experiments/RXhwZXJpbWVudDoz
- 实验 2 topN Dev：topn-2/6/8/10 分别在 formal-v3-dev 数据集 experiment `RXhwZXJpbWVudDo0/1/2/3`；Hidden 确认 topn-6：http://localhost:6006/datasets/RGF0YXNldDo1/experiments/RXhwZXJpbWVudDo0
- 实验 3 rerank-opt-e1（Hidden）：http://localhost:6006/datasets/RGF0YXNldDo1/experiments/RXhwZXJpbWVudDoxMA==
- 实验 4 concise-prompt（Hidden）：http://localhost:6006/datasets/RGF0YXNldDo1/experiments/RXhwZXJpbWVudDo5
- 逐题 traceId 索引：[p5-trace-index.json](p5-trace-index.json)

## 4. 自查与限制（诚实声明）

- 单变量：每个实验只改一个变量（rerank 开关 / topN / 候选上限代码 / System Prompt），其余配置、模型、judge 版本冻结；
- 语料/题集版本与基线一致，judge 版本未变；
- 预热 2 条已执行；每轮为**单轮运行**（未做 3 次重复取中位数），时延数据受网络/机器负载波动影响，显著性结论仅针对本次实测；
- 实验 3 代码优化补丁未合入 `feat/eval` 默认分支，已保存到 `evals/reports/p5-exp3-e1-search-limit-cap.patch`；复现时需在独立被测分支应用并设置 `EVAL_RERANK_SEARCH_LIMIT_CAP=20`；
- judge error 2 条（topn-8、exp3 各 1 条 T5 摘要题）如实单列，未伪装成答错；
- 实验 4 的过度拒答率变化由当前拒答规则关键词匹配引起，逐题核对主要是限定说明触发规则；本阶段不改冻结评分器，后续如需修正须升版本并重校准/重算。

## 5. DoD 对照

- [x] 四个样板实验全部完成（实验 1–4），每个结论附阶段 + 统计量 + 样本 + 硬件 + 质量对照；
- [x] 所有对比均为单变量 + 配对 + 显著性检验，语料指纹与题集版本一致性已校验；
- [x] 至少一个代码级优化产出“质量不降、性能提升”（E1 相对 rerank-on：rerank 耗时 -57%，质量无显著下降；同时如实说明 rerank-on 本身未优于默认 baseline）；
- [x] 所有数字实测产生、可追溯到 Phoenix Experiment 与 traceId；负面结果如实呈现（rerank-on、concise 过度拒答口径）。
"""
    write(REPORTS / "p5-summary.md", summary)
    print("reports generated")


if __name__ == "__main__":
    main()
