#!/usr/bin/env python3
"""P2 语料库 v2 逐篇生成器（账本驱动 + 契约校验 + 反馈重试，支持 D1–D8）。

读取：
  - evals/corpus-full/ledgers/d{N}-c*.json                  （Cluster Ledger）
  - evals/artifacts/corpus-v2/d{N}/doc-specs.json           （DOC_SPEC）
  - evals/corpus-full/prompts/corpus-doc-generate.v1.md
产出（evals/artifacts/corpus-v2/d{N}/generated/）：
  - <doc_id>.json          最终通过契约校验的生成输出
  - <doc_id>.attempt{n}.json（未通过时的原始输出，便于排查）
  - generation-log.jsonl   每次调用元信息（耗时/usage/finish_reason/错误）

用法：
  python3 evals/corpus-full/tools/generate_corpus_v2.py --only d1-001 --domain D1
  python3 evals/corpus-full/tools/generate_corpus_v2.py --domain D2 --workers 3
  python3 evals/corpus-full/tools/generate_corpus_v2.py --domain D2 --overwrite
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
from validate_corpus_v2 import validate_corpus_doc  # noqa: E402
from corpus_v2_checks import check_document_consistency  # noqa: E402
from corpus_paths import (  # noqa: E402
    LEDGER_DIR, generated_dir, load_ledgers as _load_ledgers, specs_path,
)

PROMPT_PATH = ROOT / "evals/corpus-full/prompts/corpus-doc-generate.v1.md"
RULES_PATH = ROOT / "evals/corpus-full/planning/corpus-generation-rules.md"


def strip_front_matter(text: str) -> str:
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            return parts[2].strip()
    return text.strip()


def load_prompt() -> str:
    return strip_front_matter(PROMPT_PATH.read_text(encoding="utf-8"))


def load_domain_rule(domain: str) -> str:
    text = RULES_PATH.read_text(encoding="utf-8")
    label = domain
    for line in text.splitlines():
        if line.startswith("| **") and label in line:
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            return cells[-1] if cells else line
    return f"遵守 {domain} 领域专项规则。"


def load_ledgers(domain: str | None = None) -> dict[str, dict]:
    return _load_ledgers(domain)


def load_specs(path: Path) -> list[dict]:
    return json.loads(Path(path).read_text(encoding="utf-8"))["docs"]


def build_messages(prompt_text: str, ledger: dict, spec: dict, domain_rule: str) -> list[dict]:
    domain = spec.get("domain", "")
    extra = (
        "\n\n## 程序校验硬门（最新口径）\n"
        "1. 中文文档（非 XLSX）content 必须 **3000–3600 个汉字**（程序按 [\u4e00-\u9fff] 计数）；"
        "请把目标控制在 **3200–3400 汉字**，写完前自查，避免低于 3000 或高于 3600；每个章节充分展开（背景、步骤、注意、表格、问答）。\n"
        "2. XLSX 的 content 只能是 {\"sheets\": [...]} 对象，**禁止 sheets 之外的任何顶层键**（不得出现 declaration/extra/comment/说明 等字段）；"
        "每个 sheet 只允许 name/headers/rows 三个键，sheet 名不得含 \\ / ? * [ ] : 等非法字符，且不能命名为“声明sheet见下”这类说明文字；"
        "虚构声明写入 metadata.fictional_disclaimer（可在某个 sheet 中作为单元格文本出现）；title+声明+sheet 名/表头/单元格拼接后必须 ≥1800 非空白字符。\n"
        "3. metadata 必须包含全部 7 个字段，fictional_disclaimer 含“虚构”和“RAG/评测”；self_check 六个布尔全为 true。\n"
        "4. 只输出一个合法 JSON 对象。\n"
        "5. numeric_facts_used 的 value_text_used 必须逐字采用账本 value+unit；其中出现的每个数字都必须在 content 正文中出现；"
        "version_changes_used 的 old_value/new_value 必须与账本一致，且新旧值中的所有数字都要在正文修订说明/对照表中完整出现；非纯数值的英文/中文描述型旧值新值，须把其中的关键实词与版本字段名完整写进正文的修订说明或对照表（不要只做泛泛转述）；"
        "entities_used 的 name_used 必须严格等于账本实体的 canonical_name/short_name/english_name/legal_name/aliases 之一，不得自造称呼。"
    )
    if domain == "D6":
        extra += (
            "\n5. D6 技术文档正文使用英文，但**必须在 content 开头的标题附近加入一行中英文虚构声明**，"
            "其中必须包含中文“虚构”二字与“RAG”/“评测”（例如：> 虚构声明：本技术文档为虚构语料，仅用于 RAG 评测，不构成任何建议。 "
            "This is fictional content for RAG evaluation only.）；英文单词数 ≥650 且非空白字符 ≥3800。"
        )
    if domain == "D3":
        extra += "\n5. D3 医疗健康每篇必须包含“本内容为虚构语料，仅用于 RAG 评测，不构成用药建议/不构成医疗建议”的声明。"
    system = prompt_text + extra
    user_payload = {
        "CLUSTER_LEDGER_JSON": ledger,
        "DOC_SPEC_JSON": spec,
        "DOMAIN_RULES": domain_rule,
    }
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False, indent=2)},
    ]


def error_summary(issues: list[dict]) -> str:
    lines = [f"- {it.get('code')} @ {it.get('path', '$')}: {it.get('message', '')}" for it in issues[:25]]
    return "\n".join(lines)


def generate_one(
    doc_id: str,
    ledger: dict,
    spec: dict,
    prompt_text: str,
    domain_rule: str,
    out_dir: Path,
    max_attempts: int,
    model: str | None,
    api_key: str | None,
    base_url: str | None,
    max_tokens: int,
    log_lock: threading.Lock,
    log_path: Path,
) -> dict:
    client = LLMClient(model=model, temperature=1.0, max_retries=8, timeout=900.0)
    messages = build_messages(prompt_text, ledger, spec, domain_rule)
    last_errors: list[dict] = []
    for attempt in range(1, max_attempts + 1):
        try:
            response = client.chat(
                messages,
                response_format={"type": "json_object"},
                max_tokens=max_tokens,
                extra={"reasoning_effort": "low"},
            )
        except LLMError as exc:
            last_errors = [{"code": "llm_error", "path": "$", "message": str(exc)}]
            meta = {"doc_id": doc_id, "attempt": attempt, "status": "llm_error", "error": str(exc)}
            with log_lock:
                with log_path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(meta, ensure_ascii=False) + "\n")
            continue
        choices = response.get("choices") or []
        message = (choices[0].get("message") or {}) if choices else {}
        content = message.get("content")
        if isinstance(content, list):
            content = "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in content)
        finish_reason = choices[0].get("finish_reason") if choices else None
        usage = response.get("usage") or {}
        try:
            parsed = extract_json(content or "")
            parse_error = None
        except LLMError as exc:
            parsed = None
            parse_error = str(exc)
        issues: list[dict] = []
        if parsed is None:
            issues = [{"code": "invalid_json", "path": "$", "message": parse_error or "无法解析 JSON"}]
        else:
            issues = validate_corpus_doc(parsed, ledger)
            if not issues and parsed.get("status") == "ok":
                issues.extend(check_document_consistency(parsed))
            if parsed.get("status") == "error":
                issues = issues or [{"code": "model_reported_error", "path": "$", "message": str(parsed.get("message", ""))}]
        meta = {
            "doc_id": doc_id,
            "attempt": attempt,
            "status": "ok" if not issues else "invalid",
            "errors": [it["code"] for it in issues],
            "cache_key": (client.last_meta or {}).get("cache_key"),
            "elapsed_s": (client.last_meta or {}).get("elapsed_s"),
            "cached": (client.last_meta or {}).get("cached"),
            "finish_reason": finish_reason,
            "usage": usage,
        }
        with log_lock:
            with log_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(meta, ensure_ascii=False) + "\n")
        if not issues:
            (out_dir / f"{doc_id}.json").write_text(
                json.dumps(parsed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            print(f"[ok] {doc_id} (attempt {attempt}, elapsed={meta.get('elapsed_s')}s, finish={finish_reason})", flush=True)
            return {"doc_id": doc_id, "ok": True, "attempts": attempt}
        (out_dir / f"{doc_id}.attempt{attempt}.json").write_text(
            json.dumps(parsed if parsed is not None else {"raw": content}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        last_errors = issues
        if attempt < max_attempts:
            current_han = ""
            if isinstance(parsed, dict) and isinstance(parsed.get("content"), str):
                han_count = len(re.findall(r"[\u4e00-\u9fff]", parsed.get("content", "")))
                current_han = f"\n当前正文汉字数：{han_count}"
            messages = messages + [
                {"role": "assistant", "content": content if isinstance(content, str) else json.dumps(parsed, ensure_ascii=False)},
                {
                    "role": "user",
                    "content": (
                        "上一次输出未通过程序契约校验，问题如下：\n"
                        + error_summary(issues)
                        + current_han
                        + "\n\n请严格按输出契约重新输出完整 JSON 对象（不要解释文字）："
                        "doc_id/format 不变；所有实体/数值/版本变更必须来自 CLUSTER_LEDGER_JSON；"
                        "metadata 完整；content 满足格式与字数要求（中文必须 3000–3600 汉字，请充分扩写每个章节到足够篇幅；"
                        "XLSX 解析文本 ≥1800 非空白字符）；self_check 全部为 true。"
                    ),
                },
            ]
    print(f"[FAIL] {doc_id} 重试 {max_attempts} 次仍未通过: {[e['code'] for e in last_errors]}", flush=True)
    return {"doc_id": doc_id, "ok": False, "attempts": max_attempts, "errors": last_errors}


def main() -> int:
    parser = argparse.ArgumentParser(description="语料库 v2 逐篇生成")
    parser.add_argument("--only", default="", help="逗号分隔 doc_id，只生成指定篇")
    parser.add_argument("--domain", default="D1", help="领域 D1–D8")
    parser.add_argument("--specs", default="", help="DOC_SPEC JSON 路径（默认 evals/artifacts/corpus-v2/<domain>/doc-specs.json）")
    parser.add_argument("--out-dir", default="", help="生成输出目录（默认 evals/artifacts/corpus-v2/<domain>/generated）")
    parser.add_argument("--overwrite", action="store_true", help="已存在通过校验的生成结果也重新生成（默认跳过已存在）")
    parser.add_argument("--workers", type=int, default=1, help="并发线程数")
    parser.add_argument("--max-attempts", type=int, default=3, help="单篇最大尝试次数（含反馈重试）")
    parser.add_argument("--model", default=None, help="模型名（默认读环境变量）")
    parser.add_argument("--max-tokens", type=int, default=32768, help="单次输出最大 token（thinking 开启需预留）")
    args = parser.parse_args()

    domain = args.domain.upper()
    specs_file = Path(args.specs) if args.specs else specs_path(domain)
    out_dir = Path(args.out_dir) if args.out_dir else generated_dir(domain)
    specs = load_specs(specs_file)
    ledgers = load_ledgers(domain)
    only = {x.strip() for x in args.only.split(",") if x.strip()}
    if only:
        specs = [s for s in specs if s["doc_id"] in only]
        missing = only - {s["doc_id"] for s in specs}
        if missing:
            raise SystemExit(f"specs 中找不到: {sorted(missing)}")
    specs = [s for s in specs if s["domain"] == domain]

    out_dir.mkdir(parents=True, exist_ok=True)
    log_path = out_dir / "generation-log.jsonl"
    prompt_text = load_prompt()
    domain_rule = load_domain_rule(domain)
    log_lock = threading.Lock()
    results: list[dict] = []

    pending = []
    for spec in specs:
        doc_id = spec["doc_id"]
        ledger = ledgers.get(doc_id)
        if ledger is None:
            print(f"[FAIL] {doc_id}: ledger 中找不到文档")
            results.append({"doc_id": doc_id, "ok": False, "errors": ["ledger_missing"]})
            continue
        existing = out_dir / f"{doc_id}.json"
        if existing.exists() and not args.overwrite:
            results.append({"doc_id": doc_id, "ok": True, "skipped": True, "attempts": 0})
            continue
        pending.append((doc_id, ledger, spec))

    if args.workers <= 1:
        for doc_id, ledger, spec in pending:
            results.append(generate_one(doc_id, ledger, spec, prompt_text, domain_rule, out_dir,
                                        args.max_attempts, args.model, None, None, args.max_tokens, log_lock, log_path))
    else:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = {}
            for doc_id, ledger, spec in pending:
                fut = pool.submit(generate_one, doc_id, ledger, spec, prompt_text, domain_rule,
                                  out_dir, args.max_attempts, args.model, None, None, args.max_tokens, log_lock, log_path)
                futures[fut] = doc_id
            for fut in as_completed(futures):
                try:
                    results.append(fut.result())
                except Exception as exc:  # noqa: BLE001
                    results.append({"doc_id": futures[fut], "ok": False, "errors": [str(exc)]})

    ok = [r for r in results if r.get("ok")]
    fail = [r for r in results if not r.get("ok")]
    summary = {"total": len(results), "ok": len(ok), "failed": len(fail), "failed_docs": fail}
    (out_dir / "generation-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"done: ok={len(ok)} failed={len(fail)}")
    return 0 if not fail else 1


if __name__ == "__main__":
    raise SystemExit(main())
