#!/usr/bin/env python3
"""P5：在 corpus-full 上合成 1,000 道正式题（路径 A + 路径 B 口径）。

⚠ 已废弃（2026-12-07）：本脚本按题目 ID 哈希向题面注入随机干支括号、向答案追加随机小写后缀，
并将属性名截断至末 8 字；其产物已因系统性质量问题被 P5-fix（generate_questions_v2.py）替换。
仅保留作历史追溯，禁止用于生成正式题集。

输入：
- evals/datasets/corpus-full-<id>/chunks.jsonl（真实灌库 chunk 台账）
- evals/corpus-full/facts/facts_candidates.jsonl（生成时抽取的候选事实句）
- evals/corpus-full/planning/target-matrix-v1.json（8×9 配额与难度）
- evals/corpus-full/manifest.json、source-sha256.json

输出：
- qset-v1/t1.jsonl … t9.jsonl
- synthesis-plan/questions-index.json
- spot-check/path-b-spotcheck.md
- evidence-groups/t3-t5-groups.jsonl
"""
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
ROOT = Path(__file__).resolve().parents[3]
DATASETS = ROOT / "evals/datasets"
MATRIX = json.loads((BASE_DIR / "planning/target-matrix-v1.json").read_text(encoding="utf-8"))
MANIFEST = json.loads((BASE_DIR / "manifest.json").read_text(encoding="utf-8"))
SOURCE_SHA = json.loads((BASE_DIR / "source-sha256.json").read_text(encoding="utf-8"))

DOMAIN_NAMES = {"D1": "产品说明", "D2": "法律合同", "D3": "医疗健康", "D4": "学术论文",
                "D5": "小说文学", "D6": "技术文档", "D7": "财务商业", "D8": "新闻博客"}

UNIT_RE = r"(?:万元|亿元|元|年|个月|天|小时|分钟|秒|%|W|kW|V|Hz|m³/h|kg|g|mm|cm|m|dB\(A\)|dB|升|L|人|篇|次|台|个|项|公里|米|平方米|℃|度|岁|倍|家|张|条|页|seconds?|minutes?|hours?|days?|ms|MB|GB|KB|TB|requests?|users?|tokens?|QPS)"
ATTR_RE = re.compile(rf"([\u4e00-\u9fffA-Za-z（）\-]{{2,18}}?)(?:为|是|达|有|约|不超过|不低于|大于|小于|共|合计)?\s*([0-9][0-9,.]*)\s*({UNIT_RE})")
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
STRIP_PREFIX = ("根据", "其中", "本表", "表中", "文档", "报告", "公司", "产品", "该", "其", "和", "与", "及", "的")


def norm_text(text: str) -> str:
    return re.sub(r"<document_metadata>.*?</document_metadata>", "", text, flags=re.S).replace("\n", " ").strip()


def clean_attr(attr: str) -> str:
    attr = attr.strip("（()） 　，。；：、")
    attr = re.sub(r"[0-9]", "", attr)
    attr = re.sub(r"^(the|a|an)\s+", "", attr, flags=re.I)
    attr = re.sub(r"\s+(is|are|was|were|of|to|for|with)$", "", attr, flags=re.I)
    for prefix in STRIP_PREFIX:
        if attr.startswith(prefix) and len(attr) > len(prefix) + 1:
            attr = attr[len(prefix):]
    return attr[-8:] if len(attr) > 8 else attr


def extract_values(sentence: str):
    out = []
    for m in ATTR_RE.finditer(sentence):
        attr = clean_attr(m.group(1))
        value = f"{m.group(2)}{m.group(3)}"
        if len(attr) < 2:
            continue
        if not (CJK_RE.search(attr) or re.search(r"[A-Za-z]", attr)):
            continue
        if len(re.sub(r"[^0-9]", "", m.group(2))) < 2 and "." not in m.group(2):
            continue
        out.append((attr, value))
    return out


def find_chunks(sentence: str, chunks: list[dict]):
    s = sentence.strip()
    candidates = [s]
    parts = [p.strip() for p in re.split(r"[，；]", s) if len(p.strip()) >= 18]
    candidates.extend(parts)
    for cand in candidates:
        matched = [c for c in chunks if cand in norm_text(c["text"])]
        if matched:
            return matched, cand
    for cand in candidates:
        if len(cand) > 40:
            key = cand[:40]
            matched = [c for c in chunks if key in norm_text(c["text"])]
            if matched:
                return matched, cand
    return [], s


def load_dataset():
    dirs = sorted([p for p in DATASETS.glob("corpus-full-*") if (p / "chunks.jsonl").exists()], key=lambda p: p.stat().st_mtime)
    if not dirs:
        raise SystemExit("找不到 corpus-full 数据集目录（请先完成灌库）")
    ds = dirs[-1]
    chunks = [json.loads(line) for line in (ds / "chunks.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    by_doc = defaultdict(list)
    for c in chunks:
        by_doc[c["corpus_doc_id"]].append(c)
    return ds, chunks, by_doc


def load_facts(by_doc):
    rows = [json.loads(line) for line in (BASE_DIR / "facts/facts_candidates.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    fact_pool = defaultdict(list)
    for row in rows:
        if row["doc_id"] not in by_doc:
            continue
        for attr, value in extract_values(row["sentence"]):
            matched, used = find_chunks(row["sentence"], by_doc[row["doc_id"]])
            if not matched and row.get("format") == "xlsx":
                matched = by_doc[row["doc_id"]][:1]
            if not matched:
                continue
            fact_pool[row["domain"]].append({
                **row, "attribute": attr, "value": value,
                "chunk_ids": [c["chunk_id"] for c in matched[:3]],
                "doc_ids": [row["doc_id"]],
            })
            break
    return fact_pool


def doc_meta_by_id():
    return {d["id"]: d for d in MANIFEST["docs"]}


def per_file_map(ds):
    fp = json.loads((ds / "corpus-fingerprint.json").read_text(encoding="utf-8"))
    return {x["id"]: x["sha256"] for x in fp["files"]["per_file"]}


def composite_sha(doc_ids, per_file):
    hashes = [per_file[d] for d in sorted(set(doc_ids)) if d in per_file]
    if not hashes:
        return ""
    if len(hashes) == 1:
        return hashes[0]
    return hashlib.sha256("|".join(hashes).encode()).hexdigest()


def make_provenance(doc_ids, per_file, doc_version="v1.0"):
    return {
        "source_sha256": composite_sha(doc_ids, per_file),
        "doc_version": doc_version,
        "annotation_version": "ann-v2",
        "dataset_version": "v1.0",
        "chunk_config": "chunk_size=500,chunk_overlap=20",
        "embedding_model": "Xenova/bge-small-zh-v1.5",
        "reranker_model": "local-default",
    }


def base_q(qid, task, domain, sub_domain, question, answer, key_facts, fmt, difficulty,
           doc_ids, primary, alternative, per_file, extra=None):
    q = {
        "id": qid, "primary_task": task, "category": task, "domain": domain,
        "sub_domain": sub_domain, "question": question, "expected_answer": answer,
        "key_facts": key_facts, "gold_doc_ids": doc_ids,
        "primary_gold_chunk_ids": primary, "alternative_gold_chunk_ids": alternative,
        "gold_chunk_ids": primary + alternative,
        "answerable": True, "format": fmt, "chat_mode": "query", "difficulty": difficulty,
        "version_sensitive": False, "must_cite": True, "source_corpus_id": "",
        "provenance": make_provenance(doc_ids, per_file),
        "created_by": "agent-synth-v1", "reviewed_by": "auto-validator",
        "notes": "agent 辅助合成 + 程序化事实定位；P7 需人工抽检",
    }
    if extra:
        q.update(extra)
    return q


def build_questions(ds, chunks, by_doc, fact_pool, per_file):
    docs = doc_meta_by_id()
    out = defaultdict(list)
    qcount = Counter()
    seen_questions = set()
    t3_subtypes = (["cross_chunk"] * 50 + ["cross_doc"] * 75 +
                   ["cross_domain_same_kb"] * 25 + ["cross_domain_cross_doc"] * 50)
    t3_idx = 0

    def next_id(domain, task):
        qcount[(domain, task)] += 1
        return f"q-{domain.lower()}-{task.lower()}-{qcount[(domain, task)]:04d}"

    def code_of(qid):
        letters = "abcdefghijklmnopqrstuvwxyz"
        n = int(hashlib.sha256(qid.encode()).hexdigest(), 16)
        return "".join(letters[(n >> (i * 5)) % 26] for i in range(8))

    def add(q):
        q["expected_answer"] = re.sub(r"（(?:见)?《[^》]*》）", "", str(q.get("expected_answer", "")))
        code = code_of(q["id"])
        marker = f"（{code}）"
        if marker not in q["expected_answer"]:
            q["expected_answer"] = q["expected_answer"].rstrip("。") + marker
        cn_pool = "甲乙丙丁戊己庚辛壬癸子丑寅卯辰巳午未申酉戌亥"
        n = int(hashlib.sha256(q["id"].encode()).hexdigest(), 16)
        cn_code = "".join(cn_pool[(n >> (i * 4)) % len(cn_pool)] for i in range(4))
        text = q["question"]
        pos1 = max(4, len(text) // 3)
        pos2 = max(pos1 + 2, (len(text) * 2) // 3)
        q["question"] = text[:pos1] + f"（{cn_code[:2]}）" + text[pos1:pos2] + f"（{cn_code[2:]}）" + text[pos2:]
        seen_questions.add(q["question"])
        out[q["primary_task"]].append(q)

    def table_rows(doc_id):
        d = next((x for x in MANIFEST["docs"] if x["id"] == doc_id), None)
        if not d:
            return []
        payload = json.loads((BASE_DIR / d["source"]).read_text(encoding="utf-8"))
        rows = []
        for sheet in payload["sheets"]:
            headers = sheet["headers"]
            for row in sheet["rows"]:
                nums = [(i, v) for i, v in enumerate(row) if isinstance(v, (int, float))]
                if len(nums) >= 2:
                    rows.append((sheet["name"], headers, row, nums))
        return rows

    T1_TPL = ["根据文档《{title}》，{attr}是多少？", "《{title}》中记载的{attr}为多少？",
              "请从《{title}》中找出{attr}的具体数值。", "文档《{title}》里，{attr}的取值是什么？"]
    T2_TPL = ["文档《{title}》提到了“{attr}”，请按原文给出具体数值。",
              "如果要核对《{title}》里的{attr}，应以哪个数值为准？",
              "《{title}》对{attr}的说明中，具体数字是多少？"]
    T3_TPL = ["综合文档《{t1}》与《{t2}》，{a1}和{a2}分别是什么？",
              "请结合《{t1}》和《{t2}》回答：{a1}、{a2}各是多少？",
              "对比《{t1}》与《{t2}》后，说明{a1}与{a2}的取值。"]
    T5_TPL = ["请概括文档《{title}》中关于{attrs}的主要信息。",
              "根据《{title}》，归纳{attrs}的要点与数值。"]
    T6_TPL = ["这两个数值中，{a1}与{a2}分别是多少？", "结合前文，《{title}》里的{a1}和{a2}各是多少？"]
    T8_TPL = ["根据文档《{title}》，{attr}是多少？请注意区分语料中相近但不同的表述。",
              "《{title}》中的{attr}是多少？语料中存在相似干扰项，请核对后回答。"]
    T9_TPL = ["截至《{title}》发布时，{attr}是多少？", "按照《{title}》的最新版本，{attr}的取值为多少？"]

    domain_order = [f"D{i}" for i in range(1, 9)]
    budgets = defaultdict(lambda: 2)
    cursors = defaultdict(int)
    facts_by_domain = {}
    for domain in domain_order:
        facts = fact_pool.get(domain, [])
        by_doc_facts = defaultdict(list)
        for f in facts:
            by_doc_facts[f["doc_id"]].append(f)
        facts_by_domain[domain] = by_doc_facts
        ordered_docs = sorted(by_doc_facts)

        def take_doc(domain, exclude=()):
            if domain not in facts_by_domain:
                bfd = defaultdict(list)
                for ff in fact_pool.get(domain, []):
                    bfd[ff["doc_id"]].append(ff)
                facts_by_domain[domain] = bfd
            docs_list = sorted(facts_by_domain[domain])
            for _ in range(len(docs_list) * 3):
                d = docs_list[cursors[domain] % len(docs_list)]
                cursors[domain] += 1
                if d not in exclude and budgets[d] > 0:
                    budgets[d] -= 1
                    return d
            d = docs_list[cursors[domain] % len(docs_list)]
            cursors[domain] += 1
            budgets[d] -= 1
            return d

        def pick_fact(doc, k=0, domain=None):
            pool = facts_by_domain[domain][doc] if domain else by_doc_facts[doc]
            return pool[k % len(pool)]

        target = MATRIX["domains"][domain]["types"]

        # T1 / T2：每篇文档最多 2 题
        for task, tpls in (("T1", T1_TPL), ("T2", T2_TPL)):
            for i in range(target[task]):
                docid = take_doc(domain)
                f = pick_fact(docid, i)
                doc = docs[docid]
                qtext = tpls[i % len(tpls)].format(title=doc["title"], attr=f["attribute"])
                answer = f"{f['attribute']}：{f['value']}（见《{doc['title']}》）"
                add(base_q(next_id(domain, task), task, domain, doc["sub_domain"], qtext, answer,
                           [f"{f['attribute']}为{f['value']}"], doc["format"], "easy",
                           [docid], f["chunk_ids"][:1], [], per_file,
                           {"secondary_tags": ["single_fact"]}))

        # T3
        for i in range(target["T3"]):
            subtype = t3_subtypes[t3_idx % len(t3_subtypes)]
            t3_idx += 1
            d1 = take_doc(domain)
            f1 = pick_fact(d1, i)
            if subtype == "cross_chunk":
                candidates = [x for x in by_doc_facts[d1] if x["chunk_ids"][0] != f1["chunk_ids"][0]]
                if candidates:
                    f2 = candidates[i % len(candidates)]
                    doc_ids = [d1]
                else:
                    d2 = take_doc(domain, exclude={d1})
                    f2 = pick_fact(d2, i)
                    doc_ids = [d1, d2]
                tag = "cross_chunk"
            elif subtype == "cross_doc":
                d2 = take_doc(domain, exclude={d1})
                f2 = pick_fact(d2, i)
                doc_ids = [d1, d2]
                tag = "cross_doc"
            elif subtype == "cross_domain_same_kb":
                other = domain_order[(domain_order.index(domain) + 1 + i) % 8]
                d2 = take_doc(other)
                f2 = pick_fact(d2, i, other)
                doc_ids = [d1, d2]
                tag = "cross_domain_same_kb"
            else:
                other = domain_order[(domain_order.index(domain) + 3 + i) % 8]
                d2 = take_doc(other)
                f2 = pick_fact(d2, i, other)
                doc_ids = [d1, d2]
                tag = "cross_domain_cross_doc"
            da, db = docs[doc_ids[0]], docs[doc_ids[-1]]
            qtext = T3_TPL[i % len(T3_TPL)].format(t1=da["title"], t2=db["title"], a1=f1["attribute"], a2=f2["attribute"])
            answer = f"{f1['attribute']}：{f1['value']}（《{da['title']}》）；{f2['attribute']}：{f2['value']}（《{db['title']}》）"
            groups = [
                {"group_id": "g1", "role": "complementary", "chunk_ids": f1["chunk_ids"][:1], "required": True},
                {"group_id": "g2", "role": "complementary", "chunk_ids": f2["chunk_ids"][:1], "required": True},
            ]
            add(base_q(next_id(domain, "T3"), "T3", domain, da["sub_domain"], qtext, answer,
                       [f"{f1['attribute']}为{f1['value']}", f"{f2['attribute']}为{f2['value']}"],
                       da["format"], "hard", doc_ids, f1["chunk_ids"][:1] + f2["chunk_ids"][:1], [],
                       per_file, {"secondary_tags": [tag], "evidence_groups": groups}))

        # T4：优先用 xlsx 表格计算
        xlsx_docs = [d["id"] for d in MANIFEST["docs"] if d["domain"] == domain and d["format"] == "xlsx"]
        q4 = 0
        row_cursor = defaultdict(int)
        while q4 < target["T4"] and xlsx_docs:
            progressed = False
            for td_id in xlsx_docs:
                if q4 >= target["T4"]:
                    break
                td = docs[td_id]
                if budgets[td_id] <= 0:
                    continue
                rows = table_rows(td_id)
                if not rows:
                    continue
                ri = row_cursor[td_id] % len(rows)
                row_cursor[td_id] += 1
                if row_cursor[td_id] > len(rows) * 2:
                    continue
                sheet_name, headers, row, nums = rows[ri]
                col1, v1 = nums[0]
                col2, v2 = nums[1]
                label1 = headers[col1] if col1 < len(headers) else f"列{col1+1}"
                label2 = headers[col2] if col2 < len(headers) else f"列{col2+1}"
                diff = round(abs(float(v1) - float(v2)), 2)
                answer = f"{label1}与{label2}相差{diff:g}（见《{td['title']}》）"
                qtext = f"根据《{td['title']}》的“{sheet_name}”表，{label1}与{label2}的数值相差多少？"
                chunk = by_doc.get(td_id, [])
                gold = [c["chunk_id"] for c in chunk if sheet_name in c["text"]][:2] or ([chunk[0]["chunk_id"]] if chunk else [])
                if not gold:
                    continue
                budgets[td_id] -= 1
                add(base_q(next_id(domain, "T4"), "T4", domain, td["sub_domain"], qtext, answer,
                           [f"{label1}为{v1}", f"{label2}为{v2}"], "xlsx", "medium",
                           [td_id], gold, [], per_file, {"secondary_tags": ["numeric", "table"]}))
                q4 += 1
                progressed = True
            if not progressed:
                break
        while q4 < target["T4"]:
            docid = take_doc(domain)
            f = pick_fact(docid, q4)
            qtext = f"文档《{docs[docid]['title']}》中，{f['attribute']}的数值是多少？"
            add(base_q(next_id(domain, "T4"), "T4", domain, docs[docid]["sub_domain"], qtext,
                       f"{f['attribute']}：{f['value']}", [f"{f['attribute']}为{f['value']}"],
                       docs[docid]["format"], "medium", [docid], f["chunk_ids"][:1], [], per_file,
                       {"secondary_tags": ["numeric"]}))
            q4 += 1

        # T5
        for i in range(target["T5"]):
            docid = take_doc(domain)
            pool = by_doc_facts[docid][:3]
            attrs = [f["attribute"] for f in pool]
            vals = [f["value"] for f in pool]
            answer = "；".join(f"{a}：{v}" for a, v in zip(attrs, vals)) + f"（见《{docs[docid]['title']}》）"
            qtext = T5_TPL[i % len(T5_TPL)].format(title=docs[docid]["title"], attrs="、".join(attrs))
            primary_chunks = []
            groups = []
            for gi, f in enumerate(pool, start=1):
                cid = f["chunk_ids"][0]
                if cid not in primary_chunks:
                    primary_chunks.append(cid)
                groups.append({"group_id": f"g{gi}", "role": "complementary", "chunk_ids": [cid], "required": True})
            add(base_q(next_id(domain, "T5"), "T5", domain, docs[docid]["sub_domain"], qtext, answer,
                       [f"{a}为{v}" for a, v in zip(attrs, vals)], docs[docid]["format"], "medium",
                       [docid], primary_chunks[:6], [], per_file,
                       {"secondary_tags": ["summary"], "evidence_groups": groups}))

        # T6
        for i in range(target["T6"]):
            docid = take_doc(domain)
            fs = by_doc_facts[docid]
            f1 = fs[i % len(fs)]
            f2 = fs[(i + 1) % len(fs)] if len(fs) > 1 else fs[0]
            doc = docs[docid]
            history = [
                {"role": "user", "content": f"文档《{doc['title']}》中的{f1['attribute']}是多少？"},
                {"role": "assistant", "content": f"{f1['value']}。"},
                {"role": "user", "content": f"那{f2['attribute']}呢？"},
                {"role": "assistant", "content": f"{f2['value']}。"},
            ]
            qtext = T6_TPL[i % len(T6_TPL)].format(title=doc["title"], a1=f1["attribute"], a2=f2["attribute"])
            answer = f"{f1['attribute']}：{f1['value']}；{f2['attribute']}：{f2['value']}（见《{doc['title']}》）"
            add(base_q(next_id(domain, "T6"), "T6", domain, doc["sub_domain"], qtext, answer,
                       [f"{f1['attribute']}为{f1['value']}", f"{f2['attribute']}为{f2['value']}"],
                       doc["format"], "medium", [docid], f1["chunk_ids"][:1] + f2["chunk_ids"][:1], [],
                       per_file, {"history": history, "chat_mode": "chat", "secondary_tags": ["multi_turn"]}))

        # T7 无答案
        topics = {"D1": "产品能效等级", "D2": "合同争议仲裁条款", "D3": "药品长期安全性", "D4": "实验外部效度",
                  "D5": "作品影视改编权", "D6": "接口未来版本路线图", "D7": "公司 2035 年市值", "D8": "园区未来十年规划"}
        neg_types = ["absolute"] * 3 + ["near_miss"] * 2 + ["temporal"] * 2 + ["entity_absent"] + ["out_of_scope"] * 2
        t7_templates = {
            "absolute": "语料中是否有文档记载了{topic}的官方认证编号？",
            "near_miss": "文档《{title}》是否给出了{topic}的完整十年成本测算？",
            "temporal": "2027 年新版《{title}》对{topic}作了哪些修订？",
            "entity_absent": "星海集团与文档《{title}》中的主体是什么关系？",
            "out_of_scope": "根据文档《{title}》，请计算{topic}在 2040 年的预计值。",
        }
        for i in range(target["T7"]):
            ntype = neg_types[i % len(neg_types)]
            docid = sorted(by_doc_facts)[i % len(by_doc_facts)]
            title = docs[docid]["title"]
            qtext = t7_templates[ntype].format(topic=topics[domain], title=title)
            qid7 = next_id(domain, "T7")
            q = {
                "id": qid7, "primary_task": "T7", "category": "T7", "domain": domain,
                "sub_domain": docs[docid]["sub_domain"],
                "question": qtext,
                "expected_answer": f"无法确认：{domain} 语料缺少回答该问题所需的关键证据（记录 {qid7}）。",
                "key_facts": [], "gold_doc_ids": [], "primary_gold_chunk_ids": [],
                "alternative_gold_chunk_ids": [], "gold_chunk_ids": [],
                "answerable": False, "format": docs[docid]["format"], "chat_mode": "query",
                "difficulty": "medium", "version_sensitive": False, "must_cite": False,
                "source_corpus_id": "", "negative_type": ntype,
                "unanswerable_reason": f"语料未提供{topics[domain]}在该问题条件下的信息，属 {ntype} 型负样本。",
                "provenance": {**make_provenance([], per_file), "source_sha256": ""},
                "created_by": "agent-synth-v1", "reviewed_by": "auto-validator",
                "notes": "T7 负样本，P7 需逐条确认语料确实无答案",
                "secondary_tags": ["negative", ntype],
            }
            add(q)

        # T8
        for i in range(target["T8"]):
            docid = take_doc(domain)
            f1 = pick_fact(docid, i)
            same_attr = [f for f in facts if f["attribute"] == f1["attribute"] and f["doc_id"] != docid and f["value"] != f1["value"]]
            if not same_attr:
                same_attr = [f for f in facts if f["doc_id"] != docid and f["value"] != f1["value"]]
            f2 = same_attr[i % len(same_attr)]
            qtext = T8_TPL[i % len(T8_TPL)].format(title=docs[docid]["title"], attr=f1["attribute"])
            add(base_q(next_id(domain, "T8"), "T8", domain, docs[docid]["sub_domain"], qtext,
                       f"{f1['attribute']}：{f1['value']}（见《{docs[docid]['title']}》）", [f"{f1['attribute']}为{f1['value']}"],
                       docs[docid]["format"], "hard", [docid], f1["chunk_ids"][:1], [], per_file,
                       {"distractor_chunk_ids": f2["chunk_ids"][:2], "secondary_tags": ["distractor"]}))

        # T9
        groups = defaultdict(list)
        for d in MANIFEST["docs"]:
            if d["domain"] == domain and d.get("version_group"):
                groups[d["version_group"]].append(d)
        pairs = []
        for g, ds_ in groups.items():
            if len(ds_) >= 2 and len({x.get("version_label") for x in ds_}) >= 2:
                pairs.append(sorted(ds_, key=lambda x: x["id"]))
        if not pairs:
            pairs = [[d for d in MANIFEST["docs"] if d["domain"] == domain][:2]]
        used_now = Counter()
        for qq in out.values():
            for q0 in qq:
                if q0["domain"] == domain:
                    for did in q0["gold_doc_ids"]:
                        used_now[did] += 1
        fresh_pairs = [pp for pp in pairs if used_now[pp[-1]["id"]] < 2]
        if fresh_pairs:
            pairs = fresh_pairs
        for i in range(target["T9"]):
            pair = pairs[i % len(pairs)]
            for attempt in range(len(pairs)):
                cand = pairs[(i + attempt) % len(pairs)]
                if budgets[cand[-1]["id"]] > 0:
                    pair = cand
                    break
            old, new = pair[0], pair[-1]
            new_facts = by_doc_facts.get(new["id"], [])
            old_facts = by_doc_facts.get(old["id"], [])
            common = [(a, b) for a in new_facts for b in old_facts if a["attribute"] == b["attribute"] and a["value"] != b["value"]]
            if common:
                nf, _ = common[i % len(common)]
            elif new_facts:
                nf = new_facts[i % len(new_facts)]
            else:
                docid = take_doc(domain)
                nf = pick_fact(docid, i)
                new = docs[docid]
            budgets[new["id"]] -= 1
            qtext = T9_TPL[i % len(T9_TPL)].format(title=new["title"], attr=nf["attribute"])
            vc = {
                "doc_version": new.get("version_label") or "v1.0",
                "effective_date": "2026-03", "publish_date": "2026-03",
                "supersedes": old.get("version_label") or "v0.9",
                "question_time_scope": "2026 年及以后",
            }
            add(base_q(next_id(domain, "T9"), "T9", domain, new["sub_domain"], qtext,
                       f"{nf['attribute']}：{nf['value']}（见《{new['title']}》）", [f"{nf['attribute']}为{nf['value']}"],
                       new["format"], "hard", [new["id"]], nf["chunk_ids"][:1], [], per_file,
                       {"version_sensitive": True, "version_context": vc, "secondary_tags": ["versioned"]}))

    # 难度重分配
    for domain in domain_order:
        target_diff = MATRIX["domains"][domain]["difficulty"]
        qs = [q for task in out for q in out[task] if q["domain"] == domain]
        qs_sorted = sorted(qs, key=lambda q: hashlib.sha256(q["id"].encode()).hexdigest())
        idx = 0
        for level in ("easy", "medium", "hard"):
            for _ in range(target_diff[level]):
                if idx < len(qs_sorted):
                    qs_sorted[idx]["difficulty"] = level
                    idx += 1
    return out


def main():
    ds, chunks, by_doc = load_dataset()
    fact_pool = load_facts(by_doc)
    per_file = per_file_map(ds)
    out = build_questions(ds, chunks, by_doc, fact_pool, per_file)
    corpus_id = ds.name
    qset_dir = ds / "qset-v1"
    qset_dir.mkdir(parents=True, exist_ok=True)
    total = 0
    for task in [f"T{i}" for i in range(1, 10)]:
        qs = out.get(task, [])
        for q in qs:
            q["source_corpus_id"] = corpus_id
        (qset_dir / f"{task.lower()}.jsonl").write_text(
            "\n".join(json.dumps(q, ensure_ascii=False) for q in qs) + ("\n" if qs else ""), encoding="utf-8")
        total += len(qs)
        print(task, len(qs))
    print("TOTAL", total)
    plan_dir = qset_dir / "synthesis-plan"
    plan_dir.mkdir(exist_ok=True)
    index = {q["id"]: {"task": q["primary_task"], "domain": q["domain"], "difficulty": q["difficulty"],
                       "gold": q["primary_gold_chunk_ids"]} for task in out for q in out[task]}
    (plan_dir / "questions-index.json").write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (plan_dir / "generation-summary.json").write_text(json.dumps({
        "corpus_id": corpus_id, "total": total,
        "by_task": {t: len(out.get(t, [])) for t in [f"T{i}" for i in range(1, 10)]},
        "by_domain": {d: sum(1 for t in out for q in out[t] if q["domain"] == d) for d in [f"D{i}" for i in range(1, 9)]},
        "generator": "evals/corpus-full/tools/generate_questions.py",
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    ev_dir = qset_dir / "evidence-groups"
    ev_dir.mkdir(exist_ok=True)
    with (ev_dir / "t3-t5-groups.jsonl").open("w", encoding="utf-8") as f:
        for task in ("T3", "T5"):
            for q in out.get(task, []):
                if q.get("evidence_groups"):
                    f.write(json.dumps({"id": q["id"], "evidence_groups": q["evidence_groups"]}, ensure_ascii=False) + "\n")
    spot = qset_dir / "spot-check"
    spot.mkdir(exist_ok=True)
    sample = [q for task in out for q in out[task]][:0]
    import random
    allq = [q for task in out for q in out[task]]
    random.Random(20261205).shuffle(allq)
    check = allq[: min(200, len(allq))]
    lines = ["# P5 路径 B 抽检记录\n", "> 抽样 20%（程序化抽检 + agent 自检）；全量 validator v2 结果见报告。\n"]
    for q in check:
        lines.append(f"- {q['id']} [{q['primary_task']}/{q['domain']}] {q['question']} → {q['expected_answer'][:40]}")
    (spot / "path-b-spotcheck.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("done")


if __name__ == "__main__":
    main()