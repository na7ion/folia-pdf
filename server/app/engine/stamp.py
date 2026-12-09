"""Text and image stamping: headers/footers, page numbers, Bates numbering, watermarks."""
from __future__ import annotations

import datetime as dt
import io
import math
from typing import Literal

import pymupdf as fitz
from pydantic import Field

from .common import MM, Context, Input, Output, UserError, draw_text_line, open_pdf, parse_color, parse_pages, \
    pick_font
from .registry import Options, op

POSITIONS = ("top-left", "top-center", "top-right", "bottom-left", "bottom-center", "bottom-right")


def roman(n: int) -> str:
    vals = [(1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"), (50, "l"), (40, "xl"),
            (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")]
    out = ""
    for v, s in vals:
        while n >= v:
            out += s
            n -= v
    return out or "0"


def alpha(n: int) -> str:
    s = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        s = chr(97 + r) + s
    return s


def format_number(n: int, style: str) -> str:
    if style == "roman":
        return roman(n)
    if style == "ROMAN":
        return roman(n).upper()
    if style == "alpha":
        return alpha(n)
    if style == "ALPHA":
        return alpha(n).upper()
    return str(n)


class TextStyle(Options):
    font: Literal["helvetica", "times", "courier"] = "helvetica"
    size: float = Field(10, ge=4, le=200)
    color: str = "#000000"
    bold: bool = False
    italic: bool = False
    margin_mm: float = Field(10, ge=0, le=200)


def place_text(page: fitz.Page, text: str, position: str, st: TextStyle, opacity: float = 1.0) -> None:
    """Write a single line of text at one of the six edge positions of the visual page."""
    if not text:
        return
    font = pick_font(st.font, st.bold, st.italic, text)
    size = st.size
    tw = font.text_length(text, size)
    vis = page.rect
    m = st.margin_mm * MM
    vert, horiz = position.split("-")
    x = {"left": m, "center": (vis.width - tw) / 2, "right": vis.width - m - tw}[horiz]
    y = m + size * font.ascender if vert == "top" else vis.height - m + size * font.descender
    y = max(size * 0.9, min(vis.height - 1, y))
    draw_text_line(page, text, x=x, y=y, font=font, size=size, color=parse_color(st.color), opacity=opacity)


def expand(template: str, *, n: int, total: int, filename: str, style: str = "arabic", bates: str = "") -> str:
    now = dt.datetime.now()
    return (template.replace("{n}", format_number(n, style)).replace("{total}", format_number(total, style))
            .replace("{filename}", filename).replace("{date}", now.strftime("%Y-%m-%d"))
            .replace("{time}", now.strftime("%H:%M")).replace("{bates}", bates))


# ---------------------------------------------------------------------------
# Header & footer
# ---------------------------------------------------------------------------

class HeaderFooterOptions(TextStyle):
    texts: dict[Literal["top-left", "top-center", "top-right", "bottom-left", "bottom-center", "bottom-right"],
                str] = {}
    pages: str = "all"
    start: int = Field(1, ge=0)
    style: Literal["arabic", "roman", "ROMAN", "alpha", "ALPHA"] = "arabic"
    skip_first: bool = False


@op("header_footer", options=HeaderFooterOptions)
def header_footer(ctx: Context, inp: Input, o: HeaderFooterOptions) -> list[Output]:
    if not any(v.strip() for v in o.texts.values()):
        raise UserError("Enter text for at least one header or footer position.")
    doc = open_pdf(inp)
    pages = sorted(set(parse_pages(o.pages, doc.page_count)))
    if o.skip_first and pages and pages[0] == 0:
        pages = pages[1:]
    total = len(pages) + o.start - 1
    for k, i in enumerate(pages):
        ctx.progress(k / max(len(pages), 1), "Stamping pages")
        page = doc[i]
        for pos, tmpl in o.texts.items():
            place_text(page, expand(tmpl, n=o.start + k, total=total, filename=inp.name, style=o.style), pos, o)
    return [ctx.save_pdf(doc, f"{inp.stem}_stamped.pdf")]


# ---------------------------------------------------------------------------
# Page numbers
# ---------------------------------------------------------------------------

class PageNumberOptions(TextStyle):
    position: Literal["top-left", "top-center", "top-right", "bottom-left", "bottom-center", "bottom-right"] = \
        "bottom-center"
    template: str = "{n}"
    start: int = Field(1, ge=0)
    style: Literal["arabic", "roman", "ROMAN", "alpha", "ALPHA"] = "arabic"
    pages: str = "all"  # which pages get a number
    count_from: Literal["first_selected", "first_page"] = "first_selected"
    mirror: bool = False  # swap left/right on even pages (book layout)


@op("page_numbers", options=PageNumberOptions)
def page_numbers(ctx: Context, inp: Input, o: PageNumberOptions) -> list[Output]:
    doc = open_pdf(inp)
    pages = sorted(set(parse_pages(o.pages, doc.page_count)))
    total = (len(pages) if o.count_from == "first_selected" else doc.page_count) + o.start - 1
    for k, i in enumerate(pages):
        ctx.progress(k / len(pages), "Numbering pages")
        n = (o.start + k) if o.count_from == "first_selected" else (o.start + i)
        pos = o.position
        if o.mirror and (i % 2 == 1):
            pos = pos.replace("left", "@").replace("right", "left").replace("@", "right")
        place_text(doc[i], expand(o.template, n=n, total=total, filename=inp.name, style=o.style), pos, o)
    return [ctx.save_pdf(doc, f"{inp.stem}_numbered.pdf")]


# ---------------------------------------------------------------------------
# Bates numbering (numbering continues across all files of the job)
# ---------------------------------------------------------------------------

class BatesOptions(TextStyle):
    prefix: str = ""
    suffix: str = ""
    start: int = Field(1, ge=0)
    digits: int = Field(6, ge=1, le=15)
    position: Literal["top-left", "top-center", "top-right", "bottom-left", "bottom-center", "bottom-right"] = \
        "bottom-right"
    template: str = "{bates}"
    rename_files: bool = False  # name each output by its Bates range


@op("bates", options=BatesOptions, per_file=False)
def bates(ctx: Context, inputs: list[Input], o: BatesOptions) -> list[Output]:
    counter = o.start
    outs = []
    for k, inp in enumerate(inputs):
        doc = open_pdf(inp)
        first = counter
        for i in range(doc.page_count):
            ctx.progress((k + i / doc.page_count) / len(inputs), f"Numbering {inp.name}")
            label = f"{o.prefix}{counter:0{o.digits}d}{o.suffix}"
            place_text(doc[i], expand(o.template, n=i + 1, total=doc.page_count, filename=inp.name, bates=label),
                       o.position, o)
            counter += 1
        last = counter - 1
        name = (f"{o.prefix}{first:0{o.digits}d}-{o.prefix}{last:0{o.digits}d}.pdf" if o.rename_files
                else f"{inp.stem}_bates.pdf")
        out = ctx.save_pdf(doc, name)
        out.meta["bates_range"] = [f"{o.prefix}{first:0{o.digits}d}{o.suffix}",
                                   f"{o.prefix}{last:0{o.digits}d}{o.suffix}"]
        outs.append(out)
    return outs


# ---------------------------------------------------------------------------
# Watermark (text or image)
# ---------------------------------------------------------------------------

class FileRef(Options):
    path: str
    name: str
    kind: str


class WatermarkOptions(Options):
    mode: Literal["text", "image"] = "text"
    text: str = "CONFIDENTIAL"
    font: Literal["helvetica", "times", "courier"] = "helvetica"
    bold: bool = True
    italic: bool = False
    size: float = Field(60, ge=4, le=400)
    color: str = "#d32f2f"
    image_file: FileRef | None = None
    image_scale: float = Field(0.5, gt=0, le=2)  # fraction of the page width
    opacity: float = Field(0.3, ge=0.02, le=1)
    angle: float = Field(45, ge=-360, le=360)
    position: Literal["center", "top-left", "top-center", "top-right", "middle-left", "middle-right",
                      "bottom-left", "bottom-center", "bottom-right", "tile"] = "center"
    layer: Literal["over", "under"] = "over"
    pages: str = "all"


def _stamp_doc_text(o: WatermarkOptions) -> fitz.Document:
    font = pick_font(o.font, o.bold, o.italic, o.text)
    w = font.text_length(o.text, o.size) + o.size * 0.2
    h = o.size * (font.ascender - font.descender) + o.size * 0.1
    d = fitz.open()
    p = d.new_page(width=w, height=h)
    draw_text_line(p, o.text, x=o.size * 0.1, y=o.size * 0.05 + o.size * font.ascender, font=font, size=o.size,
                   color=parse_color(o.color), opacity=o.opacity)
    return d


def _stamp_doc_image(o: WatermarkOptions) -> fitz.Document:
    if not o.image_file:
        raise UserError("Choose an image for the watermark.")
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = 100_000_000
    try:
        with Image.open(o.image_file.path) as im:
            im = im.convert("RGBA")
            if o.opacity < 1:
                a = im.getchannel("A").point(lambda v: int(v * o.opacity))
                im.putalpha(a)
            buf = io.BytesIO()
            im.save(buf, format="PNG")
            size = im.size
    except Exception as exc:
        raise UserError("The watermark image could not be read.") from exc
    d = fitz.open()
    p = d.new_page(width=size[0], height=size[1])
    p.insert_image(p.rect, stream=buf.getvalue())
    return d


def _rotated_box(w: float, h: float, angle: float) -> tuple[float, float]:
    a = math.radians(angle)
    return abs(w * math.cos(a)) + abs(h * math.sin(a)), abs(w * math.sin(a)) + abs(h * math.cos(a))


@op("watermark", options=WatermarkOptions)
def watermark(ctx: Context, inp: Input, o: WatermarkOptions) -> list[Output]:
    if o.mode == "text" and not o.text.strip():
        raise UserError("Enter the watermark text.")
    stamp = _stamp_doc_text(o) if o.mode == "text" else _stamp_doc_image(o)
    sw, sh = stamp[0].rect.width, stamp[0].rect.height
    doc = open_pdf(inp)
    pages = sorted(set(parse_pages(o.pages, doc.page_count)))
    for k, i in enumerate(pages):
        ctx.progress(k / len(pages), "Watermarking pages")
        page = doc[i]
        vis = page.rect
        w, h = sw, sh
        if o.mode == "image":
            scale = vis.width * o.image_scale / sw
            w, h = sw * scale, sh * scale
        bw, bh = _rotated_box(w, h, o.angle)
        if o.position == "tile":
            step_x, step_y = bw * 1.4 + 20, bh * 1.6 + 20
            centers = [(x, y) for y in _arange(step_y / 2, vis.height + step_y / 2, step_y)
                       for x in _arange(step_x / 2, vis.width + step_x / 2, step_x)]
        else:
            m = 20
            vert, _, horiz = o.position.partition("-") if o.position != "center" else ("middle", "", "center")
            cx = {"left": m + bw / 2, "center": vis.width / 2, "right": vis.width - m - bw / 2}[horiz]
            cy = {"top": m + bh / 2, "middle": vis.height / 2, "bottom": vis.height - m - bh / 2}[vert]
            centers = [(cx, cy)]
        for cx, cy in centers:
            vrect = fitz.Rect(cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2)
            rect = vrect * page.derotation_matrix
            page.show_pdf_page(rect, stamp, 0, keep_proportion=True, overlay=(o.layer == "over"),
                               rotate=(o.angle + page.rotation) % 360)
    return [ctx.save_pdf(doc, f"{inp.stem}_watermarked.pdf")]


def _arange(start: float, stop: float, step: float):
    v = start
    while v < stop:
        yield v
        v += step
