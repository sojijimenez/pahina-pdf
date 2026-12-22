"""The Combine files window, driven with real clicks and drops."""
import os

import pytest
from helpers import make_png
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QMessageBox, QPushButton
from uihelpers import shown

from ui.app import MainWindow
from ui.pagedialogs import CombineDialog


def drop(widget, paths):
    """Drop files on a widget the way Windows does: enter, move, drop."""
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
    pos = QPoint(20, 20)
    args = (Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    for event in (QDragEnterEvent(pos, *args), QDragMoveEvent(pos, *args), QDropEvent(QPointF(pos), *args)):
        QApplication.sendEvent(widget, event)
    QApplication.processEvents()


def click(button):
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    QApplication.processEvents()


def button(d, text):
    return next(b for b in d.findChildren(QPushButton) if b.text() == text)


def names(d):
    return [d.table.item(r, 0).text() for r in range(d.table.rowCount())]


@pytest.fixture
def pics(tmp_path):
    return make_png(tmp_path / "a.png", 800, 600), make_png(tmp_path / "b.png", 600, 800)


@pytest.fixture
def seen(monkeypatch):
    """Instead of waiting for the user, remember the window that would have been shown, and close it."""
    shown_ = []

    def exec_(self):
        shown_.append((self, names(self)))
        return 0

    monkeypatch.setattr(CombineDialog, "exec", exec_)
    return shown_


@pytest.fixture
def warned(monkeypatch):
    out = []
    monkeypatch.setattr(QMessageBox, "warning", lambda parent, title, text: out.append(text))
    return out


def test_add_button_takes_pictures_and_pdfs(qapp, pics, text_pdf, monkeypatch, tmp_path):
    a, b = pics
    asked = []
    monkeypatch.setattr(QFileDialog, "getOpenFileNames",
                        staticmethod(lambda parent, title, folder, filt: asked.append(filt) or ([b, text_pdf, a], filt)))
    d = CombineDialog(None)
    d.show()
    click(button(d, "Add files…"))
    assert names(d) == ["b.png", "text.pdf", "a.png"] and all(x in asked[0] for x in ("*.pdf", "*.png", "*.jpg", "*.tif"))
    assert [d.table.item(r, 2).text() for r in range(3)] == ["1", "10", "1"]
    click(d.go)
    assert d.result() == QDialog.DialogCode.Accepted and d.merged.page_count == 12 and d.merged_name == "b_combined.pdf"
    assert [round(p.rect.width) for p in (d.merged[0], d.merged[11])] == [595, 842]  # A4 unless told otherwise
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.png", "b.png", "text.pdf"]  # nothing written


def test_order_follows_move_buttons(qapp, pics):
    d = CombineDialog(None)
    d.show()
    d.add_files(list(pics))
    d.table.selectRow(1)
    click(button(d, "Move up"))
    assert names(d) == ["b.png", "a.png"]
    click(d.go)
    assert d.merged[0].rect.height > d.merged[0].rect.width and d.merged_name == "a.pdf"  # only pictures: plain name of the first one added


@pytest.mark.parametrize("choice, size", [("Letter", (612, 792)), ("Long (8.5 x 13 in)", (612, 936)), ("Keep picture size", (450, 600))])
def test_paper_choice(qapp, pics, choice, size):
    d = CombineDialog(None)
    d.show()
    d.add_files([pics[1]])
    assert d.paper.currentText() == "A4" and [d.paper.itemText(i) for i in range(d.paper.count())] == [
        "A4", "Letter", "Long (8.5 x 13 in)", "Keep picture size"]
    d.paper.setFocus()
    while d.paper.currentText() != choice:
        QTest.keyClick(d.paper, Qt.Key.Key_Down)
    click(d.go)
    assert (round(d.merged[0].rect.width), round(d.merged[0].rect.height)) == size


def test_damaged_picture_is_named_and_left_out(qapp, pics, warned, tmp_path):
    bad = tmp_path / "bad.jpg"
    bad.write_bytes(b"nope")
    d = CombineDialog(None)
    d.add_files([pics[0], str(bad), pics[1]])
    assert names(d) == ["a.png", "b.png"] and len(warned) == 1 and warned[0].startswith("bad.jpg:") and "damaged" in warned[0]


def test_picture_deleted_before_combining(qapp, pics, warned):
    d = CombineDialog(None)
    d.show()
    d.add_files(list(pics))
    os.remove(pics[1])
    click(d.go)
    assert d.merged is None and d.isVisible() and "b.png" in warned[0]


def test_pages_of_a_picture_can_be_chosen(qapp, pics, monkeypatch):
    from ui.pagedialogs import PagePicker
    counts = []
    monkeypatch.setattr(PagePicker, "exec", lambda self: counts.append(self.count) or 0)
    d = CombineDialog(None)
    d.show()
    d.add_files([pics[0]])
    d.table.selectRow(0)
    click(d.choose)
    assert counts == [1]


def test_drop_on_the_window_adds_in_order(qapp, pics, text_pdf):
    d = CombineDialog(None)
    d.show()
    drop(d.table.viewport(), [pics[1], text_pdf])
    drop(d, [pics[0]])
    assert names(d) == ["b.png", "text.pdf", "a.png"]


def test_drop_of_other_files_is_ignored(qapp, tmp_path):
    other = tmp_path / "x.txt"
    other.write_text("x")
    d = CombineDialog(None)
    d.show()
    drop(d.table.viewport(), [other])
    assert d.table.rowCount() == 0


def test_adding_many_files_keeps_the_list_where_it_was(qapp, tmp_path):
    paths = [make_png(tmp_path / f"p{i:02d}.png", 20, 20) for i in range(40)]
    d = CombineDialog(None)
    d.show()
    d.add_files(paths)
    QApplication.processEvents()
    bar = d.table.verticalScrollBar()
    bar.setValue(bar.maximum() // 2)
    at = bar.value()
    d.table.selectRow(at + 2)
    click(button(d, "Move down"))
    click(button(d, "Remove"))
    drop(d.table.viewport(), [paths[0]])
    assert at > 0 and bar.value() == at


@pytest.mark.parametrize("where", ["window", "page"])
def test_dropping_pictures_on_the_app_opens_combine(qapp, pics, text_pdf, seen, where):
    w = MainWindow()
    if where == "page":
        target = shown(w, text_pdf).view.viewport()
    else:
        w.show()
        target = w
    tabs = w.tabs.count()
    drop(target, [pics[0], pics[1]])
    assert [s[1] for s in seen] == [["a.png", "b.png"]] and w.tabs.count() == tabs


def test_dropping_pictures_with_a_pdf_lists_them_all(qapp, pics, text_pdf, seen):
    w = MainWindow()
    w.show()
    drop(w, [text_pdf, pics[0]])
    assert [s[1] for s in seen] == [["text.pdf", "a.png"]] and w.tabs.count() == 0


def test_dropping_only_a_pdf_still_opens_it(qapp, text_pdf, seen):
    w = MainWindow()
    w.show()
    drop(w, [text_pdf])
    assert w.tabs.count() == 1 and seen == []


def test_combining_from_a_drop_makes_a_tab(qapp, pics, monkeypatch):
    monkeypatch.setattr(CombineDialog, "exec", lambda self: (self.show(), click(self.go), self.result())[-1])
    w = MainWindow()
    w.show()
    drop(w, list(pics))
    tab = w.current_tab()
    assert tab.title == "a.pdf" and tab.pdf.page_count == 2 and tab.pdf.path is None and tab.pdf.modified


def test_open_button_accepts_pictures(qapp, pics, seen, monkeypatch):
    asked = []
    monkeypatch.setattr(QFileDialog, "getOpenFileNames",
                        staticmethod(lambda parent, title, folder, filt: asked.append(filt) or (list(pics), filt)))
    w = MainWindow()
    w.act_open.trigger()
    assert [s[1] for s in seen] == [["a.png", "b.png"]] and "*.jpg" in asked[0].split(";;")[0]


def test_pictures_opened_one_by_one_share_one_window(qapp, pics, seen):
    """As when Explorer or a second launch hands over the files."""
    w = MainWindow()
    for p in pics:
        assert w.open_file(p) is None
    QApplication.processEvents()
    assert [s[1] for s in seen] == [["a.png", "b.png"]] and w.recent_files() == []


def test_a_picture_arriving_while_the_window_is_open_joins_it(qapp, pics, monkeypatch):
    w = MainWindow()
    got = []

    def exec_(self):
        w.open_file(pics[1])
        QApplication.processEvents()
        got.append(names(self))
        return 0

    monkeypatch.setattr(CombineDialog, "exec", exec_)
    w.open_file(pics[0])
    QApplication.processEvents()
    assert got == [["a.png", "b.png"]]


def test_all_three_menu_items_open_the_same_window(qapp, seen):
    w = MainWindow()
    assert w.act_merge.text() == "&Combine files…" and w.act_merge.isEnabled()
    w.act_merge.trigger()
    w.tool_menu_actions["pictures"].trigger()
    assert [s[0].windowTitle() for s in seen] == ["Combine files", "Combine files"]
