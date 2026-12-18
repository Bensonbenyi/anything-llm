#!/usr/bin/env python3
"""语料库 v2 多领域路径与账本加载辅助（供 D1–D8 流水线共用）。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CORPUS_DIR = ROOT / "evals/corpus-full"
LEDGER_DIR = CORPUS_DIR / "ledgers"
ARTIFACTS_ROOT = ROOT / "evals/artifacts/corpus-v2"

DOMAINS = [f"D{i}" for i in range(1, 9)]
LEDGER_GLOB = "d[1-8]-c*.json"


def domain_key(domain: str) -> str:
    domain = domain.strip().upper()
    if domain not in DOMAINS:
        raise SystemExit(f"未知领域: {domain}（应为 D1–D8）")
    return domain


def artifacts_dir(domain: str) -> Path:
    return ARTIFACTS_ROOT / domain_key(domain).lower()


def specs_path(domain: str) -> Path:
    return artifacts_dir(domain) / "doc-specs.json"


def generated_dir(domain: str) -> Path:
    return artifacts_dir(domain) / "generated"


def audits_dir(domain: str) -> Path:
    return artifacts_dir(domain) / "audits"


def qc_dir(domain: str) -> Path:
    return artifacts_dir(domain) / "qc"


def spotcheck_dir(domain: str) -> Path:
    return artifacts_dir(domain) / "spotcheck"


def ledger_files(domain: str | None = None) -> list[Path]:
    paths = sorted(LEDGER_DIR.glob(LEDGER_GLOB))
    if domain:
        domain = domain_key(domain)
        prefix = domain.lower() + "-"
        paths = [p for p in paths if p.name.startswith(prefix)]
    return paths


def load_ledgers(domain: str | None = None) -> dict[str, dict]:
    """返回 doc_id -> ledger 映射。"""
    out: dict[str, dict] = {}
    for path in ledger_files(domain):
        ledger = json.loads(path.read_text(encoding="utf-8"))
        for d in ledger.get("documents", []):
            if isinstance(d, dict) and isinstance(d.get("doc_id"), str):
                out[d["doc_id"]] = ledger
    return out


def load_ledgers_list(domain: str | None = None) -> list[dict]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in ledger_files(domain)]


def load_specs(domain: str, path: Path | str | None = None) -> list[dict]:
    p = Path(path) if path else specs_path(domain)
    return json.loads(p.read_text(encoding="utf-8"))["docs"]
