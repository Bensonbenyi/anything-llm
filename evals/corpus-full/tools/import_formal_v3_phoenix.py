#!/usr/bin/env python3
"""P8：把 formal-v3.0 的 5 个 Dataset 绑定导入 Phoenix。

Dataset：
- formal-v3-dev（40）
- formal-v3-regression-full（120）
- formal-v3-regression-smoke（20）
- formal-v3-hidden（40）
- formal-v3-robustness（40）

口径：input={"question": ...}；reference 含 expected_answer / key_facts / gold_chunk_ids /
evidence_groups 等；metadata 绑定版本、split 与题目切片信息。

用法：
  python3 evals/corpus-full/tools/import_formal_v3_phoenix.py
  python3 evals/corpus-full/tools/import_formal_v3_phoenix.py --check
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
CORPUS_ID = "corpus-full-v2-0dea63bde9bc"
DATASET_DIR = ROOT / "evals/datasets" / CORPUS_ID
QSET_FORMAL = DATASET_DIR / "qset-v3-formal"
QSET_ROB = DATASET_DIR / "qset-robustness"
VERSION_PATH = QSET_FORMAL / "dataset-version.json"
DEFAULT_PHOENIX = "http://localhost:6006"
DEFAULT_OUT = QSET_FORMAL / "qc/phoenix-dataset-bindings.json"
SPECS = [
    ("formal-v3-dev", QSET_FORMAL / "dev.jsonl", "dev", 40),
    ("formal-v3-regression-full", QSET_FORMAL / "regression-full.jsonl", "regression-full", 120),
    ("formal-v3-regression-smoke", QSET_FORMAL / "regression-smoke.jsonl", "regression-smoke", 20),
    ("formal-v3-hidden", QSET_FORMAL / "hidden.jsonl", "hidden", 40),
    ("formal-v3-robustness", QSET_ROB / "robustness.jsonl", "robustness", 40),
]


def http_json(method: str, url: str, payload: dict | None = None, timeout: float = 120.0):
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
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def find_dataset(phoenix_url: str, name: str) -> dict | None:
    qs = urllib.parse.urlencode({"name": name, "limit": 100})
    data = http_json("GET", f"{phoenix_url}/v1/datasets?{qs}")
    for item in data.get("data") or []:
        if item.get("name") == name:
            return item
    return None


def fetch_examples(phoenix_url: str, dataset_id: str) -> list[dict]:
    data = http_json("GET", f"{phoenix_url}/v1/datasets/{urllib.parse.quote(str(dataset_id))}/examples")
    inner = data.get("data")
    if isinstance(inner, dict):
        rows = inner.get("examples") or []
    elif isinstance(inner, list):
        rows = inner
    else:
        rows = []
    # 某些 Phoenix 版本返回 datasets 包装
    if isinstance(inner, dict) and not rows and isinstance(inner.get("datasets"), list):
        rows = inner["datasets"]
    return rows


def build_payload(name: str, descent: str, split: str, questions: list[dict], version: dict) -> dict:
    inputs, outputs, metadata, example_ids = [], [], [], []
    for q in questions:
        qid = q["id"]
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
            "source_corpus_id": q.get("source_corpus_id"),
            "provenance": q.get("provenance") or {},
        }
        for key in ("history", "version_context", "distractor_chunk_ids", "negative_type",
                    "unanswerable_reason", "near_miss_review", "suite", "scenario",
                    "base_question_id", "variant_type", "expected_behavior", "perturbation",
                    "false_premise", "conflict_sources"):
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
            "version_sensitive": q.get("version_sensitive"),
            "source_corpus_id": q.get("source_corpus_id"),
            "dataset_version": version.get("dataset_version"),
            "qset_version": version.get("qset_version"),
            "robustness_qset_version": version.get("robustness_qset_version") if q.get("suite") == "robustness" else None,
            "schema_version": version.get("schema_version"),
            "annotation_version": version.get("annotation_version"),
            "split": split,
            "dataset_name": name,
        }
        for key in ("suite", "scenario", "base_question_id", "variant_type", "expected_behavior",
                    "negative_type", "unanswerable_reason", "version_sensitive"):
            if q.get(key) is not None:
                meta[key] = q[key]
        if q.get("history"):
            meta["history"] = q["history"]
        if q.get("perturbation"):
            meta["perturbation"] = q["perturbation"]
        if q.get("conflict_sources"):
            meta["conflict_sources"] = q["conflict_sources"]
        if q.get("false_premise"):
            meta["false_premise"] = q["false_premise"]
        metadata.append(meta)
        example_ids.append(qid)
    payload = {
        "action": "create",
        "name": name,
        "description": (
            f"{version.get('dataset_version')} / {version.get('schema_version')} / {descent}；"
            f"source_corpus_id={CORPUS_ID}；input=question；"
            "reference=expected_answer/key_facts/gold_chunk_ids/evidence_groups 等；"
            "metadata 绑定版本、split 与题目切片信息。"
        ),
        "inputs": inputs,
        "outputs": outputs,
        "metadata": metadata,
        "example_ids": example_ids,
        "span_ids": [None] * len(questions),
    }
    return payload


def validate_rows(questions: list[dict], rows: list[dict]) -> list[str]:
    errors = []
    if len(rows) != len(questions):
        errors.append(f"期望 {len(questions)} 行，Phoenix 返回 {len(rows)} 行")
        return errors
    # Phoenix example 返回结构可能为 {inputs, output, metadata} 或 dataset-example 包装
    def get_qid(row: dict) -> str | None:
        meta = row.get("metadata")
        if isinstance(meta, str):
            try: meta = json.loads(meta)
            except Exception: meta = {}
        if isinstance(meta, dict) and meta.get("id"):
            return meta.get("id")
        if row.get("id"):
            return row.get("id")
        return None
    returned = {get_qid(r) for r in rows if get_qid(r)}
    expected = {q["id"] for q in questions}
    if returned != expected:
        errors.append(f"example 集合不一致：缺 {sorted(expected - returned)[:5]} 多 {sorted(returned - expected)[:5]}")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phoenix-url", default=DEFAULT_PHOENIX)
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--check", action="store_true", help="只检查 5 个 Dataset 可读、条数正确、与本地 JSONL 同版本")
    parser.add_argument("--no-replace", action="store_true")
    args = parser.parse_args()
    version = json.loads(VERSION_PATH.read_text(encoding="utf-8"))

    results = []
    all_ok = True
    for name, qpath, split, expected_count in SPECS:
        questions = load_jsonl(qpath)
        if len(questions) != expected_count:
            print(f"[FAIL] 本地 {name} 条数 {len(questions)} != {expected_count}", file=sys.stderr)
            all_ok = False
            continue
        ds = find_dataset(args.phoenix_url, name)
        if args.check:
            if not ds:
                print(f"[FAIL] Phoenix Dataset 不存在：{name}", file=sys.stderr)
                all_ok = False
                results.append({"name": name, "ok": False, "error": "not found"})
                continue
            rows = fetch_examples(args.phoenix_url, ds["id"])
            errs = validate_rows(questions, rows)
            # 检查 metadata 版本
            if rows:
                r0 = rows[0]
                meta0 = r0.get("metadata")
                if isinstance(meta0, str):
                    try: meta0 = json.loads(meta0)
                    except Exception: meta0 = {}
                if not isinstance(meta0, dict) or meta0.get("dataset_version") != version.get("dataset_version"):
                    errs.append("metadata.dataset_version 不匹配")
            ok = not errs
            all_ok &= ok
            results.append({"name": name, "dataset_id": ds.get("id"), "expected": expected_count,
                            "actual": len(rows), "ok": ok, "errors": errs,
                            "sample_metadata": (rows[0].get("metadata") if rows else None)})
            print(("[OK] " if ok else "[FAIL] ") + f"{name}: id={ds.get('id')} rows={len(rows)}/{expected_count}")
            if errs:
                for e in errs: print(" -", e)
            continue

        if ds and not args.no_replace:
            http_json("DELETE", f"{args.phoenix_url}/v1/datasets/{urllib.parse.quote(str(ds['id']))}")
            print(f"[info] deleted existing {name} ({ds['id']})")
        payload = build_payload(name, split, split, questions, version)
        res = http_json("POST", f"{args.phoenix_url}/v1/datasets/upload?sync=true", payload, timeout=180.0)
        ds = find_dataset(args.phoenix_url, name)
        if not ds:
            print(f"[FAIL] 上传后未找到 {name}；response={str(res)[:500]}", file=sys.stderr)
            all_ok = False
            results.append({"name": name, "ok": False, "error": "not found after upload", "response": res})
            continue
        rows = fetch_examples(args.phoenix_url, ds["id"])
        errs = validate_rows(questions, rows)
        if not errs and rows:
            meta0 = rows[0].get("metadata")
            if isinstance(meta0, str):
                try: meta0 = json.loads(meta0)
                except Exception: meta0 = {}
            if not isinstance(meta0, dict) or meta0.get("dataset_version") != version.get("dataset_version"):
                errs.append("metadata.dataset_version 不匹配")
        ok = not errs
        all_ok &= ok
        results.append({
            "name": name, "dataset_id": ds.get("id"), "split": split,
            "expected": expected_count, "actual": len(rows), "ok": ok,
            "errors": errs, "description": ds.get("description"),
            "examples_url": f"{args.phoenix_url}/v1/datasets/{ds.get('id')}/examples",
            "upload_response": res,
        })
        print(("[OK] " if ok else "[FAIL] ") + f"{name}: id={ds.get('id')} rows={len(rows)}/{expected_count}")

    summary = {
        "checked_at": "2026-12-18",
        "phoenix_url": args.phoenix_url,
        "dataset_version": version.get("dataset_version"),
        "schema_version": version.get("schema_version"),
        "source_corpus_id": CORPUS_ID,
        "mode": "check" if args.check else "upload",
        "all_ok": all_ok,
        "datasets": results,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"all_ok": all_ok, "datasets": [{k: r.get(k) for k in ("name", "dataset_id", "expected", "actual", "ok", "errors")} for r in results], "out": str(out.relative_to(ROOT))}, ensure_ascii=False, indent=2))
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
