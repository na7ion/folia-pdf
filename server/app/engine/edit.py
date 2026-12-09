"""The visual editor's back end: page inspection and applying an edit list to a document.

All coordinates exchanged with the browser are *visual* page coordinates in PDF points (origin at the
top-left of the page as displayed, i.e. after /Rotate is applied).
"""
from __future__ import annotations

import base64
import io
import math
import re
from typing import Literal

import pymupdf as fitz
from pydantic import Field

from .common import Context, Input, Output, UserError, draw_text_line, font_family_from_span, open_pdf, \
    parse_color, pick_font
from .registry import Options, op


def _hex(color: int) -> str:
    return f"#{color:06x}"


def _vis(page: fitz.Page, r) -> list[float]:
    v = fitz.Rect(r) * page.rotation_matrix
    return [round(v.x0, 2), round(v.y0, 2), round(v.x1, 2), round(v.y1, 2)]


def _unrot(page: fitz.Page, r) -> fitz.Rect:
    return fitz.Rect(r) * page.derotation_matrix


# ---------------------------------------------------------------------------
# Inspection
# ---------------------------------------------------------------------------

def inspect_page(page: fitz.Page) -> dict:
    rot = page.rotation_matrix
    lin = fitz.Matrix(rot.a, rot.b, rot.c, rot.d, 0, 0)
    lines = []
    data = page.get_text("dict", flags=fitz.TEXT_PRESERVE_WHITESPACE | fitz.TEXT_PRESERVE_LIGATURES
                         | fitz.TEXT_MEDIABOX_CLIP)
    for bi, block in enumerate(data["blocks"]):
        for li, line in enumerate(block.get("lines", [])):
            spans = [s for s in line["spans"] if s["text"]]
            text = "".join(s["text"] for s in spans)
            if not text.strip():
                continue
            d = fitz.Point(line["dir"]) * lin
            editable = abs(d.y) < 0.02 and d.x > 0
            first = next(s for s in spans if s["text"].strip())
            fam, bold, italic = font_family_from_span(first["font"], first["flags"])
            origin = fitz.Point(spans[0]["origin"]) * rot
            lines.append({
                "id": f"{page.number}-{bi}-{li}",
                "text": text,
                "bbox": _vis(page, line["bbox"]),
                "ubbox": [round(x, 3) for x in line["bbox"]],
                "origin": [round(origin.x, 2), round(origin.y, 2)],
                "font": fam, "bold": bold, "italic": italic,
                "font_name": first["font"].split("+", 1)[-1],
                "size": round(first["size"], 2),
                "color": _hex(first["color"]),
                "editable": editable,
            })
    links = []
    for i, ln in enumerate(page.get_links()):
        item = {"index": i, "rect": _vis(page, ln["from"]), "xref": ln.get("xref", 0)}
        if ln["kind"] == fitz.LINK_URI:
            item.update(kind="uri", uri=ln.get("uri", ""))
        elif ln["kind"] in (fitz.LINK_GOTO, fitz.LINK_NAMED) and ln.get("page", -1) >= 0:
            item.update(kind="page", target=ln["page"] + 1)
        else:
            item.update(kind="other")
        links.append(item)
    images = []
    seen = set()
    for info in page.get_image_info(xrefs=True):
        xref = info.get("xref", 0)
        if not xref or xref in seen:
            continue
        seen.add(xref)
        bbox = fitz.Rect(info["bbox"])
        if bbox.is_empty or bbox.width < 4 or bbox.height < 4:
            continue
        images.append({"xref": xref, "bbox": _vis(page, bbox), "width": info["width"], "height": info["height"]})
    widgets = []
    for w in page.widgets() or []:
        item = {
            "xref": w.xref, "name": w.field_name, "type": w.field_type_string.lower(), "rect": _vis(page, w.rect),
            "value": w.field_value, "flags": w.field_flags, "readonly": bool(w.field_flags & 1),
            "label": w.field_label or "", "font_size": w.text_fontsize or 0,
        }
        if w.field_type in (fitz.PDF_WIDGET_TYPE_COMBOBOX, fitz.PDF_WIDGET_TYPE_LISTBOX):
            item["options"] = [c if isinstance(c, str) else c[1] for c in (w.choice_values or [])]
        if w.field_type in (fitz.PDF_WIDGET_TYPE_CHECKBOX, fitz.PDF_WIDGET_TYPE_RADIOBUTTON):
            item["on_state"] = w.on_state()
            item["checked"] = w.field_value not in (False, "Off", "", None)
        if w.field_type == fitz.PDF_WIDGET_TYPE_TEXT:
            item["multiline"] = bool(w.field_flags & 4096)
            item["max_len"] = w.text_maxlen or 0
        widgets.append(item)
    return {"page": page.number, "width": page.rect.width, "height": page.rect.height, "rotation": page.rotation,
            "lines": lines, "links": links, "images": images, "widgets": widgets}


def inspect(path: str, password: str | None, pages: list[int] | None) -> dict:
    doc = open_pdf(Input(fitz_path(path), "document.pdf", "pdf", password))
    sel = [p for p in (pages if pages is not None else range(doc.page_count)) if 0 <= p < doc.page_count][:50]
    return {"page_count": doc.page_count, "pages": [inspect_page(doc[p]) for p in sel],
            "toc": doc.get_toc(simple=True), "metadata": {k: v for k, v in (doc.metadata or {}).items() if v},
            "has_forms": doc.is_form_pdf or False}


def fitz_path(p: str):
    from pathlib import Path
    return Path(p)


# ---------------------------------------------------------------------------
# Edit model
# ---------------------------------------------------------------------------

class EditItem(Options):
    type: Literal["text", "image", "rect", "ellipse", "line", "arrow", "ink", "whiteout", "redact", "highlight",
                  "underline", "strike", "note", "link", "field", "text_edit", "image_edit", "link_edit",
                  "field_value", "replace"]
    page: int = 0
    x: float = 0
    y: float = 0
    w: float = 0
    h: float = 0
    rotation: float = 0  # clockwise on screen, like CSS
    # text
    text: str = ""
    font: Literal["helvetica", "times", "courier"] = "helvetica"
    size: float = Field(12, gt=0, le=500)
    color: str = "#000000"
    bold: bool = False
    italic: bool = False
    underline: bool = False
    align: Literal["left", "center", "right", "justify"] = "left"
    line_height: float = Field(1.2, ge=0.8, le=4)
    # shapes / markup
    stroke: str | None = "#000000"
    fill: str | None = None
    stroke_width: float = Field(1.5, ge=0, le=100)
    opacity: float = Field(1.0, ge=0, le=1)
    points: list[list[float]] = []
    paths: list[list[list[float]]] = []  # ink: several strokes
    rects: list[list[float]] = []  # markup: rectangles over text
    # image / signature
    data: str = ""  # data URL
    # link
    url: str = ""
    target_page: int = 0
    # existing content references (from inspect)
    ubbox: list[float] = []
    origin: list[float] = []
    xref: int = 0
    index: int = -1
    delete: bool = False
    name: str = ""
    value: str | bool | list[str] | None = None
    # form field creation
    field_type: Literal["text", "checkbox", "radio", "dropdown", "listbox", "signature"] = "text"
    options: list[str] = []
    multiline: bool = False
    required: bool = False
    # find & replace
    find: str = ""
    replace: str = ""
    match_case: bool = False
    whole_word: bool = False


class EditOptions(Options):
    items: list[EditItem] = Field(default_factory=list, max_length=5000)
    output_name: str | None = None


def _decode_image(data_url: str, opacity: float = 1.0) -> tuple[bytes, tuple[int, int]]:
    from PIL import Image, ImageOps
    Image.MAX_IMAGE_PIXELS = 60_000_000
    m = re.match(r"^data:image/(png|jpe?g|gif|webp|bmp);base64,(.+)$", data_url or "", re.S)
    if not m:
        raise UserError("An inserted image is not a supported picture (PNG or JPG).")
    raw = base64.b64decode(m.group(2), validate=False)
    if len(raw) > 20 * 1024 * 1024:
        raise UserError("An inserted image is larger than 20 MB.")
    try:
        with Image.open(io.BytesIO(raw)) as im:
            im = ImageOps.exif_transpose(im)
            has_alpha = im.mode in ("RGBA", "LA", "P") or opacity < 1
            out = io.BytesIO()
            if has_alpha:
                im = im.convert("RGBA")
                if opacity < 1:
                    im.putalpha(im.getchannel("A").point(lambda v: int(v * opacity)))
                im.save(out, "PNG", optimize=True)
            else:
                im = im.convert("RGB")
                im.save(out, "JPEG", quality=92)
            return out.getvalue(), im.size
    except UserError:
        raise
    except Exception as exc:
        raise UserError("An inserted image could not be read.") from exc


def _rotated_bbox(x: float, y: float, w: float, h: float, cw_deg: float) -> fitz.Rect:
    cx, cy = x + w / 2, y + h / 2
    a = math.radians(cw_deg)
    bw = abs(w * math.cos(a)) + abs(h * math.sin(a))
    bh = abs(w * math.sin(a)) + abs(h * math.cos(a))
    return fitz.Rect(cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2)


def _place_stamp(page: fitz.Page, stamp: fitz.Document, it: EditItem, w: float, h: float) -> None:
    """Place a one-page stamp document into the item's (possibly rotated) box on the visual page."""
    vrect = _rotated_bbox(it.x, it.y, w, h, it.rotation)
    page.show_pdf_page(vrect * page.derotation_matrix, stamp, 0, keep_proportion=True,
                       rotate=(-it.rotation + page.rotation) % 360)


def _corners(it: EditItem) -> list[fitz.Point]:
    """The item's rectangle corners in visual space after its own rotation."""
    cx, cy = it.x + it.w / 2, it.y + it.h / 2
    a = math.radians(it.rotation)
    c, s = math.cos(a), math.sin(a)
    pts = []
    for dx, dy in ((-it.w / 2, -it.h / 2), (it.w / 2, -it.h / 2), (it.w / 2, it.h / 2), (-it.w / 2, it.h / 2)):
        pts.append(fitz.Point(cx + dx * c - dy * s, cy + dx * s + dy * c))
    return pts


def _html_text(it: EditItem) -> tuple[str, str]:
    fam = {"helvetica": "sans-serif", "times": "serif", "courier": "monospace"}[it.font]
    css = (f"body, p {{font-family: {fam}; font-size: {it.size}px; color: {it.color}; line-height: {it.line_height};"
           f" margin: 0; padding: 0; text-align: {it.align};"
           f" font-weight: {'bold' if it.bold else 'normal'}; font-style: {'italic' if it.italic else 'normal'};"
           f" text-decoration: {'underline' if it.underline else 'none'};}}")
    from html import escape
    body = "".join(f"<p>{escape(line) if line else '&nbsp;'}</p>" for line in it.text.split("\n"))
    return body, css


def _text_stamp(it: EditItem) -> tuple[fitz.Document, float, float]:
    w = max(it.w, it.size)
    tall = max(it.h, it.size * it.line_height) * 4 + 200
    d = fitz.open()
    p = d.new_page(width=w, height=tall)
    body, css = _html_text(it)
    spare, scale = p.insert_htmlbox(fitz.Rect(0, 0, w, tall), body, css=css, scale_low=1, opacity=it.opacity)
    if spare < 0:
        raise UserError("A text box contains too much text.")
    used = max(it.h, tall - spare)
    p.set_cropbox(fitz.Rect(0, 0, w, used))
    return d, w, used


def _image_stamp(data: bytes) -> fitz.Document:
    d = fitz.open()
    with fitz.open(stream=data) as img:
        r = img[0].rect
    p = d.new_page(width=r.width or 100, height=r.height or 100)
    p.insert_image(p.rect, stream=data)
    return d


def _draw_shape(page: fitz.Page, it: EditItem) -> None:
    derot = page.derotation_matrix
    stroke = parse_color(it.stroke, None) if it.stroke else None
    fill = parse_color(it.fill, None) if it.fill else None
    width = it.stroke_width if stroke else 0
    kw = dict(color=stroke, fill=fill, width=width, stroke_opacity=it.opacity, fill_opacity=it.opacity)
    if it.type in ("rect", "whiteout"):
        if it.type == "whiteout":
            kw.update(color=None, fill=parse_color(it.fill or "#ffffff"), width=0)
        pts = [p * derot for p in _corners(it)]
        q = fitz.Quad(pts[0], pts[1], pts[3], pts[2])
        page.draw_quad(q, **kw)
    elif it.type == "ellipse":
        pts = [p * derot for p in _corners(it)]
        page.draw_oval(fitz.Quad(pts[0], pts[1], pts[3], pts[2]), **kw)
    elif it.type in ("line", "arrow"):
        if len(it.points) < 2:
            return
        a, b = fitz.Point(it.points[0]), fitz.Point(it.points[-1])
        page.draw_line(a * derot, b * derot, color=stroke or (0, 0, 0), width=it.stroke_width or 1,
                       stroke_opacity=it.opacity, lineCap=1)
        if it.type == "arrow":
            ang = math.atan2(b.y - a.y, b.x - a.x)
            L = max(8.0, it.stroke_width * 4)
            p1 = fitz.Point(b.x - L * math.cos(ang - 0.45), b.y - L * math.sin(ang - 0.45))
            p2 = fitz.Point(b.x - L * math.cos(ang + 0.45), b.y - L * math.sin(ang + 0.45))
            page.draw_polyline([b * derot, p1 * derot, p2 * derot, b * derot], color=stroke or (0, 0, 0),
                               fill=stroke or (0, 0, 0), width=0.5, stroke_opacity=it.opacity,
                               fill_opacity=it.opacity, closePath=True)
    elif it.type == "ink":
        strokes = it.paths or ([it.points] if it.points else [])
        for path in strokes:
            if len(path) < 2:
                continue
            page.draw_polyline([fitz.Point(p) * derot for p in path], color=stroke or (0, 0, 0),
                               width=it.stroke_width or 1.5, stroke_opacity=it.opacity, lineCap=1, lineJoin=1)


def _markup(page: fitz.Page, it: EditItem) -> None:
    color = parse_color(it.color if it.type != "highlight" else (it.color or "#ffeb3b"))
    quads = []
    for r in (it.rects or [[it.x, it.y, it.x + it.w, it.y + it.h]]):
        clip = _unrot(page, r)
        words = [w for w in page.get_text("words", clip=clip) if fitz.Rect(w[:4]).intersects(clip)]
        if words:
            # one quad per text line inside the rectangle
            by_line: dict[tuple, fitz.Rect] = {}
            for w in words:
                key = (w[5], w[6])
                by_line[key] = by_line.get(key, fitz.Rect(w[:4])) | fitz.Rect(w[:4])
            quads.extend(r_.quad for r_ in by_line.values())
        else:
            quads.append(clip.quad)
    if not quads:
        return
    if it.type == "highlight":
        annot = page.add_highlight_annot(quads)
    elif it.type == "underline":
        annot = page.add_underline_annot(quads)
    else:
        annot = page.add_strikeout_annot(quads)
    annot.set_colors(stroke=color)
    annot.set_opacity(it.opacity if it.opacity < 1 else (0.45 if it.type == "highlight" else 1))
    annot.update()


def _add_field(page: fitz.Page, it: EditItem, used_names: set[str]) -> None:
    w = fitz.Widget()
    kinds = {"text": fitz.PDF_WIDGET_TYPE_TEXT, "checkbox": fitz.PDF_WIDGET_TYPE_CHECKBOX,
             "radio": fitz.PDF_WIDGET_TYPE_RADIOBUTTON, "dropdown": fitz.PDF_WIDGET_TYPE_COMBOBOX,
             "listbox": fitz.PDF_WIDGET_TYPE_LISTBOX, "signature": fitz.PDF_WIDGET_TYPE_SIGNATURE}
    w.field_type = kinds[it.field_type]
    base = re.sub(r"[^\w.-]", "_", it.name.strip()) or f"{it.field_type}_{page.number + 1}"
    name, i = base, 2
    while name in used_names:
        name, i = f"{base}_{i}", i + 1
    used_names.add(name)
    w.field_name = name
    w.rect = _unrot(page, [it.x, it.y, it.x + it.w, it.y + it.h])
    w.text_fontsize = 0 if it.field_type == "text" and it.multiline else min(it.size, 24)
    w.text_color = parse_color(it.color)
    w.border_color = (0.45, 0.45, 0.45)
    w.border_width = 0.8
    w.fill_color = (0.93, 0.95, 1.0)
    if it.required:
        w.field_flags |= fitz.PDF_FIELD_IS_REQUIRED
    if it.field_type == "text":
        if it.multiline:
            w.field_flags |= fitz.PDF_TX_FIELD_IS_MULTILINE
        w.field_value = str(it.value or "")
    elif it.field_type in ("dropdown", "listbox"):
        opts = [o for o in it.options if o.strip()] or ["Option 1", "Option 2"]
        w.choice_values = opts
        w.field_value = str(it.value) if it.value in opts else opts[0]
    elif it.field_type in ("checkbox", "radio"):
        w.field_value = bool(it.value)
    page.add_widget(w)


def remove_image_from_page(doc: fitz.Document, page: fitz.Page, xref: int) -> None:
    """Stop drawing one image on this page only (the image object itself may be shared with other pages)."""
    refs = [i for i in page.get_images(full=True) if i[0] == xref]
    if refs:
        name, referencer = refs[0][7], refs[0][9]
        if name and referencer in (0, page.xref):
            data = page.read_contents()
            new, n = re.subn(rb"/" + re.escape(name.encode()) + rb"\s+Do(?![A-Za-z0-9])", b"", data)
            if n:
                xrefs = page.get_contents()
                doc.update_stream(xrefs[0], new)
                for x in xrefs[1:]:
                    doc.update_stream(x, b"")
                return
    # Image drawn from inside a form XObject: fall back to blanking the image object.
    page.delete_image(xref)


def _set_field_value(doc: fitz.Document, it: EditItem) -> None:
    for page in doc:
        for w in page.widgets() or []:
            if (it.xref and w.xref == it.xref) or (not it.xref and w.field_name == it.name):
                if w.field_type in (fitz.PDF_WIDGET_TYPE_CHECKBOX, fitz.PDF_WIDGET_TYPE_RADIOBUTTON):
                    w.field_value = w.on_state() if it.value in (True, "true", "on", "Yes", w.on_state()) else "Off"
                elif w.field_type == fitz.PDF_WIDGET_TYPE_LISTBOX and isinstance(it.value, list):
                    w.field_value = it.value
                else:
                    w.field_value = "" if it.value is None else str(it.value)
                w.update()
                return


def find_replace(doc: fitz.Document, find: str, replace: str, match_case: bool, whole_word: bool,
                 pages: list[int] | None = None) -> int:
    if not find:
        return 0
    count = 0
    for pno in (pages if pages is not None else range(doc.page_count)):
        page = doc[pno]
        hits = page.search_for(find)
        if not hits:
            continue
        spans = [s for b in page.get_text("dict")["blocks"] for line in b.get("lines", []) for s in line["spans"]]
        jobs = []
        for r in hits:
            actual = page.get_textbox(r + (-0.5, -0.5, 0.5, 0.5)).strip()
            if match_case and find not in actual:
                continue
            if whole_word:
                ctx_text = page.get_textbox(r + (-6, 0, 6, 0))
                if not re.search(rf"(?<!\w){re.escape(find)}(?!\w)", ctx_text,
                                 0 if match_case else re.I):
                    continue
            span = max(spans, key=lambda s: (fitz.Rect(s["bbox"]) & r).get_area(), default=None)
            if span is None:
                continue
            jobs.append((r, span))
        if not jobs:
            continue
        for r, span in jobs:
            shrink = r.height * 0.18
            page.add_redact_annot(fitz.Rect(r.x0, r.y0 + shrink, r.x1, r.y1 - shrink))
        page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE,
                              text=fitz.PDF_REDACT_TEXT_REMOVE)
        for r, span in jobs:
            if replace:
                fam, bold, italic = font_family_from_span(span["font"], span["flags"])
                font = pick_font(fam, bold, italic, replace)
                origin = fitz.Point(r.x0, span["origin"][1]) * page.rotation_matrix
                c = span["color"]
                draw_text_line(page, replace, x=origin.x, y=origin.y, font=font, size=span["size"],
                               color=((c >> 16 & 255) / 255, (c >> 8 & 255) / 255, (c & 255) / 255))
            count += 1
    return count


def apply_edits(doc: fitz.Document, items: list[EditItem], progress=None) -> dict:
    stats = {"replaced": 0}
    used_names = {w.field_name for p in doc for w in (p.widgets() or [])}
    for it in items:
        if it.type == "replace":
            stats["replaced"] += find_replace(doc, it.find, it.replace, it.match_case, it.whole_word)
    for it in items:
        if it.type == "field_value":
            _set_field_value(doc, it)
    by_page: dict[int, list[EditItem]] = {}
    for it in items:
        if it.type not in ("replace", "field_value"):
            if not 0 <= it.page < doc.page_count:
                raise UserError(f"An edit refers to page {it.page + 1}, which does not exist.")
            by_page.setdefault(it.page, []).append(it)
    for n, (pno, page_items) in enumerate(sorted(by_page.items())):
        if progress:
            progress(n / max(len(by_page), 1), f"Applying changes to page {pno + 1}")
        page = doc[pno]
        # 1. existing text: remove the old line (text only) then write the new text at the same baseline
        text_edits = [it for it in page_items if it.type == "text_edit" and len(it.ubbox) == 4]
        for it in text_edits:
            r = fitz.Rect(it.ubbox)
            pad = r.height * 0.15
            page.add_redact_annot(fitz.Rect(r.x0 - 0.5, r.y0 + pad, r.x1 + 0.5, r.y1 - pad))
        if text_edits:
            page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE,
                                  text=fitz.PDF_REDACT_TEXT_REMOVE)
        for it in text_edits:
            if it.delete or not it.text.strip():
                continue
            font = pick_font(it.font, it.bold, it.italic, it.text)
            ox, oy = (it.origin + [0, 0])[:2] if it.origin else (it.x, it.y + it.size)
            draw_text_line(page, it.text, x=ox, y=oy, font=font, size=it.size, color=parse_color(it.color))
        # 2. existing images: delete, or move/resize (re-insert with the same pixels)
        for it in [i for i in page_items if i.type == "image_edit" and i.xref]:
            data = None
            if not it.delete:
                try:
                    pix = fitz.Pixmap(doc, it.xref)
                    smask = next((im[1] for im in page.get_images(full=True) if im[0] == it.xref), 0)
                    if smask:
                        pix = fitz.Pixmap(pix, fitz.Pixmap(doc, smask))
                    if pix.colorspace and pix.colorspace.n > 3:
                        pix = fitz.Pixmap(fitz.csRGB, pix)
                    data = pix.tobytes("png")
                except Exception as exc:
                    raise UserError("One of the images could not be moved.") from exc
            remove_image_from_page(doc, page, it.xref)
            if data:
                _place_stamp(page, _image_stamp(data), it, it.w, it.h)
        # 3. existing links
        if any(i.type == "link_edit" for i in page_items):
            links = page.get_links()
            for it in sorted([i for i in page_items if i.type == "link_edit"], key=lambda i: -i.index):
                if not 0 <= it.index < len(links):
                    continue
                ln = links[it.index]
                if it.delete:
                    page.delete_link(ln)
                    continue
                new = {"kind": fitz.LINK_URI, "from": _unrot(page, [it.x, it.y, it.x + it.w, it.y + it.h])
                       if it.w > 0 else ln["from"], "xref": ln.get("xref", 0)}
                if it.url:
                    new["uri"] = it.url
                else:
                    new.update(kind=fitz.LINK_GOTO, page=max(0, min(doc.page_count - 1, it.target_page - 1)),
                               to=fitz.Point(0, 0))
                page.delete_link(ln)
                new.pop("xref", None)
                page.insert_link(new)
        # 4. new content, in the order the user created it
        for it in page_items:
            t = it.type
            if t in ("text_edit", "image_edit", "link_edit"):
                continue
            if t == "redact":
                page.add_redact_annot(_unrot(page, [it.x, it.y, it.x + it.w, it.y + it.h]),
                                      fill=parse_color(it.fill or "#000000"), cross_out=False)
                page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS,
                                      graphics=fitz.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED,
                                      text=fitz.PDF_REDACT_TEXT_REMOVE)
            elif t in ("rect", "ellipse", "line", "arrow", "ink", "whiteout"):
                _draw_shape(page, it)
            elif t == "text":
                if it.text.strip():
                    stamp, w, h = _text_stamp(it)
                    _place_stamp(page, stamp, it, w, h)
            elif t == "image":
                data, _size = _decode_image(it.data, it.opacity)
                _place_stamp(page, _image_stamp(data), it, it.w, it.h)
            elif t in ("highlight", "underline", "strike"):
                _markup(page, it)
            elif t == "note":
                annot = page.add_text_annot(fitz.Point(it.x, it.y) * page.derotation_matrix, it.text or " ",
                                            icon="Comment")
                annot.set_colors(stroke=parse_color(it.color or "#ffc107"))
                annot.update()
            elif t == "link":
                rect = _unrot(page, [it.x, it.y, it.x + it.w, it.y + it.h])
                if it.url:
                    url = it.url if re.match(r"^(https?|mailto|tel):", it.url, re.I) else "https://" + it.url
                    page.insert_link({"kind": fitz.LINK_URI, "from": rect, "uri": url})
                elif it.target_page:
                    page.insert_link({"kind": fitz.LINK_GOTO, "from": rect,
                                      "page": max(0, min(doc.page_count - 1, it.target_page - 1)),
                                      "to": fitz.Point(0, 0)})
            elif t == "field":
                _add_field(page, it, used_names)
    return stats


@op("edit_apply", options=EditOptions)
def edit_apply(ctx: Context, inp: Input, o: EditOptions) -> list[Output]:
    doc = open_pdf(inp)
    stats = apply_edits(doc, o.items, ctx.progress)
    name = o.output_name or f"{inp.stem}_edited.pdf"
    if not name.lower().endswith(".pdf"):
        name += ".pdf"
    out = ctx.save_pdf(doc, name, garbage=3)
    out.meta.update({k: v for k, v in stats.items() if v})
    return [out]


class FindReplaceOptions(Options):
    pairs: list[dict] = Field(min_length=1)  # [{"find": "...", "replace": "..."}]
    match_case: bool = False
    whole_word: bool = False


@op("find_replace", options=FindReplaceOptions)
def find_replace_op(ctx: Context, inp: Input, o: FindReplaceOptions) -> list[Output]:
    doc = open_pdf(inp)
    total = 0
    for k, pair in enumerate(o.pairs):
        ctx.progress(k / len(o.pairs), "Replacing text")
        total += find_replace(doc, str(pair.get("find", "")), str(pair.get("replace", "")), o.match_case,
                              o.whole_word)
    if total == 0:
        raise UserError("The text was not found in the document.")
    out = ctx.save_pdf(doc, f"{inp.stem}_replaced.pdf", garbage=3)
    out.meta["replaced"] = total
    return [out]


class FillOptions(Options):
    values: dict[str, str | bool | list[str]] = {}
    flatten: bool = False


@op("fill_form", options=FillOptions)
def fill_form(ctx: Context, inp: Input, o: FillOptions) -> list[Output]:
    doc = open_pdf(inp)
    if not doc.is_form_pdf:
        raise UserError("This PDF has no fillable form fields. Use the editor to add fields.")
    for name, value in o.values.items():
        _set_field_value(doc, EditItem(type="field_value", name=name, value=value))
    if o.flatten:
        doc.bake(annots=False, widgets=True)
    return [ctx.save_pdf(doc, f"{inp.stem}_filled.pdf", garbage=3)]
