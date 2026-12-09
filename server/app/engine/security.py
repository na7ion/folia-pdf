"""Encryption, permissions and unlocking."""
from __future__ import annotations

import secrets
from typing import Literal

import pymupdf as fitz
from pydantic import Field

from .common import Context, Input, Output, UserError, is_encrypted, save_pdf
from .registry import Options, op

ALGOS = {"aes256": fitz.PDF_ENCRYPT_AES_256, "aes128": fitz.PDF_ENCRYPT_AES_128, "rc4": fitz.PDF_ENCRYPT_RC4_128}


class ProtectOptions(Options):
    user_password: str = Field("", max_length=127)  # needed to open the document ("" = anyone can open)
    owner_password: str = Field("", max_length=127)  # needed to change permissions
    algorithm: Literal["aes256", "aes128", "rc4"] = "aes256"
    allow_print: bool = True
    allow_print_high: bool = True
    allow_copy: bool = True
    allow_modify: bool = True
    allow_annotate: bool = True
    allow_forms: bool = True
    allow_assemble: bool = True
    allow_accessibility: bool = True


@op("protect", options=ProtectOptions)
def protect(ctx: Context, inp: Input, o: ProtectOptions) -> list[Output]:
    restricted = not all([o.allow_print, o.allow_print_high, o.allow_copy, o.allow_modify, o.allow_annotate,
                          o.allow_forms, o.allow_assemble, o.allow_accessibility])
    if not o.user_password and not o.owner_password and not restricted:
        raise UserError("Set an open password or restrict at least one permission.")
    from .common import open_pdf
    doc = open_pdf(inp)
    perm = 0
    for flag, allowed in ((fitz.PDF_PERM_PRINT, o.allow_print), (fitz.PDF_PERM_PRINT_HQ, o.allow_print_high),
                          (fitz.PDF_PERM_COPY, o.allow_copy), (fitz.PDF_PERM_MODIFY, o.allow_modify),
                          (fitz.PDF_PERM_ANNOTATE, o.allow_annotate), (fitz.PDF_PERM_FORM, o.allow_forms),
                          (fitz.PDF_PERM_ASSEMBLE, o.allow_assemble),
                          (fitz.PDF_PERM_ACCESSIBILITY, o.allow_accessibility)):
        if allowed:
            perm |= flag
    owner = o.owner_password
    meta = {}
    if not owner:
        # Permissions are meaningless without an owner password; use a random one nobody knows
        # (the user password alone still opens the document with the chosen restrictions).
        owner = secrets.token_urlsafe(24)
        if restricted:
            meta["note"] = "No owner password was set, so the restrictions cannot be lifted later by anyone."
    if o.user_password and owner == o.user_password:
        raise UserError("The owner password must be different from the open password.")
    path, name = ctx.out_path(f"{inp.stem}_protected.pdf")
    data = doc.tobytes(garbage=3, deflate=True, encryption=ALGOS[o.algorithm], owner_pw=owner,
                       user_pw=o.user_password or None, permissions=perm)
    # Verify the result really is encrypted and opens with the given password, then write it.
    with fitz.open(stream=data, filetype="pdf") as chk:
        if not is_encrypted(chk):
            raise RuntimeError("encryption was not applied")
        if o.user_password and (not chk.needs_pass or not chk.authenticate(o.user_password)):
            raise RuntimeError("password check failed")
        meta["pages"] = chk.page_count
    path.write_bytes(data)
    return [Output(path, name, meta)]


class UnlockOptions(Options):
    password: str = ""
    confirm_rights: bool = False  # needed when only permission restrictions are removed


@op("unlock", options=UnlockOptions)
def unlock(ctx: Context, inp: Input, o: UnlockOptions) -> list[Output]:
    try:
        doc = fitz.open(str(inp.path), filetype="pdf")
    except Exception as exc:
        raise UserError(f"“{inp.name}” could not be opened.") from exc
    if not is_encrypted(doc):
        raise UserError(f"“{inp.name}” is not password protected or restricted.")
    pw = o.password or inp.password or ""
    if doc.needs_pass:
        if not pw or not doc.authenticate(pw):
            raise UserError("The password is incorrect.")
    else:
        # Opens without a password but carries an owner password with usage restrictions.
        rc = doc.authenticate(pw) if pw else 0
        if not rc and not o.confirm_rights:
            raise UserError("This PDF has usage restrictions. Enter the owner password, or confirm that you are "
                            "authorised to remove the restrictions.")
    path, name = ctx.out_path(f"{inp.stem}_unlocked.pdf")
    data = doc.tobytes(garbage=3, deflate=True, encryption=fitz.PDF_ENCRYPT_NONE)
    with fitz.open(stream=data, filetype="pdf") as chk:
        if is_encrypted(chk) or chk.page_count < 1:
            raise RuntimeError("decryption failed")
        pages = chk.page_count
    path.write_bytes(data)
    return [Output(path, name, {"pages": pages})]
