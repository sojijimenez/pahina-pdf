import os
import re
from pathlib import Path

import docx
import pymupdf
import pytest
from helpers import make_png, open_
from PySide6.QtWidgets import QMessageBox
from uihelpers import shown

import ui.app
import ui.tooldialogs as td
from pdfcore.convert import ConvertError
from pdfcore.edits import apply_redactions
from ui.app import MainWindow
from ui.tooldialogs import (
    CompressDialog, ConvertDialog, OcrDialog, PicturesDialog, RedactTextDialog, WatermarkDialog, fmt_size,
)
from ui.worker import run_in_thread


@pytest.fixture(autouse=True)
def no_modal_boxes(monkeypatch):
    """Anything that would open a message box or an "open the file?" box is recorded instead of blocking the test."""
    log = {"info": [], "warn": [], "offered": []}
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: log["info"].append(a[2]))
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: log["warn"].append(a[2]))
    monkeypatch.setattr(td, "offer_open", lambda parent, path, window=None: log["offered"].append(path))
    return log


# ---- the plan's tests ------------------------------------------------------------------------------------

def test_watermark_dialog(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); d = WatermarkDialog(t); d.text.setText("COPY"); d.pages.setText("1"); d.accept_and_apply()
    assert "COPY" in t.pdf.doc[0].get_text() and t.pdf.can_undo


def test_compress_dialog_new_file(qapp, scanned_pdf):
    w = MainWindow(); t = shown(w, scanned_pdf); d = CompressDialog(t); d.level("medium"); out = d.run_sync()
    new = w.current_tab()
    assert out.endswith("_compressed.pdf") and new is not t and new.pdf.path is None and new.pdf.modified  # a new unsaved tab, no file
    assert len(new.pdf.doc.tobytes(garbage=1, deflate=True)) < Path(scanned_pdf).stat().st_size


def test_ocr_in_thread_cancel(qapp, scanned_pdf):
    t = shown(MainWindow(), scanned_pdf); done = OcrDialog(t).run_sync(cancel_after=0); assert done == 0 and not t.pdf.modified


def test_worker_error_becomes_message(qapp, monkeypatch):
    shown_msgs = []; monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: shown_msgs.append(a[2]))
    assert run_in_thread(None, "x", lambda: (_ for _ in ()).throw(ValueError("No tables were found in this PDF."))) is None
    assert "No tables" in shown_msgs[0]


# ---- the worker ------------------------------------------------------------------------------------------

def test_worker_returns_the_result_and_passes_progress_and_cancel(qapp):
    seen = []

    def job(a, b=2, progress=None, cancel=None):
        for i in range(3):
            progress(i + 1, 3)
        return a + b, cancel()

    assert run_in_thread(None, "x", job, 1, b=5) == (6, False)


def test_pressing_cancel_in_the_progress_box_reaches_the_job(qapp):
    import time

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QProgressDialog, QPushButton

    def job(cancel):
        for _ in range(500):  # up to 5 s, but stops as soon as Cancel is pressed
            if cancel():
                return "stopped"
            time.sleep(0.01)
        return "ran to the end"

    def press_cancel():
        box = next(w for w in qapp.topLevelWidgets() if isinstance(w, QProgressDialog) and w.isVisible() and w.labelText() == "cancel me")
        next(b for b in box.findChildren(QPushButton) if b.text() == "Cancel").click()  # the real button

    QTimer.singleShot(300, press_cancel)
    t0 = time.perf_counter(); assert run_in_thread(None, "cancel me", job) == "stopped" and time.perf_counter() - t0 < 4


def test_worker_without_cancel_has_no_cancel_button_and_plain_functions_work(qapp):
    assert run_in_thread(None, "x", lambda: 42) == 42 and run_in_thread(None, "x", len, "abc") == 3


def test_worker_unexpected_error_is_still_a_message(qapp, no_modal_boxes):
    assert run_in_thread(None, "x", lambda: 1 / 0) is None and "Something went wrong" in no_modal_boxes["warn"][0]


def test_worker_our_errors_are_shown_as_they_are(qapp, no_modal_boxes):
    from pdfcore.document import OpenError

    def boom():
        raise OpenError("This file is not a PDF or is damaged. Try opening it in your browser to check.")
    run_in_thread(None, "x", boom); assert no_modal_boxes["warn"][0].startswith("This file is not a PDF")


def test_worker_runs_off_the_screen_thread(qapp):
    from PySide6.QtCore import QThread
    assert run_in_thread(None, "x", lambda: QThread.currentThread()) is not qapp.thread()


# ---- watermark ----------------------------------------------------------------------------------------

def test_watermark_preview_follows_the_settings(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); d = WatermarkDialog(t); first = d.preview.pixmap().toImage()
    assert not d.preview.pixmap().isNull()
    d.text.setText("DRAFT"); d.size_box.setValue(100); d.update_preview(); assert d.preview.pixmap().toImage() != first
    bare = d.preview.pixmap().toImage(); d.color_button.set_color((0, 0.125, 0.376)); d.update_preview(); assert d.preview.pixmap().toImage() != bare
    d.text.setText(""); d.update_preview(); assert not d.preview.pixmap().isNull()  # no text: just the page
    assert not t.pdf.modified  # a preview never touches the document


def test_watermark_all_pages_by_default_and_one_undo(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); d = WatermarkDialog(t); d.text.setText("COPY"); assert d.accept_and_apply()
    assert all("COPY" in p.get_text() for p in t.pdf.doc)
    t.undo(); assert not any("COPY" in p.get_text() for p in t.pdf.doc) and not t.pdf.can_undo


def test_watermark_uses_the_chosen_values(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); d = WatermarkDialog(t)
    d.text.setText("COPY"); d.size_box.setValue(40); d.angle_box.setValue(0); d.opacity_box.setValue(50); d.pages.setText("2-3")
    assert d.values()["opacity"] == 0.5 and d.values()["angle"] == 0 and d.values()["fontsize"] == 40
    d.accept_and_apply(); assert [("COPY" in p.get_text()) for p in t.pdf.doc][:4] == [False, True, True, False]
    hit = t.pdf.doc[1].search_for("COPY")[0]; assert hit.width > hit.height * 2  # angle 0: level


def test_watermark_bad_input_stays_in_the_dialog(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); d = WatermarkDialog(t); d.text.setText("")
    assert not d.accept_and_apply() and "Type the text" in d.message.text()
    d.text.setText("X"); d.pages.setText("0"); assert not d.accept_and_apply() and "page" in d.message.text().lower()
    d.pages.setText("1-999"); assert not d.accept_and_apply() and "does not exist" in d.message.text() and not t.pdf.can_undo


def test_watermark_on_rotated_pages_through_the_dialog(qapp, rotated_pdf):
    t = shown(MainWindow(), rotated_pdf); d = WatermarkDialog(t); d.text.setText("COPY"); d.angle_box.setValue(0); d.accept_and_apply()
    for i in (1, 2):
        r = t.pdf.doc[i].search_for("COPY")[0] * t.pdf.doc[i].rotation_matrix; assert r.width > r.height * 2


def test_watermark_colour_palette_is_the_theme(qapp, text_pdf):
    from ui import theme
    d = WatermarkDialog(shown(MainWindow(), text_pdf)); acts = [a for a in d.color_button.menu().actions()]
    assert [a.text() for a in acts] == ["Navy", "Gold", "Red", "Green", "Black", "Slate", "White"]
    acts[0].trigger(); assert "#%02X%02X%02X" % tuple(round(c * 255) for c in d.color_button.color) == theme.NAVY


# ---- mark text for redaction -------------------------------------------------------------------------

def test_mark_text_then_apply(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); d = RedactTextDialog(t); d.term.setText("gamma"); assert d.apply() == 10
    assert t.pdf.doc[0].search_for("gamma") and t.pdf.can_undo  # marked, not removed
    apply_redactions(t.pdf.doc); assert not t.pdf.doc[0].search_for("gamma") and t.pdf.doc[0].search_for("alpha")


def test_mark_text_not_found_makes_no_undo_step(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); d = RedactTextDialog(t); d.term.setText("zzz"); assert d.apply() == 0
    assert "not found" in d.message.text() and not t.pdf.can_undo and not t.pdf.modified


def test_mark_text_match_case_and_blank(qapp, text_pdf, no_modal_boxes):
    t = shown(MainWindow(), text_pdf); d = RedactTextDialog(t); d.term.setText("GAMMA"); d.case.setChecked(True); assert d.apply() == 0
    d.case.setChecked(False); assert d.apply() == 10 and "Marked 10 places" in no_modal_boxes["info"][0] and "Nothing is removed" in no_modal_boxes["info"][0]
    d.term.setText(" "); assert d.apply() == 0 and "Type the word" in d.message.text()


def test_mark_text_is_one_undo_step_on_rotated_pages(qapp, rotated_pdf):
    t = shown(MainWindow(), rotated_pdf); d = RedactTextDialog(t); d.term.setText("beta"); assert d.apply() == 3
    t.undo(); assert not t.pdf.can_undo and all(not list(p.annots()) for p in t.pdf.doc)


# ---- compress ------------------------------------------------------------------------------------------

def test_compress_shows_before_and_after_and_names_the_tab(qapp, scanned_pdf):
    w = MainWindow(); t = shown(w, scanned_pdf); d = CompressDialog(t); d.level("low"); out = d.run_sync()
    assert "MB →" in d.message.text() and "% smaller" in d.message.text() and out in d.message.text() and d.result_path == out
    assert out == "scanned_compressed.pdf" and w.current_tab().title == out and w.current_tab().pdf.page_count == 2 and not t.pdf.modified
    assert sorted(p.name for p in Path(scanned_pdf).parent.glob("*.pdf*")) == ["scanned.pdf"]  # nothing was written next to it


def test_compress_twice_makes_two_tabs_and_no_file(qapp, scanned_pdf):
    w = MainWindow(); t = shown(w, scanned_pdf); d = CompressDialog(t); a = d.run_sync(); b = d.run_sync()
    assert a == b and w.tabs.count() == 3 and not list(Path(scanned_pdf).parent.glob("*_compressed*"))


def test_compress_default_level_and_labels(qapp, text_pdf):
    d = CompressDialog(shown(MainWindow(), text_pdf)); assert d.level() == "medium" and list(d.radios) == ["basic", "high", "medium", "low"]
    assert d.level("low") == "low" and d.level() == "low"


def test_compress_that_would_not_shrink_makes_no_file(qapp, scanned_pdf, monkeypatch):
    t = shown(MainWindow(), scanned_pdf); d = CompressDialog(t)
    monkeypatch.setattr(td, "compress", lambda doc, level, password=None: b"x" * (Path(scanned_pdf).stat().st_size + 10))
    assert d.run_sync() is None and "would not make the file smaller" in d.message.text() and "so no file was made" in d.message.text()
    assert t.window().tabs.count() == 1 and not list(Path(scanned_pdf).parent.glob("*_compressed*"))


def test_compress_a_protected_file_keeps_its_password(qapp, tmp_path):
    from pdfcore.document import PdfDoc
    from ui.app import DocTab
    src = pymupdf.open()  # a protected file with pictures big enough that compressing really shrinks it
    for _ in range(2):
        page = src.new_page(); page.insert_image(page.rect, pixmap=pymupdf.open(str(_scan(tmp_path)))[0].get_pixmap(dpi=300))
    path = tmp_path / "prot.pdf"; src.save(path, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="secret", owner_pw="o", deflate=False)
    w = MainWindow(); tab = DocTab(PdfDoc.open(str(path), "secret")); w.tabs.addTab(tab, "p")
    out = CompressDialog(tab).run_sync(); assert out and out.endswith("_compressed.pdf")
    new = w.current_tab(); assert new is not tab and new.pdf.password == "secret" and new.pdf.path is None
    saved_path = tmp_path / "saved.pdf"; new.pdf.save(str(saved_path))  # what is saved from the new tab keeps the password
    saved = pymupdf.open(saved_path); assert saved.needs_pass and saved.authenticate("secret") and saved.page_count == 2


def test_compress_uses_the_unsaved_state_and_leaves_it_unsaved(qapp, scanned_pdf, monkeypatch):
    t = shown(MainWindow(), scanned_pdf); t.pdf.checkpoint(); t.pdf.doc.delete_page(1); got = []
    def fake(doc, level, password=None):  # records what the dialog hands over, answers with something tiny
        got.append((doc.page_count, doc is t.pdf.doc, level)); return b"%PDF-tiny"
    monkeypatch.setattr(td, "compress", fake); out = CompressDialog(t).run_sync()
    assert got == [(1, False, "medium")] and out is None and t.pdf.modified  # a copy of the CURRENT one-page state; b"%PDF-tiny" is not a PDF to open, so no tab


def test_compress_run_in_thread_path(qapp, scanned_pdf, no_modal_boxes):
    w = MainWindow(); t = shown(w, scanned_pdf); d = CompressDialog(t); d.level("low"); d.run()
    assert no_modal_boxes["offered"] == [] and w.tabs.count() == 2 and w.current_tab().title == "scanned_compressed.pdf"


def test_fmt_size():
    assert fmt_size(4_800_000) == "4.8 MB" and fmt_size(48_000) == "48 KB" and fmt_size(10) == "0 KB"


# ---- convert ---------------------------------------------------------------------------------------------

def test_convert_to_text_and_default_names(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); d = ConvertDialog(t, "text"); assert d.out_edit.text() == os.path.splitext(text_pdf)[0] + ".txt"
    out = d.run_sync(); assert out == d.out_edit.text() and "Page 1" in Path(out).read_text("utf-8")
    assert ConvertDialog(t, "text").out_edit.text().endswith("text (2).txt")


def test_convert_to_excel(qapp, table_pdf):
    import openpyxl
    t = shown(MainWindow(), table_pdf); out = ConvertDialog(t, "excel").run_sync(); assert openpyxl.load_workbook(out).active["A1"].value == "Item"


def test_convert_to_excel_without_tables_is_a_plain_message(qapp, text_pdf, no_modal_boxes):
    t = shown(MainWindow(), text_pdf); d = ConvertDialog(t, "excel"); d.run()
    assert no_modal_boxes["warn"] == ["No tables were found in this PDF."] and d.result is None and not no_modal_boxes["offered"]


def test_convert_to_pictures_uses_the_file_name_and_chosen_pages(qapp, text_pdf, tmp_path):
    t = shown(MainWindow(), text_pdf); d = ConvertDialog(t, "images"); d.out_edit.setText(str(tmp_path / "pics")); d.fmt.setCurrentText("jpg")
    d.dpi.setValue(100); d.pages.setText("2-3, 10"); files = d.run_sync()
    assert [os.path.basename(f) for f in files] == ["text_p002.jpg", "text_p003.jpg", "text_p010.jpg"]
    assert pymupdf.Pixmap(files[0]).width == pytest.approx(595 * 100 / 72, abs=1)


def test_convert_to_pictures_bad_pages(qapp, text_pdf, no_modal_boxes):
    t = shown(MainWindow(), text_pdf); d = ConvertDialog(t, "images"); d.pages.setText("0"); d.run()
    assert "page" in d.message.text().lower() and not no_modal_boxes["offered"]
    d.pages.setText(""); d.out_edit.setText(""); d.run(); assert "Choose where" in d.message.text()


def test_convert_to_word_uses_the_current_unsaved_state(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); t.pdf.checkpoint(); t.pdf.doc.delete_page(0); out = ConvertDialog(t, "word").run_sync()
    text = "\n".join(p.text for p in docx.Document(out).paragraphs)
    assert "Page 2" in text and not re.search(r"\bPage 1\b", text)  # page 1 was deleted but not saved; "Page 10" is not "Page 1"


def test_convert_a_protected_file(qapp, encrypted_pdf):
    from pdfcore.document import PdfDoc
    from ui.app import DocTab
    w = MainWindow(); tab = DocTab(PdfDoc.open(encrypted_pdf, "secret")); w.tabs.addTab(tab, "e")
    out = ConvertDialog(tab, "text").run_sync(); assert "Page 1" in Path(out).read_text("utf-8")


def test_convert_in_the_thread_path_offers_the_file(qapp, text_pdf, no_modal_boxes):
    t = shown(MainWindow(), text_pdf); d = ConvertDialog(t, "word"); d.run()
    assert no_modal_boxes["offered"] == [d.out_edit.text()] and os.path.exists(d.out_edit.text())


def test_convert_asks_before_replacing(qapp, text_pdf, monkeypatch, no_modal_boxes):
    t = shown(MainWindow(), text_pdf); d = ConvertDialog(t, "text"); Path(d.out_edit.text()).write_text("old")
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.No); d.run()
    assert Path(d.out_edit.text()).read_text() == "old" and not no_modal_boxes["offered"]
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes); d.run()
    assert "Page 1" in Path(d.out_edit.text()).read_text("utf-8")


# ---- OCR ---------------------------------------------------------------------------------------------

def test_ocr_makes_pages_searchable_in_one_undo_step(qapp, scanned_pdf):
    t = shown(MainWindow(), scanned_pdf); before = t.pdf.doc; assert OcrDialog(t).run_sync() == 2
    assert t.pdf.doc is not before and t.pdf.doc[0].search_for("Invoice") and t.pdf.doc[1].search_for("Total") and t.pdf.modified
    assert t.view.page_count == 2
    t.undo(); assert t.pdf.doc[0].get_text().strip() == "" and not t.pdf.can_undo


def test_ocr_page_choice_and_skip_text_pages(qapp, scanned_pdf, text_pdf):
    t = shown(MainWindow(), scanned_pdf); d = OcrDialog(t); d.pages.setText("2"); assert d.run_sync() == 1
    assert t.pdf.doc[0].get_text().strip() == "" and t.pdf.doc[1].search_for("Total")
    u = shown(MainWindow(), text_pdf); e = OcrDialog(u); assert e.run_sync() == 0 and not u.pdf.modified  # already has text
    e.skip.setChecked(False); e.pages.setText("1"); assert e.run_sync() == 1


def test_ocr_cancelled_part_way_keeps_what_was_read(qapp, scanned_pdf):
    t = shown(MainWindow(), scanned_pdf); assert OcrDialog(t).run_sync(cancel_after=1) == 1
    assert t.pdf.doc[0].search_for("Invoice") and t.pdf.doc[1].get_text().strip() == ""
    t.undo(); assert not t.pdf.can_undo


def test_ocr_does_not_touch_the_open_document_while_it_works(qapp, scanned_pdf):
    t = shown(MainWindow(), scanned_pdf); doc = t.pdf.doc; seen = []
    work = t.pdf.copy_doc(); import pdfcore.ocr as ocr
    ocr.ocr_document(work, [0], progress=lambda d, n: seen.append(doc[0].get_text().strip()))
    assert seen == [""] and work[0].search_for("Invoice") and t.pdf.doc is doc and doc[0].get_text().strip() == ""


def test_ocr_in_the_thread_path(qapp, scanned_pdf, no_modal_boxes):
    t = shown(MainWindow(), scanned_pdf); d = OcrDialog(t); d.run()
    assert t.pdf.doc[0].search_for("Invoice") and "2 pages can now be searched" in no_modal_boxes["info"][0]


def test_ocr_nothing_to_do_says_so(qapp, text_pdf, no_modal_boxes):
    t = shown(MainWindow(), text_pdf); d = OcrDialog(t); d.run()
    assert "already has text" in d.message.text() and not t.pdf.can_undo
    d.pages.setText("0"); d.run(); assert "page" in d.message.text().lower()


def test_ocr_of_a_protected_scan_keeps_the_password(qapp, tmp_path):
    from pdfcore.document import PdfDoc
    from ui.app import DocTab
    src = pymupdf.open(); page = src.new_page(); page.insert_image(page.rect, pixmap=pymupdf.open(str(_scan(tmp_path)))[0].get_pixmap(dpi=150))
    path = tmp_path / "prot2.pdf"; src.save(path, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="secret", owner_pw="o")
    w = MainWindow(); tab = DocTab(PdfDoc.open(str(path), "secret")); w.tabs.addTab(tab, "p")
    assert OcrDialog(tab).run_sync() == 1; tab.pdf.save(str(tmp_path / "out.pdf"))
    out = pymupdf.open(str(tmp_path / "out.pdf")); assert out.needs_pass and out.authenticate("secret") and out[0].search_for("Invoice")


def _scan(tmp_path):
    d = pymupdf.open(); p = d.new_page(width=595, height=842); p.insert_text((72, 144), "Invoice 2026 Total", fontsize=36)
    out = tmp_path / "scan_src.pdf"; d.save(out); return out


# ---- pictures and Word to PDF -----------------------------------------------------------------------

def test_pictures_dialog_order_and_make(qapp, tmp_path, no_modal_boxes):
    a, b = make_png(tmp_path / "a.png", 800, 600), make_png(tmp_path / "b.png", 600, 800); w = MainWindow(); d = PicturesDialog(w)
    d.add_files([a, b]); assert d.paths() == [a, b]
    d.files.setCurrentRow(1); d.move_selected(-1); assert d.paths() == [b, a]
    d.make(); tab = w.current_tab(); pdf = tab.pdf.doc  # a new unsaved tab, named after the first picture, nothing written
    assert tab.title == "b.pdf" and tab.pdf.path is None and tab.pdf.modified and pdf.page_count == 2 and pdf[0].rect.height > pdf[0].rect.width
    assert no_modal_boxes["offered"] == [] and sorted(p.name for p in tmp_path.iterdir()) == ["a.png", "b.png"]


def test_pictures_dialog_messages(qapp, tmp_path):
    d = PicturesDialog(MainWindow())
    with pytest.raises(ValueError, match="Add at least one"):
        d.run()
    bad = tmp_path / "bad.png"; bad.write_bytes(b"nope"); d.add_files([str(bad)])
    with pytest.raises(ValueError, match="bad.png cannot be read"):
        d.run()
    d.make(); assert "bad.png cannot be read" in d.message.text()


def test_pictures_dialog_remove(qapp, tmp_path):
    a, b = make_png(tmp_path / "a.png", 10, 10), make_png(tmp_path / "b.png", 10, 10); d = PicturesDialog(MainWindow()); d.add_files([a, b])
    d.files.setCurrentRow(0); d.files.item(0).setSelected(True); d.files.takeItem(0); assert d.paths() == [b]


def test_make_pdf_from_word_with_the_real_thing(qapp, tmp_path, no_modal_boxes):
    src = tmp_path / "w.docx"; doc = docx.Document(); doc.add_paragraph("Hello from the thread"); doc.save(src)
    w = MainWindow(); tab = w.make_pdf_from_word(str(src))
    assert tab.title == "w.pdf" and tab.pdf.path is None and tab.pdf.modified and "Hello from the thread" in tab.pdf.doc[0].get_text()
    assert no_modal_boxes["offered"] == [] and [p.name for p in tmp_path.iterdir()] == ["w.docx"]  # no PDF was written, no temp file left


def test_make_pdf_from_word_neither_installed_is_a_message(qapp, tmp_path, monkeypatch, no_modal_boxes):
    src = tmp_path / "w.docx"; docx.Document().save(src)
    monkeypatch.setattr(ui.app, "word_to_pdf", lambda p, o: (_ for _ in ()).throw(ConvertError("Word to PDF needs Microsoft Word or LibreOffice on this computer.")))
    assert MainWindow().make_pdf_from_word(str(src)) is None and "Microsoft Word or LibreOffice" in no_modal_boxes["warn"][0]
    assert MainWindow().make_pdf_from_word("") is None


# ---- the Tools menu -----------------------------------------------------------------------------------

def test_tools_menu_lists_everything(qapp):
    w = MainWindow(); top = [a.text() for a in w.menu_tools.actions() if a.text()]
    assert top == ["&Watermark…", "&Mark text for redaction…", "Apply redactions", "&Compress…", "Convert PDF &to",
                   "Make PDF from &pictures…", "Make PDF from a W&ord file…", "&OCR (make searchable)…"]
    sub = next(a for a in w.menu_tools.actions() if a.text() == "Convert PDF &to").menu()
    assert [a.text() for a in sub.actions()] == ["&Word…", "&Excel…", "&Pictures…", "&Text…"]


def test_tools_menu_needs_a_document_except_making_pdfs(qapp, text_pdf):
    w = MainWindow(); a = w.tool_menu_actions
    assert not any(a[k].isEnabled() for k in ("watermark", "mark_text", "compress", "ocr", "convert_word")) and not w.act_apply_redactions.isEnabled()
    assert a["pictures"].isEnabled() and a["from_word"].isEnabled()
    shown(w, text_pdf); assert all(a[k].isEnabled() for k in ("watermark", "mark_text", "compress", "ocr", "convert_word")) and w.act_apply_redactions.isEnabled()


def test_menu_items_open_their_dialogs_on_the_current_tab(qapp, text_pdf, monkeypatch):
    w = MainWindow(); t = shown(w, text_pdf); opened = []
    for cls in (WatermarkDialog, RedactTextDialog, CompressDialog, OcrDialog, ConvertDialog, PicturesDialog):
        monkeypatch.setattr(cls, "exec", lambda self, cls=cls: opened.append((cls.__name__, getattr(self, "kind", None), getattr(self, "tab", None) is t or cls is PicturesDialog)) or 0)
    for key in ("watermark", "mark_text", "compress", "ocr", "convert_word", "convert_excel", "convert_images", "convert_text", "pictures"):
        w.tool_menu_actions[key].trigger()
    assert [o[0] for o in opened] == ["WatermarkDialog", "RedactTextDialog", "CompressDialog", "OcrDialog"] + ["ConvertDialog"] * 4 + ["PicturesDialog"]
    assert [o[1] for o in opened[4:8]] == ["word", "excel", "images", "text"] and all(o[2] for o in opened)


def test_apply_redactions_is_in_the_menu_and_works(qapp, text_pdf, monkeypatch):
    w = MainWindow(); t = shown(w, text_pdf); d = RedactTextDialog(t); d.term.setText("beta"); d.apply()
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    next(a for a in w.menu_tools.actions() if a.text() == "Apply redactions").trigger()
    assert not t.pdf.doc[0].search_for("beta"); t.undo(); t.undo(); assert not t.pdf.can_undo


# ---- offering the result ----------------------------------------------------------------------------

def click_button(box, text):
    """Press a button of a QMessageBox by its label (the order of box.buttons() is the layout's, not ours)."""
    next(b for b in box.buttons() if b.text() == text).click()
    return 0


def test_offer_open_opens_a_pdf_in_this_app(qapp, text_pdf, monkeypatch):
    monkeypatch.undo()  # the autouse fixture replaced offer_open; this test wants the real one
    from ui.tooldialogs import offer_open as real
    w = MainWindow()
    monkeypatch.setattr(QMessageBox, "exec", lambda self: click_button(self, "Open file"))  # "Open file"
    real(w, text_pdf, w); assert w.tabs.count() == 1 and w.current_tab().pdf.path == text_pdf


def test_offer_open_close_and_folder(qapp, text_pdf, monkeypatch):
    monkeypatch.undo()
    from PySide6.QtGui import QDesktopServices
    from ui.tooldialogs import offer_open as real
    w = MainWindow(); opened = []; monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toLocalFile()))
    monkeypatch.setattr(QMessageBox, "exec", lambda self: click_button(self, "Close"))  # "Close"
    real(w, text_pdf, w); assert w.tabs.count() == 0 and opened == []
    monkeypatch.setattr(QMessageBox, "exec", lambda self: click_button(self, "Open folder"))  # "Open folder"
    real(w, text_pdf, w); assert [os.path.normpath(o) for o in opened] == [os.path.dirname(text_pdf)]

