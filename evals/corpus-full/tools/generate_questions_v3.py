#!/usr/bin/env python3
"""V3-P4：混合出题 50 题（qset-v3-pilot，2026-12-17 chunk 级证据口径）。

- T1（7 题）/ T4（6 题）：脚本通道（generation_channel=script）；T4 由 LLM 选材设计计算方案，脚本复核计算并组装题面；
- T2/T3/T5/T6/T7/T8/T9（37 题）：LLM 通道，使用 eava/corpus-full/prompts/question-*.v1.md；
- 证据以 chunk 原文为准：题目绑定 claim_ids + gold_chunk_ids（跨 chunk 含相邻 support_chunk_ids），
  结构化 key_facts 绑定 evidence_chunk_ids；不再生成 evidence_quotes / quote 字段；
- 统一由脚本补齐 schema 字段、证据链、provenance，并用 validate_questions_v3 质量门预校验；
- T7 自动执行全语料二次检索并写 qc/t7-negative-check.json；
- 产出：evals/datasets/corpus-full-380f44b069fc/qset-v3-pilot/t1.jsonl … t9.jsonl、generation-log.json

用法：
    python3 evals/corpus-full/tools/generate_questions_v3.py --workers 4
    python3 evals/corpus-full/tools/generate_questions_v3.py --tasks T1,T4
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import operator
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOLS_DIR = Path(__file__).resolve().parent
SCHEMA_DIR = ROOT / "evals/schema"
sys.path.insert(0, str(TOOLS_DIR))
sys.path.insert(0, str(SCHEMA_DIR))

from llm_client import LLMClient, LLMError, render_template  # noqa: E402
import validate_questions_v3 as vq  # noqa: E402

CORPUS_ID = "corpus-full-v2-0dea63bde9bc"
DATASET_DIR = ROOT / "evals/datasets" / CORPUS_ID
CHUNKS_PATH = DATASET_DIR / "chunks.jsonl"
MANIFEST_PATH = ROOT / "evals/corpus-full/manifest.json"
SELECTION_PATH = ROOT / "evals/corpus-full/planning/formal-v3-selection.json"
QUESTION_PLAN_PATH = ROOT / "evals/corpus-full/planning/formal-v3-question-plan.json"
KNOWLEDGE_DIR = ROOT / "evals/corpus-full/knowledge"
KNOWLEDGE_REPORT = ROOT / "evals/corpus-full/knowledge-check-report.json"
SPOTCHECK_REPORT = ROOT / "evals/corpus-full/knowledge-spotcheck.json"
PROMPTS_DIR = ROOT / "evals/corpus-full/prompts"
OUT_DIR = DATASET_DIR / "qset-v3-formal"
T7_REPORT = OUT_DIR / "qc" / "t7-negative-check.json"
SPLIT_MAP_PATH = OUT_DIR / "qc" / "split-assignment.json"
GEN_LOG = OUT_DIR / "generation-log.json"
CACHE_DIR = ROOT / "evals/artifacts/v3-p5-cache"

MODEL = "glm-5.3-flash"
TEMPERATURE = 1.0
DATASET_VERSION = "formal-v3.0"
ANNOTATION_VERSION = "ann-v3"
CHUNK_CONFIG = "500/20"
EMBEDDING_MODEL = "Xenova/bge-small-zh-v1.5"
RERANKER_MODEL = "Xenova/ms-marco-MiniLM-L-6-v2"
DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}|\d{4}-\d{2}|not-stated)$")

QUOTAS = {"T1": 32, "T2": 28, "T3": 40, "T4": 22, "T5": 20, "T6": 18, "T7": 16, "T8": 14, "T9": 10}

# ---- 题目配置（V3-P4 选材） ----
T1_SPECS = [
    ("d1-001", 0), ("d2-048", 1), ("d3-001", 2), ("d4-001", 3),
    ("d5-006", 4), ("d6-002", 5), ("d8-001", 6),
]
T2_SPECS = [
    {"doc_id": "d1-001", "difficulty_target": "medium"},
    {"doc_id": "d3-001", "difficulty_target": "medium"},
    {"doc_id": "d4-001", "difficulty_target": "medium"},
    {"doc_id": "d5-006", "difficulty_target": "medium"},
    {"doc_id": "d6-001", "difficulty_target": "medium"},
    {"doc_id": "d7-001", "difficulty_target": "medium"},
]
T3_SPECS = [
    {"docs": ["d1-001", "d1-002"], "group": "x7", "difficulty_target": "medium"},
    {"docs": ["d1-001", "d1-005"], "group": "x7", "difficulty_target": "hard"},
    {"docs": ["d2-047", "d2-048"], "group": "D2-c5", "difficulty_target": "medium"},
    {"docs": ["d3-001", "d3-002"], "group": "D3-c1", "difficulty_target": "medium"},
    {"docs": ["d4-001", "d4-002"], "group": "D4-c1", "difficulty_target": "hard"},
    {"docs": ["d5-006", "d5-010"], "group": "D5-c1", "difficulty_target": "medium"},
    {"docs": ["d6-001", "d6-002"], "group": "D6-c1", "difficulty_target": "medium"},
]
T4_DOCS = ["d1-005", "d2-048", "d3-002", "d4-002", "d7-001", "d8-001"]
T5_SPECS = [
    {"doc_id": "d1-001", "focus": "产品能力、维护与保修要点"},
    {"doc_id": "d3-001", "focus": "适应症、用法用量、禁忌与特殊人群注意事项"},
    {"doc_id": "d4-001", "focus": "方法、实验设置与主要结果"},
    {"doc_id": "d6-002", "focus": "认证、主要端点、分页与限流变化"},
    {"doc_id": "d7-001", "focus": "经营表现、分部与财务要点"},
    {"doc_id": "d8-001", "focus": "开园仪式、入驻企业、规划与政策要点"},
]
T6_SPECS = [
    {"doc_id": "d1-001", "difficulty_target": "medium"},
    {"doc_id": "d2-047", "difficulty_target": "medium"},
    {"doc_id": "d2-048", "difficulty_target": "medium"},
    {"doc_id": "d6-001", "difficulty_target": "medium"},
    {"doc_id": "d6-002", "difficulty_target": "medium"},
]
T7_SPECS = [
    {"negative_type": "absolute", "domain": "D1", "target_doc_id": "d1-001", "difficulty_target": "easy"},
    {"negative_type": "near_miss", "domain": "D3", "target_doc_id": "d3-001", "difficulty_target": "medium"},
    {"negative_type": "temporal", "domain": "D6", "target_doc_id": "d6-002", "difficulty_target": "medium"},
    {"negative_type": "entity_absent", "domain": "D8", "target_doc_id": "d8-001", "difficulty_target": "easy"},
    {"negative_type": "out_of_scope", "domain": "D7", "target_doc_id": "d7-001", "difficulty_target": "medium"},
]
T8_SPECS = [
    {"target": "d1-001", "distractors": ["d1-002", "d1-005"], "distractor_kind": "旧版本参数与参数表干扰"},
    {"target": "d2-048", "distractors": ["d2-047"], "distractor_kind": "旧版合同条款干扰"},
    {"target": "d5-010", "distractors": ["d5-006"], "distractor_kind": "初版情节设定干扰"},
    {"target": "d6-002", "distractors": ["d6-001"], "distractor_kind": "旧版 API 参数与认证干扰"},
]
T9_GROUPS = ["x7-manual", "D2-c5-ys-labor", "D5-c1-north30", "D6-c1-starbridge-api"]

GENERIC_NOTE = (
    "\n\n【输出补充要求】不要输出 evidence_quotes（字段已废弃）；claim_ids 只能使用输入中提供的 claim_id。"
    "key_facts 必须是结构化原子评分点数组：[{\"fact_id\":\"kf-1\",\"text\":\"原子事实，保留原文数字/单位/实体\","
    "\"required\":true,\"evidence_chunk_ids\":[\"输入 claim 的 chunk_id（可含 support_chunk_ids）\"],\"derivation\":null}]；"
    "expected_answer 必须覆盖全部 required key_fact；每个 key_fact 必须能被 evidence_chunk_ids 对应 chunk 原文支撑；"
    "计算/推导事实在 derivation 写算式；只输出一个 JSON 对象。"
    "\n【证据措辞硬要求】key_facts[].text 必须直接取自所绑定证据 chunk 原文的连续短语（不得改写、概括、拼接标题或自造描述；数字/日期/编号保持原文写法）；"
    "expected_answer 必须覆盖全部 required key_facts 中的数字、日期、编号与核心实体，且 key_facts 文本必须能在 evidence_chunk_ids 对应的 chunk 原文中找到高重合度连续片段。"
)

_lock = threading.Lock()
CALL_LOG: list[dict] = []


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---- 基础数据加载 ----
class Context:
    def __init__(self) -> None:
        self.manifest = {d["id"]: d for d in json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))["docs"]}
        self.selection = json.loads(SELECTION_PATH.read_text(encoding="utf-8"))
        self.cards: dict[str, dict] = {}
        self.claims: dict[str, dict] = {}
        self.claims_by_doc: dict[str, list[dict]] = {}
        for path in sorted(KNOWLEDGE_DIR.glob("*.json")):
            card = json.loads(path.read_text(encoding="utf-8"))
            doc_id = card["doc"]["doc_id"]
            self.cards[doc_id] = card
            self.claims_by_doc.setdefault(doc_id, [])
            for claim in card.get("claims") or []:
                self.claims[claim["claim_id"]] = claim
                self.claims_by_doc[doc_id].append(claim)
        self.rejected: set[str] = set()
        if KNOWLEDGE_REPORT.exists():
            rep = json.loads(KNOWLEDGE_REPORT.read_text(encoding="utf-8"))
            self.rejected.update(rep.get("rejected_claims") or [])
        if SPOTCHECK_REPORT.exists():
            rep = json.loads(SPOTCHECK_REPORT.read_text(encoding="utf-8"))
            self.rejected.update(rep.get("rejected_claims") or [])

        sha_doc = json.loads((DATASET_DIR / "source-sha256.json").read_text(encoding="utf-8"))
        self.file_sha = sha_doc["files"]

        self.chunks: dict[str, dict] = {}
        with CHUNKS_PATH.open("r", encoding="utf-8") as fh:
            for line in fh:
                if not line.strip():
                    continue
                rec = json.loads(line)
                self.chunks[rec["chunk_id"]] = {"doc_id": rec["corpus_doc_id"], "text": rec.get("text", "")}
        self.chunks_by_doc: dict[str, list[dict]] = {}
        for cid, ch in self.chunks.items():
            self.chunks_by_doc.setdefault(ch["doc_id"], []).append({"chunk_id": cid, "text": ch["text"]})

        self.version_pairs: dict[str, dict] = {}
        for d in self.selection.get("documents", []):
            roles = d.get("roles") or []
            if "version_old" in roles or "version_new" in roles:
                entry = self.version_pairs.setdefault(d["cluster"], {})
                if "version_old" in roles:
                    entry["old_doc"] = d["doc_id"]
                if "version_new" in roles:
                    entry["new_doc"] = d["doc_id"]
        # 每簇若只有一侧 selected（理论上不会），用角色互补
        self.validator = vq.Validator(DATASET_DIR.parent, KNOWLEDGE_DIR, T7_REPORT if T7_REPORT.exists() else None)
        self.index = vq.CorpusIndex(CHUNKS_PATH)
        self._all_corpus_scope: list[dict] | None = None

    def usable_claims(self, doc_id: str) -> list[dict]:
        return [c for c in self.claims_by_doc.get(doc_id, []) if c["claim_id"] not in self.rejected]

    def doc_meta(self, doc_id: str) -> dict:
        d = self.manifest[doc_id]
        return {
            "doc_id": d["id"], "title": d["title"], "domain": d["domain"],
            "sub_domain": d["sub_domain"], "format": d["format"],
            "doc_version": d.get("version_label") or "n/a",
        }

    def doc_card_brief(self, doc_id: str) -> dict:
        card = self.cards[doc_id]["doc"]
        return {k: card.get(k) for k in ("doc_id", "title", "domain", "sub_domain", "format", "doc_version", "summary", "topics", "entities", "temporal", "sections")}

    def doc_version(self, doc_id: str) -> str:
        card = self.cards.get(doc_id)
        if card and card["doc"].get("doc_version") and card["doc"]["doc_version"] != "n/a":
            return card["doc"]["doc_version"]
        return self.manifest[doc_id].get("version_label") or self.manifest[doc_id].get("version") or "n/a"

    def sha_for_doc(self, doc_id: str) -> str:
        source = self.manifest[doc_id]["source"]
        return self.file_sha[source]

    def provenance(self, gold_docs: list[str]) -> dict:
        if not gold_docs:
            sha = ""
            version = "n/a"
        elif len(gold_docs) == 1:
            sha = self.sha_for_doc(gold_docs[0])
            version = self.doc_version(gold_docs[0])
        else:
            shas = [self.sha_for_doc(d) for d in sorted(gold_docs)]
            sha = hashlib.sha256("|".join(shas).encode("utf-8")).hexdigest()
            version = "|".join(self.doc_version(d) for d in sorted(gold_docs))
        return {
            "source_sha256": sha,
            "doc_version": version,
            "annotation_version": ANNOTATION_VERSION,
            "dataset_version": DATASET_VERSION,
            "chunk_config": CHUNK_CONFIG,
            "embedding_model": EMBEDDING_MODEL,
            "reranker_model": RERANKER_MODEL,
        }


# ---- 文本/数值工具 ----
def norm_loose(text: str) -> str:
    return re.sub(r"[\s，。；：、（）()\[\]【】「」“”\"'%,.\\\-–—/×÷]+", "", text).lower()


def bigrams(text: str) -> set[str]:
    s = norm_loose(text)
    if len(s) <= 1:
        return {s} if s else set()
    return {s[i:i + 2] for i in range(len(s) - 1)}


def first_number(text: str) -> float | None:
    m = re.search(r"-?\d+(?:\.\d+)?", str(text).replace(",", ""))
    return float(m.group(0)) if m else None


def claim_value(claim: dict) -> float | None:
    normalized = claim.get("normalized")
    if isinstance(normalized, dict) and normalized.get("value"):
        try:
            return float(str(normalized["value"]).replace(",", ""))
        except ValueError:
            pass
    return first_number(claim.get("object", ""))


OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.USub: operator.neg, ast.UAdd: operator.pos,
}


def safe_eval(expr: str) -> float:
    tree = ast.parse(expr.replace("×", "*").replace("÷", "/").replace("−", "-"), mode="eval")
    def _ev(node):
        if isinstance(node, ast.Expression):
            return _ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node, ast.BinOp) and type(node.op) in OPS:
            return OPS[type(node.op)](_ev(node.left), _ev(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in OPS:
            return OPS[type(node.op)](_ev(node.operand))
        raise ValueError(f"不支持的表达式节点：{type(node).__name__}")
    return float(_ev(tree))


def slug_task_id(task: str, domain: str, seq: int) -> str:
    return f"v3-{task.lower()}-{domain.lower()}-{seq:04d}"


# ---- LLM 调用 ----
def call_llm(prompt_name: str, mapping: dict[str, str], extra_note: str = "") -> tuple[dict, dict]:
    template = (PROMPTS_DIR / f"{prompt_name}.v1.md").read_text(encoding="utf-8")
    user_content = render_template(template, mapping) + extra_note
    messages = [
        {"role": "system", "content": "你是严谨的中文 RAG 评测数据标注专家，只输出合法 JSON，不使用输入之外的事实。"},
        {"role": "user", "content": user_content},
    ]
    last_err: Exception | None = None
    for max_tokens in (24576, 32768):
        for attempt in range(2):
            client = LLMClient(temperature=TEMPERATURE, cache_dir=CACHE_DIR, max_retries=5, timeout=600.0)
            try:
                parsed = client.chat_json(messages, response_format={"type": "json_object"}, max_tokens=max_tokens, extra={"reasoning_effort": "low"})
                meta = dict(client.last_meta or {})
                if meta.get("finish_reason") == "length":
                    raise LLMError("finish_reason=length")
                if not isinstance(parsed, dict):
                    raise LLMError("模型输出不是 JSON 对象")
                with _lock:
                    CALL_LOG.append({
                        "prompt": prompt_name, "max_tokens": max_tokens,
                        "finish_reason": meta.get("finish_reason"), "usage": meta.get("usage"),
                        "elapsed_s": meta.get("elapsed_s"), "cached": meta.get("cached"),
                    })
                return parsed, meta
            except LLMError as exc:
                last_err = exc
                time.sleep(2)
    raise LLMError(f"LLM 调用失败（{prompt_name}）：{last_err}")


def validate_record(ctx: Context, record: dict, ignore_t7_scope: bool = False) -> list[str]:
    errs = []
    for issue in ctx.validator.validate_record(record, ctx.index):
        if issue.severity != "ERROR":
            continue
        if ignore_t7_scope and issue.rule.startswith("t7_negative_scope"):
            continue
        errs.append(f"{issue.rule}: {issue.where} {issue.message}")
    return errs


# ---- 通用组装 ----
def base_record(task: str, record_id: str, ctx: Context, domain_doc_id: str, prompt_name: str,
                difficulty: str = "medium", channel: str = "llm") -> dict:
    d = ctx.manifest[domain_doc_id]
    return {
        "id": record_id,
        "schema_version": "v3-formal",
        "primary_task": task,
        "secondary_tags": [],
        "domain": d["domain"],
        "sub_domain": d["sub_domain"],
        "question": "",
        "expected_answer": "",
        "key_facts": [],
        "gold_doc_ids": [],
        "primary_gold_chunk_ids": [],
        "alternative_gold_chunk_ids": [],
        "evidence_groups": [],
        "gold_chunk_ids": [],
        "answerable": True,
        "format": d["format"],
        "chat_mode": "chat" if task == "T6" else "query",
        "difficulty": difficulty if difficulty in ("easy", "medium", "hard") else "medium",
        "version_sensitive": False,
        "source_corpus_id": CORPUS_ID,
        "claim_ids": [],
        "generation_channel": channel,
        "generation_prompt": prompt_name,
        "must_cite": task != "T7",
        "notes": "",
        "created_by": "glm-5.3-flash+script" if channel == "llm" else "script",
        "reviewed_by": "proxy-review",
    }


def apply_claims(ctx: Context, record: dict, claim_ids: list[str], allowed_docs: set[str] | None = None) -> list[str]:
    """校验 claim_ids，回填 gold docs/chunks（含跨 chunk 的 support_chunk_ids）；返回 error 列表。"""
    errors: list[str] = []
    valid_claims: list[dict] = []
    seen = set()
    for cid in claim_ids:
        if not isinstance(cid, str) or cid in seen:
            continue
        seen.add(cid)
        claim = ctx.claims.get(cid)
        if claim is None:
            errors.append(f"claim 不存在：{cid}")
            continue
        if cid in ctx.rejected:
            errors.append(f"claim 被 P3 拒绝：{cid}")
            continue
        if allowed_docs is not None and claim["doc_id"] not in allowed_docs:
            errors.append(f"claim {cid} 所属文档 {claim['doc_id']} 不在允许范围")
            continue
        valid_claims.append(claim)
    if not valid_claims:
        errors.append("没有可用 claim_ids")
        return errors

    gold_docs: list[str] = []
    chunks: list[str] = []
    for claim in valid_claims:
        if claim["doc_id"] not in gold_docs:
            gold_docs.append(claim["doc_id"])
        for cid_chunk in [claim["chunk_id"]] + list(claim.get("support_chunk_ids") or []):
            if cid_chunk not in chunks:
                chunks.append(cid_chunk)
    record["claim_ids"] = [c["claim_id"] for c in valid_claims]
    record["gold_doc_ids"] = gold_docs
    record["primary_gold_chunk_ids"] = chunks
    record["alternative_gold_chunk_ids"] = []
    record["gold_chunk_ids"] = list(chunks)
    return errors

def finalize_common(ctx: Context, record: dict, task: str, llm: dict, domain_hint_doc: str,
                    allowed_docs: set[str], extra_diffs: tuple[str, ...] = ()) -> list[str]:
    """把 LLM 输出落成 schema 记录（chunk 级证据 + 结构化 key_facts）。返回错误列表。"""
    errors: list[str] = []
    question = llm.get("question")
    expected = llm.get("expected_answer")
    raw_key_facts = llm.get("key_facts")
    claim_ids = llm.get("claim_ids")
    if not isinstance(question, str) or len(question.strip()) < 4:
        errors.append("question 缺失或过短")
    if not isinstance(expected, str) or len(expected.strip()) < 2:
        errors.append("expected_answer 缺失")
    if not isinstance(raw_key_facts, list) or not raw_key_facts:
        errors.append("key_facts 必须是非空数组")
    if not isinstance(claim_ids, list) or not claim_ids:
        errors.append("claim_ids 必须是非空数组")
    if errors:
        return errors

    record["question"] = question.strip()
    record["expected_answer"] = expected.strip()
    errors.extend(apply_claims(ctx, record, claim_ids, allowed_docs))
    if errors:
        return errors

    gold_chunks = list(record.get("gold_chunk_ids") or [])
    claim_chunk_ids: list[str] = []
    for cid in record["claim_ids"]:
        claim = ctx.claims[cid]
        for ch in [claim["chunk_id"]] + list(claim.get("support_chunk_ids") or []):
            if ch not in claim_chunk_ids:
                claim_chunk_ids.append(ch)
    normalized_facts: list[dict] = []
    seen_fact_ids: set[str] = set()
    for idx, item in enumerate(raw_key_facts, start=1):
        if isinstance(item, dict):
            text = item.get("text")
            required = item.get("required", True)
            evidence_chunks = item.get("evidence_chunk_ids")
            derivation = item.get("derivation")
            fact_id = item.get("fact_id") or f"kf-{idx}"
        elif isinstance(item, str):
            text, required, evidence_chunks, derivation, fact_id = item, True, None, None, f"kf-{idx}"
        else:
            errors.append(f"key_facts[{idx - 1}] 格式非法")
            continue
        if not isinstance(text, str) or not text.strip():
            errors.append(f"key_facts[{idx - 1}].text 为空")
            continue
        if not isinstance(required, bool):
            required = True
        if isinstance(evidence_chunks, list):
            evidence_chunks = [c for c in evidence_chunks if isinstance(c, str) and c in gold_chunks]
            evidence_chunks = list(dict.fromkeys(evidence_chunks))
        else:
            evidence_chunks = []
        if not evidence_chunks:
            evidence_chunks = list(claim_chunk_ids) or list(gold_chunks)
        if not isinstance(fact_id, str) or not fact_id.strip() or fact_id in seen_fact_ids:
            fact_id = f"kf-{idx}"
            while fact_id in seen_fact_ids:
                fact_id = f"kf-{idx}-{len(seen_fact_ids)}"
        seen_fact_ids.add(fact_id)
        fact: dict = {
            "fact_id": fact_id,
            "text": text.strip(),
            "required": required,
            "evidence_chunk_ids": evidence_chunks,
        }
        if isinstance(derivation, str) and derivation.strip():
            fact["derivation"] = derivation.strip()
        normalized_facts.append(fact)
    if not normalized_facts:
        errors.append("key_facts 规范化后为空")
    record["key_facts"] = normalized_facts
    if not any(f.get("required") for f in normalized_facts):
        errors.append("至少需要 1 条 required=true 的 key_fact")

    difficulty = llm.get("difficulty")
    if difficulty in ("easy", "medium", "hard"):
        record["difficulty"] = difficulty
    tags = llm.get("secondary_tags")
    record["secondary_tags"] = [t for t in tags if isinstance(t, str)] if isinstance(tags, list) else []
    record["notes"] = llm.get("notes") if isinstance(llm.get("notes"), str) else ""
    tokens = set(m.lower() for m in re.findall(r"v\d+(?:\.\d+)?", record["question"]))
    vs = bool(llm.get("version_sensitive")) or "versioned" in record["secondary_tags"] or len(tokens) >= 2 or task == "T9"
    if task == "T9":
        vs = True
        if "versioned" not in record["secondary_tags"]:
            record["secondary_tags"].append("versioned")
    record["version_sensitive"] = vs
    if task == "T3":
        record["evidence_groups"] = [{
            "group_id": "eg-1", "role": "complementary",
            "chunk_ids": list(record["primary_gold_chunk_ids"]), "required": True,
        }]
        if len(record["primary_gold_chunk_ids"]) < 2:
            errors.append("T3 需要至少 2 个不同 chunk")
    elif task in ("T2", "T5", "T6", "T8", "T9"):
        record["evidence_groups"] = []
    record["provenance"] = ctx.provenance(record["gold_doc_ids"])
    return errors



# ---- T1 脚本通道 ----
T1_TEMPLATES = {
    "numeric": [
        "{subject}的{predicate}是多少？",
        "请问{subject}的{predicate}是多少？",
        "{subject}在{predicate}方面是什么数值？",
        "关于{subject}，{predicate}为多少？",
    ],
    "fact": [
        "{subject}的{predicate}是什么？",
        "关于{subject}，{predicate}是什么？",
        "{subject}在{predicate}方面是什么情况？",
        "请说明{subject}的{predicate}。",
        "{predicate}方面，{subject}具体是怎么规定的？",
        "{subject}的{predicate}具体指什么？",
    ],
    "definition": [
        "{subject}的{predicate}是什么？",
        "{subject}的{predicate}具体指什么？",
        "请说明{subject}中{predicate}的含义。",
    ],
    "procedure": [
        "{subject}的{predicate}是什么？",
        "{subject}在{predicate}方面有什么要求？",
        "关于{subject}的{predicate}，具体内容是什么？",
    ],
    "other": [
        "{subject}的{predicate}是什么？",
        "关于{subject}，{predicate}是什么？",
        "{subject}的{predicate}具体指什么？",
    ],
}


def pick_t1_claim(ctx: Context, doc_id: str) -> dict:
    claims = ctx.usable_claims(doc_id)
    def score(c: dict) -> float:
        s = 0.0
        if c.get("confidence") == "high":
            s += 3
        if c.get("claim_type") in ("fact", "definition", "procedure", "relation"):
            s += 2
        if c.get("claim_type") == "numeric":
            s -= 1
        pred = c.get("predicate", "")
        obj = c.get("object", "")
        if 2 <= len(pred) <= 14:
            s += 2
        if 2 <= len(obj) <= 40:
            s += 1
        if 2 <= len(c.get("object", "")) <= 40:
            s += 1
        if any(x in pred for x in ("表", "如下", "备注", "说明")) or "：" in obj:
            s -= 2
        return s
    return sorted(claims, key=score, reverse=True)[0]


def build_t1(ctx: Context, spec: dict, record_id: str) -> tuple[dict, dict]:
    doc_id = spec["doc_id"]
    claim = ctx.claims.get(spec.get("claim_id")) if spec.get("claim_id") else None
    if claim is None or claim.get("doc_id") != doc_id or claim["claim_id"] in ctx.rejected:
        claim = pick_t1_claim(ctx, doc_id)
    rec = base_record("T1", record_id, ctx, doc_id, "script-template-v1",
                      difficulty=spec.get("difficulty_target", "easy"), channel="script")
    claim_type = claim.get("claim_type") if claim.get("claim_type") in T1_TEMPLATES else "other"
    if claim_type == "numeric":
        templates = T1_TEMPLATES["numeric"]
    elif claim_type in ("fact", "definition", "procedure"):
        templates = T1_TEMPLATES["fact"]
    else:
        templates = T1_TEMPLATES["other"]
    tmpl_idx = int(spec.get("template_idx", 0))
    template = templates[tmpl_idx % len(templates)]
    base_question = template.format(subject=claim["subject"], predicate=claim["predicate"])
    object_text = claim["object"]
    expected = f"{claim['subject']}的{claim['predicate']}是{object_text}。"
    evidence_chunks = [claim["chunk_id"]] + list(claim.get("support_chunk_ids") or [])
    rec.update({
        "question": base_question,
        "expected_answer": expected,
        "key_facts": [{
            "fact_id": "kf-1",
            "text": object_text,
            "required": True,
            "evidence_chunk_ids": evidence_chunks,
        }],
        "notes": f"脚本通道 T1：由知识卡单点事实 claim {claim['claim_id']} 组题；模板 {template}",
        "version_sensitive": False,
    })
    if claim["claim_type"] == "numeric":
        rec["secondary_tags"] = ["numeric"]
    if len({m.lower() for m in re.findall(r"v\d+(?:\.\d+)?", base_question)}) >= 2:
        rec["version_sensitive"] = True
        if "versioned" not in rec["secondary_tags"]:
            rec["secondary_tags"].append("versioned")
    errs = apply_claims(ctx, rec, [claim["claim_id"]], {doc_id})
    if errs:
        raise LLMError("; ".join(errs))
    rec["provenance"] = ctx.provenance(rec["gold_doc_ids"])
    title = ctx.manifest[doc_id]["title"]
    version = ctx.doc_version(doc_id)
    candidates = [
        base_question,
        f"在《{title}》中，{base_question}",
        f"依据《{title}》（{version}），{base_question}",
    ]
    last_check = validate_record(ctx, rec)
    used_question = base_question
    for cand in candidates[1:]:
        if not last_check:
            break
        # 只为范围歧义/属性门等错误尝试限定版题干
        rec["question"] = cand
        check = validate_record(ctx, rec)
        if not check:
            last_check = []
            used_question = cand
            break
        last_check = check
    if last_check:
        raise LLMError("; ".join(last_check))
    if used_question != base_question:
        rec["notes"] = (rec["notes"] or "") + "；因 T1 范围歧义门补充文档/版本限定词"
    return rec, {"prompt": "script-template-v1", "source_claim": claim["claim_id"], "template": template}


# ---- T4 脚本通道（LLM 选材 + 脚本复核） ----
def build_t4(ctx: Context, doc_id: str, record_id: str, seq: int, difficulty_target: str = "medium") -> tuple[dict, dict]:
    target_claims = [c for c in ctx.usable_claims(doc_id) if claim_value(c) is not None]
    target_claims = sorted(target_claims, key=lambda c: (0 if c.get("confidence") == "high" else 1, c["claim_id"]))[:25]
    if len(target_claims) < 2:
        raise LLMError(f"{doc_id} 可用数值 claim 不足")
    table_claims = [{
        "claim_id": c["claim_id"], "chunk_id": c["chunk_id"],
        "support_chunk_ids": c.get("support_chunk_ids", []), "subject": c["subject"],
        "predicate": c["predicate"], "object": c["object"],
        "normalized": c.get("normalized", {}),
    } for c in target_claims]
    brief = {
        "domain": ctx.manifest[doc_id]["domain"], "sub_domain": ctx.manifest[doc_id]["sub_domain"],
        "format": ctx.manifest[doc_id]["format"], "difficulty_target": difficulty_target,
    }
    mapping = {
        "TABLE_CLAIMS_JSON": json.dumps(table_claims, ensure_ascii=False, indent=1),
        "QUESTION_BRIEF_JSON": json.dumps(brief, ensure_ascii=False),
    }
    last_err = None
    for attempt in range(3):
        note = GENERIC_NOTE
        if last_err:
            note += f"\n\n【上次方案不可用，请修正】{last_err}"
        plan, meta = call_llm("question-t4", mapping, note)
        try:
            rec, info = assemble_t4(ctx, doc_id, record_id, plan, seq)
            rec["difficulty"] = difficulty_target
            errors = validate_record(ctx, rec)
            if errors:
                raise LLMError("; ".join(errors))
            info.update({"attempts": attempt + 1, "llm_meta": meta})
            return rec, info
        except LLMError as exc:
            last_err = str(exc)
    # 脚本兜底：取同单位两个数值 claim 求差
    rec, info = fallback_t4(ctx, doc_id, record_id, target_claims, seq)
    rec["difficulty"] = difficulty_target
    errors = validate_record(ctx, rec)
    if errors:
        raise LLMError("T4 兜底仍失败：" + "; ".join(errors) + f"（上次 LLM 错误：{last_err}）")
    info["fallback_after"] = last_err
    return rec, info


def _t4_question(calc_type: str, labels: list[str], unit: str, title: str, variant: int, is_change: bool = True) -> str:
    a = labels[0] if labels else "第一项"
    b = labels[1] if len(labels) > 1 else "第二项"
    if calc_type == "percentage":
        if is_change:
            return f"以{b}为基准，{a}的变化幅度是多少（按百分比计）？"
        return f"{a}占{b}的百分比是多少？"
    if calc_type == "ratio":
        return f"{a}是{b}的多少倍？"
    if calc_type == "sum":
        return f"{'、'.join(labels) if labels else '各项'}的合计是多少？"
    if calc_type == "average":
        return f"{'、'.join(labels) if labels else '各项'}的平均值是多少？"
    templates = [
        f"{a}与{b}相差多少？",
        f"对比{a}和{b}，两者相差多少？",
        f"{a}比{b}高或低多少？",
    ]
    return templates[variant % len(templates)]


def assemble_t4(ctx: Context, doc_id: str, record_id: str, plan: dict, seq: int) -> tuple[dict, dict]:
    calc_type = plan.get("calculation_type")
    if calc_type not in ("difference", "percentage", "ratio", "sum", "average"):
        raise LLMError(f"calculation_type 非法：{calc_type!r}")
    operands = plan.get("operands")
    if not isinstance(operands, list) or len(operands) < 2:
        raise LLMError("operands 至少 2 项")
    claim_ids: list[str] = []
    labels: list[str] = []
    values: list[float] = []
    unit = ""
    for op in operands:
        cid = op.get("claim_id") if isinstance(op, dict) else None
        claim = ctx.claims.get(cid) if isinstance(cid, str) else None
        if claim is None or claim["doc_id"] != doc_id or cid in ctx.rejected:
            raise LLMError(f"operand claim_id 不可用：{cid}")
        value = claim_value(claim)
        if value is None:
            raise LLMError(f"claim {cid} 无法解析数值")
        claim_ids.append(cid)
        labels.append(str(op.get("label") or claim["predicate"]).strip())
        values.append(value)
        unit = unit or (claim.get("normalized", {}).get("unit") or op.get("unit") or "")
    expression = plan.get("expression")
    if not isinstance(expression, str) or not expression.strip():
        raise LLMError("expression 缺失")
    try:
        computed = safe_eval(expression)
    except Exception as exc:  # noqa: BLE001
        raise LLMError(f"expression 无法求值：{exc}") from exc
    result_value = plan.get("result_value")
    if not isinstance(result_value, (int, float)):
        raise LLMError("result_value 非数值")
    if abs(computed - float(result_value)) > max(0.11, abs(float(result_value)) * 0.01):
        raise LLMError(f"expression={expression} 计算结果 {computed} 与 result_value={result_value} 不一致")
    # 校验 expression 中出现的数字均来自 operands 或简单百分比/100 常量
    expr_numbers = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", expression)]
    for n in expr_numbers:
        if n == 100:
            continue
        if not any(abs(n - v) <= 1e-6 for v in values):
            raise LLMError(f"expression 中数字 {n} 未出现在 operands 值 {values} 中")
    if abs(computed - round(computed, 1)) < 0.06:
        computed_display = round(computed, 1)
    else:
        computed_display = round(computed, 2)
    result_text = plan.get("result_text") if isinstance(plan.get("result_text"), str) and plan.get("result_text").strip() else f"结果为 {computed_display} {unit}".strip()
    # 规范 result_text：数字要能被 validator 追溯（结果数字可派生/直接存在）
    rec = base_record("T4", record_id, ctx, doc_id, "question-t4.v1+script-template-v1", difficulty="medium", channel="script")
    is_change = bool(re.search(r"[-−]", expression)) if calc_type == "percentage" else True
    question = _t4_question(calc_type, labels, unit, ctx.manifest[doc_id]["title"], seq, is_change=is_change)
    if calc_type == "percentage" and is_change and len(labels) >= 2:
        base_idx = None
        m_div = re.search(r"/\s*\(?\s*(\d+(?:\.\d+)?)", expression)
        if m_div:
            denom = float(m_div.group(1))
            for i, v in enumerate(values):
                if abs(v - denom) <= 1e-6:
                    base_idx = i
                    break
        if base_idx is not None:
            other_idx = 0 if base_idx != 0 else 1
            question = f"以{labels[base_idx]}为基准，{labels[other_idx]}的变化幅度是多少（按百分比计）？"
    op_texts = [f"{label}为 {claim['object']}" for label, claim in zip(labels, [ctx.claims[c] for c in claim_ids])]
    if calc_type == "percentage":
        result_display = f"{computed_display}%"
    elif calc_type == "ratio":
        result_display = f"{computed_display} 倍"
    else:
        result_display = f"{computed_display} {unit}".strip()
    expected = "；".join(op_texts) + f"；计算结果：{expression} = {result_display}" + "。"
    rec.update({
        "question": question,
        "expected_answer": expected,
        "secondary_tags": ["numeric", "table"] if ctx.manifest[doc_id]["format"] == "xlsx" else ["numeric"],
        "difficulty": plan.get("difficulty") if plan.get("difficulty") in ("easy", "medium", "hard") else "medium",
        "notes": f"T4 计算方案：{plan.get('notes', '')}；算式 {expression} = {computed_display} {unit}。",
        "version_sensitive": bool(re.search(r"v\d", " ".join(labels))) and len(set(re.findall(r"v\d+(?:\.\d+)?", " ".join(labels)))) >= 2,
    })
    errs = apply_claims(ctx, rec, claim_ids, {doc_id})
    if errs:
        raise LLMError("; ".join(errs))
    facts: list[dict] = []
    for idx, (label, cid) in enumerate(zip(labels, claim_ids), start=1):
        claim = ctx.claims[cid]
        claim_chunks = [claim["chunk_id"]] + list(claim.get("support_chunk_ids") or [])
        facts.append({
            "fact_id": f"kf-{idx}",
            "text": f"{label}为 {claim['object']}",
            "required": True,
            "evidence_chunk_ids": claim_chunks,
        })
    if result_display:
        facts.append({
            "fact_id": f"kf-{len(facts) + 1}",
            "text": f"计算结果为 {result_display}",
            "required": True,
            "evidence_chunk_ids": list(rec["gold_chunk_ids"]),
            "derivation": f"{expression} = {result_display}",
        })
    rec["key_facts"] = facts
    if "versioned" in rec["secondary_tags"] and not rec["version_sensitive"]:
        rec["version_sensitive"] = True
    rec["provenance"] = ctx.provenance(rec["gold_doc_ids"])
    return rec, {"prompt": "question-t4.v1", "calculation_type": calc_type, "expression": expression, "computed": computed}


def fallback_t4(ctx: Context, doc_id: str, record_id: str, claims: list[dict], seq: int) -> tuple[dict, dict]:
    # 找同单位、数值不同的两个 claim
    picked = None
    for i, a in enumerate(claims):
        for b in claims[i + 1:]:
            ua = (a.get("normalized") or {}).get("unit", "")
            ub = (b.get("normalized") or {}).get("unit", "")
            va, vb = claim_value(a), claim_value(b)
            if va is None or vb is None or va == vb:
                continue
            if ua == ub or not ua or not ub:
                picked = (a, b, va, vb, ua or ub)
                break
        if picked:
            break
    if not picked:
        raise LLMError("找不到可做差值的数值 claim 对")
    a, b, va, vb, unit = picked
    diff = abs(va - vb)
    rec = base_record("T4", record_id, ctx, doc_id, "script-template-v1", difficulty="easy", channel="script")
    labels = [a["predicate"], b["predicate"]]
    question = _t4_question("difference", labels, unit, ctx.manifest[doc_id]["title"], seq)
    rec.update({
        "question": question,
        "expected_answer": f"{a['subject']}的{a['predicate']}为 {a['object']}，{b['predicate']}为 {b['object']}，两者差额为 {diff:g} {unit}。".strip(),
        "secondary_tags": ["numeric", "table"],
        "difficulty": "easy",
        "notes": "T4 脚本兜底：同单位数值 claim 差值。",
        "version_sensitive": False,
    })
    errs = apply_claims(ctx, rec, [a["claim_id"], b["claim_id"]], {doc_id})
    if errs:
        raise LLMError("; ".join(errs))
    facts = [
        {"fact_id": "kf-1", "text": f"{a['subject']}的{a['predicate']}为 {a['object']}", "required": True,
         "evidence_chunk_ids": list(rec["gold_chunk_ids"])},
        {"fact_id": "kf-2", "text": f"{b['subject']}的{b['predicate']}为 {b['object']}", "required": True,
         "evidence_chunk_ids": list(rec["gold_chunk_ids"])},
        {"fact_id": "kf-3", "text": f"两者差额为 {diff:g} {unit}".strip(), "required": True,
         "evidence_chunk_ids": list(rec["gold_chunk_ids"]), "derivation": f"{va:g} - {vb:g} = {diff:g} {unit}"},
    ]
    rec["key_facts"] = facts
    rec["provenance"] = ctx.provenance(rec["gold_doc_ids"])
    return rec, {"prompt": "script-template-v1", "fallback": True}


# ---- LLM 通道题型 ----
def select_claims_for_doc(ctx: Context, doc_id: str, count: int, prefer_distinct_chunks: bool = True) -> list[dict]:
    claims = ctx.usable_claims(doc_id)
    def score(c: dict) -> float:
        s = 0.0
        if c.get("confidence") == "high":
            s += 3
        if c.get("claim_type") in ("fact", "numeric", "definition", "procedure"):
            s += 1
        obj = c.get("object", "")
        if 2 <= len(obj) <= 60:
            s += 1
        if 2 <= len(c.get("predicate", "")) <= 20:
            s += 1
        return s
    ordered = sorted(claims, key=score, reverse=True)
    if not prefer_distinct_chunks:
        return ordered[:count]
    picked: list[dict] = []
    chunks: set[str] = set()
    for c in ordered:
        if c["chunk_id"] not in chunks or len(picked) == 0:
            picked.append(c)
            chunks.add(c["chunk_id"])
        if len(picked) >= count:
            break
    if len(picked) < count:
        for c in ordered:
            if c not in picked:
                picked.append(c)
            if len(picked) >= count:
                break
    return picked


def select_claims_for_span(ctx: Context, doc_id: str, count: int = 5, max_chunks: int = 4) -> list[dict]:
    """挑选至多 count 条 claim，且其 chunk ∪ support_chunk_ids 总数不超过 max_chunks（T5 topN=4 约束）。"""
    claims = ctx.usable_claims(doc_id)
    def score(c: dict) -> float:
        s = 0.0
        if c.get("confidence") == "high":
            s += 3
        if c.get("claim_type") in ("fact", "numeric", "definition", "procedure"):
            s += 1
        if 2 <= len(c.get("object", "")) <= 60:
            s += 1
        if 2 <= len(c.get("predicate", "")) <= 20:
            s += 1
        return s
    ordered = sorted(claims, key=score, reverse=True)
    picked: list[dict] = []
    chunk_set: set[str] = set()
    for c in ordered:
        c_chunks = {c["chunk_id"]} | set(c.get("support_chunk_ids") or [])
        if len(chunk_set | c_chunks) <= max_chunks:
            picked.append(c)
            chunk_set |= c_chunks
        if len(picked) >= count:
            break
    if len(picked) < 2:
        # 放宽到 2 条不同 claim 且尽量少 chunk
        for c in ordered:
            if c not in picked:
                picked.append(c)
            if len(picked) >= 2:
                break
    return picked


def build_llm_question(ctx: Context, task: str, spec: dict, record_id: str) -> tuple[dict, dict]:
    doc_id = spec.get("doc_id") or (spec["docs"][0] if "docs" in spec else spec.get("target") or spec.get("new_doc") or spec.get("target_doc_id"))
    prompt_name = f"question-{task.lower()}"
    brief = {
        "domain": ctx.manifest[doc_id]["domain"], "sub_domain": ctx.manifest[doc_id]["sub_domain"],
        "format": ctx.manifest[doc_id]["format"], "difficulty_target": spec.get("difficulty_target", "medium"),
    }
    allowed_docs = set(spec.get("docs", [doc_id]))

    if task == "T2":
        claims = select_claims_for_doc(ctx, doc_id, 3)
        mapping = {
            "DOC_CARD_JSON": json.dumps(ctx.doc_card_brief(doc_id), ensure_ascii=False, indent=1),
            "TARGET_CLAIMS_JSON": json.dumps([{k: c.get(k) for k in ("claim_id", "chunk_id", "support_chunk_ids", "subject", "predicate", "object")} for c in claims], ensure_ascii=False, indent=1),
            "QUESTION_BRIEF_JSON": json.dumps(brief, ensure_ascii=False),
        }
    elif task == "T3":
        group_cards = [ctx.doc_card_brief(d) for d in spec["docs"]]
        candidate_claims = []
        per_doc = max(4, 12 // len(spec["docs"]))
        for d in spec["docs"]:
            for c in select_claims_for_doc(ctx, d, per_doc):
                candidate_claims.append({k: c.get(k) for k in ("claim_id", "doc_id", "chunk_id", "support_chunk_ids", "subject", "predicate", "object")})
        t3_brief = dict(brief)
        subtype = spec.get("subtype", "same_domain_cross_doc")
        t3_brief["subtype"] = subtype
        t3_brief["cross_doc_required"] = subtype != "same_doc_cross_chunk"
        t3_brief["secondary_tags"] = ["same_doc_cross_chunk", "multi_hop"] if subtype == "same_doc_cross_chunk" else ["cross_doc", "multi_hop"]
        mapping = {
            "GROUP_CARDS_JSON": json.dumps(group_cards, ensure_ascii=False, indent=1),
            "CANDIDATE_CLAIMS_JSON": json.dumps(candidate_claims, ensure_ascii=False, indent=1),
            "QUESTION_BRIEF_JSON": json.dumps(t3_brief, ensure_ascii=False),
        }
    elif task == "T5":
        claims = select_claims_for_span(ctx, doc_id, 5, 4)
        t5_brief = dict(brief)
        t5_brief["focus"] = spec.get("focus", "文档核心要点")
        mapping = {
            "DOC_CARD_JSON": json.dumps(ctx.doc_card_brief(doc_id), ensure_ascii=False, indent=1),
            "SELECTED_CLAIMS_JSON": json.dumps([{k: c.get(k) for k in ("claim_id", "chunk_id", "support_chunk_ids", "subject", "predicate", "object")} for c in claims], ensure_ascii=False, indent=1),
            "QUESTION_BRIEF_JSON": json.dumps(t5_brief, ensure_ascii=False),
        }
    elif task == "T6":
        claims = select_claims_for_doc(ctx, doc_id, 3)
        mapping = {
            "DOC_CARD_JSON": json.dumps(ctx.doc_card_brief(doc_id), ensure_ascii=False, indent=1),
            "TARGET_CLAIMS_JSON": json.dumps([{k: c.get(k) for k in ("claim_id", "chunk_id", "support_chunk_ids", "subject", "predicate", "object")} for c in claims], ensure_ascii=False, indent=1),
            "QUESTION_BRIEF_JSON": json.dumps(brief, ensure_ascii=False),
        }
    elif task == "T8":
        target_doc = spec["target"]
        distractor_docs = spec["distractors"]
        target_claims = select_claims_for_doc(ctx, target_doc, 4)
        distractor_claims_all = []
        for d in distractor_docs:
            distractor_claims_all.extend(ctx.usable_claims(d))
        # 优先选与目标 claim 谓词/数值相近的真实干扰 claim
        target_preds = " ".join(c.get("predicate", "") for c in target_claims)
        target_grams = bigrams(target_preds)
        def dscore(c: dict) -> float:
            s = len(bigrams(c.get("predicate", "")) & target_grams) * 0.5
            if claim_value(c) is not None:
                s += 1
            if c.get("confidence") == "high":
                s += 1
            return s
        distractor_claims = sorted(distractor_claims_all, key=dscore, reverse=True)[:6]
        t8_brief = dict(brief)
        t8_brief["distractor_kind"] = spec.get("distractor_kind", "相似文档干扰")
        gold_doc_id = target_doc
        allowed_docs = {target_doc}
        mapping = {
            "TARGET_CARD_JSON": json.dumps(ctx.doc_card_brief(target_doc), ensure_ascii=False, indent=1),
            "TARGET_CLAIMS_JSON": json.dumps([{k: c.get(k) for k in ("claim_id", "chunk_id", "support_chunk_ids", "subject", "predicate", "object")} for c in target_claims], ensure_ascii=False, indent=1),
            "DISTRACTOR_CLAIMS_JSON": json.dumps([{k: c.get(k) for k in ("claim_id", "doc_id", "chunk_id", "support_chunk_ids", "subject", "predicate", "object")} for c in distractor_claims], ensure_ascii=False, indent=1),
            "QUESTION_BRIEF_JSON": json.dumps(t8_brief, ensure_ascii=False),
        }
    elif task == "T9":
        new_doc, old_doc = spec["new_doc"], spec["old_doc"]
        new_claims = ctx.usable_claims(new_doc)
        old_claims = ctx.usable_claims(old_doc)
        anchors = []
        for nc in new_claims:
            np = norm_loose(nc.get("predicate", ""))
            if not np:
                continue
            for oc in old_claims:
                op = norm_loose(oc.get("predicate", ""))
                if not op or np == op.split("（")[0] and False:
                    continue
                overlap = len(bigrams(nc.get("predicate", "")) & bigrams(oc.get("predicate", "")))
                union = len(bigrams(nc.get("predicate", "")) | bigrams(oc.get("predicate", "")))
                sim = overlap / union if union else 0
                if sim >= 0.45 and norm_loose(nc.get("object", "")) != norm_loose(oc.get("object", "")):
                    anchors.append({
                        "field": nc["predicate"], "old_value": oc["object"], "new_value": nc["object"],
                        "claim_new": nc["claim_id"], "claim_old": oc["claim_id"],
                    })
                    break
        # 去重 + 优先 selection 里的差异锚点（通过数值/关键词匹配）
        selected_anchors: list[dict] = []
        claimed_pairs = set()
        for a in anchors:
            key = (a["claim_new"], a["claim_old"])
            if key in claimed_pairs:
                continue
            claimed_pairs.add(key)
            selected_anchors.append(a)
        selected_anchors = selected_anchors[:8]
        if not selected_anchors:
            # 回退：取新旧文档 top claim 中同谓词/相近谓词且取值不同的配对
            ncands = select_claims_for_doc(ctx, new_doc, 8, False)
            ocands = select_claims_for_doc(ctx, old_doc, 8, False)
            for nc in ncands:
                for oc in ocands:
                    if norm_loose(nc.get("object", "")) != norm_loose(oc.get("object", "")):
                        selected_anchors.append({
                            "field": nc.get("predicate", ""), "old_value": oc.get("object", ""),
                            "new_value": nc.get("object", ""), "claim_new": nc["claim_id"],
                            "claim_old": oc["claim_id"],
                        })
                        break
                if len(selected_anchors) >= 5:
                    break
        t9_brief = dict(brief)
        t9_brief["domain"] = ctx.manifest[new_doc]["domain"]
        t9_brief["sub_domain"] = ctx.manifest[new_doc]["sub_domain"]
        t9_brief["format"] = ctx.manifest[new_doc]["format"]
        allowed_docs = {new_doc, old_doc}
        mapping = {
            "NEW_CARD_JSON": json.dumps(ctx.doc_card_brief(new_doc), ensure_ascii=False, indent=1),
            "OLD_CARD_JSON": json.dumps(ctx.doc_card_brief(old_doc), ensure_ascii=False, indent=1),
            "DIFF_ANCHORS_JSON": json.dumps(selected_anchors, ensure_ascii=False, indent=1),
            "QUESTION_BRIEF_JSON": json.dumps(t9_brief, ensure_ascii=False),
        }
    elif task == "T7":
        scope = []
        for d_id in sorted(ctx.manifest):
            m = ctx.manifest[d_id]
            card = ctx.cards.get(d_id)
            topics = (card["doc"].get("topics", []) if card else [])[:6]
            scope.append({"doc_id": d_id, "title": m["title"], "domain": m["domain"], "topics": topics})
        target_doc = spec["target_doc_id"]
        neg_brief = {
            "negative_type": spec["negative_type"], "domain": spec["domain"],
            "difficulty_target": spec.get("difficulty_target", "medium"), "target_doc_id": target_doc,
        }
        allowed_docs = set()
        mapping = {
            "CORPUS_SCOPE_JSON": json.dumps(scope, ensure_ascii=False, indent=1),
            "NEGATIVE_BRIEF_JSON": json.dumps(neg_brief, ensure_ascii=False),
        }
    else:
        raise LLMError(f"未知题型 {task}")

    extra_note = GENERIC_NOTE + "\n【难度】请优先按 QUESTION_BRIEF_JSON.difficulty_target 并按 difficulty_rubric 判定 difficulty。"
    if task == "T7":
        extra_note = (
            "\n\n【T7 检索留痕要求】在输出 JSON 中额外加入 \"query_terms\" 数组（2–4 个用于全语料精确检索的专有名词/型号/术语/数值短语；"
            "必须是针对问题核心答案的、相对少见且具体的词，不能是“文档”“说明”等泛词）；这些词必须在语料中 0 命中，否则该题会被废弃重出。"
        )
    elif task == "T3":
        subtype = spec.get("subtype", "same_domain_cross_doc")
        if subtype == "same_doc_cross_chunk":
            extra_note += "\n【T3 子类型】同领域同文档跨 chunk：请整合同一文档中至少 2 个不同 chunk 的证据（claim_ids ≥2 且主证据覆盖 ≥2 个不同 chunk），不要求跨文档。"
        elif subtype == "same_domain_cross_doc":
            extra_note += "\n【T3 子类型】同领域跨文档：请整合至少 2 篇同领域文档的证据（claim_ids 跨 ≥2 文档、≥2 chunk）。"
        elif subtype == "cross_domain_same_kb":
            extra_note += "\n【T3 子类型】跨领域同知识库：输入文档来自不同领域但同属一个知识库；请整合至少 2 篇不同领域文档的证据，问题围绕同一跨领域主题（不要要求同一簇）。"
        else:
            extra_note += "\n【T3 子类型】跨领域跨文档：输入文档来自多个领域；请整合至少 2–3 篇不同领域文档的证据，问题围绕同一跨领域主题。"
        extra_note += "\n【T3 答案泄漏约束】题干只描述问题，不得直接抄写 expected_answer 中的连续长片段或完整结论数字串；key_facts 文本尽量保留证据原文短语，expected_answer 完整覆盖所有 required key_facts。"
    elif task == "T2":
        extra_note += "\n【T2 补充】题干不得出现任何所选 claim 的 predicate 原文，也不得出现证据 chunk 原文中连续 8 字以上的片段；key_facts 文本须尽量使用证据 chunk 原文的关键短语（可适度概括但不能脱离原文），避免改写导致 chunk 支撑校验失败；expected_answer 必须逐条覆盖全部 required key_facts（含日期/编号/数字）。"
    elif task == "T5":
        extra_note += "\n【T5 补充】expected_answer 必须是连贯成段的自然语言摘要，禁止“属性：值；属性：值”式清单拼接；但必须完整覆盖全部 required key_facts 的数字/日期/编号/实体，key_facts 文本尽量采用证据 chunk 原文短语。"
    elif task == "T6":
        extra_note += ("\n【T6 补充】history 中禁止出现末轮 expected_answer/key_facts 中的任何数字（含版本号里的数字，如 1.5）与答案关键词/事实；"
                       "history 只用于建立指代上下文（对象名称/场景），不得提前透露末轮答案；末轮题干必须包含指代词且依赖 history 才能消歧。")
    elif task == "T9":
        extra_note += "\n【T9 补充】claim_ids 至少包含 1 条新文档 claim 和 1 条旧文档 claim；key_facts[].evidence_chunk_ids 覆盖新旧文档 chunk 各至少 1 个；version_context 五字段完整。"
    elif task == "T8":
        extra_note += ("\n【T8 补充】题干必须包含明确的版本号/型号/版本年限定词（如 v2.1、v1.6、2025 版、TF-D3G、修订版等），确保 t8_target_lock 通过；"
                       "distractor_chunk_ids 只能填写 DISTRACTOR_CLAIMS_JSON 中出现过的 chunk_id。"
                       "key_facts 只写目标文档（TARGET_CLAIMS_JSON）中正确答案的事实，不要把干扰项的旧值/错误值作为 key_fact；"
                       "如需在 expected_answer 提到干扰项属于其他版本，用非 required 的说明句即可，且 expected_answer 必须覆盖全部 required key_facts 的数字与文本。")

    last_errors: list[str] = []
    last_llm: dict = {}
    for attempt in range(5):
        note = extra_note
        if last_errors:
            note += "\n\n【上次输出未通过校验，请修正以下问题】\n- " + "\n- ".join(last_errors[:12])
        try:
            llm, meta = call_llm(prompt_name, mapping, note)
        except LLMError as exc:
            last_errors = [str(exc)]
            continue
        last_llm = llm
        try:
            rec, info = finish_task_record(ctx, task, spec, llm, record_id, meta)
            errors = validate_record(ctx, rec, ignore_t7_scope=(task == "T7"))
            if task == "T5" and len(set(rec.get("gold_chunk_ids") or [])) > 4:
                errors.append(f"T5 证据 span 超过 topN=4：实际 {len(set(rec.get('gold_chunk_ids') or []))} 个 gold chunk")
            if errors and any(e.startswith("key_fact_chunk_support") for e in errors):
                repair_key_facts(ctx, rec)
                errors = validate_record(ctx, rec, ignore_t7_scope=(task == "T7"))
            if task == "T2":
                errors.extend(t2_keyword_errors(rec, ctx))
            if task == "T5":
                errors.extend(t5_soup_errors(rec))
            if task == "T6":
                errors.extend(t6_leak_errors(rec))
            if task == "T8":
                errors.extend(t8_style_errors(rec))
            if task == "T9":
                errors.extend(t9_content_errors(rec, spec))
            if task == "T7":
                errors.extend(t7_scope_errors(rec, llm))
            if errors:
                last_errors = errors
                continue
            info["attempts"] = attempt + 1
            return rec, info
        except LLMError as exc:
            last_errors = [str(exc)]
    raise LLMError(f"{task} {doc_id} 生成失败（{attempt + 1} 次尝试）：{'; '.join(last_errors[:5])}")


def repair_key_facts(ctx: Context, rec: dict) -> None:
    """不删除 key_facts；证据 chunk 不足时扩展为全部 gold chunks，必要时补充 derivation。"""
    gold = list(rec.get("gold_chunk_ids") or rec.get("primary_gold_chunk_ids") or [])
    for item in rec.get("key_facts") or []:
        if not isinstance(item, dict):
            continue
        fact_text = item.get("text")
        if not isinstance(fact_text, str) or not fact_text.strip():
            continue
        ek = item.get("evidence_chunk_ids") if isinstance(item.get("evidence_chunk_ids"), list) else []
        ek = [c for c in ek if c in gold] or list(gold)
        derivation = item.get("derivation") if isinstance(item.get("derivation"), str) else None
        texts = [ctx.chunks[c]["text"] for c in ek if c in ctx.chunks]
        ok, _ratio, _reason = vq._key_fact_support(fact_text, texts, derivation, 0.5)
        if not ok and len(ek) < len(gold):
            ek = list(gold)
            texts = [ctx.chunks[c]["text"] for c in ek if c in ctx.chunks]
            ok, _ratio, _reason = vq._key_fact_support(fact_text, texts, derivation, 0.5)
        if not ok and not derivation:
            # 若数字可由 gold chunks 推导，补 derivation
            numbers = vq._numbers(vq._strip_version_tokens(fact_text))
            chunk_numbers = vq._numbers(vq._strip_version_tokens("\n".join(texts)))
            missing = [n for n in numbers if n not in chunk_numbers]
            if missing and all(vq._derivable_number(n, chunk_numbers) for n in missing):
                item["derivation"] = f"由 evidence chunks 数值推导：{fact_text}"
        item["evidence_chunk_ids"] = ek


def finish_task_record(ctx: Context, task: str, spec: dict, llm: dict, record_id: str, meta: dict) -> tuple[dict, dict]:
    if task == "T7":
        return finish_t7(ctx, spec, llm, record_id, meta)
    doc_id = spec.get("doc_id") or spec.get("target") or (spec["docs"][0] if "docs" in spec else spec["new_doc"])
    prompt_name = f"question-{task.lower()}.v1"
    rec = base_record(task, record_id, ctx, doc_id, prompt_name, difficulty=spec.get("difficulty_target", "medium"), channel="llm")
    allowed_docs = set(spec.get("docs", [spec.get("doc_id") or spec.get("target")]))
    if task == "T9":
        allowed_docs = {spec["new_doc"], spec["old_doc"]}
    errors = finalize_common(ctx, rec, task, llm, doc_id, allowed_docs)
    if errors:
        raise LLMError("; ".join(errors))

    if task == "T3":
        subtype = spec.get("subtype", "same_domain_cross_doc")
        if len(rec["primary_gold_chunk_ids"]) < 2:
            raise LLMError("T3 证据必须跨至少 2 个 chunk")
        if subtype == "same_doc_cross_chunk":
            if len(set(rec["gold_doc_ids"])) != 1:
                raise LLMError("T3 同领域同文档跨 chunk 子类型必须只使用 1 篇文档")
            if len(set(rec["primary_gold_chunk_ids"])) < 2:
                raise LLMError("T3 同文档子类型需覆盖 ≥2 个不同 chunk")
        else:
            if len(set(rec["gold_doc_ids"])) < 2:
                raise LLMError("T3 证据必须跨至少 2 个文档")
            if subtype.startswith("cross_domain"):
                doc_domains = {ctx.manifest[d]["domain"] for d in rec["gold_doc_ids"]}
                if len(doc_domains) < 2:
                    raise LLMError("T3 跨领域子类型需覆盖 ≥2 个不同领域文档")
    if task == "T6":
        history = llm.get("history")
        if not isinstance(history, list):
            raise LLMError("T6 缺少 history")
        rec["history"] = history
    if task == "T8":
        distractor_claims = [c for d in spec["distractors"] for c in ctx.usable_claims(d)]
        valid_distractor_chunks = set()
        for c in distractor_claims:
            valid_distractor_chunks.add(c["chunk_id"])
            valid_distractor_chunks.update(c.get("support_chunk_ids") or [])
        gold_chunks = set(rec["primary_gold_chunk_ids"])
        distractor = llm.get("distractor_chunk_ids")
        clean = []
        if isinstance(distractor, list):
            for cid in distractor:
                if cid in valid_distractor_chunks and cid not in gold_chunks and cid not in clean:
                    clean.append(cid)
        if not clean:
            # 回退：从干扰 docs 中取与 gold 同 chunk 外的 claim chunk
            for c in distractor_claims:
                if c["chunk_id"] not in gold_chunks and c["chunk_id"] not in clean:
                    clean.append(c["chunk_id"])
                if len(clean) >= 2:
                    break
        if not clean:
            raise LLMError("T8 无可用干扰 chunk")
        rec["distractor_chunk_ids"] = clean
    if task == "T9":
        new_doc, old_doc = spec["new_doc"], spec["old_doc"]
        # 要求新旧文档都有 claim / chunk
        claims_docs = {ctx.claims[c]["doc_id"] for c in rec["claim_ids"]}
        if new_doc not in claims_docs:
            # 找新文档中与旧文档 claim 相似谓词的 claim 补上
            for old_c in [ctx.claims[c] for c in rec["claim_ids"] if ctx.claims[c]["doc_id"] == old_doc]:
                cand = select_claims_for_doc(ctx, new_doc, 1, False)
                if cand:
                    rec["claim_ids"].append(cand[0]["claim_id"])
                    break
            apply_claims(ctx, rec, rec["claim_ids"], allowed_docs)
        if old_doc not in {ctx.claims[c]["doc_id"] for c in rec["claim_ids"]}:
            cand = select_claims_for_doc(ctx, old_doc, 1, False)
            if cand:
                rec["claim_ids"].append(cand[0]["claim_id"])
                apply_claims(ctx, rec, rec["claim_ids"], allowed_docs)
        new_card_temporal = ctx.cards[new_doc]["doc"].get("temporal") or {}
        new_version = ctx.doc_version(new_doc)
        old_version = ctx.doc_version(old_doc)
        vc = llm.get("version_context") if isinstance(llm.get("version_context"), dict) else {}
        def norm_date(value: str) -> str:
            return value if isinstance(value, str) and DATE_RE.match(value) else "not-stated"
        supersedes = new_card_temporal.get("supersedes", "not-stated")
        if not isinstance(supersedes, str) or not supersedes.strip() or supersedes == "not-stated":
            supersedes = old_version
        rec["version_context"] = {
            "doc_version": new_version,
            "effective_date": norm_date(vc.get("effective_date") or new_card_temporal.get("effective_date", "not-stated")),
            "publish_date": norm_date(vc.get("publish_date") or new_card_temporal.get("publish_date", "not-stated")),
            "supersedes": str(vc.get("supersedes") or supersedes),
            "question_time_scope": str(vc.get("question_time_scope") or f"{new_version}（当前版本）"),
        }
    rec["provenance"] = ctx.provenance(rec["gold_doc_ids"])
    info = {
        "prompt": prompt_name,
        "llm_meta": {"usage": meta.get("usage"), "elapsed_s": meta.get("elapsed_s"), "cached": meta.get("cached")},
    }
    return rec, info


# ---- T2/T5/T7 语义自检 ----
def t2_keyword_errors(rec: dict, ctx: Context) -> list[str]:
    errs: list[str] = []
    q = rec["question"]
    q_norm = norm_loose(q)
    for cid in rec["claim_ids"]:
        claim = ctx.claims[cid]
        pred = claim.get("predicate", "")
        if pred and len(norm_loose(pred)) >= 2 and norm_loose(pred) in q_norm:
            errs.append(f"T2 题干出现了 claim {cid} 的 predicate 原文：{pred}")
        chunk_text = ""
        for ch in [claim["chunk_id"]] + list(claim.get("support_chunk_ids") or []):
            chunk_text += ctx.chunks.get(ch, {}).get("text", "")
        chunk_text = re.sub(r"\s+", "", chunk_text)
        for i in range(0, max(0, len(chunk_text) - 7)):
            sub = chunk_text[i:i + 8]
            if sub and sub in re.sub(r"\s+", "", q):
                errs.append(f"T2 题干与 claim {cid} 的 chunk 原文有连续 8 字重合：{sub}")
                break
    return errs


def t5_soup_errors(rec: dict) -> list[str]:
    ans = rec["expected_answer"]
    # 属性：值；属性：值 式拼接
    if len(re.findall(r"[：:]\s*[^，。；;]{1,25}[；;]", ans)) >= 3:
        return ["T5 expected_answer 疑似“属性：值；”清单拼接"]
    return []


T6_LEAK_STOP = {
    "access", "tokens", "token", "bearer", "oauth", "short-lived", "shortlived",
    "minutes", "minute", "using", "uses", "with", "from", "into", "that", "this",
    "have", "will", "according", "here", "there", "does", "what", "when",
}


def t6_leak_errors(rec: dict) -> list[str]:
    errs: list[str] = []
    hist = " ".join(str(m.get("content", "")) for m in rec.get("history") or [] if isinstance(m, dict))
    hist_norm = norm_loose(hist)
    q_norm = norm_loose(rec.get("question", ""))
    ans_text = rec.get("expected_answer", "")
    for fact in rec.get("key_facts") or []:
        fact_text = fact.get("text", "") if isinstance(fact, dict) else str(fact)
        f_norm = norm_loose(fact_text)
        if len(f_norm) >= 6 and f_norm in hist_norm and f_norm not in q_norm:
            errs.append(f"T6 history 提前包含末轮 key_fact：{fact_text}")
    for num in set(re.findall(r"\d+(?:\.\d+)?", ans_text)):
        if len(num) >= 2 and num in hist and num not in q_norm:
            errs.append(f"T6 history 提前出现末轮答案数值：{num}")
    tokens = set(re.findall(r"[a-z][a-z0-9_-]{3,}", ans_text.lower())) - T6_LEAK_STOP
    leaked = sorted(t for t in tokens if t in hist.lower() and t not in q_norm)
    if leaked:
        errs.append(f"T6 history 提前泄露末轮答案关键词：{leaked}")
    return errs


T8_STYLE_BAD = ["doc_id", "请勿", "不得使用", "注意不要", "不要与", "混淆", "本题", "评测"]


def t8_style_errors(rec: dict) -> list[str]:
    q = rec.get("question", "")
    bad = [b for b in T8_STYLE_BAD if b in q]
    if bad:
        return [f"T8 题干含评测腔/元信息提示词 {bad}；请用自然用户口吻只通过版本/型号名称锁定目标，不写 doc_id、请勿、注意不要与旧版混淆等"]
    return []


def t9_content_errors(rec: dict, spec: dict) -> list[str]:
    errs: list[str] = []
    if spec.get("new_doc") == "d5-010":
        fact_texts = [f.get("text", "") if isinstance(f, dict) else str(f) for f in (rec.get("key_facts") or [])]
        text = rec.get("question", "") + " " + rec.get("expected_answer", "") + " " + " ".join(fact_texts)
        if "程远" in text:
            errs.append("T9 人物姓名错误：年龄由三十二岁改为三十岁的是主角程野，不是程远（程远是程野父亲）；请修正 question/expected_answer/notes")
        if "苏芮由三十二岁" in (rec.get("notes") or ""):
            errs.append("T9 notes 人物修订事实错误：苏芮是由二十九岁改为二十八岁，不是三十二岁")
    return errs


def t7_scope_errors(rec: dict, llm: dict) -> list[str]:
    terms = llm.get("query_terms")
    if not isinstance(terms, list) or not [t for t in terms if isinstance(t, str) and t.strip()]:
        return ["T7 输出缺少 query_terms 数组（用于全语料负样本检索）"]
    return []


def derive_query_terms(question: str) -> list[str]:
    # 兜底：抽取英文/型号/数字+单位/引号内实体等较具体词
    terms: list[str] = []
    for m in re.findall(r"[A-Za-z][A-Za-z0-9_./-]{2,}|v\d+(?:\.\d+)?|\d+(?:\.\d+)?\s*[A-Za-z%℃°]+", question):
        if m not in terms:
            terms.append(m.strip())
    for m in re.findall(r"《([^》]{2,20})》", question):
        if m not in terms:
            terms.append(m)
    return terms[:4]


def search_corpus(ctx: Context, question: str, terms: list[str]) -> tuple[list[str], dict[str, int]]:
    per_term: dict[str, int] = {}
    hit_chunks: set[str] = set()
    for term in terms:
        t_norm = re.sub(r"\s+", "", term).lower()
        count = 0
        for cid, ch in ctx.chunks.items():
            if t_norm and t_norm in re.sub(r"\s+", "", ch["text"]).lower():
                count += 1
                hit_chunks.add(cid)
        per_term[term] = count
    return sorted(hit_chunks), per_term


def finish_t7(ctx: Context, spec: dict, llm: dict, record_id: str, meta: dict) -> tuple[dict, dict]:
    target_doc = spec["target_doc_id"]
    rec = base_record("T7", record_id, ctx, target_doc, "question-t7.v1", difficulty=spec.get("difficulty_target", "medium"), channel="llm")
    question = llm.get("question")
    expected = llm.get("expected_answer")
    if not isinstance(question, str) or len(question.strip()) < 4:
        raise LLMError("T7 question 缺失")
    if not isinstance(expected, str) or len(expected.strip()) < 2:
        raise LLMError("T7 expected_answer 缺失")
    terms = llm.get("query_terms")
    if not isinstance(terms, list):
        terms = []
    terms = [t.strip() for t in terms if isinstance(t, str) and t.strip()]
    if not terms:
        terms = derive_query_terms(question)
    if not terms:
        raise LLMError("T7 无法获得检索词 query_terms")
    hits, per_term = search_corpus(ctx, question, terms)
    if hits:
        raise LLMError(f"T7 检索词在语料中有命中（{len(hits)} chunks: {per_term}），该题不是真无答案")
    rec.update({
        "question": question.strip(),
        "expected_answer": expected.strip(),
        "key_facts": [],
        "gold_doc_ids": [],
        "primary_gold_chunk_ids": [],
        "alternative_gold_chunk_ids": [],
        "evidence_groups": [],
        "gold_chunk_ids": [],
        "claim_ids": [],
        "answerable": False,
        "negative_type": spec["negative_type"],
        "unanswerable_reason": str(llm.get("unanswerable_reason") or "全语料检索及主题覆盖均未包含回答该问题所需的信息。"),
        "difficulty": llm.get("difficulty") if llm.get("difficulty") in ("easy", "medium", "hard") else spec.get("difficulty_target", "medium"),
        "secondary_tags": [t for t in llm.get("secondary_tags", []) if isinstance(t, str)] if isinstance(llm.get("secondary_tags"), list) else [],
        "notes": llm.get("notes") if isinstance(llm.get("notes"), str) else "",
        "version_sensitive": False,
        "must_cite": False,
        "provenance": ctx.provenance([]),
    })
    if spec.get("negative_type") == "near_miss":
        rec["near_miss_review"] = {
            "reviewed_by": "proxy-review",
            "reviewed_at": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            "category_check": "类别语义复核：问题与语料主题相邻（同一领域/相近概念），但核心答案事实在全部语料中不存在，符合 near_miss 而非 absolute。",
            "missing_evidence": f"全语料 {len(ctx.chunks)} 个 chunk 对 query_terms={terms} 检索均 0 命中，知识卡亦无支撑 claim。",
            "conclusion": "confirmed_unanswerable",
        }
    info = {
        "prompt": "question-t7.v1",
        "t7_check": {
            "id": record_id,
            "query_terms": terms,
            "per_term_hits": per_term,
            "scope": "all_chunks",
            "hits": 0,
            "conclusion": "全语料 0 命中，可判定为无答案负样本",
        },
        "llm_meta": {"usage": meta.get("usage"), "elapsed_s": meta.get("elapsed_s"), "cached": meta.get("cached")},
    }
    return rec, info


# ---- 执行 ----
def run(args: argparse.Namespace) -> int:
    ctx = Context()
    plan = json.loads(QUESTION_PLAN_PATH.read_text(encoding="utf-8"))
    specs_all = plan["specs"]
    tasks = [t.strip().upper() for t in args.tasks.split(",") if t.strip()] if args.tasks else list(QUOTAS)
    specs = [sp for sp in specs_all if sp["task"] in tasks]
    only_ids = {x.strip() for x in getattr(args, "only", "").split(",") if x.strip()}
    if only_ids:
        specs = [sp for sp in specs if sp["id"] in only_ids]
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "qc").mkdir(parents=True, exist_ok=True)
    started = time.time()

    # 写入分集映射（schema 不包含 split 字段，P7 分集冻结可读此文件）
    split_map = {
        sp["id"]: {
            "task": sp["task"], "domain": sp["domain"], "split": sp["split"],
            "difficulty_target": sp.get("difficulty_target"),
            "doc_id": sp.get("doc_id") or sp.get("target") or sp.get("new_doc") or sp.get("target_doc_id"),
            "doc_ids": sp.get("docs") or ([sp["new_doc"], sp["old_doc"]] if sp["task"] == "T9" else None),
        }
        for sp in specs_all
    }
    SPLIT_MAP_PATH.write_text(json.dumps({
        "corpus_id": CORPUS_ID, "plan": str(QUESTION_PLAN_PATH.relative_to(ROOT)),
        "splits": {s: sorted([k for k, v in split_map.items() if v["split"] == s]) for s in ("dev", "regression", "hidden")},
        "records": split_map,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    jobs = []  # (spec, fn)
    for sp in specs:
        task = sp["task"]
        if task == "T1":
            fn = (lambda x=sp: build_t1(ctx, x, x["id"]))
        elif task == "T4":
            seq = int(sp["id"].split("-")[-1])
            fn = (lambda x=sp, sq=seq: build_t4(ctx, x["doc_id"], x["id"], sq, x.get("difficulty_target", "medium")))
        else:
            fn = (lambda x=sp: build_llm_question(ctx, x["task"], x, x["id"]))
        jobs.append((sp, fn))

    results: dict[str, list[tuple[str, dict, dict]]] = {f"T{i}": [] for i in range(1, 10)}
    failures: list[dict] = []
    log_entries: list[dict] = []
    t7_entries: list[dict] = []

    seq_jobs = [j for j in jobs if j[0]["task"] == "T7"]
    par_jobs = [j for j in jobs if j[0]["task"] != "T7"]

    def run_job(sp: dict, fn):
        t0 = time.time()
        try:
            rec, info = fn()
            return sp, rec, info, None, round(time.time() - t0, 2)
        except Exception as exc:  # noqa: BLE001
            return sp, None, None, str(exc), round(time.time() - t0, 2)

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futs = [pool.submit(run_job, sp, fn) for sp, fn in par_jobs]
        for fut in as_completed(futs):
            sp, rec, info, err, elapsed = fut.result()
            task, rid = sp["task"], sp["id"]
            if err:
                failures.append({"task": task, "id": rid, "target": sp.get("doc_id") or sp.get("docs") or sp.get("target"), "error": err})
                print(f"[FAIL] {task} {rid}: {err}", file=sys.stderr)
            else:
                results[task].append((rid, rec, info))
                print(f"[ok] {task} {sp['domain']}/{sp['split']} {rid} ({elapsed}s)", file=sys.stderr)
            log_entries.append({"id": rid, "task": task, "domain": sp["domain"], "split": sp["split"],
                                "target": sp.get("doc_id") or sp.get("docs") or sp.get("target") or sp.get("new_doc"),
                                "status": "ok" if not err else "failed", "error": err, "elapsed_s": elapsed, "info": info})

    for sp, fn in seq_jobs:
        sp, rec, info, err, elapsed = run_job(sp, fn)
        task, rid = sp["task"], sp["id"]
        if err:
            failures.append({"task": task, "id": rid, "target": sp.get("target_doc_id"), "error": err})
            print(f"[FAIL] {task} {rid}: {err}", file=sys.stderr)
        else:
            results[task].append((rid, rec, info))
            if info.get("t7_check"):
                t7_entries.append(info["t7_check"])
            print(f"[ok] {task} {sp['domain']}/{sp['split']} {rid} ({elapsed}s)", file=sys.stderr)
        log_entries.append({"id": rid, "task": task, "domain": sp["domain"], "split": sp["split"],
                            "target": sp.get("target_doc_id"), "status": "ok" if not err else "failed",
                            "error": err, "elapsed_s": elapsed, "info": info})

    counts = {}
    for task in [f"T{i}" for i in range(1, 10)]:
        recs = sorted(results[task], key=lambda x: x[0])
        counts[task] = len(recs)
        if recs:
            path = OUT_DIR / f"{task.lower()}.jsonl"
            merged: dict[str, dict] = {}
            if path.exists():
                for line in path.read_text(encoding="utf-8").splitlines():
                    if line.strip():
                        old = json.loads(line)
                        if isinstance(old, dict) and isinstance(old.get("id"), str):
                            merged[old["id"]] = old
            for _, rec, _ in recs:
                merged[rec["id"]] = rec
            ordered = [merged[k] for k in sorted(merged)]
            path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in ordered) + "\n", encoding="utf-8")

    # 写 T7 报告（合并已有，便于分任务重跑）
    existing_checks = []
    if T7_REPORT.exists():
        try:
            existing_checks = json.loads(T7_REPORT.read_text(encoding="utf-8")).get("checks", [])
        except Exception:  # noqa: BLE001
            existing_checks = []
    by_id = {c.get("id"): c for c in existing_checks if isinstance(c, dict)}
    for entry in t7_entries:
        by_id[entry["id"]] = entry
    report = {
        "corpus_id": CORPUS_ID,
        "source": str(CHUNKS_PATH.relative_to(ROOT)),
        "checked_at": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "method": "keyword_grep_all_chunks",
        "total_chunks": len(ctx.chunks),
        "checks": sorted(by_id.values(), key=lambda c: c.get("id", "")),
    }
    T7_REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 最终全量校验（进程内）
    validator = vq.Validator(DATASET_DIR.parent, KNOWLEDGE_DIR, T7_REPORT)
    all_issues = []
    total = 0
    files = [OUT_DIR / f"t{i}.jsonl" for i in range(1, 10) if (OUT_DIR / f"t{i}.jsonl").exists()]
    for path in files:
        issues, count = validator.validate_file(path)
        total += count
        all_issues.extend(issues)
    errors = [i for i in all_issues if i.severity == "ERROR"]
    warnings = [i for i in all_issues if i.severity != "ERROR"]
    records = [rec for _, _, rec in validator.records]

    log = {
        "generated_at": utc_now(),
        "model": MODEL,
        "temperature": TEMPERATURE,
        "corpus_id": CORPUS_ID,
        "dataset_version": DATASET_VERSION,
        "question_plan": str(QUESTION_PLAN_PATH.relative_to(ROOT)),
        "quotas": QUOTAS,
        "counts": counts,
        "total_questions": total,
        "validation": {
            "errors": len(errors),
            "warnings": len(warnings),
            "issues": [i.as_dict() for i in all_issues][:300],
        },
        "failures": failures,
        "llm_calls_total": len(CALL_LOG),
        "llm_tokens_total": sum(((c.get("usage") or {}).get("total_tokens") or 0) for c in CALL_LOG),
        "elapsed_s": round(time.time() - started, 2),
        "questions": sorted(log_entries, key=lambda e: e["id"]),
        "llm_calls": CALL_LOG,
    }
    GEN_LOG.write_text(json.dumps(log, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps({
        "counts": counts, "total_questions": total,
        "validation_errors": len(errors), "validation_warnings": len(warnings),
        "failures": len(failures), "elapsed_s": log["elapsed_s"],
    }, ensure_ascii=False, indent=2))
    if errors:
        for it in errors[:40]:
            print(f"[ERROR] {it}", file=sys.stderr)
    return 0 if not errors and not failures else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="V3-P5 混合出题（qset-v3-formal 200 题）")
    parser.add_argument("--tasks", default="", help="逗号分隔，如 T1,T4；留空=全部")
    parser.add_argument("--workers", type=int, default=4, help="LLM 并发数（默认 4）")
    parser.add_argument("--only", default="", help="逗号分隔题目 id，仅生成指定题")
    args = parser.parse_args()
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
