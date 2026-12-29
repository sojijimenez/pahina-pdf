"""The warnings before a file is written: boxes not applied, and a file changed by something else."""
import pymupdf
import pytest
from PySide6.QtWidgets import QFileDialog, QMessageBox

from pdfcore.edits import mark_redaction
from ui.app import MainWindow
from ui.printing import PrintDialog
from ui.redactdialog import HiddenWordsDialog
from tests.uihelpers import shown

MARKS = "1 place is marked but the text is still there."


def press(monkeypatch, *labels):
    """Press these buttons, one per message box that appears. Returns (text, buttons, default) of each box."""
    seen, queue = [], list(labels)

    def run(box):
        texts = [b.text() for b in box.buttons()]
        default = box.defaultButton().text() if box.defaultButton() else None
        seen.append((box.text(), texts, default))
        label = queue.pop(0)
        next(b for b in box.buttons() if b.text() == label).click()
        return 0

    monkeypatch.setattr(QMessageBox, "exec", run)
    monkeypatch.setattr(HiddenWordsDialog, "exec", lambda self: 0)
    monkeypatch.setattr(MainWindow, "_say", lambda self, text: None)
    return seen


def marked(tmp_path, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf)
    t.pdf.checkpoint()
    page = t.pdf.doc[0]
    mark_redaction(page, page.search_for("beta")[0])
    t.refresh()
    return w, t


def read(path):
    with open(path, "rb") as f:
        return f.read()


def save_to(monkeypatch, path):
    suggested = []
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda p, title, suggest, f: (suggested.append(suggest) or str(path), f))
    return suggested


def test_save_warns_and_cancel_writes_nothing(qapp, tmp_path, text_pdf, monkeypatch):
    before = read(text_pdf)
    w, t = marked(tmp_path, text_pdf)
    seen = press(monkeypatch, "Cancel")
    assert not w.save() and read(text_pdf) == before
    assert seen[0][0] == MARKS and set(seen[0][1]) == {"Apply and save", "Continue without applying", "Cancel"}


def test_save_continue_keeps_the_boxes(qapp, tmp_path, text_pdf, monkeypatch):
    w, t = marked(tmp_path, text_pdf)
    press(monkeypatch, "Continue without applying")
    assert w.save() and t.has_redaction_marks() and pymupdf.open(text_pdf)[0].search_for("beta")


def test_save_apply_goes_to_a_new_name(qapp, tmp_path, text_pdf, monkeypatch):
    before = read(text_pdf)
    w, t = marked(tmp_path, text_pdf)
    press(monkeypatch, "Apply and save")
    suggested = save_to(monkeypatch, tmp_path / "out.pdf")
    assert w.save() and suggested[0].endswith("text (redacted).pdf") and read(text_pdf) == before
    assert not pymupdf.open(tmp_path / "out.pdf")[0].search_for("beta")


def test_save_as_warns(qapp, tmp_path, text_pdf, monkeypatch):
    w, t = marked(tmp_path, text_pdf)
    seen = press(monkeypatch, "Cancel")
    save_to(monkeypatch, tmp_path / "out.pdf")
    assert not w.save_as() and seen[0][0] == MARKS and not (tmp_path / "out.pdf").exists()


@pytest.mark.parametrize("label, printed, left", [("Cancel", 0, True), ("Continue without applying", 1, True), ("Apply and print", 1, False)])
def test_print_warns(qapp, tmp_path, text_pdf, monkeypatch, label, printed, left):
    w, t = marked(tmp_path, text_pdf)
    opened = []
    monkeypatch.setattr(PrintDialog, "__init__", lambda self, tab: None)
    monkeypatch.setattr(PrintDialog, "exec", lambda self: opened.append(1))
    seen = press(monkeypatch, label)
    w.act_print.trigger()
    assert seen[0][0] == MARKS and len(opened) == printed and t.has_redaction_marks() == left


@pytest.mark.parametrize("label, written", [("Cancel", False), ("Continue without applying", True), ("Apply and save", True)])
def test_locked_copy_warns(qapp, tmp_path, text_pdf, monkeypatch, label, written):
    w, t = marked(tmp_path, text_pdf)
    out = tmp_path / "locked.pdf"
    seen = press(monkeypatch, label)
    save_to(monkeypatch, out)
    w.save_locked()
    assert seen[0][0] == MARKS and out.exists() == written
    if written:
        assert bool(pymupdf.open(out)[0].search_for("beta")) == (label != "Apply and save")


@pytest.mark.parametrize("close", ["close_tab", "window"])
def test_saving_from_the_close_question_warns(qapp, tmp_path, text_pdf, monkeypatch, close):
    w, t = marked(tmp_path, text_pdf)
    monkeypatch.setattr(w, "_ask_close", lambda tab: QMessageBox.StandardButton.Save)
    seen = press(monkeypatch, "Cancel")
    assert (w.close_tab(0) if close == "close_tab" else w.close()) is False
    assert seen[0][0] == MARKS and w.tabs.count() == 1


def changed(tmp_path, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf)
    t.pdf.checkpoint()
    t.pdf.doc[0].insert_text((72, 300), "mine")
    with open(text_pdf, "ab") as f:
        f.write(b"\n% someone else\n")
    return w, t, read(text_pdf)


def test_changed_on_disk_cancel(qapp, tmp_path, text_pdf, monkeypatch):
    w, t, theirs = changed(tmp_path, text_pdf)
    seen = press(monkeypatch, "Cancel")
    assert not w.save() and read(text_pdf) == theirs
    assert set(seen[0][1]) == {"Save as a new file", "Replace it anyway", "Cancel"} and seen[0][2] == "Save as a new file"


def test_changed_on_disk_replace_then_no_more_questions(qapp, tmp_path, text_pdf, monkeypatch):
    w, t, _ = changed(tmp_path, text_pdf)
    seen = press(monkeypatch, "Replace it anyway")
    assert w.save() and pymupdf.open("pdf", read(text_pdf))[0].search_for("mine") and w.save() and len(seen) == 1


def test_changed_on_disk_save_as_new(qapp, tmp_path, text_pdf, monkeypatch):
    w, t, theirs = changed(tmp_path, text_pdf)
    press(monkeypatch, "Save as a new file")
    suggested = save_to(monkeypatch, tmp_path / "mine.pdf")
    assert w.save() and suggested[0].endswith("text (copy).pdf") and read(text_pdf) == theirs and t.pdf.path.endswith("mine.pdf")


def test_save_as_over_the_changed_file_asks(qapp, tmp_path, text_pdf, monkeypatch):
    w, t, theirs = changed(tmp_path, text_pdf)
    press(monkeypatch, "Cancel")
    save_to(monkeypatch, text_pdf)
    assert not w.save_as() and read(text_pdf) == theirs


def test_deleted_file_is_just_saved(qapp, tmp_path, text_pdf, monkeypatch):
    w, t, _ = changed(tmp_path, text_pdf)
    import os
    os.remove(text_pdf)
    assert w.save()


def test_close_question_says_the_text_is_still_there(qapp, tmp_path, text_pdf, monkeypatch):
    w, t = marked(tmp_path, text_pdf)
    seen = []
    monkeypatch.setattr(QMessageBox, "question", lambda p, title, text, *a: seen.append(text) or QMessageBox.StandardButton.Discard)
    assert w.close_tab(0) and MARKS in seen[0]


@pytest.mark.parametrize("close", ["close_tab", "window"])
def test_closing_a_saved_file_with_boxes_warns(qapp, tmp_path, text_pdf, monkeypatch, close):
    w, t = marked(tmp_path, text_pdf)
    press(monkeypatch, "Continue without applying")
    assert w.save()
    seen = press(monkeypatch, "Cancel", "Continue without applying")
    again = lambda: w.close_tab(0) if close == "close_tab" else w.close()
    assert again() is False and w.tabs.count() == 1
    assert again() is True and w.tabs.count() == 0 and seen[0][0] == MARKS and "Apply and save" in seen[0][1]
