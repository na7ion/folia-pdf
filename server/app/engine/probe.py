"""Small worker-side helpers used by the API (MuPDF is never used from API threads)."""
from __future__ import annotations

from pathlib import Path

import pymupdf as fitz

from ..config import settings

fitz.TOOLS.mupdf_display_errors(False)
fitz.TOOLS.mupdf_display_warnings(False)


def probe(path: str, kind: str) -> dict:
    """Validate the contents of an uploaded file. Returns {ok, pages, encrypted, error}."""
    p = Path(path)
    if kind == "pdf":
        try:
            with fitz.open(str(p), filetype="pdf") as doc:
                if doc.needs_pass:
                    return {"ok": True, "pages": None, "encrypted": True}
                n = doc.page_count
                if n == 0:
                    return {"ok": False, "error": "The PDF has no pages or is too damaged to read."}
                if n > settings.max_pages:
                    return {"ok": False, "error": f"The PDF has {n} pages; the limit is {settings.max_pages}."}
                return {"ok": True, "pages": n, "encrypted": False, "restricted": bool((doc.metadata or {}).get("encryption")),
                        "repaired": bool(doc.is_repaired)}
        except Exception:
            return {"ok": False, "error": "This file is not a readable PDF. Try the Repair tool."}
    if kind == "image":
        try:
            from PIL import Image
            Image.MAX_IMAGE_PIXELS = 150_000_000
            with Image.open(p) as im:
                im.verify()
            with Image.open(p) as im:
                frames = getattr(im, "n_frames", 1)
                w, h = im.size
            if w * h > 150_000_000:
                return {"ok": False, "error": "The image is too large."}
            return {"ok": True, "pages": frames, "encrypted": False, "width": w, "height": h}
        except Exception:
            return {"ok": False, "error": "This image is damaged or uses an unsupported format."}
    return {"ok": True, "pages": None, "encrypted": False}


def check_password(path: str, password: str) -> dict:
    try:
        with fitz.open(path, filetype="pdf") as doc:
            if not doc.needs_pass:
                return {"ok": True, "pages": doc.page_count}
            if doc.authenticate(password):
                return {"ok": True, "pages": doc.page_count}
    except Exception:
        pass
    return {"ok": False}


def inspect(path: str, password: str | None, pages: list[int] | None) -> dict:
    from .common import UserError
    from .edit import inspect as _inspect
    try:
        return {"ok": True, **_inspect(path, password, pages)}
    except UserError as exc:
        return {"ok": False, "error": str(exc)}
