#!/usr/bin/env python3
"""语料库 v2 内容一致性辅助：中文数字/日期/单位归一化与数值落文检查。

被 generate_corpus_v2.py（生成反馈门）与 qc_corpus_v2.py（程序质检）复用。
"""
from __future__ import annotations

import re

CN_DIGITS = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
CN_UNITS = {"十": 10, "百": 100, "千": 1000}
CN_SEQ_RE = re.compile(r"[零〇一二两三四五六七八九十百千]+")

UNIT_SYNONYMS = {
    "bar": ["巴"],
    "W": ["瓦"],
    "kW": ["千瓦"],
    "mAh": ["毫安时"],
    "L": ["升"],
    "kg": ["千克", "公斤"],
    "mm": ["毫米"],
    "cm": ["厘米"],
    "dB(A)": ["分贝"],
    "m³/h": ["立方米/小时", "立方米每小时", "m3/h"],
    "°C": ["摄氏度", "度"],
    "天": ["日"],
    "分钟": ["min"],
    "小时": ["时"],
    "年": [],
    "个月": ["月"],
    "%": ["百分之"],
    "匹": ["匹"],
    "套": ["套"],
}


def cn_seq_to_int(seq: str) -> int:
    total = 0
    current = 0
    for ch in seq:
        if ch in CN_DIGITS:
            current = CN_DIGITS[ch]
        elif ch in CN_UNITS:
            unit = CN_UNITS[ch]
            if current == 0:
                current = 1
            total += current * unit
            current = 0
    return total + current


def _replace_cn_seq(match: re.Match) -> str:
    seq = match.group(0)
    # 跳过单字虚词组合（如“十分”“一直”等无法可靠判定）；数值检查只需覆盖数字序列
    if seq in ("一", "十", "百", "千"):
        return str(cn_seq_to_int(seq))
    try:
        return str(cn_seq_to_int(seq))
    except Exception:  # noqa: BLE001
        return seq


def normalize_for_numbers(text: str) -> str:
    """把中文数字/周/年月写法转为阿拉伯数字形态，用于数值/版本值比对。"""
    t = str(text or "")
    # 常见周期表达
    for cn, days in (("一周", 7), ("两周", 14), ("三周", 21), ("四周", 28), ("半个月", 15)):
        t = t.replace(cn, f"{days}天")
    # 日期写法：2024 年 11 月 → 2024-11
    t = re.sub(r"(\d{4})\s*年\s*(\d{1,2})\s*月", r"\1-\2", t)
    t = CN_SEQ_RE.sub(_replace_cn_seq, t)
    return t


def extract_number_values(text: str) -> list[float]:
    t = normalize_for_numbers(text).replace(",", "")
    out = []
    for tok in re.findall(r"\d+(?:\.\d+)?", t):
        try:
            out.append(float(tok))
        except ValueError:
            pass
    return out


def numbers_in_text(content: str, value_text: str) -> list[str]:
    """返回 value_text 中未在 content 出现的数字串（按数值比较，兼容 06/6、0.90/0.9）。"""
    content_nums = set(extract_number_values(content))
    missing = []
    for tok in re.findall(r"\d+(?:\.\d+)?", str(value_text).replace(",", "")):
        try:
            val = float(tok)
        except ValueError:
            continue
        if val not in content_nums:
            missing.append(tok)
    return missing


def unit_in_text(content: str, unit: str) -> bool:
    if not unit:
        return True
    norm = normalize_for_numbers(content).replace(" ", "")
    if unit.replace(" ", "") in norm:
        return True
    for syn in UNIT_SYNONYMS.get(unit, []):
        if syn in norm:
            return True
    return False


def value_in_text(content: str, value: object) -> bool:
    """判断版本变更的 old/new 值是否出现在正文（先按数字匹配，再按归一化文本）。"""
    raw = str(value or "")
    nums = re.findall(r"\d+(?:\.\d+)?", raw.replace(",", ""))
    if nums:
        content_nums = set(extract_number_values(content))
        return all(float(n) in content_nums for n in nums)
    target = normalize_for_numbers(raw)
    target = re.sub(r"[\s，,。；;：:、（）()\-–—/]+", "", target).lower()
    if not target:
        return True
    hay = normalize_for_numbers(content)
    hay = re.sub(r"[\s，,。；;：:、（）()\-–—/]+", "", hay).lower()
    if target in hay:
        return True
    # 非数值的英文说明型版本值：允许自然改写，但关键实词 token 须全部出现（供审计继续做语义核对）
    if re.search(r"[a-z]", raw.lower()):
        raw_tokens = [t for t in re.findall(r"[a-z0-9]+", raw.lower()) if len(t) >= 3]
        content_tokens = set(re.findall(r"[a-z0-9]+", normalize_for_numbers(content).lower()))
        if raw_tokens and all(any(t in ct or ct in t for ct in content_tokens) for t in raw_tokens):
            return True
    return False


def content_text(doc: dict) -> str:
    c = doc.get("content")
    if isinstance(c, str):
        return c
    parts = [str(doc.get("metadata", {}).get("title", "")), str(doc.get("metadata", {}).get("fictional_disclaimer", ""))]
    for sheet in (c or {}).get("sheets", []):
        parts.append(str(sheet.get("name", "")))
        parts.extend(str(h) for h in sheet.get("headers", []))
        for row in sheet.get("rows", []):
            parts.extend(str(x) for x in row)
        parts.append("")
    return " | ".join(parts)


def check_document_consistency(doc: dict) -> list[dict]:
    """生成验收与 QC 共用的内容一致性检查（返回 ERROR 级问题）。"""
    issues: list[dict] = []
    txt = content_text(doc)
    if "虚构" not in txt:
        issues.append({"code": "disclaimer_missing_in_content", "path": "content", "severity": "ERROR", "message": "正文未包含虚构声明"})
    for item in doc.get("numeric_facts_used") or []:
        val = str(item.get("value_text_used", ""))
        missing = numbers_in_text(txt, val)
        if missing:
            issues.append({
                "code": "numeric_value_not_in_content",
                "path": "content",
                "severity": "ERROR",
                "message": f"numeric_facts_used {item.get('fact_id')} 数值 {missing} 未出现在正文",
            })
    # 版本变更：old/new 值都未出现才算 ERROR；只缺一侧由 QC 记 WARN
    for item in doc.get("version_changes_used") or []:
        old_ok = value_in_text(txt, item.get("old_value"))
        new_ok = value_in_text(txt, item.get("new_value"))
        if not old_ok and not new_ok:
            issues.append({
                "code": "version_change_not_in_content",
                "path": "content",
                "severity": "ERROR",
                "message": f"{item.get('change_id')} 新旧值均未出现在正文",
            })
    return issues
