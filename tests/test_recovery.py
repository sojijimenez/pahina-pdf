"""Finding 6: a copy of unsaved work is kept on this computer and offered at the next start."""
import pymupdf
import pytest
from PySide6.QtWidgets import QFileDialog, QMessageBox

from pdfcore.edits import mark_redaction
from ui import recovery
from ui.app import MainWindow
from uihelpers import shown


def copies():
    return sorted(recovery.folder().glob("*.pdf"))


def note(t, text="made-up note"):
    t.pdf.checkpoint(); t.pdf.doc[0].add_text_annot((300, 300), text); t.refresh()


def crashed(path):
    """A window with an unsaved note that stops without closing anything."""
    w = MainWindow(); t = shown(w, path); note(t); w._keep_copies()
    w._keeper.stop()
    return w, t


def test_no_copy_until_something_changes(qapp, text_pdf):
    w = MainWindow(); shown(w, text_pdf); w._keep_copies()
    assert copies() == []


def test_the_copy_is_made_by_itself_a_few_seconds_after_a_change(qapp, text_pdf):
    w = MainWindow(); assert w._keeper.isActive() and w._keeper.interval() <= 5000


def test_a_change_is_offered_and_brought_back_at_the_next_start(qapp, text_pdf, monkeypatch):
    crashed(text_pdf)
    assert len(copies()) == 1
    w = MainWindow(); asked = []
    monkeypatch.setattr(w, "_ask", lambda text, detail, buttons: asked.append(detail) or "Open them")
    w.offer_recovery()
    t = w.current_tab()
    assert "text.pdf" in asked[0] and t.pdf.path == text_pdf and t.pdf.modified
    assert [a.info["content"] for a in t.pdf.doc[0].annots()] == ["made-up note"]
    assert len(copies()) == 1  # still unsaved, so still kept
    assert w.save(t) and copies() == []
    assert [a.info["content"] for a in pymupdf.open(text_pdf)[0].annots()] == ["made-up note"]


def test_delete_them_removes_the_copies(qapp, text_pdf, monkeypatch):
    crashed(text_pdf)
    w = MainWindow(); monkeypatch.setattr(w, "_ask", lambda *a: "Delete them")
    w.offer_recovery()
    assert w.current_tab() is None and copies() == []


def test_cancel_keeps_the_copies_for_later(qapp, text_pdf, monkeypatch):
    crashed(text_pdf)
    w = MainWindow(); monkeypatch.setattr(w, "_ask", lambda *a: "Cancel")
    w.offer_recovery()
    assert len(copies()) == 1


def test_a_copy_goes_when_the_file_is_saved_or_discarded(qapp, text_pdf, monkeypatch):
    w = MainWindow(); t = shown(w, text_pdf); note(t); w._keep_copies()
    assert w.save(t) and copies() == []
    note(t, "another"); w._keep_copies(); assert len(copies()) == 1
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Discard)
    assert w.close_tab(0) and copies() == []


def test_undoing_back_to_the_saved_file_drops_the_copy(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); note(t); w._keep_copies()
    t.pdf.undo(); w._keep_copies()
    assert copies() == []


def test_apply_deletes_the_old_copy_at_once_and_the_new_one_is_clean(qapp, tmp_path):
    d = pymupdf.open(); d.new_page().insert_text((72, 100), "Paid to Zorvina today"); d.save(tmp_path / "one.pdf"); d.close()
    w = MainWindow(); t = shown(w, str(tmp_path / "one.pdf"))
    t.pdf.checkpoint(); mark_redaction(t.pdf.doc[0], t.pdf.doc[0].search_for("Zorvina")[0]); t.refresh()
    w._keep_copies(); assert len(copies()) == 1
    t.apply_redactions()
    assert copies() == []
    w._keep_copies()
    kept = pymupdf.open(copies()[0])
    assert "Zorvina" not in kept[0].get_text() and b"Zorvina" not in kept.tobytes(expand=255, clean=True)


def test_apply_deletes_a_copy_left_for_later_of_the_same_file(qapp, text_pdf):
    crashed(text_pdf)
    w = MainWindow(); t = shown(w, text_pdf)
    t.pdf.checkpoint(); mark_redaction(t.pdf.doc[0], t.pdf.doc[0].search_for("alpha")[0])
    t.apply_redactions()
    assert copies() == []


def test_no_copy_is_written_while_a_question_is_open(qapp, text_pdf, monkeypatch):
    from ui import app as appmod
    w = MainWindow(); t = shown(w, text_pdf); note(t)
    monkeypatch.setattr(appmod.QApplication, "activeModalWidget", lambda: w)
    w._keep_copies()
    assert copies() == []


def test_a_recovered_redacted_file_is_still_saved_under_a_new_name(qapp, text_pdf, monkeypatch):
    w = MainWindow(); t = shown(w, text_pdf)
    t.pdf.checkpoint(); mark_redaction(t.pdf.doc[0], t.pdf.doc[0].search_for("alpha")[0])
    t.apply_redactions(); w._keep_copies(); w._keeper.stop()
    w2 = MainWindow(); monkeypatch.setattr(w2, "_ask", lambda *a: "Open them")
    w2.offer_recovery()
    suggested = []
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: suggested.append(a[2]) or ("", ""))
    assert not w2.save(w2.current_tab()) and "(redacted)" in suggested[0]


def test_a_protected_file_stays_protected_in_its_copy(qapp, encrypted_pdf, monkeypatch):
    from PySide6.QtWidgets import QInputDialog
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("secret", True))
    w = MainWindow(); t = shown(w, encrypted_pdf); note(t); w._keep_copies()
    assert pymupdf.open(copies()[0]).needs_pass


def test_a_file_that_was_never_saved_comes_back_unsaved(qapp, monkeypatch):
    d = pymupdf.open(); d.new_page().insert_text((72, 72), "made-up result")
    w = MainWindow(); w.open_new(d, "result.pdf"); w._keep_copies(); w._keeper.stop()
    w2 = MainWindow(); monkeypatch.setattr(w2, "_ask", lambda *a: "Open them")
    w2.offer_recovery()
    t = w2.current_tab()
    assert t.pdf.path is None and t.title == "result.pdf" and t.pdf.modified


def test_a_copy_after_clean_up_holds_the_name_nowhere(qapp, tmp_path):
    from pdfcore.document import PdfDoc
    from pdfcore.redact import apply_all, find_hidden, remove_hidden
    from test_redact_hidden import NAME, leftovers, make
    pdf = PdfDoc.open(make(tmp_path / "n.pdf"))
    mark_redaction(pdf.doc[0], pdf.doc[0].search_for(NAME)[0])
    report = apply_all(pdf.doc)
    remove_hidden(pdf.doc, find_hidden(pdf.doc, report.terms), report.terms)
    pdf.seal()
    recovery.write("x", pdf)
    assert leftovers((recovery.folder() / "x.pdf").read_bytes()) == []
    assert "zorvina" not in (recovery.folder() / "x.json").read_text().lower()
