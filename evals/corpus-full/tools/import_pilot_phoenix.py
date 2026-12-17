#!/usr/bin/env python3
"""V3-P9：把 pilot-v3.0 50 题 + 实测 trace 映射导入 Phoenix Dataset `pilot-v3-50`。

口径：
- input = question（单列，保持与计划一致）；
- reference(output) = expected_answer / key_facts / gold_chunk_ids / evidence_groups，
  并附带 gold_doc_ids / primary_gold_chunk_ids / alternative_gold_chunk_ids / claim_ids /
  version_context（T9）/ distractor_chunk_ids（T8）等评分必需字段；
- metadata = id / task / domain / difficulty / format / chat_mode / answerable / must_cite /
  history（T6）/ negative_type & unanswerable_reason（T7）/ trace_id / run_id；
- 若 `runs.jsonl` 中有 trace_id，则把该 trace 的 rag.chat 根 span GlobalID 写入 span_ids，
  使 Dataset example 可回查对应 trace。

用法：
    python3 evals/corpus-full/tools/import_pilot_phoenix.py
    python3 evals/corpus-full/tools/import_pilot_phoenix.py --check
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
QSET_DIR = ROOT / "evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot"
QUESTIONS_ALL = QSET_DIR / "questions-all.jsonl"
DATASET_VERSION = QSET_DIR / "dataset-version.json"
DEFAULT_RUNS = ROOT / "evals/artifacts/pilot-v3/runs.jsonl"
DEFAULT_OUT = ROOT / "evals/artifacts/pilot-v3/phoenix-dataset.json"
DEFAULT_PHOENIX = "http://localhost:6006"
DEFAULT_PROJECT = "anythingllm-rag-eval"
DATASET_NAME = "pilot-v3-50"


def http_json(method: str, url: str, payload: dict | None = None, timeout: float = 60.0):
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    return json.loads(raw) if raw.strip() else {}


def load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def find_rag_span_global_id(phoenix_url: str, project: str, trace_id: str) -> str | None:
    qs = urllib.parse.urlencode({"trace_id": trace_id, "limit": 100})
    url = f"{phoenix_url}/v1/projects/{urllib.parse.quote(project)}/spans?{qs}"
    try:
        data = http_json("GET", url, timeout=15.0)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        return None
    for sp in data.get("data") or []:
        if sp.get("name") == "rag.chat" and sp.get("parent_id") in (None, ""):
            return sp.get("id")
    spans = data.get("data") or []
    return spans[0].get("id") if spans else None


def find_dataset(phoenix_url: str, name: str) -> dict | None:
    qs = urllib.parse.urlencode({"name": name, "limit": 50})
    data = http_json("GET", f"{phoenix_url}/v1/datasets?{qs}")
    for item in data.get("data") or []:
        if item.get("name") == name:
            return item
    return None


def build_arrays(questions: list[dict], runs: dict[str, dict], phoenix_url: str, project: str):
    inputs, outputs, metadata, span_ids, example_ids = [], [], [], [], []
    for q in questions:
        qid = q["id"]
        run = runs.get(qid) or {}
        trace_id = run.get("trace_id")
        span_id = find_rag_span_global_id(phoenix_url, project, trace_id) if trace_id else None
        inputs.append({"question": q["question"]})
        ref = {
            "expected_answer": q.get("expected_answer"),
            "key_facts": q.get("key_facts") or [],
            "gold_chunk_ids": q.get("gold_chunk_ids") or [],
            "evidence_groups": q.get("evidence_groups") or [],
            "gold_doc_ids": q.get("gold_doc_ids") or [],
            "primary_gold_chunk_ids": q.get("primary_gold_chunk_ids") or [],
            "alternative_gold_chunk_ids": q.get("alternative_gold_chunk_ids") or [],
            "claim_ids": q.get("claim_ids") or [],
        }
        for key in ("version_context", "distractor_chunk_ids", "negative_type", "unanswerable_reason"):
            if q.get(key) is not None:
                ref[key] = q[key]
        outputs.append(ref)
        meta = {
            "id": qid,
            "primary_task": q.get("primary_task"),
            "secondary_tags": q.get("secondary_tags") or [],
            "domain": q.get("domain"),
            "sub_domain": q.get("sub_domain"),
            "difficulty": q.get("difficulty"),
            "format": q.get("format"),
            "chat_mode": q.get("chat_mode"),
            "answerable": q.get("answerable"),
            "must_cite": q.get("must_cite"),
            "run_id": run.get("run_id"),
            "trace_id": trace_id,
            "span_global_id": span_id,
            "run_status": run.get("status"),
            "dataset_version": (json.loads(DATASET_VERSION.read_text(encoding="utf-8"))).get("dataset_version"),
        }
        if q.get("history"):
            meta["history"] = q["history"]
        if q.get("negative_type"):
            meta["negative_type"] = q.get("negative_type")
        if q.get("unanswerable_reason"):
            meta["unanswerable_reason"] = q.get("unanswerable_reason")
        metadata.append(meta)
        span_ids.append(span_id)
        example_ids.append(qid)
    return inputs, outputs, metadata, span_ids, example_ids


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phoenix-url", default=DEFAULT_PHOENIX)
    parser.add_argument("--project", default=DEFAULT_PROJECT)
    parser.add_argument("--questions", default=str(QUESTIONS_ALL))
    parser.add_argument("--runs", default=str(DEFAULT_RUNS))
    parser.add_argument("--name", default=DATASET_NAME)
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--check", action="store_true", help="只检查 Dataset 是否可读且有 50 条，不重建")
    parser.add_argument("--no-replace", action="store_true")
    args = parser.parse_args()

    if args.check:
        ds = find_dataset(args.phoenix_url, args.name)
        if not ds:
            print(f"[FAIL] Phoenix Dataset 不存在：{args.name}", file=sys.stderr)
            return 1
        examples = http_json(
            "GET", f"{args.phoenix_url}/v1/datasets/{urllib.parse.quote(str(ds['id']))}/examples"
        )
        inner = examples.get("data")
        rows = inner.get("examples", []) if isinstance(inner, dict) else (inner or [])
        print(
            json.dumps(
                {
                    "dataset": ds,
                    "examples_count": len(rows),
                    "sample_example": rows[0] if rows else None,
                },
                ensure_ascii=False,
                indent=2,
            )[:4000]
        )
        return 0 if len(rows) == 50 else 1

    questions = load_jsonl(Path(args.questions))
    runs = {r["question_id"]: r for r in load_jsonl(Path(args.runs))}
    if len(questions) != 50:
        raise SystemExit(f"questions must be 50, got {len(questions)}")

    existing = find_dataset(args.phoenix_url, args.name)
    if existing and not args.no_replace:
        http_json("DELETE", f"{args.phoenix_url}/v1/datasets/{urllib.parse.quote(str(existing['id']))}")
        print(f"[info] deleted existing dataset {args.name} ({existing['id']})")

    inputs, outputs, metadata, span_ids, example_ids = build_arrays(
        questions, runs, args.phoenix_url, args.project
    )
    payload = {
        "action": "create",
        "name": args.name,
        "description": (
            "pilot-v3.0 50 题（qset-v3-pilot-1 / schema-v3-pilot）；"
            "input=question，reference=expected_answer/key_facts/gold_chunk_ids/evidence_groups；"
            "metadata 记录题目切片信息与 P8 trace_id。"
        ),
        "inputs": inputs,
        "outputs": outputs,
        "metadata": metadata,
        "example_ids": example_ids,
        "span_ids": span_ids,
    }
    res = http_json(
        "POST",
        f"{args.phoenix_url}/v1/datasets/upload?sync=true",
        payload,
        timeout=120.0,
    )
    print("[info] upload response:", json.dumps(res, ensure_ascii=False)[:1000])

    ds = find_dataset(args.phoenix_url, args.name)
    if not ds:
        print("[FAIL] dataset not found after upload", file=sys.stderr)
        return 1
    examples = http_json(
        "GET", f"{args.phoenix_url}/v1/datasets/{urllib.parse.quote(str(ds['id']))}/examples"
    )
    inner = examples.get("data")
    rows = inner.get("examples", []) if isinstance(inner, dict) else (inner or [])
    summary = {
        "phoenix_url": args.phoenix_url,
        "project": args.project,
        "dataset_name": args.name,
        "dataset": ds,
        "dataset_id": ds.get("id"),
        "example_count": len(rows),
        "inputs_with_trace_span": sum(1 for s in span_ids if s),
        "upload_response": res,
        "examples_url": f"{args.phoenix_url}/v1/datasets/{ds.get('id')}/examples",
        "sample_example": rows[0] if rows else None,
    }
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "dataset_name": args.name,
                "dataset_id": ds.get("id"),
                "example_count": len(rows),
                "span_ids_linked": sum(1 for s in span_ids if s),
                "out": str(out_path),
            },
            ensure_ascii=False,
        )
    )
    return 0 if len(rows) == 50 else 1


if __name__ == "__main__":
    sys.exit(main())
