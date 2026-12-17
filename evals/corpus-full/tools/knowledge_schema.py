#!/usr/bin/env python3
"""知识卡 Schema v1（knowledge-v1）常量与校验函数。

2026-12-17 新口径：claim 不再包含 quote 字段；证据由 chunk_id 指向的 chunk 原文承担，
事实跨 chunk 时用可选 support_chunk_ids 记录相邻 chunk。
P1 只负责结构校验；chunk 原文支撑校验由 P3 的 check_knowledge.py 负责。
本模块被 P2/P3 的抽取与校验脚本复用，也可独立 CLI 使用：

    python3 evals/corpus-full/tools/knowledge_schema.py evals/corpus-full/knowledge/*.json
    python3 evals/corpus-full/tools/knowledge_schema.py --self-test
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

KNOWLEDGE_SCHEMA_VERSION = "knowledge-v1"

DOMAINS = [f"D{i}" for i in range(1, 9)]
FORMATS = ["pdf", "docx", "xlsx", "md"]
CLAIM_TYPES = ["fact", "numeric", "definition", "relation", "temporal", "procedure", "summary", "other"]
CONFIDENCE_LEVELS = ["high", "medium", "low"]
ENTITY_TYPES = ["product", "organization", "person", "location", "publication", "term", "other"]

DOC_REQUIRED = [
    "doc_id",
    "title",
    "domain",
    "sub_domain",
    "format",
    "doc_version",
    "summary",
    "topics",
    "entities",
    "temporal",
    "sections",
]
DOC_ALLOWED = set(DOC_REQUIRED) | {"notes"}

CLAIM_REQUIRED = [
    "claim_id",
    "doc_id",
    "chunk_id",
    "claim_type",
    "section",
    "subject",
    "predicate",
    "object",
    "confidence",
]
CLAIM_ALLOWED = set(CLAIM_REQUIRED) | {"normalized", "notes", "support_chunk_ids"}

TEMPORAL_FIELDS = ["publish_date", "effective_date", "supersedes", "time_scope"]
CLAIM_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]*-c\d{2,4}$")


def issue(code: str, path: str, message: str, severity: str = "ERROR") -> dict:
    return {"severity": severity, "code": code, "path": path, "message": message}


def strip_document_metadata(text: str) -> str:
    """剥离 chunk 文本开头的 <document_metadata> 包裹。"""
    return re.sub(r"<document_metadata>.*?</document_metadata>", "", text, flags=re.S)


def normalize_quote(text: str) -> str:
    """quote 比较口径：剥离元数据 + 去掉全部空白，避免 PDF 排版换行造成假失败。"""
    return re.sub(r"\s+", "", strip_document_metadata(text))


def quote_in_chunk(quote: str, chunk_text: str) -> bool:
    """判断 quote 是否为 chunk 原文的连续片段（空白归一化后）。"""
    q = normalize_quote(quote)
    return bool(q) and q in normalize_quote(chunk_text)


def _check_required(obj: dict, required: list[str], path: str) -> list[dict]:
    issues = []
    for key in required:
        if key not in obj:
            issues.append(issue("missing_field", f"{path}.{key}", f"缺少必填字段 {key}"))
        elif isinstance(obj[key], str) and not obj[key].strip():
            issues.append(issue("empty_field", f"{path}.{key}", f"字段 {key} 不能为空"))
    return issues


def _check_allowed(obj: dict, allowed: set[str], path: str) -> list[dict]:
    return [
        issue("unknown_field", f"{path}.{key}", f"未知字段 {key}")
        for key in obj
        if key not in allowed
    ]


def validate_doc(doc: dict, path: str = "doc") -> list[dict]:
    issues = _check_required(doc, DOC_REQUIRED, path) + _check_allowed(doc, DOC_ALLOWED, path)
    if not isinstance(doc, dict):
        return [issue("invalid_type", path, "doc 必须是对象")]

    if "domain" in doc and doc.get("domain") not in DOMAINS:
        issues.append(issue("invalid_enum", f"{path}.domain", f"非法领域 {doc.get('domain')!r}"))
    if "format" in doc and doc.get("format") not in FORMATS:
        issues.append(issue("invalid_enum", f"{path}.format", f"非法格式 {doc.get('format')!r}"))
    if isinstance(doc.get("sub_domain"), str) and isinstance(doc.get("domain"), str):
        if not doc["sub_domain"].startswith(f"{doc['domain']}."):
            issues.append(issue("sub_domain_prefix", f"{path}.sub_domain", "sub_domain 必须以 {domain}. 开头"))
    if isinstance(doc.get("summary"), str) and len(doc["summary"].strip()) < 20:
        issues.append(issue("summary_too_short", f"{path}.summary", "summary 至少 20 字"))

    for key in ("topics",):
        value = doc.get(key)
        if value is not None and (not isinstance(value, list) or not value or not all(isinstance(x, str) and x.strip() for x in value)):
            issues.append(issue("invalid_type", f"{path}.{key}", f"{key} 必须是非空字符串数组"))

    entities = doc.get("entities")
    if entities is not None:
        if not isinstance(entities, list) or not entities:
            issues.append(issue("invalid_type", f"{path}.entities", "entities 必须是非空数组"))
        else:
            for i, ent in enumerate(entities):
                epath = f"{path}.entities[{i}]"
                if not isinstance(ent, dict):
                    issues.append(issue("invalid_type", epath, "entity 必须是对象"))
                    continue
                if not isinstance(ent.get("name"), str) or not ent.get("name", "").strip():
                    issues.append(issue("empty_field", f"{epath}.name", "entity.name 不能为空"))
                if ent.get("type") not in ENTITY_TYPES:
                    issues.append(issue("invalid_enum", f"{epath}.type", f"非法 entity.type {ent.get('type')!r}"))
                aliases = ent.get("aliases", [])
                if not isinstance(aliases, list) or not all(isinstance(x, str) for x in aliases):
                    issues.append(issue("invalid_type", f"{epath}.aliases", "aliases 必须是字符串数组"))

    temporal = doc.get("temporal")
    if temporal is not None:
        if not isinstance(temporal, dict):
            issues.append(issue("invalid_type", f"{path}.temporal", "temporal 必须是对象"))
        else:
            for key in TEMPORAL_FIELDS:
                if not isinstance(temporal.get(key), str) or not temporal.get(key, "").strip():
                    issues.append(issue("empty_field", f"{path}.temporal.{key}", f"temporal.{key} 不能为空，未知写 not-stated"))

    sections = doc.get("sections")
    if sections is not None:
        if not isinstance(sections, list) or not sections:
            issues.append(issue("invalid_type", f"{path}.sections", "sections 必须是非空数组"))
        else:
            for i, sec in enumerate(sections):
                spath = f"{path}.sections[{i}]"
                if not isinstance(sec, dict):
                    issues.append(issue("invalid_type", spath, "section 必须是对象"))
                    continue
                if not isinstance(sec.get("heading"), str) or not sec.get("heading", "").strip():
                    issues.append(issue("empty_field", f"{spath}.heading", "section.heading 不能为空"))
                chunks = sec.get("chunk_ids")
                if not isinstance(chunks, list) or not chunks or not all(isinstance(x, str) and x.strip() for x in chunks):
                    issues.append(issue("invalid_type", f"{spath}.chunk_ids", "chunk_ids 必须是非空字符串数组"))

    doc_id = doc.get("doc_id")
    if isinstance(doc_id, str) and not re.match(r"^d[1-8]-\d{3}$", doc_id):
        issues.append(issue("invalid_doc_id", f"{path}.doc_id", "doc_id 形如 d1-001"))
    return issues


def validate_claim(claim: dict, doc_id: str | None, path: str, chunk_ids: set[str] | None = None) -> list[dict]:
    if not isinstance(claim, dict):
        return [issue("invalid_type", path, "claim 必须是对象")]
    issues = _check_required(claim, CLAIM_REQUIRED, path) + _check_allowed(claim, CLAIM_ALLOWED, path)

    claim_id = claim.get("claim_id")
    if isinstance(claim_id, str):
        if not CLAIM_ID_RE.match(claim_id):
            issues.append(issue("invalid_claim_id", f"{path}.claim_id", "claim_id 必须形如 d1-001-c001"))
        elif doc_id and not claim_id.startswith(f"{doc_id}-c"):
            issues.append(issue("claim_doc_mismatch", f"{path}.claim_id", "claim_id 前缀必须与 doc_id 一致"))

    if doc_id and claim.get("doc_id") not in (None, doc_id):
        issues.append(issue("claim_doc_mismatch", f"{path}.doc_id", "claim.doc_id 必须等于 doc.doc_id"))
    if claim.get("claim_type") not in CLAIM_TYPES:
        issues.append(issue("invalid_enum", f"{path}.claim_type", f"非法 claim_type {claim.get('claim_type')!r}"))
    if claim.get("confidence") not in CONFIDENCE_LEVELS:
        issues.append(issue("invalid_enum", f"{path}.confidence", f"非法 confidence {claim.get('confidence')!r}"))

    if "quote" in claim:
        issues.append(issue("deprecated_field", f"{path}.quote", "quote 字段已于 2026-12-17 口径变更中移除，请改用 chunk_id / support_chunk_ids"))

    support_chunks = claim.get("support_chunk_ids")
    primary_chunk = claim.get("chunk_id")
    if support_chunks is not None:
        if not isinstance(support_chunks, list) or not all(isinstance(x, str) and x.strip() for x in support_chunks):
            issues.append(issue("invalid_type", f"{path}.support_chunk_ids", "support_chunk_ids 必须是字符串数组"))
        else:
            if len(set(support_chunks)) != len(support_chunks):
                issues.append(issue("duplicate_support_chunk", f"{path}.support_chunk_ids", "support_chunk_ids 不得重复"))
            if primary_chunk in support_chunks:
                issues.append(issue("support_chunk_contains_primary", f"{path}.support_chunk_ids", "support_chunk_ids 不应包含主 chunk_id"))
            if chunk_ids is not None:
                for cid in support_chunks:
                    if cid not in chunk_ids:
                        issues.append(issue("claim_support_chunk_unknown", f"{path}.support_chunk_ids", f"辅助 chunk {cid} 不属于文档 {doc_id}"))

    normalized = claim.get("normalized")
    if normalized is not None:
        if not isinstance(normalized, dict):
            issues.append(issue("invalid_type", f"{path}.normalized", "normalized 必须是对象"))
        else:
            for key in ("value", "unit"):
                if key in normalized and not isinstance(normalized[key], str):
                    issues.append(issue("invalid_type", f"{path}.normalized.{key}", f"normalized.{key} 必须是字符串"))

    chunk_id = claim.get("chunk_id")
    if isinstance(chunk_id, str) and chunk_ids is not None and chunk_id not in chunk_ids:
        issues.append(issue("claim_unknown_chunk", f"{path}.chunk_id", f"chunk {chunk_id} 不属于文档 {doc_id}"))
    return issues


def validate_card(card: dict, chunk_index: dict[str, set[str]] | None = None) -> list[dict]:
    """校验一张知识卡；chunk_index 形如 {doc_id: {chunk_id, ...}}。"""
    if not isinstance(card, dict):
        return [issue("not_object", "$", "知识卡必须是 JSON 对象")]
    issues: list[dict] = []
    if card.get("schema_version") != KNOWLEDGE_SCHEMA_VERSION:
        issues.append(issue("schema_version_mismatch", "$.schema_version", f"schema_version 必须为 {KNOWLEDGE_SCHEMA_VERSION}"))

    doc = card.get("doc")
    if not isinstance(doc, dict):
        issues.append(issue("missing_doc", "$.doc", "缺少 doc 对象"))
        doc = {}
    else:
        issues.extend(validate_doc(doc, "$.doc"))

    claims = card.get("claims")
    if not isinstance(claims, list):
        issues.append(issue("missing_claims", "$.claims", "缺少 claims 数组"))
        claims = []
    elif not claims:
        issues.append(issue("empty_claims", "$.claims", "claims 至少 1 条"))

    doc_id = doc.get("doc_id") if isinstance(doc, dict) else None
    chunk_ids = None
    if chunk_index is not None and isinstance(doc_id, str):
        chunk_ids = chunk_index.get(doc_id)
        if chunk_ids is None:
            issues.append(issue("unknown_doc", "$.doc.doc_id", f"文档 {doc_id} 不在 chunk 台账中"))

    seen: set[str] = set()
    for i, claim in enumerate(claims):
        cpath = f"$.claims[{i}]"
        issues.extend(validate_claim(claim, doc_id, cpath, chunk_ids))
        cid = claim.get("claim_id") if isinstance(claim, dict) else None
        if isinstance(cid, str):
            if cid in seen:
                issues.append(issue("duplicate_claim_id", f"{cpath}.claim_id", f"claim_id {cid} 重复"))
            seen.add(cid)
    return issues


def load_chunk_index(chunks_path: Path) -> dict[str, set[str]]:
    index: dict[str, set[str]] = {}
    with chunks_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            record = json.loads(line)
            index.setdefault(record["corpus_doc_id"], set()).add(record["chunk_id"])
    return index


def builtin_valid_card() -> dict:
    return {
        "schema_version": "knowledge-v1",
        "doc": {
            "doc_id": "d1-001",
            "title": "岚风 X7 变频空调使用说明书（v2.1）",
            "domain": "D1",
            "sub_domain": "D1.1 大家电说明书",
            "format": "pdf",
            "doc_version": "v2.1",
            "summary": "岚风 X7（LF-X7C）壁挂式变频空调的使用说明书，覆盖产品参数、安全须知、操作、维护与保修信息。",
            "topics": ["空调", "产品说明书", "安装与维护"],
            "entities": [
                {"name": "岚风 X7", "type": "product", "aliases": ["LF-X7C"]},
                {"name": "岚风家电", "type": "organization", "aliases": []},
            ],
            "temporal": {
                "publish_date": "2026-03",
                "effective_date": "not-stated",
                "supersedes": "v2.0",
                "time_scope": "v2.1",
            },
            "sections": [
                {"heading": "一、产品概述", "chunk_ids": ["797265df-8d8a-4cda-a029-d0599330effb"]},
            ],
        },
        "claims": [
            {
                "claim_id": "d1-001-c001",
                "doc_id": "d1-001",
                "chunk_id": "797265df-8d8a-4cda-a029-d0599330effb",
                "claim_type": "numeric",
                "section": "一、产品概述",
                "subject": "岚风 X7（LF-X7C）",
                "predicate": "额定制冷量",
                "object": "3600 W",
                "normalized": {"value": "3600", "unit": "W"},
                "confidence": "high",
                "notes": "",
            }
        ],
    }


def run_self_test() -> int:
    valid = builtin_valid_card()
    issues = validate_card(valid)
    if issues:
        print("[FAIL] 合法知识卡存在 ERROR：")
        for it in issues:
            print(" ", it)
        return 1

    bad = builtin_valid_card()
    bad["claims"][0]["claim_id"] = "bad-id"
    bad["claims"][0]["support_chunk_ids"] = ["not-a-chunk"]
    codes = {it["code"] for it in validate_card(bad, {"d1-001": {"797265df-8d8a-4cda-a029-d0599330effb"}})}
    expected = {"invalid_claim_id", "claim_support_chunk_unknown"}
    if not expected.issubset(codes):
        print(f"[FAIL] 非法知识卡未命中预期规则，实际={sorted(codes)}")
        return 1
    deprecated = builtin_valid_card()
    deprecated["claims"][0]["quote"] = "旧字段"
    if "deprecated_field" not in {it["code"] for it in validate_card(deprecated)}:
        print("[FAIL] quote 残留未被拦截")
        return 1
    print("[OK] knowledge-v1 自测通过：合法卡 0 ERROR，非法卡/废弃 quote 字段命中预期规则")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="知识卡 Schema v1 校验")
    parser.add_argument("files", nargs="*", help="知识卡 JSON 文件")
    parser.add_argument("--self-test", action="store_true", help="运行内置自测")
    parser.add_argument("--chunks", default=None, help="chunks.jsonl 路径（可选，用于 chunk 归属校验）")
    args = parser.parse_args()

    if args.self_test:
        return run_self_test()

    if not args.files:
        parser.error("需要提供知识卡文件或 --self-test")

    chunk_index = load_chunk_index(Path(args.chunks)) if args.chunks else None
    total_errors = 0
    for file in args.files:
        path = Path(file)
        try:
            card = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            print(f"[ERROR] {path}: {exc}")
            total_errors += 1
            continue
        issues = validate_card(card, chunk_index)
        errors = [it for it in issues if it["severity"] == "ERROR"]
        total_errors += len(errors)
        status = "OK" if not errors else "FAIL"
        print(f"[{status}] {path} ({len(errors)} ERROR)")
        for it in errors:
            print(f"  - {it['code']}: {it['path']} {it['message']}")
    return 0 if total_errors == 0 else 1


if __name__ == "__main__":
    sys.exit(main())