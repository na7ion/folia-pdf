"""Background job execution in a pool of worker processes.

MuPDF is not thread-safe, so every document operation runs in a separate process. Progress is
reported through a small JSON file per job; results are registered as session-bound file records.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from concurrent.futures import Future, ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass, field
from pathlib import Path

from .config import settings
from .storage import FileRecord, get_store, new_id

log = logging.getLogger("folia.jobs")

KIND_BY_EXT = {"pdf": "pdf", "png": "image", "jpg": "image", "jpeg": "image", "tif": "image", "tiff": "image",
               "gif": "image", "bmp": "image", "jp2": "image", "docx": "office", "xlsx": "office",
               "pptx": "office", "txt": "text", "md": "text", "csv": "text", "zip": "zip"}


def _exit_with_parent() -> None:
    """Exit as soon as the server process is gone (Windows does not end pool workers when it is killed)."""
    import multiprocessing
    import os

    parent = multiprocessing.parent_process()
    if parent is not None:
        parent.join()  # waits on the parent's process handle
        os._exit(0)


def _worker_init() -> None:
    logging.basicConfig(level=logging.WARNING)
    threading.Thread(target=_exit_with_parent, name="folia-parent-watch", daemon=True).start()
    import pymupdf  # noqa: F401  (warm the import so the first job is fast)


@dataclass
class Job:
    id: str
    session: str
    tool: str
    dir: Path
    status: str = "queued"  # queued | running | done | failed
    error: str | None = None
    outputs: list[str] = field(default_factory=list)
    created: float = field(default_factory=time.time)
    finished: float | None = None
    future: Future | None = None

    @property
    def progress_file(self) -> Path:
        return self.dir / "progress.json"

    def progress(self) -> tuple[float, str]:
        try:
            data = json.loads(self.progress_file.read_text())
            return float(data.get("progress", 0)), str(data.get("message", ""))
        except Exception:
            return 0.0, ""


class JobManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._jobs: dict[str, Job] = {}
        self._pool = self._new_pool()

    def _new_pool(self) -> ProcessPoolExecutor:
        return ProcessPoolExecutor(max_workers=settings.workers, initializer=_worker_init,
                                   max_tasks_per_child=50)

    def _reset_pool(self) -> None:
        with self._lock:
            try:
                self._pool.shutdown(wait=False, cancel_futures=True)
            except Exception:
                pass
            self._pool = self._new_pool()

    # -- synchronous helper calls ------------------------------------------
    def call(self, fn, *args, timeout: float = 120):
        try:
            return self._pool.submit(fn, *args).result(timeout=timeout)
        except BrokenProcessPool:
            self._reset_pool()
            raise RuntimeError("worker crashed")

    # -- jobs ------------------------------------------------------------------
    def running_for(self, session: str) -> int:
        with self._lock:
            return sum(1 for j in self._jobs.values() if j.session == session and j.status in ("queued", "running"))

    def submit(self, session: str, tool: str, inputs: list[dict], options: dict) -> Job:
        from .engine.registry import run_job

        store = get_store()
        job = Job(new_id(), session, tool, store.scratch_dir(session, "job"))
        with self._lock:
            self._jobs[job.id] = job
        job.status = "running"
        try:
            job.future = self._pool.submit(run_job, tool, inputs, options, str(job.dir / "out"),
                                           str(job.progress_file))
        except BrokenProcessPool:
            self._reset_pool()
            job.future = self._pool.submit(run_job, tool, inputs, options, str(job.dir / "out"),
                                           str(job.progress_file))
        job.future.add_done_callback(lambda fut, j=job: self._finish(j, fut))
        return job

    def _finish(self, job: Job, fut: Future) -> None:
        job.finished = time.time()
        if job.status == "failed":  # already timed out
            return
        try:
            result = fut.result()
        except BrokenProcessPool:
            self._reset_pool()
            job.status, job.error = "failed", "Processing crashed on this file. It may be damaged or malformed."
            return
        except Exception as exc:  # pragma: no cover
            job.status, job.error = "failed", f"Processing failed ({type(exc).__name__})."
            return
        if not result.get("ok"):
            job.status, job.error = "failed", result.get("error") or "Processing failed."
            return
        store = get_store()
        for out in result["outputs"]:
            path = Path(out["path"])
            ext = path.suffix.lower().lstrip(".")
            meta = out.get("meta") or {}
            rec = FileRecord(id=new_id(), session=job.session, name=out["name"], path=path,
                             size=path.stat().st_size, kind=KIND_BY_EXT.get(ext, "other"),
                             pages=meta.get("pages"), origin="result", meta=meta)
            store.add(rec)
            job.outputs.append(rec.id)
        job.status = "done"

    def get(self, session: str, job_id: str) -> Job | None:
        with self._lock:
            job = self._jobs.get(job_id)
        if not job or job.session != session:
            return None
        if job.status == "running" and time.time() - job.created > settings.job_timeout_s:
            job.status, job.error = "failed", "Processing took too long and was stopped."
            if job.future:
                job.future.cancel()
        return job

    def sweep(self) -> None:
        cutoff = time.time() - settings.retention_minutes * 60
        with self._lock:
            for k in [k for k, j in self._jobs.items() if j.created < cutoff]:
                self._jobs.pop(k, None)

    def forget_session(self, session: str) -> None:
        with self._lock:
            for k in [k for k, j in self._jobs.items() if j.session == session]:
                self._jobs.pop(k, None)

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)


manager: JobManager | None = None


def get_manager() -> JobManager:
    global manager
    if manager is None:
        manager = JobManager()
    return manager


def shutdown_manager() -> None:
    global manager
    if manager is not None:
        manager.shutdown()
        manager = None
