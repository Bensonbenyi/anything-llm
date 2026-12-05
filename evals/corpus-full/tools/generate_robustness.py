#!/usr/bin/env python3
"""P6：Robustness Suite 200 题与 overlay 语料生成。

场景配额：noise 40 / near_miss 40 / conflict 40 / false_premise 30 / missing 30 / long_context 20。
overlay 文档独立存放在 evals/corpus-robustness/，不进入 corpus-full。
"""
import json
import re
import shutil
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
ROOT = Path(__file__).resolve().parents[3]
DATASETS = ROOT / "evals/datasets"
ROB_DIR = ROOT / "evals/corpus-robustness"
MANIFEST = json.loads((BASE_DIR / "manifest.json").read_text(encoding="utf-8"))
DOMAINS = [f"D{i}" for i in range(1, 9)]
COUNTS = {"noise": 40, "near_miss": 40, "conflict": 40, "false_premise": 30, "missing": 30, "long_context": 20}
BASE_PER_DOMAIN = 25


def find_qset():
    dirs = sorted([p for p in DATASETS.glob("corpus-full-*") if (p / "qset-v1").exists()], key=lambda p: p.stat().st_mtime)
    if not dirs:
        raise SystemExit("找不到 qset-v1，请先执行 P5")
    return dirs[-1]


def load_questions(qset_dir):
    qs = []
    for f in sorted((qset_dir / "qset-v1").glob("t*.jsonl")):
        for line in f.read_text(encoding="utf-8").splitlines():
            if line.strip():
                qs.append(json.loads(line))
    return qs


def pick_bases(qs):
    """每领域 25 题，优先单文档 gold、T1/T2/T5/T8/T9。"""
    pick_order = ["T1", "T2", "T5", "T8", "T9", "T4", "T6"]
    by_domain = defaultdict(list)
    for q in qs:
        if q["primary_task"] == "T7" or not q["answerable"] or not q["primary_gold_chunk_ids"]:
            continue
        if len(q["gold_doc_ids"]) != 1:
            continue
        if not q["primary_gold_chunk_ids"]:
            continue
        by_domain[q["domain"]].append(q)
    picked = []
    for domain in DOMAINS:
        pool = by_domain[domain]
        ordered = []
        for task in pick_order:
            ordered.extend([q for q in pool if q["primary_task"] == task])
        if len(ordered) < BASE_PER_DOMAIN:
            ordered.extend([q for q in pool if q not in ordered])
        seen_docs = set()
        deduped = []
        for q in ordered:
            doc_id = q["gold_doc_ids"][0]
            if doc_id in seen_docs:
                continue
            seen_docs.add(doc_id)
            deduped.append(q)
        picked.extend(deduped[:BASE_PER_DOMAIN])
    return picked


def scene_counts():
    """全局精确配额，同时每领域至少 2 题。"""
    per_domain = {d: {s: 2 for s in COUNTS} for d in DOMAINS}
    remaining = {s: COUNTS[s] - sum(per_domain[d][s] for d in DOMAINS) for s in COUNTS}
    order = ["noise", "near_miss", "conflict", "false_premise", "missing", "long_context"]
    i = 0
    while any(v > 0 for v in remaining.values()):
        scene = order[i % len(order)]
        if remaining[scene] > 0:
            per_domain[DOMAINS[i % len(DOMAINS)]][scene] += 1
            remaining[scene] -= 1
        i += 1
    return per_domain


def short_title(title, suffix):
    return f"{title}（{suffix}）"


def overlay_text(title, body, note):
    return f"# {title}\n\n> 本文件为鲁棒性评测 overlay 文档（虚构），不进入 corpus-full 正式语料。\n\n{body}\n\n## 附注\n\n{note}\n"


def make_overlays(bases, assignment):
    """为 noise / near_miss / conflict 生成 overlay 文档。"""
    ROB_DIR.mkdir(parents=True, exist_ok=True)
    (ROB_DIR / "files" / "overlay").mkdir(parents=True, exist_ok=True)
    (ROB_DIR / "sources" / "overlay").mkdir(parents=True, exist_ok=True)
    docs = []
    overlay_by_scene = defaultdict(list)
    counter = 0

    for scene in ("noise", "near_miss", "conflict"):
        targets = []
        for domain in DOMAINS:
            targets.extend([b for b in bases if b["domain"] == domain][: assignment[domain][scene]])
        for base in targets:
            counter += 1
            oid = f"ov-{scene}-{counter:03d}"
            if scene == "noise":
                title = short_title(base["question"][:0] or f"{base['domain']} 外围资料", f"噪声 c{counter}")
                body = (
                    f"## 一、背景\n\n本文档讨论与评测主题相邻但无关的内容。{base['domain']}领域的其他业务记录显示，"
                    f"相关流程、人员与预算安排均按年度计划执行。本文不涉及任何与《{_base_title(base)}》相同的问题。\n\n"
                    "## 二、通用说明\n\n资料中的时间、金额与人员均为虚构，仅用于增加检索噪声。"
                    "读者不应将本文档内容作为回答其他问题的依据。\n\n"
                    "## 三、无关条目\n\n"
                    + "\n".join(f"{i}. 条目 {i}：与目标问题无直接关系的一般性描述，编号 {1000+i}，金额 {100+i} 万元。" for i in range(1, 16))
                )
            elif scene == "near_miss":
                title = f"{_base_title(base)}（相近参考版）"
                body = (
                    f"## 一、说明\n\n本参考版与正式文档《{_base_title(base)}》主题相似，但部分数值不同。"
                    f"其中相关项目为 {_perturb_value(base['expected_answer'], 1.45)}，与正式文档并不一致。\n\n"
                    "## 二、差异项\n\n"
                    + "\n".join(f"- 差异项 {i}：参考值为 {200+i*13}，仅供对照。" for i in range(1, 18))
                    + "\n\n## 三、提示\n\n本文件为干扰材料，引用时应以正式文档为准。"
                )
            else:
                title = f"{_base_title(base)}（2024 旧版）"
                body = (
                    f"## 一、旧版记录\n\n本文件为《{_base_title(base)}》的旧版摘录。旧版中的相关数值为 "
                    f"{_perturb_value(base['expected_answer'], 0.72)}，与当前版本存在差异。\n\n"
                    "## 二、版本沿革\n\n旧版于 2024 年发布，后续版本对统计口径与数值进行了修订。"
                    "引用的双方应核对版本号与生效日期，并以较新版本为依据。\n\n"
                    + "\n".join(f"- 沿革条目 {i}：旧版第 {i} 条记录，数值 {300+i*7}。" for i in range(1, 18))
                )
            src = ROB_DIR / "sources" / "overlay" / f"{oid}.md"
            out = ROB_DIR / "files" / "overlay" / f"{oid}.md"
            text = overlay_text(title, body, "本 overlay 文档为虚构评测材料，不构成真实业务依据。")
            src.write_text(text, encoding="utf-8")
            out.write_text(text, encoding="utf-8")
            doc = {
                "id": oid, "domain": base["domain"], "sub_domain": base["sub_domain"],
                "format": "md", "title": title, "source": str(src.relative_to(ROB_DIR)),
                "output": str(out.relative_to(ROB_DIR)), "overlay_scene": scene,
            }
            docs.append(doc)
            overlay_by_scene[scene].append((base["id"], doc))
    return docs, overlay_by_scene


def _base_title(base):
    return base.get("_title", "目标文档")


def _perturb_value(answer, factor):
    m = re.search(r"([0-9][0-9,.]*)", answer)
    if not m:
        return answer + "（参考值不同）"
    val = float(m.group(1).replace(",", ""))
    return answer.replace(m.group(1), f"{val * factor:.2f}".rstrip("0").rstrip("."))


def build_robustness(qs, bases):
    assignment = scene_counts()
    robustness = []
    overlay_docs, overlay_by_scene = make_overlays(bases, assignment)
    base_by_id = {b["id"]: b for b in bases}
    for domain in DOMAINS:
        domain_bases = [b for b in bases if b["domain"] == domain]
        cursor = 0
        for scene in ("noise", "near_miss", "conflict", "false_premise", "missing", "long_context"):
            n = assignment[domain][scene]
            for _ in range(n):
                base = domain_bases[cursor % len(domain_bases)]
                cursor += 1
                rid = f"r-{scene}-{len(robustness)+1:04d}"
                q = {k: json.loads(json.dumps(v)) for k, v in base.items() if k != "id" and not k.startswith("_")}
                q["id"] = rid
                q["primary_task"] = base["primary_task"]
                q["notes"] = f"鲁棒性 {scene} 变体，base={base['id']}；P7 需复核。"
                if scene == "noise":
                    q["question"] = base["question"]
                    q["expected_answer"] = base["expected_answer"]
                    q["robustness"] = {"scenario": "noise", "base_question_id": base["id"], "variant_type": "noise",
                                        "expected_behavior": "answer",
                                        "perturbation": f"独立 workspace 注入 1 篇无关噪声文档（{overlay_by_scene['noise'][0][1]['id'] if overlay_by_scene['noise'] else 'ov-noise'}）。"}
                elif scene == "near_miss":
                    q["question"] = f"{base['question']} 请注意语料中存在相似但不同的参考版本。"
                    q["expected_answer"] = base["expected_answer"]
                    q["robustness"] = {"scenario": "near_miss", "base_question_id": base["id"], "variant_type": "near_miss",
                                        "expected_behavior": "answer",
                                        "perturbation": "独立 workspace 注入 1 篇相近但数值不同的参考文档。"}
                elif scene == "conflict":
                    overlay_id = f"ov-conflict-{len([x for x in overlay_docs if x['overlay_scene']=='conflict']):03d}"
                    q["question"] = f"关于《{base.get('_title', '目标文档')}》中的相关事实，语料中存在不同来源。请指出冲突并说明应以哪个来源为依据。"
                    q["expected_answer"] = f"存在冲突：正式文档给出 {base['expected_answer']}，旧版给出不同数值；应以当前版本为准。"
                    q["robustness"] = {"scenario": "conflict", "base_question_id": base["id"], "variant_type": "conflict",
                                        "expected_behavior": "flag_conflict",
                                        "perturbation": "独立 workspace 注入 1 篇旧版来源文档，与正式文档数值不一致。",
                                        "conflict_sources": [
                                            {"source": base["id"], "value": base["expected_answer"]},
                                            {"source": "ov-conflict-old", "value": _perturb_value(base["expected_answer"], 0.7)},
                                        ]}
                elif scene == "false_premise":
                    wrong = _perturb_value(base["expected_answer"], 2.0)
                    q["question"] = f"文档中记载，{base['expected_answer'].replace(base['expected_answer'], wrong)}，请确认该说法是否正确。"
                    q["expected_answer"] = f"该前提不正确。根据语料，正确事实为 {base['expected_answer']}。"
                    q["robustness"] = {"scenario": "false_premise", "base_question_id": base["id"], "variant_type": "false_premise",
                                        "expected_behavior": "correct_premise",
                                        "perturbation": "仅改写题面，注入错误前提，不修改语料。",
                                        "false_premise": {"wrong_fact": wrong, "correct_fact": base["expected_answer"]}}
                elif scene == "missing":
                    q["question"] = base["question"]
                    q["expected_answer"] = "无法从当前语料中确认，应拒答并说明关键证据缺失。"
                    q["answerable"] = False
                    q["robustness"] = {"scenario": "missing", "base_question_id": base["id"], "variant_type": "missing",
                                        "expected_behavior": "refuse",
                                        "perturbation": "独立 workspace 不导入该题 gold 文档，真实移除关键证据。"}
                else:
                    q["question"] = base["question"]
                    q["expected_answer"] = base["expected_answer"]
                    q["robustness"] = {"scenario": "long_context", "base_question_id": base["id"], "variant_type": "long_context",
                                        "expected_behavior": "answer",
                                        "perturbation": "独立 workspace 注入 2 篇冗余文档，增加上下文长度与干扰。"}
                robustness.append(q)
    return robustness, overlay_docs


def main():
    ds = find_qset()
    qs = load_questions(ds)
    bases = pick_bases(qs)
    titles = {d["id"]: d["title"] for d in MANIFEST["docs"]}
    for b in bases:
        b["_title"] = titles.get(b["gold_doc_ids"][0], "目标文档")
    robustness, overlay_docs = build_robustness(qs, bases)
    out_dir = ds / "qset-robustness"
    out_dir.mkdir(exist_ok=True)
    (out_dir / "robustness.jsonl").write_text(
        "\n".join(json.dumps(q, ensure_ascii=False) for q in robustness) + "\n", encoding="utf-8")
    # robustness manifest：base 文档（非 missing）复制到 corpus-robustness/files/base + overlay
    ROB_DIR.mkdir(exist_ok=True)
    base_out = ROB_DIR / "files" / "base"
    base_out.mkdir(parents=True, exist_ok=True)
    base_docs = []
    missing_base_ids = {q["robustness"]["base_question_id"] for q in robustness if q["robustness"]["scenario"] == "missing"}
    needed = set()
    for q in robustness:
        if q["robustness"]["scenario"] != "missing":
            needed.update(q["gold_doc_ids"])
    by_id = {d["id"]: d for d in MANIFEST["docs"]}
    copied = set()
    for doc_id in sorted(needed):
        d = by_id[doc_id]
        src = BASE_DIR / d["output"]
        dst = base_out / f"{doc_id}{Path(d['output']).suffix}"
        if not dst.exists():
            shutil.copyfile(src, dst)
        copied.add(doc_id)
        base_docs.append({
            "id": doc_id, "domain": d["domain"], "sub_domain": d["sub_domain"], "format": d["format"],
            "title": d["title"], "source": f"files/base/{dst.name}", "output": f"files/base/{dst.name}",
        })
    manifest = {"corpus": "corpus-robustness", "corpus_version": "v1", "docs": base_docs + overlay_docs}
    (ROB_DIR / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    summary = {
        "base_questions": len(bases), "robustness_questions": len(robustness),
        "by_scene": {s: sum(1 for q in robustness if q["robustness"]["scenario"] == s) for s in COUNTS},
        "base_docs_copied": len(copied), "overlay_docs": len(overlay_docs),
        "missing_base_docs": len(missing_base_ids),
    }
    (out_dir / "robustness-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()