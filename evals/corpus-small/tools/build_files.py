#!/usr/bin/env python3
"""确定性生成 corpus-small 的 pdf / docx / xlsx 成品。

设计约定：
- 源文本（md / json）是权威资产并提交 git；本脚本只负责格式转换，不改写内容。
- 固定字体、固定文档属性、归一化 zip 时间戳，保证同一源重复执行得到一致二进制。
- 仅依赖 reportlab / python-docx / openpyxl（本机已安装）。

用法：
    python3 tools/build_files.py                # 生成 manifest 中全部条目
    python3 tools/build_files.py --only d1-01   # 只生成指定 id（逗号分隔）
    python3 tools/build_files.py --no-sha       # 不写 sha256 清单
"""

import argparse
import hashlib
import html
import json
import platform
import re
import shutil
import sys
import zipfile
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt

from reportlab import rl_config
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

BASE_DIR = Path(__file__).resolve().parents[1]
MANIFEST_PATH = BASE_DIR / "manifest.json"
FIXED_DATETIME = datetime(2025, 1, 1, 0, 0, 0)

# 使用嵌入 TTF 而不是 CID 字体：collector 内置的 pdf.js 1.10 未配置 CMap，
# 实测 CID 字体（STSong-Light）会报 bad XRef entry，TTF 子集可正常提取中文。
FONT_CANDIDATES = [
    ("env:EVAL_CORPUS_FONT", None),
    ("macOS Arial Unicode", "/System/Library/Fonts/Supplemental/Arial Unicode.ttf"),
    ("macOS Songti", "/System/Library/Fonts/Supplemental/Songti.ttc"),
    ("Linux Noto CJK", "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
    ("Linux WenQuanYi", "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"),
]

PDF_FONT_NAME = "CorpusCJK"
FONT_PATH_USED = None


# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------

def load_manifest():
    with MANIFEST_PATH.open(encoding="utf-8") as f:
        return json.load(f)


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def normalize_zip(path: Path):
    """把 docx/xlsx 的 zip 条目时间戳与 core.xml 时间固定，保证二进制可复现。"""
    tmp = path.with_name(path.name + ".norm")
    fixed_iso = FIXED_DATETIME.strftime("%Y-%m-%dT%H:%M:%SZ")
    with zipfile.ZipFile(path, "r") as zin, zipfile.ZipFile(
        tmp, "w", zipfile.ZIP_DEFLATED
    ) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "docProps/core.xml":
                text = data.decode("utf-8")
                text = re.sub(
                    r"(<dcterms:modified[^>]*>)[^<]*(</dcterms:modified>)",
                    rf"\g<1>{fixed_iso}\2",
                    text,
                )
                text = re.sub(
                    r"(<dcterms:created[^>]*>)[^<]*(</dcterms:created>)",
                    rf"\g<1>{fixed_iso}\2",
                    text,
                )
                data = text.encode("utf-8")
            info = zipfile.ZipInfo(item.filename, date_time=(1980, 1, 1, 0, 0, 0))
            info.external_attr = item.external_attr
            info.compress_type = zipfile.ZIP_DEFLATED
            zout.writestr(info, data)
    tmp.replace(path)


def register_pdf_font():
    global FONT_PATH_USED
    import os

    candidates = []
    env_path = os.environ.get("EVAL_CORPUS_FONT")
    if env_path:
        candidates.append(("env:EVAL_CORPUS_FONT", env_path))
    for label, path in FONT_CANDIDATES:
        if path:
            candidates.append((label, path))

    for label, path in candidates:
        p = Path(path)
        if not p.exists():
            continue
        try:
            if p.suffix.lower() == ".ttc":
                # TTC 包含多个子字体，逐个尝试直到成功；0 通常是常规字重。
                for idx in range(8):
                    try:
                        pdfmetrics.registerFont(
                            TTFont(PDF_FONT_NAME, str(p), subfontIndex=idx)
                        )
                        FONT_PATH_USED = f"{p}#{idx}"
                        return
                    except Exception:
                        continue
            else:
                pdfmetrics.registerFont(TTFont(PDF_FONT_NAME, str(p)))
                FONT_PATH_USED = str(p)
                return
        except Exception as exc:  # noqa: BLE001
            print(f"[font] skip {label}: {exc}", file=sys.stderr)

    raise RuntimeError(
        "未找到可用中文字体。请设置 EVAL_CORPUS_FONT 指向一个支持中文的 TTF/TTC。"
    )


# ---------------------------------------------------------------------------
# Markdown 解析
# ---------------------------------------------------------------------------

def is_structural(line: str) -> bool:
    s = line.strip()
    if not s:
        return True
    if re.match(r"^#{1,6}\s+", s):
        return True
    if s.startswith("|"):
        return True
    if s.startswith(">"):
        return True
    if s in ("---", "***"):
        return True
    if re.match(r"^([-*]|\d+[.、])\s+", s):
        return True
    return False


def split_table_row(line: str):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def parse_markdown(text: str):
    blocks = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        raw = lines[i]
        line = raw.rstrip()
        if not line.strip():
            i += 1
            continue
        if line.strip().startswith("```"):
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                i += 1
            i += 1
            continue

        m = re.match(r"^(#{1,6})\s+(.*)$", line.strip())
        if m:
            blocks.append(("heading", len(m.group(1)), m.group(2).strip()))
            i += 1
            continue

        if line.strip().startswith("|") and i + 1 < len(lines):
            sep = lines[i + 1].strip()
            if re.match(r"^\|[\s:|\-]+\|$", sep):
                header = split_table_row(line)
                i += 2
                rows = []
                while i < len(lines) and lines[i].strip().startswith("|"):
                    rows.append(split_table_row(lines[i]))
                    i += 1
                blocks.append(("table", header, rows))
                continue

        if re.match(r"^([-*]|\d+[.、])\s+", line.strip()):
            items = []
            while i < len(lines) and re.match(
                r"^([-*]|\d+[.、])\s+", lines[i].strip()
            ):
                items.append(
                    re.sub(r"^([-*]|\d+[.、])\s+", "", lines[i].strip())
                )
                i += 1
            blocks.append(("list", items))
            continue

        if line.strip().startswith(">"):
            quote = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                quote.append(lines[i].strip().lstrip(">").strip())
                i += 1
            blocks.append(("quote", " ".join(quote)))
            continue

        if line.strip() in ("---", "***"):
            blocks.append(("hr",))
            i += 1
            continue

        para = [line.strip()]
        i += 1
        while i < len(lines) and lines[i].strip() and not is_structural(lines[i]):
            para.append(lines[i].strip())
            i += 1
        blocks.append(("paragraph", " ".join(para)))

    return blocks


def inline_segments(text: str):
    """把 **bold** 拆成 [(文本, 是否加粗)]，并去掉 markdown 标记。"""
    segments = []
    for part in re.split(r"(\*\*[^*]+\*\*)", text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            segments.append((part[2:-2], True))
        else:
            segments.append((part.replace("**", ""), False))
    return segments


def plain_text(text: str) -> str:
    return "".join(seg[0] for seg in inline_segments(text))


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------

def pdf_styles():
    base = ParagraphStyle(
        "Body",
        fontName=PDF_FONT_NAME,
        fontSize=10.5,
        leading=17,
        spaceAfter=6,
        wordWrap="CJK",
    )
    return {
        "h1": ParagraphStyle(
            "H1",
            fontName=PDF_FONT_NAME,
            fontSize=18,
            leading=24,
            spaceBefore=4,
            spaceAfter=12,
            alignment=TA_CENTER,
        ),
        "h2": ParagraphStyle(
            "H2",
            fontName=PDF_FONT_NAME,
            fontSize=14,
            leading=20,
            spaceBefore=12,
            spaceAfter=6,
        ),
        "h3": ParagraphStyle(
            "H3",
            fontName=PDF_FONT_NAME,
            fontSize=12,
            leading=18,
            spaceBefore=8,
            spaceAfter=4,
        ),
        "body": base,
        "bullet": ParagraphStyle(
            "Bullet", parent=base, leftIndent=14, spaceAfter=3
        ),
        "quote": ParagraphStyle(
            "Quote",
            parent=base,
            leftIndent=12,
            textColor=colors.HexColor("#555555"),
            fontSize=9.5,
        ),
        "cell": ParagraphStyle(
            "Cell",
            fontName=PDF_FONT_NAME,
            fontSize=8.5,
            leading=12,
            wordWrap="CJK",
        ),
        "cell_small": ParagraphStyle(
            "CellSmall",
            fontName=PDF_FONT_NAME,
            fontSize=7.5,
            leading=10,
            wordWrap="CJK",
        ),
    }


def pdf_paragraph(text: str, style):
    escaped = "".join(
        f"<b>{html.escape(seg)}</b>" if bold else html.escape(seg)
        for seg, bold in inline_segments(text)
    )
    return Paragraph(escaped, style)


def build_pdf(doc_meta, blocks, out_path: Path):
    styles = pdf_styles()
    doc = SimpleDocTemplate(
        str(out_path),
        pagesize=A4,
        leftMargin=2 * cm,
        rightMargin=2 * cm,
        topMargin=2 * cm,
        bottomMargin=2 * cm,
        title=doc_meta["title"],
        author="沐川/岚风（虚构）",
        subject="RAG 评测语料（虚构内容）",
        creator="evals/corpus-small/tools/build_files.py",
    )

    story = []
    for block in blocks:
        kind = block[0]
        if kind == "heading":
            level = block[1]
            style = styles["h1"] if level == 1 else styles["h2"] if level == 2 else styles["h3"]
            story.append(pdf_paragraph(block[2], style))
        elif kind == "paragraph":
            story.append(pdf_paragraph(block[1], styles["body"]))
        elif kind == "quote":
            story.append(pdf_paragraph(block[1], styles["quote"]))
        elif kind == "list":
            for item in block[1]:
                story.append(pdf_paragraph("• " + item, styles["bullet"]))
        elif kind == "hr":
            story.append(Spacer(1, 6))
        elif kind == "table":
            header, rows = block[1], block[2]
            ncols = max([len(header)] + [len(r) for r in rows])
            cell_style = styles["cell"] if ncols <= 5 else styles["cell_small"]
            data = []
            for r in [header] + rows:
                r = r + [""] * (ncols - len(r))
                data.append([pdf_paragraph(c, cell_style) for c in r])
            available = A4[0] - 4 * cm
            col_width = available / ncols
            table = Table(data, colWidths=[col_width] * ncols, repeatRows=1)
            table.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F4E78")),
                        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#999999")),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("LEFTPADDING", (0, 0), (-1, -1), 4),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                        ("TOPPADDING", (0, 0), (-1, -1), 3),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F2F2F2")]),
                    ]
                )
            )
            story.append(Spacer(1, 4))
            story.append(table)
            story.append(Spacer(1, 6))

    doc.build(story)


# ---------------------------------------------------------------------------
# DOCX
# ---------------------------------------------------------------------------

def set_run_font(run, size=10.5):
    run.font.name = "SimSun"
    run.font.size = Pt(size)
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), "SimSun")


def shade_cell(cell, hex_color="1F4E78"):
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_color)
    tc_pr.append(shd)


def build_docx(doc_meta, blocks, out_path: Path):
    doc = Document()
    section = doc.sections[0]
    section.page_width = Cm(21)
    section.page_height = Cm(29.7)
    section.left_margin = section.right_margin = Cm(2.5)
    section.top_margin = section.bottom_margin = Cm(2.2)

    normal = doc.styles["Normal"]
    normal.font.name = "SimSun"
    normal.font.size = Pt(10.5)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), "SimSun")

    for level in (1, 2, 3):
        style = doc.styles[f"Heading {level}"]
        style.font.name = "SimHei"
        style.element.rPr.rFonts.set(qn("w:eastAsia"), "SimHei")

    for block in blocks:
        kind = block[0]
        if kind == "heading":
            para = doc.add_heading("", level=min(block[1], 3))
            run = para.add_run(block[2])
            set_run_font(run, {1: 16, 2: 13.5, 3: 12}.get(block[1], 12))
            run.bold = True
        elif kind == "paragraph":
            para = doc.add_paragraph()
            for text, bold in inline_segments(block[1]):
                run = para.add_run(text)
                set_run_font(run)
                run.bold = bold
        elif kind == "quote":
            para = doc.add_paragraph()
            para.paragraph_format.left_indent = Cm(0.6)
            run = para.add_run(plain_text(block[1]))
            set_run_font(run, 9.5)
            run.italic = True
        elif kind == "list":
            for item in block[1]:
                para = doc.add_paragraph(style="List Bullet")
                for text, bold in inline_segments(item):
                    run = para.add_run(text)
                    set_run_font(run)
                    run.bold = bold
        elif kind == "hr":
            doc.add_paragraph()
        elif kind == "table":
            header, rows = block[1], block[2]
            ncols = max([len(header)] + [len(r) for r in rows])
            table = doc.add_table(rows=1, cols=ncols)
            table.style = "Table Grid"
            hdr = table.rows[0].cells
            for idx, text in enumerate(header):
                hdr[idx].text = ""
                para = hdr[idx].paragraphs[0]
                run = para.add_run(plain_text(text))
                set_run_font(run, 9)
                run.bold = True
                run.font.color.rgb = None
                shade_cell(hdr[idx])
            for row in rows:
                cells = table.add_row().cells
                for idx in range(ncols):
                    text = row[idx] if idx < len(row) else ""
                    cells[idx].text = ""
                    para = cells[idx].paragraphs[0]
                    for seg, bold in inline_segments(text):
                        run = para.add_run(seg)
                        set_run_font(run, 9)
                        run.bold = bold
            doc.add_paragraph()


    props = doc.core_properties
    props.title = doc_meta["title"]
    props.subject = "RAG 评测语料（虚构内容）"
    props.author = "沐川/岚风（虚构）"
    props.last_modified_by = "evals/corpus-small"
    props.created = FIXED_DATETIME
    props.modified = FIXED_DATETIME
    props.revision = 1
    props.category = "eval-corpus"

    doc.save(str(out_path))
    normalize_zip(out_path)


# ---------------------------------------------------------------------------
# XLSX
# ---------------------------------------------------------------------------

def build_xlsx(doc_meta, payload, out_path: Path):
    wb = Workbook()
    wb.remove(wb.active)

    header_fill = PatternFill("solid", fgColor="1F4E78")
    header_font = Font(name="Arial", color="FFFFFF", bold=True, size=10)
    body_font = Font(name="Arial", size=10)
    thin = Side(style="thin", color="999999")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    for sheet in payload["sheets"]:
        ws = wb.create_sheet(title=sheet["name"][:31])
        headers = sheet["headers"]
        rows = sheet["rows"]
        ncols = len(headers)

        # 标题与副标题单独放在表头上方，便于解析后仍能检索到文档主题。
        ws.cell(row=1, column=1, value=f"{payload['title']} - {sheet['name']}")
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=ncols)
        ws.cell(row=1, column=1).font = Font(name="Arial", bold=True, size=14)
        ws.cell(row=1, column=1).alignment = Alignment(
            horizontal="left", vertical="center"
        )
        ws.cell(
            row=2,
            column=1,
            value=f"{payload.get('subtitle', '')} · {payload.get('version', '')} · {payload.get('publisher', '')}",
        )
        ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=ncols)
        ws.cell(row=2, column=1).font = Font(name="Arial", size=9, color="666666")

        header_row = 4
        for col, name in enumerate(headers, start=1):
            cell = ws.cell(row=header_row, column=col, value=name)
            cell.font = header_font
            cell.fill = header_fill
            cell.border = border
            cell.alignment = Alignment(
                horizontal="center", vertical="center", wrap_text=True
            )

        for r_idx, row in enumerate(rows, start=header_row + 1):
            for c_idx in range(ncols):
                value = row[c_idx] if c_idx < len(row) else ""
                cell = ws.cell(row=r_idx, column=c_idx + 1, value=value)
                cell.font = body_font
                cell.border = border
                cell.alignment = Alignment(vertical="top", wrap_text=True)

        # 列宽按内容估算：中文按 2 个字符宽，限制在 10–52。
        for c_idx in range(ncols):
            values = [headers[c_idx]] + [
                str(row[c_idx]) if c_idx < len(row) else "" for row in rows
            ]
            width = 0
            for v in values:
                w = sum(2 if ord(ch) > 127 else 1 for ch in str(v))
                width = max(width, w)
            ws.column_dimensions[get_column_letter(c_idx + 1)].width = min(
                52, max(10, width + 2)
            )

        ws.freeze_panes = f"A{header_row + 1}"
        ws.row_dimensions[1].height = 24

    props = wb.properties
    props.title = doc_meta["title"]
    props.subject = "RAG 评测语料（虚构内容）"
    props.creator = "沐川/岚风（虚构）"
    props.lastModifiedBy = "evals/corpus-small"
    props.created = FIXED_DATETIME
    props.modified = FIXED_DATETIME
    props.category = "eval-corpus"

    wb.save(str(out_path))
    normalize_zip(out_path)


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def build_one(doc_meta):
    source = BASE_DIR / doc_meta["source"]
    output = BASE_DIR / doc_meta["output"]
    output.parent.mkdir(parents=True, exist_ok=True)
    fmt = doc_meta["format"]

    if not source.exists():
        raise FileNotFoundError(f"源文件不存在: {source}")

    if fmt == "md":
        shutil.copyfile(source, output)
    elif fmt == "pdf":
        text = source.read_text(encoding="utf-8")
        build_pdf(doc_meta, parse_markdown(text), output)
    elif fmt == "docx":
        text = source.read_text(encoding="utf-8")
        build_docx(doc_meta, parse_markdown(text), output)
    elif fmt == "xlsx":
        payload = json.loads(source.read_text(encoding="utf-8"))
        build_xlsx(doc_meta, payload, output)
    else:
        raise ValueError(f"不支持的格式: {fmt}")

    return output


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", default="", help="只生成指定 id，逗号分隔")
    parser.add_argument("--no-sha", action="store_true", help="不写 sha256 清单")
    args = parser.parse_args()

    rl_config.invariant = 1
    register_pdf_font()
    print(f"[font] {FONT_PATH_USED}")

    manifest = load_manifest()
    only = {x.strip() for x in args.only.split(",") if x.strip()}
    docs = [d for d in manifest["docs"] if not only or d["id"] in only]
    if only:
        missing = only - {d["id"] for d in docs}
        if missing:
            raise SystemExit(f"manifest 中找不到: {sorted(missing)}")

    results = {}
    for doc_meta in docs:
        out = build_one(doc_meta)
        digest = sha256_of(out)
        results[str(out.relative_to(BASE_DIR))] = digest
        print(f"[ok] {doc_meta['id']} -> {out.relative_to(BASE_DIR)} ({out.stat().st_size} bytes, sha256={digest[:12]})")

    if not args.no_sha:
        sha_path = BASE_DIR / "files" / "sha256.json"
        sha_path.parent.mkdir(parents=True, exist_ok=True)
        existing = {}
        if sha_path.exists():
            existing = json.loads(sha_path.read_text(encoding="utf-8"))
            existing.pop("files", None)
        existing.update(
            {
                "policy": "固定字体与 zip 时间戳；本文件用于复现校验，不参与语料指纹。",
                "fixed_datetime": FIXED_DATETIME.isoformat(),
                "font": FONT_PATH_USED,
                "python": platform.python_version(),
                "files": dict(sorted(results.items())),
            }
        )
        sha_path.write_text(
            json.dumps(existing, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"[sha] -> {sha_path.relative_to(BASE_DIR)}")


if __name__ == "__main__":
    main()