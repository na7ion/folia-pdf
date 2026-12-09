"""Session-scoped temporary file storage with automatic expiry.

Files live under ``data_dir/<session>/<file id>/``. Every record is bound to the
browser session that created it; nothing is reachable without that session's
cookie, and nothing is ever served from a public static path. Records and their
bytes are deleted ``retention_minutes`` after creation (or on explicit request).
"""
from __future__ import annotations

import logging
import re
import secrets
import shutil
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from .config import settings

log = logging.getLogger("folia.storage")

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")


def new_id() -> str:
    return secrets.token_urlsafe(18)


def valid_id(value: str) -> bool:
    return bool(value) and bool(_ID_RE.match(value))


def safe_filename(name: str, default: str = "file") -> str:
    """Strip any path components and characters that are unsafe on common filesystems."""
    name = unicodedata.normalize("NFC", name or "")
    name = name.replace("\\", "/").split("/")[-1]
    name = re.sub(r"[\x00-\x1f<>:\"|?*]", "_", name).strip(" .")
    if not name:
        name = default
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    stem = stem[:120]
    return f"{stem}.{ext[:10]}" if ext else stem


@dataclass
class FileRecord:
    id: str
    session: str
    name: str
    path: Path
    size: int
    kind: str  # pdf | image | office | html | text | zip
    created: float = field(default_factory=time.time)
    pages: int | None = None
    encrypted: bool = False
    password: str | None = None  # kept in memory only, never written to disk
    origin: str = "upload"  # upload | result
    meta: dict = field(default_factory=dict)

    def public(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "size": self.size,
            "kind": self.kind,
            "pages": self.pages,
            "encrypted": self.encrypted and not self.password,
            "origin": self.origin,
            "expires": self.created + settings.retention_minutes * 60,
            **({"meta": self.meta} if self.meta else {}),
        }


class Store:
    def __init__(self) -> None:
        self._files: dict[str, FileRecord] = {}
        self._lock = threading.RLock()
        self.root = settings.data_dir
        self.root.mkdir(parents=True, exist_ok=True)
        # Anything left on disk from a previous run is orphaned: remove it.
        for child in self.root.iterdir():
            shutil.rmtree(child, ignore_errors=True) if child.is_dir() else child.unlink(missing_ok=True)

    # -- paths -------------------------------------------------------------
    def session_dir(self, session: str) -> Path:
        d = self.root / session
        d.mkdir(parents=True, exist_ok=True)
        return d

    def new_file_slot(self, session: str, name: str) -> tuple[str, Path]:
        fid = new_id()
        d = self.session_dir(session) / fid
        d.mkdir(parents=True)
        return fid, d / safe_filename(name)

    def scratch_dir(self, session: str, prefix: str = "job") -> Path:
        d = self.session_dir(session) / f"_{prefix}_{new_id()}"
        d.mkdir(parents=True)
        return d

    # -- records -----------------------------------------------------------
    def add(self, rec: FileRecord) -> FileRecord:
        with self._lock:
            self._files[rec.id] = rec
        return rec

    def get(self, session: str, fid: str) -> FileRecord | None:
        if not valid_id(fid):
            return None
        with self._lock:
            rec = self._files.get(fid)
        if rec is None or not secrets.compare_digest(rec.session, session):
            return None
        if not rec.path.exists():
            return None
        return rec

    def session_usage(self, session: str) -> int:
        with self._lock:
            return sum(r.size for r in self._files.values() if r.session == session)

    def list(self, session: str) -> list[FileRecord]:
        with self._lock:
            return [r for r in self._files.values() if r.session == session]

    def delete(self, session: str, fid: str) -> bool:
        rec = self.get(session, fid)
        if not rec:
            return False
        with self._lock:
            self._files.pop(fid, None)
        shutil.rmtree(rec.path.parent, ignore_errors=True)
        return True

    def delete_session(self, session: str) -> int:
        with self._lock:
            ids = [k for k, r in self._files.items() if r.session == session]
            for k in ids:
                self._files.pop(k, None)
        shutil.rmtree(self.root / session, ignore_errors=True)
        return len(ids)

    # -- expiry ------------------------------------------------------------
    def sweep(self) -> int:
        cutoff = time.time() - settings.retention_minutes * 60
        with self._lock:
            expired = [r for r in self._files.values() if r.created < cutoff]
            for r in expired:
                self._files.pop(r.id, None)
            live_sessions = {r.session for r in self._files.values()}
        for r in expired:
            shutil.rmtree(r.path.parent, ignore_errors=True)
        # Remove stale scratch dirs and empty session dirs.
        for sdir in list(self.root.iterdir()):
            if not sdir.is_dir():
                continue
            for child in list(sdir.iterdir()):
                try:
                    if child.name.startswith("_") and child.stat().st_mtime < cutoff:
                        shutil.rmtree(child, ignore_errors=True)
                except OSError:
                    pass
            try:
                if sdir.name not in live_sessions and not any(sdir.iterdir()):
                    sdir.rmdir()
            except OSError:
                pass
        if expired:
            log.info("expired %d file(s)", len(expired))
        return len(expired)

    def start_sweeper(self, interval: float = 60.0) -> None:
        def loop() -> None:
            while True:
                time.sleep(interval)
                try:
                    self.sweep()
                except Exception:  # pragma: no cover - keep sweeper alive
                    log.exception("sweep failed")

        threading.Thread(target=loop, name="folia-sweeper", daemon=True).start()


store: Store | None = None


def get_store() -> Store:
    global store
    if store is None:
        store = Store()
    return store
