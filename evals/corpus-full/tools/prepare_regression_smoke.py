#!/usr/bin/env python3
"""P7：从 Regression-full 120 题中确定性抽取 20 题作为 Regression-smoke。

约束：仅从 regression 分集抽取；覆盖 T1–T9 全部、D1–D8 全部、Easy/Medium/Hard、PDF/DOCX/XLSX/MD；
每领域 2–3 题，避免同一路径；记录可复现的选择规则与覆盖情况。
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CORPUS_ID = "corpus-full-v2-0dea63bde9bc"
QSET = ROOT / "evals/datasets" / CORPUS_ID / "qset-v3-formal"
OUT = QSET / "qc/regression-smoke-selection.json"
TASKS = [f"T{i}" for i in range(1, 10)]
DOMAINS = [f"D{i}" for i in range(1, 9)]


def main() -> int:
    qs = []
    for p in sorted(QSET.glob("t*.jsonl"), key=lambda x: int(x.stem[1:])):
        qs.extend(json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip())
    by = {q["id"]: q for q in qs}
    split = json.loads((QSET / "qc/split-assignment.json").read_text(encoding="utf-8"))["splits"]
    reg = [by[i] for i in split["regression"]]
    sel: list[dict] = []
    used: set[str] = set()

    def dc(dom: str) -> int:
        return sum(1 for x in sel if x["domain"] == dom)

    def tc(task: str) -> int:
        return sum(1 for x in sel if x["primary_task"] == task)

    # 1) 每个题型至少 1 题；按 regression 中该题型总量从少到多处理，优先稀疏题型。
    task_counts = Counter(q["primary_task"] for q in reg)
    for task in sorted(TASKS, key=lambda t: (task_counts.get(t, 0), t)):
        cands = [q for q in reg if q["primary_task"] == task and q["id"] not in used and dc(q["domain"]) < 3]
        q = min(
            cands,
            key=lambda x: (
                dc(x["domain"]),
                sum(1 for y in sel if y["format"] == x["format"]),
                sum(1 for y in sel if y["difficulty"] == x["difficulty"]),
                x["id"],
            ),
        )
        sel.append(q)
        used.add(q["id"])

    # 2) 覆盖全部 8 领域：缺哪个领域就补该领域题目，优先低覆盖题型。
    for dom in DOMAINS:
        if dc(dom) == 0:
            cands = [q for q in reg if q["domain"] == dom and q["id"] not in used]
            q = min(cands, key=lambda x: (tc(x["primary_task"]), x["id"]))
            sel.append(q)
            used.add(q["id"])

    # 3) 补足到 20 题：每领域最多 3 题，优先补齐领域、题型、难度与格式覆盖。
    while len(sel) < 20:
        cands = [q for q in reg if q["id"] not in used and dc(q["domain"]) < 3]
        q = min(
            cands,
            key=lambda x: (
                dc(x["domain"]),
                tc(x["primary_task"]),
                0 if any(y["difficulty"] == x["difficulty"] for y in sel) else 1,
                0 if any(y["format"] == x["format"] for y in sel) else 1,
                x["id"],
            ),
        )
        sel.append(q)
        used.add(q["id"])

    sel_ids = sorted(q["id"] for q in sel)
    selected = [by[i] for i in sel_ids]
    cov = {
        "by_task": dict(sorted(Counter(q["primary_task"] for q in selected).items())),
        "by_domain": dict(sorted(Counter(q["domain"] for q in selected).items())),
        "by_difficulty": dict(sorted(Counter(q["difficulty"] for q in selected).items())),
        "by_format": dict(sorted(Counter(q["format"] for q in selected).items())),
    }
    checks = {
        "count_is_20": len(selected) == 20,
        "all_from_regression": all(q["id"] in set(split["regression"]) for q in selected),
        "covers_all_tasks": set(cov["by_task"]) == set(TASKS),
        "covers_all_domains": set(cov["by_domain"]) == set(DOMAINS),
        "covers_all_difficulties": set(cov["by_difficulty"]) == {"easy", "medium", "hard"},
        "covers_all_formats": set(cov["by_format"]) == {"pdf", "docx", "xlsx", "md"},
        "domain_min_2": min(cov["by_domain"].values()) >= 2,
        "domain_max_3": max(cov["by_domain"].values()) <= 3,
    }
    payload = {
        "dataset_version": "formal-v3.0",
        "source_corpus_id": CORPUS_ID,
        "split_source": "regression",
        "split_source_count": len(reg),
        "smoke_count": len(selected),
        "selection_rule": (
            "仅从 regression 120 题抽取；阶段 1 按题型稀有度给 T1–T9 各选 1 题；"
            "阶段 2 补齐缺失领域；阶段 3 按领域计数均衡补至 20 题（每领域 2–3 题，优先新题型/新难度/新格式）。"
            "全部 tie-break 使用题目 id 升序，保证确定性可复现。"
        ),
        "ids": sel_ids,
        "coverage": cov,
        "checks": checks,
        "ok": all(checks.values()),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": payload["ok"], "count": len(selected), "coverage": cov, "checks": checks}, ensure_ascii=False, indent=2))
    return 0 if payload["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
