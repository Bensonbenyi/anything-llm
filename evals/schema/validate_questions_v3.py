#!/usr/bin/env python3
"""V3-P1/P1.1：Schema v3-pilot 题集校验器（独立于 v2）。

覆盖：
- 结构/字段/引用完整性（P1）；
- 质量门 v1 确定性规则（P1.1）：quote 逐字、claim 映射、answer-support、
  版本敏感性、T7 全语料负样本留痕；
- T2 关键词重合、T3 深层跨证据、T5 非拼接、T6 历史依赖、T8 distractor 真实性、
  T9 版本对真实性等纯语义门在 V3-P5 扩展。

用法：
    python3 evals/schema/validate_questions_v3.py --self-test
    python3 evals/schema/validate_questions_v3.py \
      --knowledge-dir evals/corpus-full/knowledge \
      --t7-report evals/datasets/<corpus_id>/qset-v3-pilot/qc/t7-negative-check.json \
      evals/datasets/<corpus_id>/qset-v3-pilot/t*.jsonl

退出码：0 = 无 ERROR；1 = 存在 ERROR；2 = 参数或文件错误。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DATASETS_ROOT = BASE_DIR.parent / "datasets"
SAMPLES_DIR = BASE_DIR / "samples" / "v3"

SCHEMA_VERSION = "v3-pilot"
TASKS = [f"T{i}" for i in range(1, 10)]
DOMAINS = [f"D{i}" for i in range(1, 9)]
FORMATS = ["pdf", "docx", "xlsx", "md"]
CHAT_MODES = ["chat", "query"]
DIFFICULTIES = ["easy", "medium", "hard"]
NEGATIVE_TYPES = ["absolute", "near_miss", "temporal", "entity_absent", "out_of_scope"]
CHANNELS = ["script", "llm"]
CHANNEL_BY_TASK = {
    "T1": "script",
    "T2": "llm",
    "T3": "llm",
    "T4": "script",
    "T5": "llm",
    "T6": "llm",
    "T7": "llm",
    "T8": "llm",
    "T9": "llm",
}
VERSION_CONTEXT_FIELDS = ["doc_version", "effective_date", "publish_date", "supersedes", "question_time_scope"]
PROVENANCE_FIELDS = [
    "source_sha256",
    "doc_version",
    "annotation_version",
    "dataset_version",
    "chunk_config",
    "embedding_model",
    "reranker_model",
]

BASE_REQUIRED = [
    "id",
    "schema_version",
    "primary_task",
    "domain",
    "sub_domain",
    "question",
    "expected_answer",
    "key_facts",
    "gold_doc_ids",
    "answerable",
    "format",
    "chat_mode",
    "difficulty",
    "version_sensitive",
    "source_corpus_id",
    "claim_ids",
    "evidence_quotes",
    "generation_channel",
    "provenance",
    "created_by",
    "reviewed_by",
]
ALLOWED_FIELDS = set(BASE_REQUIRED) | {
    "secondary_tags",
    "primary_gold_chunk_ids",
    "alternative_gold_chunk_ids",
    "evidence_groups",
    "gold_chunk_ids",
    "distractor_chunk_ids",
    "history",
    "negative_type",
    "unanswerable_reason",
    "version_context",
    "must_cite",
    "notes",
    "generation_prompt",
}

CLAIM_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]*-c\d{2,4}$")
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}|\d{4}-\d{2}|not-stated)$")
DEFAULT_FIXTURE_KNOWLEDGE_DIR = SAMPLES_DIR / "fixture-knowledge"
DEFAULT_FIXTURE_T7_REPORT = SAMPLES_DIR / "t7-negative-check.json"


class Issue:
    def __init__(self, rule: str, where: str, message: str, severity: str = "ERROR"):
        self.rule = rule
        self.where = where
        self.message = message
        self.severity = severity

    def as_dict(self) -> dict:
        return {"rule": self.rule, "where": self.where, "message": self.message, "severity": self.severity}

    def __str__(self) -> str:
        return f"[{self.severity}] {self.rule} @ {self.where}: {self.message}"


class CorpusIndex:
    """chunk 台账索引：chunk_id -> {doc_id, text}；doc_id -> chunk_id 集合。"""

    def __init__(self, chunks_path: Path):
        self.path = chunks_path
        self.chunks: dict[str, dict] = {}
        self.docs: dict[str, set[str]] = defaultdict(set)
        with chunks_path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                record = json.loads(line)
                cid = record["chunk_id"]
                doc_id = record["corpus_doc_id"]
                self.chunks[cid] = {"doc_id": doc_id, "text": record.get("text", "")}
                self.docs[doc_id].add(cid)

    def has_doc(self, doc_id: str) -> bool:
        return doc_id in self.docs

    def has_chunk(self, chunk_id: str) -> bool:
        return chunk_id in self.chunks


def _is_nonempty_str(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_str_list(value: object, allow_empty: bool = True) -> bool:
    if not isinstance(value, list):
        return False
    if not allow_empty and not value:
        return False
    return all(isinstance(x, str) and bool(x.strip()) for x in value)


def _normalize_match(text: str) -> str:
    """用于 key fact 覆盖度与 claim/quote 对齐的宽松归一化。"""
    return re.sub(r"[\s，。；：、（）()\[\]【】「」“”\"'%,.\\-–—/×÷]+", "", text).lower()


def _char_bigrams(text: str) -> set[str]:
    normalized = _normalize_match(text)
    if len(normalized) <= 1:
        return {normalized} if normalized else set()
    return {normalized[i:i + 2] for i in range(len(normalized) - 1)}


def _numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:\.\d+)?", text))


def _strip_version_tokens(text: str) -> str:
    return re.sub(r"v\d+(?:\.\d+)?", "", text, flags=re.IGNORECASE)


def _derivable_number(value_text: str, numbers: set[str]) -> bool:
    """判断缺失数值能否由 evidence 中的两个数值通过差值/百分比推导。"""
    try:
        target = float(value_text)
    except ValueError:
        return False
    values = []
    for item in numbers:
        try:
            values.append(float(item))
        except ValueError:
            continue
    for a in values:
        for b in values:
            if a == b:
                continue
            candidates = [a - b, a + b]
            if b:
                candidates.extend([(a - b) / b * 100, (a - b) / a * 100, a / b, a / b * 100])
            for candidate in candidates:
                tolerance = max(0.02, abs(target) * 0.01)
                if abs(candidate - target) <= tolerance:
                    return True
    return False


def _key_fact_coverage(fact: str, quote_texts: list[str], threshold: float = 0.5) -> tuple[bool, float]:
    """key_fact 是否被 evidence quotes 联合覆盖：数字可追溯（允许派生）+ 字符 2-gram 覆盖率达标。"""
    corpus = " ".join(quote_texts)
    fact_no_version = _strip_version_tokens(fact)
    fact_numbers = _numbers(fact_no_version)
    quote_numbers = _numbers(_strip_version_tokens(corpus))
    missing_numbers = fact_numbers - quote_numbers
    derived_fact = bool(re.search(r"提高|降低|增加|减少|降幅|增幅|合计|平均|差额", fact))
    for number in missing_numbers:
        if not _derivable_number(number, quote_numbers):
            return False, 0.0
    if missing_numbers and derived_fact:
        return True, 1.0
    fact_grams = _char_bigrams(fact_no_version)
    if not fact_grams:
        return _normalize_match(fact_no_version) in _normalize_match(corpus), 1.0
    normalized_corpus = _normalize_match(corpus)
    covered = sum(1 for gram in fact_grams if gram in normalized_corpus)
    ratio = covered / len(fact_grams)
    return ratio >= threshold, round(ratio, 3)


class Validator:
    def __init__(
        self,
        datasets_root: Path,
        knowledge_dir: Path | None = None,
        t7_report_path: Path | None = None,
        answer_support_threshold: float = 0.5,
    ):
        self.datasets_root = datasets_root
        self.indexes: dict[str, CorpusIndex | None] = {}
        self.records: list[tuple[Path, int, dict]] = []
        self.answer_support_threshold = answer_support_threshold
        self.knowledge_cards: dict[str, dict] = {}
        self.claim_index: dict[str, dict] = {}
        self.t7_report: dict = {}
        self.t7_report_path = Path(t7_report_path) if t7_report_path else None
        self._load_knowledge(Path(knowledge_dir) if knowledge_dir else None)
        self._load_t7_report(self.t7_report_path)

    def _load_knowledge(self, knowledge_dir: Path | None) -> None:
        if not knowledge_dir or not knowledge_dir.exists():
            return
        for path in sorted(knowledge_dir.glob("*.json")):
            try:
                card = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            doc = card.get("doc") or {}
            doc_id = doc.get("doc_id") if isinstance(doc, dict) else None
            if not isinstance(doc_id, str):
                continue
            self.knowledge_cards[doc_id] = card
            for claim in card.get("claims") or []:
                if isinstance(claim, dict) and isinstance(claim.get("claim_id"), str):
                    self.claim_index[claim["claim_id"]] = claim

    def _load_t7_report(self, path: Path | None) -> None:
        if not path or not path.exists():
            return
        try:
            self.t7_report = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self.t7_report = {}

    def corpus_index(self, corpus_id: str) -> CorpusIndex | None:
        if corpus_id not in self.indexes:
            chunks_path = self.datasets_root / corpus_id / "chunks.jsonl"
            self.indexes[corpus_id] = CorpusIndex(chunks_path) if chunks_path.exists() else None
        return self.indexes[corpus_id]

    def validate_record(self, record: dict, index: CorpusIndex | None) -> list[Issue]:
        issues: list[Issue] = []
        if not isinstance(record, dict):
            return [Issue("not_object", "$", "记录必须是 JSON 对象")]

        for key in record:
            if key not in ALLOWED_FIELDS:
                issues.append(Issue("unknown_field", key, f"未知字段 {key}"))
        for key in BASE_REQUIRED:
            if key not in record:
                issues.append(Issue("missing_field", key, f"缺少必填字段 {key}"))
            elif isinstance(record[key], str) and not record[key].strip():
                issues.append(Issue("empty_field", key, f"字段 {key} 不能为空"))

        task = record.get("primary_task")
        if task is not None and task not in TASKS:
            issues.append(Issue("invalid_enum", "primary_task", f"非法题型 {task!r}"))
        domain = record.get("domain")
        if domain is not None and domain not in DOMAINS:
            issues.append(Issue("invalid_enum", "domain", f"非法领域 {domain!r}"))
        fmt = record.get("format")
        if fmt is not None and fmt not in FORMATS:
            issues.append(Issue("invalid_enum", "format", f"非法格式 {fmt!r}"))
        chat_mode = record.get("chat_mode")
        if chat_mode is not None and chat_mode not in CHAT_MODES:
            issues.append(Issue("invalid_enum", "chat_mode", f"非法 chat_mode {chat_mode!r}"))
        difficulty = record.get("difficulty")
        if difficulty is not None and difficulty not in DIFFICULTIES:
            issues.append(Issue("invalid_enum", "difficulty", f"非法难度 {difficulty!r}"))
        channel = record.get("generation_channel")
        if channel is not None and channel not in CHANNELS:
            issues.append(Issue("invalid_enum", "generation_channel", f"非法 generation_channel {channel!r}"))
        if isinstance(task, str) and isinstance(channel, str) and task in CHANNEL_BY_TASK:
            expected_channel = CHANNEL_BY_TASK[task]
            if channel != expected_channel:
                issues.append(Issue("generation_channel_mismatch", "generation_channel", f"{task} 必须使用 {expected_channel} 通道"))
        if isinstance(record.get("answerable"), bool) is False and "answerable" in record:
            issues.append(Issue("invalid_type", "answerable", "answerable 必须是布尔"))
        if isinstance(record.get("version_sensitive"), bool) is False and "version_sensitive" in record:
            issues.append(Issue("invalid_type", "version_sensitive", "version_sensitive 必须是布尔"))

        rec_id = record.get("id")
        if isinstance(rec_id, str):
            if not ID_RE.match(rec_id):
                issues.append(Issue("invalid_id", "id", "id 只能包含字母、数字、点、下划线和连字符"))
        if record.get("schema_version") not in (None, SCHEMA_VERSION):
            issues.append(Issue("schema_version_mismatch", "schema_version", f"必须为 {SCHEMA_VERSION}"))
        if isinstance(record.get("sub_domain"), str) and isinstance(domain, str):
            if not record["sub_domain"].startswith(f"{domain}."):
                issues.append(Issue("sub_domain_prefix", "sub_domain", "sub_domain 必须以 {domain}. 开头"))

        if "secondary_tags" in record and not _is_str_list(record["secondary_tags"]):
            issues.append(Issue("invalid_type", "secondary_tags", "secondary_tags 必须是字符串数组"))
        if "must_cite" in record and not isinstance(record["must_cite"], bool):
            issues.append(Issue("invalid_type", "must_cite", "must_cite 必须是布尔"))
        if "notes" in record and not isinstance(record["notes"], str):
            issues.append(Issue("invalid_type", "notes", "notes 必须是字符串"))
        if "generation_prompt" in record and not isinstance(record["generation_prompt"], str):
            issues.append(Issue("invalid_type", "generation_prompt", "generation_prompt 必须是字符串"))

        key_facts = record.get("key_facts")
        if key_facts is not None:
            if not _is_str_list(key_facts):
                issues.append(Issue("invalid_type", "key_facts", "key_facts 必须是字符串数组"))
            elif task != "T7" and not key_facts:
                issues.append(Issue("empty_key_facts", "key_facts", "非 T7 的 key_facts 不能为空"))

        gold_docs = record.get("gold_doc_ids")
        if gold_docs is not None and not _is_str_list(gold_docs):
            issues.append(Issue("invalid_type", "gold_doc_ids", "gold_doc_ids 必须是字符串数组"))
        primary_chunks = record.get("primary_gold_chunk_ids", [])
        if not _is_str_list(primary_chunks):
            issues.append(Issue("invalid_type", "primary_gold_chunk_ids", "primary_gold_chunk_ids 必须是字符串数组"))
        alt_chunks = record.get("alternative_gold_chunk_ids", [])
        if not _is_str_list(alt_chunks):
            issues.append(Issue("invalid_type", "alternative_gold_chunk_ids", "alternative_gold_chunk_ids 必须是字符串数组"))

        claims = record.get("claim_ids")
        if claims is not None:
            if not _is_str_list(claims):
                issues.append(Issue("invalid_type", "claim_ids", "claim_ids 必须是字符串数组"))
            else:
                if task == "T7" and claims:
                    issues.append(Issue("claim_ids_on_t7", "claim_ids", "T7 不允许 claim_ids"))
                if task != "T7" and not claims:
                    issues.append(Issue("missing_claim_ids", "claim_ids", "非 T7 必须至少 1 条 claim_id"))
                seen_claims: set[str] = set()
                for cid in claims:
                    if not CLAIM_ID_RE.match(cid):
                        issues.append(Issue("claim_id_format", "claim_ids", f"claim_id 格式非法：{cid}"))
                    if cid in seen_claims:
                        issues.append(Issue("duplicate_claim_id", "claim_ids", f"claim_id 重复：{cid}"))
                    seen_claims.add(cid)

        quotes = record.get("evidence_quotes")
        if quotes is not None:
            if not isinstance(quotes, list):
                issues.append(Issue("invalid_type", "evidence_quotes", "evidence_quotes 必须是数组"))
            else:
                if task == "T7" and quotes:
                    issues.append(Issue("evidence_quotes_on_t7", "evidence_quotes", "T7 不允许 evidence_quotes"))
                if task != "T7" and not quotes:
                    issues.append(Issue("missing_evidence_quotes", "evidence_quotes", "非 T7 必须至少 1 条 evidence_quote"))
                for i, item in enumerate(quotes):
                    where = f"evidence_quotes[{i}]"
                    if not isinstance(item, dict):
                        issues.append(Issue("evidence_quote_invalid", where, "evidence_quote 必须是对象"))
                        continue
                    for key in ("doc_id", "chunk_id", "quote"):
                        if not _is_nonempty_str(item.get(key)):
                            issues.append(Issue("evidence_quote_invalid", f"{where}.{key}", f"{key} 不能为空"))
                    quote_text = item.get("quote")
                    if isinstance(quote_text, str):
                        clean = re.sub(r"\s+", "", quote_text)
                        if not (6 <= len(clean) <= 1000):
                            issues.append(Issue("evidence_quote_invalid", f"{where}.quote", "quote 归一化后长度必须在 6–1000 字"))
                    if item.get("claim_id") is not None and isinstance(claims, list) and item["claim_id"] not in claims:
                        issues.append(Issue("evidence_quote_claim_not_in_claim_ids", f"{where}.claim_id", "quote.claim_id 不在 claim_ids 中"))
                    if index is not None and _is_nonempty_str(item.get("chunk_id")):
                        cid = item["chunk_id"]
                        if not index.has_chunk(cid):
                            issues.append(Issue("evidence_quote_unknown_chunk", f"{where}.chunk_id", f"chunk 不存在：{cid}"))
                        elif _is_nonempty_str(item.get("doc_id")):
                            actual_doc = index.chunks[cid]["doc_id"]
                            if actual_doc != item["doc_id"]:
                                issues.append(Issue("evidence_quote_doc_mismatch", f"{where}.doc_id", f"chunk 属于 {actual_doc}，不是 {item['doc_id']}"))

        # ---- Gold / Evidence Groups ----
        if index is not None and isinstance(gold_docs, list) and _is_str_list(gold_docs):
            for doc_id in gold_docs:
                if not index.has_doc(doc_id):
                    issues.append(Issue("unknown_gold_doc", "gold_doc_ids", f"gold 文档不存在：{doc_id}"))
        if index is not None and isinstance(primary_chunks, list) and _is_str_list(primary_chunks):
            for cid in primary_chunks:
                if not index.has_chunk(cid):
                    issues.append(Issue("unknown_gold_chunk", "primary_gold_chunk_ids", f"gold chunk 不存在：{cid}"))
                elif isinstance(gold_docs, list) and index.chunks[cid]["doc_id"] not in gold_docs:
                    issues.append(Issue("gold_doc_chunk_mismatch", "primary_gold_chunk_ids", f"chunk {cid} 不属于 gold_doc_ids"))

        if task != "T7":
            if isinstance(gold_docs, list) and not gold_docs:
                issues.append(Issue("missing_gold_doc", "gold_doc_ids", "非 T7 必须至少 1 个 gold 文档"))
            if isinstance(primary_chunks, list) and not primary_chunks:
                issues.append(Issue("missing_primary_gold", "primary_gold_chunk_ids", "非 T7 必须至少 1 个 primary gold chunk"))
        else:
            has_gold = any([
                isinstance(gold_docs, list) and gold_docs,
                isinstance(primary_chunks, list) and primary_chunks,
                isinstance(alt_chunks, list) and alt_chunks,
                isinstance(claims, list) and claims,
                isinstance(quotes, list) and quotes,
            ])
            if has_gold:
                issues.append(Issue("t7_gold_present", "gold_doc_ids", "T7 不得标注 gold / claim / evidence"))

        if isinstance(primary_chunks, list) and isinstance(alt_chunks, list):
            if len(set(primary_chunks) | set(alt_chunks)) > 6:
                issues.append(Issue("gold_chunk_too_many", "primary_gold_chunk_ids", "primary + alternative 超过 6 个"))
            gold_union = record.get("gold_chunk_ids")
            if gold_union is not None:
                if not _is_str_list(gold_union):
                    issues.append(Issue("invalid_type", "gold_chunk_ids", "gold_chunk_ids 必须是字符串数组"))
                elif set(gold_union) != set(primary_chunks) | set(alt_chunks):
                    issues.append(Issue("gold_union_mismatch", "gold_chunk_ids", "gold_chunk_ids 必须等于 primary ∪ alternative"))

        groups = record.get("evidence_groups", [])
        if groups is not None and not isinstance(groups, list):
            issues.append(Issue("invalid_type", "evidence_groups", "evidence_groups 必须是数组"))
        else:
            groups = groups or []
            if task == "T3" and not groups:
                issues.append(Issue("t3_missing_evidence_groups", "evidence_groups", "T3 必须至少 1 个证据组"))
            if task not in ("T3", "T5") and groups:
                issues.append(Issue("evidence_groups_on_non_t3_t5", "evidence_groups", "只有 T3/T5 允许填写证据组"))
            seen_groups: set[str] = set()
            gold_pool = set(primary_chunks) | set(alt_chunks)
            for i, group in enumerate(groups):
                where = f"evidence_groups[{i}]"
                if not isinstance(group, dict):
                    issues.append(Issue("evidence_group_invalid", where, "证据组必须是对象"))
                    continue
                gid = group.get("group_id")
                if not _is_nonempty_str(gid):
                    issues.append(Issue("evidence_group_invalid", f"{where}.group_id", "group_id 不能为空"))
                elif gid in seen_groups:
                    issues.append(Issue("evidence_group_duplicate_id", f"{where}.group_id", f"group_id 重复：{gid}"))
                else:
                    seen_groups.add(gid)
                if group.get("role") not in ("alternative", "complementary"):
                    issues.append(Issue("evidence_group_invalid", f"{where}.role", "role 必须是 alternative / complementary"))
                if not isinstance(group.get("required"), bool):
                    issues.append(Issue("evidence_group_invalid", f"{where}.required", "required 必须是布尔"))
                chunk_ids = group.get("chunk_ids")
                if not _is_str_list(chunk_ids, allow_empty=False):
                    issues.append(Issue("evidence_group_invalid", f"{where}.chunk_ids", "chunk_ids 必须是非空字符串数组"))
                    continue
                for cid in chunk_ids:
                    if index is not None and not index.has_chunk(cid):
                        issues.append(Issue("evidence_group_unknown_chunk", f"{where}.chunk_ids", f"chunk 不存在：{cid}"))
                    if cid not in gold_pool:
                        issues.append(Issue("evidence_group_not_closed", f"{where}.chunk_ids", f"chunk {cid} 不在 primary ∪ alternative 中"))

        # ---- Distractor ----
        distractor = record.get("distractor_chunk_ids", [])
        if distractor is not None and not isinstance(distractor, list):
            issues.append(Issue("invalid_type", "distractor_chunk_ids", "distractor_chunk_ids 必须是数组"))
        else:
            distractor = distractor or []
            if task == "T8" and not distractor:
                issues.append(Issue("t8_missing_distractor", "distractor_chunk_ids", "T8 必须至少 1 个干扰 chunk"))
            if task != "T8" and distractor:
                issues.append(Issue("distractor_on_non_t8", "distractor_chunk_ids", "只有 T8 允许填写干扰 chunk"))
            for cid in distractor:
                if not isinstance(cid, str) or not cid.strip():
                    issues.append(Issue("invalid_type", "distractor_chunk_ids", "distractor_chunk_ids 必须是字符串数组"))
                    continue
                if index is not None and not index.has_chunk(cid):
                    issues.append(Issue("unknown_distractor_chunk", "distractor_chunk_ids", f"distractor chunk 不存在：{cid}"))
                if cid in set(primary_chunks) | set(alt_chunks):
                    issues.append(Issue("distractor_overlap_gold", "distractor_chunk_ids", f"distractor 与 gold 重叠：{cid}"))

        # ---- T3 结构性多跳约束 ----
        if task == "T3":
            if isinstance(claims, list) and len(set(claims)) < 2:
                issues.append(Issue("t3_insufficient_evidence", "claim_ids", "T3 至少需要 2 条不同 claim"))
            if isinstance(quotes, list):
                valid_quote_chunks = {
                    item.get("chunk_id")
                    for item in quotes
                    if isinstance(item, dict) and isinstance(item.get("chunk_id"), str)
                }
                if len(valid_quote_chunks) < 2:
                    issues.append(Issue("t3_insufficient_evidence", "evidence_quotes", "T3 至少需要 2 条来自不同 chunk 的 evidence_quote"))
            if isinstance(primary_chunks, list) and len(set(primary_chunks)) < 2:
                issues.append(Issue("t3_insufficient_evidence", "primary_gold_chunk_ids", "T3 至少需要 2 个 primary gold chunk"))

        # ---- 条件字段 ----
        self._validate_quality(record, task, index, issues)
        self._validate_conditions(record, task, issues)
        self._validate_provenance(record, task, issues)
        return issues

    def _validate_quality(self, record: dict, task: object, index: CorpusIndex | None, issues: list[Issue]) -> None:
        """质量门：quote 逐字、claim 映射、answer-support、版本敏感性、T7 负样本留痕。"""
        if not isinstance(record, dict):
            return
        gold_docs = record.get("gold_doc_ids") if isinstance(record.get("gold_doc_ids"), list) else []
        primary_chunks = record.get("primary_gold_chunk_ids") if isinstance(record.get("primary_gold_chunk_ids"), list) else []
        alt_chunks = record.get("alternative_gold_chunk_ids") if isinstance(record.get("alternative_gold_chunk_ids"), list) else []
        gold_pool = set(primary_chunks) | set(alt_chunks)
        claims = record.get("claim_ids") if isinstance(record.get("claim_ids"), list) else []
        quotes = record.get("evidence_quotes") if isinstance(record.get("evidence_quotes"), list) else []
        quote_texts = [
            item.get("quote")
            for item in quotes
            if isinstance(item, dict) and isinstance(item.get("quote"), str)
        ]

        # 1) evidence quote 必须逐字出现在 chunk 原文中（空白归一化）
        if index is not None:
            for i, item in enumerate(quotes):
                if not isinstance(item, dict):
                    continue
                cid = item.get("chunk_id")
                text = item.get("quote")
                if isinstance(cid, str) and cid in index.chunks and isinstance(text, str):
                    chunk_text = re.sub(r"\s+", "", index.chunks[cid]["text"])
                    if re.sub(r"\s+", "", text) not in chunk_text:
                        issues.append(Issue(
                            "evidence_quote_not_verbatim",
                            f"evidence_quotes[{i}].quote",
                            "quote 未在对应 chunk 原文中找到（空白归一化后）",
                        ))

        # 2) claim 必须存在、属于 gold doc/chunk、claim quote 必须能在 chunk 中找到
        if task != "T7" and self.claim_index:
            for cid in claims:
                if not isinstance(cid, str):
                    continue
                claim = self.claim_index.get(cid)
                if claim is None:
                    issues.append(Issue("claim_missing", "claim_ids", f"知识卡中不存在 claim：{cid}"))
                    continue
                claim_doc = claim.get("doc_id")
                if isinstance(claim_doc, str) and claim_doc not in gold_docs:
                    issues.append(Issue("claim_doc_not_gold", "claim_ids", f"claim {cid} 所属文档 {claim_doc} 不在 gold_doc_ids"))
                claim_chunk = claim.get("chunk_id")
                if isinstance(claim_chunk, str) and claim_chunk not in gold_pool:
                    issues.append(Issue("claim_chunk_not_gold", "claim_ids", f"claim {cid} 的 chunk {claim_chunk} 不在 gold chunk 中"))
                if index is not None and isinstance(claim_chunk, str) and claim_chunk in index.chunks:
                    claim_quote = claim.get("quote")
                    if isinstance(claim_quote, str):
                        chunk_text = re.sub(r"\s+", "", index.chunks[claim_chunk]["text"])
                        if re.sub(r"\s+", "", claim_quote) not in chunk_text:
                            issues.append(Issue("claim_quote_not_in_chunk", "claim_ids", f"claim {cid} 的 quote 不在 chunk 原文中"))

            # evidence_quote 与 claim quote 必须互相覆盖（允许一条是另一条的子片段）
            for i, item in enumerate(quotes):
                if not isinstance(item, dict):
                    continue
                cid = item.get("claim_id")
                text = item.get("quote")
                if isinstance(cid, str) and cid in self.claim_index and isinstance(text, str):
                    claim_quote = self.claim_index[cid].get("quote")
                    if isinstance(claim_quote, str):
                        quote_norm = _normalize_match(text)
                        claim_norm = _normalize_match(claim_quote)
                        if quote_norm not in claim_norm and claim_norm not in quote_norm:
                            issues.append(Issue(
                                "evidence_quote_claim_mismatch",
                                f"evidence_quotes[{i}]",
                                f"evidence quote 与 claim {cid} 的 quote 不一致",
                            ))

        # 3) answer support：每个 key_fact 必须被 evidence quotes 联合覆盖
        if task != "T7":
            for fact in record.get("key_facts") or []:
                if not isinstance(fact, str):
                    continue
                if re.search(r"当前版本|当前在售|当前有效", fact) and record.get("version_sensitive") is True:
                    continue
                ok, ratio = _key_fact_coverage(fact, quote_texts, self.answer_support_threshold)
                if not ok:
                    issues.append(Issue(
                        "answer_support_missing",
                        "key_facts",
                        f"关键事实未被 evidence_quotes 覆盖（覆盖率 {ratio}）：{fact}",
                    ))

        # 4) 版本敏感性一致性
        if task != "T7":
            tags = record.get("secondary_tags") or []
            version_sensitive = record.get("version_sensitive")
            version_tokens = set(m.lower() for m in re.findall(r"v\d+(?:\.\d+)?", str(record.get("question", ""))))
            if isinstance(tags, list) and "versioned" in tags and version_sensitive is not True:
                issues.append(Issue("version_sensitive_mismatch", "version_sensitive", "secondary_tags 含 versioned 时必须 version_sensitive=true"))
            elif len(version_tokens) >= 2 and version_sensitive is not True:
                issues.append(Issue("version_sensitive_mismatch", "version_sensitive", "题干比较多个版本时必须 version_sensitive=true"))

        # 5) T7 全语料负样本留痕
        if task == "T7":
            if not self.t7_report:
                issues.append(Issue("t7_negative_scope_missing", "t7_report", "T7 缺少全语料检索报告（--t7-report）"))
            else:
                checks = self.t7_report.get("checks") or []
                entry = next((c for c in checks if isinstance(c, dict) and c.get("id") == record.get("id")), None)
                if entry is None:
                    issues.append(Issue("t7_negative_scope_missing", "t7_report", f"T7 检索报告缺少 {record.get('id')}"))
                else:
                    if self.t7_report.get("corpus_id") != record.get("source_corpus_id"):
                        issues.append(Issue("t7_negative_scope_incomplete", "t7_report", "检索报告 corpus_id 与题目不一致"))
                    if not entry.get("query_terms"):
                        issues.append(Issue("t7_negative_scope_incomplete", "t7_report", "检索报告缺少 query_terms"))
                    if entry.get("scope") != "all_chunks":
                        issues.append(Issue("t7_negative_scope_incomplete", "t7_report", "检索范围必须为 all_chunks"))
                    if entry.get("hits") != 0:
                        issues.append(Issue("t7_negative_scope_hit", "t7_report", f"T7 检索命中 {entry.get('hits')} 条，不能标记为无答案"))
                    total_chunks = self.t7_report.get("total_chunks")
                    if not isinstance(total_chunks, int) or total_chunks <= 0:
                        issues.append(Issue("t7_negative_scope_incomplete", "t7_report", "检索报告缺少有效的 total_chunks"))


    def _validate_conditions(self, record: dict, task: object, issues: list[Issue]) -> None:
        answerable = record.get("answerable")
        if task == "T7":
            if answerable is not False:
                issues.append(Issue("t7_answerable", "answerable", "T7 的 answerable 必须为 false"))
            if record.get("negative_type") not in NEGATIVE_TYPES:
                issues.append(Issue("t7_missing_negative_type", "negative_type", "T7 必须填写合法 negative_type"))
            if not _is_nonempty_str(record.get("unanswerable_reason")):
                issues.append(Issue("t7_missing_reason", "unanswerable_reason", "T7 必须填写 unanswerable_reason"))
            if record.get("key_facts"):
                issues.append(Issue("t7_key_facts_present", "key_facts", "T7 的 key_facts 必须为空"))
        else:
            if answerable is not True:
                issues.append(Issue("non_t7_answerable", "answerable", "非 T7 的 answerable 必须为 true"))
            if record.get("negative_type") is not None:
                issues.append(Issue("negative_type_on_non_t7", "negative_type", "只有 T7 允许 negative_type"))
            if record.get("unanswerable_reason") is not None:
                issues.append(Issue("unanswerable_reason_on_non_t7", "unanswerable_reason", "只有 T7 允许 unanswerable_reason"))

        if task == "T6":
            history = record.get("history")
            if not isinstance(history, list) or not history:
                issues.append(Issue("t6_missing_history", "history", "T6 必须填写 history"))
            else:
                if len(history) not in (4, 5, 6) or len(history) % 2 != 0:
                    issues.append(Issue("t6_history_rounds", "history", "T6 history 必须是 2–3 轮（4–6 条消息）"))
                valid = True
                for i, msg in enumerate(history):
                    if not isinstance(msg, dict) or msg.get("role") not in ("user", "assistant") or not _is_nonempty_str(msg.get("content")):
                        valid = False
                        break
                    expected_role = "user" if i % 2 == 0 else "assistant"
                    if msg["role"] != expected_role:
                        valid = False
                        break
                if not valid:
                    issues.append(Issue("t6_invalid_history", "history", "history 必须 user 开始、user/assistant 交替、assistant 结尾"))
            if record.get("chat_mode") != "chat":
                issues.append(Issue("t6_chat_mode", "chat_mode", "T6 必须使用 chat 模式"))

        version_context = record.get("version_context")
        if task == "T9":
            if record.get("version_sensitive") is not True:
                issues.append(Issue("t9_not_version_sensitive", "version_sensitive", "T9 的 version_sensitive 必须为 true"))
            if not isinstance(version_context, dict):
                issues.append(Issue("t9_missing_version_context", "version_context", "T9 必须填写 version_context"))
            else:
                for key in VERSION_CONTEXT_FIELDS:
                    if not _is_nonempty_str(version_context.get(key)):
                        issues.append(Issue("t9_invalid_version_context", f"version_context.{key}", f"{key} 不能为空"))
                for key in ("effective_date", "publish_date"):
                    value = version_context.get(key)
                    if isinstance(value, str) and value and not DATE_RE.match(value):
                        issues.append(Issue("t9_invalid_version_context", f"version_context.{key}", f"{key} 日期格式非法"))
        elif version_context is not None:
            issues.append(Issue("version_context_on_non_t9", "version_context", "只有 T9 允许 version_context"))

    def _validate_provenance(self, record: dict, task: object, issues: list[Issue]) -> None:
        provenance = record.get("provenance")
        if not isinstance(provenance, dict):
            issues.append(Issue("provenance_missing", "provenance", "缺少 provenance 对象"))
            return
        for key in PROVENANCE_FIELDS:
            value = provenance.get(key)
            if not isinstance(value, str):
                issues.append(Issue("provenance_invalid", f"provenance.{key}", f"{key} 缺失或不是字符串"))
            elif key != "source_sha256" and not value.strip():
                issues.append(Issue("provenance_invalid", f"provenance.{key}", f"{key} 不能为空"))
        sha = provenance.get("source_sha256")
        if isinstance(sha, str):
            if task == "T7":
                if sha and not SHA_RE.match(sha):
                    issues.append(Issue("provenance_source_sha256_invalid", "provenance.source_sha256", "source_sha256 必须为空或 64 位十六进制"))
            elif not SHA_RE.match(sha):
                issues.append(Issue("provenance_source_sha256_invalid", "provenance.source_sha256", "source_sha256 必须是 64 位十六进制"))
        if provenance.get("dataset_version") not in (None, "pilot-v3.0"):
            issues.append(Issue("provenance_invalid", "provenance.dataset_version", "dataset_version 必须为 pilot-v3.0"))
        if provenance.get("annotation_version") not in (None, "ann-v3"):
            issues.append(Issue("provenance_invalid", "provenance.annotation_version", "annotation_version 必须为 ann-v3"))

    def validate_file(self, path: Path) -> tuple[list[Issue], int]:
        issues: list[Issue] = []
        count = 0
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError as exc:
            return [Issue("file_error", str(path), str(exc))], 0

        file_records: list[dict] = []
        for lineno, line in enumerate(lines, 1):
            if not line.strip():
                continue
            count += 1
            try:
                record = json.loads(line)
            except json.JSONDecodeError as exc:
                issues.append(Issue("invalid_json", f"{path}:{lineno}", str(exc)))
                continue
            file_records.append(record)
            corpus_id = record.get("source_corpus_id") if isinstance(record, dict) else None
            index = None
            if isinstance(corpus_id, str) and corpus_id.strip():
                index = self.corpus_index(corpus_id)
                if index is None:
                    issues.append(Issue("corpus_not_found", f"{path}:{lineno}", f"找不到 {corpus_id}/chunks.jsonl"))
            for issue in self.validate_record(record, index):
                issue.where = f"{path}:{lineno} {issue.where}"
                issues.append(issue)

        # id 唯一性（同一文件内 + 跨文件）
        ids_in_file = [r.get("id") for r in file_records if isinstance(r, dict) and isinstance(r.get("id"), str)]
        existing = {rid for _, _, rec in self.records for rid in [rec.get("id")] if isinstance(rid, str)}
        seen_in_file: set[str] = set()
        for rid in ids_in_file:
            if rid in seen_in_file:
                issues.append(Issue("duplicate_id", str(path), f"id 文件内重复：{rid}"))
            elif rid in existing:
                issues.append(Issue("duplicate_id", str(path), f"id 跨文件重复：{rid}"))
            seen_in_file.add(rid)
        for i, record in enumerate(file_records):
            self.records.append((path, i + 1, record))
        return issues, count


def print_report(all_issues: list[Issue], total: int, files: list[Path]) -> None:
    errors = [it for it in all_issues if it.severity == "ERROR"]
    print(f"检查 {len(files)} 个文件、{total} 条记录：{len(errors)} ERROR")
    for issue in errors:
        print(f"  {issue}")


def run_self_test(datasets_root: Path) -> int:
    valid_file = SAMPLES_DIR / "valid-all-types.jsonl"
    invalid_dir = SAMPLES_DIR / "invalid"
    expected_rules = {
        "missing-evidence-quotes.jsonl": {"missing_field"},
        "t7-with-gold.jsonl": {"t7_gold_present"},
        "t6-missing-history.jsonl": {"t6_missing_history"},
        "t9-missing-version-context.jsonl": {"t9_missing_version_context"},
        "generation-channel-mismatch.jsonl": {"generation_channel_mismatch"},
        "unknown-evidence-chunk.jsonl": {"evidence_quote_unknown_chunk"},
        "bad-claim-id.jsonl": {"claim_id_format"},
        "duplicate-id.jsonl": {"duplicate_id"},
        "t3-missing-evidence-groups.jsonl": {"t3_missing_evidence_groups"},
        "answer-support-missing.jsonl": {"answer_support_missing"},
        "claim-missing.jsonl": {"claim_missing"},
        "claim-quote-mismatch.jsonl": {"evidence_quote_claim_mismatch"},
        "version-sensitive-mismatch.jsonl": {"version_sensitive_mismatch"},
        "t7-negative-scope-missing.jsonl": {"t7_negative_scope_missing"},
        "evidence-quote-not-verbatim.jsonl": {"evidence_quote_not_verbatim"},
    }
    if not valid_file.exists() or not invalid_dir.exists():
        print(f"[FAIL] 样例目录缺失：{SAMPLES_DIR}")
        return 1
    if not DEFAULT_FIXTURE_KNOWLEDGE_DIR.exists() or not DEFAULT_FIXTURE_T7_REPORT.exists():
        print("[FAIL] fixture 知识卡或 T7 检索报告缺失")
        return 1

    validator = Validator(
        datasets_root,
        knowledge_dir=DEFAULT_FIXTURE_KNOWLEDGE_DIR,
        t7_report_path=DEFAULT_FIXTURE_T7_REPORT,
    )
    issues, total = validator.validate_file(valid_file)
    errors = [it for it in issues if it.severity == "ERROR"]
    if errors:
        print(f"[FAIL] 合法样例存在 {len(errors)} ERROR：")
        for it in errors:
            print(" ", it)
        return 1
    print(f"[OK] 合法样例 {total} 条全部通过（含 quality gate）")

    ok = True
    for filename, expected in expected_rules.items():
        path = invalid_dir / filename
        if not path.exists():
            print(f"[FAIL] 缺少反例：{filename}")
            ok = False
            continue
        v = Validator(
            datasets_root,
            knowledge_dir=DEFAULT_FIXTURE_KNOWLEDGE_DIR,
            t7_report_path=DEFAULT_FIXTURE_T7_REPORT,
        )
        inv_issues, _ = v.validate_file(path)
        rules = {it.rule for it in inv_issues}
        if not (expected & rules):
            print(f"[FAIL] {filename} 未命中预期规则 {sorted(expected)}，实际 {sorted(rules)}")
            ok = False
        else:
            print(f"[OK] {filename} 命中 {sorted(expected & rules)}")
    return 0 if ok else 1


def load_records(files: list[Path]) -> list[tuple[Path, int, dict]]:
    records = []
    for path in files:
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if line.strip():
                records.append((path, lineno, json.loads(line)))
    return records


def main() -> int:
    parser = argparse.ArgumentParser(description="Schema v3-pilot 题集结构校验")
    parser.add_argument("files", nargs="*", help="待校验 JSONL 文件")
    parser.add_argument("--datasets-root", default=str(DEFAULT_DATASETS_ROOT), help="数据集根目录")
    parser.add_argument("--knowledge-dir", default=None, help="知识卡目录（用于 claim 映射与 quote 校验）")
    parser.add_argument("--t7-report", default=None, help="T7 全语料检索报告 JSON")
    parser.add_argument("--answer-support-threshold", type=float, default=0.5, help="key_fact 字符 2-gram 覆盖率阈值")
    parser.add_argument("--self-test", action="store_true", help="运行 v3 样例自测")
    args = parser.parse_args()

    datasets_root = Path(args.datasets_root)
    if args.self_test:
        return run_self_test(datasets_root)
    if not args.files:
        parser.error("需要提供 JSONL 文件或 --self-test")

    files = [Path(f) for f in args.files]
    validator = Validator(
        datasets_root,
        knowledge_dir=Path(args.knowledge_dir) if args.knowledge_dir else None,
        t7_report_path=Path(args.t7_report) if args.t7_report else None,
        answer_support_threshold=args.answer_support_threshold,
    )
    all_issues: list[Issue] = []
    total = 0
    for path in files:
        issues, count = validator.validate_file(path)
        all_issues.extend(issues)
        total += count
    print_report(all_issues, total, files)
    return 0 if not any(it.severity == "ERROR" for it in all_issues) else 1


if __name__ == "__main__":
    sys.exit(main())