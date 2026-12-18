#!/usr/bin/env python3
"""V3-P2 方案 C：按 chunk batch 抽取知识卡，规避单次 thinking 输出超限。

2026-12-17 口径：claim 不再产出 quote 字段；证据以 chunk 原文为准，跨 chunk 事实可带
support_chunk_ids（相邻 chunk）。

策略：
- 每篇文档按 2–3 个 chunk 拆成 batch，串行调用 GLM；
- 每个 batch 独立产出 knowledge-v1 片段，脚本合并 doc 级字段与 claims；
- batch 失败（JSON 畸形 / finish_reason=length）时自动二分拆小重试；
- 每批记录 token、时延、finish_reason、重试次数，写入 knowledge-extract-log.json；
- 知识卡写入前用 knowledge_schema 校验结构、chunk 归属与 quote 原文匹配。

用法：
    python3 evals/corpus-full/tools/extract_knowledge.py --doc d1-001 --dry-run
    python3 evals/corpus-full/tools/extract_knowledge.py --doc d1-001 --batch-size 2
    python3 evals/corpus-full/tools/extract_knowledge.py --all
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))

from knowledge_schema import (  # noqa: E402
    CLAIM_ALLOWED,
    CLAIM_TYPES,
    CONFIDENCE_LEVELS,
    validate_card,
)
from check_knowledge import check_value_support  # noqa: E402
from llm_client import LLMClient, LLMError, load_doc_payload, render_template  # noqa: E402

DEFAULT_PROMPT = ROOT / "evals/corpus-full/prompts/doc-knowledge-extract.v1.md"
DEFAULT_SELECTION = ROOT / "evals/corpus-full/planning/formal-v3-selection.json"
DEFAULT_OUTPUT_DIR = ROOT / "evals/corpus-full/knowledge"
DEFAULT_LOG = ROOT / "evals/corpus-full/knowledge-extract-log.json"
DEFAULT_CACHE_DIR = ROOT / "evals/artifacts/v3-p3-cache"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def chunk_sort_key(chunk: dict) -> tuple[int, str]:
    return (int(chunk.get("chunk_index") or 0), chunk.get("chunk_id", ""))


def batches_of(chunks: list[dict], batch_size: int) -> list[list[dict]]:
    if batch_size < 1:
        raise ValueError("batch_size 必须 >= 1")
    ordered = sorted(chunks, key=chunk_sort_key)
    return [ordered[i:i + batch_size] for i in range(0, len(ordered), batch_size)]


class KnowledgeExtractor:
    def __init__(
        self,
        *,
        prompt_path: Path = DEFAULT_PROMPT,
        batch_size: int = 2,
        max_tokens: int = 16384,
        max_retries: int = 2,
        cache_dir: Path = DEFAULT_CACHE_DIR,
        temperature: float = 1.0,
        reasoning_effort: str = "low",
    ):
        self.prompt_path = prompt_path
        self.prompt_template = prompt_path.read_text(encoding="utf-8")
        self.batch_size = batch_size
        self.max_tokens = max_tokens
        self.max_retries = max_retries
        self.client = LLMClient(
            temperature=temperature,
            cache_dir=cache_dir,
            max_retries=3,
            timeout=600.0,
        )
        self.temperature = temperature
        self.reasoning_effort = reasoning_effort
        self.calls: list[dict] = []
        self.failures: list[dict] = []

    def build_messages(self, doc_meta: dict, batch: list[dict], batch_index: int, total_batches: int) -> list[dict]:
        payload = {
            "DOC_METADATA_JSON": json.dumps(doc_meta, ensure_ascii=False, indent=2),
            "CHUNKS_JSON": json.dumps(batch, ensure_ascii=False, indent=2),
        }
        user_content = render_template(self.prompt_template, payload)
        user_content += (
            f"\n\n【批次信息】这是同一文档的第 {batch_index + 1}/{total_batches} 批 chunk。"
            "只针对本批 chunk 抽取 claims；doc 级字段可基于本批内容估计，最终由脚本合并。"
            "不要假设未提供 chunk 的内容。"
        )
        return [
            {"role": "system", "content": "你是一个严谨的中文 RAG 评测数据标注专家，只输出合法 JSON，不使用文档外的知识。"},
            {"role": "user", "content": user_content},
        ]

    def call_batch(self, doc_meta: dict, batch: list[dict], batch_index: int, total_batches: int) -> dict:
        messages = self.build_messages(doc_meta, batch, batch_index, total_batches)
        attempts = 0
        last_error = None
        while attempts <= self.max_retries:
            attempts += 1
            try:
                parsed = self.client.chat_json(
                    messages,
                    response_format={"type": "json_object"},
                    max_tokens=self.max_tokens,
                    extra={"reasoning_effort": self.reasoning_effort} if self.reasoning_effort else None,
                )
                meta = dict(self.client.last_meta or {})
                finish = meta.get("finish_reason")
                if finish == "length":
                    raise LLMError("finish_reason=length")
                self.calls.append({
                    "doc_id": doc_meta["doc_id"],
                    "batch_index": batch_index,
                    "chunk_ids": [c["chunk_id"] for c in batch],
                    "attempts": attempts,
                    "status": "ok",
                    "finish_reason": finish,
                    "usage": meta.get("usage"),
                    "elapsed_s": meta.get("elapsed_s"),
                    "cached": meta.get("cached"),
                })
                return parsed
            except LLMError as exc:
                last_error = str(exc)
                if attempts <= self.max_retries:
                    time.sleep(min(10, 2 ** attempts))
        failure = {
            "doc_id": doc_meta["doc_id"],
            "batch_index": batch_index,
            "chunk_ids": [c["chunk_id"] for c in batch],
            "attempts": attempts,
            "status": "failed",
            "error": last_error,
        }
        self.calls.append(failure)
        self.failures.append(failure)
        raise LLMError(f"batch {batch_index + 1} 失败：{last_error}")

    def extract_batch_recursive(
        self, doc_meta: dict, batch: list[dict], batch_index: int, total_batches: int
    ) -> list[dict]:
        try:
            return [self.call_batch(doc_meta, batch, batch_index, total_batches)]
        except LLMError:
            if len(batch) <= 1:
                return []
            mid = len(batch) // 2
            left = self.extract_batch_recursive(doc_meta, batch[:mid], batch_index, total_batches)
            right = self.extract_batch_recursive(doc_meta, batch[mid:], batch_index, total_batches)
            return left + right

    def merge_cards(self, doc_meta: dict, chunks: list[dict], parts: list[dict]) -> dict:
        doc_sections: list[dict] = []
        topics: list[str] = []
        entities: OrderedDict[str, dict] = OrderedDict()
        summaries: list[str] = []
        temporal: dict | None = None
        raw_claims: list[dict] = []

        for part in parts:
            if not isinstance(part, dict):
                continue
            doc = part.get("doc") or {}
            if isinstance(doc.get("summary"), str) and len(doc["summary"].strip()) >= 20:
                summaries.append(doc["summary"].strip())
            for topic in doc.get("topics") or []:
                if isinstance(topic, str) and topic.strip() and topic not in topics:
                    topics.append(topic)
            for ent in doc.get("entities") or []:
                if isinstance(ent, dict) and isinstance(ent.get("name"), str) and ent["name"].strip():
                    entities.setdefault(ent["name"], ent)
            if temporal is None and isinstance(doc.get("temporal"), dict):
                temporal = doc["temporal"]
            for sec in doc.get("sections") or []:
                if isinstance(sec, dict) and isinstance(sec.get("heading"), str):
                    doc_sections.append(sec)
            for claim in part.get("claims") or []:
                if isinstance(claim, dict):
                    raw_claims.append(claim)

        chunk_ids = {c["chunk_id"] for c in chunks}
        chunk_order = {c["chunk_id"]: chunk_sort_key(c) for c in chunks}
        chunk_text = {c["chunk_id"]: c["text"] for c in chunks}

        default_temporal = {
            "publish_date": "not-stated",
            "effective_date": "not-stated",
            "supersedes": "not-stated",
            "time_scope": doc_meta.get("doc_version") or "not-stated",
        }
        merged_temporal = default_temporal if not temporal else {**default_temporal, **temporal}

        clean_claims: list[dict] = []
        seen = set()
        for claim in raw_claims:
            chunk_id = claim.get("chunk_id")
            if not isinstance(chunk_id, str) or chunk_id not in chunk_ids:
                continue
            if not isinstance(claim.get("predicate"), str) or not claim["predicate"].strip():
                continue
            if not isinstance(claim.get("subject"), str) or not claim["subject"].strip():
                continue
            if not isinstance(claim.get("object"), str) or not claim["object"].strip():
                continue
            support_ids = claim.get("support_chunk_ids")
            if isinstance(support_ids, list):
                support_ids = [sid for sid in support_ids if isinstance(sid, str) and sid in chunk_ids and sid != chunk_id]
                if len(set(support_ids)) != len(support_ids):
                    support_ids = list(dict.fromkeys(support_ids))
            else:
                support_ids = None
            evidence_texts = [chunk_text.get(chunk_id, "")]
            if support_ids:
                evidence_texts.extend(chunk_text.get(sid, "") for sid in support_ids)
            if any(it.get("severity") == "ERROR" for it in check_value_support(claim, evidence_texts)):
                continue
            section = claim.get("section")
            claim["section"] = section.strip() if isinstance(section, str) and section.strip() else "n/a"
            if claim.get("claim_type") not in CLAIM_TYPES:
                claim["claim_type"] = "other"
            if claim.get("confidence") not in CONFIDENCE_LEVELS:
                claim["confidence"] = "medium"
            if "notes" in claim and not isinstance(claim["notes"], str):
                claim["notes"] = str(claim["notes"])
            normalized = claim.get("normalized")
            if normalized is not None:
                if isinstance(normalized, dict):
                    for nkey in ("value", "unit"):
                        if nkey in normalized:
                            nval = normalized[nkey]
                            if nval is None:
                                normalized.pop(nkey, None)
                            elif not isinstance(nval, str):
                                normalized[nkey] = str(nval)
                else:
                    claim.pop("normalized", None)
            claim.pop("quote", None)
            if support_ids:
                claim["support_chunk_ids"] = support_ids
            else:
                claim.pop("support_chunk_ids", None)
            claim = {k: v for k, v in claim.items() if k in CLAIM_ALLOWED}
            signature = (
                chunk_id,
                claim.get("predicate", "").strip(),
                claim.get("object", "").strip(),
            )
            if signature in seen:
                continue
            seen.add(signature)
            clean_claims.append(claim)

        clean_claims.sort(key=lambda c: (chunk_order.get(c.get("chunk_id", ""), (9999, "")), c.get("claim_id", "")))
        for index, claim in enumerate(clean_claims, start=1):
            claim["claim_id"] = f"{doc_meta['doc_id']}-c{index:03d}"
            claim["doc_id"] = doc_meta["doc_id"]

        section_map: OrderedDict[str, list[str]] = OrderedDict()
        for sec in doc_sections:
            heading = sec.get("heading")
            if not isinstance(heading, str) or not heading.strip():
                continue
            valid = [cid for cid in sec.get("chunk_ids") or [] if cid in chunk_ids]
            if valid:
                section_map.setdefault(heading.strip(), [])
                for cid in valid:
                    if cid not in section_map[heading.strip()]:
                        section_map[heading.strip()].append(cid)
        if not section_map:
            section_map["全文"] = [c["chunk_id"] for c in sorted(chunks, key=chunk_sort_key)]

        summary = max(summaries, key=len) if summaries else f"{doc_meta['title']}（{doc_meta.get('doc_version', 'n/a')}）文档知识卡，共 {len(chunks)} 个 chunk。"
        return {
            "schema_version": "knowledge-v1",
            "doc": {
                "doc_id": doc_meta["doc_id"],
                "title": doc_meta["title"],
                "domain": doc_meta["domain"],
                "sub_domain": doc_meta["sub_domain"],
                "format": doc_meta["format"],
                "doc_version": doc_meta.get("doc_version") or "n/a",
                "summary": summary,
                "topics": topics or [doc_meta["title"]],
                "entities": list(entities.values()) or [{"name": doc_meta["title"], "type": "publication", "aliases": []}],
                "temporal": {
                    "publish_date": merged_temporal.get("publish_date", "not-stated"),
                    "effective_date": merged_temporal.get("effective_date", "not-stated"),
                    "supersedes": merged_temporal.get("supersedes", "not-stated"),
                    "time_scope": merged_temporal.get("time_scope", "not-stated"),
                },
                "sections": [{"heading": heading, "chunk_ids": ids} for heading, ids in section_map.items()],
            },
            "claims": clean_claims,
        }

    def extract_doc(self, doc_id: str) -> tuple[dict | None, list[dict]]:
        doc_meta, chunks = load_doc_payload(doc_id)
        batches = batches_of(chunks, self.batch_size)
        parts: list[dict] = []
        errors: list[dict] = []
        for index, batch in enumerate(batches):
            try:
                parts.extend(self.extract_batch_recursive(doc_meta, batch, index, len(batches)))
            except LLMError as exc:
                errors.append({"batch_index": index, "error": str(exc)})
        errors.extend([f for f in self.failures if f.get("doc_id") == doc_id])
        if not parts:
            errors.append({"error": "所有 batch 均失败，未产出知识卡"})

        card = self.merge_cards(doc_meta, chunks, parts)
        chunk_index = {doc_id: {c["chunk_id"] for c in chunks}}
        issues = validate_card(card, chunk_index)
        for item in issues:
            if item.get("severity") == "ERROR":
                errors.append(item)
        if not card.get("claims"):
            errors.append({"error": "合并后没有可用 claim"})
        return (None if errors else card), errors


def load_selection_docs(selection_path: Path) -> list[str]:
    selection_path = Path(selection_path)
    data = json.loads(selection_path.read_text(encoding="utf-8"))
    return [item["doc_id"] for item in data.get("documents", [])]


def run(args: argparse.Namespace) -> int:
    docs = args.doc or []
    if args.all:
        docs = load_selection_docs(args.selection)
    if not docs:
        print("[FAIL] 请提供 --doc 或 --all", file=sys.stderr)
        return 2

    output_dir = Path(args.output_dir)
    log_path = Path(args.log)
    if args.dry_run:
        for doc_id in docs:
            _, chunks = load_doc_payload(doc_id)
            batches = batches_of(chunks, args.batch_size)
            print(f"{doc_id}: {len(chunks)} chunks -> {len(batches)} batches "
                  f"({[len(b) for b in batches]})")
        return 0

    extractor = KnowledgeExtractor(
        batch_size=args.batch_size,
        max_tokens=args.max_tokens,
        max_retries=args.max_retries,
        cache_dir=Path(args.cache_dir),
        temperature=args.temperature,
        reasoning_effort=args.reasoning_effort,
    )
    started = time.time()
    results = []
    output_dir.mkdir(parents=True, exist_ok=True)
    for doc_id in docs:
        print(f"[extract] {doc_id} ...", file=sys.stderr)
        card, errors = extractor.extract_doc(doc_id)
        status = "ok" if card is not None else "failed"
        if card is not None:
            path = output_dir / f"{doc_id}.json"
            path.write_text(json.dumps(card, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        results.append({"doc_id": doc_id, "status": status, "claims": len(card.get("claims", [])) if card else 0, "errors": errors})

    total_calls = len(extractor.calls)
    ok_calls = len([c for c in extractor.calls if c.get("status") == "ok"])
    total_tokens = sum(
        ((c.get("usage") or {}).get("total_tokens") or 0)
        for c in extractor.calls
    )
    log = {
        "started_at": datetime.fromtimestamp(started, timezone.utc).isoformat(),
        "finished_at": utc_now(),
        "model": extractor.client.model,
        "temperature": extractor.temperature,
        "reasoning_effort": extractor.reasoning_effort,
        "batch_size": args.batch_size,
        "max_tokens": args.max_tokens,
        "prompt": str(DEFAULT_PROMPT.relative_to(ROOT)),
        "calls": extractor.calls,
        "docs": results,
        "summary": {
            "docs_total": len(docs),
            "docs_ok": len([r for r in results if r["status"] == "ok"]),
            "calls_total": total_calls,
            "calls_ok": ok_calls,
            "retries": sum(max(0, c.get("attempts", 1) - 1) for c in extractor.calls),
            "total_tokens": total_tokens,
            "elapsed_s": round(time.time() - started, 3),
        },
    }
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text(json.dumps(log, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(log["summary"], ensure_ascii=False, indent=2))
    return 0 if all(r["status"] == "ok" for r in results) else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="按 chunk batch 抽取 knowledge-v1 知识卡（方案 C）")
    parser.add_argument("--doc", action="append", default=[], help="文档 ID，可重复")
    parser.add_argument("--all", action="store_true", help="按 formal-v3-selection.json 抽取全部 80 篇")
    parser.add_argument("--selection", default=str(DEFAULT_SELECTION), help="选样 JSON 路径")
    parser.add_argument("--batch-size", type=int, default=2, help="每批 chunk 数（默认 2）")
    parser.add_argument("--max-tokens", type=int, default=16384, help="单批最大输出 token")
    parser.add_argument("--max-retries", type=int, default=2, help="单批重试次数")
    parser.add_argument("--temperature", type=float, default=1.0)
    parser.add_argument("--reasoning-effort", default="low", help="GLM 思考强度（low/high/max；该模型始终思考，low 实测足够且更快）")
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR))
    parser.add_argument("--log", default=str(DEFAULT_LOG))
    parser.add_argument("--cache-dir", default=str(DEFAULT_CACHE_DIR))
    parser.add_argument("--dry-run", action="store_true", help="只打印 batch 计划，不调用 API")
    args = parser.parse_args()
    return run(args)


if __name__ == "__main__":
    sys.exit(main())