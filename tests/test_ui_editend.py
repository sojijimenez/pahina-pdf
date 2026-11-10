"""Task 35: every way an edit can end leaves the mark visible and the typed text kept (Pahina marks, Foxit marks, new typewriter text)."""
import pymupdf
import pytest
from helpers import foxit_mark
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget
from uihelpers import click, double_click, shown

from pdfcore.marks import add_box
from ui.app import MainWindow
from ui.tools import TypewriterTool

_KEEP: list = []


@pytest.fixture(autouse=True)
def _hold_pages():
    yield
    _KEEP.clear()


def marks(t, page=0):
    _KEEP.append(t.pdf.doc[page])  # PyMuPDF frees a mark with its page
    return list(_KEEP[-1].annots())


def texts(t, page=0):
    return [m.info["content"] for m in marks(t, page)]


def ink(t, page, rect):
    """Dark or red pixels of the page area as the window shows it (the page's own text lines are far away from the areas used here)."""
    t.view.tool.deselect() if hasattr(t.view.tool, "deselect") else None
    t.view.centerOn(t.view.page_to_scene(page, pymupdf.Rect(rect)).center())  # the area is on screen
    QApplication.processEvents()
    r = t.view.mapFromScene(t.view.page_to_scene(page, pymupdf.Rect(rect))).boundingRect()
    img = t.view.viewport().grab(r).toImage()
    return sum(1 for x in range(img.width()) for y in range(img.height())
               if (c := img.pixelColor(x, y)).lightness() < 140 or (c.red() > 180 and c.green() < 100 and c.blue() < 100))


KINDS = ["pahina", "foxit", "new"]
AREA = (40, 290, 330, 340)  # where the mark is, or where the new text goes


def start(kind, text_pdf, tmp_path):
    """A window with the page and an edit in progress: ' X' typed (not committed). Returns (window, tab, expected text when kept)."""
    w = MainWindow()
    if kind == "foxit":
        doc = pymupdf.open(text_pdf)
        foxit_mark(doc[0], (60, 300, 300, 318), "Old words")
        path = tmp_path / "foxit.pdf"
        doc.save(path)
        t = shown(w, str(path))
    else:
        t = shown(w, text_pdf)
        if kind == "pahina":
            add_box(t.pdf.doc[0], (60, 300, 300, 330), "Old words", 14, (0, 0, 0), 0, "Arial", None)
            t.refresh()
    w.show()
    QApplication.processEvents()
    if kind == "new":
        t.view.set_tool(TypewriterTool(t))
        click(t, 0, (80, 310))
        expect = "NEW"
        t.view.editor.insertPlainText("NEW")
    else:
        double_click(t, 0, (100, 309))
        expect = "Old words X"
        t.view.editor.moveCursor(t.view.editor.textCursor().MoveOperation.End)  # (a double-click puts the cursor at the clicked letter)
        t.view.editor.insertPlainText(" X")
    assert t.view.editor is not None
    return w, t, expect


def next_text_closed(t, kind):
    """The Typewriter stays on, so a click that ends a new text also opens the next one (empty, or the clicked text): close it."""
    if kind == "new" and t.view.editor is not None:
        QTest.keyClick(t.view.editor, Qt.Key_Escape)
        QApplication.processEvents()


def finished(t, kind, expect, kept=True):
    """The edit is over: no editor, no leftover cover, the text is kept, and the mark shows on the page."""
    QTest.qWait(50)
    QApplication.processEvents()
    next_text_closed(t, kind)
    assert t.view.editor is None
    assert not [i for i in t.view.scene().items() if i.zValue() in (5, 6)], "a cover or editor was left on the page"
    want = expect if kept else ("Old words" if kind != "new" else None)
    got = texts(t)
    if want is None:
        assert got == []
    else:
        assert got == [want], got
        t.view.goto(0)  # only the pages in view are drawn: bring the marked page back before looking at it
        QTest.qWait(400)
        assert ink(t, 0, AREA) > 8, "the mark is not on the page"


# ---- every ending -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("kind", KINDS)
def test_ctrl_enter(qapp, text_pdf, tmp_path, kind):
    w, t, expect = start(kind, text_pdf, tmp_path)
    QTest.keyClick(t.view.editor, Qt.Key_Return, Qt.ControlModifier)
    finished(t, kind, expect)


@pytest.mark.parametrize("kind", KINDS)
def test_click_elsewhere_on_the_page(qapp, text_pdf, tmp_path, kind):
    w, t, expect = start(kind, text_pdf, tmp_path)
    click(t, 0, (400, 700))
    finished(t, kind, expect)


@pytest.mark.parametrize("kind", KINDS)
def test_click_on_another_mark(qapp, text_pdf, tmp_path, kind):
    w, t, expect = start(kind, text_pdf, tmp_path)
    add_box(t.pdf.doc[0], (60, 500, 300, 530), "Other", 14, (0, 0, 0), 0, "Arial", None)
    t.refresh()
    click(t, 0, (100, 515))
    QTest.qWait(50)
    next_text_closed(t, kind)
    assert t.view.editor is None
    assert sorted(texts(t)) == sorted([expect, "Other"]), texts(t)
    assert ink(t, 0, AREA) > 8 and ink(t, 0, (40, 490, 330, 540)) > 8


@pytest.mark.parametrize("kind", KINDS)
def test_click_on_another_page(qapp, text_pdf, tmp_path, kind):
    w, t, expect = start(kind, text_pdf, tmp_path)
    click(t, 1, (300, 400))
    finished(t, kind, expect)


@pytest.mark.parametrize("kind", KINDS)
def test_escape(qapp, text_pdf, tmp_path, kind):
    w, t, expect = start(kind, text_pdf, tmp_path)
    QTest.keyClick(t.view.editor, Qt.Key_Escape)
    # an existing mark gets its old text back; typed text for a new mark is kept, never thrown away
    finished(t, kind, expect, kept=(kind == "new"))


@pytest.mark.parametrize("kind", KINDS)
def test_switching_tab_and_back(qapp, text_pdf, tmp_path, kind):
    w, t, expect = start(kind, text_pdf, tmp_path)
    other = pymupdf.open(); other.new_page(); p = tmp_path / "other.pdf"; other.save(p)
    w.open_file(str(p)); QApplication.processEvents()
    w.tabs.setCurrentIndex(0); QApplication.processEvents()
    finished(t, kind, expect)


@pytest.mark.parametrize("kind", KINDS)
def test_zoom_while_editing_then_commit(qapp, text_pdf, tmp_path, kind):
    w, t, expect = start(kind, text_pdf, tmp_path)
    t.view.set_zoom(t.view.zoom * 1.5); QApplication.processEvents()
    assert t.view.editor is not None and t.view.editor.toPlainText().endswith(("NEW", "X"))
    QTest.keyClick(t.view.editor, Qt.Key_Return, Qt.ControlModifier)
    finished(t, kind, expect)


@pytest.mark.parametrize("kind", KINDS)
def test_scroll_the_edit_out_of_view_and_back(qapp, text_pdf, tmp_path, kind):
    w, t, expect = start(kind, text_pdf, tmp_path)
    bar = t.view.verticalScrollBar(); here = bar.value()
    bar.setValue(bar.maximum()); QApplication.processEvents(); QTest.qWait(50)
    bar.setValue(here); QApplication.processEvents()
    assert t.view.editor is not None and t.view.editor.toPlainText().endswith(("NEW", "X"))
    QTest.keyClick(t.view.editor, Qt.Key_Return, Qt.ControlModifier)
    finished(t, kind, expect)


@pytest.mark.parametrize("kind", KINDS)
def test_undo_while_editing_undoes_the_typing_and_nothing_else(qapp, text_pdf, tmp_path, kind):
    w, t, expect = start(kind, text_pdf, tmp_path)
    t.pdf.checkpoint(); t.pdf.doc[0].insert_text((72, 700), "earlier change"); w._sync()  # an earlier step the Undo command could reach
    w.act_undo.trigger(); QApplication.processEvents()
    ed = t.view.editor
    assert ed is not None and not ed.toPlainText().endswith(("NEW", "X"))  # the typing was undone, inside the editor
    assert "earlier change" in t.pdf.doc[0].get_text()  # and the document step was left alone
    ed.insertPlainText("Z" if kind != "new" else "NEW")
    QTest.keyClick(ed, Qt.Key_Return, Qt.ControlModifier)
    QTest.qWait(50)
    assert t.view.editor is None and texts(t) and ink(t, 0, AREA) > 8


@pytest.mark.parametrize("kind", ["pahina", "foxit"])
def test_double_click_the_same_mark_again(qapp, text_pdf, tmp_path, kind):
    w, t, expect = start(kind, text_pdf, tmp_path)
    ed = t.view.editor
    double_click(t, 0, (100, 309))
    assert t.view.editor is ed and ed.toPlainText().endswith("X")  # the same editor, text kept (the second double-click selects a word)
    QTest.keyClick(ed, Qt.Key_Right)  # drop the word selection, so the commit below keeps all of it
    QTest.keyClick(ed, Qt.Key_Return, Qt.ControlModifier)
    QTest.qWait(50)
    assert t.view.editor is None and len(texts(t)) == 1 and texts(t)[0].startswith("Old words") and ink(t, 0, AREA) > 8


@pytest.mark.parametrize("kind", KINDS)
def test_closing_the_window_keeps_the_text_and_asks(qapp, text_pdf, tmp_path, kind, monkeypatch):
    w, t, expect = start(kind, text_pdf, tmp_path)
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[2]) or QMessageBox.Cancel)
    w.close()
    QApplication.processEvents()
    assert asked, "the window closed without asking about the edit"
    assert w.tabs.count() == 1 and texts(t) == [expect]


@pytest.mark.parametrize("kind", KINDS)
def test_the_window_losing_focus(qapp, text_pdf, tmp_path, kind):
    w, t, expect = start(kind, text_pdf, tmp_path)
    other = QWidget(); other.show(); other.activateWindow(); QApplication.processEvents(); QTest.qWait(50)
    ed = t.view.editor
    if ed is not None:  # still open: it must still hold the text, and ending it keeps it
        assert ed.toPlainText().endswith(("NEW", "X"))
        QTest.keyClick(ed, Qt.Key_Return, Qt.ControlModifier)
    other.close()
    finished(t, kind, expect)


@pytest.mark.parametrize("kind", KINDS)
def test_choosing_another_tool_commits(qapp, text_pdf, tmp_path, kind):
    w, t, expect = start(kind, text_pdf, tmp_path)
    w.tool_actions["select"].trigger() if "select" in w.tool_actions else t.view.set_tool(t.select_tool)
    finished(t, kind, expect)


@pytest.mark.parametrize("kind", KINDS)
def test_saving_while_editing_saves_the_typed_text(qapp, text_pdf, tmp_path, kind):
    w, t, expect = start(kind, text_pdf, tmp_path)
    assert w.save(t) is True or t.pdf.path is None  # (a file on disk: written; the typed text is part of it)
    QTest.qWait(50)
    assert t.view.editor is None and texts(t) == [expect]
    saved = pymupdf.open(t.pdf.path)
    assert [a.info["content"] for a in saved[0].annots()] == [expect]
