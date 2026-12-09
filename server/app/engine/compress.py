"""PDF compression: image downsampling/recompression plus structural optimisation."""
from __future__ import annotations

import os
import shutil
from typing import Literal

from pydantic import Field

from .common import Context, Input, Output, open_pdf, save_pdf
from .registry import Options, op

LEVELS = {
    # threshold dpi, target dpi, jpeg quality
    "low": (300, 220, 85),
    "medium": (180, 150, 72),
    "high": (110, 96, 50),
}


class CompressOptions(Options):
    level: Literal["low", "medium", "high", "custom"] = "medium"
    dpi: int = Field(150, ge=36, le=600)
    quality: int = Field(70, ge=10, le=100)
    grayscale: bool = False
    remove_metadata: bool = False
    subset_fonts: bool = True


@op("compress", options=CompressOptions)
def compress(ctx: Context, inp: Input, o: CompressOptions) -> list[Output]:
    original = os.path.getsize(inp.path)
    doc = open_pdf(inp)
    if o.level == "custom":
        threshold, target, quality = int(o.dpi * 1.2), o.dpi, o.quality
    else:
        threshold, target, quality = LEVELS[o.level]
    from .images import optimize_images
    optimize_images(doc, threshold_dpi=threshold, target_dpi=target, quality=quality, to_gray=o.grayscale,
                    progress=ctx.progress.scoped(0, 2))
    if o.grayscale:
        from .pages import grayscale_content
        ctx.progress(0.5, "Converting colours to grayscale")
        grayscale_content(doc)
    if o.subset_fonts and o.level != "low":
        ctx.progress(0.65, "Subsetting fonts")
        try:
            doc.subset_fonts()
        except Exception:
            pass  # fonts that cannot be subset are left untouched
    if o.remove_metadata:
        doc.set_metadata({})
        doc.del_xml_metadata()
    ctx.progress(0.8, "Optimising document structure")
    path, name = ctx.out_path(f"{inp.stem}_compressed.pdf")
    pages = save_pdf(doc, path, garbage=4, deflate=True, deflate_images=True, deflate_fonts=True, clean=True,
                     use_objstms=1, compression_effort=0)
    doc.close()
    size = os.path.getsize(path)
    kept_original = False
    if size >= original and not inp.password:
        # Compression could not improve this file: hand back a copy of the original instead of a larger one.
        shutil.copyfile(inp.path, path)
        size, kept_original = original, True
    saved = max(0.0, (original - size) / original * 100) if original else 0.0
    meta = {"original_size": original, "compressed_size": size, "saved_percent": round(saved, 1), "pages": pages}
    if kept_original:
        meta["warning"] = "This PDF is already well optimised; it could not be made smaller."
    return [Output(path, name, meta)]
