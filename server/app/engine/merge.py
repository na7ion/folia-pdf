"""Merge PDFs and images into one document."""
from __future__ import annotations

from typing import Literal

import pymupdf as fitz

from .common import Context, Input, Output, UserError, copy_pages, draw_text_line, insert, open_as_pdf, paper_size, parse_pages, \
    pick_font, stem_of
from .registry import Options, op


class MergeOptions(Options):
    ranges: list[str] = []  # per input, e.g. ["all", "1-3", ...]
    bookmarks: Literal["none", "files", "keep", "files_keep"] = "files_keep"
    toc_page: bool = False
    footer_filename: bool = False
    forms: Literal["merge", "rename", "flatten", "discard"] = "merge"
    blank_if_odd: bool = False
    page_size: Literal["keep", "a4", "letter", "first"] = "keep"
    output_name: str | None = None


def _fit_page_size(doc: fitz.Document, size: tuple[float, float]) -> fitz.Document:
    """Return a copy of doc where every page is placed (scaled to fit, centred) on a page of the given size."""
    out = fitz.open()
    W, H = size
    for i, p in enumerate(doc):
        r = p.rect  # visual size
        w, h = (W, H) if (r.width <= r.height) == (W <= H) else (H, W)  # follow each page's orientation
        page = out.new_page(width=w, height=h)
        page.show_pdf_page(page.rect, doc, i, keep_proportion=True)
    return out


def _toc_pages(entries: list[tuple[str, int]], page_size: tuple[float, float]
               ) -> tuple[fitz.Document, list[tuple[int, fitz.Rect, int]]]:
    """Create table-of-contents pages listing (title, 1-based target page in the final document).

    Returns the pages and the links to add once they are part of the final document:
    (toc page index, clickable rect, 0-based target page).
    """
    doc = fitz.open()
    links: list[tuple[int, fitz.Rect, int]] = []
    w, h = page_size
    margin, line_h = 64, 22
    title_font, font = fitz.Font("hebo"), pick_font("helvetica", text="".join(t for t, _ in entries))
    per_page = int((h - 2 * margin - 60) // line_h)
    chunks = [entries[i:i + per_page] for i in range(0, len(entries), per_page)] or [[]]
    for c, chunk in enumerate(chunks):
        page = doc.new_page(width=w, height=h)
        y = margin + 20
        if c == 0:
            draw_text_line(page, "Contents", x=margin, y=y, font=title_font, size=20)
        y += 44
        for title, target in chunk:
            label = title if font.text_length(title, 11) < w - 2 * margin - 60 else title[:70] + "…"
            draw_text_line(page, label, x=margin, y=y, font=font, size=11)
            num = str(target)
            nw = font.text_length(num, 11)
            draw_text_line(page, num, x=w - margin - nw, y=y, font=font, size=11)
            tw = font.text_length(label, 11)
            page.draw_line((margin + tw + 6, y), (w - margin - nw - 6, y), color=(0.7, 0.7, 0.7), width=0.6,
                           dashes="[1 3] 0")
            links.append((c, fitz.Rect(margin, y - 13, w - margin, y + 5), target - 1))
            y += line_h
    return doc, links


@op("merge", options=MergeOptions, kinds=("pdf", "image"), min_inputs=1, per_file=False)
def merge(ctx: Context, inputs: list[Input], o: MergeOptions) -> list[Output]:
    out = fitz.open()
    file_marks: list[tuple[str, int, list]] = []  # (title, first page index, nested toc)
    target_size = None
    for k, inp in enumerate(inputs):
        ctx.progress(k / len(inputs) * 0.8, f"Adding {inp.name}")
        src = open_as_pdf(inp)
        spec = o.ranges[k] if k < len(o.ranges) else "all"
        pages = parse_pages(spec, src.page_count)
        if o.forms == "flatten":
            src.bake(annots=False, widgets=True)
        elif o.forms == "discard":
            for p in src:
                for w in list(p.widgets()):
                    p.delete_widget(w)
        if o.page_size != "keep":
            if target_size is None:
                target_size = (paper_size(o.page_size) if o.page_size != "first"
                               else (src[pages[0]].rect.width, src[pages[0]].rect.height))
            src = _fit_page_size(src, target_size)
        start = out.page_count
        # Map original page index -> new index for the kept bookmarks.
        new_index: dict[int, int] = {}
        for k, p in enumerate(pages):
            new_index.setdefault(p, start + k)
        piece = src if pages == list(range(src.page_count)) else copy_pages(src, pages)
        insert(out, piece, join_duplicates=1 if o.forms == "merge" else 0)
        nested = []
        if o.bookmarks in ("keep", "files_keep"):
            for lvl, title, pno, *_ in src.get_toc(simple=True):
                if pno - 1 in new_index:
                    nested.append([lvl, title, new_index[pno - 1] + 1])
        file_marks.append((stem_of(inp.name), start, nested))
        if o.footer_filename:
            font = pick_font(text=inp.name)
            for i in range(start, out.page_count):
                page = out[i]
                vis = page.rect
                label = inp.name
                tw = font.text_length(label, 8)
                draw_text_line(page, label, x=(vis.width - tw) / 2, y=vis.height - 14, font=font, size=8,
                               color=(0.25, 0.25, 0.25))
        if o.blank_if_odd and (out.page_count - start) % 2 == 1 and k < len(inputs) - 1:
            last = out[out.page_count - 1].rect
            out.new_page(width=last.width, height=last.height)

    if out.page_count == 0:
        raise UserError("Nothing to merge: no pages were selected.")

    toc: list[list] = []
    for title, start, nested in file_marks:
        if o.bookmarks in ("files", "files_keep"):
            toc.append([1, title, start + 1])
            toc.extend([lvl + 1, t, p] for lvl, t, p in nested)
        elif o.bookmarks == "keep":
            toc.extend(nested)

    if o.toc_page:
        size = (out[0].rect.width, out[0].rect.height) if out[0].rect.width < out[0].rect.height else (595, 842)
        n_toc = len(_toc_pages([(t, 1) for t, _, _ in file_marks], size)[0])
        toc_doc, toc_links = _toc_pages([(t, s + 1 + n_toc) for t, s, _ in file_marks], size)
        out.insert_pdf(toc_doc, start_at=0)
        for pno, rect, target in toc_links:
            out[pno].insert_link({"kind": fitz.LINK_GOTO, "from": rect, "page": target, "to": fitz.Point(0, 0)})
        toc = [[lvl, t, p + n_toc] for lvl, t, p in toc]
        toc.insert(0, [1, "Contents", 1])

    # A TOC must start at level 1 and never jump more than one level down.
    fixed, prev = [], 0
    for lvl, t, p in toc:
        lvl = max(1, min(lvl, prev + 1))
        fixed.append([lvl, t, p])
        prev = lvl
    if fixed:
        out.set_toc(fixed)
    ctx.progress(0.9, "Saving")
    name = o.output_name or (f"{stem_of(inputs[0].name)}_merged.pdf" if len(inputs) > 1
                             else f"{stem_of(inputs[0].name)}.pdf")
    if not name.lower().endswith(".pdf"):
        name += ".pdf"
    return [ctx.save_pdf(out, name, garbage=4)]
