"""Task 38: click a text to edit it, with the cursor where you click (Typewriter: one click; Select: double-click), like Foxit."""
import pymupdf
import pytest
from helpers import ap_bytes, foxit_mark
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from uihelpers import click, double_click, shown, type_and_commit

from pdfcore.marks import add_box
from ui.app import MainWindow
from ui.tools import SelectTool, TypewriterTool

_KEEP: list = []


@pytest.fixture(autouse=True)
def _hold_pages():
    yield
    _KEEP.clear()


def marks(t, page=0):
    _KEEP.append(t.pdf.doc[page])  # PyMuPDF frees a mark with its page
    return list(_KEEP[-1].annots())


def with_mark(tmp_path, text_pdf, kind="pahina", **kw):
    """A window on the text PDF with one text mark: Courier New 14 'Hello world' at (60,300), or a Foxit one."""
    w = MainWindow()
    if kind == "foxit":
        doc = pymupdf.open(text_pdf)
        foxit_mark(doc[0], (60, 300, 300, 310), kw.pop("text", "Wellness Leave"), 9.5)
        path = tmp_path / "foxit.pdf"
        doc.save(path)
        t = shown(w, str(path))
    else:
        t = shown(w, text_pdf)
        add_box(t.pdf.doc[0], (60, 300, 300, 330), "Hello world", 14, (0, 0, 0), 0, "Courier New", None)
        t.refresh()
    w.show()
    QApplication.processEvents()
    return w, t


X6 = 61 + 8.4 * 6 + 2  # just inside the left edge of the 7th letter ("w") of "Hello world", Courier New 14, pad 1


# ---- where the click lands ---------------------------------------------------------------------------------

def test_typewriter_click_on_a_text_edits_it_with_the_cursor_at_the_clicked_letter(qapp, tmp_path, text_pdf):
    w, t = with_mark(tmp_path, text_pdf)
    t.view.set_tool(TypewriterTool(t))
    click(t, 0, (X6, 310))
    ed = t.view.editor
    assert ed is not None and ed.toPlainText() == "Hello world" and ed.textCursor().position() == 6
    ed.insertPlainText("big ")
    QTest.keyClick(ed, Qt.Key_Return, Qt.ControlModifier)
    assert [m.info["content"] for m in marks(t)] == ["Hello big world"]  # edited in place, not a second text
    assert isinstance(t.view.tool, TypewriterTool) or t.view.tool is not None


def test_typewriter_click_on_empty_page_makes_a_new_text(qapp, tmp_path, text_pdf):
    w, t = with_mark(tmp_path, text_pdf)
    t.view.set_tool(TypewriterTool(t))
    click(t, 0, (300, 600))
    ed = t.view.editor
    assert ed is not None and ed.toPlainText() == ""
    type_and_commit(t, "New one")
    assert sorted(m.info["content"] for m in marks(t)) == ["Hello world", "New one"]


def test_select_double_click_puts_the_cursor_at_the_clicked_letter(qapp, tmp_path, text_pdf):
    w, t = with_mark(tmp_path, text_pdf)
    assert isinstance(t.view.tool, SelectTool)
    double_click(t, 0, (X6, 310))
    ed = t.view.editor
    assert ed is not None and ed.textCursor().position() == 6 and not ed.textCursor().hasSelection()


def test_the_hit_area_is_the_box_grown_by_4_pt(qapp, tmp_path, text_pdf):
    w, t = with_mark(tmp_path, text_pdf, "foxit")  # a 10 pt tall box at y 300..310
    t.view.set_tool(TypewriterTool(t))
    click(t, 0, (100, 296.5))  # 3.5 pt above the box
    assert t.view.editor is not None and t.view.editor.toPlainText().startswith("Wellness")
    QTest.keyClick(t.view.editor, Qt.Key_Escape)
    QApplication.processEvents()
    click(t, 0, (100, 313.5))  # 3.5 pt below
    assert t.view.editor is not None and t.view.editor.toPlainText().startswith("Wellness")
    QTest.keyClick(t.view.editor, Qt.Key_Escape)
    QApplication.processEvents()
    click(t, 0, (100, 316))  # 6 pt below: no text there, so a new one
    assert t.view.editor is not None and t.view.editor.toPlainText() == ""


@pytest.mark.parametrize("zoom", [1.0, 1.5, 0.75])
def test_a_real_double_click_on_a_10_pt_tall_foxit_text_opens_editing(qapp, tmp_path, text_pdf, zoom):
    w, t = with_mark(tmp_path, text_pdf, "foxit")
    t.view.set_zoom(zoom)
    double_click(t, 0, (100, 305))
    assert t.view.editor is not None and t.view.editor.toPlainText().startswith("Wellness Leave")


# ---- a normal text field -----------------------------------------------------------------------------------

def test_the_editor_is_a_normal_text_field(qapp, tmp_path, text_pdf):
    w, t = with_mark(tmp_path, text_pdf)
    t.view.set_tool(TypewriterTool(t))
    click(t, 0, (X6, 310))
    ed = t.view.editor
    QTest.keyClick(ed, Qt.Key_Home)
    assert ed.textCursor().position() == 0
    QTest.keyClick(ed, Qt.Key_End)
    assert ed.textCursor().position() == len("Hello world")
    QTest.keyClick(ed, Qt.Key_Left, Qt.ShiftModifier)
    QTest.keyClick(ed, Qt.Key_Left, Qt.ShiftModifier)
    assert ed.textCursor().selectedText() == "ld"
    QTest.keyClick(ed, Qt.Key_A, Qt.ControlModifier)
    assert ed.textCursor().selectedText() == "Hello world"
    QTest.keyClick(ed, Qt.Key_C, Qt.ControlModifier)
    assert QGuiApplication.clipboard().text() == "Hello world"
    QTest.keyClick(ed, Qt.Key_X, Qt.ControlModifier)
    assert ed.toPlainText() == ""
    QTest.keyClick(ed, Qt.Key_V, Qt.ControlModifier)
    assert ed.toPlainText() == "Hello world"
    QGuiApplication.clipboard().setText("a<b>bold</b>")  # pasted as plain text: no formatting comes along
    QTest.keyClick(ed, Qt.Key_V, Qt.ControlModifier)
    assert ed.toPlainText() == "Hello worlda<b>bold</b>"


def test_mouse_selection_and_double_click_a_word_inside_the_editor(qapp, tmp_path, text_pdf):
    w, t = with_mark(tmp_path, text_pdf)
    t.view.set_tool(TypewriterTool(t))
    click(t, 0, (X6, 310))
    ed = t.view.editor
    vp = t.view.viewport()
    word_pt = t.view.mapFromScene(t.view.page_to_scene(0, pymupdf.Rect(X6 + 8, 310, X6 + 8, 310)).topLeft())
    QTest.mouseDClick(vp, Qt.LeftButton, Qt.NoModifier, word_pt)
    QApplication.processEvents()
    assert t.view.editor is ed and ed.textCursor().selectedText() == "world"  # a double-click selects the word, it does not close the editor
    a = t.view.mapFromScene(t.view.page_to_scene(0, pymupdf.Rect(63, 310, 63, 310)).topLeft())
    b = t.view.mapFromScene(t.view.page_to_scene(0, pymupdf.Rect(63 + 8.4 * 4, 310, 63 + 8.4 * 4, 310)).topLeft())
    QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, a)
    QTest.mouseMove(vp, QPoint((a.x() + b.x()) // 2, a.y()))
    QTest.mouseMove(vp, b)
    QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, b)
    QApplication.processEvents()
    assert t.view.editor is ed and ed.textCursor().selectedText() == "Hell"  # a drag inside the text selects


# ---- text from other programs ------------------------------------------------------------------------------

def test_trailing_empty_lines_are_kept_and_the_cursor_starts_on_the_last_line_with_text(qapp, tmp_path, text_pdf):
    w, t = with_mark(tmp_path, text_pdf, "foxit", text="Wellness Leave\r\n")
    t.view.set_tool(TypewriterTool(t))
    click(t, 0, (400, 305))  # far from the mark: a new text (control)
    QTest.keyClick(t.view.editor, Qt.Key_Escape)
    t.view.set_tool(t.select_tool)
    double_click(t, 0, (100, 305))
    ed = t.view.editor
    assert ed is not None and ed.toPlainText().rstrip("\n") == "Wellness Leave" and ed.toPlainText().endswith("\n")  # the empty line is still there
    QTest.keyClick(ed, Qt.Key_End)
    assert ed.textCursor().blockNumber() == 0  # End goes to the end of the text line, not the empty one
    ed.moveCursor(ed.textCursor().MoveOperation.End)
    ed.moveCursor(ed.textCursor().MoveOperation.StartOfBlock)
    ed.setTextCursor(ed.textCursor())
    QTest.keyClick(ed, Qt.Key_Up)
    QTest.keyClick(ed, Qt.Key_End)
    ed.insertPlainText("!")
    QTest.keyClick(ed, Qt.Key_Return, Qt.ControlModifier)
    got = marks(t)[0].info["content"]
    assert got == "Wellness Leave!\r\n"  # typed on the text line; the original line ending is kept


def test_the_cursor_starts_at_the_end_of_the_last_text_line_when_nothing_was_clicked_in_it(qapp, tmp_path, text_pdf):
    w, t = with_mark(tmp_path, text_pdf, "foxit", text="Wellness Leave\r\n")
    t.view.set_tool(t.select_tool)
    t.view.tool.select(0, marks(t)[0])
    QTest.keyClick(t.view.viewport(), Qt.Key_X)  # typing on a selected text starts editing it, at the end of its text
    ed = t.view.editor
    assert ed is not None and ed.toPlainText().startswith("Wellness Leavex") and ed.textCursor().blockNumber() == 0


def test_an_unchanged_commit_keeps_the_foxit_text_exactly(qapp, tmp_path, text_pdf):
    w, t = with_mark(tmp_path, text_pdf, "foxit", text="Wellness Leave\r\n")
    before = ap_bytes(t.pdf.doc, marks(t)[0].xref)
    double_click(t, 0, (100, 305))
    QTest.keyClick(t.view.editor, Qt.Key_Return, Qt.ControlModifier)
    assert ap_bytes(t.pdf.doc, marks(t)[0].xref) == before and not t.pdf.can_undo and marks(t)[0].info["content"] == "Wellness Leave\r\n"


# ---- typing never goes nowhere --------------------------------------------------------------------------

def test_typing_with_the_typewriter_and_no_text_open_says_what_to_do(qapp, tmp_path, text_pdf):
    w, t = with_mark(tmp_path, text_pdf)
    t.view.set_tool(TypewriterTool(t))
    t.view.viewport().setFocus()
    QTest.keyClick(t.view.viewport(), Qt.Key_A)
    QApplication.processEvents()
    assert "Click" in w.statusBar().currentMessage() and t.view.editor is None


def test_typing_on_a_selected_text_edits_it(qapp, tmp_path, text_pdf):
    w, t = with_mark(tmp_path, text_pdf)
    click(t, 0, (100, 310))  # Select tool: a click selects the mark
    assert t.view.tool.selected() is not None
    QTest.keyClick(t.view.viewport(), Qt.Key_Z)
    ed = t.view.editor
    assert ed is not None and ed.toPlainText() == "Hello worldz"
    QTest.keyClick(ed, Qt.Key_Return, Qt.ControlModifier)
    assert marks(t)[0].info["content"] == "Hello worldz"


def test_keys_that_are_not_text_are_left_alone(qapp, tmp_path, text_pdf):
    w, t = with_mark(tmp_path, text_pdf)
    click(t, 0, (100, 310))
    QTest.keyClick(t.view.viewport(), Qt.Key_Z, Qt.ControlModifier)  # a shortcut, not typing
    QApplication.processEvents()
    assert t.view.editor is None


# ---- keys while editing go to the text, through the view as the real keyboard sends them -------------------------

def test_backspace_and_delete_while_editing_a_selected_text_edit_the_text_not_the_mark(qapp, tmp_path, text_pdf):
    w, t = with_mark(tmp_path, text_pdf)
    double_click(t, 0, (X6, 310))  # Select tool: the mark is selected AND being edited
    ed = t.view.editor
    assert ed is not None and t.view.tool.selected() is not None
    for key in (Qt.Key_Backspace, Qt.Key_Backspace, Qt.Key_Delete):
        QTest.keyClick(t.view, key)  # keys reach the view first, as with a real keyboard
    QApplication.processEvents()
    assert t.view.editor is ed and ed.toPlainText() == "Hellorld"
    assert len(marks(t)) == 1 and t.view.tool.selected() is not None  # the mark was not deleted
    QTest.keyClick(ed, Qt.Key_Return, Qt.ControlModifier)
    assert [m.info["content"] for m in marks(t)] == ["Hellorld"]


def test_typed_letters_reach_the_open_editor_once(qapp, tmp_path, text_pdf):
    w, t = with_mark(tmp_path, text_pdf)
    double_click(t, 0, (X6, 310))
    ed = t.view.editor
    for ch in (Qt.Key_X, Qt.Key_Y):
        QTest.keyClick(t.view, ch)
    QApplication.processEvents()
    assert t.view.editor is ed and ed.toPlainText() == "Hello xyworld"
