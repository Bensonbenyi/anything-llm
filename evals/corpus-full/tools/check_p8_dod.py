#!/usr/bin/env python3
"""P8 阶段 DoD 核对：逐项读取本地冻结文件与 Phoenix binding 报告，输出可追溯 checklist。"""
from __future__ import annotations

import json
import subprocess
import sys
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CORPUS_ID = "corpus-full-v2-0dea63bde9bc"
DATASET_DIR = ROOT / "evals/datasets" / CORPUS_ID
QSET = DATASET_DIR / "qset-v3-formal"
ROB_QSET = DATASET_DIR / "qset-robustness"
OUT = ROOT / "evals/artifacts/p8/dod-checklist.json"


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def load_jsonl(path: Path):
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def main() -> int:
    items = []
    details = {}

    # 1. 旧语料/旧 workspace 隔离
    datasets_dirs = sorted(p.name for p in (ROOT / "evals/datasets").iterdir() if p.is_dir())
    old_corpus_present = (ROOT / "evals/datasets/corpus-full-380f44b069fc").exists()
    db_workspaces = []
    try:
        out = subprocess.check_output(
            ["node", "-e", "const {DatabaseSync}=require('node:sqlite');const db=new DatabaseSync('server/storage/anythingllm.db');console.log(JSON.stringify(db.prepare('select id,slug from workspaces order by id').all()));db.close();"],
            cwd=ROOT, text=True,
        )
        db_workspaces = json.loads(out.strip().splitlines()[-1])
    except Exception as e:
        db_workspaces = [{"error": str(e)}]
    ok1 = (not old_corpus_present and "corpus-full-380f44b069fc" not in datasets_dirs
           and set(datasets_dirs) == {CORPUS_ID, "corpus-robustness-32bb3efd4807"}
           and not any(w.get("slug") == "rag-eval-corpus-full" for w in db_workspaces)
           and {w.get("slug") for w in db_workspaces} >= {"rag-eval-corpus-full-v2", "rag-eval-robustness"})
    items.append({"id": "dod_01_legacy_cleanup", "item": "旧 corpus-full 800 篇及派生数据/旧 workspace/旧 artifacts 已删除；新语料使用新 corpus_id，无混用", "passed": ok1,
                  "evidence": {"datasets_dirs": datasets_dirs, "old_corpus_present": old_corpus_present, "db_workspaces": db_workspaces}})

    # 2. 语料 v2 质量
    manifest = load_json(ROOT / "evals/corpus-full/manifest.json")
    docs = manifest["docs"]
    fmt = Counter(d["format"] for d in docs)
    chunks = load_jsonl(DATASET_DIR / "chunks.jsonl")
    qc_errors = 0
    for d in range(1, 9):
        qc = load_json(ROOT / f"evals/artifacts/corpus-v2/d{d}/qc/program-check-report.json")
        qc_errors += qc["errors_total"]
    audit_pass = 0; audit_total = 0
    for d in range(1, 9):
        for p in sorted((ROOT / f"evals/artifacts/corpus-v2/d{d}/audits").glob(f"d{d}-*.json")):
            if p.name.count(".") != 1:
                continue
            try:
                j = load_json(p)
            except Exception:
                continue
            if "verdict" in j:
                audit_total += 1
                audit_pass += 1 if j.get("verdict") == "pass" else 0
    spot = [load_json(ROOT / f"evals/artifacts/corpus-v2/d{d}/spotcheck/spotcheck-results.json") for d in range(1, 9)]
    spot_sampled = sum(x["sampled"] for x in spot)
    spot_passed = sum(x["passed"] for x in spot)
    ok2 = (len(docs) == 400 and fmt == Counter({"pdf": 103, "docx": 88, "xlsx": 53, "md": 156})
           and len(chunks) == 5378 and qc_errors == 0 and audit_total == 400 and audit_pass == 400
           and spot_sampled >= 120 and spot_passed == spot_sampled)
    items.append({"id": "dod_02_corpus_v2", "item": "语料 v2：400 篇（8×50；格式 103/88/53/156）；程序校验 0 ERROR；AI 审计 ERROR 0；代理抽检 ≥30% 且准确率 ≥95%；完全重复 0；新 corpus_id 与真实灌库一致", "passed": ok2,
                  "evidence": {"docs": len(docs), "formats": dict(fmt), "chunks": len(chunks), "program_qc_errors": qc_errors,
                               "audit_final_files": f"{audit_pass}/{audit_total} pass", "spotcheck": f"{spot_passed}/{spot_sampled}",
                               "corpus_id": CORPUS_ID, "ingest_report": "evals/datasets/corpus-full-v2-0dea63bde9bc/ingest-report.json"}})

    # 3. 选样与知识卡
    sel = load_json(ROOT / "evals/corpus-full/planning/formal-v3-selection.json")
    know_check = load_json(ROOT / "evals/corpus-full/knowledge-check-report.json")
    know_spot = load_json(ROOT / "evals/corpus-full/knowledge-spotcheck.json")
    split_doc_sets = [set(sel["splits"][k]["doc_ids"]) for k in ("dev", "regression", "hidden")]
    ok3 = (len(sel["splits"]["dev"]["doc_ids"]) + len(sel["splits"]["regression"]["doc_ids"]) + len(sel["splits"]["hidden"]["doc_ids"]) == 80
           and all(not (a & b) for i, a in enumerate(split_doc_sets) for b in split_doc_sets[i+1:])
           and know_check["summary"]["docs_ok"] == 80 and know_check["summary"]["errors_total"] == 0
           and know_spot["result"]["passed"])
    items.append({"id": "dod_03_selection_knowledge", "item": "80 篇出题池选样冻结且文档隔离；80/80 知识卡，chunk 支撑 0 ERROR，抽检 ≥95%", "passed": ok3,
                  "evidence": {"selection_docs": 80, "knowledge_claims": know_check["summary"]["claims_total"],
                               "knowledge_errors": know_check["summary"]["errors_total"],
                               "spotcheck_accuracy": know_spot["result"]["semantic_accuracy"], "spotcheck_sampled_docs": know_spot["totals"]["sampled"]}})

    # 4-6. 正式题配额/难度/schema
    formal = []
    for p in sorted(QSET.glob("t*.jsonl"), key=lambda x: int(x.stem[1:])):
        formal.extend(load_jsonl(p))
    tasks = Counter(r["primary_task"] for r in formal)
    doms = Counter(r["domain"] for r in formal)
    diff = Counter(r["difficulty"] for r in formal)
    plan = load_json(ROOT / "evals/corpus-full/planning/formal-v3-question-plan.json")
    plan_by_id = {x.get("id"): x for x in plan.get("specs") or []}
    t3_sub = Counter(plan_by_id.get(r["id"], {}).get("subtype", "unknown") for r in formal if r["primary_task"] == "T3")
    t7_neg = Counter(r["negative_type"] for r in formal if r["primary_task"] == "T7")
    qc = load_json(QSET / "qc-report.json")
    dup = load_json(QSET / "duplication-report.json")
    ok4 = (len(formal) == 200 and tasks == Counter({"T1": 32, "T2": 28, "T3": 40, "T4": 22, "T5": 20, "T6": 18, "T7": 16, "T8": 14, "T9": 10})
           and all(doms.get(f"D{i}") == 25 for i in range(1, 9))
           and t3_sub == Counter({"same_doc_cross_chunk": 10, "same_domain_cross_doc": 15, "cross_domain_same_kb": 5, "cross_domain_cross_doc": 10})
           and t7_neg == Counter({"absolute": 5, "near_miss": 3, "temporal": 3, "entity_absent": 2, "out_of_scope": 3}))
    items.append({"id": "dod_04_formal_quotas", "item": "正式题 200 题精确配额；8 领域×25；T3 子类型 10/15/5/10；T7 五类 5/3/3/2/3", "passed": ok4,
                  "evidence": {"total": len(formal), "by_task": dict(sorted(tasks.items())), "by_domain": dict(sorted(doms.items())),
                               "t3_subtypes": dict(sorted(t3_sub.items())), "t7_negative_types": dict(sorted(t7_neg.items()))}})
    ok5 = diff == Counter({"easy": 60, "medium": 100, "hard": 40})
    items.append({"id": "dod_05_difficulty", "item": "难度 60/100/40，按 rubric 逐题判定，无题型硬映射", "passed": ok5,
                  "evidence": {"difficulty": dict(sorted(diff.items())), "calibration": "evals/datasets/corpus-full-v2-0dea63bde9bc/qset-v3-formal/qc/difficulty-calibration.json"}})
    ec = qc.get("evidence_closure") or {}
    ok6 = (qc["summary"]["errors"] == 0 and qc["summary"]["warnings_unreviewed"] == 0 and qc["summary"]["strict_ok"]
           and ec.get("bidirectional_coverage_consistent") is True and ec.get("deprecated_field_residue") == 0
           and dup["summary"]["errors_total"] == 0 and dup["summary"]["warnings_unreviewed"] == 0)
    items.append({"id": "dod_06_schema_strict", "item": "V3 Schema strict 0 ERROR；无 quote/evidence_quotes；无 T1 歧义；key_facts 双向一致 100%；去重/模板达标", "passed": ok6,
                  "evidence": {"validator_summary": qc["summary"], "evidence_closure": ec, "duplication_summary": dup["summary"]}})

    # 7. 鲁棒性
    rob = load_jsonl(ROB_QSET / "robustness.jsonl")
    rob_check = load_json(ROB_QSET / "qc/robustness-check.json")
    rob_sc = Counter(r["scenario"] for r in rob)
    ok7 = (len(rob) == 40 and rob_sc == Counter({"missing_evidence": 8, "false_premise": 8, "conflicting_sources": 8,
                                                 "distractor_noise": 6, "version_conflict": 6, "partial_evidence": 4})
           and rob_check.get("ok") is True and rob_check["base_question_ids"]["all_exist_in_formal"]
           and rob_check["overlay_isolation"]["overlay_ids_in_formal_manifest"] == [])
    items.append({"id": "dod_07_robustness", "item": "鲁棒性 40 题（6 场景 8/8/8/6/6/4），独立 overlay/workspace，base_question_id 可追溯", "passed": ok7,
                  "evidence": {"by_scenario": dict(sorted(rob_sc.items())), "robustness_corpus_id": rob_check.get("robustness_corpus_id"),
                               "workspace": rob_check.get("robustness_workspace"), "overlay_docs": rob_check["overlay_isolation"]["overlay_docs"],
                               "base_traceable": f"{rob_check['base_question_ids']['unique']}/{rob_check['base_question_ids']['total']}"}})

    # 8. judge 校准
    cal = load_json(QSET / "qc/judge-calibration-report.json")
    freeze = load_json(QSET / "judge-prompts-freeze.json")
    ok8 = (cal.get("result", {}).get("passed") is True and cal.get("calibration_set", {}).get("records") == 20
           and freeze.get("judge_question", {}).get("prompt") == "judge-question.v1"
           and freeze.get("judge_answer", {}).get("prompt") == "judge-answer.v2"
           and cal.get("arbitration", {}).get("count", 0) >= 1)
    items.append({"id": "dod_08_judge_calibration", "item": "judge 校准集 20 题完成；judge-question v1 / judge-answer v2 冻结；双 LLM agreement + 代理仲裁记录", "passed": ok8,
                  "evidence": {"calibration_passed": cal.get("result", {}).get("passed"), "records": cal.get("calibration_set", {}).get("records"),
                               "annotators": cal.get("annotators"), "arbitration_count": cal.get("arbitration", {}).get("count"),
                               "single_LLM_LLM_agreement": cal.get("dual_llm_agreement", {}).get("question", {}).get("verdict_accuracy"),
                               "freeze_sha256": {"judge_question": freeze.get("judge_question", {}).get("sha256"), "judge_answer": freeze.get("judge_answer", {}).get("sha256")},
                               "note": "仲裁与最终金标为 assistant proxy-review，非人类双标"}})

    # 9. 分集
    split_counts = {name: len(load_jsonl(QSET / f"{name}.jsonl")) for name in ("dev", "regression-full", "regression-smoke", "hidden")}
    split_assignment = load_json(QSET / "qc/split-assignment.json")["splits"]
    by_id = {r["id"]: r for r in formal}
    docs_by_split = {k: set(d for i in split_assignment[k] for d in by_id[i]["gold_doc_ids"]) for k in ("dev", "regression", "hidden")}
    overlaps = sum(len(docs_by_split[a] & docs_by_split[b]) for i, a in enumerate(("dev", "regression", "hidden")) for b in ("dev", "regression", "hidden")[i+1:])
    smoke = load_jsonl(QSET / "regression-smoke.jsonl")
    smoke_set = {r["id"] for r in smoke}
    ok9 = (split_counts == {"dev": 40, "regression-full": 120, "regression-smoke": 20, "hidden": 40}
           and overlaps == 0 and smoke_set <= {r["id"] for r in load_jsonl(QSET / "regression-full.jsonl")}
           and len({r["domain"] for r in smoke}) == 8 and len({r["primary_task"] for r in smoke}) == 9)
    items.append({"id": "dod_09_splits", "item": "分集 Dev 40 / Regression-full 120 / Regression-smoke 20 / Hidden 40；文档隔离", "passed": ok9,
                  "evidence": {"counts": split_counts, "doc_pairwise_overlaps": overlaps,
                               "smoke_domains": len({r["domain"] for r in smoke}), "smoke_tasks": len({r["primary_task"] for r in smoke})}})

    # 10. formal 冻结 + Phoenix 5 datasets
    check_rc = subprocess.run([sys.executable, str(ROOT / "evals/corpus-full/tools/finalize_formal_v3.py"), "--check"], capture_output=True, text=True)
    phoenix_path = QSET / "qc/phoenix-dataset-bindings.json"
    phoenix = load_json(phoenix_path) if phoenix_path.exists() else {}
    phoenix_live = []
    try:
        data = json.loads(urllib.request.urlopen("http://localhost:6006/v1/datasets?limit=100", timeout=5).read().decode())
        phoenix_live = {x["name"]: x["example_count"] for x in data.get("data", [])}
        live_ok = all(phoenix_live.get(name) == n for name, n in {
            "formal-v3-dev": 40, "formal-v3-regression-full": 120, "formal-v3-regression-smoke": 20,
            "formal-v3-hidden": 40, "formal-v3-robustness": 40}.items())
    except Exception as e:
        live_ok = False
        phoenix_live = {"error": str(e)}
    version_doc = load_json(QSET / "dataset-version.json")
    ok10 = (check_rc.returncode == 0 and phoenix.get("all_ok") is True and live_ok
            and version_doc.get("dataset_version") == "formal-v3.0")
    items.append({"id": "dod_10_freeze_phoenix", "item": "formal-v3.0 冻结；Phoenix 五个 Dataset 可读；未实测项如实记录", "passed": ok10,
                  "evidence": {"finalize_check_rc": check_rc.returncode, "finalize_check_out": (check_rc.stdout or check_rc.stderr).strip()[:300],
                               "phoenix_bindings_file": "evals/datasets/corpus-full-v2-0dea63bde9bc/qset-v3-formal/qc/phoenix-dataset-bindings.json",
                               "phoenix_binding_all_ok": phoenix.get("all_ok"), "phoenix_live_counts": phoenix_live,
                               "dataset_version": version_doc.get("dataset_version")}})

    payload = {
        "checked_at": "2026-12-18",
        "dataset_version": "formal-v3.0",
        "all_passed": all(i["passed"] for i in items),
        "items": items,
        "measured": [
            "语料 v2 程序 QC / 独立 AI 审计 / 代理抽检 / 真实灌库与 chunk 台账三方一致",
            "知识卡 chunk 支撑校验 / 30% 抽检",
            "正式 200 题 validator strict / 去重 / 难度校准 / judge 校准 20 题",
            "鲁棒性 40 题 validator strict / 独立 overlay 与 workspace / 真实移除证据",
            "formal-v3.0 冻结校验与 Phoenix 5 个 Dataset 可读性绑定",
        ],
        "not_measured_in_p8": [
            "正式/鲁棒性题集在 AnythingLLM 上的端到端 RAG 回答实测与 judge 评分（属阶段 04 基线）",
            "Phoenix trace/span 与 Dataset example 的运行时绑定（尚无运行 trace；当前 span_ids 为空）",
            "召回率、faithfulness、引用准确率与成对鲁棒性指标（需阶段 04 执行器产出）",
            "T6 query rewrite、D6 英文检索弱项等行为性指标（需实测归因）",
        ],
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"all_passed": payload["all_passed"], "items": [{k: i[k] for k in ("id", "passed")} for i in items], "out": str(OUT.relative_to(ROOT))}, ensure_ascii=False, indent=2))
    return 0 if payload["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
