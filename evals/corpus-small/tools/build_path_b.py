#!/usr/bin/env python3
"""任务 5：把路径 B 的原始合成题组装成标准题集 JSONL。

职责：
1. 校验 source_quotes 是否为源文件中的逐字片段（归一化后子串）；
2. 按 gold_doc_ids 在真实 chunk 台账中定位 gold_chunk_ids；
3. 回填 format / answerable / chat_mode / created_by / reviewed_by 等字段；
4. 按题型拆成 synthesized-t1..t5.jsonl，并输出定位报告。

用法：
  python3 evals/corpus-small/tools/build_path_b.py
  python3 evals/corpus-small/tools/build_path_b.py --raw-dir <dir> --out-dir <dir>

原始文件为 path-b/raw/*.json，元素字段至少包含：
  id, category, domain, sub_domain, question, expected_answer, key_facts,
  gold_doc_ids, source_quotes, difficulty, version_sensitive, notes
"""

import argparse
import difflib
import glob
import json
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
CORPUS_DIR = os.path.join(ROOT, "evals", "corpus-small")
DATASET_DIR = os.path.join(
    ROOT, "evals", "datasets", "corpus-small-0e483c54a04d"
)
CORPUS_ID = "corpus-small-0e483c54a04d"
DEFAULT_RAW_DIR = os.path.join(DATASET_DIR, "path-b", "raw")
DEFAULT_OUT_DIR = os.path.join(DATASET_DIR, "path-b")

KEEP_RE = re.compile(r"[\u4e00-\u9fff0-9a-z]")


def norm(text):
    return "".join(KEEP_RE.findall(text.lower()))


def load_chunks(path):
    chunks = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                chunks.append(json.loads(line))
    return chunks


def load_manifest(path):
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    return {doc["id"]: doc for doc in data["docs"]}


def read_source(doc):
    path = os.path.join(CORPUS_DIR, doc["source"])
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def best_chunk(quote, doc_id, chunks_by_doc):
    qn = norm(quote)
    if not qn:
        return None, 0.0
    best = None
    best_score = 0.0
    for chunk in chunks_by_doc.get(doc_id, []):
        cn = norm(chunk["text"])
        if qn in cn:
            return chunk, 1.0
        matcher = difflib.SequenceMatcher(None, qn, cn, autojunk=False)
        match = matcher.find_longest_match(0, len(qn), 0, len(cn))
        score = match.size / len(qn)
        if score > best_score:
            best = chunk
            best_score = score
    return best, best_score


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--raw-dir", default=DEFAULT_RAW_DIR)
    parser.add_argument("--out-dir", default=DEFAULT_OUT_DIR)
    parser.add_argument("--chunks", default=os.path.join(DATASET_DIR, "chunks.jsonl"))
    parser.add_argument(
        "--manifest", default=os.path.join(CORPUS_DIR, "manifest.json")
    )
    args = parser.parse_args()

    chunks = load_chunks(args.chunks)
    manifest = load_manifest(args.manifest)
    chunks_by_doc = {}
    for chunk in chunks:
        chunks_by_doc.setdefault(chunk["corpus_doc_id"], []).append(chunk)

    raw_files = sorted(glob.glob(os.path.join(args.raw_dir, "*.json")))
    if not raw_files:
        raise SystemExit(f"No raw JSON files found in {args.raw_dir}")

    questions = []
    report = {"files": raw_files, "questions": [], "errors": [], "warnings": []}

    for raw_file in raw_files:
        with open(raw_file, encoding="utf-8") as handle:
            raw_questions = json.load(handle)

        for raw in raw_questions:
            item = dict(raw)
            errors = []
            warnings = []

            for doc_id in item["gold_doc_ids"]:
                if doc_id not in manifest:
                    errors.append(f"unknown gold_doc_id: {doc_id}")

            # 1) 逐字引文校验
            quotes_by_doc = {}
            for quote_item in item.pop("source_quotes", []):
                doc_id = quote_item["doc_id"]
                quote = quote_item["quote"]
                if doc_id not in manifest:
                    errors.append(f"quote references unknown doc: {doc_id}")
                    continue
                source = read_source(manifest[doc_id])
                if norm(quote) not in norm(source):
                    errors.append(f"quote not found verbatim in {doc_id}: {quote[:40]}")
                quotes_by_doc.setdefault(doc_id, []).append(quote)

            # 2) gold chunk 定位
            gold_chunks = []
            chunk_details = []
            for doc_id in item["gold_doc_ids"]:
                quotes = quotes_by_doc.get(doc_id, [])
                if not quotes:
                    errors.append(f"no source_quote for gold doc {doc_id}")
                    continue
                matched_for_doc = []
                for quote in quotes:
                    chunk, score = best_chunk(quote, doc_id, chunks_by_doc)
                    if chunk is None or score < 0.80:
                        errors.append(
                            f"cannot locate chunk for quote in {doc_id} "
                            f"(score={score:.2f}): {quote[:40]}"
                        )
                        continue
                    if score < 0.95:
                        warnings.append(
                            f"fuzzy chunk match in {doc_id} (score={score:.2f}): {quote[:40]}"
                        )
                    matched_for_doc.append(
                        {
                            "chunk_id": chunk["chunk_id"],
                            "doc_id": doc_id,
                            "score": round(score, 3),
                        }
                    )
                    if chunk["chunk_id"] not in gold_chunks:
                        gold_chunks.append(chunk["chunk_id"])
                if not matched_for_doc:
                    errors.append(f"no chunk matched for gold doc {doc_id}")
                chunk_details.extend(matched_for_doc)

            if len(gold_chunks) > 6:
                errors.append(f"too many gold chunks: {len(gold_chunks)}")
            if item["category"] == "T3" and len(set(item["gold_doc_ids"])) < 2:
                errors.append("T3 requires at least 2 gold docs")
            if item["category"] not in ("T3", "T5") and len(gold_chunks) > 4:
                warnings.append(f"non-T3/T5 has {len(gold_chunks)} gold chunks")

            primary_doc = manifest.get(item["gold_doc_ids"][0], {})
            item["gold_chunk_ids"] = gold_chunks
            item["answerable"] = True
            item["format"] = primary_doc.get("format", "")
            item["chat_mode"] = "query"
            item["must_cite"] = True
            item["source_corpus_id"] = CORPUS_ID
            item["created_by"] = "path-b-agent-synthesizer"
            item["reviewed_by"] = "path-b-auto-validator"

            ordered = {
                "id": item["id"],
                "category": item["category"],
                "domain": item["domain"],
                "sub_domain": item["sub_domain"],
                "question": item["question"],
                "expected_answer": item["expected_answer"],
                "key_facts": item["key_facts"],
                "gold_doc_ids": item["gold_doc_ids"],
                "gold_chunk_ids": item["gold_chunk_ids"],
                "answerable": item["answerable"],
                "format": item["format"],
                "chat_mode": item["chat_mode"],
                "difficulty": item["difficulty"],
                "version_sensitive": item["version_sensitive"],
                "must_cite": item["must_cite"],
                "notes": item.get("notes", ""),
                "source_corpus_id": item["source_corpus_id"],
                "created_by": item["created_by"],
                "reviewed_by": item["reviewed_by"],
            }
            questions.append(ordered)
            report["questions"].append(
                {
                    "id": item["id"],
                    "category": item["category"],
                    "gold_doc_ids": item["gold_doc_ids"],
                    "gold_chunk_ids": gold_chunks,
                    "chunk_details": chunk_details,
                    "errors": errors,
                    "warnings": warnings,
                }
            )
            for error in errors:
                report["errors"].append(f"{item['id']}: {error}")
            for warning in warnings:
                report["warnings"].append(f"{item['id']}: {warning}")

    # 按题型拆分输出
    by_category = {}
    for question in questions:
        by_category.setdefault(question["category"], []).append(question)

    os.makedirs(args.out_dir, exist_ok=True)
    for category, items in sorted(by_category.items()):
        path = os.path.join(args.out_dir, f"synthesized-{category.lower()}.jsonl")
        with open(path, "w", encoding="utf-8") as handle:
            for item in items:
                handle.write(json.dumps(item, ensure_ascii=False) + "\n")

    report_path = os.path.join(args.out_dir, "chunk-locator-report.json")
    with open(report_path, "w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
        handle.write("\n")

    print(
        f"questions={len(questions)} categories={sorted(by_category)} "
        f"errors={len(report['errors'])} warnings={len(report['warnings'])}"
    )
    for error in report["errors"]:
        print("ERROR", error)
    for warning in report["warnings"]:
        print("WARN", warning)
    return 1 if report["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())