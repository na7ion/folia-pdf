"""PDF processing engine. Importing load_all registers every operation."""


def _load() -> bool:
    from . import (compress, convert_from, convert_to, edit, merge, ocr, organize, pages, security,  # noqa: F401
                   split, stamp, workflow)
    return True


load_all = _load()
