"""Split documents: by pages, ranges, every N, bookmarks, size, text, and two-page scans."""
from __future__ import annotations

import io
import re
from typing import Literal

import pymupdf as fitz
from pydantic import Field

from .common import Context, Input, Output, UserError, copy_pages, open_pdf, parse_page_groups, parse_pages, rebuild
from .registry import Options, op


class SplitOptions(Options):
    mode: Literal["every_page", "after_pages", "ranges", "every_n", "odd_even", "bookmarks", "size", "text"] = \
        "every_page"
    pages: str = ""  # after_pages: split after these pages / ranges: "1-3, 4-8"
    n: int = Field(2, ge=1)
    bookmark_level: int = Field(1, ge=1, le=10)
    bookmark_match: str = ""  # optional regex filter on bookmark titles
    max_mb: float = Field(5.0, gt=0)
    # text mode: split when the text inside `area` changes, or before pages matching `pattern`
    area: list[float] | None = None  # [x0, y0, x1, y1] in visual page coordinates of the first page
    pattern: str = ""
    name_by_text: bool = True


def _slug(text: str, fallback: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"[\x00-\x1f<>:\"/\\|?*]", "_", text)[:80].strip(" ._")
    return text or fallback


def _write_groups(ctx: Context, doc: fitz.Document, inp: Input, groups: list[tuple[list[int], str]],
                  keep_toc: bool = True) -> list[Output]:
    outs = []
    toc = doc.get_toc(simple=True) if keep_toc else []
    for k, (pages, label) in enumerate(groups):
        ctx.progress(k / max(len(groups), 1), f"Writing part {k + 1} of {len(groups)}")
        part = copy_pages(doc, pages)
        index: dict[int, int] = {}
        for k, p in enumerate(pages):
            index.setdefault(p, k)
        sub_toc, prev = [], 0
        for lvl, title, pno in toc:
            if pno - 1 in index:
                lvl = min(lvl, prev + 1) if sub_toc else 1
                sub_toc.append([lvl, title, index[pno - 1] + 1])
                prev = lvl
        if sub_toc:
            part.set_toc(sub_toc)
        outs.append(ctx.save_pdf(part, f"{label}.pdf", garbage=3))
    return outs


def _range_label(stem: str, pages: list[int]) -> str:
    a, b = pages[0] + 1, pages[-1] + 1
    return f"{stem}_{a}" if a == b else f"{stem}_{a}-{b}"


@op("split", options=SplitOptions)
def split(ctx: Context, inp: Input, o: SplitOptions) -> list[Output]:
    doc = open_pdf(inp)
    n = doc.page_count
    stem = inp.stem
    groups: list[list[int]]

    if o.mode == "every_page":
        groups = [[i] for i in range(n)]
    elif o.mode == "after_pages":
        cuts = sorted({p + 1 for p in parse_pages(o.pages, n)} - {n})
        bounds = [0, *cuts, n]
        groups = [list(range(bounds[i], bounds[i + 1])) for i in range(len(bounds) - 1)]
    elif o.mode == "ranges":
        groups = parse_page_groups(o.pages, n)
    elif o.mode == "every_n":
        groups = [list(range(i, min(i + o.n, n))) for i in range(0, n, o.n)]
    elif o.mode == "odd_even":
        return _write_groups(ctx, doc, inp, [(list(range(0, n, 2)), f"{stem}_odd"),
                                             (list(range(1, n, 2)), f"{stem}_even")] if n > 1
                             else [(list(range(0, n, 2)), f"{stem}_odd")])
    elif o.mode == "bookmarks":
        return _split_bookmarks(ctx, doc, inp, o)
    elif o.mode == "size":
        return _split_size(ctx, doc, inp, o)
    else:
        return _split_text(ctx, doc, inp, o)
    groups = [g for g in groups if g]
    return _write_groups(ctx, doc, inp, [(g, _range_label(stem, g)) for g in groups])


def _split_bookmarks(ctx: Context, doc: fitz.Document, inp: Input, o: SplitOptions) -> list[Output]:
    toc = doc.get_toc(simple=True)
    if not toc:
        raise UserError("This document has no bookmarks to split by.")
    rx = re.compile(o.bookmark_match, re.I) if o.bookmark_match else None
    starts: list[tuple[int, str]] = []
    for lvl, title, pno in toc:
        if lvl == o.bookmark_level and pno >= 1 and (rx is None or rx.search(title)):
            if not starts or starts[-1][0] != pno - 1:
                starts.append((pno - 1, title))
    if not starts:
        raise UserError(f"No level-{o.bookmark_level} bookmarks match. Try another level.")
    groups = []
    if starts[0][0] > 0:
        groups.append((list(range(0, starts[0][0])), f"{inp.stem}_front"))
    for i, (start, title) in enumerate(starts):
        end = starts[i + 1][0] if i + 1 < len(starts) else doc.page_count
        if end > start:
            groups.append((list(range(start, end)), _slug(title, f"{inp.stem}_{i + 1}")))
    return _write_groups(ctx, doc, inp, groups)


def _size_of(doc: fitz.Document, first: int, last: int) -> int:
    """Real saved size of pages first..last (inclusive) as a standalone PDF, saved like the final parts."""
    part = fitz.open()
    part.insert_pdf(doc, from_page=first, to_page=last, links=0, annots=1, widgets=1 if doc.is_form_pdf else 0)
    return len(part.tobytes(garbage=3, deflate=True))


def _split_size(ctx: Context, doc: fitz.Document, inp: Input, o: SplitOptions) -> list[Output]:
    """Greedy largest parts under the limit, found by galloping then binary search on real sizes.

    Per-page estimates are unreliable (shared fonts and images count once per part), so only real
    measurements are used. The search starts from the previous part's length, so similar parts need
    only a couple of measurements each.
    """
    limit = int(o.max_mb * 1024 * 1024)
    n = doc.page_count
    groups: list[list[int]] = []
    oversized = 0
    start, guess = 0, 1
    while start < n:
        ctx.progress(start / n * 0.8, f"Planning parts (page {start + 1} of {n})")
        ok, too_big = start - 1, None  # ok: last end known to fit (start - 1 = nothing yet)
        cand = min(n - 1, start + guess - 1)
        while True:
            if _size_of(doc, start, cand) <= limit:
                ok = cand
                if cand == n - 1:
                    break
                cand = min(n - 1, start + 2 * (cand - start + 1) - 1)
            else:
                too_big = cand
                break
        if too_big is not None:
            lo = ok
            while too_big - lo > 1:
                mid = (lo + too_big) // 2
                if mid < start:
                    break
                if _size_of(doc, start, mid) <= limit:
                    lo = mid
                else:
                    too_big = mid
            ok = lo
        if ok < start:  # even one page is over the limit: it becomes a part of its own
            ok = start
            oversized += 1
        groups.append(list(range(start, ok + 1)))
        guess = max(1, ok - start + 1)
        start = ok + 1
    outs = _write_groups(ctx, doc, inp, [(g, _range_label(inp.stem, g)) for g in groups])
    if oversized:
        for out in outs:
            out.meta["warning"] = (f"{oversized} single page(s) are larger than {o.max_mb:g} MB on their own "
                                   "and could not be split further.")
    return outs


def _split_text(ctx: Context, doc: fitz.Document, inp: Input, o: SplitOptions) -> list[Output]:
    n = doc.page_count
    groups: list[tuple[list[int], str]] = []
    if o.area:
        if len(o.area) != 4:
            raise UserError("Select an area on the page.")
        values = []
        for i in range(n):
            ctx.progress(i / n * 0.5, "Reading text")
            page = doc[i]
            clip = fitz.Rect(o.area) * page.derotation_matrix
            values.append(re.sub(r"\s+", " ", page.get_text("text", clip=clip)).strip())
        if not any(values):
            raise UserError("No text was found inside the selected area on any page.")
        cur, label = [], ""
        for i, v in enumerate(values):
            if cur and v and v != label:
                groups.append((cur, label))
                cur = []
            if v and not cur:
                label = v
            if not label and v:
                label = v
            cur.append(i)
        if cur:
            groups.append((cur, label))
    elif o.pattern:
        try:
            rx = re.compile(o.pattern, re.I)
        except re.error as exc:
            raise UserError(f"Invalid search pattern: {exc}") from exc
        cur, label = [], ""
        for i in range(n):
            ctx.progress(i / n * 0.5, "Searching text")
            text = doc[i].get_text("text")
            m = rx.search(text)
            if m and cur:
                groups.append((cur, label))
                cur = []
            if m and not cur:
                label = m.group(0)
            cur.append(i)
        if cur:
            groups.append((cur, label))
        if len(groups) == 1 and not rx.search(doc[0].get_text("text")) and not label:
            raise UserError("The text was not found in the document.")
    else:
        raise UserError("Select an area or enter the text to split by.")
    named = []
    for k, (pages, label) in enumerate(groups):
        fallback = _range_label(inp.stem, pages)
        named.append((pages, _slug(label, fallback) if o.name_by_text and label else fallback))
    return _write_groups(ctx, doc, inp, named)


# ---------------------------------------------------------------------------
# Split two-page scans
# ---------------------------------------------------------------------------

class SplitHalfOptions(Options):
    direction: Literal["vertical", "horizontal"] = "vertical"  # vertical: left|right halves
    pages: str = "all"  # pages to split; others are kept as-is
    right_to_left: bool = False
    skip_first: bool = False
    skip_last: bool = False
    ratio: float = Field(0.5, gt=0.05, lt=0.95)


@op("split_half", options=SplitHalfOptions)
def split_half(ctx: Context, inp: Input, o: SplitHalfOptions) -> list[Output]:
    doc = open_pdf(inp)
    n = doc.page_count
    todo = set(parse_pages(o.pages, n))
    if o.skip_first:
        todo.discard(0)
    if o.skip_last:
        todo.discard(n - 1)
    def draw(out: fitz.Document, i: int) -> None:
        ctx.progress(i / n, "Splitting pages")
        page = doc[i]
        vis = page.rect  # visual (rotated) page rectangle
        if o.direction == "vertical":
            cut = vis.width * o.ratio
            halves = [fitz.Rect(0, 0, cut, vis.height), fitz.Rect(cut, 0, vis.width, vis.height)]
        else:
            cut = vis.height * o.ratio
            halves = [fitz.Rect(0, 0, vis.width, cut), fitz.Rect(0, cut, vis.width, vis.height)]
        if o.right_to_left and o.direction == "vertical":
            halves.reverse()
        for h in halves:
            new = out.new_page(width=h.width, height=h.height)
            # show_pdf_page applies the source rotation; clip is in unrotated source coordinates.
            new.show_pdf_page(new.rect, doc, i, clip=h * page.derotation_matrix)

    out = rebuild(doc, todo, draw)
    return [ctx.save_pdf(out, f"{inp.stem}_split.pdf", garbage=3)]
