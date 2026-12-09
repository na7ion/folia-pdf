"""OCR: make scanned PDFs searchable while keeping the original page appearance.

Each page is rendered, recognised with Tesseract, and the recognised words are written back onto the
*original* page as invisible text (render mode 3) at their exact positions. Page images are never
re-encoded; deskewing is applied as a content-stream transform so no resampling happens either.
"""
from __future__ import annotations

import csv
import io
import math
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal

import pymupdf as fitz
from pydantic import Field, field_validator

from ..config import settings
from .common import Context, Input, Output, UserError, morph_for, open_as_pdf, parse_pages, pick_font
from .registry import Options, op

CJK = {"chi_sim", "chi_tra", "jpn", "kor", "chi_sim_vert", "chi_tra_vert", "jpn_vert"}
LANG_NAMES = {
    "eng": "English", "deu": "German", "fra": "French", "spa": "Spanish", "ita": "Italian", "por": "Portuguese",
    "nld": "Dutch", "pol": "Polish", "rus": "Russian", "ukr": "Ukrainian", "tur": "Turkish", "ara": "Arabic",
    "hin": "Hindi", "chi_sim": "Chinese (Simplified)", "chi_tra": "Chinese (Traditional)", "jpn": "Japanese",
    "kor": "Korean", "swe": "Swedish", "dan": "Danish", "nor": "Norwegian", "fin": "Finnish", "ces": "Czech",
    "ell": "Greek", "heb": "Hebrew", "vie": "Vietnamese", "tha": "Thai", "ind": "Indonesian", "ron": "Romanian",
    "hun": "Hungarian",
}


def tessdata_dir() -> Path | None:
    d = settings.tessdata_dir
    if d.exists() and any(d.glob("*.traineddata")):
        return d
    if settings.tesseract:
        cand = Path(settings.tesseract).parent / "tessdata"
        if cand.exists():
            return cand
    return None


def available_languages() -> list[dict]:
    d = tessdata_dir()
    if not settings.tesseract or not d:
        return []
    codes = sorted(p.stem for p in d.glob("*.traineddata") if p.stem != "osd")
    return [{"code": c, "name": LANG_NAMES.get(c, c)} for c in codes]


def _tess(args: list[str], timeout: int = 180) -> str:
    if not settings.tesseract:
        raise UserError("OCR is not available on this server (Tesseract is not installed).")
    env = dict(os.environ, OMP_THREAD_LIMIT="1")
    cmd = [settings.tesseract, *args]
    d = tessdata_dir()
    if d:
        cmd[1:1] = ["--tessdata-dir", str(d)]
    try:
        res = subprocess.run(cmd, capture_output=True, timeout=timeout, env=env, check=False,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired as exc:
        raise UserError("OCR took too long on one of the pages.") from exc
    if res.returncode != 0:
        err = res.stderr.decode("utf-8", "replace")
        if "Failed loading language" in err:
            raise UserError("One of the selected OCR languages is not installed.")
        raise RuntimeError("tesseract failed")
    return res.stdout.decode("utf-8", "replace")


def detect_rotation(png: Path) -> int:
    """Clockwise rotation (0/90/180/270) to apply to the page so text becomes upright."""
    try:
        out = _tess([str(png), "stdout", "--psm", "0", "-l", "osd"], timeout=60)
    except (RuntimeError, UserError):
        return 0
    rot = re.search(r"Rotate:\s*(\d+)", out)
    conf = re.search(r"Orientation confidence:\s*([\d.]+)", out)
    if rot and conf and float(conf.group(1)) >= 2.0:
        return int(rot.group(1)) % 360
    return 0


def detect_skew(pix: fitz.Pixmap) -> float:
    """Skew angle in degrees (positive = content is rotated counter-clockwise) using OpenCV."""
    import cv2
    import numpy as np

    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    gray = img[:, :, 0] if pix.n >= 1 else img
    small_scale = 1000 / max(gray.shape)
    if small_scale < 1:
        gray = cv2.resize(gray, None, fx=small_scale, fy=small_scale, interpolation=cv2.INTER_AREA)
    _, bw = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    # Smear text lines horizontally so each line becomes one blob, then measure the dominant line angle.
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (25, 1))
    lines = cv2.morphologyEx(bw, cv2.MORPH_CLOSE, kernel)
    contours, _ = cv2.findContours(lines, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    angles, weights = [], []
    for c in contours:
        (cx, cy), (w, h), a = cv2.minAreaRect(c)
        if w < h:
            w, h = h, w
            a = a - 90
        if w < 60 or h < 3 or w / max(h, 1) < 5:
            continue
        a = ((a + 45) % 90) - 45
        angles.append(a)
        weights.append(w)
    if len(angles) < 3:
        return 0.0
    order = np.argsort(angles)
    a_sorted, w_sorted = np.array(angles)[order], np.array(weights)[order]
    cum = np.cumsum(w_sorted)
    median = float(a_sorted[np.searchsorted(cum, cum[-1] / 2)])
    return -median if abs(median) <= 15 else 0.0


def _rotate_content(doc: fitz.Document, page: fitz.Page, degrees: float) -> None:
    """Rotate the page content about the page centre (counter-clockwise visual for positive degrees)."""
    from .pages import _wrap_page_contents

    mb = page.mediabox
    cx, cy = (mb.x0 + mb.x1) / 2, (mb.y0 + mb.y1) / 2
    a = math.radians(degrees)
    c, s = math.cos(a), math.sin(a)
    # PDF space has y up, so a positive angle here is counter-clockwise on screen.
    e = cx - c * cx + s * cy
    f = cy - s * cx - c * cy
    _wrap_page_contents(doc, page, f"q {c:.6f} {s:.6f} {-s:.6f} {c:.6f} {e:.4f} {f:.4f} cm".encode(), b"Q")


def parse_tsv(tsv: str) -> list[dict]:
    words = []
    reader = csv.reader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE)
    header = next(reader, None)
    if not header:
        return words
    for row in reader:
        if len(row) < 12 or row[0] != "5":
            continue
        text = row[11].strip()
        if not text:
            continue
        try:
            conf = float(row[10])
        except ValueError:
            conf = -1
        words.append({"block": int(row[2]), "par": int(row[3]), "line": int(row[4]), "left": int(row[6]),
                      "top": int(row[7]), "width": int(row[8]), "height": int(row[9]), "conf": conf,
                      "text": text})
    return words


def write_text_layer(page: fitz.Page, words: list[dict], scale: float, langs: list[str]) -> int:
    """Place recognised words as invisible text. Pixel coordinates are in the rendered (visual) page space."""
    if not words:
        return 0
    use_cjk = any(lang in CJK for lang in langs)
    all_text = " ".join(w["text"] for w in words)
    font = fitz.Font("cjk") if use_cjk else pick_font("helvetica", text=all_text)
    # Line metrics give a consistent baseline and size for every word on a line.
    lines: dict[tuple, list[dict]] = {}
    for w in words:
        lines.setdefault((w["block"], w["par"], w["line"]), []).append(w)
    tw = fitz.TextWriter(page.rect)
    count = 0
    for ws in lines.values():
        tops = [w["top"] * scale for w in ws]
        bottoms = sorted((w["top"] + w["height"]) * scale for w in ws)
        line_h = max(1.0, max(bottoms) - min(tops))
        # Most words have no descenders, so the median bottom edge is a good baseline for the whole line.
        # Every word on a line shares it, which keeps text extraction and selection on one line.
        baseline = bottoms[len(bottoms) // 2]
        for w in ws:
            width = w["width"] * scale
            text = w["text"]
            unit = font.text_length(text, 1) or 0.5
            size = max(line_h * 0.5, min(width / unit, line_h * 1.6))
            try:
                tw.append(fitz.Point(w["left"] * scale, baseline), text + " ", font=font, fontsize=size)
                count += 1
            except Exception:
                continue
    if count:
        tw.write_text(page, render_mode=3, morph=morph_for(page.derotation_matrix))
    return count


class OcrOptions(Options):
    languages: list[str] = ["eng"]
    pages: str = "all"
    mode: Literal["skip_text", "force"] = "skip_text"
    auto_rotate: bool = True
    deskew: bool = True
    dpi: int = Field(300, ge=150, le=600)
    output: Literal["pdf", "text", "both"] = "pdf"

    @field_validator("languages")
    @classmethod
    def _langs(cls, v: list[str]) -> list[str]:
        v = [x for x in v if re.fullmatch(r"[a-z_]{3,15}", x)]
        if not v:
            raise ValueError("choose at least one language")
        return v[:5]


def _page_has_text(page: fitz.Page) -> bool:
    return len(page.get_text("text").strip()) > 20


@op("ocr", options=OcrOptions, kinds=("pdf", "image"))
def ocr(ctx: Context, inp: Input, o: OcrOptions) -> list[Output]:
    installed = {x["code"] for x in available_languages()}
    if not installed:
        raise UserError("OCR is not available on this server (Tesseract is not installed).")
    missing = [lang for lang in o.languages if lang not in installed]
    if missing:
        raise UserError(f"OCR language not installed: {', '.join(missing)}")
    doc = open_as_pdf(inp)
    pages = sorted(set(parse_pages(o.pages, doc.page_count)))
    todo = [p for p in pages if o.mode == "force" or not _page_has_text(doc[p])]
    lang_arg = "+".join(o.languages)
    tmp = ctx.tmpdir
    tmp.mkdir(parents=True, exist_ok=True)
    stats = {"pages_ocr": 0, "pages_skipped": len(pages) - len(todo), "rotated": 0, "deskewed": 0, "words": 0}
    texts: dict[int, str] = {}
    scale = 72 / o.dpi

    # Phase 1 (sequential, MuPDF): orientation + deskew + render final images.
    rendered: dict[int, Path] = {}
    for k, p in enumerate(todo):
        ctx.progress(0.05 + 0.35 * k / max(len(todo), 1), f"Preparing page {p + 1}")
        page = doc[p]
        if o.auto_rotate:
            low = page.get_pixmap(dpi=150, colorspace=fitz.csGRAY)
            probe = tmp / f"osd_{p}.png"
            low.save(str(probe))
            rot = detect_rotation(probe)
            if rot:
                page.set_rotation((page.rotation + rot) % 360)
                stats["rotated"] += 1
        if o.deskew:
            pix = page.get_pixmap(dpi=150, colorspace=fitz.csGRAY)
            angle = detect_skew(pix)
            if abs(angle) >= 0.3:
                # Content appears rotated by `angle`; rotate it back. /Rotate is a rigid rotation, so the
                # correction has the same sign whatever the page rotation is.
                _rotate_content(doc, page, -angle)
                stats["deskewed"] += 1
        pix = page.get_pixmap(dpi=o.dpi, colorspace=fitz.csGRAY)
        img = tmp / f"page_{p}.png"
        pix.save(str(img))
        rendered[p] = img

    # Phase 2 (parallel subprocesses): recognise.
    def recognise(p: int) -> tuple[int, str]:
        return p, _tess([str(rendered[p]), "stdout", "-l", lang_arg, "--psm", "3", "--dpi", str(o.dpi),
                     "-c", "tessedit_create_tsv=1"])

    results: dict[int, str] = {}
    workers = max(1, min(4, (os.cpu_count() or 2) // 2))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for n, (p, tsv) in enumerate(pool.map(recognise, todo)):
            results[p] = tsv
            ctx.progress(0.4 + 0.5 * (n + 1) / max(len(todo), 1), f"Recognising text ({n + 1}/{len(todo)})")

    # Phase 3 (sequential, MuPDF): write invisible text layers.
    for p in todo:
        words = parse_tsv(results[p])
        stats["words"] += write_text_layer(doc[p], words, scale, o.languages)
        stats["pages_ocr"] += 1
        lines: dict[tuple, list[str]] = {}
        for w in words:
            lines.setdefault((w["block"], w["par"], w["line"]), []).append(w["text"])
        texts[p] = "\n".join(" ".join(v) for v in lines.values())

    outs = []
    if o.output in ("pdf", "both"):
        ctx.progress(0.95, "Saving searchable PDF")
        out = ctx.save_pdf(doc, f"{inp.stem}_ocr.pdf", garbage=3)
        out.meta.update(stats)
        if not todo:
            out.meta["warning"] = "Every page already contains text; nothing needed OCR. Use “force” to redo it."
        outs.append(out)
    if o.output in ("text", "both"):
        parts = []
        for p in pages:
            parts.append(texts[p] if p in texts else doc[p].get_text("text", sort=True))
        out = ctx.write_bytes("\n\n\f".join(t.rstrip() for t in parts).encode("utf-8"), f"{inp.stem}_ocr.txt")
        out.meta.update(stats)
        outs.append(out)
    return outs
