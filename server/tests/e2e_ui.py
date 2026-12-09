"""Browser end-to-end checks against a running server (python -m tests.e2e_ui [base_url]).

Drives the real UI with Playwright (installed Edge/Chrome), downloads results and verifies them.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pymupdf as fitz
from playwright.sync_api import expect, sync_playwright

from .fixtures import build_all

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8600"
ROOT = Path(__file__).resolve().parents[2] / "var"
SHOTS = ROOT / "shots"
SHOTS.mkdir(parents=True, exist_ok=True)
F = build_all(ROOT / "fixtures")
results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print(("PASS " if ok else "FAIL ") + name + (f" — {detail}" if detail else ""), flush=True)


def download_from(page, locator) -> Path:
    with page.expect_download() as dl:
        locator.click()
    d = dl.value
    target = ROOT / "downloads" / d.suggested_filename
    target.parent.mkdir(exist_ok=True)
    d.save_as(target)
    return target


def launch(p):
    for ch in ("msedge", "chrome"):
        try:
            return p.chromium.launch(channel=ch, headless=True)
        except Exception:
            continue
    return p.chromium.launch(headless=True)


def run() -> int:
    with sync_playwright() as p:
        browser = launch(p)
        ctx = browser.new_context(viewport={"width": 1366, "height": 900}, accept_downloads=True)
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: m.type == "error" and errors.append(m.text))

        # Home
        page.goto(BASE + "/")
        expect(page.get_by_role("heading", level=1)).to_be_visible()
        page.screenshot(path=str(SHOTS / "home.png"), full_page=False)
        page.screenshot(path=str(SHOTS / "home_full.png"), full_page=True)
        page.get_by_role("combobox").first.fill("smaller")
        expect(page.get_by_role("option").first).to_contain_text("Compress")
        check("home search finds compress", True)

        # Merge two PDFs and an image
        page.goto(BASE + "/merge")
        page.locator("input[type=file]").first.set_input_files([str(F["text"]), str(F["form"]), str(F["png"])])
        expect(page.get_by_text("photo.png")).to_be_visible()
        page.wait_for_function("() => !document.body.innerText.includes('Uploading')", timeout=30000)
        page.wait_for_timeout(1200)
        page.screenshot(path=str(SHOTS / "merge_files.png"))
        page.get_by_role("button", name="Merge files").click()
        expect(page.get_by_text("Your file is ready")).to_be_visible(timeout=60000)
        page.screenshot(path=str(SHOTS / "merge_done.png"))
        out = download_from(page, page.get_by_role("link", name="Download").first)
        d = fitz.open(str(out))
        check("merge via UI", d.page_count == 8, f"{d.page_count} pages")

        # Compress
        page.goto(BASE + "/compress")
        page.locator("input[type=file]").first.set_input_files(str(F["text"]))
        page.get_by_role("button", name="Strong").click()
        page.get_by_role("button", name="Compress PDF").click()
        expect(page.get_by_text("Size comparison")).to_be_visible(timeout=60000)
        page.screenshot(path=str(SHOTS / "compress_done.png"))
        check("compress via UI", True)

        # Split -> results zip
        page.goto(BASE + "/split")
        page.locator("input[type=file]").first.set_input_files(str(F["text"]))
        page.get_by_role("button", name="Split PDF").click()
        expect(page.get_by_text("6 files are ready")).to_be_visible(timeout=60000)
        z = download_from(page, page.get_by_role("link", name="Download all (ZIP)"))
        import zipfile
        check("split zip via UI", len(zipfile.ZipFile(z).namelist()) == 6)

        # Protect with password
        page.goto(BASE + "/protect")
        page.locator("input[type=file]").first.set_input_files(str(F["text"]))
        page.get_by_label("Password to open").fill("s3cret")
        page.get_by_role("button", name="Protect PDF").click()
        expect(page.get_by_text("Your file is ready")).to_be_visible(timeout=60000)
        out = download_from(page, page.get_by_role("link", name="Download").first)
        d = fitz.open(str(out))
        check("protect via UI", d.needs_pass and d.authenticate("s3cret") > 0)

        # Unlock an encrypted upload: password prompt in the file card
        page.goto(BASE + "/rotate")
        page.locator("input[type=file]").first.set_input_files(str(F["encrypted"]))
        page.get_by_label("Password for locked.pdf").fill("secret")
        page.get_by_role("button", name="Open").click()
        page.wait_for_timeout(1500)
        page.get_by_role("button", name="Rotate pages").click()
        expect(page.get_by_text("Your file is ready")).to_be_visible(timeout=60000)
        check("encrypted upload unlock + rotate", True)

        # Crop with a drawn area
        page.goto(BASE + "/crop")
        page.locator("input[type=file]").first.set_input_files(str(F["text"]))
        canvas = page.locator("canvas").first
        expect(canvas).to_be_visible(timeout=20000)
        page.wait_for_timeout(800)
        box = canvas.bounding_box()
        page.mouse.move(box["x"] + box["width"] * 0.1, box["y"] + box["height"] * 0.05)
        page.mouse.down()
        page.mouse.move(box["x"] + box["width"] * 0.9, box["y"] + box["height"] * 0.5, steps=8)
        page.mouse.up()
        page.screenshot(path=str(SHOTS / "crop_area.png"))
        page.get_by_role("button", name="Crop PDF").click()
        expect(page.get_by_text("Your file is ready")).to_be_visible(timeout=60000)
        out = download_from(page, page.get_by_role("link", name="Download").first)
        d = fitz.open(str(out))
        check("crop via drawn area", abs(d[0].rect.width - 595 * 0.8) < 12 and abs(d[0].rect.height - 842 * 0.45) < 16,
              f"{d[0].rect}")

        # Organize: delete a page and rotate one
        page.goto(BASE + "/organize")
        page.locator("input[type=file]").first.set_input_files(str(F["text"]))
        cards = page.get_by_role("button", name="Page 2 of report.pdf. Position 2.")
        expect(cards).to_be_visible(timeout=30000)
        page.wait_for_timeout(1500)
        page.screenshot(path=str(SHOTS / "organize.png"))
        cards.click()
        page.get_by_role("button", name="Delete", exact=True).click()
        page.get_by_role("button", name="Page 1 of report.pdf. Position 1.").hover()
        page.get_by_role("button", name="Rotate right").first.click()
        page.get_by_role("button", name="Save PDF").click()
        expect(page.get_by_text("Your documents are ready")).to_be_visible(timeout=60000)
        out = download_from(page, page.get_by_role("link", name="Download").first)
        d = fitz.open(str(out))
        check("organize delete+rotate", d.page_count == 5 and d[0].rotation == 90 and "P3" in d[1].get_text(),
              f"{d.page_count} pages, rot {d[0].rotation}")

        # Editor: add text, draw a rectangle, edit existing text, apply
        page.goto(BASE + "/edit-pdf")
        page.locator("input[type=file]").first.set_input_files(str(F["text"]))
        first_page = page.get_by_role("region", name="Page 1")
        expect(first_page).to_be_visible(timeout=30000)
        page.wait_for_timeout(1500)
        page.get_by_role("button", name="Add text").click()
        pb = first_page.bounding_box()
        page.mouse.click(pb["x"] + pb["width"] * 0.5, pb["y"] + pb["height"] * 0.45)
        page.keyboard.type("Added from the browser")
        page.mouse.click(pb["x"] + 20, pb["y"] + pb["height"] * 0.95)  # blur
        page.get_by_role("button", name="Shapes").click()
        page.mouse.move(pb["x"] + 60, pb["y"] + pb["height"] * 0.6)
        page.mouse.down()
        page.mouse.move(pb["x"] + 200, pb["y"] + pb["height"] * 0.7, steps=6)
        page.mouse.up()
        page.get_by_role("button", name="Edit text").click()
        page.wait_for_timeout(500)
        page.get_by_role("button", name="Edit text: Chapter 1: Results").click()
        page.keyboard.press("Control+A")
        page.keyboard.type("Chapter One (edited)")
        page.keyboard.press("Enter")
        page.screenshot(path=str(SHOTS / "editor.png"))
        page.get_by_role("button", name="Apply changes").click()
        expect(page.get_by_text("Your edited PDF is ready")).to_be_visible(timeout=60000)
        page.screenshot(path=str(SHOTS / "editor_done.png"))
        out = download_from(page, page.get_by_role("link", name="Download").first)
        d = fitz.open(str(out))
        t = d[0].get_text()
        check("editor text + edit existing + shape", "Added from the browser" in t and "Chapter One (edited)" in t
              and "Chapter 1: Results" not in t and len(d[0].get_drawings()) > 0, t[:120].replace("\n", " | "))

        # Editor: fill an existing form
        page.goto(BASE + "/fill-and-sign")
        page.locator("input[type=file]").first.set_input_files(str(F["form"]))
        field = page.get_by_label("full_name")
        expect(field).to_be_visible(timeout=30000)
        field.fill("Ada Lovelace")
        page.get_by_label("agree").check()
        page.get_by_role("button", name="Apply changes").click()
        expect(page.get_by_text("Your edited PDF is ready")).to_be_visible(timeout=60000)
        out = download_from(page, page.get_by_role("link", name="Download").first)
        d = fitz.open(str(out))
        vals = {w.field_name: w.field_value for w in d[0].widgets()}
        check("fill form in editor", vals.get("full_name") == "Ada Lovelace" and vals.get("agree") not in ("Off", False), str(vals))

        # Signature: type a name, place it, apply
        page.goto(BASE + "/fill-and-sign")
        page.locator("input[type=file]").first.set_input_files(str(F["text"]))
        p1 = page.get_by_role("region", name="Page 1")
        expect(p1).to_be_visible(timeout=30000)
        page.wait_for_timeout(1000)
        b = p1.bounding_box()
        page.mouse.click(b["x"] + b["width"] * 0.7, b["y"] + b["height"] * 0.55)
        page.get_by_role("tab", name="Type").click()
        page.get_by_label("Your name").fill("Ada Lovelace")
        page.get_by_role("button", name="Use signature").click()
        page.wait_for_timeout(500)
        page.screenshot(path=str(SHOTS / "signature.png"))
        page.get_by_role("button", name="Apply changes").click()
        expect(page.get_by_text("Your edited PDF is ready")).to_be_visible(timeout=60000)
        out = download_from(page, page.get_by_role("link", name="Download").first)
        d = fitz.open(str(out))
        imgs = d[0].get_image_info()
        check("typed signature placed", any(380 < i["bbox"][1] < 520 for i in imgs), str([tuple(round(v) for v in i["bbox"]) for i in imgs]))

        # Find & replace from the editor
        page.goto(BASE + "/edit-pdf")
        page.locator("input[type=file]").first.set_input_files(str(F["text"]))
        expect(page.get_by_role("region", name="Page 1")).to_be_visible(timeout=30000)
        page.get_by_role("button", name="Find & replace").click()
        page.get_by_label("Find", exact=True).fill("Quarterly")
        page.get_by_label("Replace with").fill("Annual")
        page.get_by_role("button", name="Replace all").click()
        expect(page.get_by_text("Replaced 12 occurrences.")).to_be_visible(timeout=60000)
        check("find & replace dialog", True)
        page.get_by_role("button", name="Close", exact=True).last.click()

        # Move an existing image (page 3) in the editor
        page.get_by_role("button", name="Select", exact=True).click()
        page.get_by_role("button", name="Go to page 3").click()
        page.wait_for_timeout(1500)
        img_btn = page.get_by_role("button", name="Select image").first
        expect(img_btn).to_be_visible(timeout=20000)
        ib = img_btn.bounding_box()
        img_btn.click()
        page.wait_for_timeout(300)
        page.mouse.move(ib["x"] + ib["width"] / 2, ib["y"] + ib["height"] / 2)
        page.mouse.down()
        page.mouse.move(ib["x"] + ib["width"] / 2 + 120, ib["y"] + ib["height"] / 2 + 150, steps=8)
        page.mouse.up()
        page.screenshot(path=str(SHOTS / "editor_image_move.png"))
        page.get_by_role("button", name="Apply changes").click()
        expect(page.get_by_text("Your edited PDF is ready")).to_be_visible(timeout=60000)
        out = download_from(page, page.get_by_role("link", name="Download").first)
        d = fitz.open(str(out))
        boxes = [i["bbox"] for i in d[2].get_image_info()]
        check("move existing image", any(b[0] > 90 and b[1] > 400 for b in boxes) and not any(abs(b[0] - 72) < 2 and abs(b[1] - 340) < 2 for b in boxes),
              str([tuple(round(v) for v in b) for b in boxes]))
        check("find & replace result kept", "Annual" in d[0].get_text() and "Quarterly" not in d[0].get_text())

        # OCR
        page.goto(BASE + "/ocr")
        page.locator("input[type=file]").first.set_input_files(str(F["scanned"]))
        page.get_by_role("button", name="Recognise text").click()
        expect(page.get_by_text("Your file is ready")).to_be_visible(timeout=120000)
        page.screenshot(path=str(SHOTS / "ocr_done.png"))
        out = download_from(page, page.get_by_role("link", name="Download").first)
        d = fitz.open(str(out))
        check("ocr via UI", all("quick brown fox" in pg.get_text().lower() for pg in d))

        # Word to PDF
        page.goto(BASE + "/word-to-pdf")
        page.locator("input[type=file]").first.set_input_files(str(F["docx"]))
        page.get_by_role("button", name="Convert to PDF").click()
        expect(page.get_by_text("Your file is ready")).to_be_visible(timeout=120000)
        out = download_from(page, page.get_by_role("link", name="Download").first)
        check("word to pdf via UI", "Project Proposal" in fitz.open(str(out))[0].get_text())

        # Pasted HTML to PDF
        page.goto(BASE + "/html-to-pdf")
        page.get_by_label("Paste HTML (optional)").fill("<h1>Invoice 77</h1><p>Thanks!</p>")
        page.get_by_role("button", name="Convert to PDF").click()
        expect(page.get_by_text("Your file is ready")).to_be_visible(timeout=120000)
        out = download_from(page, page.get_by_role("link", name="Download").first)
        check("html to pdf via UI", "Invoice 77" in fitz.open(str(out))[0].get_text())

        # PDF to Excel
        page.goto(BASE + "/pdf-to-excel")
        page.locator("input[type=file]").first.set_input_files(str(F["text"]))
        page.get_by_role("button", name="Convert to Excel").click()
        expect(page.get_by_text("Your file is ready")).to_be_visible(timeout=120000)
        out = download_from(page, page.get_by_role("link", name="Download").first)
        from openpyxl import load_workbook
        rows = [[c.value for c in r] for ws in load_workbook(str(out)).worksheets for r in ws.iter_rows()]
        check("pdf to excel via UI", ["West", 2450, 2600, 2710] in rows)

        # Workflow preset
        page.goto(BASE + "/workflows")
        page.get_by_role("button", name="Archive copy").click()
        page.locator("input[type=file]").first.set_input_files([str(F["text"]), str(F["form"])])
        page.wait_for_timeout(2500)
        page.screenshot(path=str(SHOTS / "workflow.png"))
        page.get_by_role("button", name="Run workflow").click()
        expect(page.get_by_text("2 files are ready")).to_be_visible(timeout=90000)
        check("workflow archive preset (batch of 2)", True)

        # Mobile layout
        m = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True)
        mp = m.new_page()
        mp.goto(BASE + "/")
        mp.screenshot(path=str(SHOTS / "mobile_home.png"))
        mp.goto(BASE + "/merge")
        mp.screenshot(path=str(SHOTS / "mobile_merge.png"))
        overflow = mp.evaluate("document.documentElement.scrollWidth > window.innerWidth + 1")
        check("mobile: no horizontal overflow", not overflow)

        relevant = [e for e in errors if "favicon" not in e]
        check("no console/page errors", not relevant, "; ".join(relevant[:3]))
        browser.close()
    failed = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(failed)}/{len(results)} UI checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(run())
