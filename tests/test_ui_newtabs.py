"""Task 31: what a tool makes opens as a new unsaved tab; merge from open files with a page picker."""
import os

import pymupdf
import pytest
from helpers import labels, open_
from PySide6.QtCore import QMimeData, QPointF, Qt
from PySide6.QtGui import QDropEvent
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
from uihelpers import shown

from pdfcore.document import PdfDoc
from pdfcore.marks import add_box
from ui.app import MainWindow
from ui.pagedialogs import InsertDialog, CombineDialog, PagePicker, ReplaceDialog, SplitDialog


def new_tab(w, name="made.pdf", pages=3, folder=None):
    doc = pymupdf.open()
    for i in range(pages):
        doc.new_page().insert_text((72, 100), f"Page {i + 1}")
    return w.open_new(doc, name, folder)


# ---- an unsaved tab with no file ----------------------------------------------------------------------

def test_a_new_tab_is_unsaved_has_no_path_and_a_star(qapp):
    w = MainWindow(); t = new_tab(w, "made.pdf")
    assert t.pdf.path is None and t.pdf.modified and t.title == "made.pdf" and w.tabs.tabText(0) == "made.pdf *"
    assert w.windowTitle().startswith("made.pdf * ")


def test_save_on_a_new_tab_goes_to_save_as_suggesting_the_name_next_to_the_source(qapp, tmp_path, monkeypatch):
    w = MainWindow(); t = new_tab(w, "made.pdf", folder=str(tmp_path)); (tmp_path / "made.pdf").write_bytes(b"taken"); seen = []
    out = tmp_path / "chosen.pdf"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: seen.append(a[2]) or (str(out), ""))
    assert w.save(t) is True
    assert seen == [str(tmp_path / "made (2).pdf")]  # never suggests a name that is taken
    assert t.pdf.path == str(out) and not t.pdf.modified and open_(out).page_count == 3 and w.tabs.tabText(0) == "chosen.pdf"
    assert w.save(t) is True and len(seen) == 1  # now it has a path: Save writes straight to it


def test_ctrl_s_on_a_new_tab_asks_where(qapp, tmp_path, monkeypatch):
    from PySide6.QtTest import QTest
    w = MainWindow(); t = new_tab(w); w.show(); w.activateWindow(); seen = []
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: seen.append(1) or ("", ""))
    w.act_save.trigger(); assert seen == [1] and t.pdf.path is None  # cancelled: still unsaved


def test_closing_a_new_tab_asks_and_cancel_keeps_it(qapp, monkeypatch):
    w = MainWindow(); new_tab(w, "made.pdf"); asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[2]) or QMessageBox.Cancel)
    assert w.close_tab(0) is False and w.tabs.count() == 1 and "made.pdf" in asked[0]
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Discard)
    assert w.close_tab(0) is True and w.tabs.count() == 0


def test_closing_the_app_asks_about_a_new_tab(qapp, monkeypatch):
    w = MainWindow(); new_tab(w); monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Cancel)
    w.close(); assert w.tabs.count() == 1


# ---- the tools end in a tab, with no file written -----------------------------------------------------

def test_extract_split_and_pictures_make_tabs_and_no_files(qapp, text_pdf, tmp_path):
    w = MainWindow(); t = shown(w, text_pdf); before = sorted(p.name for p in tmp_path.glob("*.pdf"))
    t.extract([1, 2]); assert w.current_tab().title == "text_part01.pdf" and labels(w.current_tab().pdf.doc) == ["2", "3"]
    assert w.current_tab().pdf.folder == str(tmp_path)
    assert sorted(p.name for p in tmp_path.glob("*.pdf")) == before


def test_a_tab_made_from_a_new_tab_uses_its_name(qapp):
    w = MainWindow(); t = new_tab(w, "report.pdf"); t.extract([0]); assert w.current_tab().title == "report_part01.pdf"


# ---- merge from open tabs, a file, reorder, choose pages --------------------------------------------

def test_merge_from_two_open_tabs_one_with_an_unsaved_mark_and_a_file(qapp, text_pdf, bookmarks_pdf):
    w = MainWindow(); a = shown(w, text_pdf); b = shown(w, bookmarks_pdf)
    a.pdf.checkpoint(); add_box(a.pdf.doc[0], (60, 300, 300, 340), "UNSAVED MARK", 14, (0, 0, 0), 1, "Arial", None, 0)
    d = CombineDialog(w, w.other_tabs(None)); assert d.add_open.isEnabled() and [x.text() for x in d.open_menu.actions()] == ["text.pdf", "bookmarks.pdf"]
    d.open_menu.actions()[0].trigger(); d.open_menu.actions()[1].trigger(); d.add_files([text_pdf]); assert d.table.rowCount() == 3
    d.set_pages(1, "1-2"); d.set_pages(2, "10"); merged = d.run()
    assert merged.page_count == 10 + 2 + 1 and "UNSAVED MARK" in " ".join(x.info["content"] for x in merged[0].annots())
    assert d.merged_name == "text_combined.pdf"
    w.open_new(merged, d.merged_name, d.merged_folder); assert w.current_tab().title == "text_combined.pdf" and w.current_tab().pdf.path is None


def test_merge_with_no_other_open_tab_greys_the_button(qapp):
    assert not CombineDialog(None).add_open.isEnabled()


def test_merge_an_open_protected_tab_keeps_working(qapp, encrypted_pdf):
    w = MainWindow(); t = w.open_file(encrypted_pdf) if False else None
    from ui.app import DocTab
    tab = DocTab(PdfDoc.open(encrypted_pdf, "secret")); w.tabs.addTab(tab, "p")
    d = CombineDialog(w, [tab]); d.add_tab(tab); assert d.run().page_count == 3


def test_reorder_by_buttons_and_by_drag(qapp, text_pdf, bookmarks_pdf):
    d = CombineDialog(None); d.add_files([text_pdf, bookmarks_pdf, text_pdf]); names = lambda: [d.table.item(i, 0).text() for i in range(3)]
    d.set_pages(2, "5"); d.table.selectRow(2); d.move_selected(-1)
    assert names() == ["text.pdf", "text.pdf", "bookmarks.pdf"] and d.table.item(1, 1).text() == "5" and d.table.item(2, 1).text() == ""  # pages travel with the row
    d.table.selectRow(2); d.move_selected(-5); assert names()[2] == "bookmarks.pdf"  # off the top: nothing
    d.table.selectRow(2)  # a real drop of the third row onto the first
    mime = d.table.mimeData(d.table.selectedItems()); y = d.table.rowViewportPosition(0) + 3
    d.table.dropEvent(QDropEvent(QPointF(20, y), Qt.MoveAction, mime, Qt.LeftButton, Qt.NoModifier))
    assert names() == ["bookmarks.pdf", "text.pdf", "text.pdf"] and d.table.item(2, 1).text() == "5"
    assert d.merged_name == "text_combined.pdf"  # named after the first file added, not after the order now
    assert d.run().page_count == 6 + 10 + 1 and labels(d.merged)[-1] == "5"


def test_a_drop_of_something_else_is_ignored(qapp, text_pdf):
    d = CombineDialog(None); d.add_files([text_pdf, text_pdf]); d.table.selectRow(1); mime = QMimeData(); mime.setText("not a row")
    d.table.dropEvent(QDropEvent(QPointF(20, 3), Qt.MoveAction, mime, Qt.LeftButton, Qt.NoModifier)); assert d.table.rowCount() == 2


def test_choose_pages_ticks_fill_the_pages_box_and_the_merge_uses_them(qapp, text_pdf, monkeypatch):
    d = CombineDialog(None); d.add_files([text_pdf]); d.table.selectRow(0); shownpicker, starts = [], []

    def pick(self):
        shownpicker.append(self); assert self.count == 10 and (len(shownpicker) > 1 or self.ticked() == list(range(10)))  # all ticked at first
        starts.append(self.ticked())
        self.tick_all(False); assert self.ticked() == []
        for i in (0, 1, 2, 4, 9):
            self.grid.item(i).setCheckState(Qt.Checked)
        self.ok.click(); return self.result()
    monkeypatch.setattr(PagePicker, "exec", pick)
    assert d.choose_pages() is True and d.table.item(0, 1).text() == "1-3, 5, 10"
    assert labels(d.run()) == ["1", "2", "3", "5", "10"]
    d.choose_pages(); assert starts[1] == [0, 1, 2, 4, 9]  # it starts from what the box says


def test_the_picker_blank_when_all_ticked_and_needs_one_page(qapp, text_pdf):
    with pymupdf.open(text_pdf) as doc:
        p = PagePicker(None, doc, "text.pdf")
    assert p.pages_text() == ""
    p.tick_all(False); p.ok.click(); assert "Tick at least one page" in p.message.text() and p.result() == 0
    p.tick_all(True); p.grid.item(3).setCheckState(Qt.Unchecked); assert p.pages_text() == "1-3, 5-10"


def test_choose_pages_without_a_row_says_so(qapp, text_pdf):
    d = CombineDialog(None); d.add_files([text_pdf]); assert d.choose_pages() is False and "Click a file" in d.message.text()


# ---- split -------------------------------------------------------------------------------------------

def test_split_into_three_gives_three_parts_without_asking(qapp, text_pdf, monkeypatch):
    d = SplitDialog(None, PdfDoc.open(text_pdf)); d.mode_every.setChecked(True); d.n_spin.setValue(4)
    monkeypatch.setattr(SplitDialog, "ask_many", lambda self, n: pytest.fail("must not ask for 3 parts"))
    assert len(d.run()) == 3


def make_long(tmp_path, n=12):
    doc = pymupdf.open()
    for i in range(n):
        doc.new_page().insert_text((72, 100), f"Page {i + 1}")
    path = tmp_path / "long.pdf"; doc.save(path); return str(path)


def test_split_into_twelve_asks_first_and_can_open_tabs(qapp, tmp_path, monkeypatch):
    d = SplitDialog(None, PdfDoc.open(make_long(tmp_path))); d.mode_every.setChecked(True); d.n_spin.setValue(1); asked = []
    monkeypatch.setattr(SplitDialog, "ask_many", lambda self, n: asked.append(n) or "tabs")
    assert len(d.run()) == 12 and asked == [12]


def test_split_into_twelve_can_save_to_a_folder_instead(qapp, tmp_path, monkeypatch):
    d = SplitDialog(None, PdfDoc.open(make_long(tmp_path))); d.mode_every.setChecked(True); d.n_spin.setValue(1)
    out = tmp_path / "out"; out.mkdir()
    monkeypatch.setattr(SplitDialog, "ask_many", lambda self, n: "folder"); monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(out))
    assert d.run() == [] and d.parts == [] and len(list(out.glob("*.pdf"))) == 12 and d.result_label.text() == f"Made 12 files in {out}"
    assert open_(sorted(out.glob("*.pdf"))[0]).page_count == 1


def test_split_into_twelve_cancelled_makes_nothing(qapp, tmp_path, monkeypatch):
    d = SplitDialog(None, PdfDoc.open(make_long(tmp_path))); d.mode_every.setChecked(True); d.n_spin.setValue(1)
    monkeypatch.setattr(SplitDialog, "ask_many", lambda self, n: None)
    assert d.run() == [] and d.parts == [] and sorted(p.name for p in tmp_path.glob("*.pdf")) == ["long.pdf"]


def test_split_a_new_tab_names_the_parts_after_it(qapp, monkeypatch):
    w = MainWindow(); t = new_tab(w, "report.pdf", pages=4); d = SplitDialog(w, t.pdf); d.mode_every.setChecked(True); d.n_spin.setValue(2)
    assert [n for n, _ in d.run()] == ["report_part01.pdf", "report_part02.pdf"]


# ---- insert and replace from an open tab ----------------------------------------------------------------

def test_insert_pages_from_an_open_tab(qapp, text_pdf, bookmarks_pdf, monkeypatch):
    w = MainWindow(); t = shown(w, text_pdf); other = shown(w, bookmarks_pdf); w.tabs.setCurrentIndex(0)
    other.pdf.checkpoint(); add_box(other.pdf.doc[0], (60, 300, 300, 340), "FROM OPEN TAB", 14, (0, 0, 0), 1, "Arial", None, 0)
    d = InsertDialog(w, 10, 0, w.other_tabs(t)); assert d.open_box.count() == 2 and d.open_box.itemText(1) == "bookmarks.pdf"
    d.open_box.setCurrentIndex(1); assert not d.file_edit.isEnabled(); d.pages_edit.setText("1-2"); d.where.setCurrentIndex(0)
    path, pages, at = d.values(); assert isinstance(path, pymupdf.Document) and pages == [0, 1] and at == 0
    monkeypatch.setattr(InsertDialog, "exec", lambda self: (self.open_box.setCurrentIndex(1), self.pages_edit.setText("1-2"), self.where.setCurrentIndex(0), 1)[-1])
    t.thumbs.select([0]); w.page_actions["insert_file"].trigger()
    assert t.pdf.page_count == 12 and "FROM OPEN TAB" in " ".join(x.info["content"] for x in t.pdf.doc[0].annots())
    assert other.pdf.page_count == 6  # the other tab is as it was


def test_replace_pages_from_an_open_tab_and_the_counts_must_match(qapp, text_pdf, bookmarks_pdf, monkeypatch):
    w = MainWindow(); t = shown(w, text_pdf); other = shown(w, bookmarks_pdf); w.tabs.setCurrentIndex(0)
    d = ReplaceDialog(w, [1, 2], w.other_tabs(t)); d.open_box.setCurrentIndex(1); d.pages_edit.setText("5")
    assert "2 page(s) to replace but 1 page(s)" in d.check()
    monkeypatch.setattr(ReplaceDialog, "exec", lambda self: (self.open_box.setCurrentIndex(1), self.pages_edit.setText("5-6"), 1)[-1])
    t.thumbs.select([1, 2]); w.page_actions["replace_file"].trigger()
    assert labels(t.pdf.doc)[:4] == ["1", "5", "6", "4"] and t.pdf.page_count == 10


def test_no_open_tab_choice_when_there_is_only_this_one(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); d = InsertDialog(w, 10, 0, w.other_tabs(t)); assert d.open_box.count() == 1


def test_the_open_files_list_stays_open_while_picking(qapp, text_pdf, bookmarks_pdf):
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtTest import QTest
    w = MainWindow(); shown(w, text_pdf); shown(w, bookmarks_pdf)
    d = CombineDialog(w, w.other_tabs(None)); m = d.open_menu; m.popup(d.mapToGlobal(d.rect().center())); assert m.isVisible()
    for act in m.actions():
        pos = m.actionGeometry(act).center()
        QTest.mouseClick(m, Qt.MouseButton.LeftButton, pos=pos)
        assert m.isVisible()
    assert d.table.rowCount() == 2
    m.close()
