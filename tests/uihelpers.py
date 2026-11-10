"""Drive the UI like a person: every position is a displayed page coordinate, mapped through the view."""
import time

import pymupdf
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication


def shown(w, path):
    tab = w.open_file(path)
    w.resize(1200, 800)
    w.show()
    QApplication.processEvents()
    return tab


def _viewport_pos(tab, page, pt) -> QPoint:
    return tab.view.mapFromScene(tab.view.page_to_scene(page, pymupdf.Rect(pt[0], pt[1], pt[0], pt[1])).topLeft())


def _scroll_to(tab, page, *pts):
    """Bring the middle of the given page points into view, so their viewport positions are stable."""
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    mid = (sum(xs) / len(xs), sum(ys) / len(ys))
    tab.view.centerOn(tab.view.page_to_scene(page, pymupdf.Rect(mid[0], mid[1], mid[0], mid[1])).topLeft())
    QApplication.processEvents()


def click(tab, page, pt):
    _scroll_to(tab, page, pt)
    QTest.mouseClick(tab.view.viewport(), Qt.LeftButton, Qt.NoModifier, _viewport_pos(tab, page, pt))
    QApplication.processEvents()


def drag(tab, page, a, b):
    _scroll_to(tab, page, a, b)
    vp, pa, pb = tab.view.viewport(), _viewport_pos(tab, page, a), _viewport_pos(tab, page, b)
    QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, pa)
    QTest.mouseMove(vp, (pa + pb) / 2)
    QTest.mouseMove(vp, pb)
    QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, pb)
    QApplication.processEvents()


def _word_rect(tab, page, word):
    from pdfcore.marks import to_displayed
    p = tab.pdf.doc[page]
    return to_displayed(p, p.search_for(word)[0])


def drag_over_words(tab, page, first, last):
    """Drag from just inside the start of `first` to just inside the end of `last` (first match of each on the page)."""
    a, b = _word_rect(tab, page, first), _word_rect(tab, page, last)
    drag(tab, page, (a.x0 + 1, (a.y0 + a.y1) / 2), (b.x1 - 1, (b.y0 + b.y1) / 2))


def drag_over_word(tab, page, word):
    drag_over_words(tab, page, word, word)


def double_click(tab, page, pt):
    _scroll_to(tab, page, pt)
    QTest.mouseDClick(tab.view.viewport(), Qt.LeftButton, Qt.NoModifier, _viewport_pos(tab, page, pt))
    QApplication.processEvents()


def type_and_commit(tab, text):
    """Type into the in-place editor and commit with Ctrl+Enter."""
    ed = tab.view.editor
    assert ed is not None, "no text box is open"
    ed.insertPlainText(text)
    QTest.keyClick(ed, Qt.Key_Return, Qt.ControlModifier)
    QApplication.processEvents()


def key(tab, qt_key, modifier=Qt.NoModifier):
    QTest.keyClick(tab.view, qt_key, modifier)
    QApplication.processEvents()


def wait_until(cond, timeout=10):
    end = time.monotonic() + timeout
    while not cond():
        if time.monotonic() > end:
            raise TimeoutError("condition not met in time")
        QApplication.processEvents()
        time.sleep(0.01)
