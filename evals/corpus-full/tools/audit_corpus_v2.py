#!/usr/bin/env python3
"""P2 独立 AI 审计执行器（corpus-doc-audit.v1，只查错不重写）。

输入：Cluster Ledger + DOC_SPEC + 已通过契约校验的生成结果（支持 D1–D8）
输出：evals/artifacts/corpus-v2/<domain>/audits/<doc_id>.json + audit-summary.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from llm_client import LLMClient, LLMError, extract_json  # noqa: E402
from corpus_paths import (  # noqa: E402
    audits_dir, generated_dir, load_ledgers as _load_ledgers, specs_path,
)

PROMPT_PATH = ROOT / "evals/corpus-full/prompts/corpus-doc-audit.v1.md"

AUDIT_CATEGORIES = {"entity", "numeric", "arithmetic", "date", "version", "duplicate", "template", "format", "compliance", "ungrounded"}
AUDIT_CHECKED = [
    "entity_consistent", "numeric_consistent", "date_valid", "version_consistent",
    "no_duplicate_or_clone", "format_ok", "compliance_ok", "no_ungrounded_fact",
]


def strip_front_matter(text: str) -> str:
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            return parts[2].strip()
    return text.strip()


def load_ledgers(domain: str | None = None) -> dict[str, dict]:
    return _load_ledgers(domain)


def validate_audit(result: object) -> list[str]:
    errs: list[str] = []
    if not isinstance(result, dict):
        return ["audit 结果不是 JSON 对象"]
    for key in ("doc_id", "verdict", "issues", "checked", "summary"):
        if key not in result:
            errs.append(f"缺少字段 {key}")
    if result.get("verdict") not in ("pass", "fail"):
        errs.append("verdict 必须 pass|fail")
    issues = result.get("issues")
    if not isinstance(issues, list):
        errs.append("issues 必须是数组")
        issues = []
    for i, it in enumerate(issues):
        if not isinstance(it, dict):
            errs.append(f"issues[{i}] 不是对象")
            continue
        for key in ("severity", "category", "location", "detail", "evidence", "suggested_fix"):
            if not isinstance(it.get(key), str) or not it[key].strip():
                errs.append(f"issues[{i}].{key} 缺失或为空")
        if it.get("severity") not in ("error", "warn"):
            errs.append(f"issues[{i}].severity 非法")
        if it.get("category") not in AUDIT_CATEGORIES:
            errs.append(f"issues[{i}].category 非法")
    checked = result.get("checked")
    if not isinstance(checked, dict):
        errs.append("checked 必须是对象")
    else:
        for key in AUDIT_CHECKED:
            if not isinstance(checked.get(key), bool):
                errs.append(f"checked.{key} 必须是布尔")
            elif result.get("verdict") == "pass" and checked.get(key) is not True:
                errs.append(f"verdict=pass 时 checked.{key} 必须为 true")
    has_error = any(isinstance(it, dict) and it.get("severity") == "error" for it in issues)
    if result.get("verdict") == "pass" and has_error:
        errs.append("verdict=pass 但 issues 中存在 error")
    if result.get("verdict") == "fail" and not has_error:
        errs.append("verdict=fail 但没有任何 error issue")
    if not isinstance(result.get("summary"), str) or not result["summary"].strip():
        errs.append("summary 不能为空")
    return errs


def audit_one(doc_id, ledger, spec, doc_obj, prompt_text, out_dir, max_attempts, max_tokens, log_lock, log_path):
    client = LLMClient(temperature=0.0, max_retries=8, timeout=900.0)
    messages = [
        {"role": "system", "content": prompt_text},
        {
            "role": "user",
            "content": json.dumps(
                {
                    "CLUSTER_LEDGER_JSON": ledger,
                    "DOC_SPEC_JSON": spec,
                    "DOC_CONTENT_JSON": doc_obj,
                },
                ensure_ascii=False,
                indent=2,
            ),
        },
    ]
    last = None
    for attempt in range(1, max_attempts + 1):
        try:
            response = client.chat(
                messages,
                response_format={"type": "json_object"},
                max_tokens=max_tokens,
                extra={"reasoning_effort": "low"},
            )
        except LLMError as exc:
            last = [f"llm_error: {exc}"]
            meta = {"doc_id": doc_id, "attempt": attempt, "status": "llm_error", "error": str(exc)}
            with log_lock:
                with log_path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(meta, ensure_ascii=False) + "\n")
            continue
        choices = response.get("choices") or []
        msg = (choices[0].get("message") or {}) if choices else {}
        content = msg.get("content")
        if isinstance(content, list):
            content = "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in content)
        try:
            parsed = extract_json(content or "")
            parse_err = None
        except LLMError as exc:
            parsed = None
            parse_err = str(exc)
        errs = [parse_err] if parsed is None else validate_audit(parsed)
        if parsed is not None and parsed.get("doc_id") != doc_id:
            errs.append(f"doc_id 不一致: {parsed.get('doc_id')}")
        meta = {
            "doc_id": doc_id,
            "attempt": attempt,
            "status": "ok" if not errs else "invalid",
            "errors": errs,
            "verdict": parsed.get("verdict") if isinstance(parsed, dict) else None,
            "elapsed_s": (client.last_meta or {}).get("elapsed_s"),
            "finish_reason": choices[0].get("finish_reason") if choices else None,
            "usage": response.get("usage"),
        }
        with log_lock:
            with log_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(meta, ensure_ascii=False) + "\n")
        if not errs:
            (out_dir / f"{doc_id}.json").write_text(
                json.dumps(parsed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            print(f"[audit] {doc_id} verdict={parsed['verdict']} issues={len(parsed.get('issues', []))} attempt={attempt}", flush=True)
            return {"doc_id": doc_id, "ok": True, "verdict": parsed["verdict"], "issues": len(parsed.get("issues", []))}
        last = errs
        (out_dir / f"{doc_id}.attempt{attempt}.json").write_text(
            json.dumps(parsed if parsed is not None else {"raw": content}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        if attempt < max_attempts:
            messages = messages + [
                {"role": "assistant", "content": content if isinstance(content, str) else json.dumps(parsed, ensure_ascii=False)},
                {"role": "user", "content": "上一次审计输出不符合契约：" + "；".join(errs[:10]) + "。请重新输出合法 JSON 审计结果（doc_id 一致、verdict/issues/checked/summary 完整）。"},
            ]
    print(f"[audit FAIL] {doc_id}: {last}", flush=True)
    return {"doc_id": doc_id, "ok": False, "errors": last}


def main() -> int:
    parser = argparse.ArgumentParser(description="P2 独立 AI 语料审计")
    parser.add_argument("--only", default="")
    parser.add_argument("--domain", default="D1")
    parser.add_argument("--specs", default="")
    parser.add_argument("--generated-dir", default="")
    parser.add_argument("--out-dir", default="")
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--max-attempts", type=int, default=2)
    parser.add_argument("--max-tokens", type=int, default=16384)
    args = parser.parse_args()

    domain = args.domain.upper()
    specs_file = Path(args.specs) if args.specs else specs_path(domain)
    gen_dir = Path(args.generated_dir) if args.generated_dir else generated_dir(domain)
    out_dir = Path(args.out_dir) if args.out_dir else audits_dir(domain)
    specs = json.loads(specs_file.read_text(encoding="utf-8"))["docs"]
    specs = [s for s in specs if s.get("domain") == domain]
    only = {x.strip() for x in args.only.split(",") if x.strip()}
    if only:
        specs = [s for s in specs if s["doc_id"] in only]
    ledgers = load_ledgers(domain)
    out_dir.mkdir(parents=True, exist_ok=True)
    log_path = out_dir / "audit-log.jsonl"
    prompt_text = strip_front_matter(PROMPT_PATH.read_text(encoding="utf-8"))
    log_lock = threading.Lock()
    specs = [s for s in specs if (gen_dir / f"{s['doc_id']}.json").exists()]
    results = []

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futs = {}
        for spec in specs:
            doc_id = spec["doc_id"]
            doc_obj = json.loads((gen_dir / f"{doc_id}.json").read_text(encoding="utf-8"))
            ledger = ledgers.get(doc_id)
            if not ledger:
                results.append({"doc_id": doc_id, "ok": False, "errors": ["ledger_missing"]})
                continue
            fut = pool.submit(audit_one, doc_id, ledger, spec, doc_obj, prompt_text, out_dir,
                              args.max_attempts, args.max_tokens, log_lock, log_path)
            futs[fut] = doc_id
        for fut in as_completed(futs):
            try:
                results.append(fut.result())
            except Exception as exc:  # noqa: BLE001
                results.append({"doc_id": futs[fut], "ok": False, "errors": [str(exc)]})

    ok = [r for r in results if r.get("ok")]
    failed = [r for r in results if not r.get("ok")]
    verdicts = {}
    for r in ok:
        verdicts[r["verdict"]] = verdicts.get(r["verdict"], 0) + 1
    summary = {
        "domain": domain,
        "total": len(results),
        "ok": len(ok),
        "failed": len(failed),
        "verdicts": verdicts,
        "failed_docs": failed,
    }
    (out_dir / "audit-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"audit done: total={len(results)} ok={len(ok)} failed={len(failed)} verdicts={verdicts}")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
