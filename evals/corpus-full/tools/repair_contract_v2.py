#!/usr/bin/env python3
"""契约校验失败定向修复：基于最近一次 attempt JSON + 校验错误清单，让模型只修这些问题。

用于消化反馈重试后仍失败的少量篇目（长度越界、xlsx 行列数、字段缺失、数值落文等）。

用法：
  python3 evals/corpus-full/tools/repair_contract_v2.py --doc-id d8-011
  python3 evals/corpus-full/tools/repair_contract_v2.py --doc-id d8-011 --max-attempts 4
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from llm_client import LLMClient, LLMError, extract_json  # noqa: E402
from validate_corpus_v2 import validate_corpus_doc  # noqa: E402
from corpus_v2_checks import check_document_consistency  # noqa: E402
from generate_corpus_v2 import (  # noqa: E402
    build_messages, load_domain_rule, load_ledgers, load_prompt, load_specs,
)
from corpus_paths import generated_dir, load_specs as load_domain_specs, specs_path  # noqa: E402


def han_count(doc: dict) -> int | None:
    c = doc.get("content")
    return len(re.findall(r"[一-鿿]", c)) if isinstance(c, str) else None


def latest_attempt(gen_dir: Path, doc_id: str) -> dict | None:
    attempts = []
    for p in gen_dir.glob(f"{doc_id}.attempt*.json"):
        m = re.search(r"\.attempt(\d+)\.json$", p.name)
        if m:
            attempts.append((int(m.group(1)), p))
    for _n, p in sorted(attempts, reverse=True):
        try:
            obj = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(obj, dict) and "raw" not in obj and obj.get("status") == "ok":
                return obj
        except Exception:  # noqa: BLE001
            continue
    return None


def validate(doc: dict, ledger: dict) -> list[dict]:
    issues = validate_corpus_doc(doc, ledger)
    if not issues and isinstance(doc, dict) and doc.get("status") == "ok":
        issues.extend(check_document_consistency(doc))
    return issues


def fix_one(doc_id: str, domain: str, max_attempts: int, max_tokens: int) -> bool:
    gen_dir = generated_dir(domain)
    specs = {s["doc_id"]: s for s in load_domain_specs(domain, specs_path(domain))}
    spec = specs[doc_id]
    ledger = load_ledgers(domain)[doc_id]
    target = gen_dir / f"{doc_id}.json"
    log_path = gen_dir / "contract-repair-log.jsonl"

    prev = json.loads(target.read_text(encoding="utf-8")) if target.exists() else latest_attempt(gen_dir, doc_id)
    used_fresh = False
    if prev is None:
        used_fresh = True
    client = LLMClient(temperature=1.0, max_retries=8, timeout=900.0)
    prompt_text = load_prompt()
    domain_rule = load_domain_rule(spec["domain"])
    base_messages = build_messages(prompt_text, ledger, spec, domain_rule)
    system = base_messages[0]["content"] + (
        "\n\n## 定向修复任务\n"
        "下面给你的是一篇上一版输出的完整 JSON 以及程序契约校验错误清单。"
        "请只修复清单中的问题，其余内容与事实尽量保持原样；不得引入账本外实体/数值/日期/版本变化。"
        "中文正文（非 XLSX）必须严格控制在 3000–3600 个汉字（目标 3200–3450）；"
        "若错误为 length_too_short 请扩写正文（补充背景/步骤/说明/表格文本），若为 length_too_long 请精简重复描述但保留全部事实与数值；"
        "若 XLSX 行列错误，请保证每行数组长度严格等于 headers 长度；只输出修复后的完整 JSON 对象。"
    )
    messages = [{"role": "system", "content": system}]
    issues = validate(prev, ledger) if prev is not None else []
    if not issues and prev is not None and not used_fresh:
        print(f"[contract-fix] {doc_id}: 已有结果通过校验，无需修复")
        return True

    if prev is not None:
        payload = {
            "CLUSTER_LEDGER_JSON": ledger,
            "DOC_SPEC_JSON": spec,
            "DOMAIN_RULES": domain_rule,
            "PREVIOUS_DOC_JSON": prev,
            "VALIDATION_ISSUES": issues,
            "当前正文汉字数": han_count(prev),
        }
        messages.append({"role": "user", "content": json.dumps(payload, ensure_ascii=False, indent=2)})
    else:
        messages.append({"role": "user", "content": json.dumps(
            {"CLUSTER_LEDGER_JSON": ledger, "DOC_SPEC_JSON": spec, "DOMAIN_RULES": domain_rule},
            ensure_ascii=False, indent=2)})
        issues = [{"code": "fresh_regeneration", "path": "$", "message": "没有可用的上一版 JSON，按契约重新生成"}]

    for attempt in range(1, max_attempts + 1):
        try:
            response = client.chat(messages, response_format={"type": "json_object"},
                                   max_tokens=max_tokens, extra={"reasoning_effort": "low"})
        except LLMError as exc:
            print(f"[contract-fix {doc_id}] attempt {attempt} llm_error: {exc}", flush=True)
            continue
        choices = response.get("choices") or []
        msg = (choices[0].get("message") or {}) if choices else {}
        content = msg.get("content")
        if isinstance(content, list):
            content = "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in content)
        try:
            parsed = extract_json(content or "")
            err = None
        except LLMError as exc:
            parsed, err = None, str(exc)
        new_issues = ([{"code": "invalid_json", "path": "$", "message": err}] if parsed is None
                      else validate(parsed, ledger))
        if parsed is not None and isinstance(parsed, dict) and parsed.get("doc_id") not in (None, doc_id):
            new_issues.append({"code": "doc_id_mismatch", "path": "$.doc_id", "message": f"doc_id={parsed.get('doc_id')}"})
        rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "doc_id": doc_id, "attempt": attempt,
               "status": "ok" if not new_issues else "invalid",
               "errors": [i.get("code") for i in new_issues],
               "elapsed_s": (client.last_meta or {}).get("elapsed_s"),
               "han_count": han_count(parsed) if isinstance(parsed, dict) else None}
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        if not new_issues and parsed is not None:
            if target.exists():
                backup = gen_dir / f"{doc_id}.before-contract-repair.json"
                if not backup.exists():
                    backup.write_text(target.read_text(encoding="utf-8"), encoding="utf-8")
            target.write_text(json.dumps(parsed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(f"[contract-fix] {doc_id} ok on attempt {attempt} (han={rec['han_count']})", flush=True)
            return True
        issues = new_issues
        messages = messages + [
            {"role": "assistant", "content": content if isinstance(content, str) else json.dumps(parsed, ensure_ascii=False)},
            {"role": "user", "content": (
                "上一版仍未通过程序契约校验：\n" +
                "\n".join(f"- {i.get('code')} @ {i.get('path', '$')}: {i.get('message', '')}" for i in new_issues[:25]) +
                f"\n当前正文汉字数：{rec['han_count']}。请严格修复后重新输出完整 JSON（只输出 JSON），"
                "中文正文 3000–3600 汉字（目标 3200–3450），XLSX content 只允许 sheets 键且每行列数等于 headers。"
            )},
        ]
    print(f"[contract-fix] {doc_id} FAILED after {max_attempts} attempts: {[i.get('code') for i in issues]}", flush=True)
    return False


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--doc-id", required=True)
    parser.add_argument("--domain", default="")
    parser.add_argument("--max-attempts", type=int, default=3)
    parser.add_argument("--max-tokens", type=int, default=32768)
    args = parser.parse_args()
    domain = (args.domain or args.doc_id.split("-")[0]).upper()
    ok = fix_one(args.doc_id, domain, args.max_attempts, args.max_tokens)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
