import pymupdf
from PySide6.QtWidgets import QFileDialog, QMessageBox

from pdfcore.edits import mark_redaction
from ui.app import MainWindow
from ui.redactdialog import HiddenWordsDialog
from tests.uihelpers import shown

NAME = "Zorvina"


def made(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 100), f"Paid to {NAME} today")
    doc.set_metadata({"title": f"Voucher of {NAME}"})
    doc.set_toc([[1, f"{NAME} file", 1]])
    path = tmp_path / "voucher.pdf"
    doc.save(path)
    return str(path)


def mark(t):
    page = t.pdf.doc[0]
    t.pdf.checkpoint()
    mark_redaction(page, page.search_for(NAME)[0])
    t.refresh()


def redacting(monkeypatch, act=lambda d: None, answer=QMessageBox.Yes):
    """Answer the Apply question and drive the window that lists the other places. Returns what was asked and shown."""
    asked, dialogs = [], []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[2]) or answer)

    def run(self):
        dialogs.append(self)
        act(self)
        return 0

    monkeypatch.setattr(HiddenWordsDialog, "exec", run)
    return asked, dialogs


def test_apply_asks_once_and_cannot_be_undone(qapp, tmp_path, monkeypatch):
    w = MainWindow(); t = shown(w, made(tmp_path)); mark(t)
    asked, _ = redacting(monkeypatch)
    w.act_apply_redactions.trigger()
    assert len(asked) == 1 and "cannot be undone" in asked[0]
    assert not t.pdf.can_undo and not t.pdf.can_redo and t.pdf.modified
    t.undo()
    assert NAME not in t.pdf.doc[0].get_text()


def test_apply_answered_no_changes_nothing(qapp, tmp_path, monkeypatch):
    w = MainWindow(); t = shown(w, made(tmp_path)); mark(t)
    redacting(monkeypatch, answer=QMessageBox.No)
    w.act_apply_redactions.trigger()
    assert t.has_redaction_marks() and NAME in t.pdf.doc[0].get_text() and t.pdf.can_undo


def test_window_lists_places_all_ticked_and_removes_them(qapp, tmp_path, monkeypatch):
    seen = {}

    def act(d):
        seen["rows"] = [(b.text(), b.isChecked()) for b, _ in d.checks]
        d.remove_button.click()
        seen["after"] = d.intro.text()

    w = MainWindow(); t = shown(w, made(tmp_path)); mark(t)
    redacting(monkeypatch, act)
    w.act_apply_redactions.trigger()
    assert [r for r, _ in seen["rows"]] == ["File details: Title: found once", "Bookmark to page 1: found once"]
    assert all(on for _, on in seen["rows"]) and "not found anywhere else" in seen["after"]
    assert NAME not in t.pdf.doc.metadata["title"] and NAME not in t.pdf.doc.get_toc()[0][1]


def test_unticked_place_is_said_to_keep_the_word(qapp, tmp_path, monkeypatch):
    seen = {}

    def act(d):
        d.checks[0][0].setChecked(False)
        seen["warning"] = d.warning.text()
        d.remove_button.click()

    w = MainWindow(); t = shown(w, made(tmp_path)); mark(t)
    redacting(monkeypatch, act)
    w.act_apply_redactions.trigger()
    assert seen["warning"] == "The word stays in: File details: Title."
    assert NAME in t.pdf.doc.metadata["title"] and NAME not in t.pdf.doc.get_toc()[0][1]


def test_save_after_apply_asks_for_a_new_name_and_leaves_the_original(qapp, tmp_path, monkeypatch):
    path = made(tmp_path)
    before = open(path, "rb").read()
    w = MainWindow(); t = shown(w, path); mark(t)
    redacting(monkeypatch)
    w.act_apply_redactions.trigger()
    suggested = []

    def ask(parent, title, suggest, filt):
        suggested.append(suggest)
        return suggest, filt

    monkeypatch.setattr(QFileDialog, "getSaveFileName", ask)
    assert w.save()
    assert suggested[0].endswith("voucher (redacted).pdf") and t.pdf.path == suggested[0]
    assert open(path, "rb").read() == before
    assert NAME not in pymupdf.open(suggested[0])[0].get_text()
    assert w.save() and len(suggested) == 1  # from here on an ordinary file


def test_cancelled_save_as_after_apply_keeps_asking(qapp, tmp_path, monkeypatch):
    path = made(tmp_path)
    before = open(path, "rb").read()
    w = MainWindow(); t = shown(w, path); mark(t)
    redacting(monkeypatch)
    w.act_apply_redactions.trigger()
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: ("", ""))
    assert not w.save() and not w.save() and open(path, "rb").read() == before and t.pdf.modified
