"""One open PDF: loaded into memory (never locked), safe save, undo/redo."""
import os
from itertools import count

import pymupdf
from pymupdf import mupdf

UNDO_LIMIT = 20


class PdfError(Exception):
    """Message is plain English and says what to do."""


class NeedsPassword(PdfError):
    pass


class WrongPassword(PdfError):
    pass


class OpenError(PdfError):
    pass


class SaveError(PdfError):
    pass


def _write_snapshot(doc) -> bytes:
    """The bytes the document was loaded from plus what changed since, encryption kept. 20 to 30 times faster than
    writing the whole file again. Raises for a repaired (damaged) or never-saved document."""
    buffer = mupdf.fz_new_buffer(1024)
    out = mupdf.FzOutput(buffer)
    mupdf.pdf_write_snapshot(pymupdf._as_pdf_document(doc), out)
    out.fz_close_output()
    return pymupdf.JM_BinFromBuffer(buffer)


class PdfDoc:
    def __init__(self, doc: pymupdf.Document, path: str | None, password: str | None = None):
        self.doc = doc
        self.path = path
        self._password = password
        self.name = None  # the name an unsaved new document would be saved under (see new)
        self.folder = None  # and the folder to suggest for it
        self._undo: list[tuple[int, bytes]] = []
        self._redo: list[tuple[int, bytes]] = []
        self._revs = count(1)
        self._rev = self._saved_rev = 0

    @classmethod
    def open(cls, path: str, password: str | None = None) -> "PdfDoc":
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError:
            raise OpenError("This file cannot be read. Check that it still exists and is not locked by another program.") from None
        doc = cls._parse(data, password)
        return cls(doc, str(path), password)

    @classmethod
    def new(cls, doc: pymupdf.Document, name: str, folder: str | None = None, password: str | None = None) -> "PdfDoc":
        """A document made by a tool (merge, split, compress, ...): no file yet, so it counts as unsaved until Save As gives it a path."""
        pdf = cls(doc, None, password)
        pdf.name, pdf.folder = name, folder
        pdf._rev = next(pdf._revs)
        return pdf

    @staticmethod
    def _parse(data: bytes, password: str | None) -> pymupdf.Document:
        try:
            doc = pymupdf.open(stream=data, filetype="pdf")
        except Exception:  # MuPDF raises several error types for bad data
            raise OpenError("This file is not a PDF or is damaged. Try opening it in your browser to check.") from None
        if doc.needs_pass:
            if password is None:
                raise NeedsPassword("This PDF is password protected. Type the password to open it.")
            if not doc.authenticate(password):
                raise WrongPassword("That password is not correct. Try again.")
        return doc

    @property
    def password(self) -> str | None:
        return self._password

    @property
    def page_count(self) -> int:
        return self.doc.page_count

    @property
    def modified(self) -> bool:
        return self._rev != self._saved_rev

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    def _snapshot(self) -> tuple[int, bytes]:
        # shortcut: 20 whole-file copies in memory, and after an undo a copy also holds the replaced versions of
        # changed objects (a save drops them); fine up to about 100 MB, keep only the changes if big scans use too much
        try:
            return self._rev, _write_snapshot(self.doc)
        except Exception:  # damaged or new document: write it all. KEEP: a protected file stays protected
            return self._rev, self.doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_KEEP)

    def copy_doc(self) -> pymupdf.Document:
        """An independent, readable copy of the document as it is now, for work in a thread: the screen never
        touches it. A protected file stays protected when the copy is later saved (see replace_doc)."""
        return self._parse(self.doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_KEEP), self._password)

    def replace_doc(self, doc: pymupdf.Document) -> None:
        """Make `doc` (from copy_doc, then changed) the document, as one undo step."""
        self.checkpoint()
        self.doc = doc

    def drop_checkpoint(self) -> None:
        """Forget the last checkpoint: the step it was taken for changed nothing."""
        if self._undo:
            self._rev, _ = self._undo.pop()

    def checkpoint(self) -> None:
        """Call before every change."""
        self._undo.append(self._snapshot())
        del self._undo[:-UNDO_LIMIT]
        self._redo.clear()
        self._rev = next(self._revs)

    def _restore(self, src: list, dst: list) -> bool:
        if not src:
            return False
        dst.append(self._snapshot())
        self._rev, data = src.pop()
        self.doc = self._parse(data, self._password)
        return True

    def undo(self) -> bool:
        return self._restore(self._undo, self._redo)

    def redo(self) -> bool:
        return self._restore(self._redo, self._undo)

    def save(self, path: str | None = None) -> None:
        target = str(path or self.path or "")
        if not target:
            raise SaveError("Choose a file name to save to.")
        tmp = target + ".tmp"
        try:
            data = self.doc.tobytes(garbage=1, deflate=True, encryption=pymupdf.PDF_ENCRYPT_KEEP)
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, target)
        except Exception:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise SaveError(
                "The file could not be saved. It may be read-only, open in another program, or the disk may be full. "
                "Your original file was not changed. Try Save As with a new name."
            ) from None
        self.path = target
        self._saved_rev = self._rev
