#!/usr/bin/env python3
"""P0：文档分组规则的可执行实现（20 / 60 / 20，Dev / Regression / Hidden）。

P0 只冻结规则；P4 语料完成后由本脚本读取 corpus-full 的 manifest 生成 doc-groups.json。
算法：
1. 每领域按 (sub_domain, format) 分层；
2. 每层内按 sha256(seed:doc_id) 排序（确定性，无随机数）；
3. 以「层为行、组为列」做 IPF 比例拟合，再用最大余数取整与同层内补偿，
   保证每领域精确 20 / 60 / 20，且层内偏差最小。

用法：
    # P4 完成后生成正式分组
    python3 evals/corpus-full/planning/generate_doc_groups.py \
        --manifest evals/corpus-full/manifest.json \
        --output evals/corpus-full/planning/doc-groups.json

    # 只校验已有分组文件
    python3 evals/corpus-full/planning/generate_doc_groups.py --check \
        --manifest evals/corpus-full/manifest.json \
        --output evals/corpus-full/planning/doc-groups.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import Counter, OrderedDict, defaultdict
from pathlib import Path

GROUPS = ["dev", "regression", "hidden"]
GROUP_RATIOS = {"dev": 0.2, "regression": 0.6, "hidden": 0.2}
SEED = 20261205


def largest_remainder(total: int, ratios: dict[str, float]) -> dict[str, int]:
    raw = {g: total * ratios[g] for g in GROUPS}
    floors = {g: math.floor(raw[g]) for g in GROUPS}
    remainder = total - sum(floors.values())
    order = sorted(GROUPS, key=lambda g: (-(raw[g] - floors[g]), g))
    for g in order[:remainder]:
        floors[g] += 1
    return floors


def stable_key(doc_id: str) -> str:
    return hashlib.sha256(f"{SEED}:{doc_id}".encode("utf-8")).hexdigest()


def fit_groups(strata: dict[tuple[str, str], list[dict]], domain_total: int) -> dict[str, dict[str, int]]:
    """按层目标与组目标做 IPF，返回每层每组的整数配额。"""
    rows = sorted(strata)
    row_targets = {row: len(strata[row]) for row in rows}
    col_targets = largest_remainder(domain_total, GROUP_RATIOS)
    matrix = {row: {g: row_targets[row] * GROUP_RATIOS[g] for g in GROUPS} for row in rows}

    for _ in range(500):
        for row in rows:
            total = sum(matrix[row].values())
            if total <= 0:
                continue
            scale = row_targets[row] / total
            for g in GROUPS:
                matrix[row][g] *= scale
        for g in GROUPS:
            total = sum(matrix[row][g] for row in rows)
            scale = col_targets[g] / total if total else 0
            for row in rows:
                matrix[row][g] *= scale

    integer: dict[str, dict[str, int]] = {}
    for row in rows:
        floors = {g: math.floor(matrix[row][g]) for g in GROUPS}
        remainder = row_targets[row] - sum(floors.values())
        order = sorted(GROUPS, key=lambda g: (-(matrix[row][g] - floors[g]), g))
        for g in order[:remainder]:
            floors[g] += 1
        integer[row] = floors

    # 同层内补偿：每层总和不变，修复领域列和；优先选择让层内偏离理想值最小的移动
    for _ in range(10000):
        diff = {g: sum(integer[row][g] for row in rows) - col_targets[g] for g in GROUPS}
        surplus = [g for g in GROUPS if diff[g] > 0]
        deficit = [g for g in GROUPS if diff[g] < 0]
        if not surplus and not deficit:
            break
        best = None
        for s in surplus:
            for d in deficit:
                for row in rows:
                    if integer[row][s] <= 0:
                        continue
                    ideal_s = row_targets[row] * GROUP_RATIOS[s]
                    ideal_d = row_targets[row] * GROUP_RATIOS[d]
                    before = (integer[row][s] - ideal_s) ** 2 + (integer[row][d] - ideal_d) ** 2
                    after = (integer[row][s] - 1 - ideal_s) ** 2 + (integer[row][d] + 1 - ideal_d) ** 2
                    penalty = after - before
                    if best is None or penalty < best[0]:
                        best = (penalty, row, s, d)
        if best is None:
            raise RuntimeError("无法完成文档分组补偿")
        _, row, s, d = best
        integer[row][s] -= 1
        integer[row][d] += 1
    return integer


def build_groups(manifest: dict) -> dict:
    docs_by_domain: dict[str, list[dict]] = defaultdict(list)
    for doc in manifest.get("docs", []):
        docs_by_domain[doc["domain"]].append(doc)

    payload_domains = OrderedDict()
    errors: list[str] = []
    for domain in sorted(docs_by_domain):
        docs = docs_by_domain[domain]
        strata: dict[tuple[str, str], list[dict]] = defaultdict(list)
        for doc in docs:
            strata[(doc["sub_domain"], doc["format"])].append(doc)
        quotas = fit_groups(strata, len(docs))

        groups: dict[str, list[str]] = {g: [] for g in GROUPS}
        strata_payload = OrderedDict()
        for row in sorted(strata):
            items = sorted(strata[row], key=lambda item: stable_key(item["id"]))
            cursor = 0
            counts = {}
            for g in GROUPS:
                assigned = items[cursor : cursor + quotas[row][g]]
                groups[g].extend(item["id"] for item in assigned)
                counts[g] = len(assigned)
                cursor += quotas[row][g]
            strata_payload[f"{row[0]}|{row[1]}"] = {"docs": len(items), "counts": counts}

        payload_domains[domain] = OrderedDict(
            [
                ("counts", {g: len(groups[g]) for g in GROUPS}),
                ("strata", strata_payload),
                ("groups", {g: sorted(groups[g]) for g in GROUPS}),
            ]
        )

        if len(docs) == 100:
            expected = {"dev": 20, "regression": 60, "hidden": 20}
            if payload_domains[domain]["counts"] != expected:
                errors.append(f"{domain} 分组数量 {payload_domains[domain]['counts']} != 20/60/20")

    payload = OrderedDict(
        [
            ("grouping_version", "doc-groups-v1"),
            ("dataset_version", "v1.0"),
            ("seed", SEED),
            ("ratios", GROUP_RATIOS),
            ("algorithm", "stratum=(sub_domain,format); sha256(seed:doc_id) order; IPF + largest remainder + in-stratum compensation"),
            ("generated_by", "evals/corpus-full/planning/generate_doc_groups.py"),
            ("domains", payload_domains),
            ("validation", {"errors": errors}),
        ]
    )
    return payload


def validate_payload(payload: dict, manifest: dict) -> list[str]:
    errors: list[str] = []
    docs = {doc["id"]: doc for doc in manifest.get("docs", [])}
    seen: dict[str, str] = {}
    for domain, data in payload["domains"].items():
        domain_docs = [doc for doc in manifest.get("docs", []) if doc["domain"] == domain]
        for g in GROUPS:
            for doc_id in data["groups"][g]:
                if doc_id not in docs:
                    errors.append(f"{domain}/{g} 引用了不存在的文档 {doc_id}")
                    continue
                if doc_id in seen:
                    errors.append(f"文档 {doc_id} 同时出现在 {seen[doc_id]} 与 {g}")
                seen[doc_id] = g
        for doc in domain_docs:
            if doc["id"] not in seen:
                errors.append(f"文档 {doc['id']} 未分组")
        if len(domain_docs) == 100 and data["counts"] != {"dev": 20, "regression": 60, "hidden": 20}:
            errors.append(f"{domain} 分组数量 {data['counts']} != 20/60/20")
        for stratum, info in data["strata"].items():
            n = info["docs"]
            # 极小层（<5 篇）无法同时满足层内 20/60/20 与领域总量，以领域级配比优先
            if n < 5:
                continue
            for g in GROUPS:
                ideal = n * GROUP_RATIOS[g]
                if abs(info["counts"][g] - ideal) > 1.0:
                    errors.append(f"{domain}/{stratum} 的 {g} 数量 {info['counts'][g]} 偏离理想值 {ideal:.2f} 超过 1")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="按 P0 规则生成文档分组 doc-groups.json")
    parser.add_argument("--manifest", type=Path, required=True, help="语料 manifest.json")
    parser.add_argument("--output", type=Path, required=True, help="输出 doc-groups.json")
    parser.add_argument("--check", action="store_true", help="只校验现有输出，不重写")
    args = parser.parse_args()

    if not args.manifest.exists():
        print(f"manifest 不存在：{args.manifest}")
        return 2
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    payload = build_groups(manifest)
    errors = validate_payload(payload, manifest)
    if errors:
        print("文档分组校验失败：")
        for error in errors:
            print(f"  - {error}")
        return 1

    if args.check:
        if not args.output.exists():
            print(f"缺少 {args.output}")
            return 1
        existing = json.loads(args.output.read_text(encoding="utf-8"))
        if existing != json.loads(json.dumps(payload, ensure_ascii=False)):
            print("现有 doc-groups.json 与生成结果不一致")
            return 1
        print("doc-groups.json 校验通过（与生成结果一致）")
        return 0

    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"已写入 {args.output}")
    for domain, data in payload["domains"].items():
        print(f"{domain}: {data['counts']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())