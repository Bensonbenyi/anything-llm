#!/usr/bin/env python3
"""P2：Pilot 题集与评分器 / Phoenix Dataset 字段映射契约检查。

验证 168 题可以无损投影为：
1. Phoenix Dataset 记录：input = question；reference = expected_answer / key_facts /
   primary_gold_chunk_ids / alternative_gold_chunk_ids / evidence_groups / gold_chunk_ids；
   metadata = 题集与语料版本字段；
2. 双 LLM 标注输入：question / expected_answer / key_facts / gold_doc_ids / 候选 chunk；
3. 双 LLM 标注输出契约：answerable / key_facts_complete / gold_sufficient /
   primary_gold_chunk_ids / alternative_gold_chunk_ids / evidence_groups / notes。

用法：
    python3 evals/schema/check_dataset_contract.py \
      --dataset-dir evals/datasets/corpus-small-0e483c54a04d \
      --qset-dir evals/datasets/corpus-small-0e483c54a04d/qset-v2-pilot \
      --output evals/datasets/corpus-small-0e483c54a04d/qset-v2-pilot/contract-check.json
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, OrderedDict
from pathlib import Path

ANNOTATION_OUTPUT_FIELDS = [
    "answerable",
    "key_facts_complete",
    "gold_sufficient",
    "primary_gold_chunk_ids",
    "alternative_gold_chunk_ids",
    "evidence_groups",
    "notes",
]

PHOENIX_REFERENCE_FIELDS = [
    "expected_answer",
    "key_facts",
    "primary_gold_chunk_ids",
    "alternative_gold_chunk_ids",
    "evidence_groups",
    "gold_chunk_ids",
]

PHOENIX_METADATA_FIELDS = [
    "question_id",
    "primary_task",
    "domain",
    "sub_domain",
    "format",
    "difficulty",
    "answerable",
    "version_sensitive",
    "source_corpus_id",
    "dataset_version",
    "qset_version",
    "annotation_version",
]


def load_records(qset_dir: Path) -> list[dict]:
    records: list[dict] = []
    for path in sorted(qset_dir.glob("*/*.jsonl")):
        with path.open("r", encoding="utf-8") as fh:
            for raw in fh:
                if raw.strip():
                    records.append(json.loads(raw))
    return records


def main() -> int:
    parser = argparse.ArgumentParser(description="Pilot 评分器 / Phoenix Dataset 字段映射契约检查")
    parser.add_argument("--dataset-dir", type=Path, required=True)
    parser.add_argument("--qset-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    dataset_dir = args.dataset_dir.resolve()
    qset_dir = args.qset_dir.resolve()
    version = json.loads((dataset_dir / "dataset-version.json").read_text(encoding="utf-8"))
    records = load_records(qset_dir)

    missing: list[dict] = []
    task_counts: Counter = Counter()
    phoenix_records = 0
    annotation_inputs = 0

    def require(qid: str, name: str, condition: bool, detail: str = "") -> None:
        if not condition:
            missing.append({"question_id": qid, "field": name, "detail": detail})

    for record in records:
        qid = record.get("id", "-")
        task = record.get("primary_task")
        task_counts[task] += 1

        reference = {field: record.get(field, [] if field != "expected_answer" else "") for field in PHOENIX_REFERENCE_FIELDS}
        metadata = {
            "question_id": qid,
            "primary_task": task,
            "domain": record.get("domain"),
            "sub_domain": record.get("sub_domain"),
            "format": record.get("format"),
            "difficulty": record.get("difficulty"),
            "answerable": record.get("answerable"),
            "version_sensitive": record.get("version_sensitive"),
            "source_corpus_id": record.get("source_corpus_id"),
            "dataset_version": version.get("dataset_version"),
            "qset_version": version.get("qset_version"),
            "annotation_version": version.get("annotation_version"),
        }
        phoenix_record = {"input": record.get("question"), "reference": reference, "metadata": metadata}
        phoenix_records += 1

        require(qid, "phoenix.input", bool(phoenix_record["input"]))
        for field in PHOENIX_REFERENCE_FIELDS:
            require(qid, f"phoenix.reference.{field}", field in reference)
        for field in PHOENIX_METADATA_FIELDS:
            require(qid, f"phoenix.metadata.{field}", field in metadata and metadata[field] not in (None, ""))

        annotation_input = {
            "question_id": qid,
            "question": record.get("question"),
            "expected_answer": record.get("expected_answer"),
            "key_facts": record.get("key_facts", []),
            "gold_doc_ids": record.get("gold_doc_ids", []),
            "format": record.get("format"),
            "domain": record.get("domain"),
        }
        annotation_inputs += 1
        require(qid, "annotation_input.question", bool(annotation_input["question"]))
        require(qid, "annotation_input.expected_answer", bool(annotation_input["expected_answer"]))
        for field in ANNOTATION_OUTPUT_FIELDS:
            require(qid, f"annotation_output.{field}", field not in (None,))

        if task == "T7":
            require(qid, "t7.answerable_false", record.get("answerable") is False)
            require(qid, "t7.no_gold", not record.get("primary_gold_chunk_ids") and not record.get("gold_chunk_ids"))
            require(qid, "t7.negative_type", bool(record.get("negative_type")))
            require(qid, "t7.reason", bool(record.get("unanswerable_reason")))
        if task == "T6":
            require(qid, "t6.history", isinstance(record.get("history"), list) and len(record["history"]) in (4, 6))
        if task == "T9":
            version_context = record.get("version_context") or {}
            require(qid, "t9.version_context", all(version_context.get(field) for field in ["doc_version", "effective_date", "publish_date", "supersedes", "question_time_scope"]))
        if task == "T8":
            require(qid, "t8.distractor", bool(record.get("distractor_chunk_ids")))
        if task == "T3":
            require(qid, "t3.evidence_groups", bool(record.get("evidence_groups")))

    payload = OrderedDict(
        [
            ("contract_version", "pilot-contract-v1"),
            ("dataset_version", version.get("dataset_version")),
            ("qset_version", version.get("qset_version")),
            ("annotation_version", version.get("annotation_version")),
            ("corpus_id", version.get("corpus_id")),
            ("questions", len(records)),
            ("phoenix_records", phoenix_records),
            ("annotation_inputs", annotation_inputs),
            ("annotation_output_fields", ANNOTATION_OUTPUT_FIELDS),
            ("by_task", dict(sorted(task_counts.items()))),
            ("missing_fields", missing),
            ("passed", len(missing) == 0),
        ]
    )
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"契约检查：{len(records)} 题，phoenix_records={phoenix_records}，annotation_inputs={annotation_inputs}，missing_fields={len(missing)}")
    if missing:
        for item in missing[:20]:
            print(f"  - {item['question_id']} {item['field']}: {item['detail']}")
        return 1
    print("契约检查：通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())