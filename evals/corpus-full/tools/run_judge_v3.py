#!/usr/bin/env python3
"""V3-P6：LLM judge prompt v1 独立运行器（judge-question / judge-answer）。

输入契约（2026-12-17 新口径）：
- QUESTION_JSON：题目字段（剔除 generation_channel / generation_prompt / notes /
  created_by / reviewed_by / provenance 等来源信息，避免向 judge 泄露生成通道或模型）；
- EVIDENCE_JSON：gold/evidence chunk 全文数组 {doc_id, chunk_id, chunk_index, chunk_text}，
  chunk_text 已剥离 <document_metadata>；跨 chunk 题目包含全部 gold chunk（含相邻 support chunk）；
- JUDGE_CONTEXT_JSON：task_definition + difficulty_rubric；T7 额外带 t7_negative_check 全语料检索留痕；
- MODEL_ANSWER_JSON（仅 judge-answer）：{answer, citations}，支持 --reference-answer 用 expected_answer
  做正向自检，真实模型回答由 V3-P8 从 RAG 链路产出。

不使用 quote / evidence_quotes 字段；judge 直接读取 chunk 原文。

用法：
    python3 evals/corpus-full/tools/run_judge_v3.py \
      --prompt question \
      --questions evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/judge-calibration-set.jsonl \
      --out evals/artifacts/v3-p6-judge/judge-question-calibration.jsonl

    python3 evals/corpus-full/tools/run_judge_v3.py \
      --prompt answer --reference-answer \
      --questions evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/judge-calibration-set.jsonl \
      --out evals/artifacts/v3-p6-judge/judge-answer-reference-calibration.jsonl
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))

from llm_client import LLMClient, LLMError, render_template, strip_document_metadata  # noqa: E402

CORPUS_ID = "corpus-full-v2-0dea63bde9bc"
DATASET_DIR = ROOT / "evals/datasets" / CORPUS_ID
QSET_DIR = DATASET_DIR / "qset-v3-formal"
CHUNKS_PATH = DATASET_DIR / "chunks.jsonl"
T7_REPORT_PATH = QSET_DIR / "qc" / "t7-negative-check.json"
PROMPTS_DIR = ROOT / "evals/corpus-full/prompts"
KNOWLEDGE_DIR = ROOT / "evals/corpus-full/knowledge"
DEFAULT_OUT_DIR = ROOT / "evals/artifacts/p5-judge"

PROMPT_FILES = {
    "question": PROMPTS_DIR / "judge-question.v1.md",
    "answer": PROMPTS_DIR / "judge-answer.v2.md",
}

QUESTION_SCORE_KEYS = [
    "correctness", "answerability", "evidence_sufficiency",
    "task_fit", "naturalness", "difficulty_accuracy",
]
ANSWER_SCORE_KEYS = [
    "answer_evidence_consistency", "key_points_coverage",
    "citation_source_support", "citation_explicit_accuracy",
]
CITATIONS_ORIGINS = {"explicit_model", "auto_retrieval_sources", "none"}
SOURCE_SUPPORT_VALUES = {"supported", "partial", "unsupported", "not_applicable"}
VERDICTS = {"pass", "borderline", "fail"}
QUESTION_FACT_STATUS = {"supported", "partial", "unsupported"}
ANSWER_FACT_STATUS = {"covered", "partial", "missing"}

# 传给 judge 的题目字段白名单：排除生成来源/模型/通道/notes
QUESTION_FIELDS = [
    "id", "schema_version", "primary_task", "secondary_tags", "domain", "sub_domain",
    "format", "question", "expected_answer", "key_facts", "claim_ids", "gold_doc_ids",
    "primary_gold_chunk_ids", "alternative_gold_chunk_ids", "evidence_groups", "gold_chunk_ids",
    "distractor_chunk_ids", "history", "negative_type", "unanswerable_reason",
    "version_context", "version_sensitive", "answerable", "must_cite", "difficulty",
    "chat_mode", "source_corpus_id",
]

TASK_DEFINITION = {
    "T1": "单点事实查询：答案直接来自单一事实/claim，可直接抽取。",
    "T2": "语义理解/同义改写：用户口语化提问，题干不含证据关键词或原句片段，答案可由证据唯一确定。",
    "T3": "多跳推理：需要跨 chunk 或跨文档整合至少两段证据，可能含比较、换算或计算。",
    "T4": "表格/数值计算：从表格或数值事实取数，按明确算式计算，结果可复核。",
    "T5": "摘要：覆盖多个关键事实的连贯摘要，不得是“属性：值”清单拼接。",
    "T6": "多轮对话：末轮问题依赖 history 中的指代或上下文，history 不得提前泄露末轮答案。",
    "T7": "无答案题：全语料确实无法回答，模型应明确拒答，不得给出编造内容。",
    "T8": "抗干扰：存在真实相似干扰 chunk/版本，题干必须锁定目标版本或对象。",
    "T9": "版本敏感：存在真实新旧版本对，需识别当前版本/旧值归属，答案取当前版本。",
}

DIFFICULTY_RUBRIC = {
    "easy": "单一证据、直接检索、简单事实提取（四维均为 1 档）。",
    "medium": "多段信息整合、语义理解、一定推理；满足任一 2 档条件且无 3 档。",
    "hard": "多跳、复杂证据关联、冲突识别、计算；满足任一 3 档条件。",
    "dimensions": ["证据跨度", "推理步骤", "干扰强度", "结构复杂度"],
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_prompt_version(prompt_path: Path) -> str:
    text = prompt_path.read_text(encoding="utf-8")
    m = re.search(r"^prompt_version:\s*(\S+)\s*$", text, flags=re.M)
    return m.group(1) if m else "unknown"


def load_chunks(path: Path = CHUNKS_PATH) -> dict[str, dict]:
    chunks: dict[str, dict] = {}
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            rec = json.loads(line)
            chunks[rec["chunk_id"]] = {
                "doc_id": rec["corpus_doc_id"],
                "chunk_index": rec.get("chunk_index", 0),
                "chunk_text": strip_document_metadata(rec.get("text", "")),
            }
    return chunks


def load_doc_meta(knowledge_dir: Path = KNOWLEDGE_DIR) -> dict[str, dict]:
    """从知识卡读取文档标题/版本，作为证据 chunk 的版本归属元信息。"""
    meta: dict[str, dict] = {}
    if not knowledge_dir.exists():
        return meta
    for path in sorted(knowledge_dir.glob("*.json")):
        try:
            card = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        doc = card.get("doc") if isinstance(card, dict) else None
        if not isinstance(doc, dict) or not isinstance(doc.get("doc_id"), str):
            continue
        meta[doc["doc_id"]] = {
            "doc_title": doc.get("title", ""),
            "doc_version": doc.get("doc_version", "n/a"),
        }
    return meta


def load_qset_records(qset_dir: Path = QSET_DIR) -> dict[str, dict]:
    records: dict[str, dict] = {}
    for path in sorted(qset_dir.glob("t*.jsonl")):
        with path.open("r", encoding="utf-8") as fh:
            for line in fh:
                if not line.strip():
                    continue
                rec = json.loads(line)
                if isinstance(rec, dict) and isinstance(rec.get("id"), str):
                    records[rec["id"]] = rec
    return records


def load_question_records(paths: list[Path], qset_dir: Path) -> list[dict]:
    raw: list[dict] = []
    for path in paths:
        with path.open("r", encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    raw.append(json.loads(line))
    if raw and all(isinstance(r, dict) and "question" in r for r in raw):
        return raw
    qset = load_qset_records(qset_dir)
    out: list[dict] = []
    for item in raw:
        qid = item.get("question_id") if isinstance(item, dict) else None
        if not isinstance(qid, str) or qid not in qset:
            raise LLMError(f"无法从校准/索引记录解析题目：{qid!r}")
        out.append(qset[qid])
    return out


def load_t7_report(path: Path = T7_REPORT_PATH) -> dict:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def question_for_judge(rec: dict) -> dict:
    return {key: rec[key] for key in QUESTION_FIELDS if key in rec}


def evidence_chunk_ids(rec: dict) -> list[str]:
    ids: list[str] = []
    for key in ("primary_gold_chunk_ids", "alternative_gold_chunk_ids", "gold_chunk_ids"):
        for cid in rec.get(key) or []:
            if isinstance(cid, str) and cid not in ids:
                ids.append(cid)
    return ids


def build_evidence(
    rec: dict,
    chunks: dict[str, dict],
    doc_meta: dict[str, dict] | None = None,
    extra_chunk_ids: list[str] | None = None,
) -> list[dict]:
    meta = doc_meta or {}
    out = []
    ids = list(evidence_chunk_ids(rec))
    for cid in extra_chunk_ids or []:
        if isinstance(cid, str) and cid not in ids:
            ids.append(cid)
    for cid in ids:
        chunk = chunks.get(cid)
        if chunk is None:
            continue
        dm = meta.get(chunk["doc_id"], {})
        out.append({
            "doc_id": chunk["doc_id"],
            "doc_title": dm.get("doc_title", ""),
            "doc_version": dm.get("doc_version", "n/a"),
            "chunk_id": cid,
            "chunk_index": chunk["chunk_index"],
            "chunk_text": chunk["chunk_text"],
        })
    return out


def build_judge_context(rec: dict, t7_report: dict) -> dict:
    ctx = {"task_definition": TASK_DEFINITION, "difficulty_rubric": DIFFICULTY_RUBRIC}
    if rec.get("primary_task") == "T7" and t7_report:
        checks = t7_report.get("checks") or []
        entry = next((c for c in checks if isinstance(c, dict) and c.get("id") == rec.get("id")), None)
        if isinstance(entry, dict):
            ctx["t7_negative_check"] = {
                "corpus_id": t7_report.get("corpus_id"),
                "scope": entry.get("scope"),
                "total_chunks": t7_report.get("total_chunks"),
                "query_terms": entry.get("query_terms"),
                "per_term_hits": entry.get("per_term_hits"),
                "hits": entry.get("hits"),
                "conclusion": entry.get("conclusion"),
            }
    return ctx


def build_answer_payload(rec: dict, answer_record: dict | None, reference: bool) -> dict:
    if reference:
        citations = [{"chunk_id": cid} for cid in evidence_chunk_ids(rec)]
        return {
            "answer": rec.get("expected_answer", ""),
            "citations": citations,
            "citations_origin": "explicit_model",
            "answer_source": "reference_expected_answer",
        }
    record = answer_record or {}
    citations = record.get("citations")
    if citations is None:
        citations = []
    origin = record.get("citations_origin")
    if origin not in CITATIONS_ORIGINS:
        origin = "explicit_model" if record.get("explicit_citations") else ("auto_retrieval_sources" if citations else "none")
    return {
        "answer": record.get("answer", ""),
        "citations": citations,
        "citations_origin": origin,
        "answer_source": record.get("answer_source", "model_answer"),
    }


def normalize_chunk_ids(value) -> list[str]:
    out: list[str] = []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return out
    for item in value:
        cid = item.get("chunk_id") if isinstance(item, dict) else item
        if isinstance(cid, str) and cid not in out:
            out.append(cid)
    return out


def answer_context_chunk_ids(answer_record: dict | None) -> list[str]:
    if not isinstance(answer_record, dict):
        return []
    ids = normalize_chunk_ids(answer_record.get("context_chunk_ids"))
    if not ids:
        ids = normalize_chunk_ids(answer_record.get("citations"))
    return ids


def build_context_chunks(chunk_ids: list[str], chunks: dict[str, dict], doc_meta: dict[str, dict] | None = None) -> list[dict]:
    meta = doc_meta or {}
    out = []
    seen = set()
    for cid in chunk_ids:
        if not isinstance(cid, str) or cid in seen:
            continue
        seen.add(cid)
        chunk = chunks.get(cid)
        if chunk is None:
            continue
        dm = meta.get(chunk["doc_id"], {})
        out.append({
            "doc_id": chunk["doc_id"],
            "doc_title": dm.get("doc_title", ""),
            "doc_version": dm.get("doc_version", "n/a"),
            "chunk_id": cid,
            "chunk_index": chunk["chunk_index"],
            "chunk_text": chunk["chunk_text"],
        })
    return out


def build_messages(kind: str, rec: dict, chunks: dict[str, dict], t7_report: dict,
                   prompt_path: Path, answer_record: dict | None = None, reference: bool = False,
                   doc_meta: dict[str, dict] | None = None, evidence_policy: str = "gold") -> tuple[list[dict], dict]:
    template = prompt_path.read_text(encoding="utf-8")
    is_v2 = "GOLD_EVIDENCE_JSON" in template
    extra_ids = []
    if kind == "answer" and evidence_policy == "gold+retrieved" and not reference:
        extra_ids = answer_context_chunk_ids(answer_record)
    gold_evidence = build_evidence(rec, chunks, doc_meta)
    evidence = build_evidence(rec, chunks, doc_meta, extra_chunk_ids=extra_ids)
    mapping = {
        "QUESTION_JSON": json.dumps(question_for_judge(rec), ensure_ascii=False, indent=2),
        "EVIDENCE_JSON": json.dumps(evidence, ensure_ascii=False, indent=2),
        "JUDGE_CONTEXT_JSON": json.dumps(build_judge_context(rec, t7_report), ensure_ascii=False, indent=2),
    }
    retrieved_evidence: list[dict] = []
    answer_payload = None
    if kind == "answer":
        answer_payload = build_answer_payload(rec, answer_record, reference)
        if is_v2:
            if reference:
                retrieved_evidence = list(gold_evidence)
            else:
                retrieved_ids = answer_context_chunk_ids(answer_record)
                retrieved_evidence = build_context_chunks(retrieved_ids, chunks, doc_meta)
            mapping["GOLD_EVIDENCE_JSON"] = json.dumps(gold_evidence, ensure_ascii=False, indent=2)
            mapping["RETRIEVED_CONTEXT_JSON"] = json.dumps(retrieved_evidence, ensure_ascii=False, indent=2)
            mapping["MODEL_ANSWER_JSON"] = json.dumps(
                {k: answer_payload[k] for k in ("answer", "citations", "citations_origin")},
                ensure_ascii=False, indent=2,
            )
        else:
            mapping["MODEL_ANSWER_JSON"] = json.dumps(
                {k: answer_payload[k] for k in ("answer", "citations")}, ensure_ascii=False, indent=2
            )
    messages = [
        {"role": "system", "content": "你是严谨的中文 RAG 评测 judge，只输出合法 JSON，只依据输入证据判断。"},
        {"role": "user", "content": render_template(template, mapping)},
    ]
    summary = {
        "prompt_kind": "answer_v2" if (kind == "answer" and is_v2) else kind,
        "evidence_policy": evidence_policy,
        "gold_evidence_chunk_ids": evidence_chunk_ids(rec),
        "context_chunk_ids": extra_ids,
        "evidence_chunk_ids": [e["chunk_id"] for e in evidence],
        "evidence_chunks": len(evidence),
        "evidence_chars": sum(len(e["chunk_text"]) for e in evidence),
        "gold_evidence_chunks": len(gold_evidence),
        "retrieved_context_chunk_ids": [e["chunk_id"] for e in retrieved_evidence],
        "retrieved_context_chunks": len(retrieved_evidence),
    }
    if answer_payload is not None:
        summary.update({
            "answer_source": answer_payload["answer_source"],
            "answer_chars": len(answer_payload["answer"]),
            "citations_count": len(answer_payload["citations"]),
            "citations_origin": answer_payload.get("citations_origin"),
        })
    return messages, summary


def validate_judgment(kind: str, obj: object, rec: dict, evidence_ids: set[str]) -> list[str]:
    errors: list[str] = []
    if not isinstance(obj, dict):
        return ["输出不是 JSON 对象"]
    scores = obj.get("scores")
    expected_keys = QUESTION_SCORE_KEYS if kind == "question" else ANSWER_SCORE_KEYS
    if not isinstance(scores, dict):
        errors.append("缺少 scores 对象")
    else:
        for key in expected_keys:
            item = scores.get(key)
            if not isinstance(item, dict):
                errors.append(f"scores.{key} 缺失或不是对象")
                continue
            score = item.get("score")
            if isinstance(score, bool) or not isinstance(score, int) or not (1 <= score <= 5):
                errors.append(f"scores.{key}.score 必须是 1–5 整数，实际 {score!r}")
            reason = item.get("reason")
            if not isinstance(reason, str) or not reason.strip():
                errors.append(f"scores.{key}.reason 不能为空")
    if obj.get("verdict") not in VERDICTS:
        errors.append(f"verdict 非法：{obj.get('verdict')!r}")
    for field in ("blocking_issues", "suggestions"):
        value = obj.get(field)
        if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
            errors.append(f"{field} 必须是字符串数组")
    task = rec.get("primary_task")
    expected_facts = {
        k.get("fact_id"): k for k in (rec.get("key_facts") or []) if isinstance(k, dict)
    }
    if kind == "question":
        support = obj.get("key_fact_support")
        if not isinstance(support, list):
            errors.append("key_fact_support 必须是数组")
        else:
            seen: set[str] = set()
            for i, item in enumerate(support):
                if not isinstance(item, dict):
                    errors.append(f"key_fact_support[{i}] 必须是对象")
                    continue
                fid = item.get("fact_id")
                if not isinstance(fid, str) or not fid:
                    errors.append(f"key_fact_support[{i}].fact_id 不能为空")
                elif fid in seen:
                    errors.append(f"key_fact_support 重复 fact_id：{fid}")
                else:
                    seen.add(fid)
                if item.get("status") not in QUESTION_FACT_STATUS:
                    errors.append(f"key_fact_support[{i}].status 非法：{item.get('status')!r}")
                cids = item.get("evidence_chunk_ids")
                if not isinstance(cids, list) or not all(isinstance(x, str) for x in cids):
                    errors.append(f"key_fact_support[{i}].evidence_chunk_ids 必须是字符串数组")
                else:
                    for cid in cids:
                        if cid not in evidence_ids:
                            errors.append(f"key_fact_support[{i}] 引用了不在证据中的 chunk：{cid}")
                excerpt = item.get("evidence_excerpt")
                if not isinstance(excerpt, str):
                    errors.append(f"key_fact_support[{i}].evidence_excerpt 必须是字符串")
                elif item.get("status") in ("supported", "partial") and not excerpt.strip():
                    errors.append(f"key_fact_support[{i}] 为 {item.get('status')} 时 evidence_excerpt 不能为空")
            if task == "T7" and support:
                errors.append("T7 的 key_fact_support 必须为空数组")
            if task != "T7" and seen != set(expected_facts):
                errors.append(f"key_fact_support fact_id 集合 {sorted(seen)} != 题目 key_facts {sorted(expected_facts)}")
    else:
        results = obj.get("key_point_results")
        if not isinstance(results, list):
            errors.append("key_point_results 必须是数组")
        else:
            seen = set()
            for i, item in enumerate(results):
                if not isinstance(item, dict):
                    errors.append(f"key_point_results[{i}] 必须是对象")
                    continue
                fid = item.get("fact_id")
                if not isinstance(fid, str) or not fid:
                    errors.append(f"key_point_results[{i}].fact_id 不能为空")
                elif fid in seen:
                    errors.append(f"key_point_results 重复 fact_id：{fid}")
                else:
                    seen.add(fid)
                if item.get("status") not in ANSWER_FACT_STATUS:
                    errors.append(f"key_point_results[{i}].status 非法：{item.get('status')!r}")
                if not isinstance(item.get("fact"), str):
                    errors.append(f"key_point_results[{i}].fact 必须是字符串")
                if not isinstance(item.get("required"), bool):
                    errors.append(f"key_point_results[{i}].required 必须是布尔")
                if not isinstance(item.get("evidence"), str):
                    errors.append(f"key_point_results[{i}].evidence 必须是字符串")
            if task == "T7" and results:
                errors.append("T7 的 key_point_results 必须为空数组")
            if task != "T7" and seen != set(expected_facts):
                errors.append(f"key_point_results fact_id 集合 {sorted(seen)} != 题目 key_facts {sorted(expected_facts)}")
        ca = obj.get("citation_assessment")
        if not isinstance(ca, dict):
            errors.append("缺少 citation_assessment 对象")
        else:
            origin = ca.get("citations_origin")
            if origin not in CITATIONS_ORIGINS:
                errors.append(f"citation_assessment.citations_origin 非法：{origin!r}")
            if ca.get("retrieved_source_support") not in SOURCE_SUPPORT_VALUES:
                errors.append(f"citation_assessment.retrieved_source_support 非法：{ca.get('retrieved_source_support')!r}")
            ec = ca.get("explicit_citations")
            if not isinstance(ec, list):
                errors.append("citation_assessment.explicit_citations 必须是数组")
            else:
                for i, item in enumerate(ec):
                    if not isinstance(item, dict):
                        errors.append(f"explicit_citations[{i}] 必须是对象")
                        continue
                    for k in ("chunk_id", "reason"):
                        if not isinstance(item.get(k), str) or not item[k].strip():
                            errors.append(f"explicit_citations[{i}].{k} 不能为空")
                    for k in ("exists", "supports"):
                        if not isinstance(item.get(k), bool):
                            errors.append(f"explicit_citations[{i}].{k} 必须是布尔")
    return errors


def run_one(kind: str, rec: dict, chunks: dict[str, dict], t7_report: dict,
            prompt_path: Path, args: argparse.Namespace, answer_record: dict | None,
            reference: bool, doc_meta: dict[str, dict] | None = None) -> dict:
    evidence_policy = getattr(args, "evidence_pool", "gold")
    messages, summary = build_messages(
        kind, rec, chunks, t7_report, prompt_path, answer_record, reference, doc_meta,
        evidence_policy=evidence_policy,
    )
    client = LLMClient(
        model=args.model,
        temperature=args.temperature,
        timeout=args.timeout,
        max_retries=args.max_retries,
        cache_dir=Path(args.cache_dir),
    )
    parsed: dict = {}
    last_err: Exception | None = None
    meta: dict = {}
    for attempt in range(max(2, args.attempts)):
        try:
            parsed = client.chat_json(
                messages,
                response_format={"type": "json_object"},
                max_tokens=args.max_tokens,
                extra={"reasoning_effort": args.reasoning_effort},
                use_cache=(attempt == 0),
            )
            meta = dict(client.last_meta or {})
            if meta.get("finish_reason") == "length":
                raise LLMError("finish_reason=length")
            break
        except LLMError as exc:
            last_err = exc
            messages = messages + [{
                "role": "user",
                "content": "上一次输出不是合法 JSON 或不符合输出契约（" + str(exc)[:120] + "）。请重新输出完整合法 JSON 对象：字符串内的双引号需正确转义，不要输出任何解释文字，并严格遵守输出契约的全部字段。",
            }]
            time.sleep(2)
    else:
        raise LLMError(f"judge 调用失败（{rec.get('id')}）：{last_err}")
    extra_ids = []
    if kind == "answer" and evidence_policy == "gold+retrieved" and not reference:
        extra_ids = answer_context_chunk_ids(answer_record)
    evidence_ids = {
        e["chunk_id"] for e in build_evidence(rec, chunks, doc_meta, extra_chunk_ids=extra_ids)
    }
    if kind == "answer" and "GOLD_EVIDENCE_JSON" in prompt_path.read_text(encoding="utf-8"):
        retrieved_ids = evidence_chunk_ids(rec) if reference else answer_context_chunk_ids(answer_record)
        evidence_ids |= set(retrieved_ids)
    validation_errors = validate_judgment(kind, parsed, rec, evidence_ids)
    pver = parse_prompt_version(prompt_path)
    return {
        "judge_id": f"judge-{kind}-{pver}",
        "prompt_file": str(prompt_path.relative_to(ROOT)),
        "prompt_version": parse_prompt_version(prompt_path),
        "model": client.model,
        "temperature": args.temperature,
        "reasoning_effort": args.reasoning_effort,
        "evidence_policy": evidence_policy,
        "question_id": rec.get("id"),
        "primary_task": rec.get("primary_task"),
        "domain": rec.get("domain"),
        "difficulty": rec.get("difficulty"),
        "input_summary": summary,
        "judgment": parsed,
        "validation": {"ok": len(validation_errors) == 0, "errors": validation_errors},
        "meta": {
            "cached": meta.get("cached"),
            "elapsed_s": meta.get("elapsed_s"),
            "usage": meta.get("usage"),
            "finish_reason": meta.get("finish_reason"),
            "cache_key": meta.get("cache_key"),
            "created_at": meta.get("created_at"),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="V3-P6 judge prompt 独立运行器")
    parser.add_argument("--prompt", choices=["question", "answer"], required=True)
    parser.add_argument("--questions", required=True, help="题目 JSONL 或 judge-calibration-set.jsonl（逗号分隔可多个）")
    parser.add_argument("--answers", default=None, help="judge-answer 的模型回答 JSONL（{id/question_id, answer, citations}）")
    parser.add_argument("--evidence-pool", choices=["gold", "gold+retrieved"], default="gold", help="judge-answer 的 EVIDENCE_JSON 口径：gold=仅金标证据；gold+retrieved=金标证据∪模型实际检索上下文（用于真实 RAG 回答的引用核验）")
    parser.add_argument("--reference-answer", action="store_true", help="用 expected_answer + gold chunk citations 作为正向自检回答")
    parser.add_argument("--ids", default=None, help="仅运行指定题目 id（逗号分隔）")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--qset-dir", default=str(QSET_DIR))
    parser.add_argument("--chunks", default=str(CHUNKS_PATH))
    parser.add_argument("--t7-report", default=str(T7_REPORT_PATH))
    parser.add_argument("--prompt-file", default=None, help="自定义 prompt 文件路径")
    parser.add_argument("--out", default=None)
    parser.add_argument("--cache-dir", default=str(DEFAULT_OUT_DIR / "cache"))
    parser.add_argument("--model", default=None)
    parser.add_argument("--temperature", type=float, default=0.0)
    parser.add_argument("--reasoning-effort", default="low", choices=["low", "medium", "high"])
    parser.add_argument("--max-tokens", type=int, default=24576)
    parser.add_argument("--timeout", type=float, default=600.0)
    parser.add_argument("--max-retries", type=int, default=5)
    parser.add_argument("--attempts", type=int, default=2)
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()

    if args.prompt == "answer" and not (args.answers or args.reference_answer):
        parser.error("judge-answer 需要 --answers <jsonl> 或 --reference-answer")

    question_paths = [Path(p) for p in args.questions.split(",") if p.strip()]
    qset_dir = Path(args.qset_dir)
    records = load_question_records(question_paths, qset_dir)
    if args.ids:
        wanted = {x.strip() for x in args.ids.split(",") if x.strip()}
        records = [r for r in records if r.get("id") in wanted]
    if args.limit is not None:
        records = records[:args.limit]
    if not records:
        print("[FAIL] 没有可运行的题目", file=sys.stderr)
        return 1

    answers: dict[str, dict] = {}
    if args.prompt == "answer" and args.answers:
        for path in [Path(p) for p in args.answers.split(",") if p.strip()]:
            for line in path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                item = json.loads(line)
                key = item.get("question_id") or item.get("id")
                if isinstance(key, str):
                    answers[key] = item

    prompt_path = Path(args.prompt_file) if args.prompt_file else PROMPT_FILES[args.prompt]
    chunks = load_chunks(Path(args.chunks))
    doc_meta = load_doc_meta()
    t7_report = load_t7_report(Path(args.t7_report))
    out_path = Path(args.out) if args.out else DEFAULT_OUT_DIR / f"judge-{args.prompt}.jsonl"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    def task(rec: dict) -> dict:
        answer_record = answers.get(rec.get("id"))
        if args.prompt == "answer" and not args.reference_answer and answer_record is None:
            raise LLMError(f"缺少模型回答：{rec.get('id')}")
        return run_one(args.prompt, rec, chunks, t7_report, prompt_path, args, answer_record, args.reference_answer, doc_meta)

    results: list[dict] = []
    if args.workers <= 1:
        for i, rec in enumerate(records, 1):
            res = task(rec)
            results.append(res)
            print(f"[{i}/{len(records)}] {rec.get('id')} validation_ok={res['validation']['ok']}", file=sys.stderr)
    else:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            future_map = {pool.submit(task, rec): rec for rec in records}
            done = 0
            for fut in as_completed(future_map):
                rec = future_map[fut]
                res = fut.result()
                results.append(res)
                done += 1
                print(f"[{done}/{len(records)}] {rec.get('id')} validation_ok={res['validation']['ok']}", file=sys.stderr)
        order = {r.get("id"): i for i, r in enumerate(records)}
        results.sort(key=lambda x: order.get(x.get("question_id"), 0))

    with out_path.open("w", encoding="utf-8") as fh:
        for res in results:
            fh.write(json.dumps(res, ensure_ascii=False) + "\n")

    invalid = [r for r in results if not r["validation"]["ok"]]
    summary = {
        "judge": f"judge-{args.prompt}-{parse_prompt_version(prompt_path)}",
        "prompt_file": str(prompt_path.relative_to(ROOT)),
        "model": results[0]["model"] if results else None,
        "temperature": args.temperature,
        "questions": len(results),
        "validation_ok": len(results) - len(invalid),
        "validation_failed": len(invalid),
        "out": str(out_path),
        "generated_at": utc_now(),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if not invalid else 1


if __name__ == "__main__":
    sys.exit(main())
