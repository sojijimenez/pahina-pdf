"""One open PDF: loaded into memory (never locked), safe save, undo/redo."""
import hashlib
import os
from itertools import count

import pymupdf
from pymupdf import mupdf

UNDO_LIMIT = 20
UNDO_BYTES = 400_000_000  # and no more than this is held for them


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


def _lost_something(doc: pymupdf.Document, data: bytes) -> bool:
    """Many ordinary files need a small repair, so that alone says nothing. A file that was cut off
    no longer ends with its end mark; otherwise look for a page whose contents are gone."""
    if doc.is_repaired and b"%%EOF" not in data[-20000:]:
        return True
    try:
        return any(not doc.xref_is_stream(x) for page in doc for x in page.get_contents())
    except Exception:  # a page that cannot even be loaded
        return True


class PdfDoc:
    def __init__(self, doc: pymupdf.Document, path: str | None, password: str | None = None):
        self.doc = doc
        self.path = path
        self._password = password
        self.name = None  # the name an unsaved new document would be saved under (see new)
        self.folder = None  # and the folder to suggest for it
        self._undo: list[tuple[int, tuple[bytes, bytes]]] = []  # (revision, (shared start, what follows it))
        self._redo: list[tuple[int, tuple[bytes, bytes]]] = []
        self._base: bytes | None = None  # the start the next steps are likely to share
        self._revs = count(1)
        self._rev = self._saved_rev = 0
        self.redacted = False  # something was removed for good and not yet saved under a new name
        self._on_disk = None  # fingerprint of the file as last read or written here
        self.damaged = False  # opened only by repair, with something lost; not yet saved under a new name

    @classmethod
    def open(cls, path: str, password: str | None = None) -> "PdfDoc":
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError:
            raise OpenError("This file cannot be read. Check that it still exists and is not locked by another program.") from None
        doc = cls._parse(data, password)
        pdf = cls(doc, str(path), password)
        pdf._on_disk = hashlib.sha256(data).digest()
        pdf.damaged = _lost_something(doc, data)
        return pdf

    def changed_on_disk(self) -> bool:
        """Something else wrote to the file since it was opened or last saved. A missing file has nothing to lose."""
        if not self.path or self._on_disk is None:
            return False
        try:
            with open(self.path, "rb") as f:
                return hashlib.sha256(f.read()).digest() != self._on_disk
        except OSError:
            return False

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

    def _snapshot(self) -> tuple[int, tuple[bytes, bytes]]:
        """The document now. A snapshot is the bytes it was loaded from plus what changed since, so steps keep that
        start once between them and only their own changes each."""
        try:
            data = _write_snapshot(self.doc)
        except Exception:  # damaged or new document: write it all. KEEP: a protected file stays protected
            data = self.doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_KEEP)
        if self._base is None or not data.startswith(self._base):
            self._base = data
        return self._rev, (self._base, data[len(self._base):])

    def _trim(self):
        """Forget the oldest steps beyond the count or the memory ceiling; the newest one always stays."""
        del self._undo[:-UNDO_LIMIT]
        while len(self._undo) > 1:
            starts = {id(b): len(b) for _, (b, _t) in self._undo}
            if sum(starts.values()) + sum(len(t) for _, (_b, t) in self._undo) <= UNDO_BYTES:
                break
            del self._undo[0]

    def copy_doc(self) -> pymupdf.Document:
        """An independent, readable copy of the document as it is now, for work in a thread: the screen never
        touches it. A protected file stays protected when the copy is later saved (see replace_doc)."""
        return self._parse(self.doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_KEEP), self._password)

    def replace_doc(self, doc: pymupdf.Document) -> None:
        """Make `doc` (from copy_doc, then changed) the document, as one undo step."""
        self.checkpoint()
        self.doc = doc

    def seal(self) -> None:
        """After redaction: rewrite the document so nothing removed is left in memory, and forget every undo step."""
        data = self.doc.tobytes(garbage=3, deflate=True, encryption=pymupdf.PDF_ENCRYPT_KEEP)
        self.doc = self._parse(data, self._password)
        self._undo.clear()
        self._redo.clear()
        self._base = None  # it holds what was just removed
        self._rev = next(self._revs)
        self.redacted = True

    def drop_checkpoint(self) -> None:
        """Forget the last checkpoint: the step it was taken for changed nothing."""
        if self._undo:
            self._rev, _ = self._undo.pop()

    def checkpoint(self) -> None:
        """Call before every change."""
        self._undo.append(self._snapshot())
        self._trim()
        self._redo.clear()
        self._rev = next(self._revs)

    def _restore(self, src: list, dst: list) -> bool:
        if not src:
            return False
        dst.append(self._snapshot())
        self._rev, (start, tail) = src.pop()
        self.doc = self._parse(start + tail if tail else start, self._password)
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
        self._on_disk = hashlib.sha256(data).digest()
        self._saved_rev = self._rev
        self.damaged = False
        self.redacted = False
