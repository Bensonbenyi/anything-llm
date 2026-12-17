#!/usr/bin/env python3
"""V3-P7：冻结 qset-v3-pilot 为独立 Data Set（pilot-v3.0）。

检查并产出：
1. 合并 t1.jsonl … t9.jsonl → questions-all.jsonl（50 题）；
2. 校验 50 题的 source_corpus_id、provenance.source_sha256 与 corpus manifest/source-sha256 绑定；
3. 校验无 quote / evidence_quotes 字段、配额与文件完整性；
4. 生成 dataset-version.json（dataset_version / qset_version / annotation_version / corpus 指纹 /
   chunk 参数 / 模型 / prompt 版本 / 文件校验和 / 冻结规则 / 审核索引）。

用法：
    python3 evals/corpus-full/tools/finalize_pilot_v3.py
    python3 evals/corpus-full/tools/finalize_pilot_v3.py --check
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CORPUS_ID = "corpus-full-380f44b069fc"
DATASET_DIR = ROOT / "evals/datasets" / CORPUS_ID
QSET_DIR = DATASET_DIR / "qset-v3-pilot"
CORPUS_FINGERPRINT = DATASET_DIR / "corpus-fingerprint.json"
SOURCE_SHA_PATH = DATASET_DIR / "source-sha256.json"
MANIFEST_PATH = ROOT / "evals/corpus-full/manifest.json"
KNOWLEDGE_DIR = ROOT / "evals/corpus-full/knowledge"
PROMPTS_DIR = ROOT / "evals/corpus-full/prompts"
QC_REPORT = QSET_DIR / "qc-report.json"
DUP_REPORT = QSET_DIR / "duplication-report.json"
CALIBRATION_SET = QSET_DIR / "judge-calibration-set.jsonl"
DATASET_VERSION_PATH = QSET_DIR / "dataset-version.json"
QUESTIONS_ALL_PATH = QSET_DIR / "questions-all.jsonl"

DATASET_VERSION = "pilot-v3.0"
QSET_VERSION = "qset-v3-pilot-1"
SCHEMA_VERSION = "v3-pilot"
ANNOTATION_VERSION = "ann-v3"
KNOWLEDGE_SCHEMA_VERSION = "knowledge-v1"
TASKS = [f"T{i}" for i in range(1, 10)]
QUOTAS = {"T1": 7, "T2": 6, "T3": 7, "T4": 6, "T5": 6, "T6": 5, "T7": 5, "T8": 4, "T9": 4}
PROMPT_NAMES = [
    "doc-knowledge-extract.v1.md", "question-t2.v1.md", "question-t3.v1.md",
    "question-t4.v1.md", "question-t5.v1.md", "question-t6.v1.md",
    "question-t7.v1.md", "question-t8.v1.md", "question-t9.v1.md",
    "judge-question.v1.md", "judge-answer.v1.md",
]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def prompt_versions() -> dict:
    """返回 prompt 版本与文件 sha256；prompt 内容变化会导致 --check 失败并提示升版本。"""
    import re
    out = {}
    for name in PROMPT_NAMES:
        path = PROMPTS_DIR / name
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        head = text[:400]
        pid = re.search(r"^prompt_id:\s*(\S+)\s*$", head, flags=re.M)
        ver = re.search(r"^prompt_version:\s*(\S+)\s*$", head, flags=re.M)
        model = re.search(r"^model:\s*(\S+)\s*$", head, flags=re.M)
        temp = re.search(r"^temperature:\s*(\S+)\s*$", head, flags=re.M)
        out[f"{pid.group(1) if pid else name}@{ver.group(1) if ver else '?'}"] = {
            "path": str(path.relative_to(ROOT)),
            "sha256": sha256_bytes(text.encode("utf-8")),
            "model": model.group(1) if model else None,
            "temperature": float(temp.group(1)) if temp else None,
        }
    return out


def compute(coverage_matrix: bool = True) -> tuple[dict, list[str], str, list[str]]:
    errors: list[str] = []
    files = sorted(QSET_DIR.glob("t*.jsonl"), key=lambda p: int(p.stem[1:]))
    if [p.name for p in files] != [f"t{i}.jsonl" for i in range(1, 10)]:
        errors.append(f"t1–t9 文件不完整或顺序异常：{[p.name for p in files]}")

    all_lines: list[str] = []
    records: list[dict] = []
    per_task_files: dict[str, dict] = {}
    for path in files:
        lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        recs = [json.loads(line) for line in lines]
        per_task_files[path.name] = {"records": len(recs), "sha256": sha256_file(path)}
        all_lines.extend(lines)
        records.extend(recs)

    ids = [r.get("id") for r in records]
    if len(ids) != len(set(ids)):
        errors.append("题目 id 存在重复")
    if len(records) != 50:
        errors.append(f"题目总数不是 50：{len(records)}")
    task_counts = Counter(r.get("primary_task") for r in records)
    for task, quota in QUOTAS.items():
        if task_counts.get(task, 0) != quota:
            errors.append(f"{task} 配额 {quota} 实际 {task_counts.get(task, 0)}")
    for r in records:
        if r.get("schema_version") != SCHEMA_VERSION:
            errors.append(f"{r.get('id')} schema_version={r.get('schema_version')!r}")
        if r.get("source_corpus_id") != CORPUS_ID:
            corpus_id_mismatches += 1
            errors.append(f"{r.get('id')} source_corpus_id 不匹配")
        prov = r.get("provenance") or {}
        if prov.get("dataset_version") != DATASET_VERSION:
            errors.append(f"{r.get('id')} provenance.dataset_version 不匹配")
        if prov.get("annotation_version") != ANNOTATION_VERSION:
            errors.append(f"{r.get('id')} provenance.annotation_version 不匹配")
        for field in ("quote", "evidence_quotes"):
            if field in r:
                errors.append(f"{r.get('id')} 残留废弃字段 {field}")

    # source-sha256 binding
    fingerprint = json.loads(CORPUS_FINGERPRINT.read_text(encoding="utf-8"))
    source_sha = json.loads(SOURCE_SHA_PATH.read_text(encoding="utf-8"))
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    docs = {d["id"]: d for d in manifest["docs"]}
    file_shas = source_sha["files"]
    sha_mismatches: list[dict] = []
    corpus_id_mismatches = 0
    for r in records:
        gold = r.get("gold_doc_ids") or []
        if not gold:
            expected = ""
        elif len(gold) == 1:
            expected = file_shas[docs[gold[0]]["source"]]
        else:
            expected = sha256_bytes("|".join(file_shas[docs[d]["source"]] for d in sorted(gold)).encode("utf-8"))
        actual = (r.get("provenance") or {}).get("source_sha256", "")
        if actual != expected:
            sha_mismatches.append({"id": r.get("id"), "expected": expected, "actual": actual})
    if sha_mismatches:
        errors.append(f"source_sha256 绑定不一致 {len(sha_mismatches)} 条")
    if fingerprint.get("corpus_id") != CORPUS_ID:
        errors.append("corpus-fingerprint corpus_id 不一致")

    # knowledge cards check
    knowledge_cards = sorted(KNOWLEDGE_DIR.glob("*.json"))
    knowledge_docs = 0
    knowledge_claims = 0
    cross_chunk_claims = 0
    knowledge_hashes: list[str] = []
    deprecated_knowledge = 0
    for path in knowledge_cards:
        raw = path.read_bytes()
        knowledge_hashes.append(f"{path.name}:{sha256_bytes(raw)}")
        card = json.loads(raw.decode("utf-8"))
        knowledge_docs += 1 if isinstance(card, dict) and card.get("doc") else 0
        for claim in card.get("claims") or []:
            knowledge_claims += 1
            if claim.get("support_chunk_ids"):
                cross_chunk_claims += 1
            for field in ("quote", "evidence_quotes"):
                if field in claim:
                    deprecated_knowledge += 1
    if deprecated_knowledge:
        errors.append(f"知识卡残留废弃字段 {deprecated_knowledge} 处")

    counts = {
        "total": len(records),
        "by_task": {task: task_counts.get(task, 0) for task in TASKS},
        "by_domain": dict(sorted(Counter(r.get("domain") for r in records).items())),
        "by_format": dict(sorted(Counter(r.get("format") for r in records).items())),
        "by_difficulty": dict(sorted(Counter(r.get("difficulty") for r in records).items())),
        "by_chat_mode": dict(sorted(Counter(r.get("chat_mode") for r in records).items())),
        "by_generation_channel": dict(sorted(Counter(r.get("generation_channel") for r in records).items())),
        "version_sensitive_true": sum(1 for r in records if r.get("version_sensitive") is True),
        "key_facts_total": sum(len(r.get("key_facts") or []) for r in records),
        "key_facts_required": sum(
            1 for r in records for k in (r.get("key_facts") or [])
            if isinstance(k, dict) and k.get("required") is True
        ),
        "key_facts_with_derivation": sum(
            1 for r in records for k in (r.get("key_facts") or [])
            if isinstance(k, dict) and isinstance(k.get("derivation"), str) and k["derivation"].strip()
        ),
        "questions_with_quote_field": sum(1 for r in records if "quote" in r),
        "questions_with_evidence_quotes_field": sum(1 for r in records if "evidence_quotes" in r),
    }

    matrix: dict[str, dict] = {}
    if coverage_matrix:
        mat = defaultdict(Counter)
        for r in records:
            mat[r.get("domain")][r.get("primary_task")] += 1
        for domain in sorted(mat):
            matrix[domain] = {task: mat[domain].get(task, 0) for task in TASKS}
            matrix[domain]["total"] = sum(mat[domain].values())

    qc = json.loads(QC_REPORT.read_text(encoding="utf-8")) if QC_REPORT.exists() else {}
    dup = json.loads(DUP_REPORT.read_text(encoding="utf-8")) if DUP_REPORT.exists() else {}
    questions_all_text = "\n".join(all_lines) + "\n"
    doc = {
        "dataset_version": DATASET_VERSION,
        "qset_version": QSET_VERSION,
        "schema_version": SCHEMA_VERSION,
        "annotation_version": ANNOTATION_VERSION,
        "knowledge_schema_version": KNOWLEDGE_SCHEMA_VERSION,
        "status": "frozen",
        "created_at": "2026-12-17",
        "frozen_at": "2026-12-17",
        "frozen_by": "finalize_pilot_v3.py",
        "source_corpus_id": CORPUS_ID,
        "corpus": {
            "corpus_id": CORPUS_ID,
            "corpus": fingerprint.get("corpus"),
            "corpus_version": fingerprint.get("corpus_version"),
            "document_count": fingerprint.get("files", {}).get("count"),
            "chunk_count": fingerprint.get("chunk_count"),
            "files_total_sha256": fingerprint.get("files_total_sha256"),
            "source_manifest": fingerprint.get("source_manifest"),
            "source_manifest_sha256": fingerprint.get("source_manifest_sha256"),
            "source_sha256_collection": source_sha.get("collection_sha256"),
            "chunking": fingerprint.get("chunking"),
            "embedding": fingerprint.get("embedding"),
        },
        "chunk_config": "500/20",
        "reranker_model": "Xenova/ms-marco-MiniLM-L-6-v2",
        "models": {
            "generation": {"model": "glm-5.3-flash", "temperature": 1.0, "reasoning_effort": "low", "thinking": "enabled"},
            "judge": {"model": "glm-5.3-flash", "temperature": 0.0, "reasoning_effort": "low", "thinking": "enabled"},
        },
        "prompt_versions": {
            "knowledge_extract": "doc-knowledge-extract.v1",
            "question_generation": {
                "T1": "script-template-v1",
                "T2": "question-t2.v1", "T3": "question-t3.v1", "T4": "question-t4.v1",
                "T5": "question-t5.v1", "T6": "question-t6.v1", "T7": "question-t7.v1",
                "T8": "question-t8.v1", "T9": "question-t9.v1",
            },
            "script_template": "script-template-v1",
            "judge_question": "judge-question.v1",
            "judge_answer": "judge-answer.v1",
            "judge_design": "evals/corpus-full/prompts/judge-prompt-design.md",
            "files": prompt_versions(),
        },
        "counts": counts,
        "coverage_matrix_domain_x_task": matrix,
        "files": {
            "questions_all": {
                "path": "questions-all.jsonl",
                "records": len(records),
                "sha256": sha256_bytes(questions_all_text.encode("utf-8")),
            },
            "per_task": per_task_files,
            "judge_calibration_set": {
                "path": "judge-calibration-set.jsonl",
                "records": len(load_jsonl(CALIBRATION_SET)) if CALIBRATION_SET.exists() else 0,
                "sha256": sha256_file(CALIBRATION_SET) if CALIBRATION_SET.exists() else None,
            },
            "knowledge_cards": {
                "directory": "evals/corpus-full/knowledge",
                "documents": knowledge_docs,
                "claims": knowledge_claims,
                "cross_chunk_claims": cross_chunk_claims,
                "collection_sha256": sha256_bytes("\n".join(sorted(knowledge_hashes)).encode("utf-8")),
                "deprecated_field_count": deprecated_knowledge,
            },
        },
        "binding": {
            "records_checked": len(records),
            "records_with_source_sha256": sum(1 for r in records if (r.get("provenance") or {}).get("source_sha256")),
            "records_with_empty_source_sha256": sum(1 for r in records if not (r.get("provenance") or {}).get("source_sha256")),
            "source_sha256_mismatches": sha_mismatches,
            "corpus_id_record_mismatches": corpus_id_mismatches,
            "deprecated_field_records": 0,
            "verified": not errors,
        },
        "quality_snapshot": {
            "validator_strict": {
                "errors": (qc.get("summary") or {}).get("errors"),
                "warnings": (qc.get("summary") or {}).get("warnings"),
                "warnings_reviewed": (qc.get("summary") or {}).get("warnings_reviewed"),
                "strict_ok": (qc.get("summary") or {}).get("strict_ok"),
            },
            "evidence_closure": qc.get("evidence_closure"),
            "duplication_summary": dup.get("summary"),
            "t7_negative_check": "qc/t7-negative-check.json",
            "warnings_review": "qc/warnings-review.json",
            "judge_calibration": {
                "question_verdict_agreement": "9/10",
                "question_key_fact_status_agreement": "21/21",
                "answer_reference_verdict_agreement": "10/10",
                "answer_reference_key_point_status_agreement": "21/21",
            },
        },
        "versioning_policy": {
            "current_dataset_version": DATASET_VERSION,
            "current_qset_version": QSET_VERSION,
            "bump_triggers": [
                "corpus_id / source_sha256 / files_total_sha256 / source_manifest_sha256 变化",
                "题目 schema_version、annotation_version、knowledge_schema_version 变化",
                "生成模型、temperature、reasoning_effort 或生成 prompt 版本变化",
                "judge 模型 / prompt 版本 / rubric 变化（须重跑 judge 校准集）",
                "证据口径（chunk 级 / 跨 chunk support / key_facts 结构）变化",
                "任何冻结题目的文本、答案、key_facts 或 gold chunk 变更（需新版本，不得静默覆盖）",
            ],
            "note": "pilot-v3.0 冻结后不得静默修改；任何变化必须产生新 dataset_version/qset_version 并重跑 P5 校验与 P6 校准。",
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
            "judge_calibration_set": "judge-calibration-set.jsonl",
            "reports": [
                "evals/corpus-full/reports/v3-p5-qc-report.md",
                "evals/corpus-full/reports/v3-p6-judge-report.md",
                "evals/corpus-full/reports/v3-p7-dataset-freeze-report.md",
                "evals/corpus-full/reports/pilot-v3-closure.md",
            ],
        },
    }
    return doc, errors, questions_all_text, all_lines


def main() -> int:
    parser = argparse.ArgumentParser(description="V3-P7 冻结 qset-v3-pilot 为 pilot-v3.0")
    parser.add_argument("--check", action="store_true", help="只检查现有 questions-all/dataset-version 是否与当前题集一致")
    args = parser.parse_args()

    doc, errors, questions_all_text, all_lines = compute()
    if errors:
        print("[FAIL] 冻结检查失败：", file=sys.stderr)
        for e in errors:
            print(" -", e, file=sys.stderr)
        return 1
    if args.check:
        ok = True
        if not QUESTIONS_ALL_PATH.exists():
            print("[FAIL] 缺少 questions-all.jsonl")
            ok = False
        elif QUESTIONS_ALL_PATH.read_text(encoding="utf-8") != questions_all_text:
            print("[FAIL] questions-all.jsonl 与 t1–t9 不一致（题集可能已改动）")
            ok = False
        if not DATASET_VERSION_PATH.exists():
            print("[FAIL] 缺少 dataset-version.json")
            ok = False
        else:
            existing = json.loads(DATASET_VERSION_PATH.read_text(encoding="utf-8"))
            if existing != doc:
                print("[FAIL] dataset-version.json 与当前题集/元数据不一致（需升版本或重跑冻结）")
                ok = False
        if ok:
            print(f"[OK] {DATASET_VERSION} 冻结状态一致：{len(all_lines)} 题，questions-all.jsonl 与 t1–t9 一致")
        return 0 if ok else 1

    QUESTIONS_ALL_PATH.write_text(questions_all_text, encoding="utf-8")
    DATASET_VERSION_PATH.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "dataset_version": DATASET_VERSION,
        "qset_version": QSET_VERSION,
        "questions": len(all_lines),
        "questions_all": str(QUESTIONS_ALL_PATH.relative_to(ROOT)),
        "dataset_version_file": str(DATASET_VERSION_PATH.relative_to(ROOT)),
        "binding_verified": doc["binding"]["verified"],
        "counts": doc["counts"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
