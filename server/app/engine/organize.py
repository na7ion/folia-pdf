"""Page assembly: the visual organizer, extract/delete/rotate, alternate & mix, insert pages."""
from __future__ import annotations

from typing import Literal

import pymupdf as fitz
from pydantic import Field, field_validator

from .common import Context, Input, Output, UserError, assemble, copy_pages, open_as_pdf, parse_pages, stem_of
from .registry import Options, op


# ---------------------------------------------------------------------------
# Generic page composer (used by the visual Organize workspace)
# ---------------------------------------------------------------------------

class PageRef(Options):
    src: int | None = None  # index into inputs; None for a blank page
    page: int = 0  # 0-based page index in that source
    rotate: int = 0  # extra clockwise rotation
    blank: bool = False
    width: float | None = None
    height: float | None = None

    @field_validator("rotate")
    @classmethod
    def _rot(cls, v: int) -> int:
        if v % 90:
            raise ValueError("rotation must be a multiple of 90")
        return v % 360


class OutDoc(Options):
    name: str | None = None
    pages: list[PageRef] = Field(min_length=1)


class ComposeOptions(Options):
    outputs: list[OutDoc] = Field(min_length=1, max_length=50)


def build_document(sources: list[fitz.Document], refs: list[PageRef]) -> fitz.Document:
    pairs: list[tuple[int | None, int]] = []
    for ref in refs:
        if ref.blank or ref.src is None:
            pairs.append((None, 0))
            continue
        if ref.src < 0 or ref.src >= len(sources):
            raise UserError("A page refers to a file that is not part of this job.")
        if ref.page < 0 or ref.page >= sources[ref.src].page_count:
            raise UserError(f"Page {ref.page + 1} does not exist in one of the files.")
        pairs.append((ref.src, ref.page))
    out = assemble(sources, pairs)
    for k, ref in enumerate(refs):
        if ref.blank or ref.src is None:
            w, h = ref.width, ref.height
            if w and h:
                out[k].set_mediabox(fitz.Rect(0, 0, w, h))
        if ref.rotate:
            out[k].set_rotation((out[k].rotation + ref.rotate) % 360)
    return out


@op("compose", options=ComposeOptions, kinds=("pdf", "image"), per_file=False, pdf_to_pdf=False)
def compose(ctx: Context, inputs: list[Input], o: ComposeOptions) -> list[Output]:
    sources = [open_as_pdf(i) for i in inputs]
    outs = []
    for n, spec in enumerate(o.outputs):
        ctx.progress(n / len(o.outputs), "Assembling pages")
        doc = build_document(sources, spec.pages)
        name = spec.name or (f"{stem_of(inputs[0].name)}_organized.pdf" if len(o.outputs) == 1
                             else f"{stem_of(inputs[min(n, len(inputs) - 1)].name)}_{n + 1}.pdf")
        if not name.lower().endswith(".pdf"):
            name += ".pdf"
        outs.append(ctx.save_pdf(doc, name, garbage=3))
    return outs


# ---------------------------------------------------------------------------
# Simple single-file page tools
# ---------------------------------------------------------------------------

class RotateOptions(Options):
    angle: Literal[90, 180, 270] = 90
    pages: str = "all"


@op("rotate", options=RotateOptions)
def rotate(ctx: Context, inp: Input, o: RotateOptions) -> list[Output]:
    doc = open_as_pdf(inp)
    for i in set(parse_pages(o.pages, doc.page_count)):
        p = doc[i]
        p.set_rotation((p.rotation + o.angle) % 360)
    return [ctx.save_pdf(doc, f"{inp.stem}_rotated.pdf")]


class DeleteOptions(Options):
    pages: str


@op("delete_pages", options=DeleteOptions)
def delete_pages(ctx: Context, inp: Input, o: DeleteOptions) -> list[Output]:
    doc = open_as_pdf(inp)
    remove = sorted(set(parse_pages(o.pages, doc.page_count)))
    if len(remove) >= doc.page_count:
        raise UserError("You cannot delete every page of the document.")
    doc.delete_pages(remove)
    return [ctx.save_pdf(doc, f"{inp.stem}_edited.pdf", garbage=4)]


class ExtractOptions(Options):
    pages: str
    separate: bool = False  # one file per selected page


@op("extract_pages", options=ExtractOptions)
def extract_pages(ctx: Context, inp: Input, o: ExtractOptions) -> list[Output]:
    doc = open_as_pdf(inp)
    pages = parse_pages(o.pages, doc.page_count)
    if o.separate:
        outs = []
        for k, p in enumerate(pages):
            ctx.progress(k / len(pages), "Extracting pages")
            outs.append(ctx.save_pdf(copy_pages(doc, [p]), f"{inp.stem}_page_{p + 1}.pdf", garbage=3))
        return outs
    return [ctx.save_pdf(copy_pages(doc, pages), f"{inp.stem}_extracted.pdf", garbage=3)]


class DuplicateOptions(Options):
    pages: str = "all"
    copies: int = Field(1, ge=1, le=20)


@op("duplicate_pages", options=DuplicateOptions)
def duplicate_pages(ctx: Context, inp: Input, o: DuplicateOptions) -> list[Output]:
    doc = open_as_pdf(inp)
    selected = set(parse_pages(o.pages, doc.page_count))
    order: list[int] = []
    for i in range(doc.page_count):
        order.extend([i] * (1 + (o.copies if i in selected else 0)))
    doc.select(order)
    return [ctx.save_pdf(doc, f"{inp.stem}_duplicated.pdf", garbage=4)]


# ---------------------------------------------------------------------------
# Alternate & mix
# ---------------------------------------------------------------------------

class MixOptions(Options):
    reverse: list[bool] = []  # per input: take pages back to front (e.g. back-side scans)
    take: list[int] = []  # per input: pages taken per turn
    repeat_shorter: bool = False


@op("alternate_mix", options=MixOptions, kinds=("pdf", "image"), min_inputs=2, per_file=False, pdf_to_pdf=False)
def alternate_mix(ctx: Context, inputs: list[Input], o: MixOptions) -> list[Output]:
    docs = [open_as_pdf(i) for i in inputs]
    seqs = []
    for k, d in enumerate(docs):
        order = list(range(d.page_count))
        if k < len(o.reverse) and o.reverse[k]:
            order.reverse()
        seqs.append(order)
    takes = [max(1, o.take[k]) if k < len(o.take) else 1 for k in range(len(docs))]
    pos = [0] * len(docs)
    refs: list[tuple[int | None, int]] = []
    longest_rounds = max(-(-len(s) // t) for s, t in zip(seqs, takes))
    for _ in range(longest_rounds):
        for k, seq in enumerate(seqs):
            for _t in range(takes[k]):
                if pos[k] >= len(seq):
                    if not o.repeat_shorter:
                        break
                    pos[k] = 0
                refs.append((k, seq[pos[k]]))
                pos[k] += 1
    return [ctx.save_pdf(assemble(docs, refs), f"{stem_of(inputs[0].name)}_mixed.pdf", garbage=3)]


# ---------------------------------------------------------------------------
# Insert pages / add cover
# ---------------------------------------------------------------------------

class InsertOptions(Options):
    position: Literal["start", "end", "after"] = "start"
    after_page: int = 1
    insert_pages: str = "all"  # pages of the inserted file to use
    every: int = 0  # >0: insert after every N pages (e.g. separator sheets)


@op("insert_pages", options=InsertOptions, kinds=("pdf", "image"), min_inputs=2, max_inputs=2, per_file=False,
    pdf_to_pdf=False)
def insert_pages(ctx: Context, inputs: list[Input], o: InsertOptions) -> list[Output]:
    main, extra = open_as_pdf(inputs[0]), open_as_pdf(inputs[1])
    chosen = parse_pages(o.insert_pages, extra.page_count)
    n = main.page_count
    if o.every > 0:
        positions = list(range(o.every, n + 1, o.every))
    elif o.position == "start":
        positions = [0]
    elif o.position == "end":
        positions = [n]
    else:
        if not 1 <= o.after_page <= n:
            raise UserError(f"Page {o.after_page} does not exist (the document has {n} pages).")
        positions = [o.after_page]
    refs: list[tuple[int | None, int]] = []
    cursor = 0
    for pos in positions:
        refs.extend((0, p) for p in range(cursor, pos))
        refs.extend((1, p) for p in chosen)
        cursor = pos
    refs.extend((0, p) for p in range(cursor, n))
    return [ctx.save_pdf(assemble([main, extra], refs), f"{inputs[0].stem}_with_pages.pdf", garbage=3)]
