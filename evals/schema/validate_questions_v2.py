#!/usr/bin/env python3
"""P3：题集 Schema v2 校验工具链（独立手动执行，不接入 jest / 现有 CI）。

能力：
1. Schema、Gold 存在性、Evidence Groups、Leakage、T6、T7、T9、T8、ID 九类校验；
2. `--suggest-alternatives`：非 Gold Chunk 命中答案时输出候选 Alternative Gold，不直接判 ERROR；
3. `--strict` + 已复核 WARN 白名单（按题集版本隔离）；
4. `--dedup-report`：题面 3-gram/LCS、答案近重复、同 gold 过度复用；
5. `--check-reproducibility`：dataset-version.json 与 source-sha256.json 完整性检查；
6. `--self-test`：v2 合法样例全部通过 + 每个非法反例命中预期规则。

用法：
    python3 evals/schema/validate_questions_v2.py evals/datasets/<corpus_id>/qset-v1/*.jsonl
    python3 evals/schema/validate_questions_v2.py --strict evals/datasets/<corpus_id>/qset-v1/*.jsonl
    python3 evals/schema/validate_questions_v2.py --suggest-alternatives qset/*.jsonl
    python3 evals/schema/validate_questions_v2.py --dedup-report /tmp/dedup.json qset/*.jsonl
    python3 evals/schema/validate_questions_v2.py --check-reproducibility --dataset-dir evals/datasets/<corpus_id> qset/*.jsonl
    python3 evals/schema/validate_questions_v2.py --self-test

退出码：0 = 无 ERROR（默认）或 strict 下无未复核 WARN；1 = 存在 ERROR / strict 失败 / dedup-strict 失败；2 = 参数或文件错误。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DATASETS_ROOT = BASE_DIR.parent / "datasets"
SAMPLES_DIR = BASE_DIR / "samples" / "v2"

CATEGORIES = [f"T{i}" for i in range(1, 10)]
DOMAINS = [f"D{i}" for i in range(1, 9)]
FORMATS = ["pdf", "docx", "xlsx", "md"]
CHAT_MODES = ["chat", "query"]
DIFFICULTIES = ["easy", "medium", "hard"]
NEGATIVE_TYPES = ["absolute", "near_miss", "temporal", "entity_absent", "out_of_scope"]
ROBUSTNESS_SCENARIOS = ["noise", "near_miss", "conflict", "false_premise", "missing", "long_context"]
VARIANT_TYPES = ["normal"] + ROBUSTNESS_SCENARIOS
EXPECTED_BEHAVIORS = ["answer", "refuse", "correct_premise", "flag_conflict"]
SCENARIO_BEHAVIOR = {
    "noise": "answer",
    "near_miss": "answer",
    "conflict": "flag_conflict",
    "false_premise": "correct_premise",
    "missing": "refuse",
    "long_context": "answer",
    "normal": "answer",
}
PROVENANCE_FIELDS = [
    "source_sha256",
    "doc_version",
    "annotation_version",
    "dataset_version",
    "chunk_config",
    "embedding_model",
    "reranker_model",
]
VERSION_CONTEXT_FIELDS = ["doc_version", "effective_date", "publish_date", "supersedes", "question_time_scope"]

BASE_REQUIRED = [
    "id",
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
    "provenance",
    "created_by",
    "reviewed_by",
]
ALLOWED_FIELDS = set(BASE_REQUIRED) | {
    "category",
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
    "robustness",
    "must_cite",
    "notes",
}

CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
NUM_RE = re.compile(r"\d+(?:\.\d+)?")
DATE_RE = re.compile(r"^\d{4}(-\d{2}){0,2}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class Issue:
    """一条校验问题。severity 为 ERROR 或 WARN；reviewed 表示 WARN 已被白名单复核。"""

    def __init__(
        self,
        severity: str,
        rule: str,
        message: str,
        path: Path | None,
        line: int,
        qid: str = "-",
        numbers: list[str] | None = None,
    ):
        self.severity = severity
        self.rule = rule
        self.message = message
        self.path = path
        self.line = line
        self.qid = qid
        self.numbers = numbers or []
        self.reviewed = False

    def render(self) -> str:
        label = "WARN-REVIEWED" if self.severity == "WARN" and self.reviewed else self.severity
        location = f"{self.path}:{self.line}" if self.path else "reproducibility"
        return f"[{label}] {location} id={self.qid} rule={self.rule} :: {self.message}"


class CorpusIndex:
    """按 corpus_id 加载 chunk 台账与语料指纹。"""

    def __init__(self, datasets_root: Path):
        self.datasets_root = Path(datasets_root)
        self.cache: dict[str, dict | None] = {}

    def get(self, corpus_id: str) -> dict | None:
        if corpus_id in self.cache:
            return self.cache[corpus_id]
        corpus_dir = self.datasets_root / corpus_id
        chunks_path = corpus_dir / "chunks.jsonl"
        if not chunks_path.exists():
            self.cache[corpus_id] = None
            return None
        chunks: dict[str, dict] = {}
        docs: dict[str, dict] = {}
        with chunks_path.open("r", encoding="utf-8") as fh:
            for raw in fh:
                raw = raw.strip()
                if not raw:
                    continue
                row = json.loads(raw)
                chunks[row["chunk_id"]] = row
                doc_id = row["corpus_doc_id"]
                if doc_id not in docs:
                    docs[doc_id] = {
                        "domain": row.get("domain"),
                        "sub_domain": row.get("sub_domain"),
                        "format": row.get("format"),
                        "title": row.get("doc_title", ""),
                    }
        fingerprint = None
        fingerprint_path = corpus_dir / "corpus-fingerprint.json"
        if fingerprint_path.exists():
            fingerprint = json.loads(fingerprint_path.read_text(encoding="utf-8"))
        self.cache[corpus_id] = {"chunks": chunks, "docs": docs, "fingerprint": fingerprint}
        return self.cache[corpus_id]


def normalize_text(text: str) -> str:
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", text.lower())


def char_ngrams(text: str, n: int = 3) -> set[str]:
    normalized = normalize_text(text)
    if len(normalized) < n:
        return set()
    return {normalized[i : i + n] for i in range(len(normalized) - n + 1)}


def longest_cjk_common_substring(a: str, b: str) -> int:
    """返回两段文本在中文连续片段之间的最长公共子串长度。"""
    best = 0
    for run_a in CJK_RE.findall(a):
        for run_b in CJK_RE.findall(b):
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


def leak_metrics(question: str, targets: list[tuple[str, str]]) -> tuple[float, str, int, str]:
    q_grams = char_ngrams(question)
    max_cov = 0.0
    max_cov_source = ""
    max_lcs = 0
    max_lcs_source = ""
    for source_name, text in targets:
        if not isinstance(text, str) or not text.strip():
            continue
        grams = char_ngrams(text)
        if q_grams and grams:
            cov = len(q_grams & grams) / len(q_grams)
            if cov > max_cov:
                max_cov = cov
                max_cov_source = source_name
        lcs = longest_cjk_common_substring(question, text)
        if lcs > max_lcs:
            max_lcs = lcs
            max_lcs_source = source_name
    return max_cov, max_cov_source, max_lcs, max_lcs_source


def validate_history(history: object, require_rounds: bool = False) -> list[str]:
    errors: list[str] = []
    if not isinstance(history, list):
        return ["history 必须是数组"]
    if len(history) < 4 and require_rounds:
        errors.append("history 至少需要 2 轮（4 条消息）")
    if len(history) % 2 != 0:
        errors.append("history 消息数必须为偶数（user/assistant 成对）")
    expected_role = "user"
    for idx, message in enumerate(history):
        if not isinstance(message, dict):
            errors.append(f"history[{idx}] 必须是对象")
            continue
        role = message.get("role")
        content = message.get("content")
        if role != expected_role:
            errors.append(f"history[{idx}].role 应为 {expected_role}，实际为 {role!r}")
        if not isinstance(content, str) or not content.strip():
            errors.append(f"history[{idx}].content 必须为非空字符串")
        expected_role = "assistant" if expected_role == "user" else "user"
    if history and isinstance(history[-1], dict) and history[-1].get("role") != "assistant":
        errors.append("history 最后一条必须是 assistant（当前 question 才是新的 user 轮）")
    if require_rounds and len(history) > 6:
        errors.append("history 超过 3 轮（6 条消息）")
    return errors


def load_reviewed_warnings(path: Path | None) -> dict[tuple[str, str], dict]:
    if path is None or not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    allowlist: dict[tuple[str, str], dict] = {}
    for entry in data.get("entries", []):
        rule = entry.get("rule")
        qid = entry.get("id")
        if not rule or not qid:
            continue
        allowlist[(rule, qid)] = {"numbers": set(entry.get("numbers") or []), "reason": entry.get("reason", "")}
    return allowlist


def composite_source_sha256(doc_ids: list[str], per_file: dict[str, str]) -> str:
    hashes = [per_file[doc_id] for doc_id in sorted(doc_ids) if doc_id in per_file]
    if not hashes:
        return ""
    if len(hashes) == 1:
        return hashes[0]
    return hashlib.sha256("|".join(hashes).encode("utf-8")).hexdigest()


class Validator:
    def __init__(
        self,
        datasets_root: Path,
        leak_ngram: float = 0.85,
        leak_warn_ngram: float = 0.70,
        leak_lcs: int = 12,
        max_gold_chunks: int = 6,
        allowlist_path: Path | None = None,
        base_question_ids: set[str] | None = None,
    ):
        self.corpus_index = CorpusIndex(datasets_root)
        self.leak_ngram = leak_ngram
        self.leak_warn_ngram = leak_warn_ngram
        self.leak_lcs = leak_lcs
        self.max_gold_chunks = max_gold_chunks
        self.allowlist = load_reviewed_warnings(allowlist_path)
        self.seen_ids: dict[str, str] = {}
        self.base_question_ids = base_question_ids

    def validate_file(self, path: Path) -> tuple[list[Issue], int]:
        issues: list[Issue] = []
        count = 0
        with path.open("r", encoding="utf-8") as fh:
            for lineno, raw in enumerate(fh, 1):
                raw = raw.strip()
                if not raw:
                    continue
                count += 1
                try:
                    question = json.loads(raw)
                except json.JSONDecodeError as exc:
                    issues.append(Issue("ERROR", "invalid_json", f"JSON 解析失败：{exc}", path, lineno))
                    continue
                if not isinstance(question, dict):
                    issues.append(Issue("ERROR", "not_object", "每一行必须是 JSON 对象", path, lineno))
                    continue
                issues.extend(self.validate_question(question, path, lineno))
        return issues, count

    def validate_question(self, q: dict, path: Path, lineno: int) -> list[Issue]:
        issues: list[Issue] = []
        qid = str(q.get("id", "-"))

        def add(severity: str, rule: str, message: str, numbers: list[str] | None = None) -> None:
            issues.append(Issue(severity, rule, message, path, lineno, qid, numbers=numbers))

        # 1) 未知字段与必填字段
        for field in q:
            if field not in ALLOWED_FIELDS:
                add("ERROR", "unknown_field", f"未知字段 {field!r}（Schema v2 未定义）")
        for field in BASE_REQUIRED:
            if field not in q:
                add("ERROR", "missing_field", f"缺少必填字段 {field!r}")

        if not isinstance(q.get("id"), str) or not q["id"].strip():
            add("ERROR", "empty_field", "id 必须为非空字符串")
        else:
            if re.search(r"\s", q["id"]):
                add("ERROR", "invalid_id", "id 不得包含空白字符")
            if q["id"] in self.seen_ids:
                add("ERROR", "duplicate_id", f"id 与 {self.seen_ids[q['id']]} 重复")
            else:
                self.seen_ids[q["id"]] = f"{path}:{lineno}"

        # 2) 基础枚举与类型
        primary_task = q.get("primary_task")
        if primary_task not in CATEGORIES:
            add("ERROR", "invalid_enum", f"primary_task 必须是 T1–T9，实际为 {primary_task!r}")
        if "category" in q and q.get("category") != primary_task:
            add("ERROR", "primary_task_category_mismatch", f"category={q.get('category')!r} 与 primary_task={primary_task!r} 不一致")
        domain = q.get("domain")
        if domain not in DOMAINS:
            add("ERROR", "invalid_enum", f"domain 必须是 D1–D8，实际为 {domain!r}")
        if q.get("format") not in FORMATS:
            add("ERROR", "invalid_enum", f"format 必须是 {FORMATS}，实际为 {q.get('format')!r}")
        if q.get("chat_mode") not in CHAT_MODES:
            add("ERROR", "invalid_enum", f"chat_mode 必须是 {CHAT_MODES}，实际为 {q.get('chat_mode')!r}")
        if q.get("difficulty") not in DIFFICULTIES:
            add("ERROR", "invalid_enum", f"difficulty 必须是 {DIFFICULTIES}，实际为 {q.get('difficulty')!r}")
        if not isinstance(q.get("answerable"), bool):
            add("ERROR", "invalid_type", "answerable 必须是布尔值")
        if not isinstance(q.get("version_sensitive"), bool):
            add("ERROR", "invalid_type", "version_sensitive 必须是布尔值")
        if "must_cite" in q and not isinstance(q["must_cite"], bool):
            add("ERROR", "invalid_type", "must_cite 必须是布尔值")
        if "notes" in q and not isinstance(q["notes"], str):
            add("ERROR", "invalid_type", "notes 必须是字符串")
        if "secondary_tags" in q:
            tags = q["secondary_tags"]
            if not isinstance(tags, list) or any(not isinstance(tag, str) or not tag.strip() for tag in tags):
                add("ERROR", "invalid_type", "secondary_tags 必须是非空字符串数组")

        for field in ("question", "expected_answer", "sub_domain", "source_corpus_id", "created_by", "reviewed_by"):
            value = q.get(field)
            if not isinstance(value, str) or not value.strip():
                add("ERROR", "empty_field", f"{field} 必须为非空字符串")

        if isinstance(q.get("sub_domain"), str) and isinstance(domain, str) and not q["sub_domain"].startswith(f"{domain}."):
            add("ERROR", "sub_domain_prefix", f"sub_domain 必须以 {domain}. 开头，实际为 {q['sub_domain']!r}")

        # 3) 数组字段与答案
        key_facts = q.get("key_facts")
        if not isinstance(key_facts, list) or any(not isinstance(item, str) or not item.strip() for item in key_facts):
            add("ERROR", "invalid_type", "key_facts 必须是非空字符串数组")
            key_facts = []

        gold_doc_ids = q.get("gold_doc_ids")
        if not isinstance(gold_doc_ids, list) or any(not isinstance(item, str) or not item.strip() for item in gold_doc_ids):
            add("ERROR", "invalid_type", "gold_doc_ids 必须是字符串数组")
            gold_doc_ids = []
        primary_gold = q.get("primary_gold_chunk_ids", [])
        if not isinstance(primary_gold, list) or any(not isinstance(item, str) or not item.strip() for item in primary_gold):
            add("ERROR", "invalid_type", "primary_gold_chunk_ids 必须是字符串数组")
            primary_gold = []
        alternative_gold = q.get("alternative_gold_chunk_ids", [])
        if not isinstance(alternative_gold, list) or any(not isinstance(item, str) or not item.strip() for item in alternative_gold):
            add("ERROR", "invalid_type", "alternative_gold_chunk_ids 必须是字符串数组")
            alternative_gold = []
        union_gold = q.get("gold_chunk_ids")
        if union_gold is not None and (
            not isinstance(union_gold, list) or any(not isinstance(item, str) or not item.strip() for item in union_gold)
        ):
            add("ERROR", "invalid_type", "gold_chunk_ids 必须是字符串数组")
            union_gold = None
        distractor_chunk_ids = q.get("distractor_chunk_ids")
        if distractor_chunk_ids is not None:
            if not isinstance(distractor_chunk_ids, list) or any(
                not isinstance(item, str) or not item.strip() for item in distractor_chunk_ids
            ):
                add("ERROR", "invalid_type", "distractor_chunk_ids 必须是字符串数组")
                distractor_chunk_ids = []
            elif not distractor_chunk_ids:
                add("ERROR", "invalid_type", "distractor_chunk_ids 不能为空数组")

        # 4) Robustness 对象（先解析，answerable 规则依赖它）
        robustness = q.get("robustness")
        is_robustness = robustness is not None
        rob_variant = ""
        if is_robustness:
            if not isinstance(robustness, dict):
                add("ERROR", "robustness_invalid", "robustness 必须是对象")
                robustness = {}
            rob_variant = robustness.get("variant_type", "")
            required_rob_fields = ["scenario", "base_question_id", "variant_type", "expected_behavior", "perturbation"]
            for field in required_rob_fields:
                if field not in robustness:
                    add("ERROR", "robustness_invalid", f"robustness 缺少字段 {field!r}")
            extra_keys = set(robustness) - set(required_rob_fields) - {"false_premise", "conflict_sources"}
            if extra_keys:
                add("ERROR", "robustness_invalid", f"robustness 存在未定义字段 {sorted(extra_keys)}")
            scenario = robustness.get("scenario")
            if scenario not in ROBUSTNESS_SCENARIOS:
                add("ERROR", "robustness_invalid_scenario", f"scenario 必须是 {ROBUSTNESS_SCENARIOS}，实际为 {scenario!r}")
            if rob_variant not in VARIANT_TYPES:
                add("ERROR", "robustness_invalid_variant_type", f"variant_type 必须是 {VARIANT_TYPES}，实际为 {rob_variant!r}")
            expected_behavior = robustness.get("expected_behavior")
            if expected_behavior not in EXPECTED_BEHAVIORS:
                add("ERROR", "robustness_invalid_expected_behavior", f"expected_behavior 必须是 {EXPECTED_BEHAVIORS}，实际为 {expected_behavior!r}")
            if not isinstance(robustness.get("base_question_id"), str) or not str(robustness.get("base_question_id", "")).strip():
                add("ERROR", "robustness_missing_base", "鲁棒性题必须提供非空 base_question_id")
            elif self.base_question_ids is not None and robustness["base_question_id"] not in self.base_question_ids:
                add("ERROR", "robustness_base_not_found", f"base_question_id {robustness['base_question_id']!r} 不在正式题集中")
            if not isinstance(robustness.get("perturbation"), str) or not robustness["perturbation"].strip():
                add("ERROR", "robustness_invalid", "perturbation 必须是非空字符串")
            if scenario in SCENARIO_BEHAVIOR and expected_behavior in EXPECTED_BEHAVIORS:
                if rob_variant == "normal":
                    if expected_behavior != "answer":
                        add("ERROR", "robustness_mapping_mismatch", "variant_type=normal 时 expected_behavior 必须为 answer")
                else:
                    if rob_variant != scenario:
                        add("ERROR", "robustness_mapping_mismatch", f"variant_type={rob_variant!r} 与 scenario={scenario!r} 不一致")
                    if expected_behavior != SCENARIO_BEHAVIOR[scenario]:
                        add("ERROR", "robustness_mapping_mismatch", f"scenario={scenario!r} 要求 expected_behavior={SCENARIO_BEHAVIOR[scenario]!r}")
            if scenario == "false_premise":
                false_premise = robustness.get("false_premise")
                if (
                    not isinstance(false_premise, dict)
                    or not isinstance(false_premise.get("wrong_fact"), str)
                    or not false_premise["wrong_fact"].strip()
                    or not isinstance(false_premise.get("correct_fact"), str)
                    or not false_premise["correct_fact"].strip()
                ):
                    add("ERROR", "robustness_missing_false_premise", "false_premise 场景必须提供 {wrong_fact, correct_fact} 且均非空")
            if scenario == "conflict":
                conflict_sources = robustness.get("conflict_sources")
                if not isinstance(conflict_sources, list) or len(conflict_sources) < 2:
                    add("ERROR", "robustness_missing_conflict_sources", "conflict 场景必须提供至少 2 个 conflict_sources")
                else:
                    for idx, source in enumerate(conflict_sources):
                        if (
                            not isinstance(source, dict)
                            or not isinstance(source.get("source"), str)
                            or not source["source"].strip()
                            or not isinstance(source.get("value"), str)
                            or not source["value"].strip()
                        ):
                            add("ERROR", "robustness_missing_conflict_sources", f"conflict_sources[{idx}] 必须包含非空 source/value")

        # 5) T7 / answerable / 非 T7 字段
        is_missing_robustness = is_robustness and rob_variant == "missing"
        negative_type = q.get("negative_type")
        unanswerable_reason = q.get("unanswerable_reason")
        answerable = q.get("answerable")
        if is_missing_robustness:
            if answerable is not False:
                add("ERROR", "robustness_answerable", "鲁棒性 missing 场景的 answerable 必须为 false")
        elif is_robustness:
            if answerable is not True:
                add("ERROR", "robustness_answerable", "非 missing 的鲁棒性题 answerable 必须为 true")
        elif primary_task == "T7":
            if answerable is True:
                add("ERROR", "t7_answerable", "T7 的 answerable 必须为 false")
        elif primary_task in CATEGORIES and answerable is not True:
            add("ERROR", "non_t7_answerable", "非 T7 题目的 answerable 必须为 true")

        if primary_task == "T7" and not is_robustness:
            if gold_doc_ids or primary_gold or alternative_gold or (union_gold or []):
                add("ERROR", "t7_gold_present", "T7 不应标注 gold_doc_ids / gold chunk（必须为空）")
            if negative_type not in NEGATIVE_TYPES:
                add("ERROR", "t7_missing_negative_type", f"T7 的 negative_type 必须是 {NEGATIVE_TYPES} 之一")
            if not isinstance(unanswerable_reason, str) or not unanswerable_reason.strip():
                add("ERROR", "t7_missing_reason", "T7 必须填写非空 unanswerable_reason")
        elif not is_robustness:
            if negative_type not in (None, ""):
                add("ERROR", "negative_type_on_non_t7", "negative_type 仅允许用于 T7")
            if unanswerable_reason not in (None, ""):
                add("ERROR", "unanswerable_reason_on_non_t7", "unanswerable_reason 仅允许用于 T7")

        if primary_task != "T7" and not is_missing_robustness and primary_task in CATEGORIES:
            if not key_facts:
                add("ERROR", "empty_key_facts", "非 T7 题目的 key_facts 至少需要 1 条")
            if not gold_doc_ids:
                add("ERROR", "missing_gold_doc", "非 T7 题目必须至少标注 1 个 gold_doc_id")
            if not primary_gold:
                add("ERROR", "missing_primary_gold", "非 T7 题目必须至少标注 1 个 primary_gold_chunk_id")

        # 6) gold 并集与上限
        expected_union = set(primary_gold) | set(alternative_gold)
        if union_gold is not None:
            if set(union_gold) != expected_union:
                add("ERROR", "gold_union_mismatch", f"gold_chunk_ids 与 primary∪alternative 不一致：{sorted(set(union_gold))} vs {sorted(expected_union)}")
        if len(expected_union) > self.max_gold_chunks:
            add("ERROR", "gold_chunk_too_many", f"primary+alternative 超过硬上限 {self.max_gold_chunks}（当前 {len(expected_union)}）")
        elif len(expected_union) > 3 and primary_task not in ("T3", "T5"):
            add("WARN", "gold_chunk_count_high", f"{primary_task} 标注了 {len(expected_union)} 个 gold chunk，超出默认 1–3 口径")

        # 7) Evidence Groups
        evidence_groups = q.get("evidence_groups", [])
        if evidence_groups is None:
            evidence_groups = []
        if not isinstance(evidence_groups, list):
            add("ERROR", "evidence_group_invalid", "evidence_groups 必须是数组")
            evidence_groups = []
        if isinstance(primary_task, str) and primary_task not in ("T3", "T5") and evidence_groups:
            add("ERROR", "evidence_groups_on_non_t3_t5", "仅 T3/T5 允许填写 evidence_groups")
        if primary_task == "T3" and not evidence_groups and not is_robustness:
            add("ERROR", "t3_missing_evidence_groups", "T3 必须至少提供 1 个 evidence_group")
        group_ids: set[str] = set()
        for idx, group in enumerate(evidence_groups):
            if not isinstance(group, dict):
                add("ERROR", "evidence_group_invalid", f"evidence_groups[{idx}] 必须是对象")
                continue
            extra = set(group) - {"group_id", "role", "chunk_ids", "required"}
            if extra:
                add("ERROR", "evidence_group_invalid", f"evidence_groups[{idx}] 存在未定义字段 {sorted(extra)}")
            group_id = group.get("group_id")
            if not isinstance(group_id, str) or not group_id.strip():
                add("ERROR", "evidence_group_invalid", f"evidence_groups[{idx}].group_id 必须为非空字符串")
            elif group_id in group_ids:
                add("ERROR", "evidence_group_duplicate_id", f"group_id {group_id!r} 重复")
            else:
                group_ids.add(group_id)
            if group.get("role") not in ("alternative", "complementary"):
                add("ERROR", "evidence_group_invalid", f"evidence_groups[{idx}].role 必须是 alternative 或 complementary")
            if not isinstance(group.get("required"), bool):
                add("ERROR", "evidence_group_invalid", f"evidence_groups[{idx}].required 必须是布尔值")
            group_chunks = group.get("chunk_ids")
            if not isinstance(group_chunks, list) or not group_chunks or any(
                not isinstance(item, str) or not item.strip() for item in group_chunks
            ):
                add("ERROR", "evidence_group_invalid", f"evidence_groups[{idx}].chunk_ids 必须是非空字符串数组")
                continue
            for chunk_id in group_chunks:
                if chunk_id not in expected_union:
                    add("ERROR", "evidence_group_not_closed", f"evidence_groups[{idx}] 的 chunk {chunk_id!r} 不在 primary∪alternative 中")

        # 8) T8 distractor
        if primary_task == "T8":
            if not distractor_chunk_ids and not is_robustness:
                add("ERROR", "t8_missing_distractor", "T8 必须至少标注 1 个 distractor_chunk_id")
        elif "distractor_chunk_ids" in q:
            add("ERROR", "distractor_on_non_t8", "distractor_chunk_ids 仅允许用于 T8")

        # 9) T6 history
        history = q.get("history")
        if primary_task == "T6":
            if history is None:
                add("ERROR", "t6_missing_history", "T6 必须提供 history（前置对话历史）")
            else:
                for err in validate_history(history, require_rounds=True):
                    if "至少需要 2 轮" in err or "超过 3 轮" in err:
                        add("ERROR", "t6_history_rounds", err)
                    else:
                        add("ERROR", "t6_invalid_history", err)
                if isinstance(history, list) and len(history) > 6:
                    add("WARN", "history_too_long", "history 超过 3 轮（6 条消息）")
            if q.get("chat_mode") != "chat":
                add("WARN", "t6_chat_mode", "T6 多轮题建议使用 chat 模式执行")
        elif history is not None:
            for err in validate_history(history, require_rounds=False):
                add("ERROR", "t6_invalid_history", f"非 T6 题目携带的 history 结构非法：{err}")

        # 10) T9 version_context
        version_context = q.get("version_context")
        if primary_task == "T9":
            if q.get("version_sensitive") is not True:
                add("ERROR", "t9_not_version_sensitive", "T9 必须标记 version_sensitive=true")
            if version_context is None:
                add("ERROR", "t9_missing_version_context", "T9 必须填写 version_context 五字段")
            elif not isinstance(version_context, dict):
                add("ERROR", "t9_invalid_version_context", "version_context 必须是对象")
            else:
                extra = set(version_context) - set(VERSION_CONTEXT_FIELDS)
                missing = set(VERSION_CONTEXT_FIELDS) - set(version_context)
                if extra or missing:
                    add("ERROR", "t9_invalid_version_context", f"version_context 字段不完整：缺少 {sorted(missing)}，多余 {sorted(extra)}")
                for field in VERSION_CONTEXT_FIELDS:
                    value = version_context.get(field)
                    if not isinstance(value, str) or not value.strip():
                        add("ERROR", "t9_invalid_version_context", f"version_context.{field} 必须为非空字符串")
                for field in ("effective_date", "publish_date"):
                    value = version_context.get(field)
                    if isinstance(value, str) and value not in ("not-stated", "") and not DATE_RE.match(value):
                        add("ERROR", "t9_invalid_version_context", f"version_context.{field}={value!r} 不是 YYYY-MM-DD / YYYY-MM / not-stated")
        elif version_context is not None:
            add("ERROR", "version_context_on_non_t9", "version_context 仅允许用于 T9")

        # 11) Provenance
        provenance = q.get("provenance")
        if not isinstance(provenance, dict):
            add("ERROR", "provenance_missing", "provenance 必须是对象")
            provenance = {}
        else:
            missing = set(PROVENANCE_FIELDS) - set(provenance)
            extra = set(provenance) - set(PROVENANCE_FIELDS)
            if missing or extra:
                add("ERROR", "provenance_invalid", f"provenance 字段不完整：缺少 {sorted(missing)}，多余 {sorted(extra)}")
            for field in PROVENANCE_FIELDS:
                value = provenance.get(field)
                if not isinstance(value, str):
                    add("ERROR", "provenance_invalid", f"provenance.{field} 必须是字符串")
            source_sha = provenance.get("source_sha256", "")
            if not (is_missing_robustness or primary_task == "T7"):
                if not isinstance(source_sha, str) or not SHA256_RE.match(source_sha):
                    add("ERROR", "provenance_source_sha256_invalid", "非 T7 题的 provenance.source_sha256 必须是 64 位十六进制")

        # 12) Corpus 存在性与引用
        corpus_id = q.get("source_corpus_id")
        corpus = None
        if isinstance(corpus_id, str) and corpus_id.strip() and primary_task in CATEGORIES:
            corpus = self.corpus_index.get(corpus_id)
            if corpus is None:
                add("ERROR", "corpus_not_found", f"找不到语料数据集 evals/datasets/{corpus_id}/chunks.jsonl")
            else:
                docs: dict = corpus["docs"]
                chunks: dict = corpus["chunks"]
                for doc_id in gold_doc_ids:
                    if doc_id not in docs:
                        add("ERROR", "unknown_gold_doc", f"gold_doc_id {doc_id!r} 不在 chunk 台账中")
                for chunk_id in primary_gold + alternative_gold:
                    chunk = chunks.get(chunk_id)
                    if chunk is None:
                        add("ERROR", "unknown_gold_chunk", f"gold_chunk_id {chunk_id!r} 不在 chunk 台账中")
                        continue
                    if chunk["corpus_doc_id"] not in gold_doc_ids:
                        add("ERROR", "gold_doc_chunk_mismatch", f"gold_chunk {chunk_id!r} 属于 {chunk['corpus_doc_id']}，不在 gold_doc_ids 中")
                for group in evidence_groups if isinstance(evidence_groups, list) else []:
                    if not isinstance(group, dict):
                        continue
                    for chunk_id in group.get("chunk_ids", []):
                        if chunk_id not in chunks:
                            add("ERROR", "evidence_group_unknown_chunk", f"证据组 chunk {chunk_id!r} 不存在于 chunk 台账")
                for chunk_id in distractor_chunk_ids or []:
                    if chunk_id not in chunks:
                        add("ERROR", "unknown_distractor_chunk", f"distractor_chunk_id {chunk_id!r} 不在 chunk 台账中")
                overlap = set(distractor_chunk_ids or []) & expected_union
                if overlap:
                    add("ERROR", "distractor_overlap_gold", f"distractor 与 gold 重叠：{sorted(overlap)}")
                gold_formats = {docs[doc_id].get("format") for doc_id in gold_doc_ids if doc_id in docs}
                if len(gold_formats) == 1 and q.get("format") not in gold_formats:
                    add("WARN", "format_mismatch", f"format={q.get('format')!r} 与 gold 文档格式 {gold_formats} 不一致")
                gold_domains = {docs[doc_id].get("domain") for doc_id in gold_doc_ids if doc_id in docs}
                if gold_domains and gold_domains != {domain}:
                    add("WARN", "domain_mismatch", f"gold 文档领域 {sorted(gold_domains)} 与题目 domain={domain} 不一致")
                # provenance.source_sha256 与语料指纹核对
                fingerprint = corpus.get("fingerprint")
                if fingerprint and isinstance(source_sha, str) and source_sha and gold_doc_ids:
                    per_file = {item["id"]: item["sha256"] for item in fingerprint.get("files", {}).get("per_file", [])}
                    expected_sha = composite_source_sha256(gold_doc_ids, per_file)
                    if expected_sha and source_sha != expected_sha:
                        add("ERROR", "provenance_source_sha256_mismatch", f"provenance.source_sha256 与语料指纹不一致（期望 {expected_sha[:12]}…）")

        # 13) 答案泄漏检测
        question_text = q.get("question")
        expected_answer = q.get("expected_answer")
        if isinstance(question_text, str) and isinstance(expected_answer, str):
            targets: list[tuple[str, str]] = [("expected_answer", expected_answer)]
            targets.extend((f"key_facts[{idx}]", fact) for idx, fact in enumerate(key_facts))
            cov, cov_source, lcs, lcs_source = leak_metrics(question_text, targets)
            if cov >= self.leak_ngram:
                add("ERROR", "answer_leak_ngram", f"问题与 {cov_source} 的字符 3-gram 覆盖率 {cov:.2f} ≥ {self.leak_ngram:.2f}，疑似答案泄漏")
            elif cov >= self.leak_warn_ngram:
                add("WARN", "answer_overlap_high", f"问题与 {cov_source} 的字符 3-gram 覆盖率 {cov:.2f} ≥ {self.leak_warn_ngram:.2f}，建议人工复核")
            if lcs >= self.leak_lcs:
                add("ERROR", "answer_leak_substring", f"问题与 {lcs_source} 存在 {lcs} 个汉字的连续公共子串（阈值 {self.leak_lcs}），疑似抄写答案")
            answer_numbers: set[str] = set()
            for _, text in targets:
                answer_numbers.update(n for n in NUM_RE.findall(text) if len(n) >= 2 or "." in n)
            question_numbers = {n for n in NUM_RE.findall(question_text) if len(n) >= 2 or "." in n}
            shared_numbers = sorted(answer_numbers & question_numbers)
            if shared_numbers:
                add("WARN", "answer_number_in_question", f"问题中出现答案数值 {shared_numbers}，请人工确认未泄漏答案", numbers=shared_numbers)

        # 14) 已复核 WARN 白名单
        for issue in issues:
            if issue.severity != "WARN":
                continue
            entry = self.allowlist.get((issue.rule, issue.qid))
            if entry is None:
                continue
            if entry["numbers"]:
                if not issue.numbers or not set(issue.numbers).issubset(entry["numbers"]):
                    continue
            issue.reviewed = True

        return issues

    def validate_files(self, files: list[Path]) -> tuple[list[Issue], int]:
        all_issues: list[Issue] = []
        total = 0
        for path in files:
            issues, count = self.validate_file(path)
            all_issues.extend(issues)
            total += count
        return all_issues, total


def print_report(issues: list[Issue], total: int, files: list[Path]) -> None:
    for issue in issues:
        print(issue.render())
    errors = sum(1 for issue in issues if issue.severity == "ERROR")
    warnings = sum(1 for issue in issues if issue.severity == "WARN")
    reviewed = sum(1 for issue in issues if issue.severity == "WARN" and issue.reviewed)
    print("-" * 80)
    print(f"files={len(files)} questions={total} errors={errors} warnings={warnings} reviewed_warnings={reviewed}")
    if errors:
        print("结果：失败（存在 ERROR）")
    else:
        print("结果：通过（无 ERROR）")
    if warnings:
        print(f"WARN 复核：已复核 {reviewed} 条，未复核 {warnings - reviewed} 条")


def load_records(files: list[Path]) -> list[dict]:
    records: list[dict] = []
    for path in files:
        with path.open("r", encoding="utf-8") as fh:
            for raw in fh:
                if raw.strip():
                    try:
                        records.append(json.loads(raw))
                    except json.JSONDecodeError:
                        pass
    return records


def build_dedup_report(records: list[dict]) -> dict:
    formal = [r for r in records if not isinstance(r.get("robustness"), dict)]
    question_pairs = {"error": [], "warn": []}
    by_domain: dict[str, list[dict]] = defaultdict(list)
    for record in formal:
        by_domain[record.get("domain", "")].append(record)
    for domain, items in by_domain.items():
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                a, b = items[i], items[j]
                grams_a = char_ngrams(a.get("question", ""))
                grams_b = char_ngrams(b.get("question", ""))
                if not grams_a or not grams_b:
                    continue
                union = grams_a | grams_b
                jaccard = len(grams_a & grams_b) / len(union) if union else 0
                entry = {
                    "a": a.get("id"),
                    "b": b.get("id"),
                    "domain": domain,
                    "jaccard": round(jaccard, 3),
                    "lcs": longest_cjk_common_substring(a.get("question", ""), b.get("question", "")),
                }
                if jaccard >= 0.90 or entry["lcs"] >= 20:
                    question_pairs["error"].append(entry)
                elif jaccard >= 0.80:
                    question_pairs["warn"].append(entry)

    duplicate_answers = {"error": [], "warn": []}
    for i in range(len(formal)):
        for j in range(i + 1, len(formal)):
            a, b = formal[i], formal[j]
            norm_a = normalize_text(a.get("expected_answer", ""))
            norm_b = normalize_text(b.get("expected_answer", ""))
            if not norm_a or not norm_b:
                continue
            if norm_a == norm_b:
                duplicate_answers["error"].append({"a": a.get("id"), "b": b.get("id")})
                continue
            grams_a = char_ngrams(a.get("expected_answer", ""))
            grams_b = char_ngrams(b.get("expected_answer", ""))
            union = grams_a | grams_b
            jaccard = len(grams_a & grams_b) / len(union) if union else 0
            if jaccard >= 0.90:
                duplicate_answers["warn"].append({"a": a.get("id"), "b": b.get("id"), "jaccard": round(jaccard, 3)})

    doc_reuse: dict[str, list[str]] = defaultdict(list)
    for record in formal:
        for doc_id in record.get("gold_doc_ids", []):
            doc_reuse[doc_id].append(record.get("id"))
    gold_reuse = {"error": [], "warn": []}
    for doc_id, qids in sorted(doc_reuse.items()):
        if len(qids) > 3:
            gold_reuse["error"].append({"doc_id": doc_id, "count": len(qids), "questions": qids})
        elif len(qids) > 2:
            gold_reuse["warn"].append({"doc_id": doc_id, "count": len(qids), "questions": qids})

    return {
        "summary": {
            "questions": len(formal),
            "near_duplicate_questions_error": len(question_pairs["error"]),
            "near_duplicate_questions_warn": len(question_pairs["warn"]),
            "duplicate_answers_error": len(duplicate_answers["error"]),
            "duplicate_answers_warn": len(duplicate_answers["warn"]),
            "gold_reuse_error_docs": len(gold_reuse["error"]),
            "gold_reuse_warn_docs": len(gold_reuse["warn"]),
        },
        "near_duplicate_questions": question_pairs,
        "duplicate_answers": duplicate_answers,
        "gold_reuse": gold_reuse,
    }


def suggest_alternatives(records: list[dict], corpus_index: CorpusIndex, threshold: float) -> dict:
    candidates = []
    possible_leakage = []
    annotation_contamination = []
    for record in records:
        if record.get("primary_task") == "T7" or record.get("answerable") is False:
            continue
        corpus = corpus_index.get(str(record.get("source_corpus_id", "")))
        if not corpus:
            continue
        gold = set(record.get("primary_gold_chunk_ids", [])) | set(record.get("alternative_gold_chunk_ids", []))
        answer_text = record.get("expected_answer", "")
        question_text = record.get("question", "")
        fact_texts = record.get("key_facts", [])
        answer_grams = char_ngrams(answer_text)
        question_grams = char_ngrams(question_text)
        if not answer_grams:
            continue
        gold_docs = set(record.get("gold_doc_ids", []))
        for chunk_id, chunk in corpus["chunks"].items():
            if chunk_id in gold or chunk.get("domain") != record.get("domain"):
                continue
            chunk_text = chunk.get("text", "")
            chunk_grams = char_ngrams(chunk_text)
            if not chunk_grams:
                continue
            coverage = len(answer_grams & chunk_grams) / len(answer_grams)
            if coverage < threshold:
                continue
            question_coverage = len(question_grams & chunk_grams) / len(question_grams) if question_grams else 0.0
            matched_facts = []
            for idx, fact in enumerate(fact_texts):
                fact_grams = char_ngrams(fact)
                if fact_grams and len(fact_grams & chunk_grams) / len(fact_grams) >= 0.80:
                    matched_facts.append(idx)
            lcs = longest_cjk_common_substring(answer_text, chunk_text)
            if lcs < 8 and not matched_facts:
                continue
            entry = {
                "question_id": record.get("id"),
                "chunk_id": chunk_id,
                "corpus_doc_id": chunk.get("corpus_doc_id"),
                "coverage": round(coverage, 3),
                "question_coverage": round(question_coverage, 3),
                "lcs": lcs,
                "matched_fact_indexes": matched_facts,
            }
            if question_coverage >= 0.85 and coverage >= 0.85:
                contamination = dict(entry)
                contamination["severity"] = "ERROR"
                contamination["reason"] = "同一 chunk 同时包含问题与答案文本，疑似标注/解析混入语料"
                annotation_contamination.append(contamination)
            elif coverage >= 0.95 and chunk.get("corpus_doc_id") not in gold_docs:
                entry["possible_leakage"] = True
                possible_leakage.append(entry)
            candidates.append(entry)
    return {
        "summary": {
            "questions": len(records),
            "candidates": len(candidates),
            "possible_leakage": len(possible_leakage),
            "annotation_contamination": len(annotation_contamination),
        },
        "candidates": candidates,
        "possible_leakage": possible_leakage,
        "annotation_contamination": annotation_contamination,
    }


def check_reproducibility(dataset_dir: Path, records: list[dict]) -> list[Issue]:
    issues: list[Issue] = []
    dataset_dir = dataset_dir.resolve()
    version_path = dataset_dir / "dataset-version.json"
    sha_path = dataset_dir / "source-sha256.json"
    required_version_fields = [
        "dataset_version",
        "qset_version",
        "annotation_version",
        "corpus_id",
        "corpus_root",
        "embedding_model",
        "reranker_model",
        "chunk_size",
        "chunk_overlap",
        "seed",
    ]
    if not version_path.exists():
        issues.append(Issue("ERROR", "reproducibility_dataset_version_missing", "缺少 dataset-version.json", None, 0))
        return issues
    version = json.loads(version_path.read_text(encoding="utf-8"))
    missing = [field for field in required_version_fields if field not in version]
    if missing:
        issues.append(Issue("ERROR", "reproducibility_dataset_version_invalid", f"dataset-version.json 缺少字段 {missing}", None, 0))
    source_ids = {record.get("source_corpus_id") for record in records}
    if version.get("corpus_id") not in source_ids:
        issues.append(Issue("ERROR", "reproducibility_corpus_id_mismatch", f"dataset-version.corpus_id={version.get('corpus_id')!r} 与题集 source_corpus_id={sorted(source_ids)} 不一致", None, 0))
    chunks_path = dataset_dir / "chunks.jsonl"
    if chunks_path.exists():
        chunk_count = sum(1 for line in chunks_path.open("r", encoding="utf-8") if line.strip())
        if "chunk_count" in version and version["chunk_count"] != chunk_count:
            issues.append(Issue("ERROR", "reproducibility_chunk_count_mismatch", f"dataset-version.chunk_count={version['chunk_count']} != chunks.jsonl {chunk_count}", None, 0))
        fingerprint_path = dataset_dir / "corpus-fingerprint.json"
        if fingerprint_path.exists():
            fingerprint = json.loads(fingerprint_path.read_text(encoding="utf-8"))
            chunking = fingerprint.get("chunking", {})
            if chunking.get("chunk_size") != version.get("chunk_size") or chunking.get("chunk_overlap") != version.get("chunk_overlap"):
                issues.append(Issue("ERROR", "reproducibility_chunk_config_mismatch", "dataset-version 的 chunk 参数与 corpus-fingerprint 不一致", None, 0))
    if not sha_path.exists():
        issues.append(Issue("ERROR", "reproducibility_source_sha256_missing", "缺少 source-sha256.json", None, 0))
        return issues
    sha_data = json.loads(sha_path.read_text(encoding="utf-8"))
    files = sha_data.get("files")
    if not isinstance(files, list) or not files:
        issues.append(Issue("ERROR", "reproducibility_source_sha256_invalid", "source-sha256.json 缺少 files 数组", None, 0))
        return issues
    corpus_root = (dataset_dir / str(version.get("corpus_root", "."))).resolve()
    checked = 0
    for entry in files:
        path_value = entry.get("path")
        expected = entry.get("sha256")
        if not path_value or not expected:
            issues.append(Issue("ERROR", "reproducibility_source_sha256_invalid", f"source-sha256 条目缺少 path/sha256：{entry}", None, 0))
            continue
        actual_path = (corpus_root / path_value).resolve()
        if not actual_path.exists():
            issues.append(Issue("ERROR", "reproducibility_source_sha256_missing_file", f"原始文件不存在：{actual_path}", None, 0))
            continue
        actual = hashlib.sha256(actual_path.read_bytes()).hexdigest()
        if actual != expected:
            issues.append(Issue("ERROR", "reproducibility_source_sha256_mismatch", f"{path_value} SHA-256 不一致（期望 {expected[:12]}…，实际 {actual[:12]}…）", None, 0))
        checked += 1
    if "expected_file_count" in sha_data and sha_data["expected_file_count"] != len(files):
        issues.append(Issue("ERROR", "reproducibility_source_sha256_invalid", "source-sha256 文件数与 expected_file_count 不一致", None, 0))
    print(f"可复现检查：已核对 {checked}/{len(files)} 个原始文件")
    return issues


INVALID_EXPECTATIONS = {
    "missing-primary-gold.jsonl": ("missing_primary_gold",),
    "evidence-group-not-closed.jsonl": ("evidence_group_not_closed",),
    "t9-missing-version-context.jsonl": ("t9_missing_version_context",),
    "t7-missing-reason.jsonl": ("t7_missing_reason",),
    "robustness-missing-base.jsonl": ("robustness_missing_base",),
    "answer-leak.jsonl": ("answer_leak_ngram", "answer_leak_substring"),
    "t6-missing-history.jsonl": ("t6_missing_history",),
    "duplicate-id.jsonl": ("duplicate_id",),
    "unknown-gold-chunk.jsonl": ("unknown_gold_chunk",),
    "t8-missing-distractor.jsonl": ("t8_missing_distractor",),
    "invalid-negative-type.jsonl": ("t7_missing_negative_type",),
    "gold-union-mismatch.jsonl": ("gold_union_mismatch",),
    "provenance-missing-field.jsonl": ("provenance_invalid",),
    "robustness-mapping-mismatch.jsonl": ("robustness_mapping_mismatch",),
}


def run_self_test(datasets_root: Path) -> int:
    failures: list[str] = []
    base_questions = load_records(sorted((datasets_root / "corpus-small-0e483c54a04d" / "qset-v2-pilot").glob("*/*.jsonl")))
    base_ids = {record.get("id") for record in base_questions}

    valid_files = [
        SAMPLES_DIR / "valid-all-types.jsonl",
        SAMPLES_DIR / "valid-robustness.jsonl",
        SAMPLES_DIR / "valid-t7-negative-types.jsonl",
    ]
    print("== self-test 1/2：v2 合法样例必须全部通过 ==")
    for valid_path in valid_files:
        validator = Validator(datasets_root, base_question_ids=base_ids)
        issues, count = validator.validate_file(valid_path)
        print_report(issues, count, [valid_path])
        error_issues = [issue for issue in issues if issue.severity == "ERROR"]
        if error_issues:
            failures.append(f"{valid_path.name} 存在 ERROR")
    categories = set()
    for raw in (SAMPLES_DIR / "valid-all-types.jsonl").open("r", encoding="utf-8"):
        if raw.strip():
            categories.add(json.loads(raw).get("primary_task"))
    missing_categories = [cat for cat in CATEGORIES if cat not in categories]
    if missing_categories:
        failures.append(f"valid-all-types 未覆盖题型：{missing_categories}")
    t7_negative_types = {
        json.loads(raw).get("negative_type")
        for raw in (SAMPLES_DIR / "valid-t7-negative-types.jsonl").open("r", encoding="utf-8")
        if raw.strip()
    }
    missing_negative_types = [item for item in NEGATIVE_TYPES if item not in t7_negative_types]
    if missing_negative_types:
        failures.append(f"valid-t7-negative-types 未覆盖类型：{missing_negative_types}")
    robustness_scenarios = set()
    for raw in (SAMPLES_DIR / "valid-robustness.jsonl").open("r", encoding="utf-8"):
        if raw.strip():
            robustness_scenarios.add(json.loads(raw).get("robustness", {}).get("scenario"))
    missing_scenarios = [scenario for scenario in ROBUSTNESS_SCENARIOS if scenario not in robustness_scenarios]
    if missing_scenarios:
        failures.append(f"valid-robustness 未覆盖场景：{missing_scenarios}")

    print("\n== self-test 2/2：非法反例必须命中预期规则 ==")
    invalid_dir = SAMPLES_DIR / "invalid"
    invalid_files = sorted(invalid_dir.glob("*.jsonl"))
    if not invalid_files:
        failures.append("未找到 v2 invalid 反例文件")
    for path in invalid_files:
        expected = INVALID_EXPECTATIONS.get(path.name)
        validator = Validator(datasets_root, base_question_ids=base_ids)
        issues, _ = validator.validate_file(path)
        error_rules = {issue.rule for issue in issues if issue.severity == "ERROR"}
        if expected is None:
            failures.append(f"{path.name}: 未在 INVALID_EXPECTATIONS 中登记预期规则")
            print(f"[FAIL] {path.name}: 未登记预期规则")
            continue
        matched = error_rules & set(expected)
        if matched:
            print(f"[OK] {path.name}: 命中 {sorted(matched)}")
        else:
            failures.append(f"{path.name}: 期望 {expected}，实际 ERROR 规则 {sorted(error_rules)}")
            print(f"[FAIL] {path.name}: 期望 {expected}，实际 ERROR 规则 {sorted(error_rules)}")

    print("-" * 80)
    if failures:
        print("self-test: FAIL")
        for item in failures:
            print(f"  - {item}")
        return 1
    print("self-test: PASS")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="题集 JSONL Schema v2 校验工具（P3）")
    parser.add_argument("files", nargs="*", type=Path, help="待校验的 JSONL 文件（可多个）")
    parser.add_argument("--datasets-root", type=Path, default=DEFAULT_DATASETS_ROOT, help="数据集根目录（默认 evals/datasets）")
    parser.add_argument("--base-questions", nargs="*", type=Path, default=None, help="正式题 JSONL，用于鲁棒性 base_question_id 存在性校验")
    parser.add_argument("--leak-ngram", type=float, default=0.85)
    parser.add_argument("--leak-warn-ngram", type=float, default=0.70)
    parser.add_argument("--leak-lcs", type=int, default=12)
    parser.add_argument("--max-gold-chunks", type=int, default=6)
    parser.add_argument("--allowlist", type=Path, default=BASE_DIR / "reviewed-warnings.json")
    parser.add_argument("--strict", action="store_true", help="把未复核 WARN 也视为失败")
    parser.add_argument("--suggest-alternatives", action="store_true", help="输出候选 Alternative Gold 报告")
    parser.add_argument("--suggest-threshold", type=float, default=0.60, help="候选 Alternative 的答案 3-gram 覆盖率阈值")
    parser.add_argument("--suggest-report", type=Path, default=None, help="候选 Alternative 报告输出路径（JSON）")
    parser.add_argument("--dedup-report", type=Path, default=None, help="去重报告输出路径（JSON）")
    parser.add_argument("--dedup-strict", action="store_true", help="去重发现 ERROR 级近重复时返回失败")
    parser.add_argument("--check-reproducibility", action="store_true", help="检查 dataset-version.json 与 source-sha256.json")
    parser.add_argument("--dataset-dir", type=Path, default=None, help="配合 --check-reproducibility 的数据集目录")
    parser.add_argument("--self-test", action="store_true", help="运行 v2 合法样例与非法反例自测")
    args = parser.parse_args()

    if args.self_test:
        return run_self_test(args.datasets_root.resolve())

    if not args.files:
        parser.print_help()
        return 2
    missing_files = [str(path) for path in args.files if not path.exists()]
    if missing_files:
        print(f"文件不存在：{missing_files}", file=sys.stderr)
        return 2

    base_ids = None
    if args.base_questions:
        base_records = load_records(args.base_questions)
        base_ids = {record.get("id") for record in base_records}

    validator = Validator(
        args.datasets_root.resolve(),
        leak_ngram=args.leak_ngram,
        leak_warn_ngram=args.leak_warn_ngram,
        leak_lcs=args.leak_lcs,
        max_gold_chunks=args.max_gold_chunks,
        allowlist_path=args.allowlist.resolve(),
        base_question_ids=base_ids,
    )
    issues, total = validator.validate_files(args.files)
    print_report(issues, total, args.files)

    if args.dedup_report:
        records = load_records(args.files)
        report = build_dedup_report(records)
        args.dedup_report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"去重报告：{args.dedup_report} -> {report['summary']}")
        if args.dedup_strict and report["summary"]["near_duplicate_questions_error"] + report["summary"]["duplicate_answers_error"]:
            print("去重严格模式：存在 ERROR 级重复")
            return 1

    suggest_failed = False
    if args.suggest_alternatives:
        records = load_records(args.files)
        report = suggest_alternatives(records, validator.corpus_index, args.suggest_threshold)
        if args.suggest_report:
            args.suggest_report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(f"候选 Alternative 报告：{args.suggest_report} -> {report['summary']}")
        else:
            print(json.dumps(report["summary"], ensure_ascii=False))
            for entry in report["candidates"]:
                print(f"  candidate: {entry}")
        if report["annotation_contamination"]:
            print(f"候选扫描：发现 {len(report['annotation_contamination'])} 条疑似标注混入语料（ERROR）")
            suggest_failed = True

    if args.check_reproducibility:
        if not args.dataset_dir:
            print("--check-reproducibility 需要 --dataset-dir", file=sys.stderr)
            return 2
        records = load_records(args.files)
        repro_issues = check_reproducibility(args.dataset_dir, records)
        for issue in repro_issues:
            print(issue.render())
        if repro_issues:
            print(f"可复现检查：失败（{len(repro_issues)} 条）")
            return 1

    if suggest_failed:
        return 1
    has_error = any(issue.severity == "ERROR" for issue in issues)
    if has_error:
        return 1
    unreviewed_warnings = [issue for issue in issues if issue.severity == "WARN" and not issue.reviewed]
    if args.strict and unreviewed_warnings:
        print(f"严格模式：存在 {len(unreviewed_warnings)} 条未复核 WARN，按失败处理")
        return 1
    if args.strict:
        print("严格模式：通过（WARN 均已复核或无需复核）")
    if args.check_reproducibility:
        print("可复现检查：通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())