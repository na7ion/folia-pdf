"""HTTP API and static front end."""
from __future__ import annotations

import ipaddress
import logging
import os
import secrets
import threading
import time
import urllib.parse
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from .config import settings
from .jobs import get_manager, shutdown_manager
from .storage import FileRecord, get_store, safe_filename, valid_id
from .validation import InvalidFile, sniff

log = logging.getLogger("folia")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

COOKIE = "folia_sid"
ALLOWED_NETWORKS = [ipaddress.ip_network(n, strict=False) for n in settings.allowed_networks]


def client_allowed(host: str | None) -> bool:
    """True when the client address belongs to one of the allowed (local) networks."""
    if not host:
        return False
    try:
        ip = ipaddress.ip_address(host.split("%")[0])
    except ValueError:
        return False
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return any(ip in net for net in ALLOWED_NETWORKS)


@asynccontextmanager
async def lifespan(app: FastAPI):
    store = get_store()
    manager = get_manager()
    # Warm up one worker so the first request is quick.
    threading.Thread(target=lambda: manager.call(_noop), daemon=True).start()

    def sweep_loop() -> None:
        while True:
            time.sleep(60)
            try:
                store.sweep()
                manager.sweep()
            except Exception:
                log.exception("sweep failed")

    threading.Thread(target=sweep_loop, name="folia-sweeper", daemon=True).start()
    yield
    shutdown_manager()


def _noop() -> bool:
    return True


app = FastAPI(title="Folia PDF", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


# ---------------------------------------------------------------------------
# Session cookie + security headers
# ---------------------------------------------------------------------------

@app.middleware("http")
async def session_and_headers(request: Request, call_next):
    if not client_allowed(request.client.host if request.client else None):
        return JSONResponse({"error": "Folia only accepts connections from this computer and the local network."},
                            status_code=403)
    sid = request.cookies.get(COOKIE)
    new_sid = None
    if not sid or not valid_id(sid):
        sid = new_sid = secrets.token_urlsafe(24)
    request.state.sid = sid
    response = await call_next(request)
    if new_sid:
        response.set_cookie(COOKIE, new_sid, httponly=True, samesite="strict", secure=request.url.scheme == "https",
                            max_age=7 * 24 * 3600, path="/")
    h = response.headers
    h.setdefault("X-Content-Type-Options", "nosniff")
    h.setdefault("Referrer-Policy", "no-referrer")
    h.setdefault("X-Frame-Options", "DENY")
    h.setdefault("Content-Security-Policy",
                 "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; "
                 "img-src 'self' data: blob:; font-src 'self' data:; worker-src 'self' blob:; connect-src 'self'; "
                 "frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'")
    if request.url.path.startswith("/api/"):
        h.setdefault("Cache-Control", "no-store")
    return response


def _sid(request: Request) -> str:
    return request.state.sid


def _file(request: Request, fid: str) -> FileRecord:
    rec = get_store().get(_sid(request), fid)
    if not rec:
        raise HTTPException(404, "File not found or expired.")
    return rec


# ---------------------------------------------------------------------------
# Capabilities
# ---------------------------------------------------------------------------

def _browser_available() -> bool:
    candidates = [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                  r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
                  r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                  "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser",
                  "/usr/bin/microsoft-edge"]
    if any(os.path.exists(c) for c in candidates):
        return True
    pw = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH", Path.home() / "AppData/Local/ms-playwright"))
    return pw.exists() and any(pw.glob("chromium*"))


@app.get("/api/capabilities")
def capabilities():
    from .engine.ocr import available_languages
    langs = available_languages()
    return {
        "ocr": bool(langs), "ocr_languages": langs, "office": bool(settings.soffice),
        "html": _browser_available(), "url_fetch": settings.allow_url_fetch,
        "limits": {"max_upload_mb": settings.max_upload_mb, "max_pages": settings.max_pages,
                   "max_files": settings.max_files_per_job},
        "retention_minutes": settings.retention_minutes,
    }


@app.get("/api/tools")
def tools():
    from .engine import load_all  # noqa: F401
    from .engine.registry import OPS
    return [{"name": s.name, "kinds": s.kinds, "min_inputs": s.min_inputs, "max_inputs": s.max_inputs,
             "per_file": s.per_file, "pdf_to_pdf": s.pdf_to_pdf} for s in OPS.values()]


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------

@app.post("/api/files")
async def upload(request: Request):
    sid = _sid(request)
    store = get_store()
    raw_name = urllib.parse.unquote(request.headers.get("x-file-name", "") or "upload")
    name = safe_filename(raw_name, "upload")
    limit = settings.max_upload_mb * 1024 * 1024
    declared = int(request.headers.get("content-length") or 0)
    if declared > limit:
        raise HTTPException(413, f"Files can be at most {settings.max_upload_mb} MB.")
    if store.session_usage(sid) + declared > settings.max_session_mb * 1024 * 1024:
        raise HTTPException(413, "Your session storage is full. Delete some files or wait for them to expire.")
    fid, path = store.new_file_slot(sid, name)
    size = 0
    try:
        with open(path, "wb") as fh:
            async for chunk in request.stream():
                size += len(chunk)
                if size > limit:
                    raise HTTPException(413, f"Files can be at most {settings.max_upload_mb} MB.")
                fh.write(chunk)
        if size == 0:
            raise HTTPException(400, "The file is empty.")
        try:
            kind = sniff(path, name)
        except InvalidFile as exc:
            raise HTTPException(415, str(exc)) from exc
        from .engine.probe import probe
        info = await run_in_threadpool(get_manager().call, probe, str(path), kind)
        if not info.get("ok"):
            raise HTTPException(422, info.get("error") or "The file could not be read.")
    except BaseException:
        import shutil
        shutil.rmtree(path.parent, ignore_errors=True)
        raise
    rec = FileRecord(id=fid, session=sid, name=name, path=path, size=size, kind=kind, pages=info.get("pages"),
                     encrypted=bool(info.get("encrypted")),
                     meta={k: info[k] for k in ("restricted", "repaired", "width", "height") if info.get(k)})
    store.add(rec)
    return rec.public()


class PasswordBody(BaseModel):
    password: str = Field(max_length=256)


@app.post("/api/files/{fid}/password")
def set_password(fid: str, body: PasswordBody, request: Request):
    rec = _file(request, fid)
    from .engine.probe import check_password
    res = get_manager().call(check_password, str(rec.path), body.password)
    if not res.get("ok"):
        raise HTTPException(403, "Incorrect password.")
    rec.password = body.password
    rec.pages = res.get("pages")
    return rec.public()


@app.get("/api/files")
def list_files(request: Request):
    return [r.public() for r in sorted(get_store().list(_sid(request)), key=lambda r: r.created)]


@app.get("/api/files/{fid}")
def file_info(fid: str, request: Request):
    return _file(request, fid).public()


def _serve(rec: FileRecord, inline: bool) -> FileResponse:
    media = {"pdf": "application/pdf", "image": None}.get(rec.kind)
    if rec.kind in ("html", "text", "zip", "office", "other"):
        inline = False  # never render user-supplied markup in our origin
        media = "application/octet-stream"
    disp = "inline" if inline else "attachment"
    quoted = urllib.parse.quote(rec.name)
    ascii_name = rec.name.encode("ascii", "replace").decode().replace('"', "_")
    return FileResponse(rec.path, media_type=media, headers={
        "Content-Disposition": f"{disp}; filename=\"{ascii_name}\"; filename*=UTF-8''{quoted}",
        "Cache-Control": "private, no-store"})


@app.get("/api/files/{fid}/content")
def file_content(fid: str, request: Request):
    return _serve(_file(request, fid), inline=True)


@app.get("/api/files/{fid}/download")
def file_download(fid: str, request: Request):
    return _serve(_file(request, fid), inline=False)


@app.delete("/api/files/{fid}")
def delete_file(fid: str, request: Request):
    if not get_store().delete(_sid(request), fid):
        raise HTTPException(404, "File not found.")
    return {"ok": True}


@app.delete("/api/session")
def delete_session(request: Request):
    sid = _sid(request)
    n = get_store().delete_session(sid)
    get_manager().forget_session(sid)
    return {"ok": True, "deleted": n}


# ---------------------------------------------------------------------------
# Inspection (editor / organizer helpers)
# ---------------------------------------------------------------------------

class InspectBody(BaseModel):
    file: str
    pages: list[int] | None = Field(default=None, max_length=50)


@app.post("/api/inspect")
def inspect(body: InspectBody, request: Request):
    rec = _file(request, body.file)
    if rec.kind != "pdf":
        raise HTTPException(400, "Only PDF files can be inspected.")
    from .engine.probe import inspect as _inspect
    res = get_manager().call(_inspect, str(rec.path), rec.password, body.pages, timeout=120)
    if not res.get("ok"):
        raise HTTPException(422, res.get("error") or "The document could not be read.")
    res.pop("ok", None)
    return res


# ---------------------------------------------------------------------------
# Jobs
# ---------------------------------------------------------------------------

class JobBody(BaseModel):
    tool: str = Field(max_length=40)
    files: list[str] = Field(default_factory=list)
    options: dict = Field(default_factory=dict)


def _resolve_file_refs(value, sid: str):
    """Replace {"$file": id} references inside options with server-side paths (session-checked)."""
    store = get_store()
    if isinstance(value, dict):
        if set(value) == {"$file"}:
            rec = store.get(sid, str(value["$file"]))
            if not rec:
                raise HTTPException(404, "A file used in the settings was not found or has expired.")
            return {"path": str(rec.path), "name": rec.name, "kind": rec.kind}
        return {k: _resolve_file_refs(v, sid) for k, v in value.items()}
    if isinstance(value, list):
        return [_resolve_file_refs(v, sid) for v in value]
    return value


def _job_json(job) -> dict:
    progress, message = job.progress()
    store = get_store()
    outs = [r.public() for r in (store.get(job.session, fid) for fid in job.outputs) if r]
    return {"id": job.id, "tool": job.tool, "status": job.status, "progress": 1.0 if job.status == "done" else progress,
            "message": message, "error": job.error, "outputs": outs,
            "elapsed": round((job.finished or time.time()) - job.created, 2)}


@app.post("/api/jobs")
def create_job(body: JobBody, request: Request):
    from .engine import load_all  # noqa: F401
    from .engine.common import Input, UserError
    from .engine.registry import OPS, check_inputs, parse_options

    sid = _sid(request)
    spec = OPS.get(body.tool)
    if not spec:
        raise HTTPException(404, "Unknown tool.")
    if len(body.files) > settings.max_files_per_job:
        raise HTTPException(400, f"At most {settings.max_files_per_job} files can be processed at once.")
    recs = [_file(request, f) for f in body.files]
    locked = [r.name for r in recs if r.encrypted and not r.password and body.tool != "unlock"]
    if locked:
        raise HTTPException(423, f"“{locked[0]}” is password protected. Enter its password first.")
    manager = get_manager()
    if manager.running_for(sid) >= 4:
        raise HTTPException(429, "Too many tasks are running. Wait for one to finish.")
    options = _resolve_file_refs(body.options, sid)
    inputs = [Input(r.path, r.name, r.kind, r.password, r.pages) for r in recs]
    try:
        check_inputs(spec, inputs)
        parse_options(spec, options)
        if body.tool == "workflow":
            from .engine.workflow import WorkflowOptions, validate_steps
            wf = WorkflowOptions.model_validate(options)
            validate_steps(wf.steps)
            for step in wf.steps:
                parse_options(OPS[step.tool], step.options)
    except UserError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(400, "Invalid settings.") from exc
    payload = [{"path": str(r.path), "name": r.name, "kind": r.kind, "password": r.password, "pages": r.pages}
               for r in recs]
    job = manager.submit(sid, body.tool, payload, options)
    return _job_json(job)


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str, request: Request):
    job = get_manager().get(_sid(request), job_id)
    if not job:
        raise HTTPException(404, "Task not found or expired.")
    return _job_json(job)


@app.get("/api/jobs/{job_id}/zip")
def job_zip(job_id: str, request: Request):
    sid = _sid(request)
    job = get_manager().get(sid, job_id)
    if not job or job.status != "done":
        raise HTTPException(404, "Task not found or not finished.")
    store = get_store()
    recs = [r for r in (store.get(sid, f) for f in job.outputs) if r]
    if not recs:
        raise HTTPException(410, "The results have expired.")
    zpath = job.dir / "results.zip"
    if not zpath.exists():
        tmp = zpath.with_suffix(".part")
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as zf:
            used: set[str] = set()
            for r in recs:
                name, i = r.name, 2
                while name.lower() in used:
                    stem, dot, ext = r.name.rpartition(".")
                    name = f"{stem} ({i}).{ext}" if dot else f"{r.name} ({i})"
                    i += 1
                used.add(name.lower())
                zf.write(r.path, name)
        tmp.replace(zpath)
    base = recs[0].name.rsplit(".", 1)[0]
    zname = f"{base}_and_{len(recs) - 1}_more.zip" if len(recs) > 1 else f"{base}.zip"
    quoted = urllib.parse.quote(zname)
    return FileResponse(zpath, media_type="application/zip", headers={
        "Content-Disposition": f"attachment; filename=\"results.zip\"; filename*=UTF-8''{quoted}"})


@app.get("/api/health")
def health():
    return {"ok": True}


# ---------------------------------------------------------------------------
# Front end (single-page app)
# ---------------------------------------------------------------------------

@app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "DELETE"])
def api_404(rest: str):
    raise HTTPException(404, "Not found.")


@app.get("/{path:path}")
def spa(path: str):
    root = settings.static_dir
    if not root.exists():
        return JSONResponse({"error": "Front end not built. Run `npm run build` in web/."}, status_code=503)
    target = (root / path).resolve()
    if path and target.is_file() and root.resolve() in target.parents:
        headers = {"Cache-Control": "public, max-age=31536000, immutable"} if "/assets/" in f"/{path}" else {}
        return FileResponse(target, headers=headers)
    return FileResponse(root / "index.html", headers={"Cache-Control": "no-cache"})


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    return JSONResponse({"error": exc.detail}, status_code=exc.status_code)


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    log.error("unhandled %s on %s", type(exc).__name__, request.url.path)
    return JSONResponse({"error": "Something went wrong on the server."}, status_code=500)


def run() -> None:  # pragma: no cover
    import uvicorn
    uvicorn.run("app.main:app", host=os.environ.get("FOLIA_HOST", "127.0.0.1"),
                port=int(os.environ.get("FOLIA_PORT", "8600")), workers=1)


if __name__ == "__main__":  # pragma: no cover
    run()
