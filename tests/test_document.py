import os
import stat
from pathlib import Path

import pytest

from pdfcore.document import NeedsPassword, OpenError, PdfDoc, SaveError, WrongPassword


def test_open_and_count(text_pdf):
    assert PdfDoc.open(text_pdf).page_count == 10


def test_password(encrypted_pdf):
    with pytest.raises(NeedsPassword):
        PdfDoc.open(encrypted_pdf)
    with pytest.raises(WrongPassword):
        PdfDoc.open(encrypted_pdf, "nope")
    assert PdfDoc.open(encrypted_pdf, "secret").page_count > 0


def test_damaged_file(tmp_path):
    p = tmp_path / "bad.pdf"
    p.write_bytes(b"not a pdf")
    with pytest.raises(OpenError) as e:
        PdfDoc.open(str(p))
    assert "not a PDF" in str(e.value)


def test_save_roundtrip_and_modified(text_pdf):
    d = PdfDoc.open(text_pdf)
    assert not d.modified
    d.checkpoint()
    d.doc[0].set_rotation(90)
    assert d.modified
    d.save()
    assert not d.modified
    assert PdfDoc.open(text_pdf).doc[0].rotation == 90


def test_save_failure_keeps_original(text_pdf):
    before = Path(text_pdf).read_bytes()
    os.chmod(text_pdf, stat.S_IREAD)
    try:
        d = PdfDoc.open(text_pdf)
        d.checkpoint()
        d.doc.delete_page(0)
        with pytest.raises(SaveError):
            d.save()
        assert Path(text_pdf).read_bytes() == before
        assert not list(Path(text_pdf).parent.glob("*.tmp"))
    finally:
        os.chmod(text_pdf, stat.S_IWRITE | stat.S_IREAD)


def test_encrypted_stays_encrypted(encrypted_pdf):
    d = PdfDoc.open(encrypted_pdf, "secret")
    d.checkpoint()
    d.doc[0].set_rotation(90)
    d.save()
    with pytest.raises(NeedsPassword):
        PdfDoc.open(encrypted_pdf)
    assert PdfDoc.open(encrypted_pdf, "secret").doc[0].rotation == 90


def test_undo_redo(text_pdf):
    d = PdfDoc.open(text_pdf)
    d.checkpoint()
    d.doc[0].set_rotation(90)
    assert d.can_undo and not d.can_redo
    assert d.undo() and d.doc[0].rotation == 0 and not d.modified
    assert d.can_redo and d.redo() and d.doc[0].rotation == 90 and d.modified


def test_undo_limit(text_pdf):
    d = PdfDoc.open(text_pdf)
    for _ in range(25):
        d.checkpoint()
    assert sum(1 for _ in iter(d.undo, False)) == 20


def test_save_as_new_path_and_unique_tmp(text_pdf, tmp_path):
    d = PdfDoc.open(text_pdf)
    out = tmp_path / "copy.pdf"
    d.save(str(out))
    assert d.path == str(out) and PdfDoc.open(str(out)).page_count == 10
    assert not list(tmp_path.glob("*.tmp"))


def test_copy_doc_is_independent_and_keeps_text(text_pdf):
    d = PdfDoc.open(text_pdf); c = d.copy_doc(); c[0].set_rotation(90)
    assert d.doc[0].rotation == 0 and c.page_count == 10 and c[3].get_text() == d.doc[3].get_text() and not d.modified


def test_copy_doc_of_a_protected_file_is_readable_and_stays_protected_when_saved(encrypted_pdf, tmp_path):
    d = PdfDoc.open(encrypted_pdf, "secret"); c = d.copy_doc(); assert c.page_count == 3 and "Page 1" in c[0].get_text()
    d.replace_doc(c); d.save(str(tmp_path / "o.pdf"))
    with pytest.raises(NeedsPassword):
        PdfDoc.open(str(tmp_path / "o.pdf"))
    assert PdfDoc.open(str(tmp_path / "o.pdf"), "secret").page_count == 3


def test_replace_doc_is_one_undo_step(text_pdf):
    d = PdfDoc.open(text_pdf); c = d.copy_doc(); c[0].set_rotation(90); d.replace_doc(c)
    assert d.doc[0].rotation == 90 and d.modified and d.can_undo
    assert d.undo() and d.doc[0].rotation == 0 and not d.modified and not d.can_undo


def test_drop_checkpoint_forgets_a_step_that_changed_nothing(text_pdf):
    d = PdfDoc.open(text_pdf); d.checkpoint(); assert d.modified and d.can_undo
    d.drop_checkpoint(); assert not d.modified and not d.can_undo
    d.drop_checkpoint()  # nothing to drop: harmless
    d.checkpoint(); d.doc[0].set_rotation(90); d.checkpoint(); d.drop_checkpoint(); assert d.undo() and d.doc[0].rotation == 0
