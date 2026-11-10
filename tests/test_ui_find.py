import os
import shutil

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from uihelpers import click, drag_over_word, drag_over_words, key, shown, wait_until

from pdfcore.marks import to_displayed
from ui.app import MainWindow
from ui.findbar import FolderSearchDialog


def test_find_next_prev(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); f = w.find_bar; f.search("alpha")
    assert f.label.text() == "1 of 10"; f.next(); f.next(); assert t.view.current_page() == 2; f.prev(); assert t.view.current_page() == 1


def test_find_wraps_and_counts(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); f = w.find_bar; f.search("alpha")
    f.prev(); assert f.label.text() == "10 of 10" and t.view.current_page() == 9
    f.next(); assert f.label.text() == "1 of 10" and t.view.current_page() == 0


def test_find_highlights_all_and_marks_current(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); w.find_bar.search("beta")
    assert len(t.view._hl_items) == 10
    a, b = t.view._hl_items[0].brush().color(), t.view._hl_items[1].brush().color()
    assert a != b  # the current match is drawn differently


def test_find_no_results_and_blank(qapp, text_pdf):
    w = MainWindow(); shown(w, text_pdf); f = w.find_bar
    f.search("zzzz"); assert f.label.text() == "No results"; f.next(); f.prev()
    f.search("  "); assert f.label.text() == ""


def test_find_match_case_box(qapp, text_pdf):
    w = MainWindow(); shown(w, text_pdf); f = w.find_bar; f.search("ALPHA"); assert f.label.text() == "1 of 10"
    f.case.setChecked(True); assert f.label.text() == "No results"


def test_find_on_rotated_page_highlights_where_the_word_is(qapp, rotated_pdf):
    w = MainWindow(); t = shown(w, rotated_pdf); w.find_bar.search("beta"); t.view.rotate_view(90)
    page = t.pdf.doc[1]; want = t.view.page_to_scene(1, to_displayed(page, page.search_for("beta")[0]))
    assert any(item.rect() == want for item in t.view._hl_items)


def test_find_bar_keys_and_close(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); f = w.find_bar; f.open_bar(); assert f.isVisible()
    f.edit.setText("alpha"); QTest.keyClick(f.edit, Qt.Key_Return); QApplication.processEvents()
    assert f.label.text() == "1 of 10"
    QTest.keyClick(f.edit, Qt.Key_Return); assert f.label.text() == "2 of 10"
    QTest.keyClick(f.edit, Qt.Key_Return, Qt.ShiftModifier); assert f.label.text() == "1 of 10"
    QTest.keyClick(f, Qt.Key_Escape); assert not f.isVisible() and not t.view._hl_items


def test_find_cleared_when_document_changes(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); w.find_bar.search("alpha")
    t.pdf.checkpoint(); t.pdf.doc.delete_page(0); t.refresh()
    assert w.find_bar.label.text() == "" and not t.view._hl_items


def test_find_cleared_on_tab_switch(qapp, text_pdf, rotated_pdf):
    w = MainWindow(); a = shown(w, text_pdf); w.find_bar.search("alpha"); w.open_file(rotated_pdf)
    assert w.find_bar.label.text() == "" and not a.view._hl_items


def test_select_and_copy(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); drag_over_words(t, 0, "alpha", "gamma"); t.copy_selection()
    assert QApplication.clipboard().text() == "alpha beta gamma"


def test_select_part_and_backwards(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); drag_over_word(t, 0, "beta"); t.copy_selection(); assert QApplication.clipboard().text() == "beta"
    drag_over_words(t, 0, "gamma", "alpha"); t.copy_selection(); assert QApplication.clipboard().text() == "alpha beta gamma"  # dragged right to left


def test_select_keeps_line_breaks(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); drag_over_words(t, 0, "Page", "gamma"); t.copy_selection()
    assert QApplication.clipboard().text() == "Page 1\nalpha beta gamma"


def test_selection_is_drawn_and_rects_reported(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); drag_over_word(t, 2, "beta")
    r = t.selection_rects(); assert list(r) == [2] and len(r[2]) == 1 and len(t.view._sel_items) == 1
    assert t.view._sel_items[0].rect() == t.view.page_to_scene(2, r[2][0])


def test_select_on_rotated_pages_and_rotated_view(qapp, rotated_pdf):
    t = shown(MainWindow(), rotated_pdf)
    for view_rot in (0, 90, 180, 270):
        t.view.rotate_view(90 if view_rot else 0)
        for page in (0, 1, 2):
            drag_over_words(t, page, "alpha", "gamma"); t.copy_selection()
            assert QApplication.clipboard().text() == "alpha beta gamma", (view_rot, page)


def test_select_escape_and_refresh_clear(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); drag_over_word(t, 0, "beta"); assert t.selection_rects()
    key(t, Qt.Key_Escape); assert t.selection_rects() == {} and not t.view._sel_items
    drag_over_word(t, 0, "beta"); t.refresh(); assert t.selection_rects() == {}


def test_select_works_on_ocr_text(qapp, scanned_pdf):
    from pdfcore.ocr import ocr_document
    t = shown(MainWindow(), scanned_pdf); t.pdf.checkpoint(); ocr_document(t.pdf.doc, [0]); t.refresh([0])
    drag_over_words(t, 0, "Invoice", "Total"); t.copy_selection()
    assert QApplication.clipboard().text() == "Invoice 2026 Total"


def test_copy_menu_action_copies(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); drag_over_word(t, 0, "gamma"); QApplication.clipboard().setText("x")
    w.act_copy.trigger(); assert QApplication.clipboard().text() == "gamma"


def test_ctrl_c_key_copies_with_line_breaks(qapp, rotated_pdf):
    w = MainWindow(); t = shown(w, rotated_pdf); w.activateWindow(); t.view.setFocus()
    drag_over_words(t, 1, "Page", "gamma"); QApplication.clipboard().setText("x")
    QTest.keyClick(t.view, Qt.Key_C, Qt.ControlModifier); QApplication.processEvents()
    assert QApplication.clipboard().text() == "Page 2\nalpha beta gamma"  # two lines on a /Rotate 90 page


def test_ctrl_f_opens_find_bar(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); w.activateWindow(); t.view.setFocus()
    QTest.keyClick(t.view, Qt.Key_F, Qt.ControlModifier); QApplication.processEvents()
    assert w.find_bar.isVisible()


def test_folder_search_dialog(qapp, tmp_path, text_pdf):
    (tmp_path / "f").mkdir(); shutil.copy(text_pdf, tmp_path / "f" / "a.pdf"); dlg = FolderSearchDialog(MainWindow())
    dlg.run(str(tmp_path / "f"), "Page 2"); wait_until(lambda: dlg.finished)
    assert dlg.table.rowCount() == 1 and dlg.table.item(0, 1).text() == "2" and "Page 2" in dlg.table.item(0, 2).text()
    assert "1 place" in dlg.status.text()


def test_folder_search_double_click_opens_at_page(qapp, tmp_path, text_pdf):
    (tmp_path / "f").mkdir(); shutil.copy(text_pdf, tmp_path / "f" / "a.pdf"); w = MainWindow(); dlg = FolderSearchDialog(w)
    dlg.run(str(tmp_path / "f"), "Page 4"); wait_until(lambda: dlg.finished); dlg.table.cellDoubleClicked.emit(0, 0)
    assert w.tabs.count() == 1 and w.current_tab().view.current_page() == 3


def test_folder_search_shows_unreadable_files_and_nothing_found(qapp, tmp_path, encrypted_pdf):
    (tmp_path / "f").mkdir(); shutil.copy(encrypted_pdf, tmp_path / "f" / "e.pdf"); w = MainWindow(); dlg = FolderSearchDialog(w)
    dlg.run(str(tmp_path / "f"), "Page"); wait_until(lambda: dlg.finished)
    assert dlg.table.rowCount() == 1 and dlg.table.item(0, 1).text() == "-" and "password" in dlg.table.item(0, 2).text()
    assert dlg.status.text() == "Nothing found."
    dlg.table.cellDoubleClicked.emit(0, 0); assert w.tabs.count() == 0  # an error row opens nothing


def test_folder_search_bad_folder_or_blank_term(qapp, tmp_path):
    dlg = FolderSearchDialog(MainWindow()); dlg.run(str(tmp_path / "nope"), "x")
    assert dlg.finished and "Choose a folder" in dlg.status.text() and dlg.table.rowCount() == 0


def test_folder_search_stop(qapp, tmp_path, text_pdf):
    (tmp_path / "f").mkdir()
    for n in range(12):
        shutil.copy(text_pdf, tmp_path / "f" / f"{n:02}.pdf")
    dlg = FolderSearchDialog(MainWindow()); dlg.run(str(tmp_path / "f"), "alpha"); dlg.stop.click()
    wait_until(lambda: dlg.finished); assert dlg.go.isEnabled() and not dlg.stop.isEnabled()


def test_folder_search_menu_opens_with_current_folder(qapp, text_pdf):
    w = MainWindow(); shown(w, text_pdf); w.open_folder_search()
    assert w.folder_search.isVisible() and w.folder_search.folder.text() == os.path.dirname(text_pdf)
    w.folder_search.close()



# ---- scanned pages: a scan has no text until OCR has read it -------------------------------------------------

def type_in_find_bar(w, text):
    """Ctrl+F, then type like a person; the bar searches shortly after the last key."""
    f = w.find_bar; f.open_bar(); f.edit.clear(); QTest.keyClicks(f.edit, text)
    wait_until(lambda: f.label.text() != "")
    return f


def test_a_scan_with_no_matches_says_what_to_do_and_the_button_runs_ocr(qapp, scanned_pdf, monkeypatch):
    from ui.tooldialogs import OcrDialog
    w = MainWindow(); w.show(); t = shown(w, scanned_pdf); f = type_in_find_bar(w, "Invoice")
    assert f.label.text() == "No matches. 2 pages are scans with no text. Make them searchable first."
    assert f.ocr_button.isVisibleTo(f) and f.ocr_button.text() == "Make searchable"
    opened = []
    def fake_exec(self):  # the person clicks Start in the OCR window
        opened.append(self.pages.text()); self.run_sync(); return 1
    monkeypatch.setattr(OcrDialog, "exec", fake_exec)
    QTest.mouseClick(f.ocr_button, Qt.LeftButton)
    assert opened == ["1-2"]  # the window opens for the scanned pages
    assert f.label.text().startswith("1 of 2") and not f.ocr_button.isVisibleTo(f)  # searched again: the word is there now
    assert t.pdf.doc[0].search_for("Invoice")


def test_one_scanned_page_is_said_in_the_singular(qapp, text_pdf, scanned_pdf):
    import pymupdf
    w = MainWindow(); t = shown(w, text_pdf); doc = t.pdf.doc
    with pymupdf.open(scanned_pdf) as scan:
        doc.insert_pdf(scan, from_page=0, to_page=0)
    t.refresh(); f = w.find_bar; f.search("nothing here")
    assert f.label.text() == "No matches. 1 page is a scan with no text. Make it searchable first."


def test_matches_elsewhere_still_mention_the_scanned_pages(qapp, text_pdf, scanned_pdf):
    import pymupdf
    w = MainWindow(); t = shown(w, text_pdf); doc = t.pdf.doc
    with pymupdf.open(scanned_pdf) as scan:
        doc.insert_pdf(scan)
    t.refresh(); f = w.find_bar; f.search("alpha")
    assert f.label.text() == "1 of 10 (2 scanned pages were not searched)" and not f.ocr_button.isHidden()
    assert f._scans == [10, 11]


def test_a_blank_page_is_not_called_a_scan(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); t.pdf.doc.new_page(); t.refresh(); f = w.find_bar; f.search("zzzz")
    assert f.label.text() == "No results" and f._scans == []


def test_an_ordinary_search_shows_no_ocr_button(qapp, text_pdf):
    w = MainWindow(); w.show(); shown(w, text_pdf); f = type_in_find_bar(w, "alpha")
    assert f.label.text() == "1 of 10" and not f.ocr_button.isVisibleTo(f)


def test_escape_closes_the_find_bar_from_the_search_box_and_from_the_page(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); w.show(); w.activateWindow(); f = w.find_bar
    f.open_bar(); f.edit.setText("alpha"); QTest.qWait(400)
    QTest.keyClick(QApplication.focusWidget(), Qt.Key_Escape); assert not f.isVisible()
    f.open_bar(); f.edit.setText("alpha"); QTest.qWait(400)
    click(t, 0, (400, 700)); assert f.isVisible()  # a click outside leaves it open
    QTest.keyClick(QApplication.focusWidget(), Qt.Key_Escape); assert not f.isVisible()
    f.open_bar(); QTest.keyClick(f.edit, Qt.Key_Escape); assert not f.isVisible()
