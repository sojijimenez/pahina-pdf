import os

import pymupdf
import pytest
from helpers import labels, open_
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMessageBox
from uihelpers import shown

from pdfcore.document import PdfDoc
from ui.app import MainWindow
from ui.pagedialogs import InsertDialog, CombineDialog, ReplaceDialog, SplitDialog


def consistent(t):
    """Thumbnails, view and document agree, and no stale page numbers are left on screen."""
    n = t.pdf.page_count
    assert t.thumbs.count() == n == t.view.page_count == t.pdf.doc.page_count
    assert [t.thumbs.item(i).text() for i in range(n)] == [str(i + 1) for i in range(n)]
    assert 0 <= t.view.current_page() < n
    for i in range(n):  # the view lays each page out at the size the document has now
        r = t.pdf.doc[i].rect
        sc = t.view.page_to_scene(i, r)
        assert (sc.width(), sc.height()) == pytest.approx((r.width, r.height))


# ---- the plan's tests --------------------------------------------------------------------------------

def test_thumb_drag_reorder(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); t.thumbs.simulate_move([9], 0)
    assert labels(t.pdf.doc)[:2] == ["10", "1"] and t.pdf.modified; consistent(t)


def test_thumb_rotate_selected(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); t.thumbs.select([1, 2]); t.thumbs.action("rotate_right")
    assert [p.rotation for p in t.pdf.doc][:3] == [0, 90, 90]


def test_merge_dialog(qapp, text_pdf, bookmarks_pdf, tmp_path):
    d = CombineDialog(None); d.add_files([text_pdf, bookmarks_pdf]); d.set_pages(0, "1-3"); d.set_pages(1, "5")
    assert d.run().page_count == 4 and sorted(p.name for p in tmp_path.glob("*.pdf")) == ["bookmarks.pdf", "text.pdf"]  # nothing written


def test_merge_dialog_bad_range_blocks(qapp, text_pdf):
    d = CombineDialog(None); d.add_files([text_pdf]); d.set_pages(0, "0"); assert d.validate() is not None


def test_split_dialog_every_n(qapp, text_pdf, tmp_path):
    d = SplitDialog(None, PdfDoc.open(text_pdf)); d.mode_every.setChecked(True); d.n_spin.setValue(3)
    assert len(d.run()) == 4


# ---- Ctrl+Z after every page operation ---------------------------------------------------------------

def _rotate_sel(t): t.thumbs.select([1, 2]); t.thumbs.action("rotate_right")
def _rotate_left(t): t.thumbs.select([4]); t.thumbs.action("rotate_left")
def _rotate_180(t): t.thumbs.select([4]); t.thumbs.action("rotate_180")
def _rotate_all(t): t.page_action("rotate_all_right")
def _delete(t): t.thumbs.select([0, 9]); t.thumbs.action("delete")
def _blank_before(t): t.thumbs.select([3]); t.thumbs.action("insert_blank_before")
def _blank_after(t): t.thumbs.select([3]); t.thumbs.action("insert_blank_after")
def _drag(t): t.thumbs.simulate_move([9], 0)
def _drag_many(t): t.thumbs.simulate_move([0, 1], 5)
def _by_number(t): QInputDialog.getText = staticmethod(lambda *a, **k: ("2, 4-5", True)); t.page_action("delete_by_number", [0])


def _insert_file(t):
    InsertDialog.exec = lambda self: (self.file_edit.setText(t.src), self.pages_edit.setText("1-2"), self.where.setCurrentIndex(0), self.page_spin.setValue(3), 1)[-1]
    t.page_action("insert_file", [0])


def _replace_file(t):
    ReplaceDialog.exec = lambda self: (self.file_edit.setText(t.src), self.pages_edit.setText("5"), 1)[-1]
    t.page_action("replace_file", [4])


OPS = {
    "rotate_selected": (_rotate_sel, 10), "rotate_left": (_rotate_left, 10), "rotate_180": (_rotate_180, 10), "rotate_all": (_rotate_all, 10),
    "delete": (_delete, 8), "delete_by_number": (_by_number, 7), "blank_before": (_blank_before, 11), "blank_after": (_blank_after, 11),
    "drag": (_drag, 10), "drag_many": (_drag_many, 10), "insert_file": (_insert_file, 12), "replace_file": (_replace_file, 10),
}


@pytest.mark.parametrize("name", list(OPS))
def test_every_page_operation_is_one_undo_step(qapp, text_pdf, bookmarks_pdf, monkeypatch, name):
    op, n_after = OPS[name]; w = MainWindow(); t = shown(w, text_pdf); t.src = bookmarks_pdf
    monkeypatch.setattr(InsertDialog, "exec", InsertDialog.exec, raising=False); monkeypatch.setattr(ReplaceDialog, "exec", ReplaceDialog.exec, raising=False)
    monkeypatch.setattr(QInputDialog, "getText", QInputDialog.getText)
    before = [(p.rotation, p.get_text()) for p in open_(text_pdf)]
    assert not t.pdf.can_undo
    op(t); assert t.pdf.modified and t.pdf.page_count == n_after; consistent(t)
    t.undo()  # one Ctrl+Z puts everything back and nothing else is left to undo
    assert [(p.rotation, p.get_text()) for p in t.pdf.doc] == before and not t.pdf.can_undo and not t.pdf.modified; consistent(t)
    t.redo(); assert t.pdf.page_count == n_after; consistent(t)


def test_ctrl_z_key_after_reorder(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); w.activateWindow(); t.view.setFocus(); t.thumbs.simulate_move([9], 0); assert labels(t.pdf.doc)[0] == "10"
    QTest.keyClick(t.view, Qt.Key_Z, Qt.ControlModifier); QApplication.processEvents()
    assert labels(t.pdf.doc)[0] == "1"; consistent(t)


def test_a_real_drop_reorders_and_undoes(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); t.thumbs.select([5]); idx0 = t.thumbs.visualRect(t.thumbs.indexFromItem(t.thumbs.item(0)))
    ev = QDropEvent(QPointF(idx0.center().x(), idx0.top() + 2), Qt.MoveAction, QMimeData(), Qt.LeftButton, Qt.NoModifier)
    t.thumbs.dropEvent(ev); assert labels(t.pdf.doc)[:2] == ["6", "1"] and t.thumbs.selected() == [0]; consistent(t)
    t.undo(); assert labels(t.pdf.doc)[:2] == ["1", "2"]; consistent(t)


def test_a_real_drag_is_accepted_all_the_way_and_reorders(qapp, text_pdf):
    """A real drag sends enter, move, then drop; the old test sent only the drop, so the no-entry cursor went unseen."""
    t = shown(MainWindow(), text_pdf); th = t.thumbs; th.select([2]); mime = th.mimeData(th.selectedItems())
    r = th.visualRect(th.indexFromItem(th.item(0))); pos = QPoint(r.center().x(), r.top() + 2)
    enter = QDragEnterEvent(pos, Qt.MoveAction, mime, Qt.LeftButton, Qt.NoModifier)
    th.dragEnterEvent(enter); assert enter.isAccepted() and enter.dropAction() == Qt.MoveAction
    move = QDragMoveEvent(pos, Qt.MoveAction, mime, Qt.LeftButton, Qt.NoModifier)
    th.dragMoveEvent(move); assert move.isAccepted() and move.dropAction() == Qt.MoveAction
    assert th.drop_line_y() is not None  # the line shows where the page will land
    th.dropEvent(QDropEvent(QPointF(pos), Qt.MoveAction, mime, Qt.LeftButton, Qt.NoModifier))
    assert labels(t.pdf.doc)[:2] == ["3", "1"] and th.drop_line_y() is None; consistent(t)
    t.undo(); assert labels(t.pdf.doc)[:3] == ["1", "2", "3"]


def test_a_drag_from_another_widget_is_refused(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); mime = QMimeData(); mime.setText("not a page")
    ev = QDragEnterEvent(QPoint(5, 5), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
    t.thumbs.dragEnterEvent(ev); assert not ev.isAccepted()


def test_drop_below_the_middle_of_a_thumbnail_goes_after_it(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); t.thumbs.select([9]); r = t.thumbs.visualRect(t.thumbs.indexFromItem(t.thumbs.item(1)))
    t.thumbs.dropEvent(QDropEvent(QPointF(r.center().x(), r.bottom() - 2), Qt.MoveAction, QMimeData(), Qt.LeftButton, Qt.NoModifier))
    assert labels(t.pdf.doc)[:4] == ["1", "2", "10", "3"]


def test_move_to_the_end_and_no_op_move(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); t.thumbs.simulate_move([0, 1], 10); assert labels(t.pdf.doc)[-2:] == ["1", "2"] and labels(t.pdf.doc)[0] == "3"
    t.undo(); t.thumbs.simulate_move([3], 3); t.thumbs.simulate_move([3], 4); assert not t.pdf.can_undo  # dropped where it already is


def test_moved_pages_stay_selected_and_in_view(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); t.thumbs.simulate_move([8, 9], 1)
    assert t.thumbs.selected() == [1, 2] and labels(t.pdf.doc)[:4] == ["1", "9", "10", "2"] and t.view.current_page() == 1


# ---- rotate: selected vs all, delete, extract, insert -----------------------------------------------

def test_rotate_selected_vs_all_left_and_180(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); t.thumbs.select([0, 1]); t.thumbs.action("rotate_left"); assert [p.rotation for p in t.pdf.doc][:3] == [270, 270, 0]
    t.thumbs.action("rotate_180"); assert [p.rotation for p in t.pdf.doc][:3] == [90, 90, 0]
    t.page_action("rotate_all_right"); assert [p.rotation for p in t.pdf.doc][:3] == [180, 180, 90] and {p.rotation for p in t.pdf.doc} == {180, 90}
    assert t.thumbs.selected() == list(range(10))  # rotating all leaves every page selected


def test_rotated_pages_change_the_view_layout(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); before = t.view.page_to_scene(0, t.pdf.doc[0].rect); t.thumbs.select([0]); t.thumbs.action("rotate_right")
    after = t.view.page_to_scene(0, t.pdf.doc[0].rect)
    assert (after.width(), after.height()) == pytest.approx((before.height(), before.width())); consistent(t)
    assert t.thumbs.selected() == [0]


def test_delete_removes_selected_and_renumbers(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); t.thumbs.select([0, 9]); t.thumbs.action("delete")
    assert t.pdf.page_count == 8 and labels(t.pdf.doc)[0] == "2"; consistent(t)


def test_delete_all_is_refused_with_a_message(qapp, text_pdf, monkeypatch):
    t = shown(MainWindow(), text_pdf); msgs = []; monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: msgs.append(a[2]))
    t.thumbs.select(list(range(10))); t.thumbs.action("delete")
    assert "at least one page" in msgs[0] and t.pdf.page_count == 10 and not t.pdf.can_undo and not t.pdf.modified; consistent(t)


def test_delete_by_number_and_bad_input(qapp, text_pdf, monkeypatch):
    t = shown(MainWindow(), text_pdf); msgs = []; monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: msgs.append(a[2]))
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("2, 4-5", True)); t.page_action("delete_by_number", [0])
    assert labels(t.pdf.doc) == ["1", "3", "6", "7", "8", "9", "10"]; consistent(t)
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("0", True)); t.page_action("delete_by_number", [0])
    assert "Page 0 does not exist" in msgs[0] or "page" in msgs[0].lower(); assert t.pdf.page_count == 7
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("", False)); t.page_action("delete_by_number", [0]); assert t.pdf.page_count == 7


def test_current_page_is_used_when_nothing_is_selected(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); t.view.goto(4); t.thumbs.clearSelection(); t.thumbs.action("rotate_right")
    assert [p.rotation for p in t.pdf.doc][4] == 90 and sum(p.rotation for p in t.pdf.doc) == 90


def test_extract_makes_a_new_file_and_leaves_the_document(qapp, text_pdf, tmp_path, monkeypatch):
    w = MainWindow(); t = shown(w, text_pdf)
    t.thumbs.select([3, 4, 5]); t.thumbs.action("extract"); new = w.current_tab()
    assert new is not t and new.title == "text_part01.pdf" and new.pdf.path is None and new.pdf.modified and labels(new.pdf.doc) == ["4", "5", "6"]
    assert not t.pdf.modified and t.pdf.page_count == 10 and sorted(q.name for q in tmp_path.glob("*.pdf")) == ["text.pdf"]  # no file written




def test_insert_blank_matches_the_page_it_sits_beside(qapp, rotated_pdf):
    t = shown(MainWindow(), rotated_pdf); t.thumbs.select([1]); t.thumbs.action("insert_blank_after")
    new = t.pdf.doc[2]; assert new.get_text() == "" and new.rect == t.pdf.doc[1].rect and t.thumbs.selected() == [2]; consistent(t)
    t.thumbs.select([0]); t.thumbs.action("insert_blank_before"); assert t.pdf.doc[0].get_text() == "" and t.pdf.page_count == 5


def test_insert_file_lands_where_chosen_and_selects_the_new_pages(qapp, text_pdf, bookmarks_pdf):
    t = shown(MainWindow(), text_pdf); t.insert_from(bookmarks_pdf, [4, 5], 2)
    assert labels(t.pdf.doc)[:5] == ["1", "2", "5", "6", "3"] and t.thumbs.selected() == [2, 3]; consistent(t)


def test_replace_file_swaps_and_keeps_selection(qapp, text_pdf, bookmarks_pdf):
    t = shown(MainWindow(), text_pdf); t.replace_from([1, 7], bookmarks_pdf, [0, 5]); lab = labels(t.pdf.doc)
    assert lab[1] == "1" and lab[7] == "6" and lab[0] == "1" and lab[2] == "3" and t.pdf.page_count == 10 and t.thumbs.selected() == [1, 7]; consistent(t)


# ---- the thumbnail menu and the Pages menu ---------------------------------------------------------

def test_thumbnail_context_menu_lists_every_action(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); menu = t.thumbs.context_menu()
    assert [a.text() for a in menu.actions() if a.text()] == [
        "Rotate left", "Rotate right", "Rotate 180°", "Delete", "Extract to a new file…", "Insert pages from a file…",
        "Insert a blank page before", "Insert a blank page after", "Replace with pages from a file…"]
    t.thumbs.select([2]); next(a for a in menu.actions() if a.text() == "Rotate right").trigger(); assert t.pdf.doc[2].rotation == 90


def test_pages_menu_acts_on_the_selection_and_is_off_without_a_tab(qapp, text_pdf):
    w = MainWindow(); assert w.act_merge.isEnabled()  # merging needs no open file
    assert not w.page_actions["delete"].isEnabled() and not w.act_split.isEnabled()
    t = shown(w, text_pdf); assert w.page_actions["delete"].isEnabled() and w.act_split.isEnabled()
    t.thumbs.select([1, 2]); w.page_actions["rotate_right"].trigger(); assert [p.rotation for p in t.pdf.doc][:3] == [0, 90, 90]
    w.page_actions["rotate_all_left"].trigger(); assert [p.rotation for p in t.pdf.doc][:3] == [270, 0, 0]
    t.thumbs.select([1, 2]); w.page_actions["delete"].trigger(); assert t.pdf.page_count == 8


def test_menu_texts(qapp):
    w = MainWindow(); texts = [a.text() for a in w.menu_pages.actions() if a.text()]
    assert "&Combine files…" in texts and "&Split this file…" in texts and "R&otate pages" in texts


# ---- the dialogs ----------------------------------------------------------------------------------

def test_merge_order_remove_and_default_name(qapp, text_pdf, bookmarks_pdf, tmp_path):
    d = CombineDialog(None); d.add_files([text_pdf, bookmarks_pdf])
    assert d.merged_name == "text_combined.pdf" and d.merged_folder == os.path.dirname(text_pdf) and d.table.item(1, 2).text() == "6"
    d.table.selectRow(1); d.move_selected(-1); assert d.table.item(0, 0).text() == "bookmarks.pdf" and d.table.item(1, 0).text() == "text.pdf"
    d.set_pages(0, "1"); m = d.run()
    assert m.page_count == 11 and labels(m)[0] == "1"
    d.table.selectRow(0); d.remove_selected(); assert d.table.rowCount() == 1


def test_merge_bad_range_names_the_row(qapp, text_pdf, bookmarks_pdf):
    d = CombineDialog(None); d.add_files([text_pdf, bookmarks_pdf]); d.set_pages(1, "9"); msg = d.validate()
    assert msg.startswith("Row 2 (bookmarks.pdf):") and "Page 9 does not exist" in msg
    with pytest.raises(ValueError):
        d.run()


def test_merge_needs_files(qapp, text_pdf):
    d = CombineDialog(None); assert "Add at least one file" in d.validate()
    d.add_files([text_pdf]); assert d.validate() is None


def test_merge_rejects_unusable_files(qapp, tmp_path, encrypted_pdf, monkeypatch):
    msgs = []; monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: msgs.append(a[2])); bad = tmp_path / "bad.pdf"; bad.write_bytes(b"x")
    d = CombineDialog(None); d.add_files([encrypted_pdf, str(bad)])
    assert d.table.rowCount() == 0 and "password protected" in msgs[0] and "not a PDF" in msgs[1]


def test_merge_button_reports_a_bad_row_in_the_dialog(qapp, text_pdf):
    d = CombineDialog(None); d.add_files([text_pdf]); d.set_pages(0, "1,,3"); d.go.click()
    assert "Row 1" in d.message.text() and d.merged is None


def test_merge_button_makes_the_document_and_writes_nothing(qapp, text_pdf, bookmarks_pdf, tmp_path):
    d = CombineDialog(None); d.add_files([text_pdf, bookmarks_pdf]); d.go.click()
    assert d.result() == 1 and d.merged.page_count == 16 and sorted(q.name for q in tmp_path.glob("*.pdf")) == ["bookmarks.pdf", "text.pdf"]


def test_merge_keeps_protected_page_order_of_ranges(qapp, text_pdf, tmp_path):
    d = CombineDialog(None); d.add_files([text_pdf, text_pdf]); d.set_pages(0, "3, 1"); d.set_pages(1, "9-")
    assert labels(d.run()) == ["3", "1", "9", "10"]


def test_split_chosen_pages_and_naming(qapp, text_pdf):
    d = SplitDialog(None, PdfDoc.open(text_pdf)); d.pages_edit.setText("4-6"); parts = d.run()
    assert [n for n, _ in parts] == ["text_part01.pdf"] and labels(parts[0][1]) == ["4", "5", "6"] and d.parts == parts


def test_split_every_n_names_and_pages(qapp, text_pdf):
    d = SplitDialog(None, PdfDoc.open(text_pdf)); d.mode_every.setChecked(True); d.n_spin.setValue(4); parts = d.run()
    assert [n for n, _ in parts] == ["text_part01.pdf", "text_part02.pdf", "text_part03.pdf"] and [x.page_count for _, x in parts] == [4, 4, 2]


def test_split_by_bookmarks_only_when_there_are_some(qapp, text_pdf, bookmarks_pdf):
    assert not SplitDialog(None, PdfDoc.open(text_pdf)).mode_bookmarks.isEnabled()
    d = SplitDialog(None, PdfDoc.open(bookmarks_pdf)); assert d.mode_bookmarks.isEnabled()
    d.mode_bookmarks.setChecked(True); parts = d.run()
    assert [n for n, _ in parts] == ["bookmarks_part01 Part A.pdf", "bookmarks_part02 Part B.pdf", "bookmarks_part03 Part C.pdf"]
    assert [x.page_count for _, x in parts] == [2, 2, 2]


def test_split_uses_the_document_as_it_is_now(qapp, text_pdf):
    pdf = PdfDoc.open(text_pdf); pdf.checkpoint(); pdf.doc.delete_page(0)
    d = SplitDialog(None, pdf); d.pages_edit.setText("1-2"); assert labels(d.run()[0][1]) == ["2", "3"]


def test_split_bad_input_is_a_plain_message(qapp, text_pdf, monkeypatch):
    d = SplitDialog(None, PdfDoc.open(text_pdf))
    for text, part in (("", "Type the pages"), ("0", "page"), ("9-3", "backwards"), ("1-999", "does not exist")):
        d.pages_edit.setText(text)
        with pytest.raises(ValueError) as e:
            d.run()
        assert part.lower() in str(e.value).lower(), text
    msgs = []; monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: msgs.append(a[2])); d.go.click(); assert "does not exist" in msgs[0]


def test_insert_dialog_before_after_and_validation(qapp, text_pdf, bookmarks_pdf):
    d = InsertDialog(None, 10, 3); d.file_edit.setText(bookmarks_pdf); d.pages_edit.setText("2-3")
    assert d.where.currentText() == "After page" and d.page_spin.value() == 4 and d.values() == (bookmarks_pdf, [1, 2], 4)
    d.where.setCurrentIndex(0); assert d.values() == (bookmarks_pdf, [1, 2], 3)
    d.pages_edit.setText("9"); assert "Page 9 does not exist" in d.check()
    d.file_edit.setText(""); assert "Choose the PDF" in d.check()
    d.ok.click(); assert "Choose the PDF" in d.message.text() and d.result() == 0


def test_insert_dialog_refuses_a_protected_file(qapp, encrypted_pdf):
    d = InsertDialog(None, 10, 0); d.file_edit.setText(encrypted_pdf); assert "password protected" in d.check()


def test_replace_dialog_counts_must_match(qapp, bookmarks_pdf):
    d = ReplaceDialog(None, [1, 2]); d.file_edit.setText(bookmarks_pdf); d.pages_edit.setText("1")
    assert "2 page(s) to replace but 1 page(s)" in d.check()
    d.pages_edit.setText("5-6"); assert d.source() == (bookmarks_pdf, [4, 5]) and d.check() is None


def test_pages_menu_insert_and_replace_through_the_dialogs(qapp, text_pdf, bookmarks_pdf, monkeypatch):
    w = MainWindow(); t = shown(w, text_pdf); t.thumbs.select([4])
    monkeypatch.setattr(InsertDialog, "exec", lambda self: (self.file_edit.setText(bookmarks_pdf), self.pages_edit.setText("1-2"), self.where.setCurrentIndex(0), 1)[-1])
    w.page_actions["insert_file"].trigger(); assert t.pdf.page_count == 12 and t.thumbs.selected() == [4, 5]; consistent(t)
    t.thumbs.select([0]); monkeypatch.setattr(ReplaceDialog, "exec", lambda self: (self.file_edit.setText(bookmarks_pdf), self.pages_edit.setText("6"), 1)[-1])
    w.page_actions["replace_file"].trigger(); assert labels(t.pdf.doc)[0] == "6" and t.pdf.page_count == 12; consistent(t)


def test_merge_and_split_open_from_the_menu(qapp, text_pdf, bookmarks_pdf, monkeypatch):
    w = MainWindow(); t = shown(w, text_pdf)
    monkeypatch.setattr(CombineDialog, "exec", lambda self: (self.add_files([text_pdf, bookmarks_pdf]), self.go.click(), 1)[-1])
    w.act_merge.trigger(); assert w.tabs.count() == 2 and w.current_tab().pdf.page_count == 16 and w.current_tab().title == "text_combined.pdf"
    assert w.current_tab().pdf.path is None and w.current_tab().pdf.modified
    w.tabs.setCurrentIndex(0); monkeypatch.setattr(SplitDialog, "exec", lambda self: (self.mode_every.setChecked(True), self.n_spin.setValue(5), self.go.click(), 1)[-1])
    w.act_split.trigger(); assert w.tabs.count() == 4 and [w.tabs.widget(i).title for i in (2, 3)] == ["text_part01.pdf", "text_part02.pdf"]
