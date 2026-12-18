#!/usr/bin/env python3
"""P2 审计反馈修复：根据独立审计的 error issues 让模型只修复指定问题并重新过契约门。

用法：
  python3 evals/corpus-full/tools/repair_corpus_v2.py --doc-id d1-016
  python3 evals/corpus-full/tools/repair_corpus_v2.py --doc-id d1-016 --max-attempts 3
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from llm_client import LLMClient, LLMError, extract_json  # noqa: E402
from validate_corpus_v2 import validate_corpus_doc  # noqa: E402
from corpus_v2_checks import check_document_consistency  # noqa: E402
from generate_corpus_v2 import (  # noqa: E402
    load_ledgers, load_prompt, load_domain_rule,
)
from corpus_paths import audits_dir, generated_dir, specs_path, load_specs  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--doc-id", required=True)
    parser.add_argument("--domain", default="")
    parser.add_argument("--max-attempts", type=int, default=3)
    parser.add_argument("--max-tokens", type=int, default=32768)
    parser.add_argument("--include-warnings", action="store_true", help="同时把审计 warn 作为修复项发给模型")
    args = parser.parse_args()
    doc_id = args.doc_id
    domain = (args.domain or doc_id.split("-")[0]).upper()
    GEN_DIR = generated_dir(domain)
    AUDIT_DIR = audits_dir(domain)
    OUT_LOG = GEN_DIR.parent / "repair-log.jsonl"
    specs = {s["doc_id"]: s for s in load_specs(domain, specs_path(domain))}
    spec = specs[doc_id]
    ledger = load_ledgers(domain)[doc_id]
    old_doc = json.loads((GEN_DIR / f"{doc_id}.json").read_text(encoding="utf-8"))
    audit = json.loads((AUDIT_DIR / f"{doc_id}.json").read_text(encoding="utf-8"))
    errors = [i for i in audit.get("issues", []) if i.get("severity") == "error"]
    if args.include_warnings:
        errors = errors + [i for i in audit.get("issues", []) if i.get("severity") == "warn"]
    if not errors:
        print(f"{doc_id}: 审计无待修复项")
        return 0
    feedback = "\n".join(
        f"- [{e.get('category')}] {e.get('location')}: {e.get('detail')}（建议：{e.get('suggested_fix')}）"
        for e in errors
    )
    prompt_text = load_prompt() + (
        "\n\n## 修复任务\n"
        "下面给你的是一篇已通过结构契约的文档，以及独立审计发现的 error 问题清单。"
        "请**只修复这些问题**，其余内容尽量保持原样；不得引入账本外的事实/数值/日期/实体；"
        "中文正文仍必须 3000–3600 汉字（目标 3200–3400）；只输出修复后的完整 JSON 对象。"
    )
    domain_rule = load_domain_rule(spec["domain"])
    messages = [
        {"role": "system", "content": prompt_text},
        {
            "role": "user",
            "content": json.dumps(
                {
                    "CLUSTER_LEDGER_JSON": ledger,
                    "DOC_SPEC_JSON": spec,
                    "DOMAIN_RULES": domain_rule,
                    "PREVIOUS_DOC_JSON": old_doc,
                    "AUDIT_ERRORS": errors,
                    "修复要求": feedback,
                },
                ensure_ascii=False,
                indent=2,
            ),
        },
    ]
    client = LLMClient(temperature=1.0, max_retries=8, timeout=900.0)
    for attempt in range(1, args.max_attempts + 1):
        try:
            response = client.chat(
                messages, response_format={"type": "json_object"},
                max_tokens=args.max_tokens, extra={"reasoning_effort": "low"},
            )
        except LLMError as exc:
            print(f"[repair {attempt}] llm_error: {exc}")
            continue
        choices = response.get("choices") or []
        msg = (choices[0].get("message") or {}) if choices else {}
        content = msg.get("content")
        if isinstance(content, list):
            content = "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in content)
        try:
            parsed = extract_json(content or "")
            issues = validate_corpus_doc(parsed, ledger)
            if not issues and parsed.get("status") == "ok":
                issues.extend(check_document_consistency(parsed))
            if parsed.get("doc_id") != doc_id:
                issues.append({"code": "doc_id_mismatch", "path": "$", "message": f"doc_id={parsed.get('doc_id')}"})
        except LLMError as exc:
            parsed, issues = None, [{"code": "invalid_json", "path": "$", "message": str(exc)}]
        rec = {"doc_id": doc_id, "attempt": attempt, "status": "ok" if not issues else "invalid",
               "errors": [i.get("code") for i in issues], "elapsed_s": (client.last_meta or {}).get("elapsed_s")}
        with OUT_LOG.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        if not issues:
            if attempt > 0:
                backup = GEN_DIR / f"{doc_id}.before-repair.json"
                if not backup.exists():
                    backup.write_text(json.dumps(old_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            (GEN_DIR / f"{doc_id}.json").write_text(json.dumps(parsed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            # 旧审计移到 attempt 备份，等待重审
            if audit:
                (AUDIT_DIR / f"{doc_id}.pre-repair.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(f"[ok] repaired {doc_id} (attempt {attempt})")
            return 0
        messages = messages + [
            {"role": "assistant", "content": content if isinstance(content, str) else json.dumps(parsed, ensure_ascii=False)},
            {"role": "user", "content": "上一版未通过校验：" + "；".join(f"{i.get('code')}:{i.get('message','')}" for i in issues[:10]) + "。请重新输出修复后的完整 JSON。"},
        ]
    print(f"[FAIL] {doc_id} repair failed")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
