"""Ctrl+wheel and touchpad pinch (which Windows sends as Ctrl+wheel) zoom around the cursor and never throw the view to page 1."""
import pymupdf
from PySide6.QtCore import Qt, QPointF, QPoint
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from uihelpers import shown
from ui.app import MainWindow

def wheel(v, d, pos):
    pos = QPointF(*pos)
    ev = QWheelEvent(pos, v.viewport().mapToGlobal(pos), QPoint(0, 0), QPoint(0, d), Qt.NoButton, Qt.ControlModifier, Qt.NoScrollPhase, False)
    QApplication.sendEvent(v.viewport(), ev)

def test_probe(qapp, tmp_path):
    d = pymupdf.open()
    for i in range(60): d.new_page().insert_text((72, 100), f"page {i+1}")
    p = tmp_path / "m.pdf"; d.save(p)
    w = MainWindow(); t = shown(w, str(p)); v = t.view
    for label, move in [("no move", None), ("move to corner", (3, 3)), ("move to middle", (600, 400))]:
        v.goto(30); QApplication.processEvents(); QTest.qWait(200)
        if move: QTest.mouseMove(v.viewport(), QPoint(*move)); QApplication.processEvents()
        b = v.current_page(); spot = v.mapToScene(QPoint(600, 400)); wheel(v, 120, (600, 400)); QApplication.processEvents(); QTest.qWait(300)
        now = v.mapFromScene(spot)
        assert v.current_page() == b and abs(now.x() - 600) <= 10 and abs(now.y() - 400) <= 10
        wheel(v, -120, (600, 400)); wheel(v, 30, (200, 300)); wheel(v, -30, (200, 300)); QApplication.processEvents()
        assert abs(v.current_page() - b) <= 1
