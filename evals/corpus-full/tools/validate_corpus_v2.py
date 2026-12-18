#!/usr/bin/env python3
"""语料库 v2 源文档 / Cluster Ledger 契约校验器（正式 P1）。

校验两件事：
1. Cluster Ledger JSON：字段契约、ID 唯一性、实体/数值/版本账本自洽（如 old_value != new_value）。
2. 单篇生成输出 JSON：与 `corpus-doc-generate.v1.md` 输出契约一致（status=ok 或 status=error），
   并核对它引用的 entity / numeric_fact / version_change 都存在于所属 Cluster Ledger；
   同时做基础文本门（长度、格式、日期合法性、占位残留、虚构声明）。

结构契约见：
  - evals/corpus-full/planning/cluster-ledger-schema.md
  - evals/corpus-full/planning/corpus-v2-source-schema.md

用法：
  python3 evals/corpus-full/tools/validate_corpus_v2.py --self-test
  python3 evals/corpus-full/tools/validate_corpus_v2.py --ledger <ledger.json|dir> --docs <doc.json|dir>
退出码：0 = 无 ERROR；1 = 存在 ERROR；2 = 参数错误。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

DOMAINS = [f"D{i}" for i in range(1, 9)]
FORMATS = ["pdf", "docx", "xlsx", "md"]
ENTITY_KINDS = ["company", "product", "drug", "person", "place", "api", "work"]

DOC_ID_RE = re.compile(r"^d[1-8]-\d{3}$")
CLUSTER_ID_RE = re.compile(r"^D[1-8]-c\d{1,2}$")
DATE_LOOSE_RE = re.compile(r"^(\d{4}-\d{2}(?:-\d{2})?|not-stated)$")
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

LEDGER_REQUIRED = ["cluster_id", "domain", "entities", "numeric_facts", "version_changes", "documents"]
LEDGER_ALLOWED = set(LEDGER_REQUIRED)

ENTITY_ALLOWED = {
    "entity_id", "kind", "canonical_name", "short_name", "english_name",
    "legal_name", "aliases", "version", "attributes",
}
ENTITY_REQUIRED = ["entity_id", "kind", "canonical_name"]

NUMERIC_FACT_ALLOWED = {
    "fact_id", "subject", "predicate", "value", "unit", "source_doc", "derived_from",
}
NUMERIC_FACT_REQUIRED = ["fact_id", "subject", "predicate", "value"]

VERSION_CHANGE_ALLOWED = {
    "change_id", "old_version", "new_version", "field", "old_value", "new_value",
}
VERSION_CHANGE_REQUIRED = ["change_id", "old_version", "new_version", "field", "old_value", "new_value"]

LEDGER_DOC_ALLOWED = {"doc_id", "format", "version", "role"}
LEDGER_DOC_REQUIRED = ["doc_id", "format", "version", "role"]

DOC_OK_REQUIRED = [
    "status", "doc_id", "format", "metadata", "entities_used",
    "numeric_facts_used", "version_changes_used", "content", "self_check",
]
DOC_OK_ALLOWED = set(DOC_OK_REQUIRED)
DOC_ERROR_REQUIRED = ["status", "code", "message"]
DOC_ERROR_ALLOWED = set(DOC_ERROR_REQUIRED)
ERROR_CODES = ["missing_ledger_field", "constraint_conflict"]

METADATA_REQUIRED = [
    "title", "domain", "sub_domain", "version", "doc_number", "publish_date", "fictional_disclaimer",
]
METADATA_ALLOWED = set(METADATA_REQUIRED)

SELF_CHECK_FIELDS = [
    "entity_consistent", "numeric_consistent", "date_valid", "version_consistent",
    "no_duplicate_content", "fictional_disclaimer_present", "issues",
]

RESIDUE_PATTERNS = [
    ("占位符残留", re.compile(r"\{\{[^{}]{0,80}\}\}")),
    ("占位符 XXX", re.compile(r"\bXXX\b")),
    ("占位符 某某", re.compile(r"某某")),
    ("重复后缀 片片", re.compile(r"片片")),
    ("模板坏句", re.compile(r"returns\s+407,\s*not\s+407", re.IGNORECASE)),
]
ILLEGAL_DATE_PATTERNS = [
    re.compile(r"\b\d{4}-(?:1[3-9]|[2-9]\d)-\d{2}\b"),
    re.compile(r"\b\d{4}-(?:0[0-9]|1[0-2])-(?:00|3[2-9]|[4-9]\d)\b"),
]
ANY_FULL_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")


def _issue(code: str, path: str, message: str, severity: str = "ERROR") -> dict:
    return {"severity": severity, "code": code, "path": path, "message": message}


def _nonempty_str(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_str_list(value: object, allow_empty: bool = True) -> bool:
    if not isinstance(value, list):
        return False
    if not allow_empty and not value:
        return False
    return all(isinstance(x, str) and bool(x.strip()) for x in value)


def _norm(value: object) -> str:
    return re.sub(r"\s+", "", str(value or "")).lower()


def _count_han(text: str) -> int:
    return len(re.findall(r"[一-鿿]", text))


def _count_nonspace(text: str) -> int:
    return len(re.sub(r"\s", "", text))


def _check_required(obj: dict, required: list[str], allowed: set[str], path: str) -> list[dict]:
    issues: list[dict] = []
    for key in obj:
        if key not in allowed:
            issues.append(_issue("unknown_field", f"{path}.{key}", f"未知字段 {key}"))
    for key in required:
        if key not in obj:
            issues.append(_issue("missing_field", f"{path}.{key}", f"缺少必填字段 {key}"))
        elif isinstance(obj[key], str) and not obj[key].strip():
            issues.append(_issue("empty_field", f"{path}.{key}", f"字段 {key} 不能为空"))
    return issues


def _check_date_string(value: str, path: str, issues: list[dict], code: str = "invalid_date") -> None:
    if value == "not-stated":
        return
    if not DATE_LOOSE_RE.match(value):
        issues.append(_issue(code, path, f"日期格式非法：{value!r}"))
        return
    if ISO_DATE_RE.match(value):
        try:
            datetime.strptime(value, "%Y-%m-%d")
        except ValueError:
            issues.append(_issue(code, path, f"日期不存在：{value!r}"))


def validate_ledger(ledger: object, path: str = "$") -> list[dict]:
    if not isinstance(ledger, dict):
        return [_issue("not_object", path, "Cluster Ledger 必须是 JSON 对象")]
    issues = _check_required(ledger, LEDGER_REQUIRED, LEDGER_ALLOWED, path)
    domain = ledger.get("domain")
    if domain is not None and domain not in DOMAINS:
        issues.append(_issue("invalid_enum", f"{path}.domain", f"非法领域 {domain!r}"))
    cluster_id = ledger.get("cluster_id")
    if _nonempty_str(cluster_id):
        if not CLUSTER_ID_RE.match(cluster_id):
            issues.append(_issue("invalid_id", f"{path}.cluster_id", "cluster_id 形如 D1-c1"))
        elif isinstance(domain, str) and not cluster_id.startswith(f"{domain}-c"):
            issues.append(_issue("cluster_domain_mismatch", f"{path}.cluster_id", "cluster_id 前缀必须与 domain 一致"))
    elif "cluster_id" in ledger:
        issues.append(_issue("empty_field", f"{path}.cluster_id", "cluster_id 不能为空"))

    doc_ids: set[str] = set()
    docs = ledger.get("documents")
    if docs is not None:
        if not isinstance(docs, list) or not docs:
            issues.append(_issue("invalid_type", f"{path}.documents", "documents 必须是非空数组"))
        else:
            for i, doc in enumerate(docs):
                dpath = f"{path}.documents[{i}]"
                if not isinstance(doc, dict):
                    issues.append(_issue("invalid_type", dpath, "document 必须是对象"))
                    continue
                issues.extend(_check_required(doc, LEDGER_DOC_REQUIRED, LEDGER_DOC_ALLOWED, dpath))
                did = doc.get("doc_id")
                if isinstance(did, str):
                    if not DOC_ID_RE.match(did):
                        issues.append(_issue("invalid_doc_id", f"{dpath}.doc_id", "doc_id 形如 d1-001"))
                    elif isinstance(domain, str) and not did.startswith(domain.lower() + "-"):
                        issues.append(_issue("doc_domain_mismatch", f"{dpath}.doc_id", f"doc_id 前缀应为 {domain.lower()}-"))
                    if did in doc_ids:
                        issues.append(_issue("duplicate_doc_id", f"{dpath}.doc_id", f"doc_id 重复：{did}"))
                    doc_ids.add(did)
                if doc.get("format") not in FORMATS:
                    issues.append(_issue("invalid_enum", f"{dpath}.format", f"非法 format {doc.get('format')!r}"))
                if "version" in doc and not _nonempty_str(doc.get("version")):
                    issues.append(_issue("empty_field", f"{dpath}.version", "version 不能为空"))
                if "role" in doc and not _nonempty_str(doc.get("role")):
                    issues.append(_issue("empty_field", f"{dpath}.role", "role 不能为空"))

    entities = ledger.get("entities")
    entity_ids: set[str] = set()
    canonical_seen: dict[str, str] = {}
    if entities is not None:
        if not isinstance(entities, list) or not entities:
            issues.append(_issue("invalid_type", f"{path}.entities", "entities 必须是非空数组"))
        else:
            for i, ent in enumerate(entities):
                epath = f"{path}.entities[{i}]"
                if not isinstance(ent, dict):
                    issues.append(_issue("invalid_type", epath, "entity 必须是对象"))
                    continue
                issues.extend(_check_required(ent, ENTITY_REQUIRED, ENTITY_ALLOWED, epath))
                eid = ent.get("entity_id")
                if _nonempty_str(eid):
                    if eid in entity_ids:
                        issues.append(_issue("duplicate_entity_id", f"{epath}.entity_id", f"entity_id 重复：{eid}"))
                    entity_ids.add(eid)
                if ent.get("kind") is not None and ent.get("kind") not in ENTITY_KINDS:
                    issues.append(_issue("invalid_enum", f"{epath}.kind", f"非法 entity kind {ent.get('kind')!r}"))
                names = [ent.get("canonical_name")] + [
                    ent.get(k) for k in ("short_name", "english_name", "legal_name")
                ]
                for key in ("canonical_name", "short_name", "english_name", "legal_name", "version"):
                    if key in ent and not isinstance(ent.get(key), str):
                        issues.append(_issue("invalid_type", f"{epath}.{key}", f"{key} 必须是字符串"))
                if "aliases" in ent and not _is_str_list(ent.get("aliases")):
                    issues.append(_issue("invalid_type", f"{epath}.aliases", "aliases 必须是字符串数组"))
                if "attributes" in ent and not isinstance(ent.get("attributes"), dict):
                    issues.append(_issue("invalid_type", f"{epath}.attributes", "attributes 必须是对象"))
                canon = ent.get("canonical_name")
                if _nonempty_str(canon):
                    if "片片" in canon:
                        issues.append(_issue("residue_suffix", f"{epath}.canonical_name", "实体名含重复后缀“片片”"))
                    ncanon = _norm(canon)
                    if ncanon in canonical_seen:
                        issues.append(_issue("duplicate_entity_name", f"{epath}.canonical_name", f"canonical_name 与 {canonical_seen[ncanon]} 重复"))
                    canonical_seen[ncanon] = epath
                for name in names:
                    if isinstance(name, str) and "片片" in name:
                        issues.append(_issue("residue_suffix", epath, "实体名含重复后缀“片片”"))

    facts = ledger.get("numeric_facts")
    fact_ids: set[str] = set()
    if facts is not None:
        if not isinstance(facts, list):
            issues.append(_issue("invalid_type", f"{path}.numeric_facts", "numeric_facts 必须是数组"))
        else:
            for i, fact in enumerate(facts):
                fpath = f"{path}.numeric_facts[{i}]"
                if not isinstance(fact, dict):
                    issues.append(_issue("invalid_type", fpath, "numeric_fact 必须是对象"))
                    continue
                issues.extend(_check_required(fact, NUMERIC_FACT_REQUIRED, NUMERIC_FACT_ALLOWED, fpath))
                fid = fact.get("fact_id")
                if _nonempty_str(fid):
                    if fid in fact_ids:
                        issues.append(_issue("duplicate_fact_id", f"{fpath}.fact_id", f"fact_id 重复：{fid}"))
                    fact_ids.add(fid)
                value = fact.get("value")
                if "value" in fact and not (
                    isinstance(value, (int, float)) and not isinstance(value, bool)
                    or _nonempty_str(value)
                ):
                    issues.append(_issue("invalid_type", f"{fpath}.value", "value 必须是数字或非空字符串"))
                if "unit" in fact and not isinstance(fact.get("unit"), str):
                    issues.append(_issue("invalid_type", f"{fpath}.unit", "unit 必须是字符串"))
                src = fact.get("source_doc")
                if "source_doc" in fact:
                    if not isinstance(src, str):
                        issues.append(_issue("invalid_type", f"{fpath}.source_doc", "source_doc 必须是字符串"))
                    elif DOC_ID_RE.match(src) and doc_ids and src not in doc_ids:
                        issues.append(_issue("unknown_source_doc", f"{fpath}.source_doc", f"source_doc {src} 不在 documents 中"))
                derived = fact.get("derived_from")
                if derived is not None and not _nonempty_str(derived):
                    issues.append(_issue("invalid_type", f"{fpath}.derived_from", "derived_from 必须是字符串或 null"))

    changes = ledger.get("version_changes")
    change_ids: set[str] = set()
    if changes is not None:
        if not isinstance(changes, list):
            issues.append(_issue("invalid_type", f"{path}.version_changes", "version_changes 必须是数组"))
        else:
            for i, change in enumerate(changes):
                cpath = f"{path}.version_changes[{i}]"
                if not isinstance(change, dict):
                    issues.append(_issue("invalid_type", cpath, "version_change 必须是对象"))
                    continue
                issues.extend(_check_required(change, VERSION_CHANGE_REQUIRED, VERSION_CHANGE_ALLOWED, cpath))
                cid = change.get("change_id")
                if _nonempty_str(cid):
                    if cid in change_ids:
                        issues.append(_issue("duplicate_change_id", f"{cpath}.change_id", f"change_id 重复：{cid}"))
                    change_ids.add(cid)
                old_v, new_v = change.get("old_value"), change.get("new_value")
                if old_v is not None and new_v is not None:
                    if _norm(old_v) == _norm(new_v):
                        issues.append(_issue("version_change_noop", cpath, f"old_value 与 new_value 相同（占位残留）：{old_v!r}"))
                ov, nv = change.get("old_version"), change.get("new_version")
                if _nonempty_str(ov) and _nonempty_str(nv) and _norm(ov) == _norm(nv):
                    issues.append(_issue("version_change_noop", cpath, f"old_version 与 new_version 相同：{ov!r}"))
    return issues


def validate_corpus_doc(doc: object, ledger: dict | None = None, ledger_path: str = "ledger", path: str = "$") -> list[dict]:
    if not isinstance(doc, dict):
        return [_issue("not_object", path, "生成结果必须是 JSON 对象")]
    status = doc.get("status")
    if status == "error":
        issues = _check_required(doc, DOC_ERROR_REQUIRED, DOC_ERROR_ALLOWED, path)
        if doc.get("code") not in ERROR_CODES:
            issues.append(_issue("invalid_enum", f"{path}.code", f"error code 必须是 {ERROR_CODES}"))
        if "message" in doc and not _nonempty_str(doc.get("message")):
            issues.append(_issue("empty_field", f"{path}.message", "message 不能为空"))
        return issues
    if status != "ok":
        return [_issue("invalid_enum", f"{path}.status", "status 必须是 ok 或 error")]

    issues = _check_required(doc, DOC_OK_REQUIRED, DOC_OK_ALLOWED, path)
    doc_id = doc.get("doc_id")
    fmt = doc.get("format")
    if _nonempty_str(doc_id) and not DOC_ID_RE.match(doc_id):
        issues.append(_issue("invalid_doc_id", f"{path}.doc_id", "doc_id 形如 d1-001"))
    if fmt is not None and fmt not in FORMATS:
        issues.append(_issue("invalid_enum", f"{path}.format", f"非法 format {fmt!r}"))

    meta = doc.get("metadata")
    if not isinstance(meta, dict):
        issues.append(_issue("invalid_type", f"{path}.metadata", "metadata 必须是对象"))
        meta = {}
    else:
        issues.extend(_check_required(meta, METADATA_REQUIRED, METADATA_ALLOWED, f"{path}.metadata"))
        if meta.get("domain") is not None and meta.get("domain") not in DOMAINS:
            issues.append(_issue("invalid_enum", f"{path}.metadata.domain", f"非法领域 {meta.get('domain')!r}"))
        if isinstance(meta.get("sub_domain"), str) and isinstance(meta.get("domain"), str):
            if not meta["sub_domain"].startswith(f"{meta['domain']}."):
                issues.append(_issue("sub_domain_prefix", f"{path}.metadata.sub_domain", "sub_domain 必须以 {domain}. 开头"))
        if isinstance(meta.get("publish_date"), str) and meta["publish_date"]:
            _check_date_string(meta["publish_date"], f"{path}.metadata.publish_date", issues)
        disclaimer = meta.get("fictional_disclaimer")
        if isinstance(disclaimer, str) and disclaimer:
            if "虚构" not in disclaimer or not ("RAG" in disclaimer or "评测" in disclaimer):
                issues.append(_issue("disclaimer_invalid", f"{path}.metadata.fictional_disclaimer", "虚构声明必须包含“虚构”与“RAG/评测”说明"))

    ledger_entities = {}
    ledger_facts = {}
    ledger_changes = {}
    ledger_spec = None
    if isinstance(ledger, dict):
        ledger_entities = {
            e.get("entity_id"): e for e in (ledger.get("entities") or [])
            if isinstance(e, dict) and isinstance(e.get("entity_id"), str)
        }
        ledger_facts = {
            f.get("fact_id"): f for f in (ledger.get("numeric_facts") or [])
            if isinstance(f, dict) and isinstance(f.get("fact_id"), str)
        }
        ledger_changes = {
            c.get("change_id"): c for c in (ledger.get("version_changes") or [])
            if isinstance(c, dict) and isinstance(c.get("change_id"), str)
        }
        for spec in ledger.get("documents") or []:
            if isinstance(spec, dict) and spec.get("doc_id") == doc_id:
                ledger_spec = spec
                break
        if _nonempty_str(doc_id):
            if ledger_spec is None:
                issues.append(_issue("doc_not_in_ledger", f"{path}.doc_id", f"doc_id {doc_id} 不在所属 Cluster Ledger 的 documents 中"))
            else:
                if fmt != ledger_spec.get("format"):
                    issues.append(_issue("format_mismatch", f"{path}.format", f"format {fmt!r} 与账本 {ledger_spec.get('format')!r} 不一致"))
                if isinstance(meta.get("domain"), str) and meta.get("domain") != ledger.get("domain"):
                    issues.append(_issue("domain_mismatch", f"{path}.metadata.domain", "metadata.domain 与账本领域不一致"))
                spec_version = ledger_spec.get("version")
                if _nonempty_str(spec_version) and _nonempty_str(meta.get("version")) and spec_version != "n/a":
                    if _norm(spec_version) != _norm(meta.get("version")):
                        issues.append(_issue("version_mismatch", f"{path}.metadata.version", f"metadata.version {meta.get('version')!r} 与账本 {spec_version!r} 不一致"))

    entities_used = doc.get("entities_used")
    if not isinstance(entities_used, list):
        issues.append(_issue("invalid_type", f"{path}.entities_used", "entities_used 必须是数组"))
    else:
        if not entities_used:
            issues.append(_issue("entities_used_empty", f"{path}.entities_used", "entities_used 不能为空"))
        for i, item in enumerate(entities_used):
            upath = f"{path}.entities_used[{i}]"
            if not isinstance(item, dict):
                issues.append(_issue("invalid_type", upath, "entities_used 元素必须是对象"))
                continue
            issues.extend(_check_required(item, ["entity_id", "name_used", "role_in_doc"], {"entity_id", "name_used", "role_in_doc"}, upath))
            eid = item.get("entity_id")
            if ledger_entities and _nonempty_str(eid):
                ent = ledger_entities.get(eid)
                if ent is None:
                    issues.append(_issue("entity_unknown", f"{upath}.entity_id", f"entity_id {eid} 不在 Cluster Ledger 中"))
                else:
                    allowed = [
                        ent.get("canonical_name"), ent.get("short_name"), ent.get("english_name"),
                        ent.get("legal_name"),
                    ] + list(ent.get("aliases") or [])
                    allowed_norm = {_norm(x) for x in allowed if isinstance(x, str) and x.strip()}
                    name_used = item.get("name_used")
                    if _nonempty_str(name_used) and _norm(name_used) not in allowed_norm:
                        issues.append(_issue("entity_name_mismatch", f"{upath}.name_used", f"name_used {name_used!r} 不是账本实体 {eid} 的规范名/别名"))

    numeric_used = doc.get("numeric_facts_used")
    if not isinstance(numeric_used, list):
        issues.append(_issue("invalid_type", f"{path}.numeric_facts_used", "numeric_facts_used 必须是数组"))
    else:
        for i, item in enumerate(numeric_used):
            upath = f"{path}.numeric_facts_used[{i}]"
            if not isinstance(item, dict):
                issues.append(_issue("invalid_type", upath, "numeric_facts_used 元素必须是对象"))
                continue
            issues.extend(_check_required(item, ["fact_id", "value_text_used", "location"], {"fact_id", "value_text_used", "location"}, upath))
            fid = item.get("fact_id")
            if ledger_facts and _nonempty_str(fid):
                fact = ledger_facts.get(fid)
                if fact is None:
                    issues.append(_issue("numeric_fact_unknown", f"{upath}.fact_id", f"fact_id {fid} 不在 Cluster Ledger 中"))
                else:
                    ledger_value = str(fact.get("value", ""))
                    value_digits = re.findall(r"\d+(?:\.\d+)?", ledger_value.replace(",", ""))
                    used = str(item.get("value_text_used", "")).replace(",", "")
                    for num in value_digits:
                        if num not in used:
                            issues.append(_issue("numeric_fact_value_mismatch", f"{upath}.value_text_used", f"value_text_used 未包含账本数值 {num}"))
                    if isinstance(fact.get("unit"), str) and fact["unit"] and fact["unit"] not in used:
                        issues.append(_issue("numeric_fact_value_mismatch", f"{upath}.value_text_used", f"value_text_used 未包含账本单位 {fact['unit']!r}"))

    changes_used = doc.get("version_changes_used")
    if not isinstance(changes_used, list):
        issues.append(_issue("invalid_type", f"{path}.version_changes_used", "version_changes_used 必须是数组"))
    else:
        for i, item in enumerate(changes_used):
            upath = f"{path}.version_changes_used[{i}]"
            if not isinstance(item, dict):
                issues.append(_issue("invalid_type", upath, "version_changes_used 元素必须是对象"))
                continue
            issues.extend(_check_required(
                item, ["change_id", "field", "old_value", "new_value"],
                {"change_id", "field", "old_value", "new_value"}, upath,
            ))
            cid = item.get("change_id")
            if ledger_changes and _nonempty_str(cid):
                change = ledger_changes.get(cid)
                if change is None:
                    issues.append(_issue("version_change_unknown", f"{upath}.change_id", f"change_id {cid} 不在 Cluster Ledger 中"))
                else:
                    for key in ("field", "old_value", "new_value"):
                        if _norm(item.get(key)) != _norm(change.get(key)):
                            issues.append(_issue("version_change_mismatch", f"{upath}.{key}", f"{key} 与账本不一致：{item.get(key)!r} != {change.get(key)!r}"))

    content = doc.get("content")
    content_text = ""
    if fmt == "xlsx":
        if not isinstance(content, dict):
            issues.append(_issue("invalid_type", f"{path}.content", "format=xlsx 时 content 必须是 {sheets:[...]} 对象"))
        else:
            if set(content) - {"sheets"}:
                issues.append(_issue("unknown_field", f"{path}.content", f"xlsx content 只允许 sheets 字段，实际 {sorted(set(content) - {'sheets'})}"))
            sheets = content.get("sheets")
            if not isinstance(sheets, list) or not sheets:
                issues.append(_issue("xlsx_sheets_invalid", f"{path}.content.sheets", "sheets 必须是非空数组"))
            else:
                parts: list[str] = [str(meta.get("title", "")), str(meta.get("fictional_disclaimer", ""))]
                for i, sheet in enumerate(sheets):
                    spath = f"{path}.content.sheets[{i}]"
                    if not isinstance(sheet, dict):
                        issues.append(_issue("xlsx_sheet_invalid", spath, "sheet 必须是对象"))
                        continue
                    issues.extend(_check_required(sheet, ["name", "headers", "rows"], {"name", "headers", "rows"}, spath))
                    sheet_name = sheet.get("name")
                    if not _nonempty_str(sheet_name):
                        issues.append(_issue("xlsx_sheet_invalid", f"{spath}.name", "sheet name 不能为空"))
                    elif re.search(r"[\\/?*\[\]:]", sheet_name):
                        issues.append(_issue("xlsx_sheet_invalid", f"{spath}.name", "sheet name 不得包含 \\ / ? * [ ] : 等非法字符"))
                    headers = sheet.get("headers")
                    rows = sheet.get("rows")
                    if not isinstance(headers, list) or not headers or not all(_nonempty_str(h) for h in headers):
                        issues.append(_issue("xlsx_headers_invalid", f"{spath}.headers", "headers 必须是非空字符串数组"))
                        headers = []
                    if not isinstance(rows, list) or not rows:
                        issues.append(_issue("xlsx_rows_invalid", f"{spath}.rows", "rows 必须是非空数组"))
                        rows = []
                    for r_i, row in enumerate(rows):
                        rpath = f"{spath}.rows[{r_i}]"
                        if not isinstance(row, list) or (headers and len(row) != len(headers)):
                            issues.append(_issue("xlsx_rows_invalid", rpath, "row 必须是数组且列数与 headers 一致"))
                            continue
                        if not row or (isinstance(row[0], str) and not row[0].strip()):
                            issues.append(_issue("xlsx_row_identifier_missing", rpath, "每行第一列必须是可识别的行标识（项目/实体/版本）"))
                        for cell in row:
                            if not isinstance(cell, (str, int, float)) or isinstance(cell, bool):
                                issues.append(_issue("xlsx_rows_invalid", rpath, "单元格只能是字符串或数字"))
                                break
                    parts.append(str(sheet.get("name", "")))
                    parts.extend(str(h) for h in headers)
                    for row in rows:
                        if isinstance(row, list):
                            parts.extend(str(c) for c in row)
                content_text = "".join(parts)
    else:
        if not isinstance(content, str) or not content.strip():
            issues.append(_issue("content_empty", f"{path}.content", "content 必须是非空字符串（Markdown）"))
        else:
            content_text = content
            if not re.search(r"^#{1,6}\s+\S", content, re.MULTILINE):
                issues.append(_issue("markdown_heading_missing", f"{path}.content", "Markdown content 必须包含 # / ## 标题"))

    if isinstance(content, str) or (isinstance(content, dict) and isinstance(content.get("sheets"), list)):
        # 长度门
        han = _count_han(content_text)
        nonspace = _count_nonspace(content_text)
        domain = meta.get("domain")
        if fmt == "xlsx":
            if nonspace < 1800:
                issues.append(_issue("length_too_short", f"{path}.content", f"XLSX 解析文本 {nonspace} 非空白字符（<1800）"))
        elif domain == "D6":
            words = len(re.findall(r"[A-Za-z]+", content_text))
            if words < 650:
                issues.append(_issue("length_too_short", f"{path}.content", f"D6 英文单词 {words}（<650）"))
            if nonspace < 3800:
                issues.append(_issue("length_too_short", f"{path}.content", f"D6 非空白字符 {nonspace}（<3800）"))
        else:
            if han < 3000:
                issues.append(_issue("length_too_short", f"{path}.content", f"中文汉字 {han}（<3000）"))
            if han > 3600:
                issues.append(_issue("length_too_long", f"{path}.content", f"中文汉字 {han}（>3600）"))
        # 占位残留
        for label, pattern in RESIDUE_PATTERNS:
            if pattern.search(content_text):
                issues.append(_issue("residue_placeholder", f"{path}.content", f"内容命中占位/模板残留：{label}"))
        # 非法日期
        for pattern in ILLEGAL_DATE_PATTERNS:
            m = pattern.search(content_text)
            if m:
                issues.append(_issue("illegal_date", f"{path}.content", f"内容含非法日期：{m.group(0)}"))
        for m in ANY_FULL_DATE_RE.finditer(content_text):
            try:
                datetime.strptime(m.group(1), "%Y-%m-%d")
            except ValueError:
                issues.append(_issue("illegal_date", f"{path}.content", f"内容含不存在的日期：{m.group(1)}"))

    self_check = doc.get("self_check")
    if not isinstance(self_check, dict):
        issues.append(_issue("invalid_type", f"{path}.self_check", "self_check 必须是对象"))
    else:
        issues.extend(_check_required(self_check, SELF_CHECK_FIELDS, set(SELF_CHECK_FIELDS), f"{path}.self_check"))
        for key in SELF_CHECK_FIELDS[:-1]:
            if key in self_check and self_check.get(key) is not True:
                issues.append(_issue("self_check_failed", f"{path}.self_check.{key}", f"self_check.{key} 必须为 true"))
        if "issues" in self_check and not _is_str_list(self_check.get("issues")):
            issues.append(_issue("invalid_type", f"{path}.self_check.issues", "issues 必须是字符串数组"))
    return issues


# ---------------- self-test ----------------

def _valid_ledger() -> dict:
    return {
        "cluster_id": "D1-c1",
        "domain": "D1",
        "entities": [
            {
                "entity_id": "E1",
                "kind": "product",
                "canonical_name": "岚风 X7",
                "short_name": "X7",
                "english_name": "Lanfeng X7",
                "legal_name": "",
                "aliases": ["LF-X7C"],
                "version": "v2.1",
                "attributes": {"category": "壁挂式变频空调"},
            },
            {
                "entity_id": "E2",
                "kind": "company",
                "canonical_name": "岚风家电",
                "short_name": "岚风",
                "english_name": "Lanfeng Home Appliance",
                "legal_name": "岚风家电（虚构）有限公司",
                "aliases": [],
                "version": "n/a",
                "attributes": {},
            },
        ],
        "numeric_facts": [
            {
                "fact_id": "F1",
                "subject": "岚风 X7",
                "predicate": "额定制冷量",
                "value": 3600,
                "unit": "W",
                "source_doc": "d1-001",
                "derived_from": None,
            }
        ],
        "version_changes": [
            {
                "change_id": "C1",
                "old_version": "v2.0",
                "new_version": "v2.1",
                "field": "额定制冷量",
                "old_value": "3500 W",
                "new_value": "3600 W",
            }
        ],
        "documents": [
            {"doc_id": "d1-001", "format": "pdf", "version": "v2.1", "role": "manual_new"}
        ],
    }


def _valid_doc() -> dict:
    # 3000–3600 汉字正文
    body = "岚风 X7 变频空调使用说明，额定制冷量为 3600 W，额定制热量为 4500 W，适用面积 18 至 28 平方米。" * 100
    content = f"# 岚风 X7 使用说明书\n\n> 本文为虚构语料，仅用于 RAG 评测，不构成任何建议。\n\n## 一、产品概述\n\n{body}\n\n## 二、修订说明\n\n相比 v2.0，额定制冷量由 3500 W 调整为 3600 W。\n"
    return {
        "status": "ok",
        "doc_id": "d1-001",
        "format": "pdf",
        "metadata": {
            "title": "岚风 X7 变频空调使用说明书（v2.1）",
            "domain": "D1",
            "sub_domain": "D1.1 大家电说明书",
            "version": "v2.1",
            "doc_number": "D1-X7-21-001",
            "publish_date": "2026-03",
            "fictional_disclaimer": "本文为虚构语料，仅用于 RAG 评测，不构成任何建议。",
        },
        "entities_used": [
            {"entity_id": "E1", "name_used": "岚风 X7", "role_in_doc": "主体产品"},
            {"entity_id": "E1", "name_used": "LF-X7C", "role_in_doc": "型号别名"},
            {"entity_id": "E2", "name_used": "岚风家电", "role_in_doc": "生产企业"},
        ],
        "numeric_facts_used": [
            {"fact_id": "F1", "value_text_used": "3600 W", "location": "一、产品概述"}
        ],
        "version_changes_used": [
            {"change_id": "C1", "field": "额定制冷量", "old_value": "3500 W", "new_value": "3600 W"}
        ],
        "content": content,
        "self_check": {
            "entity_consistent": True,
            "numeric_consistent": True,
            "date_valid": True,
            "version_consistent": True,
            "no_duplicate_content": True,
            "fictional_disclaimer_present": True,
            "issues": [],
        },
    }


def run_self_test() -> int:
    ledger = _valid_ledger()
    doc = _valid_doc()
    issues = validate_ledger(ledger) + validate_corpus_doc(doc, ledger)
    if issues:
        print("[FAIL] 合法 ledger/doc 存在 ERROR：")
        for it in issues:
            print(" ", it)
        return 1
    print("[OK] 合法 Cluster Ledger + 生成输出通过")

    ok = True

    def expect(name: str, errs: list[dict], code: str) -> None:
        nonlocal ok
        codes = {e["code"] for e in errs}
        if code not in codes:
            print(f"[FAIL] {name} 未命中预期规则 {code}，实际 {sorted(codes)}")
            ok = False
        else:
            print(f"[OK] {name} 命中 {code}")

    # ledger 反例
    bad = json.loads(json.dumps(ledger))
    bad["version_changes"][0]["new_value"] = "3500 W"
    expect("ledger-noop-change", validate_ledger(bad), "version_change_noop")

    bad = json.loads(json.dumps(ledger))
    bad["entities"][0]["canonical_name"] = "岚风 X7 片片"
    expect("ledger-suffix", validate_ledger(bad), "residue_suffix")

    # doc 反例
    bad = json.loads(json.dumps(doc))
    bad["entities_used"][0]["entity_id"] = "E99"
    expect("doc-unknown-entity", validate_corpus_doc(bad, ledger), "entity_unknown")

    bad = json.loads(json.dumps(doc))
    bad["numeric_facts_used"][0]["fact_id"] = "F99"
    expect("doc-unknown-fact", validate_corpus_doc(bad, ledger), "numeric_fact_unknown")

    bad = json.loads(json.dumps(doc))
    bad["version_changes_used"][0]["new_value"] = "3700 W"
    expect("doc-change-mismatch", validate_corpus_doc(bad, ledger), "version_change_mismatch")

    bad = json.loads(json.dumps(doc))
    bad["content"] = bad["content"].replace("2026-03", "2025-12-35") + "\n2025-12-35\n"
    expect("doc-illegal-date", validate_corpus_doc(bad, ledger), "illegal_date")

    bad = json.loads(json.dumps(doc))
    bad["content"] = "# 标题\n\n本文为虚构语料，仅用于 RAG 评测。短文本。"
    expect("doc-too-short", validate_corpus_doc(bad, ledger), "length_too_short")

    error_obj = {"status": "error", "code": "missing_ledger_field", "message": "numeric_facts 缺少 F1"}
    if validate_corpus_doc(error_obj, ledger):
        print("[FAIL] 合法 error 契约被拒")
        ok = False
    else:
        print("[OK] error 契约通过")

    return 0 if ok else 1


def _iter_json(path: Path) -> list[tuple[Path, object]]:
    files: list[Path] = []
    if path.is_dir():
        files = sorted(list(path.glob("*.json")) + list(path.glob("*/*.json")))
    else:
        files = [path]
    out = []
    for f in files:
        try:
            out.append((f, json.loads(f.read_text(encoding="utf-8"))))
        except (OSError, json.JSONDecodeError) as exc:
            out.append((f, {"__load_error__": str(exc)}))
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="语料库 v2 源文档 / Cluster Ledger 契约校验")
    parser.add_argument("--ledger", default=None, help="Cluster Ledger JSON 文件或目录")
    parser.add_argument("--docs", default=None, help="单篇生成输出 JSON 文件或目录")
    parser.add_argument("--self-test", action="store_true", help="运行内置自测")
    args = parser.parse_args()

    if args.self_test:
        return run_self_test()
    if not args.ledger and not args.docs:
        parser.error("需要提供 --ledger 或 --docs，或使用 --self-test")

    total_errors = 0
    ledgers: list[tuple[Path, dict]] = []
    if args.ledger:
        for path, obj in _iter_json(Path(args.ledger)):
            if isinstance(obj, dict) and "__load_error__" in obj:
                print(f"[FAIL] {path}: {obj['__load_error__']}")
                total_errors += 1
                continue
            issues = validate_ledger(obj)
            errs = [i for i in issues if i["severity"] == "ERROR"]
            total_errors += len(errs)
            print(f"[{'OK' if not errs else 'FAIL'}] {path} ({len(errs)} ERROR)")
            for it in errs:
                print(f"  - {it['code']}: {it['path']} {it['message']}")
            ledgers.append((path, obj))

    if args.docs:
        for path, obj in _iter_json(Path(args.docs)):
            if isinstance(obj, dict) and "__load_error__" in obj:
                print(f"[FAIL] {path}: {obj['__load_error__']}")
                total_errors += 1
                continue
            doc_id = obj.get("doc_id") if isinstance(obj, dict) else None
            ledger = None
            if isinstance(doc_id, str) and len(doc_id) >= 3:
                prefix = doc_id.split("-")[0].upper()
                for _, cand in ledgers:
                    if isinstance(cand, dict) and any(
                        isinstance(d, dict) and d.get("doc_id") == doc_id
                        for d in (cand.get("documents") or [])
                    ):
                        ledger = cand
                        break
            issues = validate_corpus_doc(obj, ledger)
            errs = [i for i in issues if i["severity"] == "ERROR"]
            total_errors += len(errs)
            print(f"[{'OK' if not errs else 'FAIL'}] {path} ({len(errs)} ERROR)")
            for it in errs:
                print(f"  - {it['code']}: {it['path']} {it['message']}")
    return 0 if total_errors == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
