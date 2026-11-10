import os
import stat
import time
from pathlib import Path

import pymupdf
import pytest
from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QDropEvent
from PySide6.QtWidgets import QInputDialog, QMessageBox
from uihelpers import drag, key, shown

from ui.app import MainWindow


def test_open_shows_tab(qapp, text_pdf):
    w = MainWindow(); t = w.open_file(text_pdf); assert w.tabs.count() == 1 and t.thumbs.count() == 10


def test_two_tabs(qapp, text_pdf, rotated_pdf):
    w = MainWindow(); w.open_file(text_pdf); w.open_file(rotated_pdf); assert w.tabs.count() == 2


def test_same_file_opens_once(qapp, text_pdf):
    w = MainWindow(); a = w.open_file(text_pdf); b = w.open_file(text_pdf, page=3)
    assert a is b and w.tabs.count() == 1 and b.view.current_page() == 3


def test_fit_width(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); t.view.zoom_mode("width")
    assert abs(t.view.page_to_scene(0, t.pdf.doc[0].rect).width() * t.view.transform().m11() - t.view.viewport().width()) < 30


def test_fit_page_and_actual(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); v = t.view; v.zoom_mode("page")
    h = v.page_to_scene(0, t.pdf.doc[0].rect).height() * v.zoom
    assert h <= v.viewport().height() and h > v.viewport().height() - 40
    v.zoom_mode("actual"); assert v.zoom_percent() == 100 and v.mode is None


def test_zoom_limits_and_step(qapp, text_pdf):
    v = shown(MainWindow(), text_pdf).view
    v.set_zoom(1000); assert v.zoom_percent() == 800
    v.set_zoom(0.0001); assert v.zoom_percent() == 10
    v.set_zoom(v._actual()); v.zoom_by(1.25); assert v.zoom_percent() == 125 and v.mode is None


def test_layout_two(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); t.view.set_layout("two")
    a, b = (t.view.page_to_scene(i, t.pdf.doc[i].rect) for i in (0, 1))
    assert a.top() == b.top() and a.right() < b.left()
    c = t.view.page_to_scene(2, t.pdf.doc[2].rect); assert c.top() > a.bottom()


def test_layout_single_shows_one_page(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); v = t.view; v.set_layout("single"); v.goto(3)
    assert v.sceneRect().contains(v.page_to_scene(3, t.pdf.doc[3].rect))
    assert not v.sceneRect().intersects(v.page_to_scene(4, t.pdf.doc[4].rect)) and v.rendered_count() >= 1


def test_goto_and_signal(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); seen = []; t.view.pageChanged.connect(seen.append); t.view.goto(6)
    assert t.view.current_page() == 6 and 6 in seen


def test_page_keys(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); t.view.setFocus()
    key(t, Qt.Key_PageDown); key(t, Qt.Key_PageDown); assert t.view.current_page() == 2
    key(t, Qt.Key_PageUp); assert t.view.current_page() == 1
    key(t, Qt.Key_End); assert t.view.current_page() == 9
    key(t, Qt.Key_Home); assert t.view.current_page() == 0


def test_scrolling_updates_current_page(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); v = t.view; v.set_zoom(v._actual())
    bar = v.verticalScrollBar(); bar.setValue(bar.maximum()); assert v.current_page() == 9


def test_rotate_view_not_saved(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); t.view.rotate_view(90)
    assert t.pdf.doc[0].rotation == 0 and not t.pdf.modified


def test_scene_page_roundtrip(qapp, rotated_pdf):
    t = shown(MainWindow(), rotated_pdf); t.view.rotate_view(90)
    r = t.view.page_to_scene(1, pymupdf.Rect(100, 100, 110, 110))
    pg, pt = t.view.scene_to_page(r.center()); assert pg == 1 and pt.distance_to((105, 105)) < 1


@pytest.mark.parametrize("view_rot", [0, 90, 180, 270])
@pytest.mark.parametrize("page_no", [0, 1, 2])
def test_view_rotation_matches_what_is_drawn(qapp, rotated_pdf, view_rot, page_no):
    """page_to_scene must land on the ink: the word is dark there and the page is blank a little below it."""
    t = shown(MainWindow(), rotated_pdf); v = t.view
    v.rotate_view(view_rot); v.goto(page_no); v._render_visible()
    page = t.pdf.doc[page_no]
    word = pymupdf.Rect(page.search_for("alpha")[0] * page.rotation_matrix)  # displayed rect of the word
    item, _ = v._pix[page_no]; img = item.pixmap().toImage()

    def darkness(scene_rect):
        k = 1 / item.scale()
        x0, y0 = (scene_rect.left() - item.x()) * k, (scene_rect.top() - item.y()) * k
        x1, y1 = (scene_rect.right() - item.x()) * k, (scene_rect.bottom() - item.y()) * k
        pts = [(x, y) for x in range(int(x0), int(x1)) for y in range(int(y0), int(y1))]
        return sum(img.pixelColor(x, y).red() < 128 for x, y in pts) / len(pts)

    assert darkness(v.page_to_scene(page_no, word)) > 0.05
    assert darkness(v.page_to_scene(page_no, word + (0, 200, 0, 200))) == 0


class Recorder:
    def __init__(self): self.log = []
    def press(self, page, pt): self.log.append(("press", page, tuple(pt)))
    def move(self, page, pt): self.log.append(("move", page, tuple(pt)))
    def release(self, page, pt): self.log.append(("release", page, tuple(pt)))
    def key(self, e): return False
    def cancel(self): self.log.append(("cancel",))


@pytest.mark.parametrize("rot", [0, 90, 270])
def test_tool_gets_displayed_page_points(qapp, rotated_pdf, rot):
    t = shown(MainWindow(), rotated_pdf); t.view.rotate_view(rot); rec = Recorder(); t.view.set_tool(rec)
    drag(t, 1, (100, 100), (200, 150))
    kinds = [e[0] for e in rec.log]
    assert kinds[0] == "press" and kinds[-1] == "release" and "move" in kinds
    assert rec.log[0][1] == 1 and pymupdf.Point(rec.log[0][2]).distance_to((100, 100)) < 2
    assert pymupdf.Point(rec.log[-1][2]).distance_to((200, 150)) < 2
    t.view.set_tool(None); assert rec.log[-1] == ("cancel",)


def test_highlights_follow_pages(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); v = t.view; r = pymupdf.Rect(100, 100, 150, 120)
    v.set_highlights({2: [r]}, current=(2, 0)); assert len(v._hl_items) == 1
    assert v._hl_items[0].rect() == v.page_to_scene(2, r)
    v.rotate_view(90); assert v._hl_items[0].rect() == v.page_to_scene(2, r)
    v.set_highlights({}); assert not v._hl_items


def test_recent_and_last_page(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); t.view.goto(4); w.close_tab(0)
    assert w.recent_files()[0] == str(Path(text_pdf)); t2 = MainWindow().open_file(text_pdf); assert t2.view.current_page() == 4


def test_recent_is_capped_and_deduplicated(qapp, text_pdf, rotated_pdf, tmp_path):
    w = MainWindow()
    for i in range(20):
        w._add_recent(str(tmp_path / f"f{i}.pdf"))
    w._add_recent(text_pdf); w._add_recent(rotated_pdf); w._add_recent(text_pdf)
    r = w.recent_files(); assert len(r) == 15 and r[:2] == [text_pdf, rotated_pdf] and r.count(text_pdf) == 1


def test_settings_are_ini_in_temp_folder(qapp, text_pdf, tmp_settings):
    MainWindow().open_file(text_pdf)
    assert list(tmp_settings.rglob("PahinaPDF.ini"))


def test_big_pdf_opens_fast(qapp, big_pdf):
    t0 = time.perf_counter(); t = shown(MainWindow(), big_pdf); qapp.processEvents()
    assert time.perf_counter() - t0 < 2.0 and t.view.rendered_count() <= 5 and t.thumbs.rendered_count() < 40


def test_big_pdf_goto_far_page(qapp, big_pdf):
    t = shown(MainWindow(), big_pdf); t.view.goto(900); qapp.processEvents()
    assert t.view.current_page() == 900 and t.view.rendered_count() <= 5 and 900 in t.view._pix


def test_render_cache_is_capped(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); v = t.view; v.set_zoom(0.3)
    for i in range(10):
        v.goto(i)
    assert v.rendered_count() <= 30


def test_password_prompt(qapp, encrypted_pdf, monkeypatch):
    answers = iter([("nope", True), ("secret", True)]); monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: next(answers))
    assert MainWindow().open_file(encrypted_pdf).pdf.page_count > 0


def test_password_cancel_and_three_tries(qapp, encrypted_pdf, monkeypatch):
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("", False))
    assert MainWindow().open_file(encrypted_pdf) is None
    msgs = []; monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: msgs.append(a[2]))
    n = []; monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: n.append(1) or ("bad", True))
    assert MainWindow().open_file(encrypted_pdf) is None and len(n) == 3 and "not accepted" in msgs[0]


def test_damaged_file_message(qapp, tmp_path, monkeypatch):
    p = tmp_path / "bad.pdf"; p.write_bytes(b"x"); msgs = []; monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: msgs.append(a[2]))
    assert MainWindow().open_file(str(p)) is None and "not a PDF" in msgs[0]


def test_unsaved_prompt(qapp, text_pdf, monkeypatch):
    w = MainWindow(); t = shown(w, text_pdf); t.pdf.checkpoint(); t.pdf.doc[0].set_rotation(90); asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(1) or QMessageBox.Cancel)
    assert not w.close_tab(0) and asked and w.tabs.count() == 1


def test_unsaved_save_and_discard(qapp, text_pdf, monkeypatch):
    w = MainWindow(); t = shown(w, text_pdf); t.pdf.checkpoint(); t.pdf.doc[0].set_rotation(90)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Save)
    assert w.close_tab(0) and pymupdf.open(text_pdf)[0].rotation == 90
    w = MainWindow(); t = shown(w, text_pdf); t.pdf.checkpoint(); t.pdf.doc[0].set_rotation(180)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Discard)
    assert w.close_tab(0) and pymupdf.open(text_pdf)[0].rotation == 90


def test_save_error_is_a_message_and_keeps_tab(qapp, text_pdf, monkeypatch):
    w = MainWindow(); t = shown(w, text_pdf); t.pdf.checkpoint(); t.pdf.doc[0].set_rotation(90); t.changed.emit()
    os.chmod(text_pdf, stat.S_IREAD); msgs = []; monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: msgs.append(a[2]))
    assert not w.save() and "could not be saved" in msgs[0] and t.pdf.modified


def test_title_and_status_follow_changes(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf)
    assert w.page_edit.text() == "1" and w.page_label.text() == "/ 10" and w.windowTitle() == "text.pdf - Pahina PDF" and w.tabs.tabText(0) == "text.pdf"
    t.view.goto(4); assert w.page_edit.text() == "5" and w.page_box.value() == 5
    w.page_edit.setText("8"); w.page_edit.returnPressed.emit(); assert t.view.current_page() == 7
    w.page_edit.setText("999"); w.page_edit.returnPressed.emit(); assert t.view.current_page() == 9 and w.page_edit.text() == "10"
    t.pdf.checkpoint(); t.pdf.doc[0].set_rotation(90); t.refresh([0])
    assert w.tabs.tabText(0) == "text.pdf *" and w.act_undo.isEnabled() and "%" in w.zoom_label.text()
    w.page_box.setValue(8); assert t.view.current_page() == 7


def test_zoom_box_typed(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); w.zoom_box.setCurrentText("200"); w._zoom_typed()
    assert t.view.zoom_percent() == 200
    w.zoom_box.setCurrentText("Fit page"); w._zoom_typed(); assert t.view.mode == "page"
    w.zoom_box.setCurrentText("abc"); w._zoom_typed(); assert w.zoom_box.currentText() == "Fit page"


def test_undo_redo_refresh_the_screen(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf)
    t.pdf.checkpoint(); t.pdf.doc.delete_page(0); t.refresh()
    assert t.view.page_count == 9 and t.thumbs.count() == 9
    t.undo(); assert t.view.page_count == 10 and t.thumbs.count() == 10 and t.pdf.doc.page_count == 10
    t.redo(); assert t.view.page_count == 9


def test_refresh_pages_only_redraws_those(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); v = t.view; before = {i: item for i, (item, _) in v._pix.items()}
    t.pdf.checkpoint(); t.pdf.doc[0].set_rotation(0); t.refresh([0])
    assert v._pix[0][0] is not before[0]


def test_thumbs_click_goes_to_page_and_follows(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); t.thumbs.pageClicked.emit(5); assert t.view.current_page() == 5
    t.view.goto(7); assert t.thumbs.selected() == [7]
    t.thumbs.select([1, 2]); t.view.goto(3); assert t.thumbs.selected() == [1, 2]  # several picked: left alone


def test_thumbs_are_lazy_and_filled(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); assert t.thumbs.rendered_count() >= 1
    assert not t.thumbs.item(0).icon().isNull()


def test_drop_opens_pdf(qapp, text_pdf, rotated_pdf):
    w = MainWindow(); mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(text_pdf), QUrl.fromLocalFile(rotated_pdf), QUrl.fromLocalFile("x.txt")])
    w.dropEvent(QDropEvent(QPointF(5, 5), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier))
    assert w.tabs.count() == 2


def test_close_event_asks_for_each_unsaved_tab(qapp, text_pdf, monkeypatch):
    w = MainWindow(); t = shown(w, text_pdf); t.pdf.checkpoint(); t.pdf.doc[0].set_rotation(90); t.changed.emit()
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Cancel)
    assert not w.close() and w.tabs.count() == 1
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Discard)
    assert w.close() and w.tabs.count() == 0


def test_menus_exist(qapp):
    w = MainWindow(); assert [a.text() for a in w.menuBar().actions()] == ["&File", "&Edit", "&View", "&Pages", "&Tools", "&Help"]
    assert not w.act_save.isEnabled()  # nothing open yet
