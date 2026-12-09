"""Shared building blocks for every PDF operation."""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

import pymupdf as fitz

from ..config import settings

fitz.TOOLS.mupdf_display_errors(False)
fitz.TOOLS.mupdf_display_warnings(False)


class UserError(Exception):
    """An error whose message is safe and useful to show to the user."""


@dataclass
class Input:
    path: Path
    name: str
    kind: str
    password: str | None = None
    pages: int | None = None

    @property
    def stem(self) -> str:
        return self.name.rsplit(".", 1)[0] if "." in self.name else self.name


@dataclass
class Output:
    path: Path
    name: str
    meta: dict = field(default_factory=dict)


class Progress:
    """Writes progress to a small JSON file that the API process polls."""

    def __init__(self, path: Path | None):
        self.path = path
        self._last = 0.0
        self.base = 0.0
        self.span = 1.0

    def scoped(self, index: int, total: int) -> "Progress":
        p = Progress(self.path)
        p.span = self.span / max(total, 1)
        p.base = self.base + self.span * index / max(total, 1)
        return p

    def __call__(self, fraction: float, message: str = "", force: bool = False) -> None:
        if self.path is None:
            return
        now = time.monotonic()
        if not force and now - self._last < 0.25 and fraction < 1:
            return
        self._last = now
        value = self.base + self.span * max(0.0, min(1.0, fraction))
        # Progress is advisory: never let it fail a job. On Windows the replace can collide with the API
        # process reading the file, so retry briefly and otherwise skip this update.
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"progress": round(value, 4), "message": message}))
            for attempt in range(5):
                try:
                    os.replace(tmp, self.path)
                    break
                except PermissionError:
                    time.sleep(0.01 * (attempt + 1))
        except OSError:
            pass


class Context:
    def __init__(self, outdir: Path, progress: Progress):
        self.outdir = outdir
        self.progress = progress
        self.tmpdir = outdir / "_tmp"
        self._names: set[str] = set()

    def out_path(self, name: str) -> tuple[Path, str]:
        """Return a unique output path for a display name."""
        name = re.sub(r"[\x00-\x1f<>:\"/\\|?*]", "_", name).strip() or "output"
        base, dot, ext = name.rpartition(".")
        if not dot:
            base, ext = name, ""
        candidate, i = name, 2
        while candidate.lower() in self._names:
            candidate = f"{base} ({i}).{ext}" if ext else f"{base} ({i})"
            i += 1
        self._names.add(candidate.lower())
        sub = self.outdir / f"o{len(self._names)}"
        sub.mkdir(parents=True, exist_ok=True)
        return sub / candidate, candidate

    def temp(self, name: str) -> Path:
        self.tmpdir.mkdir(parents=True, exist_ok=True)
        return self.tmpdir / f"{len(list(self.tmpdir.iterdir()))}_{name}"

    def save_pdf(self, doc: fitz.Document, name: str, **kw) -> Output:
        path, display = self.out_path(name)
        pages = save_pdf(doc, path, **kw)
        return Output(path, display, {"pages": pages})

    def write_bytes(self, data: bytes, name: str) -> Output:
        path, display = self.out_path(name)
        path.write_bytes(data)
        return Output(path, display)


# ---------------------------------------------------------------------------
# Opening and saving documents
# ---------------------------------------------------------------------------

def open_pdf(inp: Input) -> fitz.Document:
    try:
        doc = fitz.open(str(inp.path), filetype="pdf")
    except Exception as exc:
        raise UserError(f"“{inp.name}” could not be opened as a PDF. It may be damaged; try the Repair tool.") from exc
    if doc.needs_pass:
        if not inp.password or not doc.authenticate(inp.password):
            raise UserError(f"“{inp.name}” is password protected. Enter its password and try again.")
    if doc.page_count == 0:
        raise UserError(f"“{inp.name}” has no pages.")
    if doc.page_count > settings.max_pages:
        raise UserError(f"“{inp.name}” has {doc.page_count} pages; the limit is {settings.max_pages}.")
    return doc


def is_encrypted(doc: fitz.Document) -> bool:
    """True for any encrypted PDF, including owner-password-only (restricted) files."""
    return bool(doc.needs_pass or (doc.metadata or {}).get("encryption"))


def image_to_pdf_doc(path: Path, name: str = "image") -> fitz.Document:
    """Open an image file as a one-page-per-frame PDF document, preserving its physical size."""
    try:
        img = fitz.open(str(path))
        pdfbytes = img.convert_to_pdf()
        img.close()
    except Exception as exc:
        # Fall back to Pillow for formats MuPDF dislikes (e.g. some TIFF/WebP variants).
        try:
            from PIL import Image, ImageSequence
            Image.MAX_IMAGE_PIXELS = 200_000_000
            out = fitz.open()
            with Image.open(path) as im:
                for frame in ImageSequence.Iterator(im):
                    fr = frame.convert("RGB")
                    dpi = frame.info.get("dpi", (72, 72))[0] or 72
                    w, h = fr.size[0] * 72 / dpi, fr.size[1] * 72 / dpi
                    import io
                    buf = io.BytesIO()
                    fr.save(buf, format="JPEG", quality=92)
                    page = out.new_page(width=w, height=h)
                    page.insert_image(page.rect, stream=buf.getvalue())
            return out
        except Exception:
            raise UserError(f"“{name}” is not a readable image.") from exc
    return fitz.open("pdf", pdfbytes)


def open_as_pdf(inp: Input) -> fitz.Document:
    if inp.kind == "image":
        return image_to_pdf_doc(inp.path, inp.name)
    if inp.kind == "pdf":
        return open_pdf(inp)
    raise UserError(f"“{inp.name}” is not a PDF or image.")


# ---------------------------------------------------------------------------
# Page copying. Repeated insert_pdf calls into one growing document are slow (cost grows with the target)
# and, with the default final=1, duplicate shared fonts and images. These helpers keep copies to a few
# calls: contiguous runs are copied directly; any other order is built by one whole-document copy plus
# select(), which MuPDF does in a single pass.
# ---------------------------------------------------------------------------

def insert(out: fitz.Document, src: fitz.Document, **kw) -> None:
    """insert_pdf that skips the (costly) form-field pass when the source has no form fields."""
    kw.setdefault("widgets", 1 if src.is_form_pdf else 0)
    out.insert_pdf(src, **kw)


def page_runs(pages: list[int]) -> list[tuple[int, int]]:
    runs: list[tuple[int, int]] = []
    for p in pages:
        if runs and p == runs[-1][1] + 1:
            runs[-1] = (runs[-1][0], p)
        else:
            runs.append((p, p))
    return runs


def copy_pages(src: fitz.Document, pages: list[int], **kw) -> fitz.Document:
    """A new document with ``pages`` of ``src`` in that order (duplicates allowed)."""
    if pages == list(range(src.page_count)):
        out = fitz.open()
        insert(out, src, **kw)
        return out
    runs = page_runs(pages)
    out = fitz.open()
    if len(runs) <= 6:
        for k, (a, b) in enumerate(runs):
            insert(out, src, from_page=a, to_page=b, final=int(k == len(runs) - 1), **kw)
        return out
    insert(out, src, **kw)
    out.select(pages)
    return out


def assemble(sources: list[fitz.Document], refs: list[tuple[int | None, int]],
             blank_size: tuple[float, float] = (595.0, 842.0)) -> fitz.Document:
    """Build a document from (source index, page index) references; source None means a blank page.

    Blank pages take the size of the page before them.
    """
    out = fitz.open()
    offsets: dict[int, int] = {}
    for s in sorted({s for s, _ in refs if s is not None}):
        offsets[s] = out.page_count
        insert(out, sources[s])
    order: list[int] = []
    last = blank_size
    blanks: list[tuple[int, tuple[float, float]]] = []
    for s, p in refs:
        if s is None:
            blanks.append((len(order), last))
            order.append(-1)
        else:
            order.append(offsets[s] + p)
            r = sources[s][p].rect
            last = (r.width, r.height)
    for pos, (w, h) in blanks:
        out.new_page(width=w, height=h)
        order[pos] = out.page_count - 1
    if order != list(range(out.page_count)):
        out.select(order)
    return out


def rebuild(doc: fitz.Document, selected: set[int], draw) -> fitz.Document:
    """Replace the selected pages with pages produced by ``draw(new_doc, i)``; keep the others untouched.

    ``draw`` appends one or more pages to ``new_doc`` for source page ``i``.
    """
    alt = fitz.open()
    spans: dict[int, tuple[int, int]] = {}
    for i in sorted(selected):
        start = alt.page_count
        draw(alt, i)
        spans[i] = (start, alt.page_count)
    if len(selected) == doc.page_count:
        return alt
    out = fitz.open()
    insert(out, doc)
    base = out.page_count
    insert(out, alt)
    order: list[int] = []
    for i in range(doc.page_count):
        if i in spans:
            order.extend(base + j for j in range(*spans[i]))
        else:
            order.append(i)
    out.select(order)
    return out


def save_pdf(doc: fitz.Document, path: Path, *, garbage: int = 3, deflate: bool = True,
             clean: bool = False, **kw) -> int:
    """Serialise, validate the bytes by reopening them in memory, then write. Returns the page count.

    Validating in memory avoids reading freshly written files back from disk, which can be slow when
    real-time antivirus scanning is active.
    """
    kw.setdefault("encryption", fitz.PDF_ENCRYPT_NONE)
    data = doc.tobytes(garbage=garbage, deflate=deflate, clean=clean, **kw)
    pages = validate_bytes(data)
    path.write_bytes(data)
    return pages


def validate_bytes(data: bytes) -> int:
    """Reopen a produced PDF to make sure it is well-formed. Returns the page count."""
    try:
        with fitz.open(stream=data, filetype="pdf") as d:
            if d.needs_pass:
                return d.page_count
            n = d.page_count
            if n < 1:
                raise ValueError("no pages")
            d[0].get_text("text")  # touches the first page's content stream
            return n
    except Exception as exc:
        raise RuntimeError(f"output validation failed: {type(exc).__name__}") from exc


def validate_pdf(path: Path) -> int:
    return validate_bytes(path.read_bytes())


# ---------------------------------------------------------------------------
# Page selections
# ---------------------------------------------------------------------------

_RANGE_TOKEN = re.compile(r"^(\d+|last|end|first)?\s*(-\s*(\d+|last|end|first)?)?$")


def _num(tok: str | None, n: int, default: int) -> int:
    if tok is None or tok == "":
        return default
    if tok in ("last", "end"):
        return n
    if tok == "first":
        return 1
    return int(tok)


def parse_pages(spec: str | None, n: int, *, allow_empty: bool = False) -> list[int]:
    """Parse "1-3, 5, 8-, last, odd, even, all" into a list of 0-based page indexes.

    Order is preserved; reversed ranges ("5-1") are honoured.
    """
    if spec is None or not str(spec).strip() or str(spec).strip().lower() == "all":
        return list(range(n))
    out: list[int] = []
    for raw in re.split(r"[,;]", str(spec).lower()):
        part = raw.strip()
        if not part:
            continue
        if part in ("odd", "even"):
            out.extend(i for i in range(n) if (i % 2 == 0) == (part == "odd"))
            continue
        if part == "all":
            out.extend(range(n))
            continue
        m = _RANGE_TOKEN.match(part)
        if not m or (m.group(1) is None and m.group(2) is None):
            raise UserError(f"“{raw.strip()}” is not a valid page range. Use e.g. 1-3, 5, 8-.")
        a = _num(m.group(1), n, 1)
        b = _num(m.group(3), n, n) if m.group(2) else a
        for v in (a, b):
            if v < 1 or v > n:
                raise UserError(f"Page {v} does not exist (the document has {n} page{'s' if n != 1 else ''}).")
        step = 1 if b >= a else -1
        out.extend(i - 1 for i in range(a, b + step, step))
    if not out and not allow_empty:
        raise UserError("No pages selected.")
    return out


def parse_page_groups(spec: str, n: int) -> list[list[int]]:
    """Split spec on commas into groups: "1-3, 4, 5-9" -> [[0,1,2],[3],[4..8]]."""
    groups = [parse_pages(p, n) for p in re.split(r"[,;]", spec or "") if p.strip()]
    if not groups:
        raise UserError("Enter at least one page range.")
    return groups


def page_set(spec: str | None, n: int) -> set[int]:
    return set(parse_pages(spec, n))


# ---------------------------------------------------------------------------
# Colours, units and fonts
# ---------------------------------------------------------------------------

def parse_color(value: str | None, default=(0, 0, 0)) -> tuple[float, float, float] | None:
    if value is None:
        return default
    v = str(value).strip().lstrip("#")
    if v.lower() in ("", "none", "transparent"):
        return None
    if len(v) == 3:
        v = "".join(c * 2 for c in v)
    if not re.fullmatch(r"[0-9a-fA-F]{6}", v):
        raise UserError(f"“{value}” is not a valid colour.")
    return tuple(int(v[i:i + 2], 16) / 255 for i in (0, 2, 4))  # type: ignore[return-value]


MM = 72 / 25.4
PAPER = {
    "a3": (842, 1191), "a4": (595, 842), "a5": (420, 595), "b4": (709, 1001), "b5": (499, 709),
    "letter": (612, 792), "legal": (612, 1008), "tabloid": (792, 1224), "executive": (522, 756),
}


def paper_size(name: str, orientation: str = "portrait", custom: tuple[float, float] | None = None
               ) -> tuple[float, float]:
    if name == "custom":
        if not custom or custom[0] <= 0 or custom[1] <= 0:
            raise UserError("Enter a valid custom page size.")
        w, h = custom[0] * MM, custom[1] * MM
    else:
        try:
            w, h = PAPER[name.lower()]
        except KeyError as exc:
            raise UserError(f"Unknown page size “{name}”.") from exc
    if orientation == "landscape" and w < h or orientation == "portrait" and w > h:
        w, h = h, w
    return float(w), float(h)


BASE14 = {
    ("helvetica", False, False): "helv", ("helvetica", True, False): "hebo",
    ("helvetica", False, True): "heit", ("helvetica", True, True): "hebi",
    ("times", False, False): "tiro", ("times", True, False): "tibo",
    ("times", False, True): "tiit", ("times", True, True): "tibi",
    ("courier", False, False): "cour", ("courier", True, False): "cobo",
    ("courier", False, True): "coit", ("courier", True, True): "cobi",
}
NOTO = {(False, False): "notos", (True, False): "notosbo", (False, True): "notosit", (True, True): "notosbi"}


def _latin1(text: str) -> bool:
    try:
        text.encode("cp1252")
        return True
    except UnicodeEncodeError:
        return False


def pick_font(family: str = "helvetica", bold: bool = False, italic: bool = False, text: str = "") -> fitz.Font:
    """Base-14 font when the text allows it, otherwise an embedded Unicode font."""
    family = (family or "helvetica").lower()
    if family not in ("helvetica", "times", "courier"):
        family = "helvetica"
    if _latin1(text):
        return fitz.Font(BASE14[(family, bold, italic)])
    try:
        return fitz.Font(NOTO[(bold, italic)])
    except Exception:
        return fitz.Font("cjk")


def font_family_from_span(fontname: str, flags: int) -> tuple[str, bool, bool]:
    """Map an existing span's font to the closest standard family and style."""
    low = fontname.lower()
    bold = bool(flags & 16) or any(k in low for k in ("bold", "black", "heavy", "semibold", "demi"))
    italic = bool(flags & 2) or "italic" in low or "oblique" in low
    if bool(flags & 8) or any(k in low for k in ("courier", "mono", "consol")):
        fam = "courier"
    elif bool(flags & 4) or any(k in low for k in ("times", "serif", "georgia", "garamond", "roman", "cambria",
                                                   "minion", "book")) and "sans" not in low:
        fam = "times"
    else:
        fam = "helvetica"
    return fam, bold, italic


def morph_for(m: fitz.Matrix) -> tuple[fitz.Point, fitz.Matrix] | None:
    """Express an affine map in MuPDF page space (y down) as a TextWriter/insert_text ``morph``.

    A morph is (fixpoint, linear matrix) where the matrix acts in PDF space (y up), so the linear part is
    conjugated with a y-flip and the translation is encoded through the map's fixed point.
    """
    import numpy as np

    if abs(m.a - 1) < 1e-9 and abs(m.d - 1) < 1e-9 and abs(m.b) < 1e-9 and abs(m.c) < 1e-9:
        return None
    a = np.array([[m.a - 1, m.c], [m.b, m.d - 1]])
    b = np.array([-m.e, -m.f])
    sol, *_ = np.linalg.lstsq(a, b, rcond=None)
    return fitz.Point(float(sol[0]), float(sol[1])), fitz.Matrix(m.a, -m.b, -m.c, m.d, 0, 0)


def visual_matrix(page: fitz.Page, *, angle: float = 0.0, pivot: fitz.Point | None = None,
                  hscale: float = 1.0) -> fitz.Matrix:
    """Map from visual page space (optionally rotated/scaled about a pivot) to unrotated page space."""
    m = fitz.Matrix(1, 1)
    if angle or hscale != 1.0:
        piv = pivot or fitz.Point(0, 0)
        m = fitz.Matrix(1, 0, 0, 1, -piv.x, -piv.y)
        if hscale != 1.0:
            m = m * fitz.Matrix(hscale, 1)
        if angle:
            m = m * fitz.Matrix(-angle)  # page space has y down: negative = counter-clockwise on screen
        m = m * fitz.Matrix(1, 0, 0, 1, piv.x, piv.y)
    return m * page.derotation_matrix


def draw_text_line(page: fitz.Page, text: str, *, x: float, y: float, font: fitz.Font, size: float,
                   color=(0, 0, 0), opacity: float = 1.0, angle: float = 0.0, pivot: fitz.Point | None = None,
                   render_mode: int = 0, hscale: float = 1.0, overlay: bool = True) -> None:
    """Write one line of text whose baseline starts at (x, y) in *visual* page coordinates.

    ``angle`` rotates the text counter-clockwise (as seen on screen) about ``pivot`` (default: the start point).
    Page rotation is handled automatically so the text always appears upright to the reader.
    """
    tw = fitz.TextWriter(page.rect, opacity=opacity, color=color)
    tw.append((x, y), text, font=font, fontsize=size)
    morph = morph_for(visual_matrix(page, angle=angle, pivot=pivot or fitz.Point(x, y), hscale=hscale))
    tw.write_text(page, morph=morph, render_mode=render_mode, overlay=overlay)


def to_unrotated(page: fitz.Page, rect: fitz.Rect) -> fitz.Rect:
    """Convert a rect in visual (rotated) page space to unrotated PDF space."""
    return rect * page.derotation_matrix


def to_visual(page: fitz.Page, rect: fitz.Rect) -> fitz.Rect:
    return rect * page.rotation_matrix


def stem_of(name: str) -> str:
    return name.rsplit(".", 1)[0] if "." in name else name


def human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n} B"


def iter_progress(items: Iterable, progress: Progress, label: str):
    items = list(items)
    total = len(items)
    for i, item in enumerate(items):
        progress(i / max(total, 1), f"{label} {i + 1} of {total}")
        yield item
