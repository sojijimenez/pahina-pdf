"""The one Select tool: marks and text, the default; and the Hand. Everything goes through real mouse events on the view."""
import pymupdf
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from uihelpers import _scroll_to, _viewport_pos, click, double_click, drag, drag_over_word, key, shown, type_and_commit

from pdfcore.marks import add_box, add_shape
from ui.app import MainWindow
from ui.tools import (
    BoxTool, CalloutTool, CheckTool, CrossTool, DateTool, HandTool, RedactTool, SelectTool, ShapeTool, StampTool,
    TypewriterTool,
)

_KEEP: list = []


@pytest.fixture(autouse=True)
def _hold_pages():
    yield
    _KEEP.clear()


def annots(t, page=0):
    _KEEP.append(t.pdf.doc[page])  # PyMuPDF frees an annotation with its page
    return list(_KEEP[-1].annots())


def hover(t, page, pt):
    """A mouse move with no button down, delivered to the view (QTest.mouseMove is skipped when the pointer was left there by an earlier test)."""
    _scroll_to(t, page, pt)
    vp = t.view.viewport(); pos = _viewport_pos(t, page, pt)
    QApplication.sendEvent(vp, QMouseEvent(QEvent.Type.MouseMove, QPointF(pos), QPointF(vp.mapToGlobal(pos)),
                                           Qt.MouseButton.NoButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
    return vp.cursor().shape()


def test_select_is_the_default_and_there_is_no_separate_text_or_mark_button(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf)
    assert isinstance(t.view.tool, SelectTool) and w.tool_actions["select"].isChecked()
    assert "text" not in w.tool_actions and list(w.tool_actions)[:2] == ["select", "hand"]
    assert not any("Select text" in a.text() or "Select mark" in a.text() for a in w.tool_bar.actions())


def test_dragging_over_text_selects_it_and_ctrl_c_copies(qapp, text_pdf):
    w = MainWindow(); w.activateWindow(); t = shown(w, text_pdf); drag_over_word(t, 0, "gamma")
    assert t.text_tool.text() == "gamma"
    t.copy_selection(); assert QApplication.clipboard().text() == "gamma"


def test_a_click_on_empty_page_clears_the_text_selection(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); drag_over_word(t, 0, "gamma"); assert t.text_tool.text()
    click(t, 0, (300, 700)); assert t.text_tool.text() == "" and t.selection_rects() == {}


def test_a_plain_click_on_a_word_does_not_select_it(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); click(t, 0, (80, 100)); assert t.text_tool.text() == ""


def test_pressing_on_a_mark_selects_it_and_drops_the_text_selection(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); add_box(t.pdf.doc[0], (50, 400, 250, 450), "B"); t.refresh()
    drag_over_word(t, 0, "gamma"); assert t.text_tool.text() == "gamma"
    click(t, 0, (100, 420)); tool = t.view.tool
    assert tool.selected() is not None and t.text_tool.text() == ""
    drag_over_word(t, 0, "gamma"); assert tool.selected() is None and t.text_tool.text() == "gamma"  # text again: the mark is let go


def test_a_mark_still_moves_and_resizes_and_deletes(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); add_shape(t.pdf.doc[0], "rect", (100, 400), (200, 460)); t.refresh()
    drag(t, 0, (150, 430), (250, 530)); r = annots(t)[0].rect
    assert (r.x0, r.y0) == pytest.approx((200, 500), abs=2)
    key(t, Qt.Key_Delete); assert annots(t) == []


def test_escape_clears_a_text_selection(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); t.view.setFocus(); drag_over_word(t, 0, "gamma"); key(t, Qt.Key_Escape)
    assert t.text_tool.text() == ""


def test_the_cursor_shows_what_a_press_would_do(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); add_box(t.pdf.doc[0], (50, 400, 250, 450), "B"); t.refresh()
    assert hover(t, 0, (300, 700)) == Qt.CursorShape.ArrowCursor
    w = next(w for w in t.pdf.doc[0].get_text("words") if w[4] == "gamma")
    assert hover(t, 0, ((w[0] + w[2]) / 2, (w[1] + w[3]) / 2)) == Qt.CursorShape.IBeamCursor
    assert hover(t, 0, (150, 425)) == Qt.CursorShape.SizeAllCursor
    click(t, 0, (150, 425))
    assert hover(t, 0, (250, 450)) == Qt.CursorShape.SizeFDiagCursor  # bottom right handle
    assert hover(t, 0, (250, 425)) == Qt.CursorShape.SizeHorCursor
    assert hover(t, 0, (150, 400)) == Qt.CursorShape.SizeVerCursor


def test_hand_still_scrolls_and_never_marks(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); w.tool_actions["hand"].trigger()
    assert isinstance(t.view.tool, HandTool) and t.view.dragMode() == t.view.DragMode.ScrollHandDrag
    drag(t, 0, (100, 100), (200, 200)); assert annots(t) == [] and t.text_tool.text() == "" and not t.pdf.modified
    w.tool_actions["select"].trigger(); assert isinstance(t.view.tool, SelectTool) and w.tool_actions["select"].isChecked()


# ---- after placing a mark the tool goes back to Select with the new mark selected -----------------

def placed(t, make_tool, act):
    t.view.set_tool(make_tool(t)); act()
    tool = t.view.tool
    assert isinstance(tool, SelectTool) and tool.selected() is not None and len(annots(t)) == 1
    assert tool.selected().xref == annots(t)[0].xref
    return tool


def test_typewriter_stays_on(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf)
    t.view.set_tool(TypewriterTool(t)); click(t, 0, (100, 300)); type_and_commit(t, "hello")
    assert isinstance(t.view.tool, TypewriterTool) and len(annots(t)) == 1


def test_text_box_stays_on(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf)
    t.view.set_tool(BoxTool(t)); drag(t, 0, (100, 300), (250, 360)); type_and_commit(t, "box")
    assert isinstance(t.view.tool, BoxTool) and len(annots(t)) == 1


def test_callout_then_select(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf)
    placed(t, CalloutTool, lambda: (drag(t, 0, (100, 300), (250, 360)), click(t, 0, (300, 500)), type_and_commit(t, "call")))


def test_shape_then_select(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf)
    placed(t, lambda t: ShapeTool(t, "ellipse"), lambda: drag(t, 0, (100, 300), (220, 380)))


def test_stamp_then_select(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf)
    placed(t, lambda t: StampTool(t, 0), lambda: click(t, 0, (200, 300)))


@pytest.mark.parametrize("make", [CheckTool, CrossTool, DateTool])
def test_check_cross_date_then_select(qapp, text_pdf, make):
    t = shown(MainWindow(), text_pdf)
    placed(t, make, lambda: click(t, 0, (200, 300)))


def test_the_toolbar_follows_the_automatic_switch(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); w.tool_actions["check"].trigger(); assert w.tool_actions["check"].isChecked()
    click(t, 0, (200, 300)); assert w.tool_actions["select"].isChecked() and not w.tool_actions["check"].isChecked()


def test_redact_keeps_its_tool_so_several_areas_can_be_marked(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); t.view.set_tool(RedactTool(t))
    drag(t, 0, (100, 300), (200, 340)); drag(t, 0, (100, 400), (200, 440))
    assert isinstance(t.view.tool, RedactTool) and len(annots(t)) == 2


def test_a_second_mark_after_the_switch_is_one_more_undo_step(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf)
    w.tool_actions["check"].trigger(); click(t, 0, (200, 300))
    w.tool_actions["cross"].trigger(); click(t, 0, (300, 300))
    assert len(annots(t)) == 2
    t.undo(); assert len(annots(t)) == 1
    t.undo(); assert annots(t) == []


def test_double_click_edits_the_selected_text_mark(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf)
    t.view.set_tool(TypewriterTool(t)); click(t, 0, (100, 300)); type_and_commit(t, "old")
    t.view.set_tool(t.select_tool)
    double_click(t, 0, (110, 306)); t.view.editor.moveCursor(t.view.editor.textCursor().MoveOperation.End); type_and_commit(t, " new")
    assert annots(t)[0].info["content"].endswith("new")


# ---- a drag on a scan says why nothing was selected -----------------------------------------------------------

SCAN_HINT = "This page is a scan, so it has no text to select. Click Tools, then OCR (make searchable), then try again."


def hint(w):
    return w.statusBar().currentMessage()


def test_a_drag_on_a_scan_explains_that_ocr_comes_first(qapp, scanned_pdf):
    w = MainWindow(); t = shown(w, scanned_pdf); w.show()
    drag(t, 0, (80, 120), (300, 160))
    assert hint(w) == SCAN_HINT and t.text_tool.text() == ""


def test_the_hint_is_shown_for_8_seconds(qapp, scanned_pdf, monkeypatch):
    from PySide6.QtWidgets import QStatusBar
    shown_for = []
    real = QStatusBar.showMessage
    monkeypatch.setattr(QStatusBar, "showMessage", lambda self, text, ms=0: (shown_for.append((text, ms)), real(self, text, ms))[1])
    w = MainWindow(); t = shown(w, scanned_pdf); drag(t, 0, (80, 120), (300, 160))
    assert (SCAN_HINT, 8000) in shown_for


def test_a_plain_click_on_a_scan_says_nothing(qapp, scanned_pdf):
    w = MainWindow(); t = shown(w, scanned_pdf); click(t, 0, (100, 140)); assert hint(w) == ""


def test_a_drag_on_empty_space_of_a_page_with_text_says_nothing(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); drag(t, 0, (300, 600), (500, 700)); assert hint(w) == ""


def test_a_drag_over_real_words_says_nothing_and_selects(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); drag_over_word(t, 0, "gamma"); assert hint(w) == "" and t.text_tool.text() == "gamma"


def test_after_ocr_the_same_drag_selects_the_word_and_says_nothing(qapp, scanned_pdf):
    from pdfcore.ocr import ocr_document
    w = MainWindow(); t = shown(w, scanned_pdf); drag(t, 0, (80, 120), (300, 160)); assert hint(w) == SCAN_HINT
    w.statusBar().clearMessage()
    t.pdf.checkpoint(); ocr_document(t.pdf.doc); t.refresh()
    drag_over_word(t, 0, "Invoice"); assert hint(w) == "" and t.text_tool.text() == "Invoice"


def test_a_drag_on_a_blank_page_is_not_called_a_scan(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); t.pdf.doc.new_page(); t.refresh(); t.view.goto(10)
    drag(t, 10, (80, 120), (300, 160)); assert hint(w) == ""  # nothing there to OCR: no hint


def test_a_drag_that_moves_a_mark_does_not_show_the_hint(qapp, scanned_pdf):
    from pdfcore.marks import add_box
    w = MainWindow(); t = shown(w, scanned_pdf); add_box(t.pdf.doc[0], (50, 400, 250, 450), "B"); t.refresh()
    drag(t, 0, (100, 420), (200, 520)); assert hint(w) == ""
