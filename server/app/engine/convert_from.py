"""Convert PDF documents to Office formats, images and text."""
from __future__ import annotations

import csv
import io
import re
from typing import Literal

import pymupdf as fitz
from pydantic import Field

from .common import Context, Input, Output, UserError, open_pdf, parse_pages
from .registry import Options, op


def _has_text(doc: fitz.Document, pages: list[int]) -> bool:
    return any(doc[p].get_text("text").strip() for p in pages[:20])


# ---------------------------------------------------------------------------
# PDF -> Word
# ---------------------------------------------------------------------------

class ToWordOptions(Options):
    pages: str = "all"


@op("pdf_to_word", options=ToWordOptions, pdf_to_pdf=False)
def pdf_to_word(ctx: Context, inp: Input, o: ToWordOptions) -> list[Output]:
    from pdf2docx import Converter

    doc = open_pdf(inp)
    pages = sorted(set(parse_pages(o.pages, doc.page_count)))
    scanned = not _has_text(doc, pages)
    src = inp.path
    if (doc.metadata or {}).get("encryption") or doc.needs_pass:
        src = ctx.temp("decrypted.pdf")
        doc.save(str(src), encryption=fitz.PDF_ENCRYPT_NONE)
    doc.close()
    path, name = ctx.out_path(f"{inp.stem}.docx")
    ctx.progress(0.05, "Analysing layout")
    cv = Converter(str(src))
    try:
        cv.convert(str(path), pages=pages, multi_processing=False)
    except Exception as exc:
        raise UserError("This PDF's layout could not be converted to Word.") from exc
    finally:
        cv.close()
    meta = {}
    if scanned:
        meta["warning"] = "This PDF looks scanned (no text layer). Run OCR first to get editable text."
    return [Output(path, name, meta)]


# ---------------------------------------------------------------------------
# PDF -> Excel / CSV
# ---------------------------------------------------------------------------

_NUMBER = re.compile(r"^[-+(]?\$?€?£?\s?\d{1,3}(?:[,\s]\d{3})*(?:\.\d+)?\)?%?$|^[-+]?\d+(?:\.\d+)?%?$")


def _cell_value(text: str | None, numbers: bool):
    if text is None:
        return ""
    t = re.sub(r"\s*\n\s*", " ", str(text)).strip()
    if numbers and t and _NUMBER.match(t):
        neg = t.startswith("(") and t.endswith(")") or t.startswith("-")
        pct = t.endswith("%")
        core = re.sub(r"[^\d.]", "", t)
        try:
            v = float(core)
            if v.is_integer() and "." not in core:
                v = int(v)
            v = -v if neg else v
            return v / 100 if pct else v
        except ValueError:
            return t
    return t


def extract_tables(doc: fitz.Document, pages: list[int], ctx: Context, text_fallback: bool = True
                   ) -> list[tuple[int, list[list]]]:
    """Return [(page_index, rows)] for every table found. Falls back to text alignment when no ruled tables exist."""
    result = []
    for k, p in enumerate(pages):
        ctx.progress(k / max(len(pages), 1) * 0.8, f"Detecting tables on page {p + 1}")
        page = doc[p]
        found = []
        try:
            found = page.find_tables().tables
        except Exception:
            found = []
        if not found and text_fallback and page.get_text("text").strip():
            try:
                found = page.find_tables(vertical_strategy="text", horizontal_strategy="text").tables
            except Exception:
                found = []
        for t in found:
            rows = t.extract()
            if t.header and t.header.names and not t.header.external:
                pass  # header row is already part of extract()
            elif t.header and t.header.external and t.header.names:
                rows = [t.header.names] + rows
            rows = [r for r in rows if any(c not in (None, "") for c in r)]
            if rows:
                result.append((p, rows))
    return result


class ToExcelOptions(Options):
    pages: str = "all"
    layout: Literal["sheet_per_table", "sheet_per_page", "single_sheet"] = "sheet_per_table"
    detect_numbers: bool = True


@op("pdf_to_excel", options=ToExcelOptions, pdf_to_pdf=False)
def pdf_to_excel(ctx: Context, inp: Input, o: ToExcelOptions) -> list[Output]:
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    doc = open_pdf(inp)
    pages = sorted(set(parse_pages(o.pages, doc.page_count)))
    tables = extract_tables(doc, pages, ctx)
    if not tables:
        if not _has_text(doc, pages):
            raise UserError("No text was found: this PDF looks scanned. Run OCR first, then convert.")
        raise UserError("No tables were found in the selected pages.")
    wb = Workbook()
    wb.remove(wb.active)
    sheets: dict[str, object] = {}

    def sheet(title: str):
        if title not in sheets:
            sheets[title] = wb.create_sheet(title[:31])
        return sheets[title]

    counters: dict[int, int] = {}
    for pno, rows in tables:
        counters[pno] = counters.get(pno, 0) + 1
        if o.layout == "sheet_per_table":
            ws = sheet(f"Page {pno + 1} - Table {counters[pno]}")
        elif o.layout == "sheet_per_page":
            ws = sheet(f"Page {pno + 1}")
        else:
            ws = sheet("Tables")
        start = ws.max_row + 2 if ws.max_row > 1 else 1
        for r, row in enumerate(rows):
            for c, val in enumerate(row):
                cell = ws.cell(row=start + r, column=c + 1, value=_cell_value(val, o.detect_numbers))
                if r == 0:
                    cell.font = Font(bold=True)
    for ws in wb.worksheets:
        for col in ws.columns:
            width = max((len(str(c.value)) for c in col if c.value is not None), default=8)
            ws.column_dimensions[get_column_letter(col[0].column)].width = min(60, max(8, width + 2))
    path, name = ctx.out_path(f"{inp.stem}.xlsx")
    wb.save(str(path))
    return [Output(path, name, {"tables": len(tables)})]


class ToCsvOptions(Options):
    pages: str = "all"
    single_file: bool = True
    delimiter: Literal[",", ";", "\t"] = ","


@op("pdf_to_csv", options=ToCsvOptions, pdf_to_pdf=False)
def pdf_to_csv(ctx: Context, inp: Input, o: ToCsvOptions) -> list[Output]:
    doc = open_pdf(inp)
    pages = sorted(set(parse_pages(o.pages, doc.page_count)))
    tables = extract_tables(doc, pages, ctx)
    if not tables:
        if not _has_text(doc, pages):
            raise UserError("No text was found: this PDF looks scanned. Run OCR first, then convert.")
        raise UserError("No tables were found in the selected pages.")

    def to_csv(rows_list: list[list[list]]) -> bytes:
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=o.delimiter)
        for n, rows in enumerate(rows_list):
            if n:
                w.writerow([])
            for row in rows:
                w.writerow([_cell_value(c, False) for c in row])
        return ("﻿" + buf.getvalue()).encode("utf-8")  # BOM so Excel detects UTF-8

    if o.single_file:
        return [ctx.write_bytes(to_csv([r for _, r in tables]), f"{inp.stem}.csv")]
    outs, counters = [], {}
    for pno, rows in tables:
        counters[pno] = counters.get(pno, 0) + 1
        outs.append(ctx.write_bytes(to_csv([rows]), f"{inp.stem}_p{pno + 1}_t{counters[pno]}.csv"))
    return outs


# ---------------------------------------------------------------------------
# PDF -> PowerPoint (background image + editable text boxes)
# ---------------------------------------------------------------------------

class ToPptOptions(Options):
    pages: str = "all"
    editable_text: bool = True
    dpi: int = Field(150, ge=72, le=300)


def _clean_font_name(name: str) -> str:
    name = name.split("+", 1)[-1]
    low = name.lower()
    if "times" in low:
        return "Times New Roman"
    if "courier" in low:
        return "Courier New"
    if "helvetica" in low or "arial" in low:
        return "Arial"
    return re.sub(r"[-,](Bold|Italic|Oblique|Regular|BoldItalic|MT|PS)+$", "", name, flags=re.I) or "Arial"


@op("pdf_to_ppt", options=ToPptOptions, pdf_to_pdf=False)
def pdf_to_ppt(ctx: Context, inp: Input, o: ToPptOptions) -> list[Output]:
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.util import Emu, Pt

    doc = open_pdf(inp)
    pages = parse_pages(o.pages, doc.page_count)
    first = doc[pages[0]].rect
    prs = Presentation()
    prs.slide_width, prs.slide_height = Emu(int(first.width * 12700)), Emu(int(first.height * 12700))
    blank = prs.slide_layouts[6]
    work = fitz.open()
    work.insert_pdf(doc)
    for k, p in enumerate(pages):
        ctx.progress(k / len(pages), f"Converting page {p + 1}")
        page = work[p]
        vis = page.rect
        sx, sy = prs.slide_width / (vis.width * 12700), prs.slide_height / (vis.height * 12700)
        lines = []
        if o.editable_text:
            rot = page.rotation_matrix
            for block in page.get_text("dict")["blocks"]:
                for line in block.get("lines", []):
                    d = fitz.Point(line["dir"]) * fitz.Matrix(rot.a, rot.b, rot.c, rot.d, 0, 0)
                    if abs(d.y) > 0.05 or d.x < 0:
                        continue  # vertical / rotated text stays in the background image
                    spans = [s for s in line["spans"] if s["text"].strip()]
                    if not spans:
                        continue
                    lines.append((fitz.Rect(line["bbox"]), line["spans"]))
            for r, _ in lines:
                page.add_redact_annot(r)
            if lines:
                page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE,
                                      text=fitz.PDF_REDACT_TEXT_REMOVE)
        pix = page.get_pixmap(dpi=o.dpi, annots=True)
        slide = prs.slides.add_slide(blank)
        slide.shapes.add_picture(io.BytesIO(pix.tobytes("png")), 0, 0, prs.slide_width, prs.slide_height)
        for rect, spans in lines:
            vr = rect * page.rotation_matrix
            left, top = Emu(int(vr.x0 * 12700 * sx)), Emu(int(vr.y0 * 12700 * sy))
            width, height = Emu(int(max(vr.width, 4) * 12700 * sx * 1.08)), Emu(int(max(vr.height, 4) * 12700 * sy))
            tb = slide.shapes.add_textbox(left, top, width, height)
            tf = tb.text_frame
            tf.word_wrap = False
            tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
            para = tf.paragraphs[0]
            for s in spans:
                run = para.add_run()
                run.text = s["text"]
                f = run.font
                f.size = Pt(max(1, s["size"] * min(sx, sy)))
                f.name = _clean_font_name(s["font"])
                f.bold = bool(s["flags"] & 16) or "bold" in s["font"].lower()
                f.italic = bool(s["flags"] & 2) or "italic" in s["font"].lower()
                c = s["color"]
                f.color.rgb = RGBColor((c >> 16) & 255, (c >> 8) & 255, c & 255)
    path, name = ctx.out_path(f"{inp.stem}.pptx")
    prs.save(str(path))
    return [Output(path, name, {"slides": len(pages)})]


# ---------------------------------------------------------------------------
# PDF -> images
# ---------------------------------------------------------------------------

class ToImageOptions(Options):
    format: Literal["jpg", "png", "tiff"] = "jpg"
    dpi: int = Field(150, ge=36, le=600)
    pages: str = "all"
    color: Literal["color", "gray", "bw"] = "color"
    quality: int = Field(90, ge=10, le=100)
    tiff_multipage: bool = True
    transparent: bool = False  # png only


@op("pdf_to_image", options=ToImageOptions, pdf_to_pdf=False)
def pdf_to_image(ctx: Context, inp: Input, o: ToImageOptions) -> list[Output]:
    from PIL import Image

    doc = open_pdf(inp)
    pages = parse_pages(o.pages, doc.page_count)
    est = sum(doc[p].rect.width * doc[p].rect.height for p in pages[:1]) * (o.dpi / 72) ** 2
    if est > 120_000_000:
        raise UserError("The page is too large for this resolution. Choose a lower DPI.")
    outs, frames = [], []
    cs = fitz.csGRAY if o.color in ("gray", "bw") else fitz.csRGB
    for k, p in enumerate(pages):
        ctx.progress(k / len(pages), f"Rendering page {p + 1}")
        alpha = o.transparent and o.format == "png" and o.color == "color"
        pix = doc[p].get_pixmap(dpi=o.dpi, colorspace=cs, alpha=alpha, annots=True)
        if o.format == "png" and o.color != "bw":
            outs.append(ctx.write_bytes(pix.tobytes("png"), f"{inp.stem}_page_{p + 1}.png"))
            continue
        mode = "RGBA" if pix.alpha else ("L" if pix.n == 1 else "RGB")
        img = Image.frombytes(mode, (pix.width, pix.height), pix.samples)
        if o.color == "bw":
            img = img.point(lambda v: 255 if v > 160 else 0).convert("1")
        dpi = (o.dpi, o.dpi)
        if o.format == "tiff" and o.tiff_multipage:
            frames.append(img)
            continue
        buf = io.BytesIO()
        if o.format == "jpg":
            img.convert("L" if o.color != "color" else "RGB").save(buf, "JPEG", quality=o.quality, dpi=dpi,
                                                                     optimize=True)
            ext = "jpg"
        elif o.format == "png":
            img.save(buf, "PNG", dpi=dpi, optimize=True)
            ext = "png"
        else:
            img.save(buf, "TIFF", dpi=dpi, compression="group4" if o.color == "bw" else "tiff_lzw")
            ext = "tiff"
        outs.append(ctx.write_bytes(buf.getvalue(), f"{inp.stem}_page_{p + 1}.{ext}"))
    if frames:
        buf = io.BytesIO()
        frames[0].save(buf, "TIFF", save_all=True, append_images=frames[1:], dpi=(o.dpi, o.dpi),
                       compression="group4" if o.color == "bw" else "tiff_lzw")
        outs.append(ctx.write_bytes(buf.getvalue(), f"{inp.stem}.tiff"))
    return outs


# ---------------------------------------------------------------------------
# PDF -> text
# ---------------------------------------------------------------------------

class ToTextOptions(Options):
    pages: str = "all"
    format: Literal["text", "layout", "markdown"] = "text"
    page_breaks: bool = True


def _layout_text(page: fitz.Page) -> str:
    """Approximate the visual layout with spaces, using a fixed character grid."""
    words = page.get_text("words", sort=True)
    if not words:
        return ""
    sizes = sorted((w[3] - w[1]) for w in words)
    line_h = max(4.0, sizes[len(sizes) // 2])
    char_w = line_h * 0.5
    rows: list[list] = []
    for w in sorted(words, key=lambda w: (round(w[3] / (line_h * 0.6)), w[0])):
        if rows and abs(rows[-1][0][3] - w[3]) < line_h * 0.5:
            rows[-1].append(w)
        else:
            rows.append([w])
    out, prev_y = [], None
    for row in rows:
        row.sort(key=lambda w: w[0])
        y = row[0][3]
        if prev_y is not None:
            gap = int((y - prev_y) / (line_h * 1.25)) - 1
            out.extend([""] * max(0, min(gap, 3)))
        prev_y = y
        line = ""
        for w in row:
            col = int(w[0] / char_w)
            line += " " * max(1 if line else 0, col - len(line)) + w[4]
        out.append(line.rstrip())
    return "\n".join(out)


@op("pdf_to_text", options=ToTextOptions, pdf_to_pdf=False)
def pdf_to_text(ctx: Context, inp: Input, o: ToTextOptions) -> list[Output]:
    doc = open_pdf(inp)
    pages = parse_pages(o.pages, doc.page_count)
    if o.format == "markdown":
        ctx.progress(0.1, "Analysing document structure")
        try:
            import pymupdf4llm
            md = pymupdf4llm.to_markdown(doc, pages=pages, show_progress=False)
        except Exception as exc:
            raise UserError("Markdown conversion failed for this document.") from exc
        return [ctx.write_bytes(md.encode("utf-8"), f"{inp.stem}.md")]
    parts = []
    for k, p in enumerate(pages):
        ctx.progress(k / len(pages), f"Reading page {p + 1}")
        text = _layout_text(doc[p]) if o.format == "layout" else doc[p].get_text("text", sort=True)
        parts.append(text.rstrip())
    sep = "\n\n\f" if o.page_breaks else "\n\n"
    text = sep.join(parts)
    meta = {}
    if not text.strip():
        meta["warning"] = "No text was found. If this is a scanned document, use OCR to extract its text."
    return [_text_output(ctx, text, f"{inp.stem}.txt", meta)]


def _text_output(ctx: Context, text: str, name: str, meta: dict) -> Output:
    out = ctx.write_bytes(text.encode("utf-8"), name)
    out.meta.update(meta)
    return out
