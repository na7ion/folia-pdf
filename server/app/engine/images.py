"""Image optimisation shared by Compress and Grayscale.

Every image object is processed once, however many pages show it, and is rewritten in place so all
pages keep pointing at the same (now smaller) object. Its effective resolution is the highest one at
which a page displays it, so downsampling never makes a placement blurrier than the requested target.
"""
from __future__ import annotations

import io

import pymupdf as fitz
from PIL import Image

Image.MAX_IMAGE_PIXELS = 300_000_000
PLACEMENT_PAGES = 4  # pages inspected per image to find its largest on-page size


def _image_refs(doc: fitz.Document) -> dict[int, list[int]]:
    """xref -> page numbers that use it (read from page resources; no page rendering)."""
    refs: dict[int, list[int]] = {}
    for page in doc:
        for item in page.get_images(full=True):
            refs.setdefault(item[0], []).append(page.number)
    return refs


def _effective_dpi(doc: fitz.Document, xref: int, pages: list[int], width: int, height: int) -> float:
    best = 0.0
    for pno in pages[:PLACEMENT_PAGES]:
        try:
            rects = doc[pno].get_image_rects(xref, transform=True)
        except Exception:
            continue
        for _rect, m in rects:
            w_pt, h_pt = (m.a * m.a + m.b * m.b) ** 0.5, (m.c * m.c + m.d * m.d) ** 0.5
            if w_pt < 0.5 or h_pt < 0.5:
                continue
            # the less detailed axis bounds how far the image may be downsampled
            best = max(best, min(width / (w_pt / 72), height / (h_pt / 72)))
    return best


def _load(doc: fitz.Document, xref: int) -> Image.Image | None:
    """Decode an image object, including its soft mask, into Pillow (L, RGB, LA or RGBA)."""
    try:
        pix = fitz.Pixmap(doc, xref)
        if pix.alpha:
            pix = fitz.Pixmap(pix, 0)
        if pix.colorspace is None or pix.colorspace.n not in (1, 3):
            pix = fitz.Pixmap(fitz.csRGB, pix)
        img = Image.frombytes("L" if pix.n == 1 else "RGB", (pix.width, pix.height), pix.samples)
        smask = doc.xref_get_key(xref, "SMask")
        if smask[0] == "xref":
            m = fitz.Pixmap(doc, int(smask[1].split()[0]))
            if m.n != 1:
                m = fitz.Pixmap(fitz.csGRAY, m)
            mask = Image.frombytes("L", (m.width, m.height), m.samples)
            if mask.size != img.size:
                mask = mask.resize(img.size)
            img = img.convert("RGBA" if img.mode == "RGB" else "LA")
            img.putalpha(mask)
        return img
    except Exception:
        return None


def _few_colours(img: Image.Image) -> bool:
    probe = img.convert("RGB")
    probe.thumbnail((256, 256))
    return probe.getcolors(maxcolors=512) is not None


def _encode(img: Image.Image, lossless: bool, quality: int) -> tuple[bytes, bool]:
    """Return (stream bytes, is_jpeg). Lossless streams are raw samples (MuPDF deflates them)."""
    if lossless:
        return img.tobytes(), False
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality, optimize=True)
    return buf.getvalue(), True


def _write(doc: fitz.Document, xref: int, img: Image.Image, lossless: bool, quality: int) -> int:
    """Rewrite image object ``xref`` in place. Returns the new stored size."""
    alpha = img.getchannel("A") if img.mode in ("RGBA", "LA") else None
    base = img.convert("L" if img.mode in ("L", "LA") else "RGB")
    data, jpeg = _encode(base, lossless, quality)
    doc.update_stream(xref, data, compress=not jpeg)
    w, h = base.size
    for key, val in (("Width", str(w)), ("Height", str(h)), ("BitsPerComponent", "8"),
                     ("ColorSpace", "/DeviceGray" if base.mode == "L" else "/DeviceRGB"),
                     ("Decode", "null"), ("Mask", "null"), ("ImageMask", "null"), ("Intent", "null"),
                     ("DecodeParms", "null")):
        doc.xref_set_key(xref, key, val)
    if jpeg:
        doc.xref_set_key(xref, "Filter", "/DCTDecode")
    if alpha is not None:
        mask_xref = doc.get_new_xref()
        doc.update_object(mask_xref, f"<</Type/XObject/Subtype/Image/Width {w}/Height {h}"
                                     f"/ColorSpace/DeviceGray/BitsPerComponent 8>>")
        doc.update_stream(mask_xref, alpha.tobytes(), compress=True)
        doc.xref_set_key(xref, "SMask", f"{mask_xref} 0 R")
    else:
        doc.xref_set_key(xref, "SMask", "null")
    return len(doc.xref_stream_raw(xref) or b"")


def optimize_images(doc: fitz.Document, *, threshold_dpi: float | None, target_dpi: float, quality: int,
                    to_gray: bool = False, progress=None) -> dict:
    stats = {"images": 0, "rewritten": 0}
    refs = _image_refs(doc)
    items = list(refs.items())
    for k, (xref, pages) in enumerate(items):
        if progress:
            progress(k / max(len(items), 1), f"Optimising image {k + 1} of {len(items)}")
        stats["images"] += 1
        try:
            if doc.xref_get_key(xref, "BitsPerComponent")[1] == "1" or doc.xref_get_key(xref, "ImageMask")[1] == "true":
                continue  # bitonal scans and stencil masks are already compact
            old_len = len(doc.xref_stream_raw(xref) or b"")
            width = int(doc.xref_get_key(xref, "Width")[1])
            height = int(doc.xref_get_key(xref, "Height")[1])
            filt = doc.xref_get_key(xref, "Filter")[1]
        except Exception:
            continue
        img = _load(doc, xref)
        if img is None:
            continue
        changed = False
        if threshold_dpi and target_dpi > 0:
            dpi = _effective_dpi(doc, xref, pages, width, height)
            if dpi > threshold_dpi:
                scale = target_dpi / dpi
                size = (max(1, round(img.width * scale)), max(1, round(img.height * scale)))
                if size[0] < img.width:
                    img = img.resize(size, Image.LANCZOS)
                    changed = True
        if to_gray and img.mode not in ("L", "LA"):
            img = img.convert("LA" if img.mode == "RGBA" else "L")
            changed = True
        lossless = "DCT" not in filt and "JPX" not in filt and _few_colours(img)
        data, jpeg = _encode(img.convert("L" if img.mode in ("L", "LA") else "RGB"), lossless, quality)
        estimate = len(data) if jpeg else len(data) // 3  # raw samples deflate well for flat images
        if not to_gray and (estimate >= old_len or (not changed and estimate >= old_len * 0.9)):
            continue
        try:
            _write(doc, xref, img, lossless, quality)
            stats["rewritten"] += 1
        except Exception:
            continue
    return stats
