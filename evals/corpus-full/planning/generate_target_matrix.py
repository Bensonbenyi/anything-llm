#!/usr/bin/env python3
"""P0：生成 v1.0 的 8 领域 × 9 题型目标矩阵 target-matrix-v1.json。

固定输入：
- 全局题型列和：T1 160 / T2 140 / T3 200 / T4 110 / T5 100 / T6 90 / T7 80 / T8 70 / T9 50；
- 每领域行和 125；
- 领域侧重权重（重点 1.8 / 普通 1.0 / 弱化 0.6，见 plan 附录 A）。

算法：加权 IPF（迭代比例拟合）→ 每行最大余数取整 → 行列补偿（保持行列和精确）。
全部输入固定、无随机数；重复执行输出完全一致。

用法：
    python3 evals/corpus-full/planning/generate_target_matrix.py
    python3 evals/corpus-full/planning/generate_target_matrix.py --check
"""
from __future__ import annotations

import argparse
import json
import math
from collections import OrderedDict
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
OUTPUT_PATH = BASE_DIR / "target-matrix-v1.json"

DOMAINS = [f"D{i}" for i in range(1, 9)]
TYPES = [f"T{i}" for i in range(1, 10)]
TYPE_TOTALS = OrderedDict(
    [("T1", 160), ("T2", 140), ("T3", 200), ("T4", 110), ("T5", 100), ("T6", 90), ("T7", 80), ("T8", 70), ("T9", 50)]
)
ROW_TOTAL = 125

# plan 附录 A：领域侧重（重点 / 弱化），未列出的题型为普通权重
FOCUS = {
    "D1": {"T1", "T4", "T3"},
    "D2": {"T3", "T7", "T8", "T9"},
    "D3": {"T1", "T3", "T7", "T8"},
    "D4": {"T1", "T2", "T3", "T5"},
    "D5": {"T2", "T5", "T6"},
    "D6": {"T1", "T2", "T3", "T4", "T6"},
    "D7": {"T1", "T3", "T4"},
    "D8": {"T2", "T3", "T6", "T8", "T9"},
}
WEAK = {
    "D1": {"T6", "T9"},
    "D2": {"T4"},
    "D3": {"T4"},
    "D4": {"T4", "T6"},
    "D5": {"T4", "T8"},
    "D6": {"T8"},
    "D7": {"T6"},
    "D8": {"T4"},
}

# 每个领域的子领域（docs 3.2.1）
SUBDOMAINS = {
    "D1": ["D1.1 大家电说明书", "D1.2 小电器说明书"],
    "D2": ["D2.1 劳动合同", "D2.2 采购合同", "D2.3 服务条款"],
    "D3": ["D3.1 药品/器械说明", "D3.2 健康科普", "D3.3 诊疗流程"],
    "D4": ["D4.1 实验论文", "D4.2 综述", "D4.3 数据集说明"],
    "D5": ["D5.1 短篇", "D5.2 章节体连载"],
    "D6": ["D6.1 API 参考", "D6.2 部署运维", "D6.3 FAQ"],
    "D7": ["D7.1 财报", "D7.2 价格与预算表", "D7.3 商业计划"],
    "D8": ["D8.1 新闻稿", "D8.2 博客专栏"],
}

# 文档格式目标（docs 1.5：205 / 180 / 105 / 310）
FORMATS_BY_DOMAIN = {
    "D1": {"pdf": 25, "docx": 20, "xlsx": 25, "md": 30},
    "D2": {"pdf": 35, "docx": 45, "xlsx": 5, "md": 15},
    "D3": {"pdf": 30, "docx": 25, "xlsx": 15, "md": 30},
    "D4": {"pdf": 40, "docx": 10, "xlsx": 5, "md": 45},
    "D5": {"pdf": 10, "docx": 25, "xlsx": 0, "md": 65},
    "D6": {"pdf": 20, "docx": 10, "xlsx": 5, "md": 65},
    "D7": {"pdf": 20, "docx": 25, "xlsx": 45, "md": 10},
    "D8": {"pdf": 25, "docx": 20, "xlsx": 5, "md": 50},
}

# 难度：每领域 Hard 固定 25；Easy 37/38 交替，保证全局 300 / 500 / 200
EASY_DOMAINS = {"D2", "D4", "D6", "D8"}


def weight(domain: str, type_id: str) -> float:
    if type_id in FOCUS[domain]:
        return 1.8
    if type_id in WEAK[domain]:
        return 0.6
    return 1.0


def fit_matrix(row_targets: dict[str, int], col_targets: dict[str, int], weights: dict[str, dict[str, float]]) -> dict[str, dict[str, int]]:
    """加权 IPF + 最大余数 + 行列补偿，返回整数矩阵。"""
    rows = list(row_targets)
    cols = list(col_targets)
    matrix = {r: {c: max(weights[r][c], 0.01) for c in cols} for r in rows}

    for _ in range(500):
        for r in rows:
            total = sum(matrix[r][c] for c in cols)
            scale = row_targets[r] / total
            for c in cols:
                matrix[r][c] *= scale
        for c in cols:
            total = sum(matrix[r][c] for r in rows)
            scale = col_targets[c] / total
            for r in rows:
                matrix[r][c] *= scale

    integer: dict[str, dict[str, int]] = {r: {} for r in rows}
    for r in rows:
        floors = {c: math.floor(matrix[r][c]) for c in cols}
        remainder = row_targets[r] - sum(floors.values())
        order = sorted(cols, key=lambda c: (-(matrix[r][c] - floors[c]), c))
        for c in order[:remainder]:
            floors[c] += 1
        integer[r] = floors

    # 行列补偿：在行内搬移，修复列和，保持每行和不变
    for _ in range(10000):
        diff = {c: sum(integer[r][c] for r in rows) - col_targets[c] for c in cols}
        surplus = [c for c in cols if diff[c] > 0]
        deficit = [c for c in cols if diff[c] < 0]
        if not surplus and not deficit:
            break
        best = None
        for s in surplus:
            for d in deficit:
                for r in rows:
                    if integer[r][s] > 1:
                        score = weight(r, d) - weight(r, s)
                        if best is None or score > best[0]:
                            best = (score, r, s, d)
        if best is None:
            raise RuntimeError("无法完成行列补偿")
        _, r, s, d = best
        integer[r][s] -= 1
        integer[r][d] += 1

    return integer


def split_vector(total: int, keys: list[str]) -> dict[str, int]:
    """把总量按平均权重拆成 len(keys) 份（最大余数法）。"""
    if not keys:
        return {}
    base = total // len(keys)
    remainder = total - base * len(keys)
    result = {key: base for key in keys}
    for key in keys[:remainder]:
        result[key] += 1
    return result


def build_matrix() -> dict:
    row_targets = {d: ROW_TOTAL for d in DOMAINS}
    weights = {d: {t: weight(d, t) for t in TYPES} for d in DOMAINS}
    integer = fit_matrix(row_targets, TYPE_TOTALS, weights)

    domains_payload = OrderedDict()
    for d in DOMAINS:
        type_counts = OrderedDict((t, integer[d][t]) for t in TYPES)
        easy = 38 if d in EASY_DOMAINS else 37
        hard = 25
        medium = ROW_TOTAL - easy - hard
        sub_types = {sd: {} for sd in SUBDOMAINS[d]}
        for t in TYPES:
            parts = split_vector(type_counts[t], SUBDOMAINS[d])
            for sd in SUBDOMAINS[d]:
                sub_types[sd][t] = parts[sd]
        sub_payload = OrderedDict()
        for sd in SUBDOMAINS[d]:
            sub_payload[sd] = {"types": OrderedDict((t, sub_types[sd][t]) for t in TYPES)}
        domains_payload[d] = OrderedDict(
            [
                ("total", ROW_TOTAL),
                ("types", type_counts),
                ("difficulty", OrderedDict([("easy", easy), ("medium", medium), ("hard", hard)])),
                ("formats", OrderedDict((fmt, FORMATS_BY_DOMAIN[d][fmt]) for fmt in ("pdf", "docx", "xlsx", "md"))),
                ("subdomains", sub_payload),
                (
                    "per_doc",
                    OrderedDict(
                        [
                            ("docs", 100),
                            ("average_questions_per_doc", 1.25),
                            ("docs_with_two_questions", 25),
                            ("docs_with_one_question", 75),
                        ]
                    ),
                ),
            ]
        )

    global_formats = {fmt: sum(FORMATS_BY_DOMAIN[d][fmt] for d in DOMAINS) for fmt in ("pdf", "docx", "xlsx", "md")}
    payload = OrderedDict(
        [
            ("matrix_version", "target-matrix-v1"),
            ("dataset_version", "v1.0"),
            ("qset_version", "qset-v1"),
            ("corpus", "corpus-full"),
            ("seed", 20261205),
            (
                "algorithm",
                "weighted IPF (focus=1.8 / normal=1.0 / weak=0.6) -> largest remainder per row -> row/column compensation; deterministic",
            ),
            ("generated_by", "evals/corpus-full/planning/generate_target_matrix.py"),
            (
                "global",
                OrderedDict(
                    [
                        ("total", sum(TYPE_TOTALS.values())),
                        ("types", TYPE_TOTALS),
                        ("difficulty", OrderedDict([("easy", 300), ("medium", 500), ("hard", 200)])),
                        ("formats", global_formats),
                    ]
                ),
            ),
            ("domains", domains_payload),
        ]
    )
    return payload


def validate(payload: dict) -> list[str]:
    errors: list[str] = []
    global_types = payload["global"]["types"]
    domains = payload["domains"]

    if sum(global_types.values()) != 1000:
        errors.append(f"全局题型总和 {sum(global_types.values())} != 1000")
    for t, expected in TYPE_TOTALS.items():
        actual = sum(domains[d]["types"][t] for d in DOMAINS)
        if actual != expected:
            errors.append(f"{t} 列和 {actual} != {expected}")
    for d in DOMAINS:
        row_sum = sum(domains[d]["types"].values())
        if row_sum != ROW_TOTAL:
            errors.append(f"{d} 行和 {row_sum} != {ROW_TOTAL}")
        for t in TYPES:
            if domains[d]["types"][t] < 1:
                errors.append(f"{d}/{t} 题量为 {domains[d]['types'][t]}，要求至少 1")
        diff = domains[d]["difficulty"]
        if diff["easy"] + diff["medium"] + diff["hard"] != ROW_TOTAL:
            errors.append(f"{d} 难度总和 {sum(diff.values())} != {ROW_TOTAL}")
        if diff["hard"] != 25 or diff["easy"] not in (37, 38):
            errors.append(f"{d} 难度不符合每领域 Easy 37–38 / Medium 62–63 / Hard 25：{diff}")
        sub_sum = {t: sum(sd["types"][t] for sd in domains[d]["subdomains"].values()) for t in TYPES}
        for t in TYPES:
            if sub_sum[t] != domains[d]["types"][t]:
                errors.append(f"{d}/{t} 子领域拆分和 {sub_sum[t]} != 领域题量 {domains[d]['types'][t]}")
        if sum(domains[d]["formats"].values()) != 100:
            errors.append(f"{d} 格式总和 {sum(domains[d]['formats'].values())} != 100")
    global_diff = {k: sum(domains[d]["difficulty"][k] for d in DOMAINS) for k in ("easy", "medium", "hard")}
    if global_diff != {"easy": 300, "medium": 500, "hard": 200}:
        errors.append(f"全局难度 {global_diff} != 300/500/200")
    global_formats = {fmt: sum(domains[d]["formats"][fmt] for d in DOMAINS) for fmt in ("pdf", "docx", "xlsx", "md")}
    if global_formats != {"pdf": 205, "docx": 180, "xlsx": 105, "md": 310}:
        errors.append(f"全局格式 {global_formats} != 205/180/105/310")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="生成 target-matrix-v1.json")
    parser.add_argument("--check", action="store_true", help="只校验现有文件，不重写")
    args = parser.parse_args()

    payload = build_matrix()
    errors = validate(payload)

    if args.check:
        if not OUTPUT_PATH.exists():
            print(f"缺少 {OUTPUT_PATH}")
            return 1
        existing = json.loads(OUTPUT_PATH.read_text(encoding="utf-8"))
        if existing != json.loads(json.dumps(payload, ensure_ascii=False)):
            print("现有 target-matrix-v1.json 与生成结果不一致")
            return 1
        print("target-matrix-v1.json 校验通过（与生成结果一致）")
        return 0

    if errors:
        print("目标矩阵校验失败：")
        for error in errors:
            print(f"  - {error}")
        return 1

    OUTPUT_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"已写入 {OUTPUT_PATH}")
    print(f"全局题型：{dict(payload['global']['types'])}")
    print(f"全局难度：{payload['global']['difficulty']}")
    print(f"全局格式：{payload['global']['formats']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())