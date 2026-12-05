#!/usr/bin/env python3
"""生成 corpus-full 的 source-sha256.json（800 篇原始源文件逐文件哈希）。

输出为 P4/P8 可复现清单的一部分：
- 文件集合哈希用于冻结语料版本；
- 任何源文件变更都必须体现为哈希变化，并触发 corpus_id 升级。
"""

import hashlib
import json
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
MANIFEST_PATH = BASE_DIR / "manifest.json"
OUTPUT_PATH = BASE_DIR / "source-sha256.json"


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    files = {}
    for doc in manifest["docs"]:
        source = BASE_DIR / doc["source"]
        if not source.exists():
            raise SystemExit(f"缺少源文件: {doc['source']}")
        files[doc["source"]] = sha256_of(source)

    collection = hashlib.sha256(
        "\n".join(f"{k}:{files[k]}" for k in sorted(files)).encode("utf-8")
    ).hexdigest()
    payload = {
        "corpus": manifest["corpus"],
        "corpus_version": manifest["corpus_version"],
        "algorithm": "sha256",
        "file_count": len(files),
        "collection_sha256": collection,
        "files": dict(sorted(files.items())),
    }
    OUTPUT_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"[ok] {len(files)} files -> {OUTPUT_PATH}")
    print(f"[ok] collection_sha256={collection}")


if __name__ == "__main__":
    main()