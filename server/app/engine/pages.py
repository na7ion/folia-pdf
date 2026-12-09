"""Page geometry and document-level tools."""
from __future__ import annotations

import re
from typing import Literal

import pymupdf as fitz
from pydantic import Field

from .common import MM, Context, Input, Output, UserError, open_pdf, paper_size, parse_pages, rebuild, save_pdf
from .registry import Options, op


# ---------------------------------------------------------------------------
# Crop
# ---------------------------------------------------------------------------

class CropOptions(Options):
    mode: Literal["box", "margins", "auto"] = "box"
    # box: [x0, y0, x1, y1] as fractions (0..1) of the visual page, so it applies to any page size
    box: list[float] | None = None
    margins_mm: list[float] = [0, 0, 0, 0]  # top, right, bottom, left
    padding_mm: float = 2.0  # auto: space kept around the content
    pages: str = "all"


def _content_bbox(page: fitz.Page) -> fitz.Rect | None:
    """Bounding box of everything visible on a page (text, drawings, images) in unrotated coordinates."""
    bbox = fitz.Rect()
    for b in page.get_text("blocks"):
        bbox |= fitz.Rect(b[:4])
    for d in page.get_drawings():
        r = d["rect"]
        fill = d.get("fill")
        if fill and all(c > 0.97 for c in fill) and not d.get("color"):
            continue  # white backgrounds do not count as content
        bbox |= r
    for info in page.get_image_info():
        bbox |= fitz.Rect(info["bbox"])
    bbox &= fitz.Rect(0, 0, page.cropbox.width, page.cropbox.height)
    return None if bbox.is_empty else bbox


def _set_crop_unrotated(page: fitz.Page, rect: fitz.Rect) -> None:
    """rect is in unrotated page space (relative to the current cropbox). Convert to mediabox space and apply."""
    cb = page.cropbox
    target = fitz.Rect(rect.x0 + cb.x0, rect.y0 + cb.y0, rect.x1 + cb.x0, rect.y1 + cb.y0)
    target &= page.mediabox
    if target.is_empty or target.width < 3 or target.height < 3:
        raise UserError("The crop area is too small.")
    page.set_cropbox(target)


@op("crop", options=CropOptions)
def crop(ctx: Context, inp: Input, o: CropOptions) -> list[Output]:
    doc = open_pdf(inp)
    pages = sorted(set(parse_pages(o.pages, doc.page_count)))
    for k, i in enumerate(pages):
        ctx.progress(k / len(pages), "Cropping pages")
        page = doc[i]
        vis = page.rect
        if o.mode == "box":
            if not o.box or len(o.box) != 4:
                raise UserError("Draw the crop area on the page first.")
            x0, y0, x1, y1 = o.box
            r = fitz.Rect(min(x0, x1) * vis.width, min(y0, y1) * vis.height,
                          max(x0, x1) * vis.width, max(y0, y1) * vis.height)
            _set_crop_unrotated(page, r * page.derotation_matrix)
        elif o.mode == "margins":
            t, rgt, b, lft = (m * MM for m in o.margins_mm)
            r = fitz.Rect(lft, t, vis.width - rgt, vis.height - b)
            if r.is_empty or r.width < 3 or r.height < 3:
                raise UserError("The margins are larger than the page.")
            _set_crop_unrotated(page, r * page.derotation_matrix)
        else:
            bbox = _content_bbox(page)
            if bbox is None:
                continue  # blank page: leave it alone
            pad = o.padding_mm * MM
            unrot = fitz.Rect(0, 0, page.cropbox.width, page.cropbox.height)
            _set_crop_unrotated(page, (bbox + (-pad, -pad, pad, pad)) & unrot)
    return [ctx.save_pdf(doc, f"{inp.stem}_cropped.pdf")]


# ---------------------------------------------------------------------------
# Resize / margins / flip  (all re-place each page onto a new canvas)
# ---------------------------------------------------------------------------

class ResizeOptions(Options):
    size: str = "a4"  # paper name or "custom"
    width_mm: float = 210
    height_mm: float = 297
    orientation: Literal["auto", "portrait", "landscape"] = "auto"
    mode: Literal["fit", "stretch", "canvas"] = "fit"  # canvas: change page size without scaling content
    pages: str = "all"


@op("resize", options=ResizeOptions)
def resize(ctx: Context, inp: Input, o: ResizeOptions) -> list[Output]:
    doc = open_pdf(inp)
    selected = set(parse_pages(o.pages, doc.page_count))
    base_w, base_h = paper_size(o.size, "portrait", (o.width_mm, o.height_mm))
    def draw(out: fitz.Document, i: int) -> None:
        ctx.progress(i / doc.page_count, "Resizing pages")
        vis = doc[i].rect
        if o.orientation == "auto":
            w, h = (min(base_w, base_h), max(base_w, base_h)) if vis.width <= vis.height else                 (max(base_w, base_h), min(base_w, base_h))
        elif o.orientation == "landscape":
            w, h = max(base_w, base_h), min(base_w, base_h)
        else:
            w, h = min(base_w, base_h), max(base_w, base_h)
        new = out.new_page(width=w, height=h)
        if o.mode == "canvas":
            x, y = (w - vis.width) / 2, (h - vis.height) / 2
            new.show_pdf_page(fitz.Rect(x, y, x + vis.width, y + vis.height), doc, i)
        else:
            new.show_pdf_page(new.rect, doc, i, keep_proportion=(o.mode == "fit"))

    out = rebuild(doc, selected, draw)
    return [ctx.save_pdf(out, f"{inp.stem}_resized.pdf", garbage=3)]


class MarginOptions(Options):
    top_mm: float = Field(10, ge=0, le=500)
    right_mm: float = Field(10, ge=0, le=500)
    bottom_mm: float = Field(10, ge=0, le=500)
    left_mm: float = Field(10, ge=0, le=500)
    keep_size: bool = False  # shrink the content instead of enlarging the page
    pages: str = "all"


@op("margins", options=MarginOptions)
def margins(ctx: Context, inp: Input, o: MarginOptions) -> list[Output]:
    doc = open_pdf(inp)
    selected = set(parse_pages(o.pages, doc.page_count))
    t, r, b, l = o.top_mm * MM, o.right_mm * MM, o.bottom_mm * MM, o.left_mm * MM
    if o.keep_size:
        for i in selected:
            vis = doc[i].rect
            if vis.width - l - r < 10 or vis.height - t - b < 10:
                raise UserError("The margins are larger than the page.")

    def draw(out: fitz.Document, i: int) -> None:
        ctx.progress(i / doc.page_count, "Adding margins")
        vis = doc[i].rect
        if o.keep_size:
            new = out.new_page(width=vis.width, height=vis.height)
            new.show_pdf_page(fitz.Rect(l, t, vis.width - r, vis.height - b), doc, i, keep_proportion=True)
        else:
            new = out.new_page(width=vis.width + l + r, height=vis.height + t + b)
            new.show_pdf_page(fitz.Rect(l, t, l + vis.width, t + vis.height), doc, i)

    out = rebuild(doc, selected, draw)
    return [ctx.save_pdf(out, f"{inp.stem}_margins.pdf", garbage=3)]


def _wrap_page_contents(doc: fitz.Document, page: fitz.Page, prefix: bytes, suffix: bytes = b"") -> None:
    xrefs = page.get_contents()
    data = page.read_contents()
    doc.update_stream(xrefs[0], prefix + b"\n" + data + b"\n" + suffix)
    for x in xrefs[1:]:
        doc.update_stream(x, b"")


class FlipOptions(Options):
    direction: Literal["horizontal", "vertical", "both"] = "horizontal"
    pages: str = "all"


@op("flip", options=FlipOptions)
def flip(ctx: Context, inp: Input, o: FlipOptions) -> list[Output]:
    doc = open_pdf(inp)
    selected = set(parse_pages(o.pages, doc.page_count))
    def draw(out: fitz.Document, i: int) -> None:
        ctx.progress(i / doc.page_count, "Flipping pages")
        vis = doc[i].rect
        new = out.new_page(width=vis.width, height=vis.height)
        new.show_pdf_page(new.rect, doc, i)
        w, h = vis.width, vis.height
        if o.direction == "horizontal":
            cm = f"-1 0 0 1 {w:g} 0 cm"
        elif o.direction == "vertical":
            cm = f"1 0 0 -1 0 {h:g} cm"
        else:
            cm = f"-1 0 0 -1 {w:g} {h:g} cm"
        _wrap_page_contents(out, new, f"q {cm}".encode(), b"Q")

    out = rebuild(doc, selected, draw)
    return [ctx.save_pdf(out, f"{inp.stem}_flipped.pdf", garbage=3)]


# ---------------------------------------------------------------------------
# Grayscale (vector-preserving)
# ---------------------------------------------------------------------------

_TOKEN = re.compile(
    rb"%[^\r\n]*|\((?:\\.|[^\\()]|\((?:\\.|[^\\()])*\))*\)|<<|>>|<[0-9A-Fa-f\s]*>|\[|\]|/[^\s/\[\]()<>{}%]*"
    rb"|[+-]?(?:\d+\.?\d*|\.\d+)|[A-Za-z'\"*]+[0-9]?|[{}]|\s+|.", re.S)
_NUM = re.compile(rb"^[+-]?(?:\d+\.?\d*|\.\d+)$")


def _gray_rgb(r: float, g: float, b: float) -> float:
    return 0.299 * r + 0.587 * g + 0.114 * b


def _gray_cmyk(c: float, m: float, y: float, k: float) -> float:
    return max(0.0, 1.0 - min(1.0, 0.3 * c + 0.59 * m + 0.11 * y + k))


def _fmt(v: float) -> bytes:
    return f"{v:.4f}".rstrip("0").rstrip(".").encode() or b"0"


def gray_stream(data: bytes) -> bytes:
    """Rewrite colour operators of a content stream to DeviceGray. Inline images are left untouched."""
    out: list[bytes] = []
    operands: list[int] = []  # indexes into `out` of pending numeric operand tokens
    last_cs = {"fill": None, "stroke": None}  # index of the name token of the last cs/CS
    pos = 0
    n = len(data)
    while pos < n:
        m = _TOKEN.match(data, pos)
        tok = m.group(0)
        pos = m.end()
        if tok == b"ID" and out and pos < n:
            # Inline image: copy verbatim up to and including EI.
            end = re.search(rb"\sEI(?=[\s/\[<(]|$)", data[pos:])
            stop = pos + end.end() if end else n
            out.append(tok + data[pos:stop])
            pos = stop
            operands.clear()
            continue
        if tok[:1].isspace() or tok.startswith(b"%"):
            out.append(tok)
            continue
        if _NUM.match(tok):
            operands.append(len(out))
            out.append(tok)
            continue
        if tok in (b"rg", b"RG", b"k", b"K", b"sc", b"scn", b"SC", b"SCN"):
            need = {b"rg": 3, b"RG": 3, b"k": 4, b"K": 4}.get(tok)
            vals_idx = operands[-4:] if tok in (b"k", b"K") else operands[-3:]
            if tok in (b"sc", b"scn", b"SC", b"SCN"):
                # Only plain 3- or 4-component colours directly before the operator.
                cnt = 0
                j = len(out) - 1
                while j >= 0 and (out[j][:1].isspace() or _NUM.match(out[j])):
                    if _NUM.match(out[j]):
                        cnt += 1
                    j -= 1
                need = cnt if cnt in (3, 4) else None
                vals_idx = operands[-cnt:] if need else []
            if need and len(vals_idx) == need:
                vals = [float(out[x]) for x in vals_idx]
                gray = _gray_rgb(*vals) if need == 3 else _gray_cmyk(*vals)
                for x in vals_idx[:-1]:
                    out[x] = b""
                out[vals_idx[-1]] = _fmt(gray)
                stroke = tok in (b"RG", b"K", b"SC", b"SCN")
                if tok in (b"rg", b"RG", b"k", b"K"):
                    tok = b"G" if stroke else b"g"
                else:
                    ci = last_cs["stroke" if stroke else "fill"]
                    if ci is not None:
                        out[ci] = b"/DeviceGray"
            out.append(tok)
            operands.clear()
            continue
        if tok in (b"cs", b"CS"):
            # previous non-space token is the colour space name
            j = len(out) - 1
            while j >= 0 and out[j][:1].isspace():
                j -= 1
            last_cs["stroke" if tok == b"CS" else "fill"] = j if j >= 0 and out[j].startswith(b"/") else None
            out.append(tok)
            operands.clear()
            continue
        if re.match(rb"^[A-Za-z'\"*]", tok):
            operands.clear()
        out.append(tok)
    return b"".join(out)


def grayscale_content(doc: fitz.Document) -> None:
    """Convert vector colours (page streams and form XObjects) and images to grayscale."""
    streams: set[int] = set()
    for page in doc:
        streams.update(page.get_contents())
    for x in range(1, doc.xref_length()):
        try:
            if doc.xref_is_stream(x) and doc.xref_get_key(x, "Subtype")[1] == "/Form":
                streams.add(x)
        except Exception:
            continue
    for x in streams:
        try:
            data = doc.xref_stream(x)
        except Exception:
            continue
        if data:
            doc.update_stream(x, gray_stream(data))
    for page in doc:
        for annot in page.annots() or []:
            try:
                annot.set_colors(stroke=_to_gray(annot.colors.get("stroke")), fill=_to_gray(annot.colors.get("fill")))
                annot.update()
            except Exception:
                pass


def _to_gray(c):
    if not c:
        return c
    if len(c) == 3:
        v = _gray_rgb(*c)
    elif len(c) == 4:
        v = _gray_cmyk(*c)
    else:
        return c
    return (v, v, v)


class GrayscaleOptions(Options):
    images: bool = True
    text_and_graphics: bool = True


@op("grayscale", options=GrayscaleOptions)
def grayscale(ctx: Context, inp: Input, o: GrayscaleOptions) -> list[Output]:
    doc = open_pdf(inp)
    if o.images:
        ctx.progress(0.1, "Converting images")
        from .images import optimize_images
        optimize_images(doc, threshold_dpi=None, target_dpi=0, quality=90, to_gray=True,
                        progress=ctx.progress.scoped(0, 2))
    if o.text_and_graphics:
        ctx.progress(0.6, "Converting text and graphics")
        grayscale_content(doc)
    return [ctx.save_pdf(doc, f"{inp.stem}_grayscale.pdf", garbage=4)]


# ---------------------------------------------------------------------------
# N-up
# ---------------------------------------------------------------------------

GRIDS = {2: (2, 1), 4: (2, 2), 6: (3, 2), 8: (4, 2), 9: (3, 3), 16: (4, 4)}


class NupOptions(Options):
    per_sheet: Literal[2, 4, 6, 8, 9, 16] = 2
    sheet: str = "a4"  # paper name or "same"
    orientation: Literal["auto", "portrait", "landscape"] = "auto"
    order: Literal["horizontal", "vertical"] = "horizontal"
    right_to_left: bool = False
    margin_mm: float = Field(5, ge=0, le=50)
    spacing_mm: float = Field(3, ge=0, le=50)
    borders: bool = False


@op("nup", options=NupOptions)
def nup(ctx: Context, inp: Input, o: NupOptions) -> list[Output]:
    doc = open_pdf(inp)
    cols, rows = GRIDS[o.per_sheet]
    first = doc[0].rect
    if o.sheet == "same":
        sw, sh = first.width, first.height
    else:
        sw, sh = paper_size(o.sheet)
    landscape = o.orientation == "landscape" or (o.orientation == "auto" and cols != rows)
    if landscape:
        sw, sh = max(sw, sh), min(sw, sh)
        if first.width > first.height and cols != rows:
            # landscape source pages stack better vertically on a portrait sheet
            sw, sh = sh, sw
            cols, rows = rows, cols
    else:
        sw, sh = min(sw, sh), max(sw, sh)
    m, s = o.margin_mm * MM, o.spacing_mm * MM
    cw = (sw - 2 * m - (cols - 1) * s) / cols
    ch = (sh - 2 * m - (rows - 1) * s) / rows
    if cw < 20 or ch < 20:
        raise UserError("Margins and spacing leave no room for the pages.")
    out = fitz.open()
    sheet = None
    for i in range(doc.page_count):
        ctx.progress(i / doc.page_count, "Arranging pages")
        slot = i % o.per_sheet
        if slot == 0:
            sheet = out.new_page(width=sw, height=sh)
        if o.order == "horizontal":
            r, c = divmod(slot, cols)
        else:
            c, r = divmod(slot, rows)
        if o.right_to_left:
            c = cols - 1 - c
        cell = fitz.Rect(m + c * (cw + s), m + r * (ch + s), m + c * (cw + s) + cw, m + r * (ch + s) + ch)
        sheet.show_pdf_page(cell, doc, i, keep_proportion=True)
        if o.borders:
            vis = doc[i].rect
            scale = min(cw / vis.width, ch / vis.height)
            w, h = vis.width * scale, vis.height * scale
            box = fitz.Rect(cell.x0 + (cw - w) / 2, cell.y0 + (ch - h) / 2, cell.x0 + (cw + w) / 2,
                            cell.y0 + (ch + h) / 2)
            sheet.draw_rect(box, color=(0.6, 0.6, 0.6), width=0.5)
    return [ctx.save_pdf(out, f"{inp.stem}_{o.per_sheet}up.pdf", garbage=4)]


# ---------------------------------------------------------------------------
# Metadata, bookmarks
# ---------------------------------------------------------------------------

class MetadataOptions(Options):
    title: str | None = None
    author: str | None = None
    subject: str | None = None
    keywords: str | None = None
    creator: str | None = None
    producer: str | None = None
    clear_all: bool = False


@op("metadata", options=MetadataOptions)
def metadata(ctx: Context, inp: Input, o: MetadataOptions) -> list[Output]:
    doc = open_pdf(inp)
    meta = {} if o.clear_all else {k: v for k, v in (doc.metadata or {}).items()
                                   if k in ("title", "author", "subject", "keywords", "creator", "producer",
                                            "creationDate", "modDate") and v}
    for key in ("title", "author", "subject", "keywords", "creator", "producer"):
        val = getattr(o, key)
        if val is not None:
            meta[key] = val
    meta["modDate"] = fitz.get_pdf_now()
    doc.set_metadata(meta)
    if o.clear_all:
        doc.del_xml_metadata()
    return [ctx.save_pdf(doc, inp.name if inp.name.lower().endswith(".pdf") else f"{inp.stem}.pdf")]


class Bookmark(Options):
    level: int = Field(1, ge=1, le=20)
    title: str = Field(min_length=1, max_length=500)
    page: int = Field(ge=1)


class BookmarkOptions(Options):
    mode: Literal["set", "auto"] = "set"
    bookmarks: list[Bookmark] = []
    auto_levels: int = Field(2, ge=1, le=4)  # auto: number of heading levels to detect
    min_ratio: float = Field(1.15, ge=1.0, le=4.0)  # auto: heading size relative to body text


def detect_headings(doc: fitz.Document, levels: int, min_ratio: float) -> list[list]:
    sizes: dict[float, int] = {}
    lines = []
    for pno, page in enumerate(doc):
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                text = "".join(s["text"] for s in line["spans"]).strip()
                if not text:
                    continue
                size = round(max(s["size"] for s in line["spans"]), 1)
                bold = any(s["flags"] & 16 or "bold" in s["font"].lower() for s in line["spans"])
                sizes[size] = sizes.get(size, 0) + len(text)
                lines.append((pno, size, bold, text, line["bbox"][1]))
    if not sizes:
        return []
    body = max(sizes, key=sizes.get)
    heading_sizes = sorted({s for s in sizes if s >= body * min_ratio}, reverse=True)[:levels]
    toc, prev = [], None
    for pno, size, bold, text, y in lines:
        if size in heading_sizes and len(text) <= 150 and re.search(r"[A-Za-z0-9À-￿]", text):
            lvl = heading_sizes.index(size) + 1
            # merge headings that wrap onto two lines
            if prev and prev[0] == pno and prev[1] == lvl and 0 < y - prev[3] < size * 1.6:
                toc[-1][1] += " " + text
                prev = (pno, lvl, text, y)
                continue
            toc.append([lvl, text, pno + 1])
            prev = (pno, lvl, text, y)
    fixed, last = [], 0
    for lvl, t, p in toc:
        lvl = max(1, min(lvl, last + 1))
        fixed.append([lvl, t, p])
        last = lvl
    return fixed


@op("bookmarks", options=BookmarkOptions)
def bookmarks(ctx: Context, inp: Input, o: BookmarkOptions) -> list[Output]:
    doc = open_pdf(inp)
    if o.mode == "auto":
        toc = detect_headings(doc, o.auto_levels, o.min_ratio)
        if not toc:
            raise UserError("No headings were detected. The document may be scanned (run OCR first) or use uniform "
                            "text sizes.")
    else:
        toc, last = [], 0
        for b in o.bookmarks:
            if b.page > doc.page_count:
                raise UserError(f"Bookmark “{b.title}” points to page {b.page}, but the document has "
                                f"{doc.page_count} pages.")
            lvl = max(1, min(b.level, last + 1))
            toc.append([lvl, b.title, b.page])
            last = lvl
    doc.set_toc(toc)
    out = ctx.save_pdf(doc, f"{inp.stem}_bookmarked.pdf")
    out.meta["bookmarks"] = len(toc)
    return [out]


# ---------------------------------------------------------------------------
# Extract images
# ---------------------------------------------------------------------------

class ExtractImagesOptions(Options):
    min_px: int = Field(32, ge=1)
    format: Literal["original", "png"] = "original"
    pages: str = "all"


@op("extract_images", options=ExtractImagesOptions, pdf_to_pdf=False)
def extract_images(ctx: Context, inp: Input, o: ExtractImagesOptions) -> list[Output]:
    doc = open_pdf(inp)
    seen: set[int] = set()
    outs = []
    pages = parse_pages(o.pages, doc.page_count)
    for k, pno in enumerate(pages):
        ctx.progress(k / len(pages), "Extracting images")
        for img in doc[pno].get_images(full=True):
            xref, smask, w, h = img[0], img[1], img[2], img[3]
            if xref in seen or min(w, h) < o.min_px:
                continue
            seen.add(xref)
            try:
                if smask or o.format == "png":
                    pix = fitz.Pixmap(doc, xref)
                    if smask:
                        pix = fitz.Pixmap(pix, fitz.Pixmap(doc, smask))
                    if pix.colorspace and pix.colorspace.n > 3:
                        pix = fitz.Pixmap(fitz.csRGB, pix)
                    data, ext = pix.tobytes("png"), "png"
                else:
                    info = doc.extract_image(xref)
                    data, ext = info["image"], info["ext"]
                    if ext not in ("jpeg", "jpg", "png", "jp2", "jpx", "tiff", "bmp", "gif"):
                        pix = fitz.Pixmap(doc, xref)
                        if pix.colorspace and pix.colorspace.n > 3:
                            pix = fitz.Pixmap(fitz.csRGB, pix)
                        data, ext = pix.tobytes("png"), "png"
            except Exception:
                continue
            ext = {"jpeg": "jpg", "jpx": "jp2"}.get(ext, ext)
            outs.append(ctx.write_bytes(data, f"{inp.stem}_p{pno + 1}_img{len(outs) + 1}.{ext}"))
    if not outs:
        raise UserError("No images were found in this document" + (" larger than the minimum size." if o.min_px > 1
                                                                   else "."))
    return outs


# ---------------------------------------------------------------------------
# Annotations, flatten, repair
# ---------------------------------------------------------------------------

ANNOT_GROUPS = {
    "comments": {fitz.PDF_ANNOT_TEXT, fitz.PDF_ANNOT_FREE_TEXT, fitz.PDF_ANNOT_POPUP},
    "markup": {fitz.PDF_ANNOT_HIGHLIGHT, fitz.PDF_ANNOT_UNDERLINE, fitz.PDF_ANNOT_STRIKE_OUT,
               fitz.PDF_ANNOT_SQUIGGLY, fitz.PDF_ANNOT_CARET},
    "drawings": {fitz.PDF_ANNOT_INK, fitz.PDF_ANNOT_LINE, fitz.PDF_ANNOT_SQUARE, fitz.PDF_ANNOT_CIRCLE,
                 fitz.PDF_ANNOT_POLYGON, fitz.PDF_ANNOT_POLY_LINE},
    "stamps": {fitz.PDF_ANNOT_STAMP},
    "attachments": {fitz.PDF_ANNOT_FILE_ATTACHMENT, fitz.PDF_ANNOT_SOUND},
    "redactions": {fitz.PDF_ANNOT_REDACT},
}


class RemoveAnnotOptions(Options):
    types: list[Literal["all", "comments", "markup", "drawings", "stamps", "attachments", "redactions", "links",
                        "forms"]] = ["all"]
    pages: str = "all"


@op("remove_annotations", options=RemoveAnnotOptions)
def remove_annotations(ctx: Context, inp: Input, o: RemoveAnnotOptions) -> list[Output]:
    doc = open_pdf(inp)
    kinds = set(o.types)
    every = "all" in kinds
    wanted: set[int] = set()
    for g, codes in ANNOT_GROUPS.items():
        if every or g in kinds:
            wanted |= codes
    removed = 0
    for i in set(parse_pages(o.pages, doc.page_count)):
        page = doc[i]
        for annot in list(page.annots() or []):
            if every or annot.type[0] in wanted:
                page.delete_annot(annot)
                removed += 1
        if every or "links" in kinds:
            for link in page.get_links():
                page.delete_link(link)
                removed += 1
        if every or "forms" in kinds:
            for w in list(page.widgets() or []):
                page.delete_widget(w)
                removed += 1
    out = ctx.save_pdf(doc, f"{inp.stem}_clean.pdf", garbage=4)
    out.meta["removed"] = removed
    return [out]


class FlattenOptions(Options):
    forms: bool = True
    annotations: bool = True


@op("flatten", options=FlattenOptions)
def flatten(ctx: Context, inp: Input, o: FlattenOptions) -> list[Output]:
    doc = open_pdf(inp)
    if not (o.forms or o.annotations):
        raise UserError("Choose what to flatten.")
    doc.bake(annots=o.annotations, widgets=o.forms)
    return [ctx.save_pdf(doc, f"{inp.stem}_flattened.pdf", garbage=4)]


@op("repair", options=Options)
def repair(ctx: Context, inp: Input, o: Options) -> list[Output]:
    ctx.progress(0.1, "Rebuilding document structure")
    doc = None
    notes = []
    try:
        doc = fitz.open(str(inp.path), filetype="pdf")
        if doc.needs_pass and not (inp.password and doc.authenticate(inp.password)):
            raise UserError(f"“{inp.name}” is password protected. Enter its password and try again.")
        if doc.page_count == 0:
            raise ValueError("no pages")
        if doc.is_repaired:
            notes.append("Cross-reference table was rebuilt.")
    except UserError:
        raise
    except Exception:
        doc = None
    if doc is None:
        # Second strategy: qpdf's recovery via pikepdf.
        try:
            import pikepdf
            tmp = ctx.temp("qpdf.pdf")
            with pikepdf.open(str(inp.path), password=inp.password or "", attempt_recovery=True) as pdf:
                pdf.save(str(tmp))
            doc = fitz.open(str(tmp))
            notes.append("Recovered with the secondary repair engine.")
        except Exception as exc:
            raise UserError("This file is too badly damaged to be repaired.") from exc
    ctx.progress(0.5, "Re-checking pages")
    bad = 0
    for page in doc:
        try:
            page.get_text("text")
        except Exception:
            bad += 1
    path, name = ctx.out_path(f"{inp.stem}_repaired.pdf")
    pages = save_pdf(doc, path, garbage=4, deflate=True, clean=True)
    meta = {"notes": notes or ["No structural problems found; the file was rewritten cleanly."], "pages": pages}
    if bad:
        meta["warning"] = f"{bad} page(s) still contain unreadable content."
    return [Output(path, name, meta)]
