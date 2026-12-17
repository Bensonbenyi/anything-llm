#!/usr/bin/env python3
"""V3-P8：pilot-v3.0 50 题真实 RAG 实测与 trace 采集。

口径：
- 题集：qset-v3-pilot/questions-all.jsonl（dataset_version=pilot-v3.0，50 题）；
- 被测链路：AnythingLLM 真实 HTTP API `POST /api/workspace/:slug/stream-chat`
  （workspace `rag-eval-corpus-full`，8,613 chunks；不改任何业务代码）；
- 逐题切换 workspace.chatMode：T6 = `chat`（多轮），其余 = `query`（与题目 chat_mode 一致）；
- 逐题隔离：每题开始前清空 workspace_chats，T6 按题目 `history` 预置真实 conversation history
  （写入 workspace_chats，等同于此前轮次已发生的对话），末轮问题走完整 RAG 链路；结束后再清空；
- tracing：服务端 `EVAL_TRACING_ENABLED=true`，请求头携带 `x-eval-run-id/case-id/variant/corpus-id`，
  运行后通过 Phoenix REST API 按 `eval.case_id` 取回 `trace_id` 与 span 摘要；
- 输出：`evals/artifacts/pilot-v3/` 下 `runs.jsonl`、`answers-for-judge.jsonl`、
  `run-manifest.json`、`sse/<question_id>.sse`。

用法：
    python3 evals/corpus-full/tools/run_pilot_v3.py --limit 2 --out-dir /tmp/pilot-v3-smoke
    python3 evals/corpus-full/tools/run_pilot_v3.py
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CORPUS_ID = "corpus-full-380f44b069fc"
DATASET_DIR = ROOT / "evals/datasets" / CORPUS_ID
QSET_DIR = DATASET_DIR / "qset-v3-pilot"
QUESTIONS_ALL = QSET_DIR / "questions-all.jsonl"
DATASET_VERSION = QSET_DIR / "dataset-version.json"
CHUNKS_PATH = DATASET_DIR / "chunks.jsonl"
DB_PATH = ROOT / "server/storage/anythingllm.db"
DEFAULT_OUT_DIR = ROOT / "evals/artifacts/pilot-v3"

WORKSPACE_SLUG = "rag-eval-corpus-full"
DEFAULT_BASE_URL = "http://localhost:3001"
DEFAULT_PHOENIX_URL = "http://localhost:6006"
DEFAULT_PHOENIX_PROJECT = "anythingllm-rag-eval"
DEFAULT_VARIANT = "baseline"

REFUSAL_PATTERNS = [
    "知识库中没有",
    "知识库中未",
    "知识库中不包含",
    "知识库未",
    "没有相关信息",
    "没有提到",
    "没有提及",
    "没有涉及",
    "没有介绍",
    "没有关于",
    "未提及",
    "未涉及",
    "未包含",
    "未提供",
    "未说明",
    "未找到相关",
    "并未提及",
    "并未涉及",
    "无法回答",
    "无法确定",
    "无法给出",
    "无法从",
    "无法基于",
    "没有足够",
    "不能确定",
    "no relevant information in this workspace",
]


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def env_value(key: str) -> str | None:
    env_path = ROOT / "server/.env.development"
    if not env_path.exists():
        return None
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith(f"{key}="):
            value = line.split("=", 1)[1].strip().strip("'\"")
            return value
    return None


def http_json(method: str, url: str, payload: dict | None = None, timeout: float = 30.0) -> dict:
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    return json.loads(raw) if raw.strip() else {}


def load_questions(path: Path) -> list[dict]:
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            out.append(json.loads(line))
    return out


def load_chunk_doc_map(path: Path) -> dict[str, str]:
    mapping: dict[str, str] = {}
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            rec = json.loads(line)
            cid = rec.get("chunk_id")
            if isinstance(cid, str):
                mapping[cid] = rec.get("corpus_doc_id", "")
    return mapping


def strip_think(text: str) -> tuple[str, int]:
    """剥离模型输出前导思考块，返回 (answer, think_chars)。"""
    if not text:
        return "", 0
    m = re.match(r"^\s*<think>(.*?)</think>\s*", text, flags=re.S)
    if m:
        return text[m.end():].strip(), len(m.group(1))
    # 兜底：部分流式拼接可能用其它换行包裹
    m2 = re.match(r"^\s*<think>(.*)$", text, flags=re.S)
    if m2:
        return "", len(m2.group(1))
    return text.strip(), 0


def detect_refusal(answer: str) -> tuple[bool, list[str]]:
    lowered = (answer or "").lower()
    matched = [p for p in REFUSAL_PATTERNS if p.lower() in lowered]
    return bool(matched), matched


def retrieval_metrics(retrieved: list[str], gold: list[str]) -> dict:
    gold_set = [g for g in gold if isinstance(g, str)]
    if not gold_set:
        return {"gold_chunks": 0, "hit": None, "recall": None, "mrr": None, "ndcg": None}
    retrieved = [r for r in retrieved if isinstance(r, str)]
    gold_unique = list(dict.fromkeys(gold_set))
    hits = sum(1 for g in gold_unique if g in set(retrieved))
    recall = hits / len(gold_unique)
    mrr = 0.0
    first_rank = None
    for idx, cid in enumerate(retrieved, 1):
        if cid in set(gold_unique):
            mrr = 1.0 / idx
            first_rank = idx
            break
    k = len(retrieved)
    dcg = 0.0
    for idx, cid in enumerate(retrieved[:k], 1):
        if cid in set(gold_unique):
            dcg += 1.0 / (2 ** 0)  # log2(idx+1) below
    # 重算带 log2 折扣的 DCG / IDCG
    import math

    dcg = 0.0
    for idx, cid in enumerate(retrieved, 1):
        if cid in set(gold_unique):
            dcg += 1.0 / math.log2(idx + 1)
    ideal_hits = min(len(gold_unique), k)
    idcg = sum(1.0 / math.log2(i + 1) for i in range(1, ideal_hits + 1)) if ideal_hits else 0.0
    ndcg = dcg / idcg if idcg else 0.0
    return {
        "gold_chunks": len(gold_unique),
        "hit": hits > 0,
        "hit_count": hits,
        "recall": recall,
        "first_gold_rank": first_rank,
        "mrr": mrr,
        "ndcg": ndcg,
        "retrieved_count": len(retrieved),
    }


def workspace_integrity(db_path: Path, slug: str, expected_chunks: int) -> dict:
    con = sqlite3.connect(db_path)
    try:
        row = con.execute(
            "SELECT id FROM workspaces WHERE slug = ?", (slug,)
        ).fetchone()
        if not row:
            raise SystemExit(f"workspace not found: {slug}")
        wid = row[0]
        chunks = con.execute(
            """
            SELECT COUNT(*) FROM document_vectors v
            JOIN workspace_documents d ON v.docId = d.docId
            WHERE d.workspaceId = ?
            """,
            (wid,),
        ).fetchone()[0]
        wdocs = con.execute(
            "SELECT COUNT(*) FROM workspace_documents WHERE workspaceId = ?", (wid,)
        ).fetchone()[0]
        cfg = con.execute(
            """
            SELECT chatMode, openAiTemp, topN, similarityThreshold, vectorSearchMode,
                   openAiHistory, openAiPrompt
            FROM workspaces WHERE id = ?
            """,
            (wid,),
        ).fetchone()
        return {
            "workspace_id": wid,
            "workspace_slug": slug,
            "chunks": int(chunks),
            "expected_chunks": expected_chunks,
            "chunks_match": int(chunks) == int(expected_chunks),
            "workspace_documents": int(wdocs),
            "config": {
                "chatMode": cfg[0],
                "openAiTemp": cfg[1],
                "topN": cfg[2],
                "similarityThreshold": cfg[3],
                "vectorSearchMode": cfg[4],
                "openAiHistory": cfg[5],
            },
        }
    finally:
        con.close()


def clear_workspace_history(db_path: Path, workspace_id: int) -> None:
    con = sqlite3.connect(db_path)
    try:
        con.execute("DELETE FROM workspace_chats WHERE workspaceId = ?", (workspace_id,))
        con.commit()
    finally:
        con.close()


def seed_history(db_path: Path, workspace_id: int, history: list[dict]) -> int:
    """把 T6 的 history（user/assistant 对）写成 workspace_chats 历史记录。"""
    con = sqlite3.connect(db_path)
    try:
        con.execute("DELETE FROM workspace_chats WHERE workspaceId = ?", (workspace_id,))
        pairs: list[tuple[str, str]] = []
        pending_user: str | None = None
        for msg in history:
            role = msg.get("role")
            content = msg.get("content", "")
            if role == "user":
                pending_user = content
            elif role == "assistant" and pending_user is not None:
                pairs.append((pending_user, content))
                pending_user = None
        base_ms = int(time.time() * 1000)
        for i, (prompt, reply) in enumerate(pairs):
            response = json.dumps(
                {
                    "text": reply,
                    "sources": [],
                    "type": "chat",
                    "attachments": [],
                    "metrics": {},
                },
                ensure_ascii=False,
            )
            con.execute(
                """
                INSERT INTO workspace_chats
                  (workspaceId, prompt, response, include, user_id, createdAt, lastUpdatedAt,
                   thread_id, api_session_id)
                VALUES (?, ?, ?, 1, NULL, ?, ?, NULL, NULL)
                """,
                (workspace_id, prompt, response, base_ms + i, base_ms + i),
            )
        con.commit()
        return len(pairs)
    finally:
        con.close()


def set_chat_mode(base_url: str, slug: str, mode: str) -> None:
    url = f"{base_url}/api/workspace/{slug}/update"
    res = http_json("POST", url, {"chatMode": mode})
    ws = res.get("workspace") or {}
    if ws.get("chatMode") != mode:
        raise RuntimeError(f"failed to set chatMode={mode}: {res.get('message')}")


def stream_chat(
    base_url: str,
    slug: str,
    message: str,
    headers: dict,
    timeout: float,
) -> tuple[dict, str]:
    url = f"{base_url}/api/workspace/{slug}/stream-chat"
    body = json.dumps(
        {"message": message, "attachments": [], "reasoningEffort": "low"},
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
            **headers,
        },
        method="POST",
    )
    started = time.monotonic()
    first_content_ms: float | None = None
    chunks: list[str] = []
    sources: list[dict] = []
    final: dict | None = None
    non_stream_text: str | None = None
    event_types: dict[str, int] = {}
    raw_lines: list[str] = []
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        for raw in resp:
            line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
            raw_lines.append(line)
            if not line.startswith("data: "):
                continue
            try:
                evt = json.loads(line[6:])
            except json.JSONDecodeError:
                continue
            etype = evt.get("type") or "unknown"
            event_types[etype] = event_types.get(etype, 0) + 1
            if etype == "textResponseChunk":
                txt = evt.get("textResponse")
                if isinstance(txt, str) and txt:
                    if first_content_ms is None:
                        first_content_ms = (time.monotonic() - started) * 1000.0
                    chunks.append(txt)
                if evt.get("sources"):
                    sources = evt["sources"]
            elif etype == "textResponse":
                txt = evt.get("textResponse")
                if isinstance(txt, str):
                    non_stream_text = txt
                    if first_content_ms is None:
                        first_content_ms = (time.monotonic() - started) * 1000.0
                if evt.get("sources"):
                    sources = evt["sources"]
            elif etype == "finalizeResponseStream":
                final = evt
            elif etype in ("abort", "error"):
                final = evt
    wall_ms = (time.monotonic() - started) * 1000.0
    raw_text = non_stream_text if non_stream_text is not None else "".join(chunks)
    answer, think_chars = strip_think(raw_text)
    error = None
    status = "ok"
    if final is not None and final.get("type") == "abort":
        error = final.get("error") or "aborted"
        status = "error"
    elif final is None and not raw_text:
        error = "no finalize event and no text"
        status = "error"
    elif final is None:
        status = "partial"
        error = "missing finalizeResponseStream"
    metrics = (final or {}).get("metrics") or {}
    result = {
        "status": status,
        "error": error,
        "raw_text": raw_text,
        "answer": answer,
        "think_chars": think_chars,
        "answer_chars": len(answer),
        "sources": sources,
        "non_stream_text": non_stream_text is not None,
        "latency_ms": round(wall_ms, 1),
        "wall_ttft_ms": round(first_content_ms, 1) if first_content_ms is not None else None,
        "metrics": metrics,
        "event_types": event_types,
        "finalize_error": (final or {}).get("error"),
        "chat_id": (final or {}).get("chatId"),
        "raw_sse": "\n".join(raw_lines),
    }
    return result, "\n".join(raw_lines)


def phoenix_find_trace(
    phoenix_url: str,
    project: str,
    run_id: str,
    case_id: str,
    not_before_iso: str,
    tries: int = 25,
    interval: float = 1.0,
) -> dict | None:
    """轮询 Phoenix span REST，按 eval.case_id + run_id 找本次 rag.chat 根 span。"""
    qs = urllib.parse.urlencode({"name": "rag.chat", "limit": 200})
    url = f"{phoenix_url}/v1/projects/{urllib.parse.quote(project)}/spans?{qs}"
    not_before = None
    if not_before_iso:
        try:
            not_before = datetime.fromisoformat(not_before_iso)
        except ValueError:
            not_before = None
    for _ in range(tries):
        try:
            data = http_json("GET", url, timeout=10.0)
            spans = data.get("data") or []
            matches = []
            for sp in spans:
                attrs = sp.get("attributes") or {}
                if attrs.get("eval.case_id") != case_id:
                    continue
                if attrs.get("eval.run_id") != run_id:
                    continue
                start = sp.get("start_time") or ""
                if not_before is not None and start:
                    try:
                        if datetime.fromisoformat(start) < not_before:
                            continue
                    except ValueError:
                        pass
                matches.append(sp)
            if matches:
                matches.sort(key=lambda s: s.get("start_time") or "")
                sp = matches[-1]
                return {
                    "trace_id": (sp.get("context") or {}).get("trace_id"),
                    "span_id": (sp.get("context") or {}).get("span_id"),
                    "start_time": sp.get("start_time"),
                    "end_time": sp.get("end_time"),
                    "matched_case_span": True,
                    "attributes": sp.get("attributes") or {},
                }
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            pass
        time.sleep(interval)
    return None


def phoenix_trace_summary(phoenix_url: str, project: str, trace_id: str) -> dict:
    qs = urllib.parse.urlencode({"trace_id": trace_id, "limit": 100})
    url = f"{phoenix_url}/v1/projects/{urllib.parse.quote(project)}/spans?{qs}"
    try:
        data = http_json("GET", url, timeout=15.0)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        return {"error": str(exc), "spans": []}
    spans = data.get("data") or []
    keep_attrs = {
        "retrieval.top_k",
        "retrieval.threshold",
        "retrieval.selected",
        "retrieval.candidates",
        "retrieval.candidates_before",
        "retrieval.candidates_after",
        "retrieval.search_limit",
        "context.backfilled",
        "context.n_docs_target",
        "context.final_chunk_ids",
        "context.token_count",
        "llm.model",
        "llm.temperature",
        "llm.prompt_tokens",
        "llm.completion_tokens",
        "llm.ttft_ms",
        "output.sources",
    }
    out = []
    for sp in spans:
        attrs = sp.get("attributes") or {}
        keep = {k: v for k, v in attrs.items() if k in keep_attrs}
        if "eval.case_id" in attrs:
            keep["eval.case_id"] = attrs["eval.case_id"]
        out.append(
            {
                "name": sp.get("name"),
                "span_kind": sp.get("span_kind"),
                "parent_id": sp.get("parent_id"),
                "start_time": sp.get("start_time"),
                "end_time": sp.get("end_time"),
                "status_code": sp.get("status_code"),
                "attributes": keep,
            }
        )
    out.sort(key=lambda s: s.get("start_time") or "")
    return {"trace_id": trace_id, "span_count": len(out), "spans": out}


def build_answer_record(rec: dict, qid: str) -> dict:
    citations = rec.get("citations") or []
    cited_ids = [c.get("chunk_id") for c in citations if c.get("chunk_id")]
    return {
        "id": qid,
        "question_id": qid,
        "answer": rec.get("answer", ""),
        "citations": cited_ids,
        "context_chunk_ids": rec.get("retrieved_chunk_ids") or cited_ids,
        "answer_source": "anythingllm_rag",
        "trace_id": rec.get("trace_id"),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--questions", default=str(QUESTIONS_ALL))
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--workspace-slug", default=WORKSPACE_SLUG)
    parser.add_argument("--phoenix-url", default=DEFAULT_PHOENIX_URL)
    parser.add_argument("--phoenix-project", default=DEFAULT_PHOENIX_PROJECT)
    parser.add_argument("--run-id", default="pilot-v3-p8-20261217")
    parser.add_argument("--variant", default=DEFAULT_VARIANT)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--ids", default=None)
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--retries", type=int, default=2)
    parser.add_argument("--trace-wait", type=float, default=40.0)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    sse_dir = out_dir / "sse"
    out_dir.mkdir(parents=True, exist_ok=True)
    sse_dir.mkdir(parents=True, exist_ok=True)
    runs_path = out_dir / "runs.jsonl"
    answers_path = out_dir / "answers-for-judge.jsonl"

    questions = load_questions(Path(args.questions))
    if args.ids:
        wanted = {x.strip() for x in args.ids.split(",") if x.strip()}
        questions = [q for q in questions if q.get("id") in wanted]
    if args.limit is not None:
        questions = questions[: args.limit]

    dataset_version = json.loads(DATASET_VERSION.read_text(encoding="utf-8"))
    expected_chunks = int(
        (dataset_version.get("corpus") or {}).get("chunk_count") or 0
    )
    integrity = workspace_integrity(DB_PATH, args.workspace_slug, expected_chunks)
    if not integrity["chunks_match"]:
        raise SystemExit(
            f"workspace chunks mismatch: {integrity['chunks']} != {expected_chunks}"
        )
    workspace_id = int(integrity["workspace_id"])
    chunk_doc_map = load_chunk_doc_map(CHUNKS_PATH)

    # 校验题目 gold chunk 是否都在 workspace 向量库中
    con = sqlite3.connect(DB_PATH)
    try:
        known = {
            r[0]
            for r in con.execute(
                """
                SELECT v.vectorId FROM document_vectors v
                JOIN workspace_documents d ON v.docId = d.docId
                WHERE d.workspaceId = ?
                """,
                (workspace_id,),
            )
        }
    finally:
        con.close()
    gold_missing = []
    for q in questions:
        for cid in q.get("gold_chunk_ids") or []:
            if cid not in known:
                gold_missing.append((q.get("id"), cid))
    integrity["gold_chunks_checked"] = sum(
        len(q.get("gold_chunk_ids") or []) for q in questions
    )
    integrity["gold_chunks_missing"] = gold_missing

    existing: dict[str, dict] = {}
    if args.resume and runs_path.exists():
        for line in runs_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rec = json.loads(line)
                existing[rec["question_id"]] = rec

    completion: dict[str, dict] = {}
    if args.resume and answers_path.exists():
        for line in answers_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                item = json.loads(line)
                completion[item["question_id"]] = item

    started_at = utc_now()
    print(
        f"[pilot-v3] run_id={args.run_id} questions={len(questions)} "
        f"workspace={args.workspace_slug} chunks={integrity['chunks']} "
        f"gold_missing={len(gold_missing)}",
        flush=True,
    )

    def write_runs() -> None:
        ordered = [r for r in existing.values()]
        order = {q["id"]: i for i, q in enumerate(questions)}
        ordered.sort(key=lambda r: (order.get(r["question_id"], 10**9), r.get("attempt", 0)))
        with runs_path.open("w", encoding="utf-8") as fh:
            for rec in ordered:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        answers = [
            build_answer_record(rec, rec["question_id"])
            for rec in ordered
            if rec.get("status") == "ok"
        ]
        with answers_path.open("w", encoding="utf-8") as fh:
            for item in answers:
                fh.write(json.dumps(item, ensure_ascii=False) + "\n")

    ok_count = 0
    for idx, q in enumerate(questions, 1):
        qid = q["id"]
        if args.resume and qid in existing and existing[qid].get("status") == "ok":
            print(f"[{idx}/{len(questions)}] {qid} skip (resume)", flush=True)
            ok_count += 1
            continue

        chat_mode = q.get("chat_mode") or "query"
        set_chat_mode(args.base_url, args.workspace_slug, chat_mode)
        clear_workspace_history(DB_PATH, workspace_id)
        seeded = 0
        if q.get("history"):
            seeded = seed_history(DB_PATH, workspace_id, q["history"])

        headers = {
            "x-eval-run-id": args.run_id,
            "x-eval-case-id": qid,
            "x-eval-variant": args.variant,
            "x-eval-corpus-id": CORPUS_ID,
        }
        attempts = []
        final_res: dict | None = None
        final_attempt = 0
        for attempt in range(1, args.retries + 2):
            attempt_started = utc_now()
            attempt_t0 = time.monotonic()
            try:
                res, raw_sse = stream_chat(
                    args.base_url,
                    args.workspace_slug,
                    q["question"],
                    headers,
                    args.timeout,
                )
                attempts.append(
                    {
                        "attempt": attempt,
                        "started_at": attempt_started,
                        "status": res["status"],
                        "error": res["error"],
                        "latency_ms": res["latency_ms"],
                    }
                )
                (sse_dir / f"{qid}.sse").write_text(raw_sse, encoding="utf-8")
                final_res = res
                final_attempt = attempt
                if res["status"] == "ok":
                    break
                # partial/error → 视作失败重试
                time.sleep(2.0)
            except Exception as exc:  # noqa: BLE001
                attempts.append(
                    {
                        "attempt": attempt,
                        "started_at": attempt_started,
                        "status": "exception",
                        "error": f"{type(exc).__name__}: {exc}",
                        "latency_ms": round((time.monotonic() - attempt_t0) * 1000.0, 1),
                    }
                )
                time.sleep(2.0)

        clear_workspace_history(DB_PATH, workspace_id)

        # 回查 Phoenix trace
        trace_info = None
        trace_summary = None
        if final_res is not None:
            trace_info = phoenix_find_trace(
                args.phoenix_url,
                args.phoenix_project,
                args.run_id,
                qid,
                str(attempts[0]["started_at"]) if attempts else "",
                tries=max(1, int(args.trace_wait)),
                interval=1.0,
            )
            if trace_info and trace_info.get("trace_id"):
                trace_summary = phoenix_trace_summary(
                    args.phoenix_url, args.phoenix_project, trace_info["trace_id"]
                )

        sources_out = []
        retrieved_ids = []
        if final_res is not None:
            for rank, src in enumerate(final_res.get("sources") or [], 1):
                cid = src.get("id")
                if not isinstance(cid, str):
                    continue
                retrieved_ids.append(cid)
                sources_out.append(
                    {
                        "chunk_id": cid,
                        "doc_id": chunk_doc_map.get(cid),
                        "title": src.get("title"),
                        "score": src.get("score"),
                        "rank": rank,
                        "text_preview": (src.get("text") or "")[:160],
                    }
                )

        gold_ids = [g for g in (q.get("gold_chunk_ids") or []) if isinstance(g, str)]
        r_metrics = retrieval_metrics(retrieved_ids, gold_ids)
        citation_precision = None
        if gold_ids and retrieved_ids:
            citation_precision = len(set(gold_ids) & set(retrieved_ids)) / len(retrieved_ids)
        refusal_flag = False
        refusal_matches: list[str] = []
        if q.get("primary_task") == "T7" and final_res is not None:
            refusal_flag, refusal_matches = detect_refusal(final_res.get("answer", ""))

        metrics = (final_res or {}).get("metrics") or {}
        record = {
            "question_id": qid,
            "id": qid,
            "run_id": args.run_id,
            "variant": args.variant,
            "corpus_id": CORPUS_ID,
            "dataset_version": dataset_version.get("dataset_version"),
            "primary_task": q.get("primary_task"),
            "secondary_tags": q.get("secondary_tags") or [],
            "domain": q.get("domain"),
            "sub_domain": q.get("sub_domain"),
            "difficulty": q.get("difficulty"),
            "format": q.get("format"),
            "chat_mode": chat_mode,
            "history_seeded_turns": seeded,
            "question": q["question"],
            "status": (final_res or {}).get("status", "error"),
            "error": (final_res or {}).get("error"),
            "attempts": attempts,
            "attempt_final": final_attempt,
            "answer": (final_res or {}).get("answer"),
            "answer_raw": (final_res or {}).get("raw_text"),
            "think_chars": (final_res or {}).get("think_chars"),
            "answer_chars": (final_res or {}).get("answer_chars"),
            "citations": sources_out,
            "retrieved_chunk_ids": retrieved_ids,
            "gold_chunk_ids": gold_ids,
            "gold_doc_ids": q.get("gold_doc_ids") or [],
            "must_cite": q.get("must_cite"),
            "answerable": q.get("answerable"),
            "retrieval_metrics": r_metrics,
            "citation_gold_precision": citation_precision,
            "t7_is_refusal": refusal_flag if q.get("primary_task") == "T7" else None,
            "t7_refusal_matches": refusal_matches if q.get("primary_task") == "T7" else [],
            "latency_ms": (final_res or {}).get("latency_ms"),
            "wall_ttft_ms": (final_res or {}).get("wall_ttft_ms"),
            "metrics": metrics,
            "token_metrics": {
                "prompt_tokens": metrics.get("prompt_tokens"),
                "completion_tokens": metrics.get("completion_tokens"),
                "total_tokens": metrics.get("total_tokens"),
                "output_tps": metrics.get("outputTps"),
                "server_duration_s": metrics.get("duration"),
                "server_ttft_ms": metrics.get("ttft_ms"),
                "model": metrics.get("model"),
                "provider": metrics.get("provider"),
            },
            "trace_id": (trace_info or {}).get("trace_id"),
            "trace_start_time": (trace_info or {}).get("start_time"),
            "trace_summary": trace_summary,
            "chat_id": (final_res or {}).get("chat_id"),
            "completed_at": utc_now(),
        }
        existing[qid] = record
        write_runs()
        if record["status"] == "ok":
            ok_count += 1
        print(
            f"[{idx}/{len(questions)}] {qid} task={q.get('primary_task')} "
            f"status={record['status']} latency={record['latency_ms']}ms "
            f"trace={record['trace_id']} "
            f"gold_recall={r_metrics.get('recall')} "
            f"refusal={record['t7_is_refusal']}",
            flush=True,
        )

    finished_at = utc_now()
    statuses: dict[str, int] = {}
    for rec in existing.values():
        statuses[rec.get("status", "unknown")] = (
            statuses.get(rec.get("status", "unknown"), 0) + 1
        )
    run_questions = [existing[q["id"]] for q in questions if q["id"] in existing]
    trace_ok = sum(1 for r in run_questions if r.get("trace_id"))
    manifest = {
        "run_id": args.run_id,
        "variant": args.variant,
        "corpus_id": CORPUS_ID,
        "dataset_version": dataset_version.get("dataset_version"),
        "qset_version": dataset_version.get("qset_version"),
        "workspace": integrity,
        "server": {
            "base_url": args.base_url,
            "phoenix_url": args.phoenix_url,
            "phoenix_project": args.phoenix_project,
            "tracing_enabled": True,
            "endpoint": "POST /api/workspace/:slug/stream-chat",
            "generation_max_tokens": env_value("GENERIC_OPEN_AI_MAX_TOKENS"),
            "model_token_limit": env_value("GENERIC_OPEN_AI_MODEL_TOKEN_LIMIT"),
            "reasoning_effort_requested": "low",
            "note": "AnythingLLM capability check reports reasoning effort none for glm-5.3-flash; thinking remains provider default enabled.",
        },
        "models": dataset_version.get("models"),
        "question_count": len(run_questions),
        "ok_count": statuses.get("ok", 0),
        "status_counts": statuses,
        "trace_count": trace_ok,
        "started_at": started_at,
        "finished_at": finished_at,
        "outputs": {
            "runs": str(runs_path),
            "answers_for_judge": str(answers_path),
            "sse_dir": str(sse_dir),
        },
        "resume": args.resume,
    }
    (out_dir / "run-manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2), flush=True)
    return 0 if statuses.get("ok", 0) == len(questions) and trace_ok == len(questions) else 1


if __name__ == "__main__":
    sys.exit(main())
