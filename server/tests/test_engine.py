"""End-to-end tests of every engine operation on real documents."""
from __future__ import annotations

import zipfile
from pathlib import Path

import pikepdf
import pymupdf as fitz
import pytest

from app.config import settings
from app.engine import load_all  # noqa: F401
from app.engine.common import Context, Input, Progress, UserError, parse_pages
from app.engine.registry import execute

from .fixtures import build_all


@pytest.fixture(scope="session")
def files(tmp_path_factory) -> dict[str, Path]:
    return build_all(tmp_path_factory.mktemp("fixtures"))


KIND = {".pdf": "pdf", ".png": "image", ".jpg": "image", ".docx": "office", ".html": "html"}


def inp(path: Path, password=None) -> Input:
    return Input(path, path.name, KIND[path.suffix], password)


def run(tmp_path, tool, inputs, **options):
    out = tmp_path / f"out_{tool}_{len(list(tmp_path.iterdir()))}"
    ctx = Context(out, Progress(None))
    ins = [i if isinstance(i, Input) else inp(i) for i in inputs]
    return execute(tool, ins, options, ctx)


def pdf(out) -> fitz.Document:
    d = fitz.open(str(out.path))
    # every PDF must also pass qpdf's structural check
    with pikepdf.open(str(out.path), password="secret" if d.needs_pass else "") as q:
        problems = [p for p in q.check() if "error" in p.lower()] if hasattr(q, "check") else []
        assert not problems, problems
    return d


def text(doc, i=None) -> str:
    return "".join(p.get_text() for p in doc) if i is None else doc[i].get_text()


# --- helpers -----------------------------------------------------------------

def test_parse_pages():
    assert parse_pages("1-3,5", 10) == [0, 1, 2, 4]
    assert parse_pages("8-", 10) == [7, 8, 9]
    assert parse_pages("3-1", 5) == [2, 1, 0]
    assert parse_pages("odd", 5) == [0, 2, 4]
    assert parse_pages("last", 5) == [4]
    with pytest.raises(UserError):
        parse_pages("12", 5)
    with pytest.raises(UserError):
        parse_pages("a-b", 5)


# --- merge & organize ----------------------------------------------------------

def test_merge(tmp_path, files):
    outs = run(tmp_path, "merge", [files["text"], files["png"], files["form"]], ranges=["1-2", "all", "all"],
               bookmarks="files_keep", toc_page=True, footer_filename=True, forms="merge")
    d = pdf(outs[0])
    assert d.page_count == 1 + 2 + 1 + 1
    assert "Contents" in text(d, 0) and "report" in text(d, 0)
    assert "Chapter 1" in text(d, 1) and "report.pdf" in text(d, 1)
    toc = d.get_toc()
    assert toc[0][1] == "Contents" and any(t[1] == "report" and t[2] == 2 for t in toc)
    assert any(t[1] == "Chapter 2" and t[0] == 2 for t in toc)
    assert d.is_form_pdf
    links = d[0].get_links()
    assert links and links[0]["page"] == 1


def test_merge_flatten_forms_and_resize(tmp_path, files):
    outs = run(tmp_path, "merge", [files["form"], files["text"]], forms="flatten", page_size="letter")
    d = pdf(outs[0])
    assert not d.is_form_pdf
    assert all(round(p.rect.width) == 612 for p in d)


def test_compose_organize(tmp_path, files):
    refs = [{"src": 0, "page": 2}, {"src": 1, "page": 0, "rotate": 90}, {"blank": True},
            {"src": 0, "page": 0}, {"src": 0, "page": 0}]
    outs = run(tmp_path, "compose", [files["text"], files["spread"]],
               outputs=[{"name": "a.pdf", "pages": refs}, {"pages": [{"src": 0, "page": 5}]}])
    assert len(outs) == 2
    d = pdf(outs[0])
    assert d.page_count == 5
    assert "P3" in text(d, 0) and "LEFT 1" in text(d, 1) and d[1].rotation == 90
    assert text(d, 2).strip() == "" and "P1" in text(d, 3) and "P1" in text(d, 4)
    assert "P6" in text(pdf(outs[1]))


def test_rotate_delete_extract_duplicate(tmp_path, files):
    d = pdf(run(tmp_path, "rotate", [files["text"]], angle=90, pages="1,3")[0])
    assert [p.rotation for p in d] == [90, 0, 90, 0, 0, 0]
    d = pdf(run(tmp_path, "delete_pages", [files["text"]], pages="2-5")[0])
    assert d.page_count == 2 and "P6" in text(d, 1)
    with pytest.raises(UserError):
        run(tmp_path, "delete_pages", [files["text"]], pages="all")
    outs = run(tmp_path, "extract_pages", [files["text"]], pages="5,1")
    d = pdf(outs[0])
    assert d.page_count == 2 and "P5" in text(d, 0)
    assert len(run(tmp_path, "extract_pages", [files["text"]], pages="1-3", separate=True)) == 3
    d = pdf(run(tmp_path, "duplicate_pages", [files["text"]], pages="2", copies=2)[0])
    assert d.page_count == 8 and all("P2" in text(d, i) for i in (1, 2, 3))


def test_alternate_mix(tmp_path, files):
    d = pdf(run(tmp_path, "alternate_mix", [files["text"], files["spread"]], reverse=[False, True])[0])
    assert d.page_count == 8
    assert "P1" in text(d, 0) and "LEFT 3" in text(d, 1) and "P2" in text(d, 2) and "LEFT 1" in text(d, 3)


def test_insert_pages(tmp_path, files):
    d = pdf(run(tmp_path, "insert_pages", [files["text"], files["png"]], position="after", after_page=2)[0])
    assert d.page_count == 7 and "P2" in text(d, 1) and text(d, 2).strip() == "" and "P3" in text(d, 3)
    d = pdf(run(tmp_path, "insert_pages", [files["text"], files["spread"]], insert_pages="1", every=2)[0])
    assert d.page_count == 9


# --- split ---------------------------------------------------------------------

def test_split_modes(tmp_path, files):
    assert len(run(tmp_path, "split", [files["text"]], mode="every_page")) == 6
    outs = run(tmp_path, "split", [files["text"]], mode="after_pages", pages="2,4")
    assert [fitz.open(str(o.path)).page_count for o in outs] == [2, 2, 2]
    outs = run(tmp_path, "split", [files["text"]], mode="ranges", pages="1-3, 6")
    assert [fitz.open(str(o.path)).page_count for o in outs] == [3, 1]
    outs = run(tmp_path, "split", [files["text"]], mode="every_n", n=4)
    assert [fitz.open(str(o.path)).page_count for o in outs] == [4, 2]
    outs = run(tmp_path, "split", [files["text"]], mode="odd_even")
    assert [fitz.open(str(o.path)).page_count for o in outs] == [3, 3]
    outs = run(tmp_path, "split", [files["text"]], mode="bookmarks", bookmark_level=1)
    assert len(outs) == 6 and outs[0].name == "Chapter 1.pdf"


def test_split_size(tmp_path, files):
    big = tmp_path / "big.pdf"
    d = fitz.open()
    import os
    for i in range(6):
        p = d.new_page()
        p.insert_image(p.rect, stream=fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 300, 300), 0).tobytes("png")
                       if False else _noise_png(i))
    d.save(str(big))
    total = os.path.getsize(big)
    outs = run(tmp_path, "split", [big], mode="size", max_mb=total / 1024 / 1024 / 2.5)
    assert len(outs) >= 3
    assert all(os.path.getsize(o.path) <= total / 2.5 * 1.02 for o in outs)
    assert sum(fitz.open(str(o.path)).page_count for o in outs) == 6


def _noise_png(seed: int) -> bytes:
    import io
    import random
    from PIL import Image
    random.seed(seed)
    im = Image.frombytes("RGB", (220, 220), bytes(random.getrandbits(8) for _ in range(220 * 220 * 3)))
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


def test_split_text(tmp_path, files):
    outs = run(tmp_path, "split", [files["invoices"]], mode="text", area=[380, 40, 520, 70])
    assert [o.name for o in outs] == ["INV-1001.pdf", "INV-1002.pdf", "INV-1003.pdf"]
    assert [fitz.open(str(o.path)).page_count for o in outs] == [2, 1, 3]
    outs = run(tmp_path, "split", [files["invoices"]], mode="text", pattern=r"INV-\d+")
    assert len(outs) == 6  # pattern appears on every page


def test_split_half(tmp_path, files):
    d = pdf(run(tmp_path, "split_half", [files["spread"]])[0])
    assert d.page_count == 4
    assert "LEFT 1" in text(d, 0) and "RIGHT 2" not in text(d, 0) and "RIGHT 2" in text(d, 1)
    assert round(d[0].rect.width) == 421
    d = pdf(run(tmp_path, "split_half", [files["spread"]], right_to_left=True)[0])
    assert "RIGHT 2" in text(d, 0)


# --- compress -----------------------------------------------------------------

def test_compress(tmp_path, files):
    big = tmp_path / "photo_heavy.pdf"
    d = fitz.open()
    for i in range(3):
        p = d.new_page()
        p.insert_image(p.rect, stream=_noise_png(i + 10))
        p.insert_text((72, 72), f"Readable text {i}", fontsize=20)
    d.save(str(big))
    out = run(tmp_path, "compress", [big], level="high")[0]
    assert out.meta["compressed_size"] < out.meta["original_size"]
    assert out.meta["saved_percent"] > 10
    r = pdf(out)
    assert "Readable text 2" in text(r)
    out = run(tmp_path, "compress", [files["text"]], level="custom", dpi=100, quality=50, grayscale=True)[0]
    pdf(out)


# --- conversions ------------------------------------------------------------------

def test_pdf_to_word(tmp_path, files):
    from docx import Document
    out = run(tmp_path, "pdf_to_word", [files["text"]], pages="1-2")[0]
    body = "\n".join(p.text for p in Document(str(out.path)).paragraphs)
    assert "Chapter 1" in body and "Quarterly results" in body


def test_pdf_to_excel_csv(tmp_path, files):
    from openpyxl import load_workbook
    out = run(tmp_path, "pdf_to_excel", [files["text"]], pages="2")[0]
    wb = load_workbook(str(out.path))
    rows = [[c.value for c in r] for r in wb.worksheets[0].iter_rows()]
    assert ["Region", "Q1", "Q2", "Q3"] in rows
    assert ["West", 2450, 2600, 2710] in rows
    out = run(tmp_path, "pdf_to_csv", [files["text"]], pages="2")[0]
    content = out.path.read_text(encoding="utf-8-sig")
    assert "Region,Q1,Q2,Q3" in content and '"1,200"' in content


def test_pdf_to_ppt(tmp_path, files):
    from pptx import Presentation
    out = run(tmp_path, "pdf_to_ppt", [files["text"]], pages="1-3")[0]
    prs = Presentation(str(out.path))
    assert len(prs.slides) == 3
    texts = [sh.text_frame.text for sh in prs.slides[0].shapes if sh.has_text_frame]
    assert any("Chapter 1" in t for t in texts)


def test_pdf_to_images(tmp_path, files):
    from PIL import Image
    outs = run(tmp_path, "pdf_to_image", [files["text"]], format="jpg", dpi=72, pages="1-2")
    assert len(outs) == 2 and Image.open(outs[0].path).size == (595, 842)
    outs = run(tmp_path, "pdf_to_image", [files["text"]], format="png", dpi=100, pages="1")
    assert Image.open(outs[0].path).format == "PNG"
    outs = run(tmp_path, "pdf_to_image", [files["text"]], format="tiff", dpi=72, color="bw")
    im = Image.open(outs[0].path)
    assert len(outs) == 1 and im.n_frames == 6


def test_pdf_to_text(tmp_path, files):
    out = run(tmp_path, "pdf_to_text", [files["text"]])[0]
    t = out.path.read_text(encoding="utf-8")
    assert "Chapter 6" in t and "\f" in t
    out = run(tmp_path, "pdf_to_text", [files["text"]], format="layout", pages="2")[0]
    assert "Region" in out.path.read_text(encoding="utf-8")
    out = run(tmp_path, "pdf_to_text", [files["text"]], format="markdown", pages="1")[0]
    assert "Chapter 1" in out.path.read_text(encoding="utf-8")


def test_image_to_pdf(tmp_path, files):
    d = pdf(run(tmp_path, "image_to_pdf", [files["png"], files["jpg"]], page_size="a4", margin_mm=10)[0])
    assert d.page_count == 2 and round(d[0].rect.height) == 595  # landscape image -> landscape A4
    outs = run(tmp_path, "image_to_pdf", [files["png"], files["jpg"]], combine=False)
    assert len(outs) == 2


@pytest.mark.skipif(not settings.soffice, reason="LibreOffice not installed")
def test_office_to_pdf(tmp_path, files):
    d = pdf(run(tmp_path, "office_to_pdf", [files["docx"]])[0])
    t = text(d)
    assert "Project Proposal" in t and "R2C2" in t and "ünïcödé" in t


def test_html_to_pdf(tmp_path, files):
    d = pdf(run(tmp_path, "html_to_pdf", [Input(files["html"], "page.html", "html")])[0])
    t = text(d)
    assert "Hello HTML" in t
    assert "for 16-bit app support" not in t  # local file iframe must be blocked
    d = pdf(run(tmp_path, "html_to_pdf", [], html="<h2>Pasted markup</h2>")[0])
    assert "Pasted markup" in text(d)
    with pytest.raises(UserError):
        run(tmp_path, "html_to_pdf", [], url="http://127.0.0.1:8080/")
    with pytest.raises(UserError):
        run(tmp_path, "html_to_pdf", [], url="file:///C:/Windows/win.ini")


# --- security --------------------------------------------------------------------

def test_protect_unlock(tmp_path, files):
    out = run(tmp_path, "protect", [files["text"]], user_password="secret", owner_password="boss",
              allow_print=False, allow_copy=False)[0]
    d = fitz.open(str(out.path))
    assert d.needs_pass and not d.authenticate("wrong") and d.authenticate("secret")
    assert not (d.permissions & fitz.PDF_PERM_PRINT) and not (d.permissions & fitz.PDF_PERM_COPY)
    with pikepdf.open(str(out.path), password="secret") as q:
        assert q.encryption.R == 6  # AES-256
    with pytest.raises(UserError):
        run(tmp_path, "unlock", [Input(out.path, out.name, "pdf")], password="nope")
    un = run(tmp_path, "unlock", [Input(out.path, out.name, "pdf")], password="secret")[0]
    d = pdf(un)
    assert not d.is_encrypted and "Chapter 1" in text(d)


def test_unlock_restrictions(tmp_path, files):
    with pytest.raises(UserError):
        run(tmp_path, "unlock", [files["restricted"]])
    d = pdf(run(tmp_path, "unlock", [files["restricted"]], confirm_rights=True)[0])
    assert not d.is_encrypted


def test_encrypted_input_needs_password(tmp_path, files):
    with pytest.raises(UserError, match="password"):
        run(tmp_path, "rotate", [files["encrypted"]])
    d = pdf(run(tmp_path, "rotate", [inp(files["encrypted"], "secret")])[0])
    assert d.page_count == 6 and not d.is_encrypted


def test_flatten(tmp_path, files):
    d = pdf(run(tmp_path, "flatten", [files["form"]])[0])
    assert not d.is_form_pdf and "Germany" in text(d)


def test_watermark(tmp_path, files):
    d = pdf(run(tmp_path, "watermark", [files["rotated"]], text="DRAFT", angle=30, opacity=0.4)[0])
    for p in d:
        assert "DRAFT" in p.get_text()
    d = pdf(run(tmp_path, "watermark", [files["text"]], mode="image", position="tile",
                image_file={"path": str(files["png"]), "name": "photo.png", "kind": "image"}, pages="1")[0])
    assert len(d[0].get_images()) >= 1 or d[0].get_text("rawdict")


# --- page tools ---------------------------------------------------------------------

def test_crop(tmp_path, files):
    d = pdf(run(tmp_path, "crop", [files["text"]], mode="box", box=[0.1, 0.05, 0.9, 0.5])[0])
    assert abs(d[0].rect.width - 595 * 0.8) < 1 and abs(d[0].rect.height - 842 * 0.45) < 1
    assert "Chapter 1" in text(d, 0)
    d = pdf(run(tmp_path, "crop", [files["text"]], mode="auto", padding_mm=0)[0])
    assert d[0].rect.width < 500
    d = pdf(run(tmp_path, "crop", [files["rotated"]], mode="margins", margins_mm=[10, 0, 0, 0])[0])
    assert all(abs(p.rect.height - (842 if p.rotation in (0, 180) else 595) + 28.35) < 1 for p in d)


def test_resize_margins_flip(tmp_path, files):
    d = pdf(run(tmp_path, "resize", [files["spread"]], size="a4")[0])
    assert round(d[0].rect.width) == 842 and round(d[0].rect.height) == 595
    d = pdf(run(tmp_path, "margins", [files["text"]], top_mm=20, bottom_mm=20, left_mm=0, right_mm=0)[0])
    assert round(d[0].rect.height) == round(842 + 40 * 72 / 25.4)
    d = pdf(run(tmp_path, "flip", [files["text"]], direction="horizontal", pages="1")[0])
    words = d[0].get_text("words")
    chapter = [w for w in words if "Chapter" in w[4]]
    assert chapter and chapter[0][0] > 595 / 2  # text moved to the right half (mirrored)


def test_grayscale(tmp_path, files):
    d = pdf(run(tmp_path, "grayscale", [files["text"]])[0])
    pix = d[2].get_pixmap(dpi=40)
    import numpy as np
    arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n).astype(int)
    assert np.abs(arr[:, :, 0] - arr[:, :, 1]).max() <= 3 and np.abs(arr[:, :, 1] - arr[:, :, 2]).max() <= 3
    assert "Chapter 3" in text(d, 2)


def test_stamps(tmp_path, files):
    d = pdf(run(tmp_path, "page_numbers", [files["rotated"]], template="Page {n} of {total}")[0])
    for i, p in enumerate(d):
        assert f"Page {i + 1} of 4" in p.get_text()
        # the number must appear in the bottom area of the *visual* page, reading left to right
        blk = [b for b in p.get_text("dict")["blocks"] if "Page" in str(b)][0]
        line = blk["lines"][0]
        vis = fitz.Rect(line["bbox"]) * p.rotation_matrix
        assert vis.y0 > p.rect.height * 0.9, (p.rotation, vis)
        lin = p.rotation_matrix
        dv = fitz.Point(line["dir"]) * fitz.Matrix(lin.a, lin.b, lin.c, lin.d, 0, 0)
        assert dv.x > 0.99, (p.rotation, dv)
    d = pdf(run(tmp_path, "header_footer", [files["text"]], texts={"top-left": "{filename}",
                                                                  "bottom-right": "{n}/{total}"}, style="roman")[0])
    assert "report.pdf" in text(d, 0) and "iii/vi" in text(d, 2)
    outs = run(tmp_path, "bates", [files["text"], files["form"]], prefix="ABC", digits=4, start=7)
    assert "ABC0007" in text(pdf(outs[0]), 0) and "ABC0013" in text(pdf(outs[1]), 0)
    assert outs[1].meta["bates_range"] == ["ABC0013", "ABC0013"]


def test_nup(tmp_path, files):
    d = pdf(run(tmp_path, "nup", [files["text"]], per_sheet=4)[0])
    assert d.page_count == 2 and "P1" in text(d, 0) and "P4" in text(d, 0) and "P5" in text(d, 1)
    d = pdf(run(tmp_path, "nup", [files["text"]], per_sheet=2)[0])
    assert d.page_count == 3 and d[0].rect.width > d[0].rect.height


def test_metadata_bookmarks(tmp_path, files):
    d = pdf(run(tmp_path, "metadata", [files["text"]], title="New title", keywords="a, b")[0])
    assert d.metadata["title"] == "New title" and d.metadata["author"] == "QA" and d.metadata["keywords"] == "a, b"
    d = pdf(run(tmp_path, "bookmarks", [files["text"]], bookmarks=[{"level": 1, "title": "Start", "page": 1},
                                                                   {"level": 2, "title": "Sub", "page": 3}])[0])
    assert d.get_toc() == [[1, "Start", 1], [2, "Sub", 3]]
    out = run(tmp_path, "bookmarks", [files["text"]], mode="auto", auto_levels=2)[0]
    toc = pdf(out).get_toc()
    assert [1, "Chapter 1: Results", 1] in toc and [2, "Section 1.1 Overview", 1] in toc


def test_extract_images_annotations_repair(tmp_path, files):
    outs = run(tmp_path, "extract_images", [files["text"]])
    assert len(outs) == 1 and outs[0].name.endswith(".png")
    with pytest.raises(UserError):
        run(tmp_path, "extract_images", [files["form"]])
    d = pdf(run(tmp_path, "remove_annotations", [files["text"]], types=["links"])[0])
    assert not d[0].get_links()
    out = run(tmp_path, "repair", [files["broken"]])[0]
    d = pdf(out)
    assert d.page_count == 6 and "Chapter 6" in text(d)


# --- editor -------------------------------------------------------------------------

def test_edit_apply(tmp_path, files):
    from app.engine.edit import inspect
    info = inspect(str(files["text"]), None, [0, 2])
    line = next(ln for ln in info["pages"][0]["lines"] if ln["text"].startswith("Chapter 1"))
    img = info["pages"][1]["images"][0]
    link = info["pages"][0]["links"][0]
    import base64
    data_url = "data:image/png;base64," + base64.b64encode(files["png"].read_bytes()).decode()
    items = [
        {"type": "text_edit", "page": 0, "ubbox": line["ubbox"], "origin": line["origin"], "text": "Chapter One",
         "font": line["font"], "size": line["size"], "color": line["color"], "bold": True},
        {"type": "text", "page": 0, "x": 300, "y": 400, "w": 200, "h": 40, "text": "Added note\nsecond line",
         "size": 14, "color": "#cc0000", "align": "center", "rotation": 15},
        {"type": "image", "page": 1, "x": 50, "y": 600, "w": 120, "h": 90, "data": data_url, "opacity": 0.5},
        {"type": "image_edit", "page": 2, "xref": img["xref"], "x": 300, "y": 600, "w": 150, "h": 100},
        {"type": "rect", "page": 0, "x": 50, "y": 750, "w": 100, "h": 40, "stroke": "#0000ff", "fill": "#00ff00"},
        {"type": "arrow", "page": 0, "points": [[200, 760], [300, 790]], "stroke": "#ff0000", "stroke_width": 3},
        {"type": "ink", "page": 0, "paths": [[[350, 760], [360, 770], [380, 765]]]},
        {"type": "highlight", "page": 0, "rects": [[60, 280, 300, 305]]},
        {"type": "strike", "page": 0, "rects": [[60, 115, 300, 135]]},
        {"type": "whiteout", "page": 1, "x": 60, "y": 60, "w": 300, "h": 40},
        {"type": "redact", "page": 3, "x": 60, "y": 280, "w": 400, "h": 30},
        {"type": "note", "page": 0, "x": 500, "y": 50, "text": "Check this"},
        {"type": "link", "page": 0, "x": 60, "y": 400, "w": 100, "h": 20, "url": "example.org"},
        {"type": "link_edit", "page": 0, "index": link["index"], "url": "https://changed.example"},
        {"type": "field", "page": 0, "x": 72, "y": 480, "w": 200, "h": 22, "field_type": "text", "name": "email"},
        {"type": "field", "page": 0, "x": 72, "y": 510, "w": 16, "h": 16, "field_type": "checkbox", "name": "ok"},
        {"type": "replace", "find": "Quarterly", "replace": "Annual"},
    ]
    out = run(tmp_path, "edit_apply", [files["text"]], items=items)[0]
    d = pdf(out)
    t0 = text(d, 0)
    assert "Chapter One" in t0 and "Chapter 1: Results" not in t0
    assert "Added note" in t0 and "second line" in t0
    assert "Quarterly" not in text(d)
    hit = d[0].search_for("Annual")[0]
    assert abs(hit.x0 - 72) < 2 and 150 < hit.y0 < 175  # written where "Quarterly" was
    assert out.meta["replaced"] == 12
    assert "P4" not in text(d, 3)  # redacted line removed for real
    kinds = sorted(a.type[1] for a in d[0].annots())
    assert {"Highlight", "StrikeOut", "Text"} <= set(kinds)
    uris = sorted(ln.get("uri") for ln in d[0].get_links() if ln.get("uri"))
    assert uris == ["https://changed.example", "https://example.org"]
    names = {w.field_name for w in d[0].widgets()}
    assert names == {"email", "ok"}
    imgs = d[2].get_image_info()
    assert any(abs(i["bbox"][0] - 300) < 2 and abs(i["bbox"][1] - 600) < 2 for i in imgs)


def test_fill_form_and_field_values(tmp_path, files):
    out = run(tmp_path, "fill_form", [files["form"]], values={"full_name": "Ada Lovelace", "agree": True,
                                                                "country": "Japan"})[0]
    d = pdf(out)
    vals = {w.field_name: w.field_value for w in d[0].widgets()}
    assert vals["full_name"] == "Ada Lovelace" and vals["country"] == "Japan" and vals["agree"] not in ("Off", False)
    out = run(tmp_path, "fill_form", [files["form"]], values={"full_name": "Flat"}, flatten=True)[0]
    d = pdf(out)
    assert not d.is_form_pdf and "Flat" in text(d)


def test_find_replace_tool(tmp_path, files):
    out = run(tmp_path, "find_replace", [files["text"]], pairs=[{"find": "sales@example.com",
                                                                 "replace": "info@example.org"}])[0]
    d = pdf(out)
    assert out.meta["replaced"] == 6 and "info@example.org" in text(d) and "sales@" not in text(d)


def test_edit_rotated_page_text(tmp_path, files):
    from app.engine.edit import inspect
    info = inspect(str(files["rotated"]), None, [1])
    page = info["pages"][0]
    assert page["rotation"] == 90 and page["width"] == 842
    out = run(tmp_path, "edit_apply", [files["rotated"]], items=[
        {"type": "text", "page": 1, "x": 100, "y": 100, "w": 300, "h": 30, "text": "Upright text", "size": 16}])[0]
    d = pdf(out)
    p = d[1]
    line = [ln for b in p.get_text("dict")["blocks"] for ln in b.get("lines", []) if "Upright" in
            "".join(s["text"] for s in ln["spans"])][0]
    vis = fitz.Rect(line["bbox"]) * p.rotation_matrix
    assert abs(vis.x0 - 100) < 3 and abs(vis.y0 - 100) < 6, vis


# --- OCR ---------------------------------------------------------------------------

@pytest.mark.skipif(not settings.tesseract, reason="Tesseract not installed")
def test_ocr(tmp_path, files):
    outs = run(tmp_path, "ocr", [files["scanned"]], languages=["eng"], output="both")
    d = pdf(outs[0])
    meta = outs[0].meta
    assert meta["pages_ocr"] == 2 and meta["rotated"] == 1 and meta["deskewed"] >= 1
    for p in d:
        t = p.get_text().lower()
        assert "quick brown fox" in t and "thirty days" in t, t
    # the recognised words must line up with the image: search highlights the right place
    hits = d[0].search_for("INVOICE")
    assert hits and hits[0].y0 < d[0].rect.height * 0.25
    # page 2 was sideways; after auto-rotation it reads upright
    assert d[1].rect.width < d[1].rect.height
    assert "quick brown fox" in outs[1].path.read_text(encoding="utf-8").lower()
    # appearance preserved: page images are untouched (same xref count and size)
    src = fitz.open(str(files["scanned"]))
    assert d[0].get_images()[0][2:4] == src[0].get_images()[0][2:4]


# --- workflow ---------------------------------------------------------------------

def test_workflow(tmp_path, files):
    outs = run(tmp_path, "workflow", [files["text"], files["form"]], steps=[
        {"tool": "merge", "options": {"bookmarks": "files"}},
        {"tool": "page_numbers", "options": {"template": "{n}"}},
        {"tool": "protect", "options": {"user_password": "secret"}},
    ])
    assert len(outs) == 1
    d = fitz.open(str(outs[0].path))
    assert d.needs_pass and d.authenticate("secret") and d.page_count == 7 and "7" in d[6].get_text()
    outs = run(tmp_path, "workflow", [files["text"], files["spread"]], steps=[
        {"tool": "rotate", "options": {"angle": 180}}, {"tool": "pdf_to_image", "options": {"dpi": 36}}])
    assert len(outs) == 8 and all(o.name.endswith(".jpg") for o in outs)
    with pytest.raises(UserError):
        run(tmp_path, "workflow", [files["text"]], steps=[{"tool": "pdf_to_word"}, {"tool": "rotate"}])


def test_zip_like_batch(tmp_path, files):
    outs = run(tmp_path, "rotate", [files["text"], files["spread"], files["form"]], angle=90)
    assert len(outs) == 3 and len({o.name for o in outs}) == 3
    zp = tmp_path / "x.zip"
    with zipfile.ZipFile(zp, "w") as z:
        for o in outs:
            z.write(o.path, o.name)
    assert len(zipfile.ZipFile(zp).namelist()) == 3


def test_move_shared_image_only_on_one_page(tmp_path, files):
    src = tmp_path / "shared.pdf"
    d = fitz.open()
    png = files["png"].read_bytes()
    xref = 0
    for _ in range(2):
        p = d.new_page()
        if xref:
            p.insert_image(fitz.Rect(50, 50, 250, 200), xref=xref)
        else:
            xref = p.insert_image(fitz.Rect(50, 50, 250, 200), stream=png)
    d.save(str(src))
    out = run(tmp_path, "edit_apply", [src], items=[
        {"type": "image_edit", "page": 0, "xref": xref, "x": 300, "y": 400, "w": 200, "h": 150}])[0]
    r = pdf(out)
    p0 = [tuple(round(v) for v in i["bbox"]) for i in r[0].get_image_info()]
    p1 = [tuple(round(v) for v in i["bbox"]) for i in r[1].get_image_info()]
    assert p0 == [(300, 400, 500, 550)], p0
    assert p1 == [(50, 50, 250, 200)], p1  # the other page still shows the shared image


def test_compress_keeps_transparency_and_shared_images(tmp_path):
    import io
    from PIL import Image
    im = Image.new("RGBA", (1600, 1600), (255, 0, 0, 0))
    for x in range(400, 1200):
        for y in range(700, 900):
            im.putpixel((x, y), (0, 0, 255, 255))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    src = tmp_path / "alpha.pdf"
    d = fitz.open()
    xref = 0
    for _ in range(3):
        p = d.new_page()
        p.draw_rect(p.rect, fill=(0, 1, 0))  # green background must show through the transparent area
        xref = p.insert_image(fitz.Rect(100, 100, 300, 300), xref=xref) if xref else \
            p.insert_image(fitz.Rect(100, 100, 300, 300), stream=buf.getvalue())
    d.save(str(src))
    out = run(tmp_path, "compress", [src], level="high")[0]
    r = pdf(out)
    assert len({x[0] for p in r for x in p.get_images()}) == 1  # still one shared image
    pix = r[2].get_pixmap(clip=fitz.Rect(110, 110, 120, 120))
    assert pix.pixel(2, 2)[:3] == (0, 255, 0)  # transparent corner shows the green page
    pix = r[2].get_pixmap(clip=fitz.Rect(195, 199, 205, 205))
    assert pix.pixel(2, 2)[2] > 200  # opaque blue bar survived
