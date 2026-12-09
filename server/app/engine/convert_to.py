"""Convert images, Office documents and HTML/web pages to PDF."""
from __future__ import annotations

import ipaddress
import os
import shutil
import socket
import subprocess
import tempfile
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

import pymupdf as fitz
from pydantic import Field

from ..config import settings
from .common import MM, Context, Input, Output, UserError, image_to_pdf_doc, paper_size, stem_of
from .registry import Options, op


# ---------------------------------------------------------------------------
# Images -> PDF
# ---------------------------------------------------------------------------

class ImagesOptions(Options):
    page_size: str = "fit"  # fit (page = image size) or a paper name
    orientation: Literal["auto", "portrait", "landscape"] = "auto"
    margin_mm: float = Field(0, ge=0, le=100)
    combine: bool = True


@op("image_to_pdf", options=ImagesOptions, kinds=("image",), per_file=False, pdf_to_pdf=False)
def image_to_pdf(ctx: Context, inputs: list[Input], o: ImagesOptions) -> list[Output]:
    combined = fitz.open()
    outs = []
    m = o.margin_mm * MM
    for k, inp in enumerate(inputs):
        ctx.progress(k / len(inputs), f"Adding {inp.name}")
        img_doc = image_to_pdf_doc(inp.path, inp.name)
        target = combined if o.combine else fitz.open()
        for i, ipage in enumerate(img_doc):
            iw, ih = ipage.rect.width, ipage.rect.height
            if o.page_size == "fit":
                w, h = iw + 2 * m, ih + 2 * m
            else:
                if o.orientation == "auto":
                    orient = "landscape" if iw > ih else "portrait"
                else:
                    orient = o.orientation
                w, h = paper_size(o.page_size, orient)
            page = target.new_page(width=w, height=h)
            box = fitz.Rect(m, m, w - m, h - m)
            if box.is_empty:
                raise UserError("The margin is larger than the page.")
            page.show_pdf_page(box, img_doc, i, keep_proportion=True)
        if not o.combine:
            outs.append(ctx.save_pdf(target, f"{inp.stem}.pdf", garbage=3))
    if o.combine:
        name = f"{inputs[0].stem}.pdf" if len(inputs) == 1 else f"{inputs[0].stem}_and_{len(inputs) - 1}_more.pdf"
        outs.append(ctx.save_pdf(combined, name, garbage=4))
    return outs


# ---------------------------------------------------------------------------
# Office -> PDF (LibreOffice headless; HTML-render fallback for .docx)
# ---------------------------------------------------------------------------

class OfficeOptions(Options):
    pass


def soffice_convert(src: Path, workdir: Path, timeout: int = 240) -> Path:
    exe = settings.soffice
    if not exe:
        raise FileNotFoundError("LibreOffice not installed")
    profile = workdir / "lo_profile"
    profile.mkdir(parents=True, exist_ok=True)
    outdir = workdir / "lo_out"
    outdir.mkdir(exist_ok=True)
    # Copy to an ASCII-safe name: LibreOffice handles exotic paths poorly on some platforms.
    safe = workdir / ("input" + src.suffix.lower())
    shutil.copyfile(src, safe)
    cmd = [exe, f"-env:UserInstallation={profile.resolve().as_uri()}", "--headless", "--norestore",
           "--nolockcheck", "--nodefault", "--nofirststartwizard", "--convert-to", "pdf", "--outdir",
           str(outdir), str(safe)]
    try:
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout, check=False,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired as exc:
        raise UserError("The document took too long to convert.") from exc
    result = outdir / "input.pdf"
    if not result.exists() or result.stat().st_size == 0:
        raise UserError("The document could not be converted. It may be damaged or password protected.")
    return result


def _docx_via_html(src: Path, workdir: Path) -> Path:
    import mammoth
    with open(src, "rb") as fh:
        html = mammoth.convert_to_html(fh).value
    page = ("<!doctype html><html><head><meta charset='utf-8'><style>body{font-family:Calibri,Arial,sans-serif;"
            "font-size:11pt;line-height:1.4} table{border-collapse:collapse} td,th{border:1px solid #999;"
            "padding:4px} img{max-width:100%}</style></head><body>" + html + "</body></html>")
    out = workdir / "docx.pdf"
    render_html(page, None, out, HtmlOptions())
    return out


@op("office_to_pdf", options=OfficeOptions, kinds=("office", "text"), per_file=True, pdf_to_pdf=False)
def office_to_pdf(ctx: Context, inp: Input, o: OfficeOptions) -> list[Output]:
    ctx.tmpdir.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(dir=ctx.tmpdir))
    try:
        ctx.progress(0.1, "Converting with the office engine")
        meta = {}
        if settings.soffice:
            result = soffice_convert(inp.path, work)
        elif inp.name.lower().endswith(".docx"):
            result = _docx_via_html(inp.path, work)
            meta["warning"] = "Converted with the basic engine; install LibreOffice for full layout fidelity."
        else:
            raise UserError("Office conversion is not available on this server (LibreOffice is not installed).")
        path, name = ctx.out_path(f"{inp.stem}.pdf")
        shutil.move(str(result), path)
        return [Output(path, name, meta)]
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ---------------------------------------------------------------------------
# HTML / URL -> PDF (headless Chromium via Playwright)
# ---------------------------------------------------------------------------

class HtmlOptions(Options):
    url: str = ""
    html: str = ""  # pasted HTML
    page_size: Literal["A4", "Letter", "Legal", "A3", "A5", "Tabloid"] = "A4"
    landscape: bool = False
    margin_mm: float = Field(10, ge=0, le=100)
    background: bool = True
    scale: float = Field(1.0, ge=0.1, le=2.0)
    viewport_width: int = Field(1280, ge=320, le=3840)
    media: Literal["print", "screen"] = "screen"
    single_page: bool = False  # one long page instead of paginated output


def _is_public_host(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast
                or ip.is_unspecified):
            return False
    return True


def check_url(url: str) -> str:
    u = urlparse(url.strip())
    if u.scheme not in ("http", "https") or not u.hostname:
        raise UserError("Enter a full web address starting with http:// or https://")
    if not settings.allow_url_fetch:
        raise UserError("Converting web pages by address is disabled on this server.")
    if not _is_public_host(u.hostname):
        raise UserError("That address points to a private or local network and cannot be converted.")
    return url.strip()


def _launch(p):
    chans = [settings.browser_channel] if settings.browser_channel not in ("", "auto") else \
        ["msedge", "chrome", None]
    last = None
    for ch in chans:
        try:
            if ch is None:
                return p.chromium.launch(headless=True)
            if os.path.exists(ch):
                return p.chromium.launch(headless=True, executable_path=ch)
            return p.chromium.launch(headless=True, channel=ch)
        except Exception as exc:  # try the next browser
            last = exc
    raise UserError("No headless browser is available for HTML conversion.") from last


def render_html(html: str | None, url: str | None, out: Path, o: HtmlOptions) -> None:
    from playwright.sync_api import sync_playwright

    def guard(route):
        req_url = route.request.url
        scheme = urlparse(req_url).scheme
        if scheme in ("data", "blob", "about"):
            return route.continue_()
        if scheme in ("http", "https"):
            host = urlparse(req_url).hostname or ""
            if settings.allow_url_fetch and _is_public_host(host):
                return route.continue_()
        return route.abort()

    with sync_playwright() as p:
        browser = _launch(p)
        try:
            context = browser.new_context(viewport={"width": o.viewport_width, "height": 900},
                                          java_script_enabled=True, accept_downloads=False,
                                          service_workers="block")
            page = context.new_page()
            page.route("**/*", guard)
            page.emulate_media(media=o.media)
            if url:
                try:
                    page.goto(url, wait_until="networkidle", timeout=45_000)
                except Exception:
                    try:
                        page.goto(url, wait_until="load", timeout=30_000)
                    except Exception as exc:
                        raise UserError("The web page could not be loaded.") from exc
            else:
                page.set_content(html or "", wait_until="networkidle", timeout=45_000)
            margin = f"{o.margin_mm}mm"
            kwargs = dict(print_background=o.background, scale=o.scale,
                          margin={"top": margin, "bottom": margin, "left": margin, "right": margin})
            if o.single_page:
                height = page.evaluate("Math.ceil(document.documentElement.scrollHeight)")
                width = page.evaluate("Math.ceil(document.documentElement.scrollWidth)")
                kwargs.update(width=f"{width}px", height=f"{min(height + 2, 19000)}px")
            else:
                kwargs.update(format=o.page_size, landscape=o.landscape)
            page.pdf(path=str(out), **kwargs)
        finally:
            browser.close()


@op("html_to_pdf", options=HtmlOptions, kinds=("html", "text"), min_inputs=0, max_inputs=20, per_file=False,
    pdf_to_pdf=False)
def html_to_pdf(ctx: Context, inputs: list[Input], o: HtmlOptions) -> list[Output]:
    jobs: list[tuple[str | None, str | None, str]] = []
    for inp in inputs:
        raw = inp.path.read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("cp1252", errors="replace")
        if inp.kind == "text":
            from html import escape
            text = f"<pre style='white-space:pre-wrap;font-family:monospace'>{escape(text)}</pre>"
        jobs.append((text, None, f"{inp.stem}.pdf"))
    if o.url:
        host = urlparse(o.url).hostname or "page"
        jobs.append((None, check_url(o.url), f"{host}.pdf"))
    if o.html.strip():
        jobs.append((o.html, None, "document.pdf"))
    if not jobs:
        raise UserError("Upload an HTML file, enter a web address, or paste HTML.")
    outs = []
    for k, (html, url, name) in enumerate(jobs):
        ctx.progress(k / len(jobs), "Rendering " + (url or name))
        path, display = ctx.out_path(name)
        render_html(html, url, path, o)
        outs.append(Output(path, display))
    return outs


def office_available() -> bool:
    return bool(settings.soffice)


def stem(name: str) -> str:
    return stem_of(name)
