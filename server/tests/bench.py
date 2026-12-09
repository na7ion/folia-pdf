"""Large-document benchmark: python -m tests.bench (run from server/). Builds a 600-page PDF with images."""
import io, os, time, random, tracemalloc
from pathlib import Path
import pymupdf as fitz
from PIL import Image
from app.engine.common import Context, Input, Progress
from app.engine.registry import execute
from tests.fixtures import scanned_pdf

root = Path(__file__).resolve().parents[2] / "var" / "perf"; root.mkdir(parents=True, exist_ok=True)
big = root / "big.pdf"
if not big.exists():
    d = fitz.open()
    imgs = []
    for k in range(10):
        random.seed(k)
        im = Image.effect_noise((900, 600), 60).convert("RGB")
        b = io.BytesIO(); im.save(b, "JPEG", quality=92); imgs.append(b.getvalue())
    for i in range(600):
        p = d.new_page()
        p.insert_text((72, 72), f"Large document page {i+1}", fontsize=18)
        p.insert_textbox(fitz.Rect(72, 90, 520, 300), ("Lorem ipsum dolor sit amet. " * 30), fontsize=10)
        p.insert_image(fitz.Rect(72, 320, 520, 620), stream=imgs[i % 10])
    d.set_toc([[1, f"Part {k+1}", k * 60 + 1] for k in range(10)])
    d.save(str(big), garbage=3, deflate=True)
print("big.pdf", round(os.path.getsize(big) / 1e6, 1), "MB, 600 pages")
inp = Input(big, "big.pdf", "pdf")

def timed(tool, inputs, **o):
    out = root / f"out_{tool}_{time.time_ns()}"

    t = time.perf_counter()
    res = execute(tool, inputs, o, Context(out, Progress(None)))
    dt = time.perf_counter() - t
    peak = 0.0

    size = sum(os.path.getsize(r.path) for r in res)
    print(f"{tool:16s} {o!s:52.52s} {dt:6.1f}s  outputs={len(res):3d}  total={size/1e6:7.1f} MB")
    return res

timed("merge", [inp, inp], bookmarks="files_keep", toc_page=True)
timed("split", [inp], mode="every_n", n=50)
timed("split", [inp], mode="bookmarks")
timed("split", [inp], mode="size", max_mb=2)
timed("split", [inp], mode="every_page")
timed("extract_pages", [inp], pages="odd")
timed("alternate_mix", [inp, inp], reverse=[False, True])
timed("resize", [inp], size="letter", pages="1-300")
timed("compress", [inp], level="medium")
timed("page_numbers", [inp], template="Page {n} of {total}")
timed("watermark", [inp], text="CONFIDENTIAL")
timed("rotate", [inp], angle=90)
timed("pdf_to_text", [inp])
timed("pdf_to_image", [inp], dpi=72, pages="1-100")
timed("nup", [inp], per_sheet=4)
timed("protect", [inp], user_password="x")
timed("grayscale", [inp])
scan = root / "scan20.pdf"
if not scan.exists():
    parts = fitz.open()
    one = scanned_pdf(root / "scan2.pdf")
    for _ in range(10):
        parts.insert_pdf(fitz.open(str(one)))
    parts.save(str(scan))
timed("ocr", [Input(scan, "scan20.pdf", "pdf")], languages=["eng"])
