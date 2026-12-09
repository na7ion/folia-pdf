"""Operation registry: every tool is one registered function with a validated options model."""
from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from pydantic import BaseModel, ConfigDict, ValidationError

from .common import Context, Input, Output, Progress, UserError, validate_pdf


class Options(BaseModel):
    model_config = ConfigDict(extra="ignore")


@dataclass
class OpSpec:
    name: str
    fn: Callable
    options: type[Options]
    kinds: tuple[str, ...]
    min_inputs: int
    max_inputs: int
    per_file: bool  # True: fn(ctx, inp, opts) is called once per input (batch processing)
    pdf_to_pdf: bool  # usable as a workflow step


OPS: dict[str, OpSpec] = {}


def op(name: str, *, options: type[Options] = Options, kinds: tuple[str, ...] = ("pdf",), min_inputs: int = 1,
       max_inputs: int = 50, per_file: bool = True, pdf_to_pdf: bool = True):
    def deco(fn):
        OPS[name] = OpSpec(name, fn, options, kinds, min_inputs, max_inputs, per_file, pdf_to_pdf)
        return fn
    return deco


def format_validation_error(exc: ValidationError) -> str:
    parts = []
    for err in exc.errors()[:3]:
        loc = ".".join(str(x) for x in err["loc"] if x != "__root__")
        msg = err["msg"].removeprefix("Value error, ")
        parts.append(f"{loc}: {msg}" if loc else msg)
    return "Invalid settings — " + "; ".join(parts)


def parse_options(spec: OpSpec, options: dict) -> Options:
    try:
        return spec.options.model_validate(options or {})
    except ValidationError as exc:
        raise UserError(format_validation_error(exc)) from exc


def check_inputs(spec: OpSpec, inputs: list[Input]) -> None:
    if len(inputs) < spec.min_inputs:
        raise UserError(f"This tool needs at least {spec.min_inputs} file{'s' if spec.min_inputs > 1 else ''}.")
    if len(inputs) > spec.max_inputs:
        raise UserError(f"This tool accepts at most {spec.max_inputs} file{'s' if spec.max_inputs > 1 else ''}.")
    for inp in inputs:
        if inp.kind not in spec.kinds:
            nice = {"pdf": "PDF", "image": "image", "office": "Office", "html": "HTML", "text": "text"}
            allowed = ", ".join(nice.get(k, k) for k in spec.kinds)
            raise UserError(f"“{inp.name}” is not supported here (accepted: {allowed}).")


def execute(name: str, inputs: list[Input], options: dict, ctx: Context) -> list[Output]:
    from . import load_all  # noqa: F401  (ensures every module registered its ops)

    spec = OPS.get(name)
    if spec is None:
        raise UserError(f"Unknown tool “{name}”.")
    check_inputs(spec, inputs)
    opts = parse_options(spec, options)
    outputs: list[Output] = []
    if spec.per_file:
        for i, inp in enumerate(inputs):
            sub = Context(ctx.outdir, ctx.progress.scoped(i, len(inputs)))
            sub._names = ctx._names
            outputs.extend(spec.fn(sub, inp, opts))
    else:
        outputs = list(spec.fn(ctx, inputs, opts))
    if not outputs:
        raise UserError("The operation produced no output.")
    for out in outputs:
        # Outputs written through save_pdf were validated in memory; check the rest (e.g. converter output).
        if out.path.suffix.lower() == ".pdf" and "pages" not in out.meta:
            out.meta["pages"] = validate_pdf(out.path)
    return outputs


def run_job(name: str, inputs: list[dict], options: dict, outdir: str, progress_file: str | None) -> dict:
    """Entry point executed inside a worker process."""
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    progress = Progress(Path(progress_file) if progress_file else None)
    ctx = Context(out, progress)
    ins = [Input(Path(i["path"]), i["name"], i["kind"], i.get("password"), i.get("pages")) for i in inputs]
    try:
        results = execute(name, ins, options, ctx)
        progress(1.0, "Done", force=True)
        return {"ok": True, "outputs": [{"path": str(o.path), "name": o.name, "meta": o.meta} for o in results]}
    except UserError as exc:
        return {"ok": False, "error": str(exc)}
    except MemoryError:
        return {"ok": False, "error": "The document is too large to process with the available memory."}
    except Exception as exc:  # never include document content in messages
        import logging
        import traceback
        logging.getLogger("folia.engine").error("job %s failed: %s\n%s", name, type(exc).__name__,
                                                "".join(traceback.format_tb(exc.__traceback__)))
        return {"ok": False, "error": f"Processing failed ({type(exc).__name__}). The file may be damaged or "
                                      f"use an unsupported feature."}
    finally:
        shutil.rmtree(ctx.tmpdir, ignore_errors=True)
