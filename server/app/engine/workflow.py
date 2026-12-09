"""Workflows: run a configured chain of operations over one or many files (batch processing)."""
from __future__ import annotations

from pathlib import Path

from pydantic import Field

from .common import Context, Input, Output, UserError
from .registry import OPS, Options, execute, op

KIND_BY_EXT = {"pdf": "pdf", "png": "image", "jpg": "image", "jpeg": "image", "tif": "image", "tiff": "image"}
NOT_IN_WORKFLOW = {"workflow", "compose", "edit_apply", "insert_pages", "alternate_mix", "html_to_pdf"}


class Step(Options):
    tool: str
    options: dict = {}


class WorkflowOptions(Options):
    steps: list[Step] = Field(min_length=1, max_length=20)


def validate_steps(steps: list[Step]) -> None:
    for i, step in enumerate(steps):
        spec = OPS.get(step.tool)
        if spec is None or step.tool in NOT_IN_WORKFLOW:
            raise UserError(f"Step {i + 1}: “{step.tool}” cannot be used in a workflow.")
        last = i == len(steps) - 1
        if not spec.pdf_to_pdf and not last and step.tool not in ("image_to_pdf", "office_to_pdf"):
            raise UserError(f"Step {i + 1}: “{step.tool}” produces non-PDF files, so it must be the last step.")


@op("workflow", options=WorkflowOptions, kinds=("pdf", "image", "office", "html", "text"), per_file=False,
    pdf_to_pdf=False)
def workflow(ctx: Context, inputs: list[Input], o: WorkflowOptions) -> list[Output]:
    validate_steps(o.steps)
    current = inputs
    outputs: list[Output] = []
    for i, step in enumerate(o.steps):
        last = i == len(o.steps) - 1
        progress = ctx.progress.scoped(i, len(o.steps))
        progress(0, f"Step {i + 1} of {len(o.steps)}: {step.tool}", force=True)
        if last:
            sub = Context(ctx.outdir, progress)
            sub._names = ctx._names
        else:
            sub = Context(ctx.tmpdir / f"step{i + 1}", progress)
        spec = OPS[step.tool]
        usable = [inp for inp in current if inp.kind in spec.kinds]
        if not usable:
            raise UserError(f"Step {i + 1} ({step.tool}) received no compatible files.")
        outputs = execute(step.tool, usable, step.options, sub)
        current = [Input(Path(out.path), out.name, KIND_BY_EXT.get(out.name.rsplit(".", 1)[-1].lower(), "other"))
                   for out in outputs]
    return outputs
