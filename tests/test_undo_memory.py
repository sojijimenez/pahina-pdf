"""Finding 19: undo must not keep a whole copy of the file for every change."""
import os

import pymupdf

from pdfcore import document
from pdfcore.document import PdfDoc
from pdfcore.edits import mark_redaction
from pdfcore.redact import apply_all


def held(pdf) -> int:
    """Bytes the undo and redo steps keep, a shared start counted once."""
    bases = {id(b): len(b) for _, (b, _t) in pdf._undo + pdf._redo}
    return sum(bases.values()) + sum(len(t) for _, (_b, t) in pdf._undo + pdf._redo)


def heavy(path):
    d = pymupdf.open()
    pix = pymupdf.Pixmap(pymupdf.csRGB, 600, 600, os.urandom(1_080_000), False)
    d.new_page().insert_image(pymupdf.Rect(0, 0, 595, 842), pixmap=pix)
    d.save(path); d.close()
    return str(path)


def test_twenty_steps_keep_about_one_copy_of_the_file(tmp_path):
    path = heavy(tmp_path / "heavy.pdf")
    pdf = PdfDoc.open(path)
    for i in range(20):
        pdf.checkpoint(); pdf.doc[0].add_text_annot((50 + i, 50), "made-up note")
    assert held(pdf) < 2 * os.path.getsize(path)
    for i in range(20):
        assert pdf.undo()
    assert not list(pdf.doc[0].annots()) and not pdf.modified
    for i in range(20):
        assert pdf.redo()
    assert len(list(pdf.doc[0].annots())) == 20


def test_undo_memory_has_a_ceiling(tmp_path, monkeypatch):
    pdf = PdfDoc.open(heavy(tmp_path / "heavy.pdf"))
    monkeypatch.setattr(document, "UNDO_BYTES", 2_500_000)
    for i in range(6):  # each step replaces the whole document, so none can share a start
        other = pdf.copy_doc(); other[0].set_rotation(90 * (i % 4))
        pdf.replace_doc(pymupdf.open("pdf", other.tobytes(garbage=3)))
    assert held(pdf) <= 2_500_000 and pdf.can_undo


def test_redacted_text_is_in_nothing_undo_keeps(text_pdf):
    pdf = PdfDoc.open(text_pdf)
    pdf.checkpoint(); mark_redaction(pdf.doc[0], pdf.doc[0].search_for("alpha")[0])
    apply_all(pdf.doc); pdf.seal()
    assert pdf._base is None and not pdf._undo and not pdf._redo
    pdf.checkpoint()
    base, tail = pdf._undo[0][1]
    assert b"alpha" not in pymupdf.open("pdf", base + tail)[0].get_text().encode()
