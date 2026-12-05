#!/usr/bin/env python3
"""回填 corpus-full manifest 的字数台账。

口径：
- 中文正文：CJK 汉字数（char_count_han）+ 非空白字符数（char_count_nonspace）
- XLSX：解析后文本（标题 + sheet 名 + 表头 + 单元格）的汉字数与非空白字符数
- D6 英文文档：同时记录英文单词数（char_count_words），供校验参考
"""

import json
import re
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
MANIFEST_PATH = BASE_DIR / "manifest.json"


def read_source_text(path: Path, fmt: str) -> str:
    if fmt == "xlsx":
        payload = json.loads(path.read_text(encoding="utf-8"))
        parts = [payload.get("title", ""), payload.get("subtitle", "")]
        for sheet in payload["sheets"]:
            parts.append(sheet["name"])
            parts.append("".join(sheet["headers"]))
            for row in sheet["rows"]:
                parts.append("".join(str(c) for c in row))
        return "".join(parts)
    return path.read_text(encoding="utf-8")


def count_han(text: str) -> int:
    return len(re.findall(r"[\u4e00-\u9fff]", text))


def count_nonspace(text: str) -> int:
    return len(re.sub(r"\s", "", text))


def count_words(text: str) -> int:
    return len(re.findall(r"[A-Za-z]+", text))


def main():
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    updated = 0
    for doc in manifest["docs"]:
        source = BASE_DIR / doc["source"]
        if not source.exists():
            print(f"[skip] {doc['id']}: 源文件缺失")
            continue
        text = read_source_text(source, doc["format"])
        doc["char_count_han"] = count_han(text)
        doc["char_count_nonspace"] = count_nonspace(text)
        doc["char_count_words"] = count_words(text)
        updated += 1
        print(
            f"[ok] {doc['id']}: han={doc['char_count_han']} "
            f"nonspace={doc['char_count_nonspace']} words={doc['char_count_words']}"
        )
    MANIFEST_PATH.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"\n已回填 {updated} 篇 -> {MANIFEST_PATH}")


if __name__ == "__main__":
    main()