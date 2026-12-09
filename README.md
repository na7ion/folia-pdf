# Folia — PDF toolkit

A self-hosted web application for editing, signing, merging, splitting, compressing, converting,
securing and OCR-ing PDF documents. Every tool processes real files on the server and returns real
output files; there is no mock processing.

```
folia-pdf/
├─ server/                 Python 3.12 · FastAPI · PyMuPDF engine
│  ├─ app/
│  │  ├─ main.py           HTTP API, session cookie, security headers, SPA hosting
│  │  ├─ storage.py        session-scoped temp storage + automatic expiry
│  │  ├─ validation.py     content sniffing (never trusts extensions), zip-bomb checks
│  │  ├─ jobs.py           process-pool job runner, progress files, crash recovery
│  │  └─ engine/           one registry, ~45 operations in shared modules
│  │     ├─ registry.py    @op decorator, option validation (pydantic), batch, output validation
│  │     ├─ common.py      open/save, page ranges, fonts, rotation-safe text drawing
│  │     ├─ organize.py    compose (visual organizer), rotate/delete/extract/duplicate, mix, insert
│  │     ├─ merge.py       merge + bookmarks, TOC page, filename footers, form handling
│  │     ├─ split.py       pages/ranges/N/odd-even/bookmarks/size/text, split two-page scans
│  │     ├─ compress.py    image downsampling/recompression, font subsetting, object streams
│  │     ├─ convert_from.py  PDF → Word/Excel/CSV/PowerPoint/JPG/PNG/TIFF/text/Markdown
│  │     ├─ convert_to.py  images/Office/HTML/URL → PDF
│  │     ├─ security.py    AES-256/128, RC4 encryption, permissions, unlock
│  │     ├─ pages.py       crop, resize, margins, flip, grayscale, N-up, metadata, bookmarks,
│  │     │                 extract images, remove annotations, flatten, repair
│  │     ├─ stamp.py       headers/footers, page numbers, Bates numbering, watermarks
│  │     ├─ ocr.py         Tesseract OCR, orientation detection, deskew, invisible text layer
│  │     ├─ edit.py        editor back end: inspect pages, apply edits, find & replace, forms
│  │     └─ workflow.py    chained operations over many files
│  └─ tests/               engine + API tests (pytest) and a browser E2E script
└─ web/                    React 19 · TypeScript · Vite · Tailwind 4 · pdf.js
   └─ src/
      ├─ lib/tools.ts      declarative catalogue of every tool and its settings
      ├─ pages/            Home, ToolPage (generic), Editor, Organize, Workflow
      ├─ editor/           page view, objects + handles, properties, signature pad
      └─ components/       upload queue, settings form renderer, results, icons
```

## Running it

Requirements: Python 3.11+, Node 20+, and for the tools that need them:

| Component | Needed for | Windows | Debian/Ubuntu |
|---|---|---|---|
| Tesseract 5 | OCR tools | `winget install UB-Mannheim.TesseractOCR` | `apt install tesseract-ocr` |
| LibreOffice | Word/Excel/PowerPoint → PDF | `winget install TheDocumentFoundation.LibreOffice` | `apt install libreoffice-core libreoffice-writer libreoffice-calc libreoffice-impress` |
| Chromium-based browser | HTML/URL → PDF | Edge is preinstalled | `python -m playwright install chromium` |

Tools whose dependency is missing show a clear notice and refuse to run; nothing pretends to work.

```bash
# back end
python -m venv .venv
.venv/Scripts/pip install pymupdf pymupdf-fonts pikepdf pillow fastapi "uvicorn[standard]" \
    pdf2docx python-docx python-pptx openpyxl mammoth playwright numpy opencv-python-headless
# front end
cd web && npm install && npm run build && cd ..
# start (serves the built front end and the API on one port)
cd server && ../.venv/Scripts/python -m uvicorn app.main:app --host 127.0.0.1 --port 8600
```

On Windows, `.\start.ps1` starts it for this computer **and the local network** (it prints the
addresses, e.g. `http://172.16.1.142:8600`); `.\start.ps1 -LocalOnly` restricts it to this computer.
`.\allow-network.ps1` adds a Windows Firewall rule (admin prompt) opening port 8600 to the local subnet
only; `.\allow-network.ps1 -Remove` takes it away. Independently of the firewall, the app refuses
requests from outside private address ranges (`FOLIA_ALLOWED_NETWORKS`). There is no login, so
everyone on the network can use it.

Open http://127.0.0.1:8600. For front-end development run `npm run dev` in `web/` (Vite proxies `/api`
to port 8600).

Extra OCR languages: put `*.traineddata` files (e.g. from `tesseract-ocr/tessdata_fast`) plus the
`configs/` folder in `var/tessdata/`. This install ships English plus 28 other languages there.

### Configuration (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `FOLIA_RETENTION_MINUTES` | 60 | Uploaded and generated files are deleted after this long |
| `FOLIA_MAX_UPLOAD_MB` | 200 | Per-file upload limit |
| `FOLIA_MAX_PAGES` | 3000 | Page limit per document |
| `FOLIA_MAX_FILES_PER_JOB` | 50 | Files per task |
| `FOLIA_MAX_SESSION_MB` | 2000 | Storage per browser session |
| `FOLIA_WORKERS` | CPU count − 1 (2–6) | Worker processes |
| `FOLIA_JOB_TIMEOUT_S` | 900 | Tasks running longer are reported as failed |
| `FOLIA_DATA_DIR` | `var/data` | Temporary storage (wiped at start-up) |
| `FOLIA_TESSERACT`, `FOLIA_SOFFICE` | auto-detected | Paths to the binaries |
| `FOLIA_ALLOW_URL_FETCH` | 1 | Set to 0 to disable URL → PDF |
| `FOLIA_ALLOWED_NETWORKS` | loopback + private ranges | Client networks allowed to connect (comma-separated CIDRs) |

## Hosting on Render (from GitHub)

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/na7ion/folia-pdf)

The repository includes a `Dockerfile` (front end build + Python, Tesseract with 29 languages,
LibreOffice and headless Chromium) and a `render.yaml` Blueprint.

1. On https://dashboard.render.com choose **New → Blueprint**, connect GitHub and pick this repository.
2. Render builds the image and deploys it; every push to `main` redeploys automatically.

The container accepts clients from any network (`FOLIA_ALLOWED_NETWORKS=0.0.0.0/0,::/0`), so the
hosted copy is open to anyone with the link. Render's free plan has 512 MB RAM and sleeps after 15
idle minutes (the first visit afterwards takes about a minute). Large OCR jobs and Office/HTML
conversions may run out of memory on it; a paid instance removes that limit. Run it elsewhere with
`docker build -t folia . && docker run -p 8600:8600 folia`.

## Privacy and security design

- **Temporary, session-bound storage.** Each browser gets a random HttpOnly, SameSite=Strict session
  cookie. Files live in `var/data/<session>/` and are reachable only through that session; IDs are
  random 144-bit tokens and are checked against the session on every request. Nothing is served from
  a public static path.
- **Automatic deletion** after `FOLIA_RETENTION_MINUTES` (sweeper runs every minute), on request
  ("Your files → Delete all my files now"), and on server start.
- **Upload validation:** type detected from file contents; office files are checked for zip bombs;
  images for decompression bombs; PDFs are opened in a worker to verify they're readable and within
  page limits; file names are sanitised (no path traversal).
- **Isolation:** all document parsing happens in separate worker processes (MuPDF is not thread-safe);
  a crashing worker is replaced and the task reports a clear error.
- **No content in logs.** Errors log only the exception type and code location.
- **HTML/URL conversion** blocks `file:` URLs and every request to private, loopback, link-local
  or reserved addresses (SSRF protection), including sub-resources.
- **Response headers:** strict CSP, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
  no-referrer; user-supplied HTML/text is never served inline.
- Passwords for protected PDFs are held in memory only; saved workflows never store passwords.

## Feature checklist

✅ = implemented and covered by an automated test against real files
(`server/tests/test_engine.py`, `test_api.py`, browser script `tests/e2e_ui.py`).

**Edit & sign** (editor workspace: thumbnails, toolbar, properties panel, zoom, page navigation, undo/redo)
- ✅ Edit existing text (click a line, retype; original glyphs are removed, new text written at the same baseline)
- ✅ Add text anywhere; font family, size, colour, bold, italic, underline, alignment, rotation
- ✅ Add, move, resize, rotate images; move/resize/delete **existing** images (only on that page)
- ✅ Insert hyperlinks (web or page); edit or remove existing links
- ✅ Shapes: rectangle, ellipse, line, arrow, freehand drawing
- ✅ Highlight, underline, strike-out (standard PDF annotations snapped to text lines); comments
- ✅ Whiteout and true redaction (content under the box is removed, not just covered)
- ✅ Find & replace across the document (case and whole-word options)
- ✅ Fill existing form fields (text, checkbox, radio, dropdown, list)
- ✅ Create form fields (text, multi-line, checkbox, radio, dropdown, list; required flag)
- ✅ Signatures: draw (pressure-aware), type (three script styles), upload (white background removal)
- ✅ Apply and download; keep editing the new version

**Merge & organize**
- ✅ Merge PDFs and images, drag-and-drop file order, per-file page ranges
- ✅ Visual page organizer: reorder, rotate, delete, duplicate, insert blank pages, multi-select
- ✅ Move pages between documents (one lane per output document), extract selection
- ✅ Merge form fields (join or rename duplicates), flatten or drop them
- ✅ Bookmarks per file (keeping existing ones nested), clickable table-of-contents page
- ✅ Cover/back pages and separator sheets (Insert pages), file name in page footers
- ✅ Alternate & mix (reverse order, pages per turn, repeat shorter)

**Split**: ✅ every page · after pages · custom ranges · every N · odd/even · by bookmark level (with
title filter) · by maximum size · when text in a selected area changes (files named after it) · before
pages matching text · two-page scans in half (vertical/horizontal, RTL, cover kept whole) · download
each or ZIP

**Compress**: ✅ light/balanced/strong/custom (resolution, JPEG quality), grayscale, metadata removal,
font subsetting, before/after sizes and percentage; never returns a larger file

**Convert from PDF**: ✅ Word (.docx via pdf2docx) · Excel (.xlsx, table detection with numeric cells) ·
CSV · PowerPoint (.pptx with editable text boxes over a text-free background) · JPG · PNG
(transparency) · TIFF (multi-page, group-4 B/W) · text (plain, layout-preserving, Markdown)

**Convert to PDF**: ✅ Word/Excel/PowerPoint/ODF/RTF (LibreOffice headless) · JPG/PNG/TIFF/GIF/BMP/WebP
(page size, orientation, margins) · HTML files, pasted HTML and web addresses (headless Chromium)

**Security**: ✅ open password · owner password · print/copy/edit/annotate/forms/assembly/accessibility
permissions · AES-256/AES-128/RC4 · unlock with password · remove usage restrictions (with
authorisation confirmation) · flatten forms/annotations · text or image watermarks (angle, opacity,
position, tiling, behind/over content)

**Page tools**: ✅ crop (drawn box, auto white-margin trim, exact margins) · resize (paper sizes, custom,
fit/stretch/canvas) · add margins · rotate · flip · grayscale (vector colours rewritten, text stays text) ·
headers & footers (six positions, placeholders) · page numbers (styles, start, ranges, mirrored) ·
Bates numbering across files · bookmarks (edit by hand or generate from headings) · metadata ·
extract images · remove annotations by type · repair (MuPDF rebuild, qpdf fallback) · N-up (2–16 per
sheet)

**OCR**: ✅ searchable PDFs with an invisible, position-accurate text layer on the *original* page
(images are never re-encoded) · 29 languages, up to 5 at once · automatic orientation (Tesseract OSD) ·
deskew applied as a lossless content transform · text extraction to .txt · skip pages that already have
text, or force

**Automation**: ✅ workflows chaining any PDF→PDF tools with a final conversion step · presets · saved
workflows (browser storage) · batch processing: every single-file tool accepts many files and returns
a ZIP

## Testing

```bash
cd server
../.venv/Scripts/python -m pytest tests -q --ignore=tests/e2e_ui.py --ignore=tests/bench.py   # 50 engine + API tests
../.venv/Scripts/python -m tests.e2e_ui http://127.0.0.1:8600         # 21 browser checks (server running)
../.venv/Scripts/python -m tests.bench                                # large-document benchmark
```

The tests generate realistic fixtures (multi-page reports with headings, tables, images, links and
bookmarks; forms; rotated pages; skewed and sideways scans; two-page spreads; invoices; encrypted,
restricted and corrupted files; DOCX; HTML) and verify outputs by reopening them with MuPDF **and**
qpdf, checking page order, text, rotations, encryption, table cells, image positions and more.

### Large documents

Measured on this machine with a 600-page, 4.7 MB PDF containing an image on every page:

| Operation | Time | | Operation | Time |
|---|---|---|---|---|
| Merge (2 × 600 pages, bookmarks, TOC page) | 1.3 s | | Compress (balanced) | 3.0 s |
| Split into 600 single-page files | 10 s | | Grayscale | 3.6 s |
| Split every 50 pages / by bookmarks | 2.3 s / 2.0 s | | Page numbers | 2.2 s |
| Split by size (2 MB parts → 150 files) | 24 s | | Watermark | 8.7 s |
| Extract odd pages | 2.0 s | | N-up (4 per sheet) | 4.8 s |
| Alternate & mix (1,200 pages) | 2.8 s | | Protect (AES-256) | 1.7 s |
| Resize 300 of 600 pages | 1.9 s | | 100 pages to JPG (72 dpi) | 4.5 s |
| OCR, 20 scanned pages | 45–75 s | | Extract text, 600 pages | 19 s |

Engine notes behind these numbers: pages are copied with as few `insert_pdf` calls as possible
(whole-document copy + `select()` for arbitrary orders), the expensive form-field pass is skipped for
documents without forms, shared images are optimised once and rewritten in place, and outputs are
validated in memory before being written (re-reading fresh files is slow under real-time antivirus
scanning). The editor and organizer render pages and thumbnails only as they scroll into view.

## Known limitations

- **Editing existing text** uses the closest standard font (Helvetica, Times, Courier, or Noto for
  non-Latin scripts) because embedded fonts are usually subsets without the new characters. Text does
  not reflow: a longer replacement can run into the following words (this also applies to find & replace).
- **Resize, add margins, flip and N-up** place each page as a form object on a new page, so links and
  annotations on the affected pages are not carried over (the visible content is).
- **Grayscale** rewrites RGB/CMYK colour operators and images; gradient shadings and spot-colour
  patterns keep their colours.
- **Conversion fidelity** (PDF → Word/PowerPoint) depends on the source layout; scanned PDFs need OCR
  first (the tools warn when no text layer is found). XFA forms are not supported.
- **Task timeout** marks a task as failed after `FOLIA_JOB_TIMEOUT_S`; the worker process finishes
  that task in the background before taking new work.
- Moving an existing image that is drawn from inside a form XObject falls back to blanking the image
  object, which affects every page that shares it.
