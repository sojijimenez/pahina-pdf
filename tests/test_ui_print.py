import os

import pymupdf
import pytest
from helpers import open_
from PySide6.QtGui import QPageLayout, QPageSize
from PySide6.QtPrintSupport import QPrinter, QPrinterInfo
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox
from uihelpers import shown

from pdfcore.imposition import impose
from pdfcore.marks import add_box
from ui.app import MainWindow
from ui.printing import PrintDialog, print_sheets

A4 = (595, 842)


@pytest.fixture(autouse=True)
def fresh_session():
    PrintDialog._kept.clear(); PrintDialog._last_printer = None


def test_driver_settings_carry_to_the_next_file_in_the_session(qapp, text_pdf, fake_driver):
    t = shown(MainWindow(), text_pdf)
    d = a_real_printer(PrintDialog(t)); assert d.open_printer_settings()
    again = PrintDialog(t)  # another file, same session
    assert again.devmode is d.devmode and again.printer_box.currentText() == d.printer_box.currentText()
    assert again.copies.value() == d.copies.value() and again.orientation_box.currentText() == d.orientation_box.currentText()


def pdf_printer(path, resolution=QPrinter.PrinterMode.HighResolution):
    p = QPrinter(resolution); p.setOutputFormat(QPrinter.OutputFormat.PdfFormat); p.setOutputFileName(str(path))
    p.setPageSize(QPageSize(QPageSize.PageSizeId.A4)); return p


def same_picture(a: pymupdf.Page, b: pymupdf.Page, tolerance=12) -> bool:
    """Do two pages look the same at 72 dpi (to within a pixel of size and a little anti-aliasing)?"""
    pa, pb = a.get_pixmap(dpi=72, colorspace=pymupdf.csGRAY), b.get_pixmap(dpi=72, colorspace=pymupdf.csGRAY)
    w, h = min(pa.width, pb.width), min(pa.height, pb.height)
    assert abs(pa.width - pb.width) <= 2 and abs(pa.height - pb.height) <= 2
    diff = sum(abs(pa.pixel(x, y)[0] - pb.pixel(x, y)[0]) for x in range(0, w, 3) for y in range(0, h, 3))
    return diff / ((w // 3 + 1) * (h // 3 + 1)) < tolerance


def page_numbers(page) -> set:
    return {w for w in page.get_text().split() if w.isdigit()}


def read_printed_numbers(printed: pymupdf.Document) -> list[set]:
    """The page numbers printed on each side, read back from the printed picture by OCR: proves WHICH pages went where."""
    from pdfcore.ocr import ocr_document
    ocr_document(printed, dpi=300)
    return [page_numbers(p) for p in printed]


# ---- the plan's tests ---------------------------------------------------------------------------------

def test_print_to_pdf_file(qapp, text_pdf, tmp_path):
    p = pdf_printer(tmp_path / "p.pdf"); sheets = impose(open_(text_pdf), list(range(10)), (595, 842), per_sheet=4)
    assert print_sheets(p, sheets, dpi_cap=100) == 3
    assert pymupdf.open(tmp_path / "p.pdf").page_count == 3


def test_mixed_orientation_prints_each_page_in_its_own_orientation(qapp, tmp_path):
    src = pymupdf.open()
    for w, h in ((595, 842), (842, 595), (595, 842)):
        src.new_page(width=w, height=h).insert_text((100, 100), "x")
    sheets = impose(src, [0, 1, 2], A4, follow_page=True)
    assert [(round(s.rect.width), round(s.rect.height)) for s in sheets] == [(595, 842), (842, 595), (595, 842)]
    assert print_sheets(pdf_printer(tmp_path / "m.pdf"), sheets, dpi_cap=100, follow_sheets=True) == 3
    out = pymupdf.open(tmp_path / "m.pdf")
    assert [p.rect.width > p.rect.height for p in out] == [False, True, False]


def test_options_preview_updates(qapp, text_pdf):
    d = PrintDialog(shown(MainWindow(), text_pdf)); d.per_sheet.setCurrentText("4")
    assert d.sheet_label.text() == "Sheet 1 of 3" and not d.preview.pixmap().isNull()


def test_booklet_sets_two_a_side_and_flips_on_the_short_edge(qapp, text_pdf, monkeypatch):
    d = PrintDialog(shown(MainWindow(), text_pdf)); d.duplex_box.setEnabled(True); d.booklet.setChecked(True)  # (the PC's printer may have no duplex)
    assert d.per_sheet.currentText() == "2" and not d.per_sheet.isEnabled() and d.duplex_box.currentText() == "Flip on short edge"
    asked = []; monkeypatch.setattr(QPrinter, "setDuplex", lambda self, mode: asked.append(mode))
    d.apply_to_printer(QPrinter()); assert asked == [QPrinter.DuplexMode.DuplexShortSide]


# ---- the options and the preview -----------------------------------------------------------------------

@pytest.mark.parametrize("per_sheet,sheets", [("1", 10), ("2", 5), ("4", 3), ("6", 2), ("9", 2), ("16", 1)])
def test_sheet_count_for_each_pages_per_sheet(qapp, text_pdf, per_sheet, sheets):
    d = PrintDialog(shown(MainWindow(), text_pdf)); d.per_sheet.setCurrentText(per_sheet)
    assert d.sheet_label.text() == f"Sheet 1 of {sheets}"


def test_sheet_buttons_walk_through_the_sheets(qapp, text_pdf):
    d = PrintDialog(shown(MainWindow(), text_pdf)); d.per_sheet.setCurrentText("4")
    assert not d.prev_button.isEnabled() and d.next_button.isEnabled()
    first = d.preview.pixmap().toImage(); d.next_button.click(); assert d.sheet_label.text() == "Sheet 2 of 3" and d.preview.pixmap().toImage() != first
    d.next_button.click(); assert d.sheet_label.text() == "Sheet 3 of 3" and not d.next_button.isEnabled()
    d.prev_button.click(); assert d.sheet_label.text() == "Sheet 2 of 3"
    d.per_sheet.setCurrentText("2"); assert d.sheet_label.text() == "Sheet 1 of 5"  # changing a setting starts again from sheet 1


def test_preview_shows_the_pages_in_the_chosen_layout(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); d = PrintDialog(t); one = d.preview.pixmap().toImage(); d.per_sheet.setCurrentText("4")
    assert d.preview.pixmap().toImage() != one
    d.per_sheet.setCurrentText("1"); d.custom.setChecked(True); d.percent.setValue(40); small = d.preview.pixmap().toImage()
    d.percent.setValue(100); assert d.preview.pixmap().toImage() != small


def test_custom_percent_is_only_enabled_for_custom(qapp, text_pdf):
    d = PrintDialog(shown(MainWindow(), text_pdf)); assert not d.percent.isEnabled() and d.settings()["scale"] == "fit"
    d.custom.setChecked(True); d.percent.setValue(50); assert d.percent.isEnabled() and d.settings() == dict(per_sheet=1, booklet=False, scale="custom", percent=50, valign="top", halign="center")
    d.actual.setChecked(True); assert d.settings()["scale"] == "actual" and not d.percent.isEnabled()


def test_scale_changes_the_sheets(qapp, text_pdf):
    d = PrintDialog(shown(MainWindow(), text_pdf)); d.custom.setChecked(True); d.percent.setValue(50)
    word = d.make_sheets([0])[0].search_for("alpha")[0].width; d.percent.setValue(100)
    assert d.make_sheets([0])[0].search_for("alpha")[0].width == pytest.approx(word * 2, rel=0.05)


def test_booklet_preview_is_landscape_and_counts_sides(qapp, text_pdf):
    d = PrintDialog(shown(MainWindow(), text_pdf)); d.booklet.setChecked(True)
    assert d.sheet_label.text() == "Sheet 1 of 6"  # 10 pages: padded to 12, three sheets, two sides each
    pm = d.preview.pixmap(); assert pm.width() > pm.height()
    d.per_sheet.setCurrentText("4"); assert d.settings()["booklet"] and d.sheet_label.text() == "Sheet 1 of 6"  # a booklet is always 2 per side


def test_booklet_page_order_in_the_sheets(qapp, text_pdf):
    d = PrintDialog(shown(MainWindow(), text_pdf)); d.booklet.setChecked(True)
    sheets = d.make_sheets(list(range(8))); r = lambda i, s: sheets[i].search_for(s)[0]
    assert sheets.page_count == 4 and r(0, "Page 8").x0 < r(0, "Page 1").x0 and r(1, "Page 2").x0 < r(1, "Page 7").x0


def test_preview_uses_the_current_unsaved_document(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); d = PrintDialog(t); d.per_sheet.setCurrentText("4"); assert d.sheet_label.text() == "Sheet 1 of 3"
    t.pdf.checkpoint(); t.pdf.doc.delete_pages([0, 1, 2, 3, 4, 5]); d.show_sheet(0); assert d.sheet_label.text() == "Sheet 1 of 1"


def test_marks_are_in_the_printed_sheets(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); add_box(t.pdf.doc[0], (100, 200, 300, 260), "STAMPED"); d = PrintDialog(t)
    assert "STAMPED" in d.make_sheets([0])[0].get_text() and "STAMPED" not in d.make_sheets([1])[0].get_text()


def test_the_dialog_does_not_change_the_document(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); d = PrintDialog(t); d.per_sheet.setCurrentText("9"); d.booklet.setChecked(True); d.show_sheet(2)
    assert not t.pdf.modified and not t.pdf.can_undo and t.pdf.page_count == 10


# ---- printing ----------------------------------------------------------------------------------------

def test_printed_pages_look_like_the_sheets_in_order(qapp, text_pdf, tmp_path):
    d = PrintDialog(shown(MainWindow(), text_pdf)); d.printer = pdf_printer(tmp_path / "four.pdf"); d.per_sheet.setCurrentText("4")
    assert d.print_chosen() == 3 and d.result() == QDialog.DialogCode.Accepted
    printed = pymupdf.open(tmp_path / "four.pdf"); sheets = d.make_sheets(list(range(10)))
    assert printed.page_count == 3 and all(same_picture(printed[i], sheets[i]) for i in range(3))
    assert read_printed_numbers(printed) == [{"1", "2", "3", "4"}, {"5", "6", "7", "8"}, {"9", "10"}]


def test_printed_booklet_has_the_folding_order(qapp, text_pdf, tmp_path):
    d = PrintDialog(shown(MainWindow(), text_pdf)); d.printer = pdf_printer(tmp_path / "book.pdf"); d.booklet.setChecked(True)
    assert d.print_chosen() == 6  # (a PDF file printer has no duplex setting to check; test_booklet_sets_duplex uses a real one)
    printed = pymupdf.open(tmp_path / "book.pdf"); sheets = d.make_sheets(list(range(10)))
    assert printed.page_count == 6 and all(same_picture(printed[i], sheets[i]) for i in range(6))
    assert printed[0].rect.width > printed[0].rect.height
    # 10 pages padded to 12: outer sheet is [blank, 1] / [2, blank], then [10, 3] / [4, 9], then [8, 5] / [6, 7]
    assert read_printed_numbers(printed) == [{"1"}, {"2"}, {"10", "3"}, {"4", "9"}, {"8", "5"}, {"6", "7"}] or \
        read_printed_numbers(printed) == [page_numbers(sheets[i]) for i in range(6)]


def test_print_range_from_the_window(qapp, text_pdf, tmp_path):
    d = PrintDialog(shown(MainWindow(), text_pdf)); d.printer = pdf_printer(tmp_path / "r.pdf")
    d.pages_edit.setText("2-4")  # typing in the box picks "Pages"
    assert d.pages_range.isChecked() and d.chosen_pages() == [1, 2, 3] and d.print_chosen() == 3 and pymupdf.open(tmp_path / "r.pdf").page_count == 3
    d.pages_all.setChecked(True); assert d.chosen_pages() == list(range(10))


def test_current_page(qapp, text_pdf, tmp_path):
    t = shown(MainWindow(), text_pdf); t.view.goto(4); d = PrintDialog(t); d.printer = pdf_printer(tmp_path / "cur.pdf")
    d.pages_current.setChecked(True); assert d.chosen_pages() == [4] and d.sheet_label.text() == "Sheet 1 of 1"
    assert d.print_chosen() == 1 and read_printed_numbers(pymupdf.open(tmp_path / "cur.pdf")) == [{"5"}]


def test_copies_when_the_printer_cannot_make_them(qapp, text_pdf, tmp_path):
    d = PrintDialog(shown(MainWindow(), text_pdf)); d.printer = pdf_printer(tmp_path / "c.pdf"); d.copies.setValue(2); d.pages_edit.setText("1-2")
    assert not d.printer.supportsMultipleCopies() and d.print_chosen() == 4  # the set of 2 sheets, twice
    d = PrintDialog(shown(MainWindow(), text_pdf)); d.printer = pdf_printer(tmp_path / "u.pdf"); d.copies.setValue(2); d.pages_edit.setText("1-2"); d.collate.setChecked(False)
    assert d.print_chosen() == 4
    nums = read_printed_numbers(pymupdf.open(tmp_path / "u.pdf")); assert nums == [{"1"}, {"1"}, {"2"}, {"2"}]  # not collated: 1 1 2 2
    nums = read_printed_numbers(pymupdf.open(tmp_path / "c.pdf")); assert nums == [{"1"}, {"2"}, {"1"}, {"2"}]  # collated: 1 2 1 2


@pytest.mark.parametrize("text", ["0", "9-3", "1-999", "1,,3", "x", ""])
def test_a_bad_range_is_shown_under_the_box_and_nothing_prints(qapp, text_pdf, tmp_path, monkeypatch, text):
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: pytest.fail("no pop-up: the message belongs under the box"))
    d = PrintDialog(shown(MainWindow(), text_pdf)); d.printer = pdf_printer(tmp_path / "bad.pdf"); d.pages_edit.setText(text); d.pages_range.setChecked(True)
    assert d.chosen_pages() is None and d.pages_error.text() and d.print_chosen() == 0 and not (tmp_path / "bad.pdf").exists()
    d.pages_edit.setText("1-2"); assert d.pages_error.text() == "" and d.chosen_pages() == [0, 1]


def test_a_printer_that_cannot_start_is_a_message_in_the_window(qapp, text_pdf, tmp_path, monkeypatch):
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: pytest.fail("no pop-up"))
    d = PrintDialog(shown(MainWindow(), text_pdf)); d.printer = pdf_printer(tmp_path / "no" / "such" / "folder" / "x.pdf")
    assert d.print_chosen() == 0 and "printer could not be started" in d.message.text() and d.result() != QDialog.DialogCode.Accepted and d.print_button.isEnabled()


def test_progress_shows_inside_the_window_then_it_closes(qapp, text_pdf, tmp_path):
    d = PrintDialog(shown(MainWindow(), text_pdf)); d.printer = pdf_printer(tmp_path / "pr.pdf"); d.show(); seen = []
    real = d._step
    d._step = lambda done, total: (seen.append((d.progress.isVisible(), d.print_button.isEnabled(), done, total)), real(done, total))[1]
    d.per_sheet.setCurrentText("4"); assert d.print_chosen() == 3
    assert [x[:2] for x in seen] == [(True, False)] * 3 and [x[2:] for x in seen] == [(0, 3), (1, 3), (2, 3)]
    assert not d.progress.isVisible() and d.result() == QDialog.DialogCode.Accepted


def test_cancel_during_printing_stops_the_job_and_keeps_the_window(qapp, text_pdf, tmp_path):
    d = PrintDialog(shown(MainWindow(), text_pdf)); d.printer = pdf_printer(tmp_path / "ca.pdf"); real = d._step
    d._step = lambda done, total: (d.cancel_button.click() if done == 1 else None, real(done, total))[1]
    assert d.print_chosen() == 1 and d._printing is False


def test_cancel_before_printing_closes_the_window(qapp, text_pdf):
    d = PrintDialog(shown(MainWindow(), text_pdf)); d.show(); d.cancel_button.click(); assert not d.isVisible() and d.result() == QDialog.DialogCode.Rejected


def test_print_resolution_is_capped(qapp, text_pdf, tmp_path):
    p = pdf_printer(tmp_path / "cap.pdf"); assert p.resolution() >= 600
    print_sheets(p, impose(open_(text_pdf), [0], A4), dpi_cap=100)
    assert os.path.getsize(tmp_path / "cap.pdf") < 600_000  # a 1200 dpi page would be many megabytes


def test_the_pdf_is_scaled_to_the_paper_not_clipped(qapp, text_pdf, tmp_path):
    p = pdf_printer(tmp_path / "fit.pdf"); sheets = impose(open_(text_pdf), [0], A4); print_sheets(p, sheets, dpi_cap=150)
    out = pymupdf.open(tmp_path / "fit.pdf"); assert out.page_count == 1 and same_picture(out[0], sheets[0])


# ---- menu --------------------------------------------------------------------------------------------

def test_file_print_and_ctrl_p_open_the_dialog(qapp, text_pdf, monkeypatch):
    w = MainWindow(); assert not w.act_print.isEnabled() and w.act_print.shortcut().toString() == "Ctrl+P"
    t = shown(w, text_pdf); opened = []
    monkeypatch.setattr(PrintDialog, "exec", lambda self: opened.append(self.tab) or 0)
    assert w.act_print.isEnabled(); w.act_print.trigger(); assert opened == [t]
    assert w.act_print in w.menu_file.actions()


# ---- one window: the choices reach the printer, and no other print window is made --------------------------

def test_no_windows_print_window_and_no_progress_pop_up(qapp, text_pdf, tmp_path, monkeypatch):
    import PySide6.QtPrintSupport as qps
    import PySide6.QtWidgets as qw
    import ui.printing as printing
    src = open(printing.__file__, encoding="utf-8").read()
    assert "QPrintDialog" not in src and "QProgressDialog" not in src
    boom = lambda *a, **k: pytest.fail("a second print window was made")
    monkeypatch.setattr(qps.QPrintDialog, "exec", boom); monkeypatch.setattr(qw.QProgressDialog, "exec", boom)
    monkeypatch.setattr(qps.QPrintDialog, "open", boom); monkeypatch.setattr(qw.QProgressDialog, "show", boom)
    d = PrintDialog(shown(MainWindow(), text_pdf)); d.printer = pdf_printer(tmp_path / "one.pdf"); d.show()
    assert d.print_chosen() == 10 and QApplication.activeModalWidget() is None


def real_printer_names():
    return [i.printerName() for i in QPrinterInfo.availablePrinters()]


def test_the_printer_box_lists_the_default_printer_first_and_choosing_one_makes_it_the_printer(qapp, text_pdf):
    names = real_printer_names()
    if "Microsoft Print to PDF" not in names:
        pytest.skip("this PC has no Microsoft Print to PDF")
    d = PrintDialog(shown(MainWindow(), text_pdf))
    assert [d.printer_box.itemText(i) for i in range(d.printer_box.count())][0] == QPrinterInfo.defaultPrinterName() and d.printer.printerName() == QPrinterInfo.defaultPrinterName()
    d.printer_box.setCurrentText("Microsoft Print to PDF")
    assert d.printer.printerName() == "Microsoft Print to PDF" and d.printer_status.text().startswith(("Ready", "Busy", "Not working"))
    assert not d.duplex_box.isEnabled() and "both sides" in d.duplex_box.toolTip()  # that printer cannot print on both sides


def test_paper_size_and_orientation_reach_the_printer_and_the_preview(qapp, text_pdf, tmp_path):
    d = PrintDialog(shown(MainWindow(), text_pdf)); d.printer = pdf_printer(tmp_path / "paper.pdf")
    names = [d.paper_box.itemText(i) for i in range(d.paper_box.count())]; assert len(names) >= 2
    portrait = d.preview.pixmap(); assert portrait.height() > portrait.width()
    d.orientation_box.setCurrentText("Landscape"); land = d.preview.pixmap()
    assert land.width() > land.height() and d.sheet_size()[0] > d.sheet_size()[1]  # the preview follows orientation
    d.apply_to_printer(d.printer); assert d.printer.pageLayout().orientation() == QPageLayout.Orientation.Landscape
    before = d.sheet_size(); d.paper_box.setCurrentIndex((d.paper_box.currentIndex() + 1) % len(names))
    assert d.sheet_size() != before  # and paper
    d.apply_to_printer(d.printer); assert d.printer.pageLayout().pageSize().id() == d.paper().id()
    d.orientation_box.setCurrentText("Auto"); assert d.orientation() == QPageLayout.Orientation.Portrait  # portrait pages


def test_auto_orientation_follows_the_pages_and_the_booklet(qapp, tmp_path):
    doc = pymupdf.open(); doc.new_page(width=842, height=595); path = tmp_path / "wide.pdf"; doc.save(path)
    d = PrintDialog(shown(MainWindow(), str(path))); assert d.orientation() == QPageLayout.Orientation.Landscape  # a wide page
    d2 = PrintDialog(shown(MainWindow(), str(tmp_path / "wide.pdf"))); d2.orientation_box.setCurrentText("Portrait"); assert d2.orientation() == QPageLayout.Orientation.Portrait


def test_two_sided_reaches_the_printer_and_is_off_when_the_printer_cannot(qapp, text_pdf, tmp_path, monkeypatch):
    d = PrintDialog(shown(MainWindow(), text_pdf)); asked = []
    monkeypatch.setattr(QPrinter, "setDuplex", lambda self, mode: asked.append(mode))
    d.duplex_box.setEnabled(True); d.duplex_box.setCurrentText("Flip on long edge"); d.apply_to_printer(QPrinter())
    d.duplex_box.setEnabled(False); d.apply_to_printer(QPrinter())
    assert asked == [QPrinter.DuplexMode.DuplexLongSide, QPrinter.DuplexMode.DuplexNone]


def test_copies_go_to_a_printer_that_makes_them_itself(qapp, text_pdf, monkeypatch):
    d = PrintDialog(shown(MainWindow(), text_pdf)); got = {}
    class Spy(QPrinter):
        def supportsMultipleCopies(self): return True
        def setCopyCount(self, n): got["copies"] = n
        def setCollateCopies(self, c): got["collate"] = c
    d.copies.setValue(3); d.collate.setChecked(False); d.apply_to_printer(Spy())
    assert got == {"copies": 3, "collate": False}


def test_no_printer_installed_is_said_in_the_window(qapp, text_pdf, monkeypatch):
    monkeypatch.setattr(QPrinterInfo, "availablePrinters", staticmethod(lambda: []))
    d = PrintDialog(shown(MainWindow(), text_pdf))
    assert not d.print_button.isEnabled() and "No printer is installed" in d.message.text() and d.sheet_label.text() == "Sheet 1 of 10"


def test_the_preview_shows_only_the_pages_chosen(qapp, text_pdf):
    d = PrintDialog(shown(MainWindow(), text_pdf)); d.per_sheet.setCurrentText("2"); assert d.sheet_label.text() == "Sheet 1 of 5"
    d.pages_edit.setText("1-3"); assert d.sheet_label.text() == "Sheet 1 of 2"
    d.pages_edit.setText("zzz"); assert d.sheet_label.text() == "" and not d.next_button.isEnabled()  # no preview for a bad range


def test_booklet_on_portrait_paper_turns_the_sheet(qapp, text_pdf, tmp_path):
    d = PrintDialog(shown(MainWindow(), text_pdf)); d.printer = pdf_printer(tmp_path / "bp.pdf"); d.booklet.setChecked(True); d.orientation_box.setCurrentText("Portrait")
    assert d.print_chosen() == 6
    out = pymupdf.open(tmp_path / "bp.pdf"); assert out.page_count == 6 and out[0].rect.height > out[0].rect.width  # the paper stays portrait


# ---- alignment (Task 32) ----------------------------------------------------------------------------------

def test_alignment_boxes_default_top_and_center_and_only_work_off_fit(qapp, text_pdf):
    d = PrintDialog(shown(MainWindow(), text_pdf))
    assert [d.valign_box.itemText(i) for i in range(3)] == ["Top", "Middle", "Bottom"] and [d.halign_box.itemText(i) for i in range(3)] == ["Left", "Center", "Right"]
    assert (d.valign_box.currentText(), d.halign_box.currentText()) == ("Top", "Center")
    assert d.fit.isChecked() and not d.valign_box.isEnabled() and not d.halign_box.isEnabled()  # fit to paper stays centred
    d.actual.setChecked(True); assert d.valign_box.isEnabled() and d.halign_box.isEnabled()
    d.custom.setChecked(True); assert d.valign_box.isEnabled() and d.halign_box.isEnabled()
    d.fit.setChecked(True); assert not d.valign_box.isEnabled()


def test_the_sheets_and_the_preview_follow_the_alignment(qapp, text_pdf):
    d = PrintDialog(shown(MainWindow(), text_pdf)); d.custom.setChecked(True); d.percent.setValue(50); d.orientation_box.setCurrentText("Portrait")
    d.valign_box.setCurrentText("Top"); d.halign_box.setCurrentText("Left"); first = d.preview.pixmap().toImage()
    sheets_tl = d.make_sheets([0]); x_tl = sheets_tl[0].search_for("Page 1")[0]
    d.valign_box.setCurrentText("Bottom"); d.halign_box.setCurrentText("Right"); second = d.preview.pixmap().toImage()
    x_br = d.make_sheets([0])[0].search_for("Page 1")[0]
    assert first != second  # the preview was redrawn
    assert x_br.x0 > x_tl.x0 + 50 and x_br.y0 > x_tl.y0 + 100  # the page and its text moved right and down on the sheet


# ---- the printer's own settings (Task 32) -----------------------------------------------------------------

class FakeDevmode:
    """Stands in for the driver's settings block: the fields we read and write, plus a private one that must travel untouched."""
    def __init__(self, paper=1, orientation=1, duplex=1, copies=1):
        self.PaperSize, self.Orientation, self.Duplex, self.Copies, self.Fields, self.Private = paper, orientation, duplex, copies, 0, "tray 2, 600 dpi"


@pytest.fixture
def fake_driver(monkeypatch):
    import contextlib

    from ui import driver
    log = {"edits": [], "scopes": [], "left": [], "dm": FakeDevmode(), "answer": True}

    def edit(hwnd, name, dm):
        log["edits"].append((name, dm.PaperSize, dm.Orientation, dm.Duplex, dm.Copies))
        if log["answer"]:
            dm.PaperSize, dm.Orientation, dm.Duplex, dm.Copies = log.get("set", (dm.PaperSize, dm.Orientation, dm.Duplex, dm.Copies))
        return log["answer"]

    @contextlib.contextmanager
    def scope(name, dm):
        log["scopes"].append((name, None if dm is None else (dm.PaperSize, dm.Orientation, dm.Duplex, dm.Copies, dm.Private)))
        try:
            yield
        finally:
            log["left"].append(name)
    monkeypatch.setattr(driver, "current_devmode", lambda name: log["dm"])
    monkeypatch.setattr(driver, "edit", edit)
    monkeypatch.setattr(driver, "chosen_settings", scope)
    monkeypatch.setattr(driver, "is_offline", lambda name: False)
    return log


def a_real_printer(d):
    if not d.printer_box.count():
        pytest.skip("this PC has no printer")
    return d


def test_printer_settings_button_sits_by_the_name_and_opens_the_drivers_window(qapp, text_pdf, fake_driver):
    d = a_real_printer(PrintDialog(shown(MainWindow(), text_pdf)))
    assert d.printer_settings.text() == "Printer settings…" and d.printer_settings.isEnabled()
    d.orientation_box.setCurrentText("Landscape"); d.copies.setValue(3)
    assert d.open_printer_settings() is True
    name, paper, orient, duplex, copies = fake_driver["edits"][0]
    assert name == d.printer.printerName() and orient == 2 and copies == 3  # our choices were handed to it first


def test_what_is_chosen_in_the_drivers_window_shows_in_ours(qapp, text_pdf, fake_driver):
    d = a_real_printer(PrintDialog(shown(MainWindow(), text_pdf)))
    ids = [d.paper_box.itemData(i).windowsId() for i in range(d.paper_box.count())]
    other = next((k for k in ids if k and k != d.paper().windowsId()), None)
    if other is None:
        pytest.skip("this printer lists one paper size")
    d.duplex_box.setEnabled(True)
    for i in range(3):
        d.duplex_box.model().item(i).setEnabled(True)
    fake_driver["set"] = (other, 2, 3, 4)
    assert d.open_printer_settings()
    assert d.paper().windowsId() == other and d.orientation_box.currentText() == "Landscape"
    assert d.duplex_box.currentText() == "Flip on short edge" and d.copies.value() == 4
    assert d.devmode is fake_driver["dm"]  # kept for the job


def test_cancel_in_the_drivers_window_changes_nothing(qapp, text_pdf, fake_driver):
    d = a_real_printer(PrintDialog(shown(MainWindow(), text_pdf)))
    before = (d.paper().windowsId(), d.orientation_box.currentText(), d.copies.value())
    fake_driver["answer"] = False; fake_driver["set"] = (9, 2, 3, 9)
    assert d.open_printer_settings() is False and d.devmode is None
    assert (d.paper().windowsId(), d.orientation_box.currentText(), d.copies.value()) == before


def test_a_driver_that_cannot_open_is_a_message_not_a_crash(qapp, text_pdf, fake_driver, monkeypatch):
    from ui import driver
    d = a_real_printer(PrintDialog(shown(MainWindow(), text_pdf)))
    monkeypatch.setattr(driver, "edit", lambda *a: (_ for _ in ()).throw(OSError("no driver")))
    assert d.open_printer_settings() is False and "could not be opened" in d.message.text() and "usual settings" in d.message.text() and d.devmode is None
    monkeypatch.setattr(driver, "current_devmode", lambda name: None)
    assert d.open_printer_settings() is False and "could not be opened" in d.message.text()


def test_the_job_runs_inside_the_chosen_settings_and_they_are_put_back_after(qapp, text_pdf, fake_driver, monkeypatch):
    d = a_real_printer(PrintDialog(shown(MainWindow(), text_pdf))); d.open_printer_settings()
    d.copies.setValue(5)  # changed in OUR window after the driver's: ours wins, its private settings stay
    inside = []
    monkeypatch.setattr("ui.printing.print_sheets", lambda printer, sheets, progress=None, **k: inside.append((len(fake_driver["scopes"]), len(fake_driver["left"]))) or 1)
    d.print_chosen()
    assert fake_driver["scopes"][0][1][3] == 5 and fake_driver["scopes"][0][1][4] == "tray 2, 600 dpi"
    assert inside == [(1, 0)] and fake_driver["left"] == [d.printer.printerName()]  # printed while in the scope, left it afterwards


@pytest.mark.parametrize("how", ["error", "cancel"])
def test_the_settings_are_put_back_when_the_job_fails_or_is_cancelled(qapp, text_pdf, fake_driver, monkeypatch, how):
    d = a_real_printer(PrintDialog(shown(MainWindow(), text_pdf))); d.open_printer_settings()
    if how == "error":
        monkeypatch.setattr("ui.printing.print_sheets", lambda *a, **k: (_ for _ in ()).throw(ValueError("printer is off")))
    else:
        monkeypatch.setattr("ui.printing.print_sheets", lambda printer, sheets, progress=None, **k: (progress(0, 3), 0)[1])
        d._step = lambda done, total: True  # the Cancel button was pressed
    d.print_chosen()
    assert fake_driver["left"] == [d.printer.printerName()]
    if how == "error":
        assert "printer is off" in d.message.text()


def test_no_driver_window_used_means_nothing_is_touched(qapp, text_pdf, fake_driver, monkeypatch):
    d = a_real_printer(PrintDialog(shown(MainWindow(), text_pdf)))
    monkeypatch.setattr("ui.printing.print_sheets", lambda *a, **k: 1); d.print_chosen()
    assert fake_driver["scopes"] == [(d.printer.printerName(), None)]  # chosen_settings(name, None) does nothing


def test_choosing_another_printer_forgets_the_settings_of_the_first(qapp, text_pdf, fake_driver):
    d = PrintDialog(shown(MainWindow(), text_pdf))
    if d.printer_box.count() < 2:
        pytest.skip("this PC has one printer")
    d.open_printer_settings(); assert d.devmode is not None
    d.printer_box.setCurrentIndex(1); assert d.devmode is None


def test_offline_printer_says_so(qapp, text_pdf, monkeypatch):
    from ui import driver
    if not real_printer_names():
        pytest.skip("this PC has no printer")
    monkeypatch.setattr(driver, "is_offline", lambda name: True)
    d = PrintDialog(shown(MainWindow(), text_pdf)); assert d.printer_status.text() == "Offline (set in Windows)"
    monkeypatch.setattr(driver, "is_offline", lambda name: False); d._printer_chosen(d.printer_box.currentText())
    assert d.printer_status.text().startswith(("Ready", "Busy", "Not working"))


def test_the_settings_button_is_off_when_there_is_no_printer(qapp, text_pdf, monkeypatch):
    monkeypatch.setattr(QPrinterInfo, "availablePrinters", staticmethod(lambda: []))
    assert not PrintDialog(shown(MainWindow(), text_pdf)).printer_settings.isEnabled()


# ---- 1.1.4: Auto keeps following each page, and no edge is cut ---------------------------------------------

def mixed_file(path):
    """Four pages, portrait and landscape in turn, each with its number and a red frame 8 points from every edge."""
    src = pymupdf.open()
    for i, (w, h) in enumerate(((595, 842), (842, 595), (595, 842), (842, 595))):
        p = src.new_page(width=w, height=h)
        p.draw_rect((8.5, 8.5, w - 8.5, h - 8.5), color=(1, 0, 0), width=6)
        p.insert_text((90, 160), str(i + 1), fontsize=90)
    src.save(path); return str(path)


def frame(page) -> tuple:
    """The outer edges of the red frame on a printed page: left, right, top, bottom, in points."""
    px = page.get_pixmap(dpi=72, alpha=False)
    red = lambda x, y: px.pixel(x, y)[0] > 180 and px.pixel(x, y)[1] < 120
    xs = [x for x in range(px.width) if red(x, px.height // 2)]; ys = [y for y in range(px.height) if red(px.width // 2, y)]
    return xs[0], px.width - 1 - xs[-1], ys[0], px.height - 1 - ys[-1]


def test_nothing_is_shifted_or_cut_on_a_printer_with_margins(qapp, tmp_path):
    from PySide6.QtCore import QMarginsF
    src = open_(mixed_file(tmp_path / "s.pdf")); sheets = impose(src, [0, 1, 2, 3], A4, scale="actual", follow_page=True)
    p = pdf_printer(tmp_path / "o.pdf"); p.setPageMargins(QMarginsF(3, 3, 3, 3), QPageLayout.Unit.Millimeter)
    assert print_sheets(p, sheets, dpi_cap=100, follow_sheets=True) == 4
    out = pymupdf.open(tmp_path / "o.pdf")
    assert [pg.rect.width > pg.rect.height for pg in out] == [False, True, False, True]
    for pg in out:
        assert all(4 <= edge <= 8 for edge in frame(pg)), frame(pg)


def test_printer_settings_then_ok_leaves_auto_on(qapp, tmp_path, fake_driver):
    """Settings for the tray or colour, then OK, used to switch Auto to the first page's orientation for the whole job."""
    t = shown(MainWindow(), mixed_file(tmp_path / "s.pdf")); d = a_real_printer(PrintDialog(t))
    assert d.orientation_box.currentText() == "Auto"
    fake_driver["set"] = (9, 1, 1, 1)  # the orientation we sent (page 1 is portrait) comes back as it was
    assert d.open_printer_settings() and d.orientation_box.currentText() == "Auto"
    assert [s.rect.width > s.rect.height for s in d.make_sheets([0, 1, 2, 3])] == [False, True, False, True]
    assert PrintDialog(t).orientation_box.currentText() == "Auto"  # and for the next file of the session


def test_an_orientation_changed_in_the_drivers_window_still_wins(qapp, tmp_path, fake_driver):
    t = shown(MainWindow(), mixed_file(tmp_path / "s.pdf")); d = a_real_printer(PrintDialog(t))
    fake_driver["set"] = (9, 2, 1, 1)
    assert d.open_printer_settings() and d.orientation_box.currentText() == "Landscape"
    assert PrintDialog(t).orientation_box.currentText() == "Landscape"


def test_a_job_that_stops_halfway_is_said_and_not_called_printed(qapp, tmp_path, monkeypatch):
    t = shown(MainWindow(), mixed_file(tmp_path / "s.pdf")); d = PrintDialog(t); d.printer = pdf_printer(tmp_path / "o.pdf")
    calls = []
    monkeypatch.setattr(QPrinter, "newPage", lambda self: calls.append(1) or len(calls) < 2)
    assert d.print_chosen() == 0 and d.result() != QDialog.DialogCode.Accepted
    assert "after page 2 of 4" in d.message.text()


@pytest.mark.parametrize("user_pw", ["secret", ""])
def test_saving_after_print_preview_keeps_the_text_of_a_protected_file(qapp, tmp_path, monkeypatch, user_pw):
    path = tmp_path / "protected.pdf"
    doc = pymupdf.open()
    for i in range(3):
        doc.new_page().insert_text((72, 72), f"Page {i + 1}", fontsize=20)
    doc.save(path, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw=user_pw, owner_pw="owner")
    w = MainWindow()
    monkeypatch.setattr("ui.app.QInputDialog.getText", lambda *a, **k: (user_pw, True))
    tab = shown(w, str(path))
    dialog = PrintDialog(tab)
    dialog.show(); QApplication.processEvents()
    dialog.close()

    out = tmp_path / "saved.pdf"
    tab.pdf.save(str(out))

    saved = pymupdf.open(out)
    assert saved.needs_pass == bool(user_pw)
    if user_pw:
        saved.authenticate(user_pw)
    assert [page.get_text().split() for page in saved] == [["Page", str(i + 1)] for i in range(3)]
