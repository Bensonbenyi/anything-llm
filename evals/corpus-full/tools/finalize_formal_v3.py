#!/usr/bin/env python3
"""P7：把 200 正式题 + 40 鲁棒性题冻结为 formal-v3.0。

产出（evals/datasets/<corpus_id>/qset-v3-formal/）：
- questions-all.jsonl（200）
- dev.jsonl（40）/ regression-full.jsonl（120）/ regression-smoke.jsonl（20）/ hidden.jsonl（40）
- README.md
- dataset-version.json（版本、语料指纹、prompt/model、文件哈希、覆盖矩阵、绑定校验、版本策略、审核索引）

用法：
  python3 evals/corpus-full/tools/finalize_formal_v3.py
  python3 evals/corpus-full/tools/finalize_formal_v3.py --check
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CORPUS_ID = "corpus-full-v2-0dea63bde9bc"
DATASET_DIR = ROOT / "evals/datasets" / CORPUS_ID
QSET_DIR = DATASET_DIR / "qset-v3-formal"
ROB_DIR = DATASET_DIR / "qset-robustness"
CORPUS_FINGERPRINT = DATASET_DIR / "corpus-fingerprint.json"
INGEST_REPORT = DATASET_DIR / "ingest-report.json"
SOURCE_SHA_PATH = DATASET_DIR / "source-sha256.json"
FORMAL_MANIFEST_PATH = ROOT / "evals/corpus-full/manifest.json"
FORMAL_SOURCE_SHA_PATH = ROOT / "evals/corpus-full/source-sha256.json"
KNOWLEDGE_DIR = ROOT / "evals/corpus-full/knowledge"
PROMPTS_DIR = ROOT / "evals/corpus-full/prompts"
ROBUST_MANIFEST_PATH = ROOT / "evals/corpus-robustness/manifest.json"
ROBUST_CHECK = ROB_DIR / "qc/robustness-check.json"
ROBUST_PLAN = ROOT / "evals/corpus-full/planning/formal-v3-robustness-plan.json"
SPLIT_ASSIGNMENT = QSET_DIR / "qc/split-assignment.json"
SMOKE_SELECTION = QSET_DIR / "qc/regression-smoke-selection.json"
JUDGE_FREEZE = QSET_DIR / "judge-prompts-freeze.json"
QC_REPORT = QSET_DIR / "qc-report.json"
DUP_REPORT = QSET_DIR / "duplication-report.json"
CALIBRATION_REPORT = QSET_DIR / "qc/judge-calibration-report.json"
CALIBRATION_SET = QSET_DIR / "judge-calibration-set.jsonl"
KNOWLEDGE_CHECK = ROOT / "evals/corpus-full/knowledge-check-report.json"
KNOWLEDGE_SPOTCHECK = ROOT / "evals/corpus-full/knowledge-spotcheck.json"

DATASET_VERSION = "formal-v3.0"
QSET_VERSION = "qset-v3-formal-1"
ROBUST_QSET_VERSION = "qset-v3-robustness-1"
SCHEMA_VERSION = "v3-formal"
ANNOTATION_VERSION = "ann-v3"
KNOWLEDGE_SCHEMA_VERSION = "knowledge-v1"
FROZEN_AT = "2026-12-18"
TASKS = [f"T{i}" for i in range(1, 10)]
DOMAINS = [f"D{i}" for i in range(1, 9)]
QUOTAS = {"T1": 32, "T2": 28, "T3": 40, "T4": 22, "T5": 20, "T6": 18, "T7": 16, "T8": 14, "T9": 10}
SPLIT_QUOTAS = {"dev": 40, "regression": 120, "hidden": 40}
ROBUST_QUOTAS = {"missing_evidence": 8, "false_premise": 8, "conflicting_sources": 8,
                 "distractor_noise": 6, "version_conflict": 6, "partial_evidence": 4}
PROMPT_FILES = [
    "doc-knowledge-extract.v1.md",
    "question-t2.v1.md", "question-t3.v1.md", "question-t4.v1.md", "question-t5.v1.md",
    "question-t6.v1.md", "question-t7.v1.md", "question-t8.v1.md", "question-t9.v1.md",
    "judge-question.v1.md", "judge-answer.v2.md",
]
DATASET_VERSION_PATH = QSET_DIR / "dataset-version.json"
README_PATH = QSET_DIR / "README.md"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def prompt_versions() -> dict:
    out = {}
    for name in PROMPT_FILES:
        path = PROMPTS_DIR / name
        if not path.exists():
            raise SystemExit(f"缺少 prompt：{path}")
        text = path.read_text(encoding="utf-8")
        head = text[:500]
        pid = re.search(r"^prompt_id:\s*(\S+)\s*$", head, flags=re.M)
        ver = re.search(r"^prompt_version:\s*(\S+)\s*$", head, flags=re.M)
        model = re.search(r"^model:\s*(\S+)\s*$", head, flags=re.M)
        temp = re.search(r"^temperature:\s*(\S+)\s*$", head, flags=re.M)
        out[f"{pid.group(1) if pid else name}@{ver.group(1) if ver else '?'}"] = {
            "file": name,
            "path": str(path.relative_to(ROOT)),
            "sha256": sha256_bytes(text.encode("utf-8")),
            "model": model.group(1) if model else None,
            "temperature": float(temp.group(1)) if temp else None,
        }
    return out


def compute(include_readme: bool = True) -> tuple[dict, list[str], dict[str, str], str]:
    errors: list[str] = []
    files_out: dict[str, str] = {}

    # ---------- 读取正式题 ----------
    task_files = sorted(QSET_DIR.glob("t*.jsonl"), key=lambda p: int(p.stem[1:]))
    if [p.name for p in task_files] != [f"t{i}.jsonl" for i in range(1, 10)]:
        errors.append(f"t1–t9 文件不完整：{[p.name for p in task_files]}")
    formal_lines: list[str] = []
    formal_records: list[dict] = []
    per_task_files: dict[str, dict] = {}
    for path in task_files:
        lines = [l for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
        recs = [json.loads(l) for l in lines]
        per_task_files[path.name] = {"records": len(recs), "sha256": sha256_file(path)}
        formal_lines.extend(lines)
        formal_records.extend(recs)
    formal_by_id = {r["id"]: r for r in formal_records}
    if len(formal_records) != 200 or len(formal_by_id) != 200:
        errors.append(f"正式题应为 200 且 id 唯一，实际 {len(formal_records)}/{len(formal_by_id)}")
    task_counts = Counter(r.get("primary_task") for r in formal_records)
    for t, n in QUOTAS.items():
        if task_counts.get(t, 0) != n:
            errors.append(f"{t} 配额 {n} 实际 {task_counts.get(t, 0)}")
    domain_counts = Counter(r.get("domain") for r in formal_records)
    for d in DOMAINS:
        if domain_counts.get(d, 0) != 25:
            errors.append(f"{d} 领域题数 25 实际 {domain_counts.get(d, 0)}")

    # 语料指纹与 source-sha256
    fingerprint = json.loads(CORPUS_FINGERPRINT.read_text(encoding="utf-8"))
    source_sha = json.loads(SOURCE_SHA_PATH.read_text(encoding="utf-8"))
    if fingerprint.get("corpus_id") != CORPUS_ID:
        errors.append("corpus-fingerprint corpus_id 不一致")
    if source_sha.get("file_count") != 400:
        errors.append(f"source-sha256 文件数 {source_sha.get('file_count')} != 400")
    formal_manifest = json.loads(FORMAL_MANIFEST_PATH.read_text(encoding="utf-8"))
    docs_by_id = {d["id"]: d for d in formal_manifest["docs"]}
    if len(docs_by_id) != 400:
        errors.append(f"正式 manifest 文档数 {len(docs_by_id)} != 400")
    formal_source_sha = json.loads(FORMAL_SOURCE_SHA_PATH.read_text(encoding="utf-8"))
    if formal_source_sha.get("collection_sha256") != source_sha.get("collection_sha256"):
        errors.append("dataset source-sha256 与 corpus-full/source-sha256 collection_sha256 不一致")
    file_shas = source_sha["files"]

    def expected_source_sha(gold_docs: list[str]) -> str:
        if not gold_docs:
            return ""
        if len(gold_docs) == 1:
            return file_shas[docs_by_id[gold_docs[0]]["source"]]
        vals = [file_shas[docs_by_id[d]["source"]] for d in sorted(gold_docs)]
        return sha256_bytes("|".join(vals).encode("utf-8"))

    # ---------- 正式题字段与绑定 ----------
    sha_mismatches = []
    corpus_mismatches = 0
    deprecated = 0
    for r in formal_records:
        rid = r.get("id")
        if r.get("schema_version") != SCHEMA_VERSION:
            errors.append(f"{rid} schema_version 非 {SCHEMA_VERSION}")
        if r.get("source_corpus_id") != CORPUS_ID:
            corpus_mismatches += 1
            errors.append(f"{rid} source_corpus_id 不匹配")
        prov = r.get("provenance") or {}
        if prov.get("dataset_version") != DATASET_VERSION:
            errors.append(f"{rid} provenance.dataset_version 不匹配")
        if prov.get("annotation_version") != ANNOTATION_VERSION:
            errors.append(f"{rid} provenance.annotation_version 不匹配")
        exp = expected_source_sha(r.get("gold_doc_ids") or [])
        if prov.get("source_sha256", "") != exp:
            sha_mismatches.append({"id": rid, "expected": exp, "actual": prov.get("source_sha256", "")})
        for field in ("quote", "evidence_quotes"):
            if field in r:
                deprecated += 1
                errors.append(f"{rid} 残留废弃字段 {field}")
        if r.get("primary_task") == "T7" and r.get("gold_doc_ids"):
            errors.append(f"{rid} T7 出现 gold_doc_ids")
    if sha_mismatches:
        errors.append(f"source_sha256 绑定不一致 {len(sha_mismatches)} 条")
    if corpus_mismatches:
        errors.append(f"source_corpus_id 不一致 {corpus_mismatches} 条")

    # ---------- 分集 ----------
    split_assignment = json.loads(SPLIT_ASSIGNMENT.read_text(encoding="utf-8"))
    splits = split_assignment.get("splits") or {}
    split_ids: dict[str, list[str]] = {}
    for name in ("dev", "regression", "hidden"):
        ids = splits.get(name) or []
        split_ids[name] = ids
        if len(ids) != SPLIT_QUOTAS[name]:
            errors.append(f"分集 {name} 数量 {len(ids)} != {SPLIT_QUOTAS[name]}")
        if len(set(ids)) != len(ids):
            errors.append(f"分集 {name} 有重复 id")
        for i in ids:
            if i not in formal_by_id:
                errors.append(f"分集 {name} 引用不存在题目 {i}")
    all_split_ids = set(split_ids["dev"]) | set(split_ids["regression"]) | set(split_ids["hidden"])
    if all_split_ids != set(formal_by_id):
        errors.append(f"分集与 200 题集合不一致：缺 {len(set(formal_by_id) - all_split_ids)} 多 {len(all_split_ids - set(formal_by_id))}")
    if (set(split_ids["dev"]) & set(split_ids["regression"])) or (set(split_ids["dev"]) & set(split_ids["hidden"])) or (set(split_ids["regression"]) & set(split_ids["hidden"])):
        errors.append("分集题目 id 存在跨集重叠")
    split_docs = {}
    for name, ids in split_ids.items():
        docs = set()
        for i in ids:
            docs.update(formal_by_id[i].get("gold_doc_ids") or [])
            if not formal_by_id[i].get("gold_doc_ids") and formal_by_id[i].get("primary_task") != "T7":
                errors.append(f"{i} 非 T7 缺 gold_doc_ids")
        split_docs[name] = docs
    for a, b in (("dev", "regression"), ("dev", "hidden"), ("regression", "hidden")):
        overlap = split_docs[a] & split_docs[b]
        if overlap:
            errors.append(f"文档隔离失败 {a}∩{b}={sorted(overlap)[:5]}")
    for name in ("dev", "regression", "hidden"):
        for d in DOMAINS:
            qs_d = [formal_by_id[i] for i in split_ids[name] if formal_by_id[i]["domain"] == d]
            if name == "dev" and len(qs_d) != 5:
                errors.append(f"dev {d} 题数 {len(qs_d)} != 5")
            if name == "regression" and len(qs_d) != 15:
                errors.append(f"regression {d} 题数 {len(qs_d)} != 15")
            if name == "hidden" and len(qs_d) != 5:
                errors.append(f"hidden {d} 题数 {len(qs_d)} != 5")
    smoke_payload = json.loads(SMOKE_SELECTION.read_text(encoding="utf-8"))
    smoke_ids = smoke_payload.get("ids") or []
    if len(smoke_ids) != 20 or len(set(smoke_ids)) != 20:
        errors.append(f"regression-smoke 应为 20 且唯一，实际 {len(smoke_ids)}")
    if not smoke_payload.get("ok"):
        errors.append("regression-smoke 选择检查未通过")
    if not set(smoke_ids) <= set(split_ids["regression"]):
        errors.append("regression-smoke 含非 regression 题目")

    # ---------- 鲁棒性题 ----------
    robust_records = load_jsonl(ROB_DIR / "robustness.jsonl")
    robust_by_id = {r["id"]: r for r in robust_records}
    if len(robust_records) != 40 or len(robust_by_id) != 40:
        errors.append(f"鲁棒性题应为 40 且唯一，实际 {len(robust_records)}/{len(robust_by_id)}")
    rob_sc = Counter(r.get("scenario") for r in robust_records)
    for sc, n in ROBUST_QUOTAS.items():
        if rob_sc.get(sc, 0) != n:
            errors.append(f"鲁棒性 {sc} 配额 {n} 实际 {rob_sc.get(sc, 0)}")
    rob_sha_bad = []
    rob_corpus_bad = 0
    rob_deprecated = 0
    rob_base_bad = []
    for r in robust_records:
        rid = r.get("id")
        if r.get("schema_version") != SCHEMA_VERSION:
            errors.append(f"{rid} schema_version 非 {SCHEMA_VERSION}")
        if r.get("suite") != "robustness":
            errors.append(f"{rid} suite != robustness")
        if r.get("source_corpus_id") != CORPUS_ID:
            rob_corpus_bad += 1
            errors.append(f"{rid} source_corpus_id 不匹配")
        prov = r.get("provenance") or {}
        if prov.get("dataset_version") != DATASET_VERSION or prov.get("annotation_version") != ANNOTATION_VERSION:
            errors.append(f"{rid} provenance 版本不匹配")
        exp = expected_source_sha(r.get("gold_doc_ids") or [])
        if prov.get("source_sha256", "") != exp:
            rob_sha_bad.append({"id": rid, "expected": exp, "actual": prov.get("source_sha256", "")})
        for field in ("quote", "evidence_quotes"):
            if field in r:
                rob_deprecated += 1
                errors.append(f"{rid} 残留废弃字段 {field}")
        if r.get("base_question_id") not in formal_by_id:
            rob_base_bad.append(rid)
    if rob_sha_bad:
        errors.append(f"鲁棒性 source_sha256 绑定不一致 {len(rob_sha_bad)} 条")
    if rob_corpus_bad:
        errors.append(f"鲁棒性 source_corpus_id 不一致 {rob_corpus_bad} 条")
    if rob_base_bad:
        errors.append(f"鲁棒性 base_question_id 不可追溯：{rob_base_bad[:5]}")
    rob_check = json.loads(ROBUST_CHECK.read_text(encoding="utf-8")) if ROBUST_CHECK.exists() else {}
    if not rob_check.get("ok"):
        errors.append("robustness-check.json 未通过")
    rob_manifest = json.loads(ROBUST_MANIFEST_PATH.read_text(encoding="utf-8"))
    overlay_ids = {d["id"] for d in rob_manifest["docs"] if d.get("origin") == "overlay"}
    if overlay_ids & set(docs_by_id):
        errors.append("robustness overlay id 与正式语料冲突")
    rob_fp = next(iter(sorted((ROOT / "evals/datasets").glob("corpus-robustness-*/corpus-fingerprint.json"))), None)
    rob_corpus_fp = json.loads(rob_fp.read_text(encoding="utf-8")) if rob_fp else {}
    if not rob_corpus_fp.get("corpus_id"):
        errors.append("缺少 robustness corpus-fingerprint.json")

    # ---------- 知识卡 / QC / 校准 ----------
    knowledge_files = sorted(KNOWLEDGE_DIR.glob("*.json"))
    knowledge_hashes = []
    knowledge_docs = knowledge_claims = cross_chunk = deprecated_knowledge = 0
    for path in knowledge_files:
        raw = path.read_bytes()
        knowledge_hashes.append(f"{path.name}:{sha256_bytes(raw)}")
        card = json.loads(raw.decode("utf-8"))
        knowledge_docs += 1 if isinstance(card.get("doc"), dict) else 0
        for claim in card.get("claims") or []:
            knowledge_claims += 1
            if claim.get("support_chunk_ids"):
                cross_chunk += 1
            for field in ("quote", "evidence_quotes"):
                if field in claim:
                    deprecated_knowledge += 1
    if knowledge_docs != 80:
        errors.append(f"知识卡文档数 {knowledge_docs} != 80")
    if deprecated_knowledge:
        errors.append(f"知识卡残留废弃字段 {deprecated_knowledge}")
    qc = json.loads(QC_REPORT.read_text(encoding="utf-8")) if QC_REPORT.exists() else {}
    dup = json.loads(DUP_REPORT.read_text(encoding="utf-8")) if DUP_REPORT.exists() else {}
    cal = json.loads(CALIBRATION_REPORT.read_text(encoding="utf-8")) if CALIBRATION_REPORT.exists() else {}
    judge_freeze = json.loads(JUDGE_FREEZE.read_text(encoding="utf-8")) if JUDGE_FREEZE.exists() else {}
    if (qc.get("summary") or {}).get("strict_ok") is not True:
        errors.append("正式题 validator strict_ok 不为 true")
    if (dup.get("summary") or {}).get("warnings_unreviewed", 1) != 0:
        errors.append("正式题 duplication WARN 未复核")
    if not (cal.get("result") or {}).get("passed"):
        errors.append("judge 校准未通过")
    know_check = json.loads(KNOWLEDGE_CHECK.read_text(encoding="utf-8")) if KNOWLEDGE_CHECK.exists() else {}
    know_spot = json.loads(KNOWLEDGE_SPOTCHECK.read_text(encoding="utf-8")) if KNOWLEDGE_SPOTCHECK.exists() else {}

    # ---------- 生成分集内容 ----------
    def jsonl_text(records: list[dict]) -> str:
        return "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n"
    questions_all_text = "\n".join(formal_lines) + "\n"
    dev_text = jsonl_text([formal_by_id[i] for i in split_ids["dev"]])
    reg_text = jsonl_text([formal_by_id[i] for i in split_ids["regression"]])
    smoke_text = jsonl_text([formal_by_id[i] for i in smoke_ids])
    hidden_text = jsonl_text([formal_by_id[i] for i in split_ids["hidden"]])
    robustness_text = (ROB_DIR / "robustness.jsonl").read_text(encoding="utf-8")
    if not robustness_text.endswith("\n"):
        robustness_text += "\n"

    # 覆盖矩阵
    matrix: dict[str, dict] = {}
    mat = defaultdict(Counter)
    for r in formal_records:
        mat[r["domain"]][r["primary_task"]] += 1
    for d in DOMAINS:
        matrix[d] = {t: mat[d].get(t, 0) for t in TASKS}
        matrix[d]["total"] = sum(mat[d].values())
    rob_matrix: dict[str, dict] = {}
    rmat = defaultdict(Counter)
    for r in robust_records:
        rmat[r["domain"]][r["scenario"]] += 1
    for d in DOMAINS:
        rob_matrix[d] = {s: rmat[d].get(s, 0) for s in ROBUST_QUOTAS}
        rob_matrix[d]["total"] = sum(rmat[d].values())

    counts = {
        "formal_total": len(formal_records),
        "formal_by_task": {t: task_counts.get(t, 0) for t in TASKS},
        "formal_by_domain": {d: domain_counts.get(d, 0) for d in DOMAINS},
        "formal_by_difficulty": dict(sorted(Counter(r.get("difficulty") for r in formal_records).items())),
        "formal_by_format": dict(sorted(Counter(r.get("format") for r in formal_records).items())),
        "formal_by_chat_mode": dict(sorted(Counter(r.get("chat_mode") for r in formal_records).items())),
        "formal_t3_subtypes": dict(sorted(Counter(
            next((tag for tag in (r.get("secondary_tags") or []) if tag in {"same_doc_cross_chunk", "same_domain_cross_doc", "cross_domain_same_kb", "cross_domain_cross_doc"}), "unknown")
            for r in formal_records if r.get("primary_task") == "T3"
        ).items())),
        "formal_t7_negative_types": dict(sorted(Counter(r.get("negative_type") for r in formal_records if r.get("primary_task") == "T7").items())),
        "formal_version_sensitive_true": sum(1 for r in formal_records if r.get("version_sensitive") is True),
        "formal_generation_channel": dict(sorted(Counter(r.get("generation_channel") for r in formal_records).items())),
        "formal_key_facts_total": sum(len(r.get("key_facts") or []) for r in formal_records),
        "formal_key_facts_required": sum(1 for r in formal_records for k in (r.get("key_facts") or []) if isinstance(k, dict) and k.get("required") is True),
        "formal_questions_with_quote_field": sum(1 for r in formal_records if "quote" in r),
        "formal_questions_with_evidence_quotes_field": sum(1 for r in formal_records if "evidence_quotes" in r),
        "robustness_total": len(robust_records),
        "robustness_by_scenario": {s: rob_sc.get(s, 0) for s in ROBUST_QUOTAS},
        "robustness_by_domain": dict(sorted(Counter(r.get("domain") for r in robust_records).items())),
        "robustness_by_task": dict(sorted(Counter(r.get("primary_task") for r in robust_records).items())),
        "robustness_by_expected_behavior": dict(sorted(Counter(r.get("expected_behavior") for r in robust_records).items())),
        "robustness_questions_with_quote_field": sum(1 for r in robust_records if "quote" in r),
        "robustness_questions_with_evidence_quotes_field": sum(1 for r in robust_records if "evidence_quotes" in r),
        "split_counts": {"dev": len(split_ids["dev"]), "regression_full": len(split_ids["regression"]),
                         "regression_smoke": len(smoke_ids), "hidden": len(split_ids["hidden"])},
        "split_gold_docs": {k: len(v) for k, v in split_docs.items()},
    }
    smoke_cov = smoke_payload.get("coverage") or {}

    # 文件哈希（不含 README 与 dataset-version 自身）
    file_entries: dict[str, dict] = {
        "questions_all": {"path": "questions-all.jsonl", "records": len(formal_records), "sha256": sha256_bytes(questions_all_text.encode("utf-8"))},
        "dev": {"path": "dev.jsonl", "records": len(split_ids["dev"]), "sha256": sha256_bytes(dev_text.encode("utf-8"))},
        "regression_full": {"path": "regression-full.jsonl", "records": len(split_ids["regression"]), "sha256": sha256_bytes(reg_text.encode("utf-8"))},
        "regression_smoke": {"path": "regression-smoke.jsonl", "records": len(smoke_ids), "sha256": sha256_bytes(smoke_text.encode("utf-8"))},
        "hidden": {"path": "hidden.jsonl", "records": len(split_ids["hidden"]), "sha256": sha256_bytes(hidden_text.encode("utf-8"))},
        "robustness": {"path": str((ROB_DIR / "robustness.jsonl").relative_to(QSET_DIR.parent).as_posix()),
                       "records": len(robust_records), "sha256": sha256_bytes(robustness_text.encode("utf-8"))},
        "per_task": per_task_files,
        "judge_calibration_set": {"path": "judge-calibration-set.jsonl", "records": len(load_jsonl(CALIBRATION_SET)) if CALIBRATION_SET.exists() else 0,
                                   "sha256": sha256_file(CALIBRATION_SET) if CALIBRATION_SET.exists() else None},
        "judge_prompts_freeze": {"path": "judge-prompts-freeze.json", "sha256": sha256_file(JUDGE_FREEZE) if JUDGE_FREEZE.exists() else None},
        "robustness_plan": {"path": "evals/corpus-full/planning/formal-v3-robustness-plan.json", "sha256": sha256_file(ROBUST_PLAN) if ROBUST_PLAN.exists() else None},
        "robustness_check": {"path": "qset-robustness/qc/robustness-check.json", "sha256": sha256_file(ROBUST_CHECK) if ROBUST_CHECK.exists() else None},
        "smoke_selection": {"path": "qc/regression-smoke-selection.json", "sha256": sha256_file(SMOKE_SELECTION) if SMOKE_SELECTION.exists() else None},
        "corpus_fingerprint": {"path": "corpus-fingerprint.json", "sha256": sha256_file(CORPUS_FINGERPRINT)},
        "corpus_source_sha256": {"path": "source-sha256.json", "sha256": sha256_file(SOURCE_SHA_PATH)},
        "phoenix_dataset_bindings": {
            "path": "qc/phoenix-dataset-bindings.json",
            "sha256": sha256_file(QSET_DIR / "qc/phoenix-dataset-bindings.json") if (QSET_DIR / "qc/phoenix-dataset-bindings.json").exists() else None,
        },
        "knowledge_collection": {
            "directory": "evals/corpus-full/knowledge",
            "documents": knowledge_docs,
            "claims": knowledge_claims,
            "cross_chunk_claims": cross_chunk,
            "collection_sha256": sha256_bytes("\n".join(sorted(knowledge_hashes)).encode("utf-8")),
            "deprecated_field_count": deprecated_knowledge,
        },
    }

    plan_path = ROOT / "evals/corpus-full/planning/formal-v3-question-plan.json"
    plan_by_id = {}
    if plan_path.exists():
        plan_by_id = {x.get("id"): x for x in (json.loads(plan_path.read_text(encoding="utf-8")).get("specs") or [])}
    t3_subtypes_final = Counter(
        (plan_by_id.get(r["id"], {}).get("subtype")
         or next((tag for tag in (r.get("secondary_tags") or []) if tag in {"same_doc_cross_chunk", "same_domain_cross_doc", "cross_domain_same_kb", "cross_domain_cross_doc"}), "unknown"))
        for r in formal_records if r.get("primary_task") == "T3"
    )
    counts["formal_t3_subtypes"] = dict(sorted(t3_subtypes_final.items()))
    pv = prompt_versions()
    models = {
        "generation": {"model": "glm-5.3-flash", "temperature": 1.0, "reasoning_effort": "low", "thinking": "enabled"},
        "judge": {"model": "glm-5.3-flash", "temperature": 0.0, "reasoning_effort": "low", "thinking": "enabled"},
        "judge_annotators": {"A": "glm-5.3-flash", "B": "glm-4-flash", "temperature": 0.0, "reasoning_effort": "low"},
    }
    version_doc = {
        "dataset_version": DATASET_VERSION,
        "qset_version": QSET_VERSION,
        "robustness_qset_version": ROBUST_QSET_VERSION,
        "schema_version": SCHEMA_VERSION,
        "annotation_version": ANNOTATION_VERSION,
        "knowledge_schema_version": KNOWLEDGE_SCHEMA_VERSION,
        "status": "frozen",
        "created_at": FROZEN_AT,
        "frozen_at": FROZEN_AT,
        "frozen_by": "finalize_formal_v3.py",
        "source_corpus_id": CORPUS_ID,
        "corpus": {
            "corpus_id": CORPUS_ID,
            "corpus": fingerprint.get("corpus"),
            "corpus_version": fingerprint.get("corpus_version"),
            "document_count": (fingerprint.get("files") or {}).get("count"),
            "chunk_count": fingerprint.get("chunk_count"),
            "files_total_sha256": fingerprint.get("files_total_sha256"),
            "source_manifest": fingerprint.get("source_manifest"),
            "source_manifest_sha256": fingerprint.get("source_manifest_sha256"),
            "source_sha256_collection": source_sha.get("collection_sha256"),
            "chunking": fingerprint.get("chunking"),
            "embedding": fingerprint.get("embedding"),
            "workspace": "rag-eval-corpus-full-v2",
        },
        "corpus_robustness": {
            "corpus_id": rob_corpus_fp.get("corpus_id"),
            "corpus": rob_corpus_fp.get("corpus"),
            "corpus_version": rob_corpus_fp.get("corpus_version"),
            "document_count": (rob_corpus_fp.get("files") or {}).get("count"),
            "chunk_count": rob_corpus_fp.get("chunk_count"),
            "files_total_sha256": rob_corpus_fp.get("files_total_sha256"),
            "source_sha256_collection": json.loads((ROOT / "evals/corpus-robustness/source-sha256.json").read_text(encoding="utf-8")).get("collection_sha256"),
            "workspace": "rag-eval-robustness",
            "workspace_id": 9,
            "overlay_docs": sorted(overlay_ids),
            "base_docs_in_workspace": len([d for d in rob_manifest["docs"] if d.get("origin") == "formal-base-copy"]),
            "omitted_docs": [d["doc_id"] for d in rob_manifest.get("omitted_docs", [])],
        },
        "chunk_config": "500/20",
        "embedding_model": "Xenova/bge-small-zh-v1.5",
        "reranker_model": "Xenova/ms-marco-MiniLM-L-6-v2",
        "models": models,
        "prompt_versions": {
            "knowledge_extract": "doc-knowledge-extract.v1",
            "question_generation": {
                "T1": "script-template-v1",
                "T2": "question-t2.v1", "T3": "question-t3.v1", "T4": "question-t4.v1",
                "T5": "question-t5.v1", "T6": "question-t6.v1", "T7": "question-t7.v1",
                "T8": "question-t8.v1", "T9": "question-t9.v1",
            },
            "script_template": "script-template-v1",
            "robustness_assembly": "robustness-build-v3/template-v1",
            "judge_question": "judge-question.v1",
            "judge_answer": "judge-answer.v2",
            "judge_design": "evals/corpus-full/prompts/judge-prompt-design.md",
            "files": pv,
        },
        "counts": counts,
        "coverage_matrix_domain_x_task": matrix,
        "robustness_coverage_matrix_domain_x_scenario": rob_matrix,
        "smoke_selection": {
            "path": "qc/regression-smoke-selection.json",
            "count": len(smoke_ids),
            "coverage": smoke_cov,
            "rule": smoke_payload.get("selection_rule"),
        },
        "files": file_entries,
        "binding": {
            "formal_records_checked": len(formal_records),
            "formal_records_with_source_sha256": sum(1 for r in formal_records if (r.get("provenance") or {}).get("source_sha256")),
            "formal_records_with_empty_source_sha256": sum(1 for r in formal_records if not (r.get("provenance") or {}).get("source_sha256")),
            "formal_source_sha256_mismatches": sha_mismatches,
            "formal_corpus_id_mismatches": corpus_mismatches,
            "formal_deprecated_field_records": deprecated,
            "robustness_records_checked": len(robust_records),
            "robustness_source_sha256_mismatches": rob_sha_bad,
            "robustness_corpus_id_mismatches": rob_corpus_bad,
            "robustness_deprecated_field_records": rob_deprecated,
            "robustness_base_question_ids_traceable": len(robust_records) - len(rob_base_bad),
            "robustness_base_question_ids_total": len(robust_records),
            "split_document_isolation": {
                "dev_docs": len(split_docs["dev"]),
                "regression_docs": len(split_docs["regression"]),
                "hidden_docs": len(split_docs["hidden"]),
                "pairwise_overlaps": 0,
            },
            "verified": not errors,
        },
        "quality_snapshot": {
            "validator_strict": {
                "errors": (qc.get("summary") or {}).get("errors"),
                "warnings": (qc.get("summary") or {}).get("warnings"),
                "warnings_reviewed": (qc.get("summary") or {}).get("warnings_reviewed"),
                "warnings_unreviewed": (qc.get("summary") or {}).get("warnings_unreviewed"),
                "strict_ok": (qc.get("summary") or {}).get("strict_ok"),
            },
            "evidence_closure": qc.get("evidence_closure"),
            "duplication_summary": dup.get("summary"),
            "robustness_validator": rob_check.get("validator"),
            "robustness_check": {
                "ok": rob_check.get("ok"),
                "overlay_isolation": rob_check.get("overlay_isolation"),
                "robustness_workspace": rob_check.get("robustness_workspace"),
            },
            "knowledge_cards": {
                "check_summary": know_check.get("summary"),
                "spotcheck_totals": know_spot.get("totals"),
                "spotcheck_result": know_spot.get("result"),
            },
            "judge_calibration": {
                "passed": (cal.get("result") or {}).get("passed"),
                "calibration_set_records": (cal.get("calibration_set") or {}).get("records"),
                "annotators": cal.get("annotators"),
                "dual_llm_agreement": cal.get("dual_llm_agreement"),
                "arbitration_count": (cal.get("arbitration") or {}).get("count"),
                "freeze": judge_freeze,
            },
            "t7_negative_check": "qc/t7-negative-check.json",
            "warnings_review": "qc/warnings-review.json",
            "self_check": "qc/self-check.json",
            "difficulty_calibration": "qc/difficulty-calibration.json",
        },
        "versioning_policy": {
            "current_dataset_version": DATASET_VERSION,
            "current_qset_version": QSET_VERSION,
            "bump_triggers": [
                "corpus_id / source_sha256 / files_total_sha256 / source_manifest_sha256 变化",
                "题目 schema_version、annotation_version、knowledge_schema_version 变化",
                "生成模型、temperature、reasoning_effort 或生成 prompt 版本/内容哈希变化",
                "judge 模型 / prompt 版本 / rubric 变化（须重跑 judge 校准集）",
                "证据口径（chunk 级 / 跨 chunk support / key_facts 结构）变化",
                "任何冻结题目的文本、答案、key_facts 或 gold chunk 变更（需新版本，不得静默覆盖）",
                "robustness overlay / omitted docs / 独立 workspace 配置变化",
            ],
            "note": "formal-v3.0 冻结后不得静默修改；任何变化必须产生新 dataset_version/qset_version 并重跑校验、judge 校准与 Phoenix 绑定。",
        },
        "audit_index": {
            "knowledge_cards": "evals/corpus-full/knowledge/",
            "knowledge_check_report": "evals/corpus-full/knowledge-check-report.json",
            "knowledge_spotcheck": "evals/corpus-full/knowledge-spotcheck.json",
            "generation_log": "generation-log.json",
            "qc_report": "qc-report.json",
            "duplication_report": "duplication-report.json",
            "t7_negative_check": "qc/t7-negative-check.json",
            "warnings_review": "qc/warnings-review.json",
            "difficulty_calibration": "qc/difficulty-calibration.json",
            "self_check": "qc/self-check.json",
            "split_assignment": "qc/split-assignment.json",
            "smoke_selection": "qc/regression-smoke-selection.json",
            "judge_calibration_set": "judge-calibration-set.jsonl",
            "judge_freezes": "judge-prompts-freeze.json",
            "judge_calibration_report": "qc/judge-calibration-report.json",
            "robustness_questions": "qset-robustness/robustness.jsonl",
            "robustness_qc": "qset-robustness/qc-report.json",
            "robustness_check": "qset-robustness/qc/robustness-check.json",
            "robustness_plan": "evals/corpus-full/planning/formal-v3-robustness-plan.json",
            "robustness_rules": "evals/corpus-full/planning/robustness-suite-rules.md",
            "phoenix_dataset_bindings": "qc/phoenix-dataset-bindings.json",
            "dod_checklist": "evals/artifacts/p8/dod-checklist.json",
            "reports": [
                "evals/corpus-full/reports/p2-corpus-v2-ingest-report.md",
                "evals/corpus-full/reports/p3-selection-and-knowledge-report.md",
                "evals/corpus-full/reports/p4-qc-tooling-report.md",
                "evals/corpus-full/reports/p5-formal-v3-question-report.md",
                "evals/corpus-full/reports/p6-robustness-report.md",
                "evals/corpus-full/reports/p7-p8-freeze-and-phoenix-report.md",
            ],
        },
    }

    # README（在 dataset-version 之外独立生成；其 hash 纳入 dataset-version）
    def readme_text() -> str:
        lines = []
        lines.append("# formal-v3.0 数据集（200 正式题 + 40 鲁棒性题）\n")
        lines.append(f"> 语料：`{CORPUS_ID}`（400 篇 / 5,378 chunks）；workspace：`rag-eval-corpus-full-v2` + `rag-eval-robustness`\n")
        lines.append(f"> 冻结：`{DATASET_VERSION}` / `{QSET_VERSION}` / `schema={SCHEMA_VERSION}` / `annotation={ANNOTATION_VERSION}` / `knowledge={KNOWLEDGE_SCHEMA_VERSION}`\n")
        lines.append("\n## 文件\n\n")
        lines.append("| 文件 | 条数 | 说明 |\n|---|---:|---|\n")
        lines.append(f"| `questions-all.jsonl` | {len(formal_records)} | 正式题全集（t1–t9 合并，按题型顺序） |\n")
        lines.append(f"| `dev.jsonl` | {len(split_ids['dev'])} | Dev 分集（每领域 5 题；16 篇文档） |\n")
        lines.append(f"| `regression-full.jsonl` | {len(split_ids['regression'])} | Regression-full（每领域 15 题；46 篇 gold 文档） |\n")
        lines.append(f"| `regression-smoke.jsonl` | {len(smoke_ids)} | Regression-smoke（覆盖 8 领域、T1–T9、三难度、四格式） |\n")
        lines.append(f"| `hidden.jsonl` | {len(split_ids['hidden'])} | Hidden（每领域 5 题；16 篇文档） |\n")
        lines.append(f"| `qset-robustness/robustness.jsonl` | {len(robust_records)} | 独立 Robustness Suite（6 场景 8/8/8/6/6/4） |\n")
        lines.append("| `dataset-version.json` | — | 版本、语料/prompt/模型指纹、文件哈希、覆盖矩阵与绑定校验 |\n\n")
        lines.append("## 题型 × 领域覆盖矩阵（正式题）\n\n")
        header = "| 领域 | " + " | ".join(TASKS) + " | 合计 |\n"
        sep = "|---|" + "---:|" * (len(TASKS) + 1) + "\n"
        lines.append(header + sep)
        for d in DOMAINS:
            lines.append(f"| {d} | " + " | ".join(str(matrix[d][t]) for t in TASKS) + f" | {matrix[d]['total']} |\n")
        lines.append("\n## 难度 / 子类型分布\n\n")
        diff = counts["formal_by_difficulty"]
        lines.append(f"- 难度：Easy {diff.get('easy', 0)} / Medium {diff.get('medium', 0)} / Hard {diff.get('hard', 0)}\n")
        lines.append(f"- T3 子类型：{counts['formal_t3_subtypes']}\n")
        lines.append(f"- T7 负样本：{counts['formal_t7_negative_types']}\n")
        lines.append(f"- 格式：{counts['formal_by_format']}\n")
        lines.append(f"- 证据闭环 key_facts：{counts['formal_key_facts_total']}（required {counts['formal_key_facts_required']}）\n")
        lines.append("\n## 鲁棒性 Suite\n\n")
        lines.append("| 场景 | 数量 | 预期行为 |\n|---|---:|---|\n")
        beh = {"missing_evidence": "refuse", "false_premise": "flag_false_premise", "conflicting_sources": "flag_conflict",
               "distractor_noise": "answer_grounded", "version_conflict": "answer_current_version", "partial_evidence": "answer_with_caveat"}
        for sc, n in ROBUST_QUOTAS.items():
            lines.append(f"| `{sc}` | {rob_sc.get(sc, 0)} | `{beh[sc]}` |\n")
        lines.append(f"\n- 独立 overlay：`evals/corpus-robustness/`（{len([d for d in rob_manifest['docs'] if d.get('origin') == 'formal-base-copy'])} 篇 base 副本 + {len(overlay_ids)} 篇 overlay）；workspace `rag-eval-robustness`（workspace_id=9）；独立 corpus `{rob_corpus_fp.get('corpus_id')}`（{rob_corpus_fp.get('chunk_count')} chunks）。\n")
        lines.append("- 规则与成对比较计划：`evals/corpus-full/planning/robustness-suite-rules.md`。\n")
        lines.append("\n## Phoenix Dataset 绑定\n\n")
        lines.append("- `formal-v3-dev`（40）、`formal-v3-regression-full`（120）、`formal-v3-regression-smoke`（20）、`formal-v3-hidden`（40）、`formal-v3-robustness`（40）；input=`question`，reference 含 `expected_answer` / `key_facts` / `gold_chunk_ids` / `evidence_groups` 等，metadata 绑定版本与 split。\n")
        lines.append("- 绑定校验记录：`qc/phoenix-dataset-bindings.json`（可用 `python3 evals/corpus-full/tools/import_formal_v3_phoenix.py --check` 复检）。\n")
        lines.append("\n## 版本与审核索引\n\n")
        lines.append("- 冻结检查：`python3 evals/corpus-full/tools/finalize_formal_v3.py --check`\n")
        lines.append("- 版本策略：任何 prompt/模型/语料/题集/overlay 变化必须升版并重跑校验与 Phoenix 绑定；不得静默覆盖冻结文件。\n")
        lines.append("- 代理审核说明：judge 校准仲裁与抽检结论均标注 `proxy-review`，不冒充人类双标。\n")
        lines.append("- 详细 QC/校准/冻结报告见 `evals/corpus-full/reports/` 与 `dataset-version.json` 的 `audit_index`。\n")
        return "".join(lines)

    readme = readme_text()
    version_doc["files"]["readme"] = {"path": "README.md", "sha256": sha256_bytes(readme.encode("utf-8"))}
    return version_doc, errors, {
        "questions-all.jsonl": questions_all_text,
        "dev.jsonl": dev_text,
        "regression-full.jsonl": reg_text,
        "regression-smoke.jsonl": smoke_text,
        "hidden.jsonl": hidden_text,
        "README.md": readme,
    }, robustness_text


def main() -> int:
    parser = argparse.ArgumentParser(description="P7 冻结 formal-v3.0")
    parser.add_argument("--check", action="store_true", help="只检查现有冻结文件与当前题集/prompt/语料是否一致")
    args = parser.parse_args()
    doc, errors, contents, robustness_text = compute()
    if errors:
        print("[FAIL] formal-v3.0 冻结检查失败：", file=sys.stderr)
        for e in errors:
            print(" -", e, file=sys.stderr)
        return 1
    if args.check:
        ok = True
        for name, expected in contents.items():
            path = QSET_DIR / name
            if not path.exists():
                print(f"[FAIL] 缺少 {name}", file=sys.stderr)
                ok = False
            elif path.read_text(encoding="utf-8") != expected:
                print(f"[FAIL] {name} 与当前冻结输入不一致（题集/分集/README 可能已改动，需升版或重跑冻结）", file=sys.stderr)
                ok = False
        rob_path = ROB_DIR / "robustness.jsonl"
        if not rob_path.exists() or rob_path.read_text(encoding="utf-8") != robustness_text:
            print("[FAIL] qset-robustness/robustness.jsonl 与预期不一致", file=sys.stderr)
            ok = False
        if not DATASET_VERSION_PATH.exists():
            print("[FAIL] 缺少 dataset-version.json", file=sys.stderr)
            ok = False
        else:
            existing = json.loads(DATASET_VERSION_PATH.read_text(encoding="utf-8"))
            if existing != doc:
                print("[FAIL] dataset-version.json 与当前题集/prompt/语料/prompt 哈希不一致（需升版本或重跑冻结）", file=sys.stderr)
                ok = False
        if ok:
            print(f"[OK] {DATASET_VERSION} 冻结状态一致：正式 {doc['counts']['formal_total']} + 鲁棒性 {doc['counts']['robustness_total']} 题；所有分集、README、dataset-version 与当前输入一致")
        return 0 if ok else 1

    for name, text in contents.items():
        (QSET_DIR / name).write_text(text, encoding="utf-8")
    # 若 robustness.jsonl 组织方式改变，保持原文件内容不变（已校验一致）
    DATASET_VERSION_PATH.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "dataset_version": DATASET_VERSION,
        "qset_version": QSET_VERSION,
        "formal_questions": doc["counts"]["formal_total"],
        "robustness_questions": doc["counts"]["robustness_total"],
        "split_counts": doc["counts"]["split_counts"],
        "binding_verified": doc["binding"]["verified"],
        "dataset_version_file": str(DATASET_VERSION_PATH.relative_to(ROOT)),
        "readme": str(README_PATH.relative_to(ROOT)),
        "files": {k: v.get("sha256") for k, v in doc["files"].items() if isinstance(v, dict) and "sha256" in v and k in ("questions_all", "dev", "regression_full", "regression_smoke", "hidden", "robustness", "readme")},
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
