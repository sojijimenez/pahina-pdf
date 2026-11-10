"""Dragging a text selection past the edge of the window scrolls the document and keeps extending the selection, across pages."""
import time

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from uihelpers import _viewport_pos, _word_rect, shown

from ui.app import MainWindow


def _wait(ms):
    end = time.time() + ms / 1000
    while time.time() < end:
        QApplication.processEvents()
        time.sleep(0.005)


def test_holding_the_drag_below_the_window_scrolls_and_selects_into_later_pages(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); v = t.view; vp = v.viewport()
    a = _word_rect(t, 0, "alpha")
    start = _viewport_pos(t, 0, (a.x0 + 1, (a.y0 + a.y1) / 2))
    before = v.verticalScrollBar().value()
    QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, start)
    below = QPoint(start.x(), vp.height() + 80)
    v._pointer = lambda: below
    QTest.mouseMove(vp, below)
    _wait(600)
    QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, below)
    assert v.verticalScrollBar().value() > before + 100
    pages = sorted(t.selection_rects())
    assert pages[0] == 0 and len(pages) >= 2 and pages == list(range(pages[0], pages[-1] + 1))
    assert t.text_tool.text().count("\n") >= 1


def test_the_drag_stops_scrolling_after_release(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); v = t.view; vp = v.viewport()
    a = _word_rect(t, 0, "alpha")
    start = _viewport_pos(t, 0, (a.x0 + 1, (a.y0 + a.y1) / 2))
    QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, start)
    below = QPoint(start.x(), vp.height() + 80); v._pointer = lambda: below
    QTest.mouseMove(vp, below); _wait(150)
    QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, below)
    pos = v.verticalScrollBar().value(); _wait(200)
    assert v.verticalScrollBar().value() == pos and not v._scroll_timer.isActive()
