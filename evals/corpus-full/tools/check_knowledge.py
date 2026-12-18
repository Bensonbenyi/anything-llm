#!/usr/bin/env python3
"""V3-P3：知识卡自动校验（2026-12-17 新口径：chunk 级证据，无 quote 字段）。

检查项：
- 结构/字段校验（knowledge_schema.validate_card，quote 字段会被判为废弃字段）；
- chunk 归属：chunk_id 与 support_chunk_ids（跨 chunk 相邻 chunk）必须属于该文档；
- chunk 原文支撑：claim 的 subject/predicate/object 与数字、单位、实体能在
  chunk_id + support_chunk_ids 的原文（空白/标点归一化）中得到支撑；
- predicate 残句检测、覆盖度要求（≥8 条 claim、主题/实体/时间/章节）。

产出：
- evals/corpus-full/knowledge-check-report.json

用法：
    python3 evals/corpus-full/tools/check_knowledge.py
    python3 evals/corpus-full/tools/check_knowledge.py --knowledge-dir evals/corpus-full/knowledge
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))

from knowledge_schema import strip_document_metadata, validate_card  # noqa: E402

DEFAULT_KNOWLEDGE_DIR = ROOT / "evals/corpus-full/knowledge"
DEFAULT_CHUNKS = ROOT / "evals/datasets/corpus-full-v2-0dea63bde9bc/chunks.jsonl"
DEFAULT_SELECTION = ROOT / "evals/corpus-full/planning/formal-v3-selection.json"
DEFAULT_REPORT = ROOT / "evals/corpus-full/knowledge-check-report.json"

BAD_PREDICATE_PATTERNS = ["成交价的", "弟弟顾在", "并在"]
# 仅拦“疑似被截断的虚词尾巴”；避免误伤“目的/之和/参与/涉及”等完整词
PREDICATE_BAD_TAIL_RE = re.compile(
    r"(?:(?<!目)的|(?<!之)和|(?<!参)与|(?<!涉)及|并在|、|，|,|；|;|：|:)$"
)
PREDICATE_BAD_HEAD_RE = re.compile(r"^([、，,；;：:。.\)）])")
NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")


def load_chunks(chunks_path: Path) -> tuple[dict[str, dict], dict[str, list[dict]]]:
    chunks: dict[str, dict] = {}
    by_doc: dict[str, list[dict]] = {}
    with chunks_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            record = json.loads(line)
            item = {
                "chunk_id": record["chunk_id"],
                "doc_id": record["corpus_doc_id"],
                "chunk_index": record.get("chunk_index") if record.get("chunk_index") is not None else 0,
                "text": record.get("text", ""),
            }
            chunks[item["chunk_id"]] = item
            by_doc.setdefault(item["doc_id"], []).append(item)
    for items in by_doc.values():
        items.sort(key=lambda x: (int(x["chunk_index"] or 0), x["chunk_id"]))
    return chunks, by_doc


def _norm_loose(text: str) -> str:
    return re.sub(r"[\s，。；：、（）()\[\]【】「」“”\"'%,.\\\-–—/×÷]+", "", text).lower()


def _bigrams(text: str) -> set[str]:
    s = _norm_loose(text)
    if len(s) <= 1:
        return {s} if s else set()
    return {s[i:i + 2] for i in range(len(s) - 1)}


def check_predicate(predicate: str, claim_id: str) -> list[dict]:
    issues: list[dict] = []
    pred = (predicate or "").strip()
    if not pred:
        issues.append({"severity": "ERROR", "code": "predicate_empty", "claim_id": claim_id, "message": "predicate 为空"})
        return issues
    if "\n" in pred or "\r" in pred:
        issues.append({"severity": "ERROR", "code": "predicate_contains_newline", "claim_id": claim_id, "message": "predicate 含换行"})
    if len(pred) > 40:
        issues.append({"severity": "WARN", "code": "predicate_too_long", "claim_id": claim_id, "message": f"predicate 过长（{len(pred)} 字）"})
    for bad in BAD_PREDICATE_PATTERNS:
        if bad in pred:
            issues.append({"severity": "ERROR", "code": "predicate_fragment", "claim_id": claim_id, "message": f"predicate 含已知残句片段 {bad!r}: {pred}"})
    if PREDICATE_BAD_TAIL_RE.search(pred):
        issues.append({"severity": "ERROR", "code": "predicate_fragment", "claim_id": claim_id, "message": f"predicate 以虚词/标点结尾（疑似残句）: {pred}"})
    if PREDICATE_BAD_HEAD_RE.search(pred):
        issues.append({"severity": "ERROR", "code": "predicate_fragment", "claim_id": claim_id, "message": f"predicate 以标点开头: {pred}"})
    return issues


def check_value_support(claim: dict, chunk_texts: list[str]) -> list[dict]:
    """数字/单位/object 文本必须在所绑定 chunk（含相邻 support chunk）原文中得到支撑。"""
    issues: list[dict] = []
    claim_id = claim.get("claim_id", "?")
    obj = claim.get("object") or ""
    combined = "\n".join(chunk_texts)
    combined_norm = _norm_loose(combined)
    combined_digits = re.sub(r"[,\s]", "", combined)

    obj_numbers = [n.replace(",", "") for n in NUMBER_RE.findall(obj.replace(",", ""))]
    missing = [n for n in obj_numbers if n not in combined_digits]
    if missing:
        issues.append({
            "severity": "ERROR",
            "code": "value_number_not_supported",
            "claim_id": claim_id,
            "message": f"object 中的数字 {missing} 未在所绑定 chunk 原文中出现",
        })
    normalized = claim.get("normalized")
    if isinstance(normalized, dict) and isinstance(normalized.get("value"), str) and normalized["value"].strip():
        value = normalized["value"].strip().replace(",", "")
        if NUMBER_RE.fullmatch(value) and value in obj_numbers and value not in combined_digits:
            issues.append({
                "severity": "ERROR",
                "code": "normalized_value_not_supported",
                "claim_id": claim_id,
                "message": f"normalized.value={value} 未在所绑定 chunk 原文中出现",
            })

    obj_norm = _norm_loose(obj)
    if obj_norm:
        if obj_norm in combined_norm:
            char_ratio = 1.0
        else:
            obj_chars = set(obj_norm)
            char_ratio = len(obj_chars & set(combined_norm)) / len(obj_chars)
        obj_grams = _bigrams(obj) if len(obj_norm) > 1 else set()
        chunk_grams = _bigrams(combined) if len(combined_norm) > 1 else set()
        gram_ratio = (len(obj_grams & chunk_grams) / len(obj_grams)) if obj_grams else char_ratio
        chunk_cjk_count = len(re.findall(r"[一-鿿]", combined))
        chunk_cjk_ratio = chunk_cjk_count / max(1, len(re.sub(r"\s+", "", combined)))
        obj_has_cjk = bool(re.search(r"[一-鿿]", obj))
        # 英文原文 + 中文 object：视为翻译/规范化概括，不按字面覆盖率判错
        if chunk_cjk_ratio < 0.2 and obj_has_cjk:
            pass
        elif obj_has_cjk and gram_ratio < 0.35 and char_ratio < 0.5:
            issues.append({
                "severity": "ERROR",
                "code": "value_object_not_supported",
                "claim_id": claim_id,
                "message": f"object 未在所绑定 chunk 原文中得到支撑（2-gram {gram_ratio:.2f} / 字符 {char_ratio:.2f}）: {obj!r}",
            })
        elif gram_ratio < 0.5 or char_ratio < 0.7:
            issues.append({
                "severity": "WARN",
                "code": "value_text_low_overlap",
                "claim_id": claim_id,
                "message": f"object 与 chunk 原文重合较低（2-gram {gram_ratio:.2f} / 字符 {char_ratio:.2f}）: {obj!r}",
            })
    return issues


def check_claim(claim: dict, doc_id: str, chunks: dict[str, dict]) -> tuple[list[dict], bool]:
    issues: list[dict] = []
    claim_id = claim.get("claim_id", "?")
    chunk_id = claim.get("chunk_id")
    chunk = chunks.get(chunk_id) if isinstance(chunk_id, str) else None
    support_ids = claim.get("support_chunk_ids") or []
    cross_chunk = False

    if chunk is None:
        issues.append({"severity": "ERROR", "code": "claim_unknown_chunk", "claim_id": claim_id, "message": f"chunk {chunk_id} 不存在"})
        return issues, cross_chunk
    if chunk["doc_id"] != doc_id:
        issues.append({"severity": "ERROR", "code": "claim_chunk_doc_mismatch", "claim_id": claim_id, "message": f"chunk {chunk_id} 属于 {chunk['doc_id']}，不是 {doc_id}"})

    evidence_texts = [strip_document_metadata(chunk["text"])]
    if isinstance(support_ids, list):
        for sid in support_ids:
            sc = chunks.get(sid)
            if sc is None:
                issues.append({"severity": "ERROR", "code": "claim_support_chunk_unknown", "claim_id": claim_id, "message": f"support chunk {sid} 不存在"})
                continue
            if sc["doc_id"] != doc_id:
                issues.append({"severity": "ERROR", "code": "claim_support_chunk_doc_mismatch", "claim_id": claim_id, "message": f"support chunk {sid} 属于 {sc['doc_id']}，不是 {doc_id}"})
                continue
            evidence_texts.append(strip_document_metadata(sc["text"]))
            cross_chunk = True

    issues.extend(check_predicate(claim.get("predicate", ""), claim_id))
    issues.extend(check_value_support(claim, evidence_texts))

    for key in ("subject", "object", "section", "claim_type"):
        value = claim.get(key)
        if not isinstance(value, str) or not value.strip():
            issues.append({"severity": "ERROR", "code": f"claim_{key}_empty", "claim_id": claim_id, "message": f"{key} 为空"})
    return issues, cross_chunk


def check_card(doc_id: str, card: dict, chunks: dict[str, dict], chunk_index: dict[str, set[str]]) -> tuple[list[dict], list[dict], list[str]]:
    issues: list[dict] = []
    cross_chunk_claims: list[str] = []

    for item in validate_card(card, chunk_index):
        issues.append({
            "severity": item.get("severity", "ERROR"),
            "code": item.get("code", "schema_error"),
            "claim_id": None,
            "message": f"{item.get('path')}: {item.get('message')}",
        })

    doc = card.get("doc") or {}
    claims = card.get("claims") or []
    if doc.get("doc_id") != doc_id:
        issues.append({"severity": "ERROR", "code": "doc_id_mismatch", "claim_id": None, "message": f"文件 {doc_id}.json 内 doc.doc_id={doc.get('doc_id')}"})

    if len(claims) < 8:
        issues.append({"severity": "ERROR", "code": "too_few_claims", "claim_id": None, "message": f"claims 仅 {len(claims)} 条，要求 ≥8"})
    if not doc.get("topics"):
        issues.append({"severity": "ERROR", "code": "topics_missing", "claim_id": None, "message": "缺少 topics"})
    if not doc.get("entities"):
        issues.append({"severity": "ERROR", "code": "entities_missing", "claim_id": None, "message": "缺少 entities"})
    if not doc.get("sections"):
        issues.append({"severity": "ERROR", "code": "sections_missing", "claim_id": None, "message": "缺少 sections"})
    temporal = doc.get("temporal")
    if not isinstance(temporal, dict) or any(not str(temporal.get(k, "")).strip() for k in ("publish_date", "effective_date", "supersedes", "time_scope")):
        issues.append({"severity": "ERROR", "code": "temporal_incomplete", "claim_id": None, "message": "temporal 四字段不完整"})

    low = [c.get("claim_id") for c in claims if isinstance(c, dict) and c.get("confidence") == "low"]
    if low:
        issues.append({"severity": "WARN", "code": "low_confidence_claims", "claim_id": None, "message": f"低置信度 claims: {low}"})

    for sec in doc.get("sections") or []:
        if not isinstance(sec, dict):
            continue
        for cid in sec.get("chunk_ids") or []:
            if not isinstance(cid, str) or cid not in chunk_index.get(doc_id, set()):
                issues.append({"severity": "ERROR", "code": "section_chunk_unknown", "claim_id": None, "message": f"section {sec.get('heading')!r} 引用了不存在的 chunk {cid}"})

    for claim in claims:
        if not isinstance(claim, dict):
            continue
        claim_issues, is_cross = check_claim(claim, doc_id, chunks)
        issues.extend(claim_issues)
        if is_cross:
            cross_chunk_claims.append(claim.get("claim_id", "?"))
    return issues, claims, cross_chunk_claims


def main() -> int:
    parser = argparse.ArgumentParser(description="V3-P3 知识卡自动校验（chunk 级证据）")
    parser.add_argument("--knowledge-dir", default=str(DEFAULT_KNOWLEDGE_DIR))
    parser.add_argument("--chunks", default=str(DEFAULT_CHUNKS))
    parser.add_argument("--selection", default=str(DEFAULT_SELECTION))
    parser.add_argument("--report", default=str(DEFAULT_REPORT))
    args = parser.parse_args()

    knowledge_dir = Path(args.knowledge_dir).resolve()
    chunks_path = Path(args.chunks).resolve()
    selection_path = Path(args.selection).resolve()
    report_path = Path(args.report).resolve()
    chunks, chunks_by_doc = load_chunks(chunks_path)
    chunk_index = {doc_id: {c["chunk_id"] for c in items} for doc_id, items in chunks_by_doc.items()}
    selection = json.loads(selection_path.read_text(encoding="utf-8"))
    expected_docs = [item["doc_id"] for item in selection.get("documents", [])]

    docs_report: list[dict] = []
    rejected: list[str] = []
    all_cross_chunk: list[str] = []
    total_claims = 0
    total_errors = 0
    total_warnings = 0

    for doc_id in expected_docs:
        path = knowledge_dir / f"{doc_id}.json"
        if not path.exists():
            docs_report.append({
                "doc_id": doc_id, "file": str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path), "status": "missing",
                "claims": 0, "errors": 1, "warnings": 0,
                "issues": [{"severity": "ERROR", "code": "card_missing", "claim_id": None, "message": "知识卡文件不存在"}],
            })
            total_errors += 1
            continue
        card = json.loads(path.read_text(encoding="utf-8"))
        issues, claims, cross = check_card(doc_id, card, chunks, chunk_index)
        errors = [i for i in issues if i["severity"] == "ERROR"]
        warnings = [i for i in issues if i["severity"] == "WARN"]
        for it in errors:
            if it.get("claim_id") and it["claim_id"] not in rejected:
                rejected.append(it["claim_id"])
        all_cross_chunk.extend(cross)
        total_claims += len(claims)
        total_errors += len(errors)
        total_warnings += len(warnings)
        docs_report.append({
            "doc_id": doc_id,
            "file": str(path.relative_to(ROOT)),
            "status": "ok" if not errors else "failed",
            "claims": len(claims),
            "cross_chunk_claims": cross,
            "errors": len(errors),
            "warnings": len(warnings),
            "issues": issues,
        })

    known = set(expected_docs)
    extra_files = sorted(p.name for p in knowledge_dir.glob("*.json") if p.stem not in known)

    report = {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "evidence_mode": "chunk_level_with_adjacent_support_chunks",
        "corpus_id": "corpus-full-v2-0dea63bde9bc",
        "knowledge_dir": str(knowledge_dir.relative_to(ROOT)) if knowledge_dir.is_relative_to(ROOT) else str(knowledge_dir),
        "chunks_source": str(chunks_path.relative_to(ROOT)) if chunks_path.is_relative_to(ROOT) else str(chunks_path),
        "summary": {
            "docs_expected": len(expected_docs),
            "docs_present": len([d for d in docs_report if d["status"] != "missing"]),
            "docs_ok": len([d for d in docs_report if d["status"] == "ok"]),
            "docs_failed": len([d for d in docs_report if d["status"] == "failed"]),
            "claims_total": total_claims,
            "errors_total": total_errors,
            "warnings_total": total_warnings,
            "cross_chunk_claims_total": len(all_cross_chunk),
        },
        "rejected_claims": rejected,
        "cross_chunk_claims": all_cross_chunk,
        "docs": docs_report,
        "extra_files": extra_files,
    }

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
    print(f"report: {report_path}")
    if rejected:
        print(f"rejected_claims: {rejected}")
    for d in docs_report:
        if d["status"] != "ok":
            print(f"[{d['status'].upper()}] {d['doc_id']}: {d['errors']} ERROR, {d['warnings']} WARN")
            for it in d["issues"]:
                if it["severity"] == "ERROR":
                    print(f"  - {it['code']} [{it['claim_id']}]: {it['message']}")
    return 0 if total_errors == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
