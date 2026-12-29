"""Copies of unsaved work, so a stop of the app or the laptop loses nothing (finding 6). They stay on this computer
(never the roaming profile) and are deleted on save or discard. A copy of a protected file is protected too."""
import json
import os
import uuid
from pathlib import Path

import pymupdf

from pdfcore.document import PdfDoc


def folder() -> Path:
    where = os.environ.get("PAHINAPDF_RECOVERY")
    path = Path(where) if where else Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "PahinaPDF" / "recovery"
    path.mkdir(parents=True, exist_ok=True)
    return path


def new_id() -> str:
    return uuid.uuid4().hex


def drop(key: str):
    for ext in (".json", ".pdf", ".tmp"):
        try:
            os.remove(folder() / (key + ext))
        except OSError:
            pass


def write(key: str, pdf: PdfDoc):
    """The document as it is now, written whole: nothing that was replaced or removed comes along."""
    data = pdf.doc.tobytes(garbage=1, deflate=True, encryption=pymupdf.PDF_ENCRYPT_KEEP)
    meta = {"path": pdf.path, "name": pdf.name, "folder": pdf.folder, "redacted": pdf.redacted, "damaged": pdf.damaged,
            "on_disk": pdf._on_disk.hex() if pdf._on_disk else None}
    for ext, content in ((".pdf", data), (".json", json.dumps(meta).encode())):  # the list entry last: never half a copy
        tmp = folder() / (key + ".tmp")
        tmp.write_bytes(content)
        os.replace(tmp, folder() / (key + ext))


def left_over() -> list[tuple[str, dict]]:
    """(id, details) of every complete copy found, oldest first."""
    found = []
    for entry in sorted(folder().glob("*.json"), key=lambda p: p.stat().st_mtime):
        try:
            meta = json.loads(entry.read_text())
        except (OSError, ValueError):
            continue
        if entry.with_suffix(".pdf").exists():
            found.append((entry.stem, meta))
    return found


def drop_for(path: str | None):
    """Every copy of this file: after Apply redactions, one made earlier still holds the hidden text."""
    if path:
        for key, meta in left_over():
            if os.path.normcase(meta.get("path") or "") == os.path.normcase(path):
                drop(key)


def title(meta: dict) -> str:
    return os.path.basename(meta.get("path") or "") or meta.get("name") or "Untitled"


def restore(pdf: PdfDoc, meta: dict) -> PdfDoc:
    """Make the opened copy stand for the file it was taken from, still unsaved."""
    pdf.path, pdf.name, pdf.folder = meta.get("path"), meta.get("name"), meta.get("folder")
    pdf.redacted, pdf.damaged = bool(meta.get("redacted")), bool(meta.get("damaged"))
    pdf._on_disk = bytes.fromhex(meta["on_disk"]) if meta.get("on_disk") else None
    pdf._saved_rev = -1
    return pdf
