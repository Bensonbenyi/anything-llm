#!/usr/bin/env python3
"""GLM（智谱 OpenAI 兼容端点）客户端：串行调用、1302/1305 退避重试、响应缓存落盘。

设计口径（V3-P1）：
- base_path 默认读 server/.env.development 的 GENERIC_OPEN_AI_BASE_PATH；
- model 默认读 GENERIC_OPEN_AI_MODEL_PREF（glm-5.3-flash）；
- api key 读 GENERIC_OPEN_AI_API_KEY，绝不写入缓存/日志；
- temperature=1（官方推荐），thinking 由端点默认开启；
- 1302（账户并发触顶）/1305（平台过载）与 HTTP 429/5xx 指数退避重试；
- 缓存按请求内容 SHA-256 落盘，重复调用可直接复用。

用法：
    python3 evals/corpus-full/tools/llm_client.py --smoke-doc d1-001
    python3 evals/corpus-full/tools/llm_client.py --smoke-doc d1-001 --output-dir evals/artifacts/v3-p1-smoke
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_ENV_FILE = ROOT / "server/.env.development"
DEFAULT_BASE_URL = "https://open.bigmodel.cn/api/paas/v4"
DEFAULT_MODEL = "glm-5.3-flash"
DEFAULT_CACHE_DIR = ROOT / "evals/artifacts/v3-llm-cache"
DEFAULT_MANIFEST = ROOT / "evals/corpus-full/manifest.json"
DEFAULT_CHUNKS = ROOT / "evals/datasets/corpus-full-v2-0dea63bde9bc/chunks.jsonl"
DEFAULT_PROMPT = ROOT / "evals/corpus-full/prompts/doc-knowledge-extract.v1.md"

RETRYABLE_HTTP = {429, 500, 502, 503, 504}
RETRYABLE_CODES = {1302, 1305}


class LLMError(RuntimeError):
    pass


class RetryableError(LLMError):
    pass


class ResponseFormatUnsupported(LLMError):
    pass


def load_env_file(path: Path) -> dict[str, str]:
    """极简 dotenv 解析，避免额外依赖。"""
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key.startswith("export "):
            key = key[len("export "):].strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        values[key] = value
    return values


def extract_json(text: str) -> dict:
    """从模型输出中提取 JSON 对象（容忍代码围栏与前后说明）。"""
    if not isinstance(text, str) or not text.strip():
        raise LLMError("模型返回内容为空")
    cleaned = text.strip()
    # 先直接解析整体 JSON；否则正文里的 Markdown 代码块（```bash ...```）会被误当成围栏截断
    try:
        value = json.loads(cleaned)
        if isinstance(value, dict):
            return value
    except json.JSONDecodeError:
        pass
    if not cleaned.startswith("{"):
        fence = re.search(r"```(?:json)?\s*(.*?)```", cleaned, flags=re.S)
        if fence:
            fence_body = fence.group(1).strip()
            try:
                value = json.loads(fence_body)
                if isinstance(value, dict):
                    return value
            except json.JSONDecodeError:
                pass
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        candidate = cleaned[start:end + 1]
        try:
            value = json.loads(candidate)
            if isinstance(value, dict):
                return value
        except json.JSONDecodeError as exc:
            raise LLMError(f"模型输出不是合法 JSON：{exc}; 原文前 500 字：{cleaned[:500]}") from exc
    raise LLMError(f"模型输出中未找到 JSON 对象：{cleaned[:500]}")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class LLMClient:
    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        temperature: float = 1.0,
        timeout: float = 600.0,
        max_retries: int = 5,
        cache_dir: Path | str | None = None,
        cache_enabled: bool = True,
        env_file: Path | str | None = None,
    ):
        env_path = Path(env_file) if env_file else DEFAULT_ENV_FILE
        env = load_env_file(env_path)
        self.api_key = api_key or env.get("GENERIC_OPEN_AI_API_KEY") or os.environ.get("GENERIC_OPEN_AI_API_KEY")
        if not self.api_key:
            raise LLMError(f"未找到 API key：请检查 {env_path} 的 GENERIC_OPEN_AI_API_KEY")
        self.base_url = (base_url or env.get("GENERIC_OPEN_AI_BASE_PATH") or os.environ.get("GENERIC_OPEN_AI_BASE_PATH") or DEFAULT_BASE_URL).rstrip("/")
        self.model = model or env.get("GENERIC_OPEN_AI_MODEL_PREF") or DEFAULT_MODEL
        self.temperature = float(temperature)
        self.timeout = float(timeout)
        self.max_retries = int(max_retries)
        self.cache_enabled = cache_enabled
        self.cache_dir = Path(cache_dir) if cache_dir else DEFAULT_CACHE_DIR
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.last_response: dict | None = None
        self.last_request: dict | None = None
        self.last_meta: dict | None = None
        self.call_log: list[dict] = []

    @property
    def endpoint(self) -> str:
        return f"{self.base_url}/chat/completions"

    def _cache_key(self, payload: dict) -> str:
        material = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(material.encode("utf-8")).hexdigest()

    def _cache_path(self, key: str) -> Path:
        return self.cache_dir / f"{key}.json"

    def _request(self, payload: dict) -> tuple[dict, float]:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            self.endpoint,
            data=data,
            method="POST",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
        )
        started = time.time()
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = response.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            code = None
            try:
                obj = json.loads(body)
                code = (obj.get("error") or {}).get("code") or obj.get("code")
            except Exception:  # noqa: BLE001
                pass
            if exc.code in RETRYABLE_HTTP or code in RETRYABLE_CODES:
                raise RetryableError(f"HTTP {exc.code}, code={code}: {body[:300]}") from exc
            if exc.code == 400 and "response_format" in payload and "response_format" in body.lower():
                raise ResponseFormatUnsupported(body[:300]) from exc
            raise LLMError(f"HTTP {exc.code}, code={code}: {body[:500]}") from exc
        except TimeoutError as exc:
            raise RetryableError(f"请求读超时（{self.timeout}s）") from exc
        except urllib.error.URLError as exc:
            raise RetryableError(f"网络错误：{exc.reason}") from exc
        elapsed = time.time() - started
        try:
            parsed = json.loads(body)
        except json.JSONDecodeError as exc:
            raise LLMError(f"响应不是 JSON：{body[:500]}") from exc
        return parsed, elapsed

    def chat(
        self,
        messages: list[dict],
        *,
        response_format: dict | None = None,
        max_tokens: int | None = None,
        extra: dict | None = None,
        use_cache: bool = True,
    ) -> dict:
        payload: dict = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
        }
        if response_format:
            payload["response_format"] = response_format
        if max_tokens:
            payload["max_tokens"] = max_tokens
        if extra:
            payload.update(extra)

        key = self._cache_key(payload)
        cache_path = self._cache_path(key)
        if self.cache_enabled and use_cache and cache_path.exists():
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            self.last_response = cached["response"]
            self.last_request = payload
            meta = cached.get("meta", {})
            meta.update({"cache_key": key, "cached": True})
            self.last_meta = meta
            return self.last_response

        attempt = 0
        while True:
            try:
                response, elapsed = self._request(payload)
                break
            except ResponseFormatUnsupported:
                payload.pop("response_format", None)
                key = self._cache_key(payload)
                cache_path = self._cache_path(key)
                if self.cache_enabled and use_cache and cache_path.exists():
                    cached = json.loads(cache_path.read_text(encoding="utf-8"))
                    self.last_response = cached["response"]
                    self.last_request = payload
                    self.last_meta = {**cached.get("meta", {}), "cache_key": key, "cached": True}
                    return self.last_response
                continue
            except RetryableError as exc:
                attempt += 1
                if attempt > self.max_retries:
                    raise LLMError(f"重试 {self.max_retries} 次仍失败：{exc}") from exc
                delay = min(60.0, 2.0 ** attempt) + random.uniform(0, 0.5)
                print(f"[retry] {exc}; {delay:.1f}s 后重试（{attempt}/{self.max_retries}）", file=sys.stderr)
                time.sleep(delay)

        usage = response.get("usage") or {}
        self.last_response = response
        self.last_request = payload
        self.last_meta = {
            "model": self.model,
            "temperature": self.temperature,
            "elapsed_s": round(elapsed, 3),
            "usage": usage,
            "cache_key": key,
            "cached": False,
            "created_at": utc_now(),
            "finish_reason": ((response.get("choices") or [{}])[0].get("finish_reason")),
        }
        if self.cache_enabled:
            cache_path.write_text(
                json.dumps({"meta": self.last_meta, "request": payload, "response": response}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        self.call_log.append(self.last_meta.copy())
        return response

    def chat_json(self, messages: list[dict], **kwargs) -> dict:
        response = self.chat(messages, **kwargs)
        choices = response.get("choices") or []
        if not choices:
            raise LLMError(f"响应缺少 choices：{json.dumps(response, ensure_ascii=False)[:500]}")
        message = choices[0].get("message") or {}
        content = message.get("content")
        if isinstance(content, list):
            content = "".join(part.get("text", "") if isinstance(part, dict) else str(part) for part in content)
        return extract_json(content or "")


def strip_document_metadata(text: str) -> str:
    return re.sub(r"<document_metadata>.*?</document_metadata>", "", text, flags=re.S).strip()


def load_doc_payload(doc_id: str, manifest_path: Path = DEFAULT_MANIFEST, chunks_path: Path = DEFAULT_CHUNKS) -> tuple[dict, list[dict]]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    doc = next((d for d in manifest["docs"] if d["id"] == doc_id), None)
    if doc is None:
        raise LLMError(f"manifest 中找不到文档 {doc_id}")
    chunks = []
    with chunks_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            record = json.loads(line)
            if record.get("corpus_doc_id") == doc_id:
                chunks.append({
                    "chunk_id": record["chunk_id"],
                    "chunk_index": record.get("chunk_index"),
                    "text": strip_document_metadata(record.get("text", "")),
                })
    chunks.sort(key=lambda x: x.get("chunk_index", 0))
    metadata = {
        "doc_id": doc["id"],
        "title": doc["title"],
        "domain": doc["domain"],
        "sub_domain": doc["sub_domain"],
        "format": doc["format"],
        "doc_version": doc.get("version_label") or doc.get("version") or "n/a",
    }
    return metadata, chunks


def render_template(template: str, mapping: dict[str, str]) -> str:
    rendered = template
    for key, value in mapping.items():
        rendered = rendered.replace("{{" + key + "}}", value)
    return rendered


def build_knowledge_extract_messages(
    doc_id: str,
    prompt_path: Path = DEFAULT_PROMPT,
    manifest_path: Path = DEFAULT_MANIFEST,
    chunks_path: Path = DEFAULT_CHUNKS,
) -> list[dict]:
    metadata, chunks = load_doc_payload(doc_id, manifest_path, chunks_path)
    template = prompt_path.read_text(encoding="utf-8")
    user_content = render_template(template, {
        "DOC_METADATA_JSON": json.dumps(metadata, ensure_ascii=False, indent=2),
        "CHUNKS_JSON": json.dumps(chunks, ensure_ascii=False, indent=2),
    })
    return [
        {"role": "system", "content": "你是一个严谨的中文 RAG 评测数据标注专家，只输出合法 JSON，不使用文档外的知识。"},
        {"role": "user", "content": user_content},
    ]


def run_smoke(args: argparse.Namespace) -> int:
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    client = LLMClient(
        model=args.model,
        temperature=args.temperature,
        timeout=args.timeout,
        max_retries=args.max_retries,
        cache_dir=output_dir / "llm-cache",
    )
    messages = build_knowledge_extract_messages(args.smoke_doc)
    doc_meta, chunks = load_doc_payload(args.smoke_doc)
    started = time.time()
    try:
        parsed = client.chat_json(messages, response_format={"type": "json_object"}, max_tokens=args.max_tokens)
        total_elapsed = time.time() - started
    except LLMError as exc:
        print(f"[FAIL] 冒烟调用失败：{exc}", file=sys.stderr)
        return 1

    raw_path = output_dir / f"{args.smoke_doc}.response.json"
    request_path = output_dir / f"{args.smoke_doc}.request.json"
    meta_path = output_dir / f"{args.smoke_doc}.meta.json"
    parsed_path = output_dir / f"{args.smoke_doc}.parsed.json"

    raw_path.write_text(json.dumps(client.last_response, ensure_ascii=False, indent=2), encoding="utf-8")
    request_path.write_text(json.dumps(client.last_request, ensure_ascii=False, indent=2), encoding="utf-8")
    parsed_path.write_text(json.dumps(parsed, ensure_ascii=False, indent=2), encoding="utf-8")

    issues = []
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from knowledge_schema import validate_card  # type: ignore

        chunk_index = {doc_meta["doc_id"]: {c["chunk_id"] for c in chunks}}
        issues = validate_card(parsed, chunk_index)
    except Exception as exc:  # noqa: BLE001
        issues = [{"severity": "ERROR", "code": "knowledge_schema_import_failed", "path": "$", "message": str(exc)}]

    meta = dict(client.last_meta or {})
    meta.update({
        "prompt": str(DEFAULT_PROMPT.relative_to(ROOT)),
        "doc_id": args.smoke_doc,
        "chunk_count": len(chunks),
        "total_elapsed_s": round(total_elapsed, 3),
        "response_path": str(raw_path.relative_to(ROOT)) if raw_path.is_relative_to(ROOT) else str(raw_path),
        "parsed_ok": bool(parsed),
        "knowledge_issue_count": len([i for i in issues if i.get("severity") == "ERROR"]),
    })
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    print(json.dumps({
        "doc_id": args.smoke_doc,
        "model": client.model,
        "cache_hit": client.last_meta.get("cached") if client.last_meta else None,
        "elapsed_s": client.last_meta.get("elapsed_s") if client.last_meta else None,
        "usage": client.last_meta.get("usage") if client.last_meta else None,
        "claims": len(parsed.get("claims", [])) if isinstance(parsed, dict) else None,
        "knowledge_issues": len([i for i in issues if i.get("severity") == "ERROR"]),
        "output_dir": str(output_dir),
    }, ensure_ascii=False, indent=2))
    if issues:
        print("[WARN] 知识卡结构校验存在问题：", file=sys.stderr)
        for it in issues:
            print(" ", it, file=sys.stderr)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="GLM 客户端与知识卡抽取冒烟")
    parser.add_argument("--smoke-doc", help="用指定文档跑一次知识卡抽取冒烟")
    parser.add_argument("--output-dir", default=str(ROOT / "evals/artifacts/v3-p1-smoke"), help="冒烟输出目录")
    parser.add_argument("--model", default=None, help="模型名（默认读环境变量）")
    parser.add_argument("--temperature", type=float, default=1.0, help="temperature（默认 1）")
    parser.add_argument("--timeout", type=float, default=600.0, help="单次请求超时秒数（thinking 开启时生成较慢）")
    parser.add_argument("--max-retries", type=int, default=5, help="可重试错误的最大重试次数")
    parser.add_argument("--max-tokens", type=int, default=24576, help="最大输出 token（thinking 默认开启，需预留充足额度）")
    args = parser.parse_args()
    if not args.smoke_doc:
        parser.error("请提供 --smoke-doc <doc_id>")
    return run_smoke(args)


if __name__ == "__main__":
    sys.exit(main())