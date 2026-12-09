"""Runtime configuration, read once from environment variables."""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def _find_exe(names: list[str], extra_dirs: list[str]) -> str | None:
    for n in names:
        p = shutil.which(n)
        if p:
            return p
    for d in extra_dirs:
        for n in names:
            cand = Path(d) / n
            if cand.exists():
                return str(cand)
            if not n.endswith(".exe") and (Path(d) / (n + ".exe")).exists():
                return str(Path(d) / (n + ".exe"))
    return None


ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Settings:
    data_dir: Path = Path(os.environ.get("FOLIA_DATA_DIR", ROOT / "var" / "data"))
    # Uploaded and generated files are deleted this many minutes after creation.
    retention_minutes: int = _int("FOLIA_RETENTION_MINUTES", 60)
    max_upload_mb: int = _int("FOLIA_MAX_UPLOAD_MB", 200)
    max_pages: int = _int("FOLIA_MAX_PAGES", 3000)
    max_files_per_job: int = _int("FOLIA_MAX_FILES_PER_JOB", 50)
    max_session_mb: int = _int("FOLIA_MAX_SESSION_MB", 2000)
    workers: int = _int("FOLIA_WORKERS", max(2, min(6, (os.cpu_count() or 2) - 1)))
    job_timeout_s: int = _int("FOLIA_JOB_TIMEOUT_S", 900)
    static_dir: Path = Path(os.environ.get("FOLIA_STATIC_DIR", ROOT / "web" / "dist"))
    tesseract: str | None = field(default_factory=lambda: os.environ.get("FOLIA_TESSERACT") or _find_exe(
        ["tesseract"], [r"C:\Program Files\Tesseract-OCR", r"C:\Program Files (x86)\Tesseract-OCR",
                        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Tesseract-OCR")]))
    tessdata_dir: Path = Path(os.environ.get("FOLIA_TESSDATA", ROOT / "var" / "tessdata"))
    soffice: str | None = field(default_factory=lambda: os.environ.get("FOLIA_SOFFICE") or _find_exe(
        ["soffice", "soffice.com"], [r"C:\Program Files\LibreOffice\program",
                                     r"C:\Program Files (x86)\LibreOffice\program", "/usr/bin",
                                     "/Applications/LibreOffice.app/Contents/MacOS"]))
    # Browser used for HTML -> PDF (Playwright channel name or executable path).
    browser_channel: str = os.environ.get("FOLIA_BROWSER_CHANNEL", "auto")
    allow_url_fetch: bool = os.environ.get("FOLIA_ALLOW_URL_FETCH", "1") == "1"
    # Only clients from these networks may use the app (this computer and private/local networks).
    allowed_networks: tuple[str, ...] = tuple(
        n.strip() for n in os.environ.get(
            "FOLIA_ALLOWED_NETWORKS",
            "127.0.0.0/8,::1/128,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,169.254.0.0/16,fc00::/7,fe80::/10",
        ).split(",") if n.strip())


settings = Settings()
