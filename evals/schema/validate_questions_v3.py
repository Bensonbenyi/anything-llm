#!/usr/bin/env python3
"""Schema v3-formal 题集校验器（P1 正式化；chunk 级证据口径，含鲁棒性字段与 T1 范围歧义门）。

覆盖：
- 结构/字段/引用完整性（P1）；
- 质量门确定性规则（P1.1/新口径）：
  - 取消 quote / evidence_quotes；claim 以 chunk_id + 可选 support_chunk_ids 绑定原文；
  - 结构化 key_facts（fact_id/text/required/evidence_chunk_ids/derivation）；
  - key_fact 证据 chunk 支撑、key_fact 与 expected_answer 双向覆盖、expected_answer 数字可回溯；
  - 版本敏感性、T7 全语料负样本留痕；
- 语义门（V3-P5 起，P4 正式纳入）：T1 范围歧义、T2 关键词重合、T3 跨证据、T5 非拼接、
  T6 历史依赖/无泄题、T7 全语料无答案与 near_miss 复核、T8 真干扰、T9 版本对、答案泄漏、
  属性残句；支持 --qc-report / --duplication-report / --warnings-review / --strict 严格模式。

用法：
    python3 evals/schema/validate_questions_v3.py --self-test
    python3 evals/schema/validate_questions_v3.py \
      --knowledge-dir evals/corpus-full/knowledge \
      --t7-report evals/datasets/<corpus_id>/qset-v3-formal/qc/t7-negative-check.json \
      evals/datasets/<corpus_id>/qset-v3-formal/t*.jsonl

退出码：0 = 无 ERROR；1 = 存在 ERROR；2 = 参数或文件错误。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DATASETS_ROOT = BASE_DIR.parent / "datasets"
SAMPLES_DIR = BASE_DIR / "samples" / "v3"

SCHEMA_VERSION = "v3-formal"
DATASET_VERSION = "formal-v3.0"
ANNOTATION_VERSION = "ann-v3"
SUITES = ["formal", "robustness"]
ROBUSTNESS_SCENARIOS = [
    "missing_evidence",
    "false_premise",
    "conflicting_sources",
    "distractor_noise",
    "version_conflict",
    "partial_evidence",
]
EXPECTED_BEHAVIORS = [
    "refuse",
    "flag_false_premise",
    "flag_conflict",
    "answer_with_caveat",
    "answer_grounded",
    "answer_current_version",
]
ROBUSTNESS_SPECIFIC_FIELDS = [
    "scenario",
    "base_question_id",
    "variant_type",
    "expected_behavior",
    "perturbation",
    "false_premise",
    "conflict_sources",
]
NEAR_MISS_REVIEW_FIELDS = [
    "reviewed_by",
    "reviewed_at",
    "category_check",
    "missing_evidence",
    "conclusion",
]
NEAR_MISS_CONCLUSIONS = ["confirmed_unanswerable", "replaced", "revised"]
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
    "suite",
    "scenario",
    "base_question_id",
    "variant_type",
    "expected_behavior",
    "perturbation",
    "false_premise",
    "conflict_sources",
    "near_miss_review",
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
        self.record_id: str | None = None
        self.raw_where: str = where
        self.reviewed: bool | None = None
        self.conclusion: str | None = None

    def dedupe_key(self) -> str:
        return f"{self.rule}|{self.record_id or ''}|{self.raw_where}"

    def as_dict(self) -> dict:
        data = {
            "rule": self.rule,
            "where": self.where,
            "message": self.message,
            "severity": self.severity,
            "record_id": self.record_id,
        }
        if self.severity == "WARN":
            data["reviewed"] = bool(self.reviewed)
            data["conclusion"] = self.conclusion or ""
        return data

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
    return set(re.findall(r"\d+(?:\.\d+)?", str(text).replace(",", "")))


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
                candidates.extend([(a - b) / b * 100, a / b, a / b * 100])
            if a:
                candidates.append((a - b) / a * 100)
            for candidate in candidates:
                tolerance = max(0.06, abs(target) * 0.02)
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


def _key_fact_support(fact_text: str, chunk_texts: list[str], derivation: str | None, threshold: float = 0.5) -> tuple[bool, float, str]:
    """判断 key_fact 是否被 evidence chunks 原文支撑（数字可派生 + 文本覆盖/译文放行）。"""
    corpus = "\n".join(chunk_texts)
    fact_numbers = _numbers(_strip_version_tokens(fact_text))
    chunk_numbers = _numbers(_strip_version_tokens(corpus))
    # 表格/PDF 中数字常无分隔符粘连（如 3500,3600 -> 35003600），同时做数字串子串判断
    corpus_compact_digits = re.sub(r"[^0-9.]", "", _strip_version_tokens(corpus))
    missing_numbers = {
        n for n in fact_numbers
        if n not in chunk_numbers and n not in corpus_compact_digits
    }
    for number in missing_numbers:
        if not _derivable_number(number, chunk_numbers):
            return False, 0.0, f"数字 {number} 不在 evidence chunk 原文中且不可推导"
        if not derivation:
            return False, 0.0, f"数字 {number} 为推导值但缺少 derivation"
    stripped_fact = _strip_version_tokens(fact_text)
    fact_norm = _normalize_match(stripped_fact) or _normalize_match(fact_text)
    corpus_norm = _normalize_match(corpus)
    if not fact_norm:
        return False, 0.0, "key_fact 文本为空"
    if derivation:
        return True, 1.0, ""
    fact_grams = _char_bigrams(stripped_fact) or _char_bigrams(fact_text)
    if not fact_grams:
        return fact_norm in corpus_norm, 1.0, ""
    covered = sum(1 for gram in fact_grams if gram in corpus_norm)
    ratio = covered / len(fact_grams)
    fact_cjk = bool(re.search(r"[\u4e00-\u9fff]", fact_text))
    corpus_cjk_count = len(re.findall(r"[\u4e00-\u9fff]", corpus))
    corpus_cjk_ratio = corpus_cjk_count / max(1, len(corpus_norm))
    if fact_cjk and corpus_cjk_ratio < 0.2:
        return True, ratio, ""
    if ratio >= threshold:
        return True, ratio, ""
    return False, ratio, f"key_fact 文本与 evidence chunk 重合度 {ratio:.2f} 低于阈值 {threshold}"


def _key_fact_expected_answer_ok(fact_text: str, expected_answer: str, threshold: float = 0.5) -> tuple[bool, float]:
    return _key_fact_coverage(fact_text, [expected_answer], threshold)


# ---- V3-P5 语义门辅助函数 ----
CJK_RE = re.compile(r"[一-鿿]+")
LEAK_TASKS = {"T2", "T3", "T5", "T6"}
LEAK_COV_ERROR = 0.60
LEAK_COV_WARN = 0.50
LEAK_LCS_ERROR = 12
LEAK_LCS_WARN = 10
BAD_ATTRIBUTE_PATTERNS = ["成交价的", "弟弟顾在"]
BAD_ATTRIBUTE_INLINE_RE = re.compile(r"(?:^|[的、，,\s])并在(?:\s*[：:？?]|是|为|$)")
ATTRIBUTE_BAD_TAIL_RE = re.compile(r"(的|和|与|及|或|并在)$")
CONTEXT_REFERENCE_TERMS = [
    "它", "他", "她", "其", "该", "此", "这", "那", "上述", "前述", "本",
    "公司", "甲方", "乙方", "单位", "企业", "合同", "产品", "设备", "接口",
    "服务", "密钥", "令牌", "文档", "说明书", "表格", "版本",
]
T6_LEAK_STOP = {
    "access", "tokens", "token", "bearer", "oauth", "short-lived", "shortlived",
    "minutes", "minute", "using", "uses", "with", "from", "into", "that", "this",
    "have", "will", "according", "here", "there", "does", "what", "when",
    "valid", "period", "time", "hour", "hours", "are", "and", "for",
}
T7_REFUSAL_PATTERNS = ["没有相关信息", "无法回答", "无法提供", "无法确认", "未提及", "没有涉及", "未涉及", "没有包含"]
T8_TARGET_LOCK_RE = re.compile(r"(?:v\d+(?:\.\d+)?|修订版|初版|旧版|新版|20\d{2}\s*年?\s*(?:版|修订版)|\d{4}\s*版|[A-Z]{2,}-[A-Z0-9-]+)", re.IGNORECASE)
T5_COLON_LIST_RE = re.compile(r"[：:]\s*[^，。；;\n]{1,25}[；;]")
T3_CROSS_EVIDENCE_MIN_CHUNKS = 2
T8_DISTRACTOR_MIN_OVERLAP = 0.10
DUPLICATE_GOLD_REUSE_WARN = 5
DUPLICATE_GOLD_REUSE_ERROR = 10
DUP_Q_JACCARD_ERROR = 0.90
DUP_Q_JACCARD_WARN = 0.80
DUP_Q_LCS_ERROR = 20
DUP_A_JACCARD_ERROR = 0.97
DUP_A_JACCARD_WARN = 0.90
TEMPLATE_TRIGRAM_WARN = 0.35
TEMPLATE_TRIGRAM_ERROR = 0.50
TEMPLATE_PREFIX_LEN = 6
TEMPLATE_PREFIX_SHARE_ERROR = 0.25
TEMPLATE_PREFIX_SHARE_WARN = 0.15


def _char_ngrams(text: str, n: int = 3) -> set[str]:
    normalized = _normalize_match(text)
    if len(normalized) < n:
        return {normalized} if normalized else set()
    return {normalized[i:i + n] for i in range(len(normalized) - n + 1)}


def _longest_cjk_common_substring(a: str, b: str) -> int:
    best = 0
    for run_a in CJK_RE.findall(a or ""):
        for run_b in CJK_RE.findall(b or ""):
            if not run_a or not run_b:
                continue
            prev = [0] * (len(run_b) + 1)
            for ch_a in run_a:
                cur = [0] * (len(run_b) + 1)
                for j, ch_b in enumerate(run_b, 1):
                    if ch_a == ch_b:
                        cur[j] = prev[j - 1] + 1
                        if cur[j] > best:
                            best = cur[j]
                prev = cur
    return best


def _answer_leak_metrics(question: str, answer: str) -> tuple[float, int]:
    q_grams = _char_ngrams(question, 3)
    a_grams = _char_ngrams(answer, 3)
    cov = len(q_grams & a_grams) / len(q_grams) if q_grams else 0.0
    return round(cov, 3), _longest_cjk_common_substring(question, answer)


def _normalize_version_text(text: str) -> str:
    return re.sub(r"[\s，。；：、（）()\[\]【】「」“”\"'%,.\\\-–—/×÷的]+", "", str(text or "").lower())


def _version_tokens(text: str) -> set[str]:
    tokens = set()
    for token in re.findall(r"v\d+(?:\.\d+)?|20\d{2}", str(text or ""), flags=re.IGNORECASE):
        tokens.add(token.lower())
    return tokens


def _version_match(a: str, b: str) -> bool:
    na, nb = _normalize_version_text(a), _normalize_version_text(b)
    if not na or not nb:
        return False
    if na == nb or na in nb or nb in na:
        return True
    ta, tb = _version_tokens(a), _version_tokens(b)
    return bool(ta and tb and ta & tb)


def _bad_attribute_fragment(text: str, allow_any_pattern: bool = False) -> str | None:
    stripped = str(text or "").strip()
    if not stripped:
        return None
    for pattern in BAD_ATTRIBUTE_PATTERNS:
        if pattern in stripped:
            return pattern
    if BAD_ATTRIBUTE_INLINE_RE.search(stripped):
        return "并在"
    if allow_any_pattern and len(stripped) <= 16 and ATTRIBUTE_BAD_TAIL_RE.search(stripped.rstrip("。；;！!？?")):
        return stripped[-8:]
    return None


def _bigram_coverage(source: str, target: str) -> float:
    src = _char_bigrams(source)
    tgt_norm = _normalize_match(target)
    if not src:
        return 0.0
    return sum(1 for gram in src if gram in tgt_norm) / len(src)


def _claim_value_support(claim: dict, chunk_texts: list[str]) -> tuple[bool, str]:
    """claim 的 object 数字/文本需在绑定 chunk 原文中得到支撑（与 check_knowledge 同口径）。"""
    raw_obj = claim.get("object")
    obj: str = raw_obj if isinstance(raw_obj, str) else ""
    combined = "\n".join(chunk_texts)
    combined_norm = _normalize_match(combined)
    combined_digits = re.sub(r"[,\s]", "", combined)
    obj_numbers = [n.replace(",", "") for n in _numbers(obj)]
    missing = [n for n in obj_numbers if n not in combined_digits]
    if missing:
        return False, f"object 数字 {missing} 不在绑定 chunk 原文中"
    obj_norm = _normalize_match(obj)
    if not obj_norm:
        return True, ""
    if obj_norm in combined_norm:
        return True, ""
    obj_chars = set(obj_norm)
    char_ratio = len(obj_chars & set(combined_norm)) / max(1, len(obj_chars))
    obj_grams = _char_bigrams(obj) if len(obj_norm) > 1 else set()
    chunk_grams = _char_bigrams(combined)
    gram_ratio = (len(obj_grams & chunk_grams) / len(obj_grams)) if obj_grams else char_ratio
    corpus_cjk = len(CJK_RE.findall(combined))
    corpus_cjk_ratio = corpus_cjk / max(1, len(re.sub(r"\s+", "", combined)))
    obj_has_cjk = bool(CJK_RE.search(obj))
    if corpus_cjk_ratio < 0.2 and obj_has_cjk:
        return True, ""
    if gram_ratio < 0.35 and char_ratio < 0.5:
        return False, f"object 文本未在绑定 chunk 原文中得到支撑（2-gram {gram_ratio:.2f} / 字符 {char_ratio:.2f}）"
    return True, ""



def _norm_scope_subject(text: object) -> str:
    """T1 范围歧义比较口径：去掉括号里的型号别名后归一化。"""
    raw = str(text or "")
    raw = re.sub(r"[（(][^）)]*[）)]", "", raw)
    return _normalize_match(raw)


def _validate_perturbation(value: object) -> list[str]:
    """perturbation 契约：{type, description, target_chunk_ids?}；返回错误列表。"""
    errors: list[str] = []
    if not isinstance(value, dict):
        return ["perturbation 必须是对象 {type, description, target_chunk_ids?}"]
    if not _is_nonempty_str(value.get("type")):
        errors.append("perturbation.type 不能为空")
    if not _is_nonempty_str(value.get("description")):
        errors.append("perturbation.description 不能为空")
    if "target_chunk_ids" in value:
        if not _is_str_list(value.get("target_chunk_ids"), allow_empty=False):
            errors.append("perturbation.target_chunk_ids 必须是非空字符串数组")
    return errors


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
        self.doc_meta: dict[str, dict] = {}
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
            self.doc_meta[doc_id] = doc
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
            if not isinstance(key_facts, list):
                issues.append(Issue("invalid_type", "key_facts", "key_facts 必须是结构化评分点数组"))
            elif task == "T7" and key_facts:
                issues.append(Issue("t7_key_facts_present", "key_facts", "T7 的 key_facts 必须为空数组"))
            else:
                if task != "T7" and not key_facts:
                    issues.append(Issue("empty_key_facts", "key_facts", "非 T7 的 key_facts 不能为空"))
                seen_fact_ids: set[str] = set()
                required_count = 0
                for i, item in enumerate(key_facts):
                    where = f"key_facts[{i}]"
                    if not isinstance(item, dict):
                        issues.append(Issue("key_fact_invalid", where, "key_fact 必须是对象 {fact_id,text,required,evidence_chunk_ids,derivation?}"))
                        continue
                    unknown = set(item) - {"fact_id", "text", "required", "evidence_chunk_ids", "derivation"}
                    if unknown:
                        issues.append(Issue("key_fact_invalid", where, f"key_fact 未知字段：{sorted(unknown)}"))
                    fid = item.get("fact_id")
                    if not _is_nonempty_str(fid):
                        issues.append(Issue("key_fact_invalid", f"{where}.fact_id", "fact_id 不能为空"))
                    elif fid in seen_fact_ids:
                        issues.append(Issue("key_fact_duplicate_id", f"{where}.fact_id", f"fact_id 重复：{fid}"))
                    else:
                        seen_fact_ids.add(fid)
                    if not _is_nonempty_str(item.get("text")):
                        issues.append(Issue("key_fact_invalid", f"{where}.text", "text 不能为空"))
                    if not isinstance(item.get("required"), bool):
                        issues.append(Issue("key_fact_invalid", f"{where}.required", "required 必须是布尔"))
                    elif item["required"]:
                        required_count += 1
                    derivation = item.get("derivation")
                    if derivation is not None and not isinstance(derivation, str):
                        issues.append(Issue("key_fact_invalid", f"{where}.derivation", "derivation 必须是字符串或 null"))
                    ek = item.get("evidence_chunk_ids")
                    if not isinstance(ek, list) or not all(isinstance(x, str) and x.strip() for x in ek):
                        issues.append(Issue("key_fact_invalid", f"{where}.evidence_chunk_ids", "evidence_chunk_ids 必须是字符串数组"))
                    elif task != "T7" and not ek:
                        issues.append(Issue("key_fact_invalid", f"{where}.evidence_chunk_ids", "非 T7 的 key_fact 必须至少绑定 1 个 evidence_chunk_id"))
                    elif index is not None:
                        for cid in ek:
                            if not index.has_chunk(cid):
                                issues.append(Issue("key_fact_unknown_chunk", f"{where}.evidence_chunk_ids", f"evidence chunk 不存在：{cid}"))
                if task != "T7" and key_facts and required_count == 0:
                    issues.append(Issue("key_fact_no_required", "key_facts", "非 T7 至少需要 1 条 required=true 的 key_fact"))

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

        if "evidence_quotes" in record:
            issues.append(Issue("deprecated_field", "evidence_quotes", "evidence_quotes 已于 2026-12-17 口径变更中移除，请使用 gold_chunk_ids / key_facts.evidence_chunk_ids"))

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
            if isinstance(primary_chunks, list) and len(set(primary_chunks)) < 2:
                issues.append(Issue("t3_insufficient_evidence", "primary_gold_chunk_ids", "T3 至少需要 2 个 primary gold chunk"))

        # ---- 条件字段 ----
        self._validate_robustness(record, task, issues)
        self._validate_quality(record, task, index, issues)
        self._validate_semantics(record, task, index, issues)
        self._validate_conditions(record, task, issues)
        self._validate_provenance(record, task, issues)
        return issues

    def _validate_robustness(self, record: dict, task: object, issues: list[Issue]) -> None:
        """正式版鲁棒性字段门：suite=robustness 才允许 robustness 字段，并按 scenario 校验必填项。"""
        suite = record.get("suite")
        if suite is not None and suite not in SUITES:
            issues.append(Issue("invalid_enum", "suite", f"suite 必须是 {SUITES} 之一"))
        is_robustness = suite == "robustness"
        present = [f for f in ROBUSTNESS_SPECIFIC_FIELDS if f in record and record.get(f) is not None]
        if not is_robustness:
            if present:
                issues.append(Issue(
                    "robustness_fields_on_formal",
                    present[0],
                    f"非鲁棒性题不得填写鲁棒性字段：{present}（需 suite=robustness）",
                ))
            return

        scenario = record.get("scenario")
        if not _is_nonempty_str(scenario):
            issues.append(Issue("robustness_missing_requirement", "scenario", "鲁棒性题必须填写 scenario"))
        elif scenario not in ROBUSTNESS_SCENARIOS:
            issues.append(Issue("robustness_invalid_field", "scenario", f"非法 scenario {scenario!r}，可选 {ROBUSTNESS_SCENARIOS}"))

        base_qid = record.get("base_question_id")
        if not _is_nonempty_str(base_qid):
            issues.append(Issue("robustness_missing_requirement", "base_question_id", "鲁棒性题必须填写 base_question_id"))
        elif not ID_RE.match(base_qid):
            issues.append(Issue("robustness_invalid_field", "base_question_id", "base_question_id 格式非法"))

        if not _is_nonempty_str(record.get("variant_type")):
            issues.append(Issue("robustness_missing_requirement", "variant_type", "鲁棒性题必须填写 variant_type"))

        expected = record.get("expected_behavior")
        if not _is_nonempty_str(expected):
            issues.append(Issue("robustness_missing_requirement", "expected_behavior", "鲁棒性题必须填写 expected_behavior"))
        elif expected not in EXPECTED_BEHAVIORS:
            issues.append(Issue("robustness_invalid_field", "expected_behavior", f"非法 expected_behavior {expected!r}"))

        perturbation = record.get("perturbation")
        if perturbation is not None:
            for msg in _validate_perturbation(perturbation):
                issues.append(Issue("robustness_invalid_field", "perturbation", msg))

        false_premise = record.get("false_premise")
        if false_premise is not None and not _is_nonempty_str(false_premise):
            issues.append(Issue("robustness_invalid_field", "false_premise", "false_premise 必须是非空字符串"))

        conflict_sources = record.get("conflict_sources")
        if conflict_sources is not None and not _is_str_list(conflict_sources, allow_empty=False):
            issues.append(Issue("robustness_invalid_field", "conflict_sources", "conflict_sources 必须是非空字符串数组"))

        if scenario == "missing_evidence":
            if not isinstance(perturbation, dict):
                issues.append(Issue("robustness_missing_requirement", "perturbation", "missing_evidence 场景必须填写 perturbation"))
            else:
                if not _is_str_list(perturbation.get("target_chunk_ids"), allow_empty=False):
                    issues.append(Issue("robustness_missing_requirement", "perturbation.target_chunk_ids", "missing_evidence 场景必须给出被移除证据的 target_chunk_ids"))
        elif scenario == "false_premise":
            if not _is_nonempty_str(false_premise):
                issues.append(Issue("robustness_missing_requirement", "false_premise", "false_premise 场景必须填写 false_premise"))
        elif scenario in ("conflicting_sources", "version_conflict"):
            if not _is_str_list(conflict_sources, allow_empty=False):
                issues.append(Issue("robustness_missing_requirement", "conflict_sources", f"{scenario} 场景必须填写非空 conflict_sources"))
        elif scenario == "partial_evidence":
            if not isinstance(perturbation, dict):
                issues.append(Issue("robustness_missing_requirement", "perturbation", "partial_evidence 场景必须填写 perturbation"))

    def _t1_has_scope_qualifier(self, question: str, gold_docs: set[str], conflicting_docs: set[str]) -> bool:
        """题干是否包含能区分目标文档与冲突文档的限定词（版本号 / 独占型号别名 / 完整标题）。"""
        q_norm = _normalize_match(question)
        q_lower = question.lower()
        conflict_names: set[str] = set()
        conflict_versions: set[str] = set()
        for did in conflicting_docs:
            meta = self.doc_meta.get(did) or {}
            for entity in meta.get("entities") or []:
                if not isinstance(entity, dict):
                    continue
                for name in [entity.get("name")] + list(entity.get("aliases") or []):
                    if isinstance(name, str) and name.strip():
                        conflict_names.add(_normalize_match(name))
            temporal = meta.get("temporal") if isinstance(meta.get("temporal"), dict) else {}
            for text in (meta.get("doc_version"), temporal.get("time_scope")):
                conflict_versions.update(_version_tokens(text))
        for did in gold_docs:
            meta = self.doc_meta.get(did) or {}
            temporal = meta.get("temporal") if isinstance(meta.get("temporal"), dict) else {}
            for text in (meta.get("doc_version"), temporal.get("time_scope")):
                for token in _version_tokens(text):
                    if token in q_lower and token not in conflict_versions:
                        return True
            for entity in meta.get("entities") or []:
                if not isinstance(entity, dict):
                    continue
                for name in [entity.get("name")] + list(entity.get("aliases") or []):
                    if not isinstance(name, str):
                        continue
                    norm = _normalize_match(name)
                    if len(norm) >= 2 and norm in q_norm and norm not in conflict_names:
                        return True
            title_norm = _normalize_match(meta.get("title", ""))
            if len(title_norm) >= 4 and title_norm in q_norm:
                return True
        return False

    def _validate_t1_scope(self, record: dict, task: object, issues: list[Issue]) -> None:
        """T1 范围歧义门：同实体/属性在其他文档有冲突取值时，题干必须限定文档/版本/型号。"""
        if task != "T1" or not self.claim_index or not self.doc_meta:
            return
        question = record.get("question") if isinstance(record.get("question"), str) else ""
        gold_docs = {d for d in (record.get("gold_doc_ids") or []) if isinstance(d, str)}
        claims = record.get("claim_ids") if isinstance(record.get("claim_ids"), list) else []
        domain = record.get("domain")
        for cid in claims:
            if not isinstance(cid, str):
                continue
            claim = self.claim_index.get(cid)
            if not isinstance(claim, dict):
                continue
            subject = _norm_scope_subject(claim.get("subject"))
            predicate = _normalize_match(claim.get("predicate", ""))
            obj_norm = _normalize_match(str(claim.get("object", "")))
            if not subject or not predicate:
                continue
            claim_doc = claim.get("doc_id")
            conflicts: list[dict] = []
            for other in self.claim_index.values():
                if not isinstance(other, dict) or other is claim:
                    continue
                odoc = other.get("doc_id")
                if not isinstance(odoc, str) or odoc == claim_doc or odoc in gold_docs:
                    continue
                if isinstance(domain, str) and (self.doc_meta.get(odoc) or {}).get("domain") != domain:
                    continue
                if _norm_scope_subject(other.get("subject")) != subject:
                    continue
                if _normalize_match(other.get("predicate", "")) != predicate:
                    continue
                other_norm = _normalize_match(str(other.get("object", "")))
                if other_norm == obj_norm:
                    continue
                # 多版本对照表同时列出新旧值：只要包含本题取值即不构成冲突
                if obj_norm and (obj_norm in other_norm or other_norm in obj_norm):
                    continue
                conflicts.append(other)
            if not conflicts:
                continue
            conflicting_docs = {c.get("doc_id") for c in conflicts if isinstance(c.get("doc_id"), str)}
            if not conflicting_docs:
                continue
            if not self._t1_has_scope_qualifier(question, gold_docs, conflicting_docs):
                samples = "；".join(
                    f"{c.get('doc_id')}:{c.get('object')}" for c in conflicts[:3]
                )
                issues.append(Issue(
                    "t1_scope_ambiguous",
                    "question",
                    f"T1 引用 claim {cid}（{claim.get('predicate')}）在其他文档存在冲突取值 [{samples}]，但题干缺少文档/版本/型号限定词",
                ))
                return

    def _validate_quality(self, record: dict, task: object, index: CorpusIndex | None, issues: list[Issue]) -> None:
        """质量门（新口径）：claim 映射、key_fact 证据 chunk 支撑、key_fact↔expected_answer 双向覆盖、版本敏感性、T7 负样本留痕。"""
        if not isinstance(record, dict):
            return
        gold_docs = record.get("gold_doc_ids") if isinstance(record.get("gold_doc_ids"), list) else []
        primary_chunks = record.get("primary_gold_chunk_ids") if isinstance(record.get("primary_gold_chunk_ids"), list) else []
        alt_chunks = record.get("alternative_gold_chunk_ids") if isinstance(record.get("alternative_gold_chunk_ids"), list) else []
        gold_pool = set(primary_chunks) | set(alt_chunks)
        claims = record.get("claim_ids") if isinstance(record.get("claim_ids"), list) else []
        key_facts = record.get("key_facts") if isinstance(record.get("key_facts"), list) else []
        expected_answer = record.get("expected_answer") if isinstance(record.get("expected_answer"), str) else ""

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
                support_chunks = claim.get("support_chunk_ids") or []
                if isinstance(support_chunks, list):
                    for sc in support_chunks:
                        if isinstance(sc, str) and sc not in gold_pool:
                            issues.append(Issue("claim_support_chunk_not_gold", "claim_ids", f"claim {cid} 的 support chunk {sc} 不在 gold chunk 中"))

        chunk_texts: dict[str, str] = {}
        if index is not None:
            chunk_texts = {cid: index.chunks[cid]["text"] for cid in gold_pool if index.has_chunk(cid)}
        for i, item in enumerate(key_facts):
            if not isinstance(item, dict):
                continue
            where = f"key_facts[{i}]"
            if task == "T7":
                continue
            ek = item.get("evidence_chunk_ids") if isinstance(item.get("evidence_chunk_ids"), list) else []
            for cid in ek:
                if isinstance(cid, str) and cid not in gold_pool:
                    issues.append(Issue("key_fact_chunk_not_gold", f"{where}.evidence_chunk_ids", f"evidence chunk {cid} 不在 gold chunk 中"))
            fact_text = item.get("text") if isinstance(item.get("text"), str) else ""
            if not fact_text.strip():
                continue
            derivation = item.get("derivation") if isinstance(item.get("derivation"), str) else None
            ev_texts = [chunk_texts[c] for c in ek if c in chunk_texts]
            if index is not None and ek and len(ev_texts) == len([c for c in ek if isinstance(c, str) and c in chunk_texts]):
                ok, ratio, reason = _key_fact_support(fact_text, ev_texts, derivation, self.answer_support_threshold)
                if not ok:
                    issues.append(Issue("key_fact_chunk_support", where, f"{reason}（fact={fact_text[:80]!r}）"))
            if item.get("required") is True:
                ok_ans, ratio_ans = _key_fact_expected_answer_ok(fact_text, expected_answer, self.answer_support_threshold)
                if not ok_ans:
                    issues.append(Issue("key_fact_expected_answer_missing", where, f"required key_fact 未被 expected_answer 覆盖（覆盖率 {ratio_ans}）：{fact_text[:80]}"))

        if task != "T7" and index is not None and chunk_texts:
            chunk_numbers = _numbers(_strip_version_tokens("\n".join(chunk_texts.values())))
            ans_numbers = _numbers(_strip_version_tokens(expected_answer))
            for num in sorted(ans_numbers - chunk_numbers):
                if not _derivable_number(num, chunk_numbers):
                    issues.append(Issue("expected_answer_ungrounded", "expected_answer", f"expected_answer 中的数字 {num} 不在 gold chunk 原文中且不可推导"))

        if task != "T7":
            tags = record.get("secondary_tags") or []
            version_sensitive = record.get("version_sensitive")
            version_tokens = set(m.lower() for m in re.findall(r"v\d+(?:\.\d+)?", str(record.get("question", ""))))
            if isinstance(tags, list) and "versioned" in tags and version_sensitive is not True:
                issues.append(Issue("version_sensitive_mismatch", "version_sensitive", "secondary_tags 含 versioned 时必须 version_sensitive=true"))
            elif len(version_tokens) >= 2 and version_sensitive is not True:
                issues.append(Issue("version_sensitive_mismatch", "version_sensitive", "题干比较多个版本时必须 version_sensitive=true"))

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

    def _validate_semantics(self, record: dict, task: object, index: CorpusIndex | None, issues: list[Issue]) -> None:
        """V3-P5 语义门（确定性启发式）：题型语义、答案泄漏、属性残句、T6 历史依赖、T8 干扰真实性、T9 版本对。"""
        if not isinstance(record, dict):
            return
        gold_docs = record.get("gold_doc_ids") if isinstance(record.get("gold_doc_ids"), list) else []
        primary_chunks = record.get("primary_gold_chunk_ids") if isinstance(record.get("primary_gold_chunk_ids"), list) else []
        alt_chunks = record.get("alternative_gold_chunk_ids") if isinstance(record.get("alternative_gold_chunk_ids"), list) else []
        gold_pool = set(primary_chunks) | set(alt_chunks)
        claims = record.get("claim_ids") if isinstance(record.get("claim_ids"), list) else []
        key_facts = record.get("key_facts") if isinstance(record.get("key_facts"), list) else []
        question = record.get("question") if isinstance(record.get("question"), str) else ""
        expected_answer = record.get("expected_answer") if isinstance(record.get("expected_answer"), str) else ""

        # ---- 属性残句（拦截历史坏例“并在”“成交价的”等）----
        for field_name, text in (("question", question), ("expected_answer", expected_answer)):
            bad = _bad_attribute_fragment(text)
            if bad:
                issues.append(Issue("attribute_fragment", field_name, f"{field_name} 含已知属性残句/截断片段 {bad!r}"))
        for i, item in enumerate(key_facts):
            if isinstance(item, dict) and isinstance(item.get("text"), str):
                bad = _bad_attribute_fragment(item["text"], allow_any_pattern=True)
                if bad:
                    issues.append(Issue("attribute_fragment", f"key_facts[{i}].text", f"key_fact 含属性残句/截断片段 {bad!r}：{item['text'][:80]}"))
        if self.claim_index:
            for cid in claims:
                if not isinstance(cid, str):
                    continue
                claim = self.claim_index.get(cid)
                if isinstance(claim, dict) and isinstance(claim.get("predicate"), str):
                    bad = _bad_attribute_fragment(claim["predicate"], allow_any_pattern=True)
                    if bad:
                        issues.append(Issue("attribute_fragment", f"claim_ids.{cid}", f"claim predicate 含属性残句/截断片段 {bad!r}：{claim['predicate'][:80]}"))

        # ---- claim 原文支撑（chunk_id + support_chunk_ids）----
        if task != "T7" and self.claim_index and index is not None:
            for cid in claims:
                if not isinstance(cid, str):
                    continue
                claim = self.claim_index.get(cid)
                if not isinstance(claim, dict):
                    continue
                bound_raw = [claim.get("chunk_id")] + list(claim.get("support_chunk_ids") or [])
                bound = [c for c in bound_raw if isinstance(c, str) and c]
                chunk_texts = [index.chunks[c]["text"] for c in bound if index.has_chunk(c)]
                missing = [c for c in bound if not index.has_chunk(c)]
                if missing or not chunk_texts:
                    issues.append(Issue("claim_chunk_support", f"claim_ids.{cid}", f"claim {cid} 绑定的 chunk 不存在：{missing or bound_raw}"))
                    continue
                ok, reason = _claim_value_support(claim, chunk_texts)
                if not ok:
                    issues.append(Issue("claim_chunk_support", f"claim_ids.{cid}", f"claim {cid} 未被绑定 chunk 原文支撑：{reason}"))

        # ---- T1 范围歧义门 ----
        self._validate_t1_scope(record, task, issues)

        # ---- 题型语义门 ----
        if task == "T2":
            q_norm = _normalize_match(question)
            q_compact = re.sub(r"\s+", "", question)
            hits: list[str] = []
            for cid in claims:
                if not isinstance(cid, str):
                    continue
                claim = self.claim_index.get(cid)
                if not isinstance(claim, dict):
                    continue
                pred = claim.get("predicate", "")
                if isinstance(pred, str) and len(_normalize_match(pred)) >= 2 and _normalize_match(pred) in q_norm:
                    hits.append(f"predicate:{pred}")
                if index is not None:
                    for bc in [claim.get("chunk_id")] + list(claim.get("support_chunk_ids") or []):
                        if not isinstance(bc, str) or not index.has_chunk(bc):
                            continue
                        txt = re.sub(r"\s+", "", index.chunks[bc]["text"])
                        for k in range(max(0, len(txt) - 7)):
                            sub = txt[k:k + 8]
                            if sub and sub in q_compact:
                                hits.append(f"chunk8:{sub}")
                                break
            if hits:
                issues.append(Issue("t2_keyword_overlap", "question", f"T2 题干与证据关键词/原文重合非 0：{hits[:3]}"))

        elif task == "T3":
            claim_chunks: set[str] = set()
            for cid in claims:
                if not isinstance(cid, str):
                    continue
                claim = self.claim_index.get(cid)
                if not isinstance(claim, dict):
                    continue
                if isinstance(claim.get("chunk_id"), str):
                    claim_chunks.add(claim["chunk_id"])
                claim_chunks.update(c for c in (claim.get("support_chunk_ids") or []) if isinstance(c, str))
            if len(claim_chunks) < T3_CROSS_EVIDENCE_MIN_CHUNKS:
                issues.append(Issue("t3_cross_evidence", "claim_ids", f"T3 的 claim 证据只覆盖 {len(claim_chunks)} 个 chunk，未形成跨证据整合"))
            kf_chunks = {
                c for item in key_facts if isinstance(item, dict)
                for c in (item.get("evidence_chunk_ids") or []) if isinstance(c, str)
            }
            if len(kf_chunks) < T3_CROSS_EVIDENCE_MIN_CHUNKS:
                issues.append(Issue("t3_cross_evidence", "key_facts", f"T3 的 key_facts 证据只绑定 {len(kf_chunks)} 个 chunk，需覆盖至少 2 个证据 chunk"))

        elif task == "T5":
            required_facts = [k for k in key_facts if isinstance(k, dict) and k.get("required") is True]
            if len(required_facts) < 2:
                issues.append(Issue("t5_multi_fact", "key_facts", f"T5 摘要题至少需要 2 个 required 要点，实际 {len(required_facts)} 个"))
            colon_count = len(T5_COLON_LIST_RE.findall(expected_answer))
            kf_joined = " ".join(k.get("text", "") for k in key_facts if isinstance(k, dict) and isinstance(k.get("text"), str))
            ans_cov = _bigram_coverage(expected_answer, kf_joined)
            if colon_count >= 3:
                issues.append(Issue("t5_attribute_soup", "expected_answer", f"T5 答案疑似“属性：值；”清单拼接（匹配 {colon_count} 处）"))
            elif kf_joined and ans_cov >= 0.90:
                issues.append(Issue("t5_attribute_soup", "expected_answer", f"T5 答案与 key_facts 直接拼接重合度 {ans_cov:.2f} ≥ 0.90，疑似属性拼接"))

        elif task == "T6":
            history = record.get("history") if isinstance(record.get("history"), list) else []
            hist_text = " ".join(str(m.get("content", "")) for m in history if isinstance(m, dict))
            hist_norm = _normalize_match(hist_text)
            q_norm = _normalize_match(question)
            refs = [term for term in CONTEXT_REFERENCE_TERMS if term in question]
            entity_aliases: list[str] = []
            for doc_id in gold_docs:
                meta = self.doc_meta.get(doc_id)
                if not isinstance(meta, dict):
                    continue
                for entity in meta.get("entities") or []:
                    if isinstance(entity, dict):
                        for name in [entity.get("name")] + list(entity.get("aliases") or []):
                            if isinstance(name, str) and name.strip():
                                entity_aliases.append(name)
            self_contained = [alias for alias in entity_aliases if len(_normalize_match(alias)) >= 2 and _normalize_match(alias) in q_norm]
            if not refs and self_contained:
                issues.append(Issue("t6_history_dependency", "question", f"T6 末轮题干已含完整实体 {self_contained[:3]} 且无指代词，未体现历史依赖"))
            elif not refs:
                issues.append(Issue("t6_history_dependency", "question", "T6 末轮题干未出现指代/上下文线索，无法确认依赖 history"))
            # history 不得提前泄露末轮答案
            for i, item in enumerate(key_facts):
                if not isinstance(item, dict):
                    continue
                fact_text = item.get("text", "")
                if not isinstance(fact_text, str):
                    continue
                f_norm = _normalize_match(fact_text)
                if len(f_norm) >= 6 and f_norm in hist_norm and f_norm not in q_norm:
                    issues.append(Issue("t6_history_leak", f"key_facts[{i}].text", f"T6 history 提前包含末轮 key_fact：{fact_text[:80]}"))
            for num in sorted(_numbers(expected_answer)):
                if len(num) >= 2 and num in hist_text and num not in question:
                    issues.append(Issue("t6_history_leak", "history", f"T6 history 提前出现末轮答案数值：{num}"))
            tokens = set(re.findall(r"[a-z][a-z0-9_-]{3,}", expected_answer.lower())) - T6_LEAK_STOP
            leaked = sorted(t for t in tokens if t in hist_text.lower() and t not in question.lower())
            if leaked:
                issues.append(Issue("t6_history_leak", "history", f"T6 history 提前泄露末轮答案关键词：{leaked}"))

        elif task == "T7":
            if not any(p in expected_answer for p in T7_REFUSAL_PATTERNS):
                issues.append(Issue("t7_expected_refusal", "expected_answer", "T7 expected_answer 必须明确表达“知识库无相关信息/无法回答”的拒答语义"))
            reason = record.get("unanswerable_reason") if isinstance(record.get("unanswerable_reason"), str) else ""
            if len(reason.strip()) < 20:
                issues.append(Issue("t7_reason_too_short", "unanswerable_reason", "T7 unanswerable_reason 过短，需说明全语料为何无答案"))
            if self.t7_report:
                checks = self.t7_report.get("checks") or []
                entry = next((c for c in checks if isinstance(c, dict) and c.get("id") == record.get("id")), None)
                if entry is not None and index is not None:
                    total_chunks = self.t7_report.get("total_chunks")
                    if isinstance(total_chunks, int) and total_chunks != len(index.chunks):
                        issues.append(Issue("t7_negative_recheck", "t7_report", f"T7 报告 total_chunks={total_chunks} 与语料实际 {len(index.chunks)} 不一致"))
                    terms = [t for t in (entry.get("query_terms") or []) if isinstance(t, str) and t.strip()]
                    computed: dict[str, int] = {}
                    for term in terms:
                        tn = re.sub(r"\s+", "", term).lower()
                        hits = sum(1 for ch in index.chunks.values() if tn in re.sub(r"\s+", "", ch["text"]).lower())
                        computed[term] = hits
                    if sum(computed.values()) > 0:
                        issues.append(Issue("t7_negative_recheck", "t7_report", f"T7 复算关键词存在语料命中：{computed}"))
                    reported_per = entry.get("per_term_hits")
                    if isinstance(reported_per, dict) and reported_per != computed:
                        issues.append(Issue("t7_negative_recheck", "t7_report", f"T7 报告 per_term_hits 与复算不一致：{reported_per} != {computed}"))

        elif task == "T8":
            if not T8_TARGET_LOCK_RE.search(question):
                issues.append(Issue("t8_target_lock", "question", "T8 题干缺少版本/型号/版本年限定词，无法锁定目标对象"))
            if index is not None:
                gold_text = "\n".join(index.chunks[c]["text"] for c in gold_pool if index.has_chunk(c))
                domain = record.get("domain")
                for cid in record.get("distractor_chunk_ids") or []:
                    if not isinstance(cid, str) or not index.has_chunk(cid):
                        continue
                    chunk = index.chunks[cid]
                    dist_doc = chunk["doc_id"]
                    meta = self.doc_meta.get(dist_doc)
                    dist_domain = meta.get("domain") if isinstance(meta, dict) else None
                    if dist_domain and isinstance(domain, str) and dist_domain != domain:
                        issues.append(Issue("t8_distractor_unrelated", "distractor_chunk_ids", f"distractor {cid} 所属文档领域 {dist_domain} 与题目领域 {domain} 不一致"))
                        continue
                    overlap = max(
                        _bigram_coverage(chunk["text"], gold_text),
                        _bigram_coverage(chunk["text"], question),
                    )
                    if overlap < T8_DISTRACTOR_MIN_OVERLAP:
                        issues.append(Issue("t8_distractor_unrelated", "distractor_chunk_ids", f"distractor {cid} 与目标证据/题干重合度 {overlap:.2f} 过低，不构成真实干扰"))

        elif task == "T9":
            vc = record.get("version_context")
            if isinstance(vc, dict):
                gold_doc_set = {d for d in gold_docs if isinstance(d, str)}
                if len(gold_doc_set) < 2:
                    issues.append(Issue("t9_version_pair", "gold_doc_ids", f"T9 需要真实的新旧版本对（≥2 个 gold 文档），实际 {sorted(gold_doc_set)}"))
                vc_version = vc.get("doc_version") if isinstance(vc.get("doc_version"), str) else ""
                vc_supersedes = vc.get("supersedes") if isinstance(vc.get("supersedes"), str) else ""
                if not vc_supersedes or vc_supersedes == "not-stated":
                    issues.append(Issue("t9_version_pair", "version_context.supersedes", "T9 version_context.supersedes 不能为空或 not-stated"))
                current_docs: list[str] = []
                old_docs: list[str] = []
                if self.doc_meta:
                    for doc_id in gold_doc_set:
                        meta = self.doc_meta.get(doc_id) or {}
                        if _version_match(meta.get("doc_version", ""), vc_version):
                            current_docs.append(doc_id)
                    if not current_docs:
                        issues.append(Issue("t9_version_pair", "version_context.doc_version", f"T9 当前版本 {vc_version!r} 在 gold 知识卡中无匹配文档"))
                    for doc_id in gold_doc_set - set(current_docs):
                        meta = self.doc_meta.get(doc_id) or {}
                        temporal = meta.get("temporal") if isinstance(meta.get("temporal"), dict) else {}
                        if (
                            _version_match(meta.get("doc_version", ""), vc_supersedes)
                            or _version_match(temporal.get("supersedes", ""), vc_supersedes)
                            or _version_match(meta.get("title", ""), vc_supersedes)
                            or bool(_version_tokens(meta.get("doc_version", "")) & _version_tokens(vc_supersedes))
                        ):
                            old_docs.append(doc_id)
                    if current_docs and vc_supersedes and vc_supersedes != "not-stated":
                        if not old_docs:
                            issues.append(Issue("t9_version_pair", "version_context.supersedes", f"T9 supersedes {vc_supersedes!r} 在 gold 文档中找不到旧版本"))
                        current_meta = self.doc_meta.get(current_docs[0]) or {}
                        temporal = current_meta.get("temporal") if isinstance(current_meta.get("temporal"), dict) else {}
                        card_sup = temporal.get("supersedes")
                        if isinstance(card_sup, str) and card_sup != "not-stated" and not _version_match(card_sup, vc_supersedes):
                            issues.append(Issue("t9_version_pair", "version_context.supersedes", f"T9 supersedes {vc_supersedes!r} 与知识卡 temporal.supersedes {card_sup!r} 不一致"))
                        for key in ("effective_date", "publish_date"):
                            card_val = temporal.get(key)
                            vc_val = vc.get(key)
                            if isinstance(card_val, str) and DATE_RE.match(card_val) and card_val != "not-stated":
                                if vc_val != card_val:
                                    issues.append(Issue("t9_version_pair", f"version_context.{key}", f"T9 {key}={vc_val!r} 与知识卡 {card_val!r} 不一致"))
                if index is not None and key_facts:
                    ev_docs = {
                        index.chunks[c]["doc_id"]
                        for item in key_facts if isinstance(item, dict)
                        for c in (item.get("evidence_chunk_ids") or [])
                        if isinstance(c, str) and index.has_chunk(c)
                    }
                    if current_docs and not (ev_docs & set(current_docs)):
                        issues.append(Issue("t9_version_pair", "key_facts", "T9 key_facts 未绑定任何当前版本文档的证据 chunk"))
                    if old_docs and not (ev_docs & set(old_docs)):
                        issues.append(Issue("t9_version_pair", "key_facts", "T9 key_facts 未绑定任何旧版本文档的证据 chunk，旧值不可复核"))

        # ---- 答案泄漏（仅对需要语义改写/非模板题 T2/T3/T5/T6 生效）----
        if task in LEAK_TASKS and expected_answer:
            cov, lcs = _answer_leak_metrics(question, expected_answer)
            if cov >= LEAK_COV_ERROR or lcs >= LEAK_LCS_ERROR:
                issues.append(Issue("answer_leak", "question", f"{task} 题干与 expected_answer 泄漏指标超阈值：3-gram 覆盖 {cov:.2f}（阈值 {LEAK_COV_ERROR}），中文 LCS {lcs}（阈值 {LEAK_LCS_ERROR}）"))
            elif cov >= LEAK_COV_WARN or lcs >= LEAK_LCS_WARN:
                issues.append(Issue("answer_overlap_high", "question", f"{task} 题干与 expected_answer 重合偏高：3-gram 覆盖 {cov:.2f}（WARN {LEAK_COV_WARN}），中文 LCS {lcs}（WARN {LEAK_LCS_WARN}），建议人工复核", severity="WARN"))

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
            if record.get("negative_type") == "near_miss":
                review = record.get("near_miss_review")
                if not isinstance(review, dict):
                    issues.append(Issue("t7_missing_near_miss_review", "near_miss_review", "T7 near_miss 必须填写类别语义复核 near_miss_review"))
                else:
                    for key in NEAR_MISS_REVIEW_FIELDS:
                        if not _is_nonempty_str(review.get(key)):
                            issues.append(Issue("t7_invalid_near_miss_review", f"near_miss_review.{key}", f"near_miss_review.{key} 不能为空"))
                    reviewed_at = review.get("reviewed_at")
                    if isinstance(reviewed_at, str) and reviewed_at and not re.match(r"^\d{4}-\d{2}-\d{2}$", reviewed_at):
                        issues.append(Issue("t7_invalid_near_miss_review", "near_miss_review.reviewed_at", "reviewed_at 必须是 YYYY-MM-DD"))
                    conclusion = review.get("conclusion")
                    if isinstance(conclusion, str) and conclusion and conclusion not in NEAR_MISS_CONCLUSIONS:
                        issues.append(Issue("t7_invalid_near_miss_review", "near_miss_review.conclusion", f"conclusion 必须是 {NEAR_MISS_CONCLUSIONS} 之一"))
            elif record.get("near_miss_review") is not None:
                issues.append(Issue("near_miss_review_invalid_scope", "near_miss_review", "仅 T7 near_miss 允许填写 near_miss_review"))
        else:
            if answerable is not True:
                issues.append(Issue("non_t7_answerable", "answerable", "非 T7 的 answerable 必须为 true"))
            if record.get("negative_type") is not None:
                issues.append(Issue("negative_type_on_non_t7", "negative_type", "只有 T7 允许 negative_type"))
            if record.get("unanswerable_reason") is not None:
                issues.append(Issue("unanswerable_reason_on_non_t7", "unanswerable_reason", "只有 T7 允许 unanswerable_reason"))
            if record.get("near_miss_review") is not None:
                issues.append(Issue("near_miss_review_invalid_scope", "near_miss_review", "仅 T7 near_miss 允许填写 near_miss_review"))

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
        if provenance.get("dataset_version") not in (None, DATASET_VERSION):
            issues.append(Issue("provenance_invalid", "provenance.dataset_version", f"dataset_version 必须为 {DATASET_VERSION}"))
        if provenance.get("annotation_version") not in (None, ANNOTATION_VERSION):
            issues.append(Issue("provenance_invalid", "provenance.annotation_version", f"annotation_version 必须为 {ANNOTATION_VERSION}"))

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
                issue.record_id = record.get("id") if isinstance(record, dict) and isinstance(record.get("id"), str) else None
                issue.raw_where = issue.where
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


def load_warnings_review(path: Path | None) -> dict:
    empty = {"validator": {}, "duplication": {}, "reviewed_at": "", "reviewer": ""}
    if not path or not path.exists():
        return empty
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return empty
    empty["validator"] = data.get("validator") if isinstance(data.get("validator"), dict) else {}
    empty["duplication"] = data.get("duplication") if isinstance(data.get("duplication"), dict) else {}
    empty["reviewed_at"] = data.get("reviewed_at", "")
    empty["reviewer"] = data.get("reviewer", "")
    return empty


def _annotate_dup_warning(entry: dict, reviews: dict[str, str]) -> None:
    if entry.get("doc_id"):
        key = f"{entry.get('rule')}|{entry['doc_id']}"
    else:
        key = f"{entry.get('rule')}|{entry.get('a')}|{entry.get('b')}"
    entry["reviewed"] = key in reviews
    entry["conclusion"] = reviews.get(key, "")


def build_duplication_report(records: list[dict], duplicate_reviews: dict[str, str] | None = None) -> dict:
    reviews = duplicate_reviews or {}
    formal = [r for r in records if isinstance(r, dict) and isinstance(r.get("id"), str)]
    question_pairs = {"error": [], "warn": []}
    for i in range(len(formal)):
        for j in range(i + 1, len(formal)):
            a, b = formal[i], formal[j]
            qa, qb = a.get("question", ""), b.get("question", "")
            grams_a, grams_b = _char_ngrams(qa, 3), _char_ngrams(qb, 3)
            if not grams_a or not grams_b:
                continue
            union = grams_a | grams_b
            jaccard = len(grams_a & grams_b) / len(union) if union else 0.0
            lcs = _longest_cjk_common_substring(qa, qb)
            entry = {
                "rule": "near_duplicate_questions",
                "a": a.get("id"),
                "b": b.get("id"),
                "domain": a.get("domain"),
                "jaccard": round(jaccard, 3),
                "lcs": lcs,
            }
            if jaccard >= DUP_Q_JACCARD_ERROR or lcs >= DUP_Q_LCS_ERROR:
                question_pairs["error"].append(entry)
            elif jaccard >= DUP_Q_JACCARD_WARN:
                _annotate_dup_warning(entry, reviews)
                question_pairs["warn"].append(entry)

    duplicate_answers = {"error": [], "warn": []}
    for i in range(len(formal)):
        for j in range(i + 1, len(formal)):
            a, b = formal[i], formal[j]
            ans_a, ans_b = a.get("expected_answer", ""), b.get("expected_answer", "")
            norm_a, norm_b = _normalize_match(ans_a), _normalize_match(ans_b)
            if not norm_a or not norm_b:
                continue
            same_task = a.get("primary_task") == b.get("primary_task")
            if norm_a == norm_b:
                entry = {
                    "rule": "duplicate_answers_same_task" if same_task else "duplicate_answers_cross_task",
                    "a": a.get("id"),
                    "b": b.get("id"),
                    "task_a": a.get("primary_task"),
                    "task_b": b.get("primary_task"),
                    "exact": True,
                    "jaccard": 1.0,
                }
                if same_task:
                    duplicate_answers["error"].append(entry)
                else:
                    _annotate_dup_warning(entry, reviews)
                    duplicate_answers["warn"].append(entry)
                continue
            grams_a, grams_b = _char_ngrams(ans_a, 3), _char_ngrams(ans_b, 3)
            union = grams_a | grams_b
            jaccard = len(grams_a & grams_b) / len(union) if union else 0.0
            if jaccard >= DUP_A_JACCARD_ERROR:
                entry = {
                    "rule": "duplicate_answers_same_task" if same_task else "duplicate_answers_cross_task",
                    "a": a.get("id"),
                    "b": b.get("id"),
                    "task_a": a.get("primary_task"),
                    "task_b": b.get("primary_task"),
                    "exact": False,
                    "jaccard": round(jaccard, 3),
                }
                if same_task:
                    duplicate_answers["error"].append(entry)
                else:
                    _annotate_dup_warning(entry, reviews)
                    duplicate_answers["warn"].append(entry)
            elif jaccard >= DUP_A_JACCARD_WARN:
                entry = {
                    "rule": "duplicate_answers_near",
                    "a": a.get("id"),
                    "b": b.get("id"),
                    "task_a": a.get("primary_task"),
                    "task_b": b.get("primary_task"),
                    "exact": False,
                    "jaccard": round(jaccard, 3),
                }
                _annotate_dup_warning(entry, reviews)
                duplicate_answers["warn"].append(entry)

    doc_reuse: dict[str, list[str]] = defaultdict(list)
    for record in formal:
        for doc_id in record.get("gold_doc_ids") or []:
            if isinstance(doc_id, str):
                doc_reuse[doc_id].append(record.get("id"))
    gold_reuse = {"error": [], "warn": [], "counts": {}}
    for doc_id, qids in sorted(doc_reuse.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        gold_reuse["counts"][doc_id] = {"count": len(qids), "questions": qids}
        if len(qids) > DUPLICATE_GOLD_REUSE_ERROR:
            gold_reuse["error"].append({"rule": "gold_reuse", "doc_id": doc_id, "count": len(qids), "questions": qids})
        elif len(qids) > DUPLICATE_GOLD_REUSE_WARN:
            entry = {"rule": "gold_reuse", "doc_id": doc_id, "count": len(qids), "questions": qids}
            _annotate_dup_warning(entry, reviews)
            gold_reuse["warn"].append(entry)

    # 模板多样性：题干 3-gram 重复率 + 前缀分布
    def trigram_stats(items: list[dict]) -> dict:
        total = 0
        counts: Counter = Counter()
        for rec in items:
            for gram in _char_ngrams(rec.get("question", ""), 3):
                counts[gram] += 1
                total += 1
        unique = len(counts)
        rep = round(1 - unique / total, 4) if total else 0.0
        return {"trigram_tokens": total, "unique_trigrams": unique, "repetition_rate": rep}

    overall_tri = trigram_stats(formal)
    by_task_tri = {}
    for task in TASKS:
        items = [r for r in formal if r.get("primary_task") == task]
        if items:
            by_task_tri[task] = trigram_stats(items)
    prefix_counter = Counter((r.get("question") or "").strip()[:TEMPLATE_PREFIX_LEN] for r in formal)
    prefix_top = [
        {"prefix": prefix, "count": count, "share": round(count / len(formal), 4) if formal else 0.0}
        for prefix, count in prefix_counter.most_common(10)
    ]
    prefix_max_share = max((c / len(formal) for c in prefix_counter.values()), default=0.0) if formal else 0.0
    by_task_prefix = {}
    for task in TASKS:
        items = [r for r in formal if r.get("primary_task") == task]
        if not items:
            continue
        counts = Counter((r.get("question") or "").strip()[:TEMPLATE_PREFIX_LEN] for r in items)
        by_task_prefix[task] = {
            "distinct_prefixes": len(counts),
            "max_share": round(max(counts.values()) / len(items), 4),
            "top": [{"prefix": p, "count": c} for p, c in counts.most_common(3)],
        }
    tri_warn = overall_tri["repetition_rate"] >= TEMPLATE_TRIGRAM_WARN
    tri_error = overall_tri["repetition_rate"] >= TEMPLATE_TRIGRAM_ERROR
    prefix_warn = prefix_max_share >= TEMPLATE_PREFIX_SHARE_WARN
    prefix_error = prefix_max_share >= TEMPLATE_PREFIX_SHARE_ERROR
    template_warnings = []
    if tri_warn:
        entry = {
            "rule": "template_trigram_repetition",
            "metric": overall_tri["repetition_rate"],
            "threshold_warn": TEMPLATE_TRIGRAM_WARN,
            "threshold_error": TEMPLATE_TRIGRAM_ERROR,
        }
        _annotate_dup_warning(entry, reviews)
        # template warnings use key template_trigram_repetition|overall
        key = f"{entry['rule']}|overall"
        entry["reviewed"] = key in reviews
        entry["conclusion"] = reviews.get(key, "")
        template_warnings.append(entry)
    if prefix_warn:
        entry = {
            "rule": "template_prefix_concentration",
            "metric": round(prefix_max_share, 4),
            "threshold_warn": TEMPLATE_PREFIX_SHARE_WARN,
            "threshold_error": TEMPLATE_PREFIX_SHARE_ERROR,
        }
        key = f"{entry['rule']}|overall"
        entry["reviewed"] = key in reviews
        entry["conclusion"] = reviews.get(key, "")
        template_warnings.append(entry)

    all_warnings = question_pairs["warn"] + duplicate_answers["warn"] + gold_reuse["warn"] + template_warnings
    reviewed_warnings = sum(1 for entry in all_warnings if entry.get("reviewed"))
    errors_total = (
        len(question_pairs["error"])
        + len(duplicate_answers["error"])
        + len(gold_reuse["error"])
        + (1 if tri_error else 0)
        + (1 if prefix_error else 0)
    )
    return {
        "report_type": "v3-p5-duplication-report",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "thresholds": {
            "near_duplicate_questions_jaccard_error": DUP_Q_JACCARD_ERROR,
            "near_duplicate_questions_jaccard_warn": DUP_Q_JACCARD_WARN,
            "near_duplicate_questions_lcs_error": DUP_Q_LCS_ERROR,
            "duplicate_answers_jaccard_error": DUP_A_JACCARD_ERROR,
            "duplicate_answers_jaccard_warn": DUP_A_JACCARD_WARN,
            "gold_reuse_warn_count": DUPLICATE_GOLD_REUSE_WARN,
            "gold_reuse_error_count": DUPLICATE_GOLD_REUSE_ERROR,
            "template_trigram_repetition_warn": TEMPLATE_TRIGRAM_WARN,
            "template_trigram_repetition_error": TEMPLATE_TRIGRAM_ERROR,
            "template_prefix_len": TEMPLATE_PREFIX_LEN,
            "template_prefix_max_share_warn": TEMPLATE_PREFIX_SHARE_WARN,
            "template_prefix_max_share_error": TEMPLATE_PREFIX_SHARE_ERROR,
        },
        "summary": {
            "questions": len(formal),
            "near_duplicate_questions_error": len(question_pairs["error"]),
            "near_duplicate_questions_warn": len(question_pairs["warn"]),
            "duplicate_answers_error": len(duplicate_answers["error"]),
            "duplicate_answers_warn": len(duplicate_answers["warn"]),
            "gold_reuse_error_docs": len(gold_reuse["error"]),
            "gold_reuse_warn_docs": len(gold_reuse["warn"]),
            "template_trigram_repetition_rate": overall_tri["repetition_rate"],
            "template_trigram_ok": not tri_warn,
            "template_prefix_distinct": len(prefix_counter),
            "template_prefix_max_share": round(prefix_max_share, 4),
            "template_prefix_ok": not prefix_warn,
            "errors_total": errors_total,
            "warnings_total": len(all_warnings),
            "warnings_reviewed": reviewed_warnings,
            "warnings_unreviewed": len(all_warnings) - reviewed_warnings,
            "template_diversity_ok": not (tri_warn or prefix_warn),
        },
        "near_duplicate_questions": question_pairs,
        "duplicate_answers": duplicate_answers,
        "gold_reuse": gold_reuse,
        "template_diversity": {
            "trigram": {
                "overall": overall_tri,
                "by_task": by_task_tri,
                "thresholds": {"warn": TEMPLATE_TRIGRAM_WARN, "error": TEMPLATE_TRIGRAM_ERROR},
            },
            "prefix": {
                "prefix_length": TEMPLATE_PREFIX_LEN,
                "distinct": len(prefix_counter),
                "max_share": round(prefix_max_share, 4),
                "top": prefix_top,
                "by_task": by_task_prefix,
                "thresholds": {"warn": TEMPLATE_PREFIX_SHARE_WARN, "error": TEMPLATE_PREFIX_SHARE_ERROR},
            },
            "warnings": template_warnings,
        },
    }


def build_qc_report(
    files: list[Path],
    total: int,
    records: list[dict],
    all_issues: list[Issue],
    duplication: dict,
    claim_index: dict[str, dict] | None = None,
) -> dict:
    errors = [it for it in all_issues if it.severity == "ERROR"]
    warnings = [it for it in all_issues if it.severity == "WARN"]
    unreviewed = [it for it in warnings if not it.reviewed]
    tasks = Counter(r.get("primary_task") for r in records if isinstance(r, dict) and isinstance(r.get("primary_task"), str))
    quota = {task: tasks.get(task, 0) for task in TASKS}

    gate_rules = {
        "T1": ["t1_scope_ambiguous"],
        "T2": ["t2_keyword_overlap"],
        "T3": ["t3_cross_evidence"],
        "T5": ["t5_attribute_soup", "t5_multi_fact"],
        "T6": ["t6_history_dependency", "t6_history_leak"],
        "T7": ["t7_expected_refusal", "t7_reason_too_short", "t7_negative_recheck", "t7_missing_near_miss_review", "t7_invalid_near_miss_review"],
        "T8": ["t8_target_lock", "t8_distractor_unrelated"],
        "T9": ["t9_version_pair"],
    }
    semantic_gates = {}
    for task, rules in gate_rules.items():
        task_records = [r for r in records if isinstance(r, dict) and r.get("primary_task") == task]
        failed_ids = sorted({
            it.record_id for it in errors
            if it.rule in rules and it.record_id and any(r.get("id") == it.record_id for r in task_records)
        })
        semantic_gates[task] = {
            "total": len(task_records),
            "passed": len(task_records) - len(failed_ids),
            "failed_ids": failed_ids,
            "rules": rules,
        }

    leak_records = [r for r in records if isinstance(r, dict) and r.get("primary_task") in LEAK_TASKS]
    leak_metrics = [
        (r.get("id"),) + _answer_leak_metrics(r.get("question", ""), r.get("expected_answer", ""))
        for r in leak_records
    ]
    max_cov = max((m[1] for m in leak_metrics), default=0.0)
    max_lcs = max((m[2] for m in leak_metrics), default=0)
    semantic_gates["answer_leak"] = {
        "checked_tasks": sorted(LEAK_TASKS),
        "checked_records": len(leak_records),
        "errors": sum(1 for it in errors if it.rule == "answer_leak"),
        "warnings": sum(1 for it in warnings if it.rule == "answer_overlap_high"),
        "max_3gram_coverage": max_cov,
        "max_cjk_lcs": max_lcs,
        "thresholds": {
            "3gram_error": LEAK_COV_ERROR,
            "3gram_warn": LEAK_COV_WARN,
            "lcs_error": LEAK_LCS_ERROR,
            "lcs_warn": LEAK_LCS_WARN,
        },
    }

    kf_total = sum(len(r.get("key_facts") or []) for r in records if isinstance(r, dict) and isinstance(r.get("key_facts"), list))
    kf_required = sum(
        1 for r in records if isinstance(r, dict) and isinstance(r.get("key_facts"), list)
        for k in r["key_facts"] if isinstance(k, dict) and k.get("required") is True
    )
    kf_derivation = sum(
        1 for r in records if isinstance(r, dict) and isinstance(r.get("key_facts"), list)
        for k in r["key_facts"] if isinstance(k, dict) and isinstance(k.get("derivation"), str) and k["derivation"].strip()
    )
    support_errors = sum(1 for it in errors if it.rule == "key_fact_chunk_support")
    answer_missing = sum(1 for it in errors if it.rule == "key_fact_expected_answer_missing")
    kf_supported = max(0, kf_total - support_errors)
    kf_covered = max(0, kf_required - answer_missing)
    used_claim_ids = {
        cid for r in records if isinstance(r, dict) for cid in (r.get("claim_ids") or []) if isinstance(cid, str)
    }
    cross_chunk_claims_in_knowledge = sorted(
        cid for cid, claim in (claim_index or {}).items()
        if isinstance(claim, dict) and claim.get("support_chunk_ids")
    )
    cross_chunk_claims_used = sorted(
        cid for cid in used_claim_ids
        if isinstance(claim_index, dict) and isinstance(claim_index.get(cid), dict) and claim_index[cid].get("support_chunk_ids")
    )

    warning_reviews = [
        {
            "rule": it.rule,
            "record_id": it.record_id,
            "where": it.raw_where,
            "message": it.message,
            "reviewed": bool(it.reviewed),
            "conclusion": it.conclusion or "",
        }
        for it in warnings
    ]
    dup_summary = duplication.get("summary", {})
    strict_ok = (
        len(errors) == 0
        and len(unreviewed) == 0
        and dup_summary.get("errors_total", 0) == 0
        and dup_summary.get("warnings_unreviewed", 0) == 0
    )
    return {
        "report_type": "v3-p5-qc-report",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "schema_version": SCHEMA_VERSION,
        "files": [str(p) for p in files],
        "total_records": total,
        "quota": quota,
        "summary": {
            "errors": len(errors),
            "warnings": len(warnings),
            "warnings_reviewed": len(warnings) - len(unreviewed),
            "warnings_unreviewed": len(unreviewed),
            "issues_by_rule": dict(sorted(Counter(it.rule for it in all_issues).items())),
            "strict_ok": strict_ok,
        },
        "semantic_gates": semantic_gates,
        "evidence_closure": {
            "key_facts_total": kf_total,
            "key_facts_required": kf_required,
            "key_facts_with_derivation": kf_derivation,
            "key_facts_supported": kf_supported,
            "key_fact_support_rate": round(kf_supported / kf_total, 4) if kf_total else 1.0,
            "required_key_facts_answer_covered": kf_covered,
            "required_key_fact_answer_coverage_rate": round(kf_covered / kf_required, 4) if kf_required else 1.0,
            "bidirectional_coverage_consistent": kf_supported == kf_total and kf_covered == kf_required,
            "deprecated_field_residue": sum(1 for it in errors if it.rule == "deprecated_field"),
            "cross_chunk_claims_in_knowledge": len(cross_chunk_claims_in_knowledge),
            "cross_chunk_claims_used": cross_chunk_claims_used,
        },
        "warnings_review": warning_reviews,
        "duplication_summary": dup_summary,
        "issues": [it.as_dict() for it in all_issues],
    }


def print_report(all_issues: list[Issue], total: int, files: list[Path]) -> None:
    errors = [it for it in all_issues if it.severity == "ERROR"]
    warnings = [it for it in all_issues if it.severity == "WARN"]
    print(f"检查 {len(files)} 个文件、{total} 条记录：{len(errors)} ERROR，{len(warnings)} WARN")
    for issue in errors:
        print(f"  {issue}")
    for issue in warnings:
        reviewed = "已复核" if issue.reviewed else "未复核"
        print(f"  [{issue.severity}/{reviewed}] {issue.rule} @ {issue.where}: {issue.message}")


def run_self_test(datasets_root: Path) -> int:
    fixture_root = SAMPLES_DIR / "fixture-corpus"
    variant_files = [SAMPLES_DIR / "valid-all-types.jsonl", SAMPLES_DIR / "valid-edge-cases.jsonl"]
    invalid_dir = SAMPLES_DIR / "invalid"
    expected_rules = {
        "bad-claim-id.jsonl": {"claim_id_format"},
        "claim-missing.jsonl": {"claim_missing"},
        "duplicate-id.jsonl": {"duplicate_id"},
        "generation-channel-mismatch.jsonl": {"generation_channel_mismatch"},
        "missing-key-fact-evidence.jsonl": {"key_fact_invalid"},
        "key-fact-unknown-chunk.jsonl": {"key_fact_unknown_chunk"},
        "key-fact-chunk-not-gold.jsonl": {"key_fact_chunk_not_gold"},
        "key-fact-support-missing.jsonl": {"key_fact_chunk_support"},
        "key-fact-expected-answer-missing.jsonl": {"key_fact_expected_answer_missing"},
        "deprecated-evidence-quotes.jsonl": {"deprecated_field"},
        "t3-missing-evidence-groups.jsonl": {"t3_missing_evidence_groups"},
        "t6-missing-history.jsonl": {"t6_missing_history"},
        "t7-with-gold.jsonl": {"t7_gold_present"},
        "t9-missing-version-context.jsonl": {"t9_missing_version_context"},
        "version-sensitive-mismatch.jsonl": {"version_sensitive_mismatch"},
        "t7-negative-scope-missing.jsonl": {"t7_negative_scope_missing"},
        # V3-P5 语义门反例
        "t2-keyword-overlap.jsonl": {"t2_keyword_overlap"},
        "t3-not-cross-evidence.jsonl": {"t3_cross_evidence"},
        "t5-attribute-soup.jsonl": {"t5_attribute_soup"},
        "t6-history-leak.jsonl": {"t6_history_leak"},
        "t6-no-history-dependency.jsonl": {"t6_history_dependency"},
        "t7-no-refusal.jsonl": {"t7_expected_refusal"},
        "t8-fake-distractor.jsonl": {"t8_distractor_unrelated"},
        "t9-invalid-version-pair.jsonl": {"t9_version_pair"},
        "answer-leak.jsonl": {"answer_leak"},
        "attribute-fragment.jsonl": {"attribute_fragment"},
        # P1 正式版新增门反例
        "t1-scope-ambiguous.jsonl": {"t1_scope_ambiguous"},
        "t7-near-miss-missing-review.jsonl": {"t7_missing_near_miss_review"},
        "robustness-fields-on-formal.jsonl": {"robustness_fields_on_formal"},
        "robustness-missing-perturbation.jsonl": {"robustness_missing_requirement"},
    }
    if any(not f.exists() for f in variant_files) or not invalid_dir.exists():
        print(f"[FAIL] 样例目录缺失：{SAMPLES_DIR}")
        return 1
    if not (fixture_root / "corpus-full-v2-fixture" / "chunks.jsonl").exists():
        print("[FAIL] fixture 语料 chunks.jsonl 缺失")
        return 1
    if not DEFAULT_FIXTURE_KNOWLEDGE_DIR.exists() or not DEFAULT_FIXTURE_T7_REPORT.exists():
        print("[FAIL] fixture 知识卡或 T7 检索报告缺失")
        return 1

    for valid_file in variant_files:
        validator = Validator(
            fixture_root,
            knowledge_dir=DEFAULT_FIXTURE_KNOWLEDGE_DIR,
            t7_report_path=DEFAULT_FIXTURE_T7_REPORT,
        )
        issues, total = validator.validate_file(valid_file)
        errors = [it for it in issues if it.severity == "ERROR"]
        if errors:
            print(f"[FAIL] 合法样例 {valid_file.name} 存在 {len(errors)} ERROR：")
            for it in errors:
                print(" ", it)
            return 1
        print(f"[OK] 合法样例 {valid_file.name} {total} 条全部通过（含 quality gate）")

    ok = True
    for filename, expected in expected_rules.items():
        path = invalid_dir / filename
        if not path.exists():
            print(f"[FAIL] 缺少反例：{filename}")
            ok = False
            continue
        v = Validator(
            fixture_root,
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

    # P4 strict 冒烟样例：合法题集 + WARN 逐条复核 → strict 0 ERROR 通过；未复核时严格模式应拒绝
    smoke_path = SAMPLES_DIR / "strict-smoke.jsonl"
    smoke_review_path = SAMPLES_DIR / "strict-smoke-warnings-review.json"
    if not smoke_path.exists() or not smoke_review_path.exists():
        print("[FAIL] strict 冒烟样例或 warnings-review 缺失")
        return 1
    smoke_validator = Validator(
        fixture_root,
        knowledge_dir=DEFAULT_FIXTURE_KNOWLEDGE_DIR,
        t7_report_path=DEFAULT_FIXTURE_T7_REPORT,
    )
    smoke_issues, smoke_total = smoke_validator.validate_file(smoke_path)
    smoke_review = load_warnings_review(smoke_review_path)
    for issue in smoke_issues:
        if issue.severity == "WARN":
            key = issue.dedupe_key()
            if key in smoke_review["validator"]:
                issue.reviewed = True
                issue.conclusion = smoke_review["validator"][key]
    smoke_records = [rec for _, _, rec in smoke_validator.records]
    smoke_dup = build_duplication_report(smoke_records, smoke_review["duplication"])
    smoke_errors = [it for it in smoke_issues if it.severity == "ERROR"]
    smoke_unreviewed = [it for it in smoke_issues if it.severity == "WARN" and not it.reviewed]
    strict_ok = (
        not smoke_errors
        and not smoke_unreviewed
        and smoke_dup["summary"].get("errors_total", 0) == 0
        and smoke_dup["summary"].get("warnings_unreviewed", 0) == 0
    )
    if not strict_ok:
        print(f"[FAIL] strict 冒烟样例未通过：errors={len(smoke_errors)} unreviewed={len(smoke_unreviewed)} "
              f"dup_errors={smoke_dup['summary'].get('errors_total')} dup_unreviewed={smoke_dup['summary'].get('warnings_unreviewed')}")
        ok = False
    else:
        print(f"[OK] strict 冒烟样例 {smoke_total} 条：strict 0 ERROR，WARN 已逐条复核（duplication errors=0）")
    smoke_dup_unreviewed = build_duplication_report(smoke_records, {})
    if smoke_dup_unreviewed["summary"].get("warnings_unreviewed", 0) == 0:
        print("[FAIL] strict 负向自测失败：无 warnings-review 时仍无未复核 WARN")
        ok = False
    else:
        print(f"[OK] strict 负向：无 warnings-review 时检出 {smoke_dup_unreviewed['summary']['warnings_unreviewed']} 条未复核 WARN")
    return 0 if ok else 1


def load_records(files: list[Path]) -> list[tuple[Path, int, dict]]:
    records = []
    for path in files:
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if line.strip():
                records.append((path, lineno, json.loads(line)))
    return records


def main() -> int:
    parser = argparse.ArgumentParser(description="Schema v3-formal 题集结构校验")
    parser.add_argument("files", nargs="*", help="待校验 JSONL 文件")
    parser.add_argument("--datasets-root", default=str(DEFAULT_DATASETS_ROOT), help="数据集根目录")
    parser.add_argument("--knowledge-dir", default=None, help="知识卡目录（用于 claim 映射与 chunk 级证据校验）")
    parser.add_argument("--t7-report", default=None, help="T7 全语料检索报告 JSON")
    parser.add_argument("--answer-support-threshold", type=float, default=0.5, help="key_fact 字符 2-gram 覆盖率阈值")
    parser.add_argument("--qc-report", default=None, help="输出 V3-P5 qc-report.json 路径")
    parser.add_argument("--duplication-report", default=None, help="输出 V3-P5 duplication-report.json 路径")
    parser.add_argument("--warnings-review", default=None, help="WARN 人工复核结论 JSON（validator/duplication）")
    parser.add_argument("--strict", action="store_true", help="严格模式：ERROR=0、未复核 WARN=0、去重/模板错误=0 才返回 0")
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
    review = load_warnings_review(Path(args.warnings_review) if args.warnings_review else None)
    all_issues: list[Issue] = []
    total = 0
    for path in files:
        issues, count = validator.validate_file(path)
        all_issues.extend(issues)
        total += count
    for issue in all_issues:
        if issue.severity == "WARN":
            key = issue.dedupe_key()
            if key in review["validator"]:
                issue.reviewed = True
                issue.conclusion = review["validator"][key]
            else:
                issue.reviewed = False
    records = [rec for _, _, rec in validator.records]
    duplication = build_duplication_report(records, review["duplication"])
    if args.duplication_report:
        dup_path = Path(args.duplication_report)
        dup_path.parent.mkdir(parents=True, exist_ok=True)
        dup_path.write_text(json.dumps(duplication, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.qc_report:
        qc_report = build_qc_report(files, total, records, all_issues, duplication, validator.claim_index)
        qc_path = Path(args.qc_report)
        qc_path.parent.mkdir(parents=True, exist_ok=True)
        qc_path.write_text(json.dumps(qc_report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print_report(all_issues, total, files)
    errors = [it for it in all_issues if it.severity == "ERROR"]
    unreviewed = [it for it in all_issues if it.severity == "WARN" and not it.reviewed]
    if errors:
        return 1
    if args.strict:
        dup_summary = duplication["summary"]
        if unreviewed or dup_summary.get("errors_total", 0) or dup_summary.get("warnings_unreviewed", 0):
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())