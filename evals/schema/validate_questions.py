#!/usr/bin/env python3
"""任务 3：题集 JSONL Schema 校验工具（独立手动执行，不接入 jest / 现有 CI）。

能力：
1. 字段、类型、枚举与条件必填校验（T1–T9）；
2. gold_doc_ids / gold_chunk_ids 与 `evals/datasets/<corpus_id>/chunks.jsonl`
   的存在性及文档-切片对应关系校验；
3. 答案泄漏检测（字符 3-gram 覆盖率 + 中文最长公共子串 + 答案数值出现在问题中）；
4. T7 负样本三元组、T6 history、T9 version_sensitive 专项校验；
5. T8 distractor_chunk_ids 必填、存在性及与 gold 不重叠校验；
6. 已复核 WARN 白名单（reviewed-warnings.json）：--strict 仅对未复核 WARN 失败；
7. --self-test：合法样例必须全部通过，每个非法反例必须命中预期规则。

用法：
    python3 evals/schema/validate_questions.py evals/datasets/<corpus_id>/dev.jsonl [...]
    python3 evals/schema/validate_questions.py --strict evals/datasets/<corpus_id>/*.jsonl
    python3 evals/schema/validate_questions.py --self-test

退出码：0 = 无 ERROR（默认模式）或 ERROR 为 0 且 WARN 均已复核/无 WARN（strict）；1 = 有 ERROR 或 strict 下有未复核 WARN；2 = 参数或文件错误。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DATASETS_ROOT = BASE_DIR.parent / "datasets"
SAMPLES_DIR = BASE_DIR / "samples"

CATEGORIES = [f"T{i}" for i in range(1, 10)]
DOMAINS = [f"D{i}" for i in range(1, 9)]
FORMATS = ["pdf", "docx", "xlsx", "md"]
CHAT_MODES = ["chat", "query"]
DIFFICULTIES = ["easy", "medium", "hard"]
NEGATIVE_TYPES = ["absolute", "near_miss", "temporal"]

BASE_REQUIRED = [
    "id",
    "category",
    "domain",
    "sub_domain",
    "question",
    "expected_answer",
    "key_facts",
    "gold_doc_ids",
    "gold_chunk_ids",
    "answerable",
    "format",
    "chat_mode",
    "difficulty",
    "version_sensitive",
    "source_corpus_id",
    "created_by",
    "reviewed_by",
]
ALLOWED_FIELDS = set(BASE_REQUIRED) | {
    "history",
    "negative_type",
    "unanswerable_reason",
    "must_cite",
    "notes",
    "distractor_chunk_ids",
}

CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
NUM_RE = re.compile(r"\d+(?:\.\d+)?")


class Issue:
    """一条校验问题。severity 为 ERROR 或 WARN；reviewed 表示 WARN 已被白名单复核。"""

    def __init__(
        self,
        severity: str,
        rule: str,
        message: str,
        path: Path,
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
        return f"[{label}] {self.path}:{self.line} id={self.qid} rule={self.rule} :: {self.message}"


class CorpusIndex:
    """按 corpus_id 加载 chunk 台账，供 gold 存在性校验使用。"""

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
        self.cache[corpus_id] = {"chunks": chunks, "docs": docs}
        return self.cache[corpus_id]


def normalize_text(text: str) -> str:
    """去掉空白与标点、统一小写，仅保留中文/字母/数字。"""
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", text.lower())


def char_ngrams(text: str, n: int = 3) -> set[str]:
    normalized = normalize_text(text)
    if len(normalized) < n:
        return set()
    return {normalized[i : i + n] for i in range(len(normalized) - n + 1)}


def longest_cjk_common_substring(a: str, b: str) -> int:
    """返回两段文本在中文连续片段之间的最长公共子串长度。

    只比较中文片段，避免长英文术语/型号被误判成整段复制。
    """
    best = 0
    for run_a in CJK_RE.findall(a):
        for run_b in CJK_RE.findall(b):
            if not run_a or not run_b:
                continue
            # 滚动数组的经典 LCS（substring）DP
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
    """计算问题相对答案/关键事实的 3-gram 覆盖率与中文 LCS。

    返回 (最大覆盖率, 覆盖率对应来源, 最大中文 LCS, LCS 对应来源)。
    """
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


def validate_history(history: object) -> list[str]:
    """校验 history 结构和轮次，返回错误描述列表。"""
    errors: list[str] = []
    if not isinstance(history, list):
        return ["history 必须是数组"]
    if len(history) < 2:
        errors.append("history 至少需要 1 轮（user + assistant 两条消息）")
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
    return errors


def load_reviewed_warnings(path: Path | None) -> dict[tuple[str, str], dict]:
    """加载已复核 WARN 白名单：rule + id -> {numbers, reason}。"""
    if path is None or not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    allowlist: dict[tuple[str, str], dict] = {}
    for entry in data.get("entries", []):
        rule = entry.get("rule")
        qid = entry.get("id")
        if not rule or not qid:
            continue
        allowlist[(rule, qid)] = {
            "numbers": set(entry.get("numbers") or []),
            "reason": entry.get("reason", ""),
        }
    return allowlist


class Validator:
    def __init__(
        self,
        datasets_root: Path,
        leak_ngram: float = 0.85,
        leak_warn_ngram: float = 0.70,
        leak_lcs: int = 12,
        max_gold_chunks: int = 6,
        allowlist_path: Path | None = None,
    ):
        self.corpus_index = CorpusIndex(datasets_root)
        self.leak_ngram = leak_ngram
        self.leak_warn_ngram = leak_warn_ngram
        self.leak_lcs = leak_lcs
        self.max_gold_chunks = max_gold_chunks
        self.allowlist = load_reviewed_warnings(allowlist_path)
        self.seen_ids: dict[str, str] = {}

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
                add("ERROR", "unknown_field", f"未知字段 {field!r}（Schema 未定义，防止字段漂移）")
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
        category = q.get("category")
        if category not in CATEGORIES:
            add("ERROR", "invalid_enum", f"category 必须是 T1–T9，实际为 {category!r}")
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

        for field in ("question", "expected_answer", "sub_domain", "source_corpus_id", "created_by", "reviewed_by"):
            value = q.get(field)
            if not isinstance(value, str) or not value.strip():
                add("ERROR", "empty_field", f"{field} 必须为非空字符串")

        if isinstance(q.get("sub_domain"), str) and isinstance(domain, str) and not q["sub_domain"].startswith(f"{domain}."):
            add("ERROR", "sub_domain_prefix", f"sub_domain 必须以 {domain}. 开头，实际为 {q['sub_domain']!r}")

        # 3) 数组字段
        key_facts = q.get("key_facts")
        if not isinstance(key_facts, list) or any(not isinstance(item, str) or not item.strip() for item in key_facts):
            add("ERROR", "invalid_type", "key_facts 必须是非空字符串数组")
            key_facts = []
        elif category != "T7" and not key_facts:
            add("ERROR", "empty_key_facts", "非 T7 题目的 key_facts 至少需要 1 条")

        gold_doc_ids = q.get("gold_doc_ids")
        gold_chunk_ids = q.get("gold_chunk_ids")
        if not isinstance(gold_doc_ids, list) or any(not isinstance(item, str) or not item.strip() for item in gold_doc_ids):
            add("ERROR", "invalid_type", "gold_doc_ids 必须是字符串数组")
            gold_doc_ids = []
        if not isinstance(gold_chunk_ids, list) or any(not isinstance(item, str) or not item.strip() for item in gold_chunk_ids):
            add("ERROR", "invalid_type", "gold_chunk_ids 必须是字符串数组")
            gold_chunk_ids = []

        distractor_chunk_ids = q.get("distractor_chunk_ids")
        if distractor_chunk_ids is not None:
            if not isinstance(distractor_chunk_ids, list) or any(
                not isinstance(item, str) or not item.strip() for item in distractor_chunk_ids
            ):
                add("ERROR", "invalid_type", "distractor_chunk_ids 必须是字符串数组")
                distractor_chunk_ids = []
            elif not distractor_chunk_ids:
                add("ERROR", "invalid_type", "distractor_chunk_ids 不能为空数组")

        # 4) T7：拒答题三元组与空 gold
        negative_type = q.get("negative_type")
        unanswerable_reason = q.get("unanswerable_reason")
        if category == "T7":
            if q.get("answerable") is True:
                add("ERROR", "t7_answerable", "T7 的 answerable 必须为 false")
        elif category in CATEGORIES and q.get("answerable") is not True:
            add("ERROR", "non_t7_answerable", "非 T7 题目的 answerable 必须为 true")

        if category == "T7":
            if gold_doc_ids or gold_chunk_ids:
                add("ERROR", "t7_gold_present", "T7 不应标注 gold_doc_ids / gold_chunk_ids（必须为空数组）")
            if negative_type not in NEGATIVE_TYPES:
                add("ERROR", "t7_missing_negative_type", f"T7 的 negative_type 必须是 {NEGATIVE_TYPES} 之一")
            if not isinstance(unanswerable_reason, str) or not unanswerable_reason.strip():
                add("ERROR", "t7_missing_reason", "T7 必须填写非空的 unanswerable_reason（为什么语料无法回答）")
        else:
            if negative_type not in (None, ""):
                add("ERROR", "negative_type_on_non_t7", "negative_type 仅允许用于 T7")
            if unanswerable_reason not in (None, ""):
                add("ERROR", "unanswerable_reason_on_non_t7", "unanswerable_reason 仅允许用于 T7")

        if category == "T8":
            if not distractor_chunk_ids:
                add("ERROR", "t8_missing_distractor", "T8 必须至少标注 1 个 distractor_chunk_id（干扰 chunk）")
        elif "distractor_chunk_ids" in q:
            add("ERROR", "distractor_on_non_t8", "distractor_chunk_ids 仅允许用于 T8")

        # 5) gold 存在性与文档-切片对应（T7 已要求为空，跳过）
        if category != "T7":
            if not gold_doc_ids:
                add("ERROR", "missing_gold_doc", "非 T7 题目必须至少标注 1 个 gold_doc_id")
            if not gold_chunk_ids:
                add("ERROR", "missing_gold_chunk", "非 T7 题目必须至少标注 1 个 gold_chunk_id")
            if len(gold_chunk_ids) > self.max_gold_chunks:
                add("ERROR", "gold_chunk_too_many", f"gold_chunk_ids 超过硬上限 {self.max_gold_chunks} 个（当前 {len(gold_chunk_ids)}）")
            elif len(gold_chunk_ids) > 3 and category not in ("T3", "T5"):
                add("WARN", "gold_chunk_count_high", f"{category} 标注了 {len(gold_chunk_ids)} 个 gold_chunk，超出默认 1–3 口径")

        corpus_id = q.get("source_corpus_id")
        if isinstance(corpus_id, str) and corpus_id.strip() and category in CATEGORIES:
            corpus = self.corpus_index.get(corpus_id)
            if corpus is None:
                add("ERROR", "corpus_not_found", f"找不到语料数据集 evals/datasets/{corpus_id}/chunks.jsonl")
            else:
                docs: dict = corpus["docs"]
                chunks: dict = corpus["chunks"]
                for doc_id in gold_doc_ids:
                    if doc_id not in docs:
                        add("ERROR", "unknown_gold_doc", f"gold_doc_id {doc_id!r} 不在 chunk 台账的 corpus_doc_id 中")
                for chunk_id in gold_chunk_ids:
                    chunk = chunks.get(chunk_id)
                    if chunk is None:
                        add("ERROR", "unknown_gold_chunk", f"gold_chunk_id {chunk_id!r} 不在 chunk 台账中")
                        continue
                    if chunk["corpus_doc_id"] not in gold_doc_ids:
                        add(
                            "ERROR",
                            "gold_doc_chunk_mismatch",
                            f"gold_chunk {chunk_id!r} 属于 {chunk['corpus_doc_id']}，不在 gold_doc_ids 中",
                        )
                for chunk_id in (distractor_chunk_ids or []):
                    if chunk_id not in chunks:
                        add("ERROR", "unknown_distractor_chunk", f"distractor_chunk_id {chunk_id!r} 不在 chunk 台账中")
                overlap = set(distractor_chunk_ids or []) & set(gold_chunk_ids)
                if overlap:
                    add("ERROR", "distractor_overlap_gold", f"distractor 与 gold_chunk 重叠：{sorted(overlap)}")
                gold_formats = {docs[doc_id].get("format") for doc_id in gold_doc_ids if doc_id in docs}
                if len(gold_formats) == 1 and q.get("format") not in gold_formats:
                    add("WARN", "format_mismatch", f"format={q.get('format')!r} 与 gold 文档格式 {gold_formats} 不一致")
                gold_domains = {docs[doc_id].get("domain") for doc_id in gold_doc_ids if doc_id in docs}
                if gold_domains and gold_domains != {domain}:
                    add("WARN", "domain_mismatch", f"gold 文档领域 {sorted(gold_domains)} 与题目 domain={domain} 不一致")

        # 6) T6 history
        history = q.get("history")
        if category == "T6":
            if history is None:
                add("ERROR", "t6_missing_history", "T6 必须提供 history（前置对话历史）")
            else:
                for err in validate_history(history):
                    add("ERROR", "t6_invalid_history", err)
                if isinstance(history, list) and len(history) > 6:
                    add("WARN", "history_too_long", "history 超过 3 轮（6 条消息），请确认是否有必要")
            if q.get("chat_mode") != "chat":
                add("WARN", "t6_chat_mode", "T6 多轮题建议使用 chat 模式执行")
        elif history is not None:
            for err in validate_history(history):
                add("ERROR", "t6_invalid_history", f"非 T6 题目携带的 history 结构非法：{err}")

        # 7) T9 版本时效
        if category == "T9" and q.get("version_sensitive") is not True:
            add("ERROR", "t9_not_version_sensitive", "T9 必须标记 version_sensitive=true")

        # 8) 答案泄漏检测
        question_text = q.get("question")
        expected_answer = q.get("expected_answer")
        if isinstance(question_text, str) and isinstance(expected_answer, str):
            targets: list[tuple[str, str]] = [("expected_answer", expected_answer)]
            targets.extend((f"key_facts[{idx}]", fact) for idx, fact in enumerate(key_facts))
            cov, cov_source, lcs, lcs_source = leak_metrics(question_text, targets)
            if cov >= self.leak_ngram:
                add(
                    "ERROR",
                    "answer_leak_ngram",
                    f"问题与 {cov_source} 的字符 3-gram 覆盖率 {cov:.2f} ≥ {self.leak_ngram:.2f}，疑似答案泄漏",
                )
            elif cov >= self.leak_warn_ngram:
                add(
                    "WARN",
                    "answer_overlap_high",
                    f"问题与 {cov_source} 的字符 3-gram 覆盖率 {cov:.2f} ≥ {self.leak_warn_ngram:.2f}，建议人工复核",
                )
            if lcs >= self.leak_lcs:
                add(
                    "ERROR",
                    "answer_leak_substring",
                    f"问题与 {lcs_source} 存在 {lcs} 个汉字的连续公共子串（阈值 {self.leak_lcs}），疑似抄写答案",
                )
            answer_numbers: set[str] = set()
            for _, text in targets:
                # 忽略单个数字（多为型号 X7、版本号 v2 的组成部分），
                # 只保留两位以上或带小数点的数值，降低误报。
                answer_numbers.update(n for n in NUM_RE.findall(text) if len(n) >= 2 or "." in n)
            question_numbers = {n for n in NUM_RE.findall(question_text) if len(n) >= 2 or "." in n}
            shared_numbers = sorted(answer_numbers & question_numbers)
            if shared_numbers:
                add(
                    "WARN",
                    "answer_number_in_question",
                    f"问题中出现答案数值 {shared_numbers}，请人工确认未泄漏答案",
                    numbers=shared_numbers,
                )

        # 9) 已复核 WARN 白名单：rule + id 命中，且数值集合被白名单覆盖时标记 reviewed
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
    reviewed_warnings = sum(1 for issue in issues if issue.severity == "WARN" and issue.reviewed)
    print("-" * 80)
    print(f"files={len(files)} questions={total} errors={errors} warnings={warnings} reviewed_warnings={reviewed_warnings}")
    if errors:
        print("结果：失败（存在 ERROR）")
    else:
        print("结果：通过（无 ERROR）")
    if warnings:
        print(f"WARN 复核：已复核 {reviewed_warnings} 条，未复核 {warnings - reviewed_warnings} 条")


INVALID_EXPECTATIONS = {
    "missing-gold.jsonl": ("missing_gold_chunk",),
    "answer-leak.jsonl": ("answer_leak_ngram", "answer_leak_substring"),
    "t7-missing-reason.jsonl": ("t7_missing_reason",),
    "t6-missing-history.jsonl": ("t6_missing_history",),
    "unknown-gold-chunk.jsonl": ("unknown_gold_chunk",),
    "t7-answerable-true.jsonl": ("t7_answerable",),
    "t9-not-version-sensitive.jsonl": ("t9_not_version_sensitive",),
    "duplicate-id.jsonl": ("duplicate_id",),
    "gold-doc-mismatch.jsonl": ("gold_doc_chunk_mismatch",),
    "history-shape.jsonl": ("t6_invalid_history",),
    "non-t7-negative-type.jsonl": ("negative_type_on_non_t7",),
    "t8-missing-distractor.jsonl": ("t8_missing_distractor",),
    "distractor-on-non-t8.jsonl": ("distractor_on_non_t8",),
    "unknown-distractor-chunk.jsonl": ("unknown_distractor_chunk",),
    "distractor-overlap-gold.jsonl": ("distractor_overlap_gold",),
}


def run_self_test(datasets_root: Path) -> int:
    valid_path = SAMPLES_DIR / "valid-all-types.jsonl"
    invalid_dir = SAMPLES_DIR / "invalid"
    failures: list[str] = []

    print("== self-test 1/2：合法样例必须全部通过 ==")
    validator = Validator(datasets_root)
    issues, count = validator.validate_file(valid_path)
    print_report(issues, count, [valid_path])
    error_issues = [issue for issue in issues if issue.severity == "ERROR"]
    if error_issues:
        failures.append("合法样例存在 ERROR")
    categories = set()
    with valid_path.open("r", encoding="utf-8") as fh:
        for raw in fh:
            if raw.strip():
                categories.add(json.loads(raw).get("category"))
    missing_categories = [cat for cat in CATEGORIES if cat not in categories]
    if missing_categories:
        failures.append(f"合法样例未覆盖题型：{missing_categories}")
    if count != len(CATEGORIES):
        failures.append(f"合法样例应为 {len(CATEGORIES)} 条，实际 {count} 条")

    print("\n== self-test 2/2：非法反例必须命中预期规则 ==")
    invalid_files = sorted(invalid_dir.glob("*.jsonl"))
    if not invalid_files:
        failures.append("未找到 invalid 反例文件")
    for path in invalid_files:
        expected = INVALID_EXPECTATIONS.get(path.name)
        validator = Validator(datasets_root)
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
    parser = argparse.ArgumentParser(description="题集 JSONL Schema 校验工具（任务 3）")
    parser.add_argument("files", nargs="*", type=Path, help="待校验的 JSONL 文件（可多个）")
    parser.add_argument("--datasets-root", type=Path, default=DEFAULT_DATASETS_ROOT, help="数据集根目录（默认 evals/datasets）")
    parser.add_argument("--leak-ngram", type=float, default=0.85, help="答案泄漏 3-gram 覆盖率硬阈值（默认 0.85）")
    parser.add_argument("--leak-warn-ngram", type=float, default=0.70, help="答案重叠 3-gram 覆盖率警告阈值（默认 0.70）")
    parser.add_argument("--leak-lcs", type=int, default=12, help="中文最长公共子串硬阈值（默认 12）")
    parser.add_argument("--max-gold-chunks", type=int, default=6, help="gold_chunk_ids 硬上限（默认 6）")
    parser.add_argument(
        "--allowlist",
        type=Path,
        default=BASE_DIR / "reviewed-warnings.json",
        help="已复核 WARN 白名单（默认 evals/schema/reviewed-warnings.json）",
    )
    parser.add_argument("--strict", action="store_true", help="把未复核的 WARN 也视为失败")
    parser.add_argument("--self-test", action="store_true", help="运行内置合法样例与非法反例自测")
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

    validator = Validator(
        args.datasets_root.resolve(),
        leak_ngram=args.leak_ngram,
        leak_warn_ngram=args.leak_warn_ngram,
        leak_lcs=args.leak_lcs,
        max_gold_chunks=args.max_gold_chunks,
        allowlist_path=args.allowlist.resolve(),
    )
    issues, total = validator.validate_files(args.files)
    print_report(issues, total, args.files)
    has_error = any(issue.severity == "ERROR" for issue in issues)
    if has_error:
        return 1
    unreviewed_warnings = [issue for issue in issues if issue.severity == "WARN" and not issue.reviewed]
    if args.strict and unreviewed_warnings:
        print(f"严格模式：存在 {len(unreviewed_warnings)} 条未复核 WARN，按失败处理")
        return 1
    if args.strict:
        print("严格模式：通过（WARN 均已复核或无需复核）")
    return 0


if __name__ == "__main__":
    sys.exit(main())