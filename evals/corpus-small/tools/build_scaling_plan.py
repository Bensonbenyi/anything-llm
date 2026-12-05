#!/usr/bin/env python3
"""任务 5.5-A：生成 420 题正式基线的配额表。

固定输入：
1. corpus-small 的 manifest（80 篇文档、子领域与格式）；
2. 2026-12-05 拍板的 domain × type 目标矩阵；
3. dev/test/regression、难度与题型难度目标。

输出：
  evals/datasets/corpus-small-0e483c54a04d/scaling/target-matrix.json

分配规则：
- 子领域题量按子领域文档数比例分配（最大余数法）；
- 子领域 × 题型按子领域题量 × 题型总量的比例分配（最大余数 + 余数补偿），
  并保证每个领域内行和（子领域题量）与列和（题型题量）精确等于目标；
- 每篇文档题量在子领域内尽量均分，目标 5–6 题/篇，硬上限 6；
- 格式配额按领域内文档格式比例分配，生成题时 gold 文档格式必须与题目 format 一致。

用法：
  python3 evals/corpus-small/tools/build_scaling_plan.py
  python3 evals/corpus-small/tools/build_scaling_plan.py --check
"""

import argparse
import collections
import json
import math
import os

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
CORPUS_DIR = os.path.join(ROOT, "evals", "corpus-small")
DATASET_DIR = os.path.join(ROOT, "evals", "datasets", "corpus-small-0e483c54a04d")
CORPUS_ID = "corpus-small-0e483c54a04d"
OUT_DIR = os.path.join(DATASET_DIR, "scaling")
OUT_PATH = os.path.join(OUT_DIR, "target-matrix.json")

TYPES = ["T1", "T2", "T3", "T4", "T5", "T6", "T7", "T8", "T9"]
FORMATS = ["pdf", "docx", "xlsx", "md"]

# 2026-12-05 拍板：从 PoC 168 扩到正式基线 420（每类 >= 30）
TARGET_TYPES = {
    "D1": {"T1": 10, "T2": 6, "T3": 7, "T4": 9, "T5": 4, "T6": 3, "T7": 7, "T8": 3, "T9": 4},
    "D2": {"T1": 10, "T2": 6, "T3": 7, "T4": 5, "T5": 4, "T6": 3, "T7": 7, "T8": 7, "T9": 4},
    "D3": {"T1": 10, "T2": 7, "T3": 7, "T4": 3, "T5": 4, "T6": 3, "T7": 7, "T8": 7, "T9": 4},
    "D4": {"T1": 10, "T2": 8, "T3": 7, "T4": 6, "T5": 4, "T6": 3, "T7": 7, "T8": 3, "T9": 4},
    "D5": {"T1": 10, "T2": 7, "T3": 7, "T4": 3, "T5": 4, "T6": 8, "T7": 7, "T8": 3, "T9": 4},
    "D6": {"T1": 10, "T2": 7, "T3": 7, "T4": 8, "T5": 4, "T6": 3, "T7": 7, "T8": 3, "T9": 4},
    "D7": {"T1": 10, "T2": 6, "T3": 7, "T4": 8, "T5": 4, "T6": 3, "T7": 7, "T8": 3, "T9": 4},
    "D8": {"T1": 10, "T2": 5, "T3": 7, "T4": 6, "T5": 4, "T6": 6, "T7": 7, "T8": 3, "T9": 4},
}

# dev/test/regression：D1/D2/D5/D6 为 53 题（regression 8），其余 52 题（regression 7）
SPLIT_BY_DOMAIN = {
    "D1": {"dev": 25, "test": 20, "regression": 8},
    "D2": {"dev": 25, "test": 20, "regression": 8},
    "D3": {"dev": 25, "test": 20, "regression": 7},
    "D4": {"dev": 25, "test": 20, "regression": 7},
    "D5": {"dev": 25, "test": 20, "regression": 8},
    "D6": {"dev": 25, "test": 20, "regression": 8},
    "D7": {"dev": 25, "test": 20, "regression": 7},
    "D8": {"dev": 25, "test": 20, "regression": 7},
}

# 难度总量 120/160/140；53 题领域 hard 18，52 题领域 hard 17
DIFFICULTY_BY_DOMAIN = {
    d: {"easy": 15, "medium": 20, "hard": 18 if sum(TARGET_TYPES[d].values()) == 53 else 17}
    for d in TARGET_TYPES
}

# 题型 × 难度目标（全局）；用于批次计划的难度控制
DIFFICULTY_BY_TYPE = {
    "T1": {"easy": 80, "medium": 0, "hard": 0},
    "T2": {"easy": 14, "medium": 32, "hard": 6},
    "T3": {"easy": 0, "medium": 26, "hard": 30},
    "T4": {"easy": 2, "medium": 30, "hard": 16},
    "T5": {"easy": 0, "medium": 32, "hard": 0},
    "T6": {"easy": 0, "medium": 25, "hard": 7},
    "T7": {"easy": 24, "medium": 0, "hard": 32},
    "T8": {"easy": 0, "medium": 15, "hard": 17},
    "T9": {"easy": 0, "medium": 0, "hard": 32},
}

# 分批口径（2026-12-05 用户拍板：按题型批次）
BATCHES = [
    {"id": "5.5-B", "name": "路径 B 补 T1+T2", "types": ["T1", "T2"], "new_questions": 81},
    {"id": "5.5-C", "name": "路径 B 补 T3+T4+T5", "types": ["T3", "T4", "T5"], "new_questions": 77},
    {"id": "5.5-D", "name": "路径 A 补 T6", "types": ["T6"], "new_questions": 19},
    {"id": "5.5-E", "name": "路径 A 补 T7", "types": ["T7"], "new_questions": 32},
    {"id": "5.5-F", "name": "路径 A 补 T8", "types": ["T8"], "new_questions": 19},
    {"id": "5.5-G", "name": "路径 A 补 T9", "types": ["T9"], "new_questions": 24},
]


def largest_remainder(weights, total):
    """按权重比例分配整数配额，最大余数法保证总和为 total。"""
    weight_sum = sum(weights)
    if weight_sum <= 0:
        weights = [1] * len(weights)
        weight_sum = len(weights)
    raw = [w * total / weight_sum for w in weights]
    result = [math.floor(x) for x in raw]
    remain = total - sum(result)
    order = sorted(range(len(raw)), key=lambda i: raw[i] - result[i], reverse=True)
    for i in order[:remain]:
        result[i] += 1
    return result


def round_to_row_col_totals(matrix, row_totals, col_totals):
    """在最大余数初始矩阵上做整行/整列补偿，保持行和与列和精确。"""
    rows = len(row_totals)
    cols = len(col_totals)
    result = [[math.floor(v) for v in row] for row in matrix]
    row_need = [row_totals[i] - sum(result[i]) for i in range(rows)]
    col_need = [col_totals[j] - sum(result[i][j] for i in range(rows)) for j in range(cols)]
    while sum(row_need) > 0:
        candidates = []
        for i in range(rows):
            if row_need[i] <= 0:
                continue
            for j in range(cols):
                if col_need[j] <= 0:
                    continue
                candidates.append((matrix[i][j] - result[i][j], i, j))
        candidates.sort(reverse=True)
        _, i, j = candidates[0]
        result[i][j] += 1
        row_need[i] -= 1
        col_need[j] -= 1
    assert all(v == 0 for v in row_need), row_need
    assert all(v == 0 for v in col_need), col_need
    return result


def load_json(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def load_current_questions():
    """读取已产出的 168 题，用于输出每类/每域的既有数量与增量。"""
    import glob

    files = sorted(glob.glob(os.path.join(DATASET_DIR, "path-a", "*.jsonl")))
    files += sorted(glob.glob(os.path.join(DATASET_DIR, "path-b", "synthesized-t*.jsonl")))
    current = {}
    for path in files:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                question = json.loads(line)
                key = (question["domain"], question["category"])
                current[key] = current.get(key, 0) + 1
    return current


def build_plan():
    manifest = load_json(os.path.join(CORPUS_DIR, "manifest.json"))
    docs = manifest["docs"]
    current = load_current_questions()

    docs_by_domain = collections.defaultdict(list)
    docs_by_subdomain = collections.defaultdict(list)
    for doc in docs:
        docs_by_domain[doc["domain"]].append(doc)
        docs_by_subdomain[(doc["domain"], doc["sub_domain"])].append(doc)

    type_totals = {t: sum(TARGET_TYPES[d][t] for d in TARGET_TYPES) for t in TYPES}
    assert sum(type_totals.values()) == 420, type_totals
    assert all(v >= 30 for v in type_totals.values()), type_totals
    assert {t: sum(DIFFICULTY_BY_TYPE[t].values()) for t in TYPES} == type_totals
    assert sum(v["easy"] for v in DIFFICULTY_BY_TYPE.values()) == 120
    assert sum(v["medium"] for v in DIFFICULTY_BY_TYPE.values()) == 160
    assert sum(v["hard"] for v in DIFFICULTY_BY_TYPE.values()) == 140
    assert sum(sum(v.values()) for v in DIFFICULTY_BY_DOMAIN.values()) == 420

    domains_out = {}
    for domain in sorted(TARGET_TYPES):
        domain_docs = docs_by_domain[domain]
        subdomains = sorted({doc["sub_domain"] for doc in domain_docs})
        sub_quotas = largest_remainder(
            [len(docs_by_subdomain[(domain, sub)]) for sub in subdomains],
            sum(TARGET_TYPES[domain].values()),
        )
        domain_total = sum(TARGET_TYPES[domain].values())
        type_targets = [TARGET_TYPES[domain][t] for t in TYPES]

        initial = [
            [sub_quotas[i] * type_targets[j] / domain_total for j in range(len(TYPES))]
            for i in range(len(subdomains))
        ]
        matrix = round_to_row_col_totals(initial, sub_quotas, type_targets)

        subdomains_out = {}
        for i, subdomain in enumerate(subdomains):
            sub_docs = sorted(docs_by_subdomain[(domain, subdomain)], key=lambda d: d["id"])
            quota = sub_quotas[i]
            base = quota // len(sub_docs)
            extra = quota % len(sub_docs)
            per_doc = {}
            for index, doc in enumerate(sub_docs):
                per_doc[doc["id"]] = base + (1 if index < extra else 0)
            assert 4 <= min(per_doc.values()) and max(per_doc.values()) <= 6, per_doc
            subdomains_out[subdomain] = {
                "docs": [doc["id"] for doc in sub_docs],
                "quota": quota,
                "types": {t: matrix[i][j] for j, t in enumerate(TYPES)},
                "per_doc": per_doc,
            }

        formats = collections.Counter(doc["format"] for doc in domain_docs)
        format_quotas = largest_remainder(
            [formats.get(f, 0) for f in FORMATS], domain_total
        )
        domains_out[domain] = {
            "total": domain_total,
            "types": TARGET_TYPES[domain],
            "difficulty": DIFFICULTY_BY_DOMAIN[domain],
            "formats": dict(zip(FORMATS, format_quotas)),
            "subdomains": subdomains_out,
        }

    current_by_type = {t: sum(v for (d, c), v in current.items() if c == t) for t in TYPES}
    current_by_domain = {d: sum(v for (dd, c), v in current.items() if dd == d) for d in TARGET_TYPES}
    increment_by_type = {t: type_totals[t] - current_by_type[t] for t in TYPES}
    increment_by_domain = {
        d: sum(TARGET_TYPES[d].values()) - current_by_domain[d] for d in TARGET_TYPES
    }
    assert sum(increment_by_type.values()) == 252, increment_by_type
    assert sum(increment_by_domain.values()) == 252, increment_by_domain

    plan = {
        "schema_version": "1.0",
        "generated_by": "evals/corpus-small/tools/build_scaling_plan.py",
        "generated_at": "2026-12-05",
        "source_corpus_id": CORPUS_ID,
        "question_set_version": "qset-v2",
        "baseline": "formal",
        "target_total": 420,
        "existing_total": 168,
        "new_total": 252,
        "split": {
            "dev": 200,
            "test": 160,
            "regression": 60,
            "by_domain": SPLIT_BY_DOMAIN,
        },
        "difficulty": {
            "easy": 120,
            "medium": 160,
            "hard": 140,
            "by_domain": DIFFICULTY_BY_DOMAIN,
            "by_type": DIFFICULTY_BY_TYPE,
        },
        "type_totals": type_totals,
        "current_by_type": current_by_type,
        "increment_by_type": increment_by_type,
        "current_by_domain": current_by_domain,
        "increment_by_domain": increment_by_domain,
        "per_doc_policy": {
            "min": 4,
            "max": 6,
            "actual_range": "5-6",
            "note": "子领域内按文档数均分；用户拍板每篇 4–6 题上限，本表实际落在 5–6。",
        },
        "batches": BATCHES,
        "domains": domains_out,
    }
    return plan


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="只校验，不写文件")
    args = parser.parse_args()

    plan = build_plan()
    if args.check:
        print(json.dumps({
            "target_total": plan["target_total"],
            "type_totals": plan["type_totals"],
            "increment_by_type": plan["increment_by_type"],
        }, ensure_ascii=False, indent=2))
        return

    os.makedirs(OUT_DIR, exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as handle:
        json.dump(plan, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    print(f"已生成 {os.path.relpath(OUT_PATH, ROOT)}")
    print(f"目标 {plan['target_total']} 题（现有 {plan['existing_total']}，新增 {plan['new_total']}）")
    print("题型：", plan["type_totals"])


if __name__ == "__main__":
    main()