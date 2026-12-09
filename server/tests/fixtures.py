"""Generate realistic test documents."""
from __future__ import annotations

import io
from pathlib import Path

import pymupdf as fitz
from PIL import Image, ImageDraw, ImageFont

LOREM = ("Quarterly results improved across every region. Revenue grew while operating costs fell, "
         "and the board approved the new investment plan for the coming year.")


def make_png(path: Path, size=(400, 300), color=(30, 110, 200), text="IMG") -> Path:
    im = Image.new("RGB", size, color)
    d = ImageDraw.Draw(im)
    d.rectangle([20, 20, size[0] - 20, size[1] - 20], outline=(255, 255, 255), width=6)
    d.text((40, 40), text, fill=(255, 255, 255))
    im.save(path)
    return path


def text_pdf(path: Path) -> Path:
    doc = fitz.open()
    png = io.BytesIO()
    Image.new("RGB", (300, 200), (220, 60, 60)).save(png, "PNG")
    for i in range(6):
        p = doc.new_page(width=595, height=842)
        p.insert_text((72, 90), f"Chapter {i + 1}: Results", fontsize=22, fontname="hebo")
        p.insert_text((72, 130), f"Section {i + 1}.1 Overview", fontsize=15, fontname="hebo")
        p.insert_textbox(fitz.Rect(72, 150, 523, 260), LOREM + " " + LOREM, fontsize=11, fontname="helv")
        p.insert_text((72, 300), f"Contact: sales@example.com  Page marker P{i + 1}", fontsize=11)
        if i == 1:
            # a ruled table
            x0, y0, cw, rh = 72, 340, 110, 22
            data = [["Region", "Q1", "Q2", "Q3"], ["North", "1,200", "1,350", "1,500"],
                    ["South", "980", "1,010", "1,105"], ["West", "2,450", "2,600", "2,710"]]
            for r, row in enumerate(data):
                for c, val in enumerate(row):
                    rect = fitz.Rect(x0 + c * cw, y0 + r * rh, x0 + (c + 1) * cw, y0 + (r + 1) * rh)
                    p.draw_rect(rect, color=(0, 0, 0), width=0.7)
                    p.insert_text((rect.x0 + 4, rect.y1 - 6), val, fontsize=10,
                                  fontname="hebo" if r == 0 else "helv")
        if i == 2:
            p.insert_image(fitz.Rect(72, 340, 372, 540), stream=png.getvalue())
            p.draw_rect(fitz.Rect(400, 340, 520, 420), color=(0, 0.4, 0.8), fill=(0.9, 0.2, 0.2), width=2)
        if i == 0:
            p.insert_text((72, 700), "Visit website", fontsize=12, color=(0, 0, 1))
            p.insert_link({"kind": fitz.LINK_URI, "from": fitz.Rect(70, 688, 160, 704), "uri": "https://example.com"})
    doc[0].insert_link({"kind": fitz.LINK_GOTO, "from": fitz.Rect(70, 720, 160, 736), "page": 3,
                        "to": fitz.Point(0, 0)})
    doc.set_toc([[1, f"Chapter {i + 1}", i + 1] for i in range(6)])
    doc.set_metadata({"title": "Test Report", "author": "QA"})
    doc.save(str(path))
    return path


def form_pdf(path: Path) -> Path:
    doc = fitz.open()
    p = doc.new_page()
    p.insert_text((72, 80), "Application form", fontsize=18)
    for name, kind, rect, extra in [
        ("full_name", fitz.PDF_WIDGET_TYPE_TEXT, fitz.Rect(72, 100, 300, 122), {}),
        ("agree", fitz.PDF_WIDGET_TYPE_CHECKBOX, fitz.Rect(72, 140, 90, 158), {}),
        ("country", fitz.PDF_WIDGET_TYPE_COMBOBOX, fitz.Rect(72, 180, 250, 200),
         {"choice_values": ["Germany", "France", "Japan"]}),
    ]:
        w = fitz.Widget()
        w.field_name, w.field_type, w.rect = name, kind, rect
        for k, v in extra.items():
            setattr(w, k, v)
        if kind == fitz.PDF_WIDGET_TYPE_COMBOBOX:
            w.field_value = "Germany"
        p.add_widget(w)
    doc.save(str(path))
    return path


def rotated_pdf(path: Path) -> Path:
    doc = fitz.open()
    for rot in (0, 90, 180, 270):
        p = doc.new_page(width=595, height=842)
        p.insert_text((72, 100), f"Rotation {rot} page", fontsize=20)
        p.set_rotation(rot)
    doc.save(str(path))
    return path


def scanned_pdf(path: Path, skew: float = 3.0, rotate_page2: bool = True) -> Path:
    """Image-only PDF: text rendered to pixels, slightly skewed; page 2 is turned sideways."""
    src = fitz.open()
    for i in range(2):
        p = src.new_page(width=595, height=842)
        p.insert_text((72, 100), "INVOICE SUMMARY", fontsize=24, fontname="hebo")
        y = 150
        for line in ["The quick brown fox jumps over the lazy dog.", "Payment is due within thirty days.",
                     "Total amount payable 4,250 euros.", "Thank you for your business."]:
            p.insert_text((72, y), line, fontsize=16)
            y += 34
    out = fitz.open()
    for i, page in enumerate(src):
        pix = page.get_pixmap(dpi=200, colorspace=fitz.csGRAY)
        im = Image.frombytes("L", (pix.width, pix.height), pix.samples)
        im = im.rotate(skew, expand=False, fillcolor=255, resample=Image.BICUBIC)
        if i == 1 and rotate_page2:
            im = im.rotate(90, expand=True)
        buf = io.BytesIO()
        im.save(buf, "PNG")
        w, h = im.size[0] * 72 / 200, im.size[1] * 72 / 200
        np_ = out.new_page(width=w, height=h)
        np_.insert_image(np_.rect, stream=buf.getvalue())
    out.save(str(path))
    return path


def spread_pdf(path: Path) -> Path:
    doc = fitz.open()
    for s in range(2):
        p = doc.new_page(width=842, height=595)
        p.insert_text((80, 100), f"LEFT {s * 2 + 1}", fontsize=30)
        p.insert_text((500, 100), f"RIGHT {s * 2 + 2}", fontsize=30)
        p.draw_line((421, 0), (421, 595), color=(0.5, 0.5, 0.5))
    doc.save(str(path))
    return path


def invoices_pdf(path: Path) -> Path:
    doc = fitz.open()
    for inv, pages in (("INV-1001", 2), ("INV-1002", 1), ("INV-1003", 3)):
        for k in range(pages):
            p = doc.new_page()
            p.insert_text((400, 60), inv, fontsize=14)
            p.insert_text((72, 200), f"Invoice body page {k + 1}", fontsize=12)
    doc.save(str(path))
    return path


def encrypted_pdf(src: Path, path: Path, user="secret", owner="owner") -> Path:
    with fitz.open(str(src)) as d:
        d.save(str(path), encryption=fitz.PDF_ENCRYPT_AES_256, user_pw=user or None, owner_pw=owner,
               permissions=fitz.PDF_PERM_PRINT if not user else 4095)
    return path


def broken_pdf(src: Path, path: Path) -> Path:
    data = bytearray(src.read_bytes())
    idx = data.rfind(b"xref")
    if idx > 0:
        data[idx:idx + 40] = b"X" * 40  # destroy the cross-reference table
    data = data[:-200]  # and truncate the trailer
    path.write_bytes(bytes(data))
    return path


def docx_file(path: Path) -> Path:
    from docx import Document
    d = Document()
    d.add_heading("Project Proposal", 0)
    d.add_paragraph("This proposal describes the scope, timeline and budget.")
    t = d.add_table(rows=3, cols=3)
    t.style = "Table Grid"
    for r in range(3):
        for c in range(3):
            t.cell(r, c).text = f"R{r}C{c}"
    d.add_paragraph("Final paragraph with ünïcödé text.")
    d.save(str(path))
    return path


def html_file(path: Path) -> Path:
    path.write_text("<!doctype html><html><head><meta charset='utf-8'><style>h1{color:#0a6}"
                    "table{border-collapse:collapse}td{border:1px solid #333;padding:4px}</style></head>"
                    "<body><h1>Hello HTML</h1><p>Paragraph text for conversion.</p>"
                    "<table><tr><td>A</td><td>B</td></tr></table>"
                    "<iframe src='file:///C:/Windows/win.ini'></iframe>"
                    "<img src='http://127.0.0.1:1/secret.png'></body></html>", encoding="utf-8")
    return path


def build_all(d: Path) -> dict[str, Path]:
    d.mkdir(parents=True, exist_ok=True)
    f = {
        "text": text_pdf(d / "report.pdf"),
        "form": form_pdf(d / "form.pdf"),
        "rotated": rotated_pdf(d / "rotated.pdf"),
        "scanned": scanned_pdf(d / "scan.pdf"),
        "spread": spread_pdf(d / "spread.pdf"),
        "invoices": invoices_pdf(d / "invoices.pdf"),
        "png": make_png(d / "photo.png"),
        "docx": docx_file(d / "proposal.docx"),
        "html": html_file(d / "page.html"),
    }
    jpg = d / "photo.jpg"
    Image.open(f["png"]).convert("RGB").save(jpg, quality=90)
    f["jpg"] = jpg
    f["encrypted"] = encrypted_pdf(f["text"], d / "locked.pdf")
    f["restricted"] = encrypted_pdf(f["text"], d / "restricted.pdf", user="", owner="owner")
    f["broken"] = broken_pdf(f["text"], d / "broken.pdf")
    return f
