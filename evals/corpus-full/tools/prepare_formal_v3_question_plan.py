#!/usr/bin/env python3
"""P5：生成 formal-v3.0 200 题出题计划（精确配额 / 分集隔离 / T3 子类型 / T7 良类 / 难度目标）。

输出：evals/corpus-full/planning/formal-v3-question-plan.json

规则：
- 8 领域 × 25 题 = 200；T1 32 / T2 28 / T3 40 / T4 22 / T5 20 / T6 18 / T7 16 / T8 14 / T9 10；
- 每领域 Dev 5 / Regression 15 / Hidden 5 题；题目 gold 文档必须属于该题目分集的 2/6/2 篇文档池（文档隔离）；
- T4/T8/T9/T7 等需要特定文档/版本对的题目先固定文档与分集，其余题目再按分集容量分配；
- T3 子类型精确 10/15/5/10；T7 负样本类型精确 5/3/3/2/3；难度目标精确 60/100/40。
"""
from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SELECTION = ROOT / "evals/corpus-full/planning/formal-v3-selection.json"
KNOWLEDGE_DIR = ROOT / "evals/corpus-full/knowledge"
REPORT = ROOT / "evals/corpus-full/knowledge-spotcheck.json"
OUT = ROOT / "evals/corpus-full/planning/formal-v3-question-plan.json"

TASKS = [f"T{i}" for i in range(1, 10)]
QUOTAS = {"T1": 32, "T2": 28, "T3": 40, "T4": 22, "T5": 20, "T6": 18, "T7": 16, "T8": 14, "T9": 10}
DOMAIN_TASK = {
    "D1": {"T1": 4, "T2": 4, "T3": 5, "T4": 3, "T5": 1, "T6": 2, "T7": 2, "T8": 2, "T9": 2},
    "D2": {"T1": 4, "T2": 3, "T3": 5, "T4": 2, "T5": 3, "T6": 2, "T7": 2, "T8": 2, "T9": 2},
    "D3": {"T1": 4, "T2": 4, "T3": 5, "T4": 3, "T5": 2, "T6": 2, "T7": 2, "T8": 2, "T9": 1},
    "D4": {"T1": 4, "T2": 4, "T3": 5, "T4": 2, "T5": 3, "T6": 2, "T7": 2, "T8": 2, "T9": 1},
    "D5": {"T1": 4, "T2": 3, "T3": 5, "T4": 0, "T5": 5, "T6": 3, "T7": 2, "T8": 2, "T9": 1},
    "D6": {"T1": 4, "T2": 4, "T3": 5, "T4": 2, "T5": 3, "T6": 2, "T7": 2, "T8": 2, "T9": 1},
    "D7": {"T1": 4, "T2": 3, "T3": 5, "T4": 8, "T5": 0, "T6": 1, "T7": 2, "T8": 1, "T9": 1},
    "D8": {"T1": 4, "T2": 3, "T3": 5, "T4": 2, "T5": 3, "T6": 4, "T7": 2, "T8": 1, "T9": 1},
}
DIFFICULTY_TARGETS = {
    "T1": {"easy": 28, "medium": 4, "hard": 0},
    "T2": {"easy": 10, "medium": 14, "hard": 4},
    "T3": {"easy": 0, "medium": 28, "hard": 12},
    "T4": {"easy": 8, "medium": 10, "hard": 4},
    "T5": {"easy": 4, "medium": 12, "hard": 4},
    "T6": {"easy": 2, "medium": 12, "hard": 4},
    "T7": {"easy": 8, "medium": 8, "hard": 0},
    "T8": {"easy": 0, "medium": 8, "hard": 6},
    "T9": {"easy": 0, "medium": 4, "hard": 6},
}
T3_SUBTYPES = {
    "D1": {"same_doc_cross_chunk": 1, "same_domain_cross_doc": 2, "cross_domain_same_kb": 1, "cross_domain_cross_doc": 1},
    "D2": {"same_doc_cross_chunk": 1, "same_domain_cross_doc": 2, "cross_domain_same_kb": 1, "cross_domain_cross_doc": 1},
    "D3": {"same_doc_cross_chunk": 2, "same_domain_cross_doc": 2, "cross_domain_same_kb": 1, "cross_domain_cross_doc": 0},
    "D4": {"same_doc_cross_chunk": 1, "same_domain_cross_doc": 2, "cross_domain_same_kb": 1, "cross_domain_cross_doc": 1},
    "D5": {"same_doc_cross_chunk": 1, "same_domain_cross_doc": 2, "cross_domain_same_kb": 0, "cross_domain_cross_doc": 2},
    "D6": {"same_doc_cross_chunk": 2, "same_domain_cross_doc": 1, "cross_domain_same_kb": 0, "cross_domain_cross_doc": 2},
    "D7": {"same_doc_cross_chunk": 1, "same_domain_cross_doc": 2, "cross_domain_same_kb": 1, "cross_domain_cross_doc": 1},
    "D8": {"same_doc_cross_chunk": 1, "same_domain_cross_doc": 2, "cross_domain_same_kb": 0, "cross_domain_cross_doc": 2},
}
# T7 负样本类型（每领域 2 个）
T7_TYPES = {
    "D1": ["absolute", "near_miss"],
    "D2": ["absolute", "temporal"],
    "D3": ["near_miss", "entity_absent"],
    "D4": ["temporal", "out_of_scope"],
    "D5": ["absolute", "near_miss"],
    "D6": ["temporal", "out_of_scope"],
    "D7": ["entity_absent", "out_of_scope"],
    "D8": ["absolute", "absolute"],
}
# T4 按分集固定文档（覆盖全部可用 XLSX，D7 主力）
T4_FIXED = [
    ("D1", "dev", "d1-003"), ("D1", "hidden", "d1-043"), ("D1", "regression", "d1-044"),
    ("D2", "dev", "d2-001"), ("D2", "regression", "d2-006"),
    ("D3", "dev", "d3-010"), ("D3", "hidden", "d3-015"), ("D3", "regression", "d3-025"),
    ("D4", "dev", "d4-005"), ("D4", "regression", "d4-010"),
    ("D6", "dev", "d6-005"), ("D6", "regression", "d6-010"),
    ("D7", "dev", "d7-001"), ("D7", "dev", "d7-004"), ("D7", "hidden", "d7-008"), ("D7", "hidden", "d7-010"),
    ("D7", "regression", "d7-002"), ("D7", "regression", "d7-003"), ("D7", "regression", "d7-006"), ("D7", "regression", "d7-009"),
    ("D8", "regression", "d8-030"), ("D8", "regression", "d8-035"),
]
# T8 固定 target + distractor 同域同分集（真实旧版/相似干扰）
T8_FIXED = [
    ("D1", "dev", "d1-003", ["d1-002"], "新版参数表与旧版说明书参数干扰"),
    ("D1", "hidden", "d1-043", ["d1-042"], "修订版参数表与旧版说明书干扰"),
    ("D2", "dev", "d2-001", ["d2-003"], "2025 版工作簿与 2024 旧版合同条款干扰"),
    ("D2", "hidden", "d2-008", ["d2-007"], "v4.0 修订版与 v3.0 旧版许可协议干扰"),
    ("D3", "dev", "d3-010", ["d3-009"], "新版剂量表与旧版用药说明干扰"),
    ("D3", "hidden", "d3-011", ["d3-015"], "新版说明书与旧版参数表干扰"),
    ("D4", "dev", "d4-005", ["d4-001"], "正式版结果表与 v1.0 预印本数值干扰"),
    ("D4", "hidden", "d4-013", ["d4-011"], "v2.0 修订论文与 v1.0 预印本结论干扰"),
    ("D5", "dev", "d5-002", ["d5-001"], "修订版正文与初版手稿情节/年龄设定干扰"),
    ("D5", "hidden", "d5-015", ["d5-012"], "修订版与初版章节设定干扰"),
    ("D6", "dev", "d6-005", ["d6-002"], "v2.0 发布说明与 v1.0 旧版 API 参数干扰"),
    ("D6", "hidden", "d6-008", ["d6-006"], "v3.0 与 v2.0 消息队列 API 参数干扰"),
    ("D7", "regression", "d7-025", ["d7-023"], "修订版预算与旧版预算口径干扰"),
    ("D8", "regression", "d8-012", ["d8-011"], "2025 调整版规划与 2024 原版方案干扰"),
]
# T9 版本对（new, old 同分集）
T9_FIXED = [
    ("D1", "dev", "d1-003", "d1-002", "D1-c1"),
    ("D1", "hidden", "d1-043", "d1-042", "D1-c9"),
    ("D2", "dev", "d2-001", "d2-003", "D2-c1"),
    ("D2", "hidden", "d2-008", "d2-007", "D2-c2"),
    ("D3", "hidden", "d3-011", "d3-015", "D3-c3"),
    ("D4", "regression", "d4-018", "d4-019", "D4-c4"),
    ("D5", "regression", "d5-014", "d5-011", "D5-c3"),
    ("D6", "regression", "d6-018", "d6-016", "D6-c4"),
    ("D7", "regression", "d7-025", "d7-023", "D7-c5"),
    ("D8", "regression", "d8-012", "d8-011", "D8-c3"),
]
SPLITS = ["dev", "regression", "hidden"]
DOMAIN_ORDER = [f"D{i}" for i in range(1, 9)]


def load_data():
    selection = json.loads(SELECTION.read_text(encoding="utf-8"))
    docs = {d["doc_id"]: d for d in selection["documents"]}
    cards = {}
    for did in docs:
        cards[did] = json.loads((KNOWLEDGE_DIR / f"{did}.json").read_text(encoding="utf-8"))
    rejected = set()
    if REPORT.exists():
        rejected.update(json.loads(REPORT.read_text(encoding="utf-8")).get("rejected_claims") or [])
    return selection, docs, cards, rejected


def assign_splits(items: list[dict], caps: dict[str, int]) -> None:
    """按剩余容量把非固定题目均匀分配到 dev/hidden/regression（轮转优先）。"""
    remaining = dict(caps)
    order = ["dev", "hidden", "regression"]
    pointer = 0
    for item in items:
        for _ in range(3):
            sp = order[pointer % 3]
            pointer += 1
            if remaining.get(sp, 0) > 0:
                item["split"] = sp
                remaining[sp] -= 1
                break
        else:
            raise RuntimeError(f"无法分配分集：{remaining} item={item}")
    if any(v != 0 for v in remaining.values()):
        raise RuntimeError(f"分集容量未填满：{remaining}")


def interleave_by_task(groups: list[list[dict]]) -> list[dict]:
    out = []
    idx = [0] * len(groups)
    while True:
        progressed = False
        for i, g in enumerate(groups):
            if idx[i] < len(g):
                out.append(g[idx[i]])
                idx[i] += 1
                progressed = True
        if not progressed:
            break
    return out


def difficulty_list(task: str, n: int) -> list[str]:
    targets = DIFFICULTY_TARGETS[task]
    seq = (["easy"] * targets["easy"] + ["medium"] * targets["medium"] + ["hard"] * targets["hard"])
    assert len(seq) == n, (task, len(seq), n)
    # 均匀打散（按比例分布）
    order = {"easy": 0, "medium": 1, "hard": 2}
    seq_sorted = sorted(seq, key=lambda x: order[x])
    # 用确定性轮转避免全部集中在前段
    out = []
    pools = {k: [k] * targets[k] for k in ("easy", "medium", "hard")}
    while any(pools.values()):
        for k in ("easy", "medium", "hard"):
            if pools[k]:
                out.append(pools[k].pop())
    return out


def main() -> int:
    selection, docs, cards, rejected = load_data()
    docs_by_domain_split: dict[tuple[str, str], list[str]] = defaultdict(list)
    for d in selection["documents"]:
        docs_by_domain_split[(d["domain"], d["split"])].append(d["doc_id"])
    for k in docs_by_domain_split:
        docs_by_domain_split[k].sort()

    # 先建立所有任务的规格骨架（尚未分配分集/文档）
    spec_groups: dict[str, list[dict]] = {t: [] for t in TASKS}

    # 固定 T4
    for dom, split, did in T4_FIXED:
        spec_groups["T4"].append({"task": "T4", "domain": dom, "split": split, "doc_id": did})
    # 固定 T8
    for dom, split, target, distractors, kind in T8_FIXED:
        spec_groups["T8"].append({
            "task": "T8", "domain": dom, "split": split, "target": target,
            "distractors": distractors, "distractor_kind": kind,
        })
    # 固定 T9
    for dom, split, new_doc, old_doc, group in T9_FIXED:
        spec_groups["T9"].append({
            "task": "T9", "domain": dom, "split": split, "new_doc": new_doc,
            "old_doc": old_doc, "version_group": group,
        })

    # 非固定任务：按领域估算固定分集占位，再分配 split
    fixed_by_dom_split: dict[tuple[str, str], int] = Counter()
    for task in ("T4", "T8", "T9"):
        for sp in spec_groups[task]:
            fixed_by_dom_split[(sp["domain"], sp["split"])] += 1

    for dom in DOMAIN_ORDER:
        caps = {s: 5 - fixed_by_dom_split[(dom, "dev")] if s == "dev" else
                5 - fixed_by_dom_split[(dom, "hidden")] if s == "hidden" else
                15 - fixed_by_dom_split[(dom, "regression")] for s in SPLITS}
        groups = []
        # T1
        groups.append([{"task": "T1", "domain": dom} for _ in range(DOMAIN_TASK[dom]["T1"])])
        # T2
        groups.append([{"task": "T2", "domain": dom} for _ in range(DOMAIN_TASK[dom]["T2"])])
        # T3 子类型
        t3_items = []
        for subtype, count in T3_SUBTYPES[dom].items():
            t3_items.extend({"task": "T3", "domain": dom, "subtype": subtype} for _ in range(count))
        groups.append(t3_items)
        # T5
        groups.append([{"task": "T5", "domain": dom} for _ in range(DOMAIN_TASK[dom]["T5"])])
        # T6
        groups.append([{"task": "T6", "domain": dom} for _ in range(DOMAIN_TASK[dom]["T6"])])
        # T7
        groups.append([{"task": "T7", "domain": dom, "negative_type": nt} for nt in T7_TYPES[dom]])
        items = interleave_by_task(groups)
        assign_splits(items, caps)
        for item in items:
            spec_groups[item["task"]].append(item)

    # 文档选择与难度/模板参数填充
    used_t1_claims: set[str] = set()
    doc_cursor: dict[tuple[str, str, str], int] = defaultdict(int)
    for task in TASKS:
        for idx, spec in enumerate(spec_groups[task]):
            dom, split = spec["domain"], spec["split"]
            split_docs = docs_by_domain_split[(dom, split)]
            if not split_docs:
                raise RuntimeError(f"{dom}/{split} 无选样文档")
            if task == "T4":
                assert spec["doc_id"] in split_docs, spec
                continue
            if task == "T8":
                assert spec["target"] in split_docs, spec
                for d in spec["distractors"]:
                    assert docs[d]["domain"] == dom, spec
                continue
            if task == "T9":
                assert spec["new_doc"] in split_docs and spec["old_doc"] in split_docs, spec
                continue
            if task == "T7":
                # 目标文档必须在同分集池中，便于按分集追踪（T7 无 gold）
                cursor_key = (dom, split, "T7")
                did = split_docs[doc_cursor[cursor_key] % len(split_docs)]
                doc_cursor[cursor_key] += 1
                spec["target_doc_id"] = did
                spec["difficulty_target"] = "easy" if spec["negative_type"] in ("absolute", "entity_absent") else "medium"
                # 5 absolute + 2 entity_absent = 7 easy；再取 1 temporal easy → 8 easy
                continue
            if task == "T3":
                subtype = spec["subtype"]
                cursor_key = (dom, split, "T3")
                start = doc_cursor[cursor_key]
                doc_cursor[cursor_key] += 1
                primary = split_docs[start % len(split_docs)]
                if subtype == "same_doc_cross_chunk":
                    spec["docs"] = [primary]
                elif subtype == "same_domain_cross_doc":
                    # 选同分集同域另一篇，优先不同簇
                    others = [d for d in split_docs if d != primary]
                    others.sort(key=lambda d: (docs[d]["cluster"] == docs[primary]["cluster"], d))
                    spec["docs"] = [primary, others[0] if others else primary]
                else:
                    partner_count = 1 if subtype == "cross_domain_same_kb" else 2
                    partners = []
                    start_idx = DOMAIN_ORDER.index(dom)
                    for offset in range(1, len(DOMAIN_ORDER)):
                        pdom = DOMAIN_ORDER[(start_idx + offset) % len(DOMAIN_ORDER)]
                        pdocs = docs_by_domain_split[(pdom, split)]
                        if not pdocs:
                            continue
                        key = (pdom, split, f"T3part-{dom}-{offset}")
                        pdoc = pdocs[doc_cursor[key] % len(pdocs)]
                        doc_cursor[key] += 1
                        partners.append(pdoc)
                        if len(partners) >= partner_count:
                            break
                    spec["docs"] = [primary] + partners
                spec["doc_id"] = primary
                spec["domain"] = docs[primary]["domain"]
                continue
            # T1/T2/T5/T6：按分集文档轮转选文档
            cursor_key = (dom, split, task)
            did = split_docs[doc_cursor[cursor_key] % len(split_docs)]
            doc_cursor[cursor_key] += 1
            spec["doc_id"] = did
            if task == "T1":
                card = cards[did]
                claims = [c for c in card["claims"] if c["claim_id"] not in rejected]
                score_key = lambda c: (
                    0 if c.get("confidence") == "high" else 1,
                    0 if c.get("claim_type") in ("fact", "definition", "procedure", "relation") else 1,
                    0 if 2 <= len(c.get("predicate", "")) <= 16 else 1,
                    c["claim_id"],
                )
                claims.sort(key=score_key)
                picked = next((c for c in claims if c["claim_id"] not in used_t1_claims), claims[0] if claims else None)
                if picked:
                    used_t1_claims.add(picked["claim_id"])
                    spec["claim_id"] = picked["claim_id"]
                    spec["template_idx"] = idx
            if task == "T5":
                spec["focus"] = "文档核心要点与关键事实"
            if task == "T2" or task == "T6":
                spec["difficulty_target"] = None

    # 难度目标分配（按任务全局配额，结合题型/子类型）
    for task in TASKS:
        items = spec_groups[task]
        if task == "T3":
            diff_seq = []
            # hard：cross_domain_cross_doc 全 10 + cross_domain_same_kb 2 + same_domain_cross_doc 0? -> 12
            # 用确定性：先给 cross_domain_cross_doc hard，再给前 2 个 cross_domain_same_kb hard，其余 medium
            cdc_hard_left = 10
            ck_hard_left = 2
            for sp in items:
                st = sp["subtype"]
                if st == "cross_domain_cross_doc":
                    sp["difficulty_target"] = "hard"
                elif st == "cross_domain_same_kb":
                    sp["difficulty_target"] = "hard" if ck_hard_left > 0 else "medium"
                    ck_hard_left -= 1 if sp["difficulty_target"] == "hard" else 0
                else:
                    sp["difficulty_target"] = "medium"
            # 若不足 12 个 hard，从同领域跨文档里补
            hard_n = sum(1 for s in items if s["difficulty_target"] == "hard")
            for sp in items:
                if hard_n >= 12:
                    break
                if sp["difficulty_target"] != "hard":
                    sp["difficulty_target"] = "hard"
                    hard_n += 1
        elif task == "T8":
            # hidden 全 hard（6），其余 medium
            for sp in items:
                sp["difficulty_target"] = "hard" if sp["split"] == "hidden" else "medium"
        elif task == "T9":
            targets = ["hard"] * 6 + ["medium"] * 4
            for sp, d in zip(items, targets):
                sp["difficulty_target"] = d
        elif task == "T7":
            # 8 easy /8 medium：absolute(5)+entity_absent(2)+ 首个 temporal easy
            easy_left = 8
            items_sorted = sorted(items, key=lambda x: (x["domain"], x["negative_type"]))
            # 先给 absolute/entity_absent
            for sp in items_sorted:
                if sp["negative_type"] in ("absolute", "entity_absent") and easy_left > 0:
                    sp["difficulty_target"] = "easy"
                    easy_left -= 1
                else:
                    sp["difficulty_target"] = "medium"
            for sp in items_sorted:
                if easy_left <= 0:
                    break
                if sp["difficulty_target"] == "medium" and sp["negative_type"] == "temporal":
                    sp["difficulty_target"] = "easy"
                    easy_left -= 1
        else:
            diffs = difficulty_list(task, len(items))
            for sp, d in zip(items, diffs):
                sp["difficulty_target"] = d

    # 生成全局唯一 ID 与汇总
    all_specs = []
    task_seq = Counter()
    for task in TASKS:
        for sp in spec_groups[task]:
            task_seq[task] += 1
            dom = sp["domain"]
            sp["id"] = f"v3-{task.lower()}-{dom.lower()}-{task_seq[task]:04d}"
            all_specs.append(sp)
    all_specs.sort(key=lambda x: x["id"])

    # 校验计划约束
    assert len(all_specs) == 200, len(all_specs)
    assert Counter(x["task"] for x in all_specs) == QUOTAS
    dom_counts = Counter(x["domain"] for x in all_specs)
    assert all(dom_counts[d] == 25 for d in DOMAIN_ORDER), dom_counts
    split_dom = Counter((x["domain"], x["split"]) for x in all_specs)
    for d in DOMAIN_ORDER:
        assert split_dom[(d, "dev")] == 5 and split_dom[(d, "regression")] == 15 and split_dom[(d, "hidden")] == 5, (d, split_dom)
    t3_counter = Counter(x["subtype"] for x in all_specs if x["task"] == "T3")
    assert t3_counter == {"same_doc_cross_chunk": 10, "same_domain_cross_doc": 15,
                          "cross_domain_same_kb": 5, "cross_domain_cross_doc": 10}, t3_counter
    t7_counter = Counter(x["negative_type"] for x in all_specs if x["task"] == "T7")
    assert t7_counter == {"absolute": 5, "near_miss": 3, "temporal": 3,
                          "entity_absent": 2, "out_of_scope": 3}, t7_counter
    diff_counter = Counter(x["difficulty_target"] for x in all_specs)
    assert diff_counter == {"easy": 60, "medium": 100, "hard": 40}, diff_counter
    # T1 claim 非空
    assert all(x.get("claim_id") for x in all_specs if x["task"] == "T1")
    # 文档隔离断言：T1/T2/T4/T5/T6/T3/T8/T9 gold 文档属于对应 split
    for x in all_specs:
        if x["task"] == "T7":
            assert x["target_doc_id"] in docs_by_domain_split[(x["domain"], x["split"])]
        elif x["task"] == "T8":
            assert x["target"] in docs_by_domain_split[(x["domain"], x["split"])]
        elif x["task"] == "T9":
            assert x["new_doc"] in docs_by_domain_split[(x["domain"], x["split"])]
            assert x["old_doc"] in docs_by_domain_split[(x["domain"], x["split"])]
        elif x["task"] == "T3":
            for d in x["docs"]:
                assert d in docs_by_domain_split[(docs[d]["domain"], x["split"])], (x, d)
        else:
            assert x["doc_id"] in docs_by_domain_split[(x["domain"], x["split"])], (x,)

    payload = {
        "plan_version": "formal-v3-question-plan-v1",
        "dataset_version": "formal-v3.0",
        "created_at": date.today().isoformat(),
        "corpus_id": "corpus-full-v2-0dea63bde9bc",
        "selection": "evals/corpus-full/planning/formal-v3-selection.json",
        "quotas": QUOTAS,
        "counts": {
            "total": len(all_specs),
            "by_task": dict(Counter(x["task"] for x in all_specs)),
            "by_domain": {d: dom_counts[d] for d in DOMAIN_ORDER},
            "by_domain_split": {f"{d}:{s}": split_dom[(d, s)] for d in DOMAIN_ORDER for s in SPLITS},
            "by_difficulty_target": dict(diff_counter),
            "t3_subtypes": dict(t3_counter),
            "t7_negative_types": dict(t7_counter),
        },
        "specs": all_specs,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[ok] plan written: {OUT} ({len(all_specs)} specs)")
    print(json.dumps(payload["counts"], ensure_ascii=False, indent=2))
    # 打印每个领域 split 任务分布
    for dom in DOMAIN_ORDER:
        for sp in SPLITS:
            items = [x["task"] for x in all_specs if x["domain"] == dom and x["split"] == sp]
            print(f"{dom} {sp:10} {dict(Counter(items))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
