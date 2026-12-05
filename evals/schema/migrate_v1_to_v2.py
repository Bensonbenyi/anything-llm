#!/usr/bin/env python3
"""P1：Pilot 168 题一次性迁移 v1 → Schema v2。

只做字段补齐，不改题目内容、不改 gold 事实：
- category → primary_task（category 保留为兼容字段）；
- gold_chunk_ids → primary_gold_chunk_ids；alternative_gold_chunk_ids 初始为空；
- T3/T5 多 chunk 题补 evidence_groups（complementary，required=true）；
- T9 补 version_context 五字段（人工按源文档核定，见 T9_VERSION_CONTEXT）；
- 补 provenance（source_sha256 / doc_version / annotation_version / dataset_version / chunk_config / embedding_model / reranker_model）；
- 其余 v1 字段原样保留。

用法：
    python3 evals/schema/migrate_v1_to_v2.py \
      --dataset-dir evals/datasets/corpus-small-0e483c54a04d \
      --output-dir evals/datasets/corpus-small-0e483c54a04d/qset-v2-pilot
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter, OrderedDict
from pathlib import Path

SOURCE_FILES = [
    "path-a/seed-d1-d4.jsonl",
    "path-a/seed-d5-d8.jsonl",
    "path-a/t6-multiturn.jsonl",
    "path-a/t7-unanswerable.jsonl",
    "path-a/t8-near-miss.jsonl",
    "path-a/t9-version-sensitive.jsonl",
    "path-b/synthesized-t1.jsonl",
    "path-b/synthesized-t2.jsonl",
    "path-b/synthesized-t3.jsonl",
    "path-b/synthesized-t4.jsonl",
    "path-b/synthesized-t5.jsonl",
]

# T9 八题的 version_context 由人工依据源文档核定；未载明的日期统一写 "not-stated"。
T9_VERSION_CONTEXT = {
    "t9-d1-0001": {
        "doc_version": "v2.1",
        "effective_date": "not-stated",
        "publish_date": "not-stated",
        "supersedes": "v2.0",
        "question_time_scope": "v2.1（当前硬件版本；旧版 v2.0 值仅作对照）",
    },
    "t9-d2-0001": {
        "doc_version": "2025 修订版",
        "effective_date": "2025-01-01",
        "publish_date": "not-stated",
        "supersedes": "2024 版",
        "question_time_scope": "2025 版（现行）",
    },
    "t9-d3-0001": {
        "doc_version": "2025 年 3 月修订版",
        "effective_date": "2025-04-01",
        "publish_date": "2025-03",
        "supersedes": "2024 版",
        "question_time_scope": "2025 修订版（现行）",
    },
    "t9-d4-0001": {
        "doc_version": "2025 修订版",
        "effective_date": "not-stated",
        "publish_date": "2025",
        "supersedes": "2024 版",
        "question_time_scope": "2025 修订版（现行）",
    },
    "t9-d5-0001": {
        "doc_version": "2025 修订版",
        "effective_date": "not-stated",
        "publish_date": "2025",
        "supersedes": "2024 年初版第一章",
        "question_time_scope": "2025 修订版第一章（第二、三章仍按初版）",
    },
    "t9-d6-0001": {
        "doc_version": "v2",
        "effective_date": "not-stated",
        "publish_date": "not-stated",
        "supersedes": "v1",
        "question_time_scope": "v2（v1 于 2025-12-31 退役）",
    },
    "t9-d7-0001": {
        "doc_version": "2025 年度",
        "effective_date": "2025-01-01",
        "publish_date": "not-stated",
        "supersedes": "2024 年度报告",
        "question_time_scope": "2025 年度（报告期 2025-01-01 至 2025-12-31）",
    },
    "t9-d8-0001": {
        "doc_version": "2025 修订版",
        "effective_date": "not-stated",
        "publish_date": "2025-08",
        "supersedes": "2024 年初版",
        "question_time_scope": "2025 修订版（现行）",
    },
}

VERSION_RE = re.compile(r"v\d+(?:\.\d+)*", re.IGNORECASE)


def load_fingerprint(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    per_file = {item["id"]: item["sha256"] for item in data["files"]["per_file"]}
    return {"per_file": per_file, "chunk_count": data["chunk_count"]}


def composite_source_sha256(doc_ids: list[str], per_file: dict[str, str]) -> str:
    hashes = [per_file[doc_id] for doc_id in sorted(doc_ids) if doc_id in per_file]
    if not hashes:
        return ""
    if len(hashes) == 1:
        return hashes[0]
    return hashlib.sha256("|".join(hashes).encode("utf-8")).hexdigest()


def derive_doc_version(doc_ids: list[str], manifest: dict) -> str:
    docs = {doc["id"]: doc for doc in manifest.get("docs", [])}
    for doc_id in sorted(doc_ids):
        doc = docs.get(doc_id, {})
        label = doc.get("version_label")
        if label:
            return str(label)
        title = doc.get("title", "")
        match = VERSION_RE.search(title)
        if match:
            return match.group(0)
    return "n/a"


def derive_secondary_tags(question: dict) -> list[str]:
    category = question["category"]
    tags: list[str] = []
    if category == "T3":
        tags.append("multi_hop")
        if len(set(question.get("gold_doc_ids", []))) >= 2:
            tags.append("cross_doc")
    elif category == "T4":
        tags.append("numeric")
        tags.append("table")
    elif category == "T9":
        tags.append("versioned")
    return tags


def build_evidence_groups(question: dict) -> list[dict]:
    if question["category"] not in ("T3", "T5"):
        return []
    chunk_ids = question.get("gold_chunk_ids", [])
    if len(chunk_ids) < 2:
        return []
    return [
        {
            "group_id": "eg-1",
            "role": "complementary",
            "chunk_ids": list(chunk_ids),
            "required": True,
        }
    ]


def migrate_question(question: dict, fingerprint: dict, manifest: dict) -> dict:
    category = question["category"]
    gold_doc_ids = list(question.get("gold_doc_ids", []))
    gold_chunk_ids = list(question.get("gold_chunk_ids", []))
    migrated = OrderedDict(
        [
            ("id", question["id"]),
            ("primary_task", category),
            ("category", category),
            ("secondary_tags", derive_secondary_tags(question)),
            ("domain", question["domain"]),
            ("sub_domain", question["sub_domain"]),
            ("question", question["question"]),
            ("expected_answer", question["expected_answer"]),
            ("key_facts", list(question.get("key_facts", []))),
            ("gold_doc_ids", gold_doc_ids),
            ("primary_gold_chunk_ids", gold_chunk_ids),
            ("alternative_gold_chunk_ids", []),
            ("evidence_groups", build_evidence_groups(question)),
            ("gold_chunk_ids", gold_chunk_ids),
            ("answerable", question["answerable"]),
            ("format", question["format"]),
            ("chat_mode", question["chat_mode"]),
            ("difficulty", question["difficulty"]),
            ("version_sensitive", question["version_sensitive"]),
        ]
    )
    if "history" in question:
        migrated["history"] = question["history"]
    if "negative_type" in question:
        migrated["negative_type"] = question["negative_type"]
    if "unanswerable_reason" in question:
        migrated["unanswerable_reason"] = question["unanswerable_reason"]
    if category == "T9":
        migrated["version_context"] = T9_VERSION_CONTEXT[question["id"]]
    if "distractor_chunk_ids" in question:
        migrated["distractor_chunk_ids"] = question["distractor_chunk_ids"]
    if "must_cite" in question:
        migrated["must_cite"] = question["must_cite"]
    if "notes" in question:
        migrated["notes"] = question["notes"]
    migrated["source_corpus_id"] = question["source_corpus_id"]
    migrated["provenance"] = OrderedDict(
        [
            ("source_sha256", composite_source_sha256(gold_doc_ids, fingerprint["per_file"])),
            ("doc_version", derive_doc_version(gold_doc_ids, manifest)),
            ("annotation_version", "ann-v2"),
            ("dataset_version", "pilot-v2"),
            ("chunk_config", "500/20"),
            ("embedding_model", "Xenova/bge-small-zh-v1.5"),
            ("reranker_model", "Xenova/ms-marco-MiniLM-L-6-v2"),
        ]
    )
    migrated["created_by"] = question["created_by"]
    migrated["reviewed_by"] = question["reviewed_by"]
    return migrated


def main() -> int:
    parser = argparse.ArgumentParser(description="Pilot 168 题 v1 → v2 迁移")
    parser.add_argument("--dataset-dir", type=Path, required=True, help="corpus-small 数据集目录")
    parser.add_argument("--output-dir", type=Path, required=True, help="迁移输出目录 qset-v2-pilot")
    args = parser.parse_args()

    dataset_dir = args.dataset_dir.resolve()
    output_dir = args.output_dir.resolve()
    manifest = json.loads((dataset_dir.parent.parent / "corpus-small" / "manifest.json").read_text(encoding="utf-8"))
    fingerprint = load_fingerprint(dataset_dir / "corpus-fingerprint.json")

    category_counts: Counter = Counter()
    domain_counts: Counter = Counter()
    migrated_total = 0
    file_counts: dict[str, int] = {}
    t7_with_gold = 0
    non_t7_without_primary_gold = 0
    filled = {
        "evidence_groups": 0,
        "version_context": 0,
        "history": 0,
        "distractor_chunk_ids": 0,
    }

    for relative in SOURCE_FILES:
        source_path = dataset_dir / relative
        if not source_path.exists():
            print(f"缺少源文件：{source_path}")
            return 2
        output_path = output_dir / relative
        output_path.parent.mkdir(parents=True, exist_ok=True)
        rows_out: list[str] = []
        count = 0
        with source_path.open("r", encoding="utf-8") as fh:
            for raw in fh:
                if not raw.strip():
                    continue
                question = json.loads(raw)
                migrated = migrate_question(question, fingerprint, manifest)
                rows_out.append(json.dumps(migrated, ensure_ascii=False))
                count += 1
                migrated_total += 1
                category_counts[question["category"]] += 1
                domain_counts[question["domain"]] += 1
                if migrated["evidence_groups"]:
                    filled["evidence_groups"] += 1
                if "version_context" in migrated:
                    filled["version_context"] += 1
                if "history" in migrated:
                    filled["history"] += 1
                if "distractor_chunk_ids" in migrated:
                    filled["distractor_chunk_ids"] += 1
                if question["category"] == "T7":
                    if question.get("gold_doc_ids") or question.get("gold_chunk_ids"):
                        t7_with_gold += 1
                elif not migrated["primary_gold_chunk_ids"]:
                    non_t7_without_primary_gold += 1
        output_path.write_text("\n".join(rows_out) + "\n", encoding="utf-8")
        file_counts[relative] = count

    report = OrderedDict(
        [
            ("migration_version", "pilot-v2"),
            ("schema_version", "v2"),
            ("source_dataset", "corpus-small-0e483c54a04d"),
            ("source_paths", SOURCE_FILES),
            ("total", migrated_total),
            ("files", file_counts),
            ("by_category", dict(sorted(category_counts.items()))),
            ("by_domain", dict(sorted(domain_counts.items()))),
            ("field_fill_counts", filled),
            ("t9_version_context", T9_VERSION_CONTEXT),
            (
                "provenance_recipe",
                OrderedDict(
                    [
                        ("source_sha256", "单 gold 文档=该文件 SHA-256；多 gold 文档=按 doc_id 排序后以 | 拼接各 SHA-256 再取 SHA-256；T7 无 gold 为空字符串"),
                        ("doc_version", "取 manifest.version_label，缺失时从文档标题提取 vN.N，否则 n/a"),
                        ("dataset_version", "pilot-v2"),
                        ("annotation_version", "ann-v2"),
                        ("chunk_config", "500/20"),
                        ("embedding_model", "Xenova/bge-small-zh-v1.5"),
                        ("reranker_model", "Xenova/ms-marco-MiniLM-L-6-v2"),
                    ]
                ),
            ),
            (
                "checks",
                [
                    {"name": "total_168", "passed": migrated_total == 168, "actual": migrated_total},
                    {"name": "t9_version_context_8", "passed": filled["version_context"] == 8, "actual": filled["version_context"]},
                    {"name": "t7_no_gold", "passed": t7_with_gold == 0, "actual": t7_with_gold},
                    {
                        "name": "non_t7_has_primary_gold",
                        "passed": non_t7_without_primary_gold == 0,
                        "actual": non_t7_without_primary_gold,
                    },
                ],
            ),
        ]
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "migration-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"迁移完成：{migrated_total} 题 → {output_dir}")
    print(f"题型分布：{dict(sorted(category_counts.items()))}")
    print(f"字段补齐：{filled}")
    if migrated_total != 168:
        print("错误：迁移总数不是 168")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())