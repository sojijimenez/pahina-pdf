"""Between drawing a callout's box and clicking what it points at, an arrow follows the pointer."""
import pymupdf
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from uihelpers import _viewport_pos, click, drag, shown, type_and_commit

from ui.app import MainWindow
from ui.tools import BoxTool, CalloutTool

HINT = "Click what it points at (Esc cancels)"


@pytest.fixture(autouse=True)
def _one_window():
    """An earlier test's window left open would take the pointer moves."""
    yield
    for w in QApplication.topLevelWidgets():
        w.hide()


def boxed(path):
    w = MainWindow()
    t = shown(w, path)
    t.view.set_tool(CalloutTool(t))
    drag(t, 0, (100, 100), (260, 150))
    return w, t


def hover(t, pt, page=0):
    QTest.mouseMove(t.view.viewport(), _viewport_pos(t, page, pt))
    QApplication.processEvents()


def lines(t):
    """The preview's lines as ((x, y), (x, y)) in page coordinates."""
    origin = t.view.page_to_scene(0, pymupdf.Rect(0, 0, 0, 0)).topLeft()
    scale = (t.view.page_to_scene(0, pymupdf.Rect(100, 0, 100, 0)).topLeft().x() - origin.x()) / 100
    at = lambda p: ((p.x() - origin.x()) / scale, (p.y() - origin.y()) / scale)
    return [(at(i.line().p1()), at(i.line().p2())) for i in t.view._preview_items if hasattr(i, "line")]


def near(a, b):
    return abs(a[0] - b[0]) < 2 and abs(a[1] - b[1]) < 2


def has_arrow(t, start, end):
    return any(near(a, start) and near(b, end) for a, b in lines(t))


def gone(t):
    return not t.view._preview_items and not t.view.hint.isVisible()


def test_no_hint_before_the_box(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf)
    t.view.set_tool(CalloutTool(t))
    hover(t, (200, 300))
    assert gone(t)


def test_arrow_follows_the_pointer_from_the_nearest_side(qapp, text_pdf):
    w, t = boxed(text_pdf)
    assert t.view.hint.isVisible() and t.view.hint.text() == HINT
    hover(t, (180, 300))
    assert has_arrow(t, (180, 150), (180, 300))  # bottom middle, as the finished callout joins it
    hover(t, (330, 125))
    assert has_arrow(t, (260, 125), (330, 125))  # right middle
    assert not has_arrow(t, (180, 150), (180, 300))  # the old arrow is gone
    assert len(lines(t)) == 3  # the arrow and the two strokes of its head
    assert len(t.view._preview_items) == 4  # and the box stays


def test_click_takes_the_preview_away_and_it_is_not_saved_or_undoable(qapp, text_pdf, tmp_path):
    w, t = boxed(text_pdf)
    hover(t, (180, 300))
    assert not t.pdf.modified and not t.pdf.can_undo
    click(t, 0, (180, 300))
    assert gone(t)
    type_and_commit(t, "Call")
    assert [a.type[1] for a in t.pdf.doc[0].annots()] == ["FreeText"]
    t.undo()
    assert not list(t.pdf.doc[0].annots()) and not t.pdf.can_undo


def test_escape_takes_the_preview_away(qapp, text_pdf):
    w, t = boxed(text_pdf)
    hover(t, (180, 300))
    QTest.keyClick(t.view, Qt.Key.Key_Escape)
    assert gone(t)
    hover(t, (200, 320))
    assert gone(t) and not t.pdf.modified


def test_switching_tool_takes_the_preview_away(qapp, text_pdf):
    w, t = boxed(text_pdf)
    hover(t, (180, 300))
    t.view.set_tool(BoxTool(t))
    assert gone(t)


def test_switching_file_tab_takes_the_preview_away(qapp, text_pdf, rotated_pdf):
    w, t = boxed(text_pdf)
    hover(t, (180, 300))
    w.open_file(rotated_pdf)
    QApplication.processEvents()
    w.tabs.setCurrentWidget(t)
    QApplication.processEvents()
    assert gone(t)
    hover(t, (200, 320))
    assert gone(t)
