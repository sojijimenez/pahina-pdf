"""Batch 2: the app behaves the way people expect from other apps of this kind."""
import pymupdf
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from uihelpers import _scroll_to, _viewport_pos, _word_rect, click, double_click, drag, drag_over_word, drag_over_words, key, shown
from pdfcore.marks import add_shape, mark_box, mark_to_bytes
from ui import pagedialogs, printing
from ui.app import MainWindow
from ui.pagedialogs import CombineDialog
from ui.printing import PrintDialog


def annots(t, page=0):
    return [a.type[1] for a in t.pdf.doc[page].annots()]


# ---- 7: Highlight, Underline, Strikeout act on the text already selected ---------------------------------------

def test_the_markup_buttons_act_on_selected_text_and_stay_on_select(qapp, text_pdf):
    for kind, made in (("highlight", "Highlight"), ("underline", "Underline"), ("strikeout", "StrikeOut")):
        w = MainWindow(); t = shown(w, text_pdf)
        drag_over_words(t, 0, "alpha", "beta")
        w.tool_actions[kind].trigger()
        assert annots(t) == [made]
        assert t.view.tool is t.select_tool and not w.tool_actions[kind].isChecked()
        assert t.text_tool.text() == ""
        t.undo(); assert annots(t) == [] and not t.pdf.can_undo


def test_the_markup_button_with_nothing_selected_picks_the_tool(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf)
    w.tool_actions["highlight"].trigger()
    assert t.view.tool.kind == "highlight" and annots(t) == []


def test_the_right_click_menu_on_selected_text_offers_the_three(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf)
    drag_over_word(t, 0, "gamma")
    acts = {a.text(): a for a in t.context_menu().actions()}
    assert set(acts) == {"Copy", "Highlight", "Underline", "Strikeout", "Mark for redaction"}
    acts["Underline"].trigger()
    assert annots(t) == ["Underline"]


# ---- 10: a selection stays in the column where it started -------------------------------------------------------

def _columns(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 60), "A heading that runs right across both of the columns below it here", fontsize=12)
    for i in range(5):
        page.insert_text((72, 120 + i * 20), f"left{i} apple banana", fontsize=12)
        page.insert_text((330, 120 + i * 20), f"right{i} cherry durian", fontsize=12)
    path = tmp_path / "columns.pdf"
    doc.save(path)
    return str(path)


def test_a_drag_down_a_column_leaves_the_other_column_out(qapp, tmp_path):
    t = shown(MainWindow(), _columns(tmp_path))
    drag_over_words(t, 0, "left1", "left3")
    text = t.text_tool.text()
    assert "right" not in text and text.split()[0] == "left1" and "left2 apple banana" in text
    drag_over_words(t, 0, "right1", "right3")
    text = t.text_tool.text()
    assert "left" not in text and "right2 cherry durian" in text


def test_a_drag_from_one_column_into_the_other_takes_what_lies_between(qapp, tmp_path):
    t = shown(MainWindow(), _columns(tmp_path))
    drag_over_words(t, 0, "left1", "right2")
    assert "left2" in t.text_tool.text() and "right1" in t.text_tool.text()


# ---- 8: double-click, Ctrl+A, Space ------------------------------------------------------------------------------

def test_double_click_selects_the_word(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf)
    r = _word_rect(t, 0, "beta")
    double_click(t, 0, ((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2))
    assert t.text_tool.text() == "beta"


def test_double_click_on_a_highlighted_word_selects_it(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf)
    drag_over_word(t, 0, "beta"); w.tool_actions["highlight"].trigger()
    r = _word_rect(t, 0, "beta")
    double_click(t, 0, ((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2))
    assert t.text_tool.text() == "beta" and t.select_tool.selected() is None


def test_ctrl_a_selects_all_the_text_of_the_file_in_both_columns(qapp, tmp_path):
    t = shown(MainWindow(), _columns(tmp_path))
    key(t, Qt.Key_A, Qt.ControlModifier)
    assert len(t.text_tool.text().split()) == 13 + 30


def test_ctrl_a_takes_every_page(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf)
    key(t, Qt.Key_A, Qt.ControlModifier)
    assert "Page 1\n" in t.text_tool.text() and "Page 10" in t.text_tool.text()


def test_space_scrolls_down_and_shift_space_back(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf)
    bar = t.view.verticalScrollBar(); start = bar.value()
    key(t, Qt.Key_Space)
    down = bar.value()
    assert down - start > t.view.viewport().height() / 2
    key(t, Qt.Key_Space, Qt.ShiftModifier)
    assert bar.value() == start


def test_space_turns_the_page_in_single_page_view(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf)
    t.view.set_layout("single"); t.view.zoom_mode("page"); QApplication.processEvents()
    key(t, Qt.Key_Space)
    assert t.view.current_page() == 1
    key(t, Qt.Key_Space, Qt.ShiftModifier)
    assert t.view.current_page() == 0


# ---- 8: the mark itself: right-click menu, arrows, copy and paste, kept on the page ------------------------------

def _boxed(path):
    w = MainWindow(); t = shown(w, path)
    t.pdf.checkpoint()
    add_shape(t.pdf.doc[0], "rect", pymupdf.Point(100, 200), pymupdf.Point(200, 260))
    t.refresh([0])
    return w, t


def _box(t, page=0, i=0):
    p = t.pdf.doc[page]
    a = list(p.annots())[i]
    return mark_box(p, a)


def _menu(t, page, pt):
    _scroll_to(t, page, pt)
    return {a.text(): a for a in t.context_menu(_viewport_pos(t, page, pt)).actions()}


def test_the_right_click_menu_on_a_mark(qapp, text_pdf):
    w, t = _boxed(text_pdf)
    acts = _menu(t, 0, (150, 230))
    assert set(acts) == {"Copy", "Delete"} and t.select_tool.selected() is not None
    acts["Delete"].trigger()
    assert annots(t) == []


def test_a_mark_off_the_page_can_be_brought_back(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf)
    add_shape(t.pdf.doc[0], "rect", pymupdf.Point(560, 200), pymupdf.Point(660, 260))
    t.refresh([0])
    acts = _menu(t, 0, (570, 230))
    assert "Bring to page" in acts
    acts["Bring to page"].trigger()
    assert t.pdf.doc[0].rect.contains(_box(t))


def test_arrows_nudge_the_selected_mark(qapp, text_pdf):
    w, t = _boxed(text_pdf)
    click(t, 0, (150, 230))
    x, y = _box(t).x0, _box(t).y0
    key(t, Qt.Key_Right); key(t, Qt.Key_Down, Qt.ShiftModifier)
    assert round(_box(t).x0 - x) == 1 and round(_box(t).y0 - y) == 10
    t.undo()
    assert round(_box(t).y0 - y) == 0


def test_a_copied_mark_pastes_on_another_page(qapp, text_pdf):
    w, t = _boxed(text_pdf)
    click(t, 0, (150, 230))
    w.act_copy.trigger()
    t.view.goto(1); QApplication.processEvents()
    key(t, Qt.Key_V, Qt.ControlModifier)
    assert annots(t, 1) == ["Square"] and annots(t) == ["Square"] and t.pdf.page_count == 10
    assert abs(_box(t, 1).width - _box(t).width) < 1
    assert t.select_tool.page == 1


def test_copying_text_forgets_the_copied_mark(qapp, text_pdf):
    w, t = _boxed(text_pdf)
    click(t, 0, (150, 230)); w.act_copy.trigger()
    drag_over_word(t, 0, "gamma"); w.act_copy.trigger()
    key(t, Qt.Key_V, Qt.ControlModifier)
    assert annots(t) == ["Square"] and QApplication.clipboard().text() == "gamma"


def test_a_mark_cannot_be_dragged_off_the_page(qapp, text_pdf):
    w, t = _boxed(text_pdf)
    drag(t, 0, (150, 230), (2, 230))
    r = _box(t)
    assert r.x0 >= -1 and abs(r.width - 100) < 3


def test_a_copied_mark_carries_nothing_of_the_page(qapp, text_pdf):
    w, t = _boxed(text_pdf)
    page = t.pdf.doc[0]
    data = mark_to_bytes(page, next(page.annots()))
    with pymupdf.open("pdf", data) as one:
        assert one[0].get_text().strip() == "" and len(list(one[0].annots())) == 1
    assert b"alpha" not in data


def test_pasting_on_a_turned_page_stays_on_the_page(qapp, rotated_pdf):
    w, t = _boxed(rotated_pdf)
    click(t, 0, (150, 230)); w.act_copy.trigger()
    key(t, Qt.Key_V, Qt.ControlModifier)
    assert annots(t) == ["Square", "Square"] and t.pdf.doc[0].rect.contains(_box(t, 0, 1))


# ---- 9: undo goes to the page that changed --------------------------------------------------------------------

def test_undo_and_redo_go_to_the_page_that_changed(qapp, text_pdf):
    w, t = _boxed(text_pdf)
    for op in (t.undo, t.redo):
        t.view.goto(6); QApplication.processEvents()
        op()
        QApplication.processEvents()
        assert t.view.current_page() == 0


def test_undo_stays_put_when_the_changed_page_is_in_view(qapp, text_pdf):
    w, t = _boxed(text_pdf)
    bar = t.view.verticalScrollBar(); bar.setValue(bar.value() + 100)
    at = bar.value()
    t.undo()
    assert bar.value() == at


def test_undo_of_a_deleted_page_goes_to_it(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf)
    t.pdf.checkpoint(); t.pdf.doc.delete_page(7); t.refresh()
    t.view.goto(1); QApplication.processEvents()
    t.undo(); QApplication.processEvents()
    assert t.pdf.page_count == 10 and t.view.current_page() == 7


def test_undo_of_a_turned_page_goes_to_it(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf)
    t.pdf.checkpoint(); t.pdf.doc[5].set_rotation(90); t.refresh()
    t.view.goto(0); QApplication.processEvents()
    t.undo(); QApplication.processEvents()
    assert t.view.current_page() == 5


# ---- 14: a scan says where OCR is, with a button ----------------------------------------------------------------

def test_the_scan_line_names_the_button_and_opens_ocr(qapp, scanned_pdf):
    w = MainWindow(); t = shown(w, scanned_pdf)
    assert not t.scan_line.isVisible()
    drag(t, 0, (80, 120), (300, 160))
    assert t.scan_line.isVisible()
    assert t.scan_text.text() == "This page is a picture. To select its text, click Convert, then Make searchable (OCR)."
    opened = []
    w.tool_menu_actions["ocr"].triggered.disconnect()
    w.tool_menu_actions["ocr"].triggered.connect(lambda: opened.append(1))
    t.scan_button.click()
    assert opened == [1]
    t.refresh()
    assert not t.scan_line.isVisible()


# ---- 17: the printer used last is the one offered; never a fax by itself -----------------------------------------

class _Info:
    def __init__(self, name): self.name = name
    def printerName(self): return self.name


def _printers(monkeypatch, default, *names):
    monkeypatch.setattr(printing.QPrinterInfo, "availablePrinters", lambda: [_Info(n) for n in names])
    monkeypatch.setattr(printing.QPrinterInfo, "defaultPrinterName", lambda: default)


def test_a_fax_is_never_picked_by_itself(qapp, tmp_settings, monkeypatch):
    _printers(monkeypatch, "Office Fax", "Office Fax", "Zed Laser")
    monkeypatch.setattr(PrintDialog, "_last_printer", None)
    assert printing.printer_order() == ["Zed Laser", "Office Fax"]
    printing.remember_printer("Office Fax")
    assert printing.printer_order()[0] == "Zed Laser"


def test_the_last_printer_is_remembered_after_closing(qapp, tmp_settings, monkeypatch):
    _printers(monkeypatch, "Alpha", "Alpha", "Beta")
    monkeypatch.setattr(PrintDialog, "_last_printer", None)
    printing.remember_printer("Beta")
    PrintDialog._last_printer = None  # as after a restart
    assert printing.printer_order() == ["Beta", "Alpha"]


# ---- 18: combining asks for the password ------------------------------------------------------------------------

def test_combine_asks_for_the_password(qapp, encrypted_pdf, monkeypatch):
    answers = iter([("wrong", True), ("secret", True)])
    monkeypatch.setattr(pagedialogs.QInputDialog, "getText", lambda *a, **k: next(answers))
    d = CombineDialog()
    d.add_files([encrypted_pdf])
    assert d.table.rowCount() == 1 and d.table.item(0, 2).text() == "3"
    assert d.run() and d.merged.page_count == 3 and not d.merged.needs_pass


def test_combine_leaves_the_file_out_when_the_password_is_cancelled(qapp, encrypted_pdf, monkeypatch):
    monkeypatch.setattr(pagedialogs.QInputDialog, "getText", lambda *a, **k: ("", False))
    d = CombineDialog()
    d.add_files([encrypted_pdf])
    assert d.table.rowCount() == 0
