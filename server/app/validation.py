"""Content-based file type detection. The extension alone is never trusted."""
from __future__ import annotations

import zipfile
from pathlib import Path

IMAGE_EXT = {"jpg", "jpeg", "png", "tif", "tiff", "gif", "bmp", "webp"}
OFFICE_ZIP_EXT = {"docx", "xlsx", "pptx", "odt", "ods", "odp"}
OFFICE_OLE_EXT = {"doc", "xls", "ppt"}
HTML_EXT = {"html", "htm", "xhtml"}
TEXT_EXT = {"txt", "md", "csv"}

# Zip bombs: cap the total uncompressed size and the compression ratio of office files.
MAX_ZIP_UNCOMPRESSED = 600 * 1024 * 1024
MAX_ZIP_RATIO = 200


class InvalidFile(ValueError):
    pass


def _ext(name: str) -> str:
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def sniff(path: Path, name: str) -> str:
    """Return the kind of an uploaded file or raise InvalidFile."""
    with open(path, "rb") as fh:
        head = fh.read(2048)
    ext = _ext(name)
    if not head:
        raise InvalidFile("The file is empty.")

    if b"%PDF-" in head[:1024]:
        return "pdf"
    if head.startswith(b"\x89PNG\r\n\x1a\n") or head.startswith(b"\xff\xd8\xff") \
            or head.startswith(b"II*\x00") or head.startswith(b"MM\x00*") \
            or head.startswith(b"GIF87a") or head.startswith(b"GIF89a") \
            or head.startswith(b"BM") and ext == "bmp" \
            or (head.startswith(b"RIFF") and head[8:12] == b"WEBP"):
        return "image"
    if head.startswith(b"PK\x03\x04"):
        if ext not in OFFICE_ZIP_EXT:
            raise InvalidFile("ZIP archives are not accepted. Upload PDF, image, Office or HTML files.")
        _check_zip(path, ext)
        return "office"
    if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1") and ext in OFFICE_OLE_EXT:
        return "office"
    if head.lstrip().startswith(b"{\\rtf") and ext == "rtf":
        return "office"
    if ext in HTML_EXT or ext in TEXT_EXT:
        if b"\x00" in head:
            raise InvalidFile("This does not look like a text/HTML file.")
        try:
            head.decode("utf-8")
        except UnicodeDecodeError:
            try:
                head.decode("cp1252")
            except UnicodeDecodeError as exc:  # pragma: no cover
                raise InvalidFile("Unsupported text encoding.") from exc
        return "html" if ext in HTML_EXT else "text"
    if ext == "pdf":
        raise InvalidFile("This file has a .pdf extension but is not a valid PDF document.")
    raise InvalidFile("Unsupported file type. Upload PDF, JPG, PNG, TIFF, Word, Excel, PowerPoint or HTML files.")


def _check_zip(path: Path, ext: str) -> None:
    try:
        with zipfile.ZipFile(path) as zf:
            infos = zf.infolist()
            total = sum(i.file_size for i in infos)
            packed = sum(i.compress_size for i in infos) or 1
            names = {i.filename for i in infos}
    except zipfile.BadZipFile as exc:
        raise InvalidFile("The Office document is damaged (invalid ZIP container).") from exc
    if total > MAX_ZIP_UNCOMPRESSED or total / packed > MAX_ZIP_RATIO:
        raise InvalidFile("The Office document expands to an unsafe size and was rejected.")
    expected = {"docx": "word/document.xml", "xlsx": "xl/workbook.xml", "pptx": "ppt/presentation.xml"}
    if ext in expected and expected[ext] not in names:
        raise InvalidFile(f"This is not a valid .{ext} document.")
    if ext in {"odt", "ods", "odp"} and "content.xml" not in names:
        raise InvalidFile(f"This is not a valid .{ext} document.")
