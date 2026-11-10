"""Task 34: text marks made by other programs (Foxit, Acrobat) keep their look when read, edited and changed."""
import re

import pymupdf
import pytest
from helpers import ap_bytes, foxit_mark
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from uihelpers import double_click, shown, type_and_commit

from pdfcore import marks, textfont
from pdfcore.marks import set_mark_text, set_text_style, text_style
from ui.app import MainWindow


def page_with(**kw):
    doc = pymupdf.open()
    page = doc.new_page(width=609, height=1001)
    return doc, page, foxit_mark(page, (100, 100, 300, 118), **kw)


# ---- reading ----------------------------------------------------------------------------------------------

def test_a_foxit_typewriter_mark_reads_as_courier_new_9_5_bold_red():
    _, _, a = page_with()
    st = text_style(a)
    assert (st["font"], st["bold"], st["italic"], st["underline"], st["fontsize"], st["color"], st["align"], st["width"], st["fill"]) == (
        "Courier New", True, False, False, 9.5, (1.0, 0.0, 0.0), 0, 0, None)


@pytest.mark.parametrize("name,expect", [
    ("Courier New", ("Courier New", False, False)), ("CourierNew", ("Courier New", False, False)), ("CourierNewPSMT", ("Courier New", False, False)),
    ("Courier", ("Courier New", False, False)), ("Cour", ("Courier New", False, False)), ("Courier#20New", ("Courier New", False, False)),
    ("CourierNewPS-BoldMT", ("Courier New", True, False)), ("CourierNew,BoldItalic", ("Courier New", True, True)),
    ("Arial", ("Arial", False, False)), ("ArialMT", ("Arial", False, False)), ("Helvetica", ("Arial", False, False)), ("Helv", ("Arial", False, False)),
    ("Arial-BoldMT", ("Arial", True, False)), ("Helvetica-Oblique", ("Arial", False, True)), ("Arial,Italic", ("Arial", False, True)),
    ("Times New Roman", ("Times New Roman", False, False)), ("TimesNewRomanPSMT", ("Times New Roman", False, False)),
    ("Times", ("Times New Roman", False, False)), ("TiRo", ("Times New Roman", False, False)), ("Times-Bold", ("Times New Roman", True, False)),
    ("TimesNewRoman,Bold", ("Times New Roman", True, False)),
    ("Calibri", ("Arial", False, False)),  # a font we do not draw: the closest of the three
])
def test_font_names_map_to_the_three_families_with_their_styles(name, expect):
    assert marks.family_from_name(name) == expect


def test_acrobat_style_mark_with_only_a_da_reads_as_arial_blue():
    doc = pymupdf.open()
    page = doc.new_page()
    a = page.add_freetext_annot((50, 50, 250, 80), "Acrobat text", fontsize=12, fontname="helv", text_color=(0, 0, 1))
    doc.xref_set_key(a.xref, "DA", "(0 0 1 rg /Helv 12 Tf)")
    st = text_style(a)
    assert (st["font"], st["bold"], st["fontsize"], st["color"]) == ("Arial", False, 12, (0.0, 0.0, 1.0))


def test_order_is_rc_then_ds_then_da():
    doc, page, a = page_with()
    doc.xref_set_key(a.xref, "RC", '(<body><p><span style="font-size:11pt;font-weight:normal;font-style:italic;color:#0000FF;'
                                   'text-decoration:underline;text-align:right;font-family:Times New Roman">x</span></p></body>)')
    st = text_style(a)
    assert (st["font"], st["bold"], st["italic"], st["underline"], st["fontsize"], st["color"], st["align"]) == (
        "Times New Roman", False, True, True, 11, (0.0, 0.0, 1.0), 2)
    doc.xref_set_key(a.xref, "RC", "null")  # no RC: the DS speaks
    st = text_style(a)
    assert (st["font"], st["bold"], st["fontsize"], st["color"]) == ("Courier New", False, 9.5, (1.0, 0.0, 0.0))  # this DS has no bold word
    doc.xref_set_key(a.xref, "DS", "null")  # no DS either: the DA (font and size; no colour means black)
    st = text_style(a)
    assert (st["font"], st["fontsize"], st["color"]) == ("Courier New", 9.5, (0.0, 0.0, 0.0))


def test_more_than_one_span_uses_the_first():
    doc, page, a = page_with()
    doc.xref_set_key(a.xref, "RC", '(<body><p><span style="font-weight:bold;font-size:9.5pt">one</span>'
                                   '<span style="font-weight:normal;font-size:20pt"> two</span></p></body>)')
    st = text_style(a)
    assert st["bold"] is True and st["fontsize"] == 9.5


def test_a_pahina_mark_still_reads_by_its_own_keys(qapp):
    doc = pymupdf.open()
    page = doc.new_page()
    a = marks.add_box(page, (50, 50, 300, 120), "Mine", 14, (0, 0, 0.5), 1, "Times New Roman", (1, 1, 0.8), 1, bold=True, italic=True, underline=True)
    st = text_style(a)
    assert (st["font"], st["bold"], st["italic"], st["underline"], st["fontsize"], st["align"], st["width"]) == ("Times New Roman", True, True, True, 14, 1, 1)


# ---- untouched marks stay as they are --------------------------------------------------------------------

def test_reading_and_saving_never_redraws_an_untouched_mark():
    doc, page, a = page_with()
    before = ap_bytes(doc, a.xref)
    text_style(a)
    marks.mark_box(page, a)
    marks.mark_at(page, (150, 110))
    copy = pymupdf.open("pdf", doc.tobytes(garbage=1, deflate=True))
    b = list(copy[0].annots())[0]
    assert ap_bytes(copy, b.xref) == before and copy.xref_get_key(b.xref, "DS")[1].startswith("font: 'Courier New'")  # appearance and keys as they were


# ---- changes keep the look, and /RC and /DS follow ---------------------------------------------------------

def spans(doc, xref):
    rc = doc.xref_get_key(xref, "RC")[1]
    return rc, dict(p.split(":", 1) for p in re.search(r'<span style="([^"]*)"', rc).group(1).split(";") if p)


def test_changing_the_text_keeps_courier_new_bold_red_and_rewrites_rc_and_ds():
    doc, page, a = page_with()
    set_mark_text(a, "Time Out 5:00 PM")
    st = text_style(a)
    assert (st["font"], st["bold"], st["fontsize"], st["color"]) == ("Courier New", True, 9.5, (1.0, 0.0, 0.0))
    rc, sp = spans(doc, a.xref)
    assert "Time Out 5:00 PM" in rc and "Time In" not in rc and sp["font-weight"] == "bold" and sp["color"].lower() == "#ff0000" and sp["font-size"] == "9.5pt"
    assert "Courier New" in sp["font-family"]
    ds = doc.xref_get_key(a.xref, "DS")[1]
    assert "Courier New" in ds and "9.50pt" in ds and "#FF0000" in ds.upper() and "bold" in ds
    assert doc.xref_get_key(a.xref, "IT")[1] == "/FreeTextTypewriter"  # still a typewriter mark
    assert textfont.family_of(a) == "Courier New" and textfont.flag(a, "bold")


def test_b_i_u_toggle_on_a_foxit_mark_and_rc_follows():
    doc, page, a = page_with()
    set_text_style(a, bold=False)
    assert text_style(a)["bold"] is False and spans(doc, a.xref)[1]["font-weight"] == "normal"
    set_text_style(a, italic=True)
    assert text_style(a)["italic"] is True and spans(doc, a.xref)[1]["font-style"] == "italic"
    set_text_style(a, underline=True)
    assert text_style(a)["underline"] is True and "underline" in spans(doc, a.xref)[1]["text-decoration"]
    st = text_style(a)
    assert (st["font"], st["fontsize"], st["color"]) == ("Courier New", 9.5, (1.0, 0.0, 0.0))  # nothing else moved
    set_text_style(a, font="Arial", color=(0, 0, 1), fontsize=12, align=1)
    rc, sp = spans(doc, a.xref)
    assert "Arial" in sp["font-family"] and sp["color"].lower() == "#0000ff" and sp["font-size"] == "12pt" and sp["text-align"] == "center"


def test_a_peso_sign_and_a_line_break_survive_in_rc():
    doc, page, a = page_with()
    set_mark_text(a, "₱1,250.00 & <ok>\nsecond line")
    rc, _ = spans(doc, a.xref)
    assert "&amp;" in rc and "&lt;ok&gt;" in rc and "₱" in rc and rc.count("<p") == 2
    copy = pymupdf.open("pdf", doc.tobytes())
    b = list(copy[0].annots())[0]
    assert "₱1,250.00 &amp; &lt;ok&gt;" in copy.xref_get_key(b.xref, "RC")[1] and b.info["content"].startswith("₱1,250.00")


def test_a_pahina_mark_also_writes_rc_and_ds_on_every_change(qapp):
    doc = pymupdf.open()
    page = doc.new_page()
    a = marks.add_text(page, (60, 100), "Mine", 12, (0, 0, 0), 0, "Arial")
    rc, sp = spans(doc, a.xref)
    assert "Mine" in rc and sp["font-weight"] == "normal"
    set_text_style(a, bold=True)
    assert spans(doc, a.xref)[1]["font-weight"] == "bold"
    set_mark_text(a, "Changed")
    assert "Changed" in spans(doc, a.xref)[0] and "Arial" in doc.xref_get_key(a.xref, "DS")[1]


def test_moving_a_foxit_mark_keeps_its_look():
    doc, page, a = page_with()
    marks.move_mark(page, a, pymupdf.Rect(120, 140, 320, 158))
    st = text_style(a)
    assert (st["font"], st["bold"], st["color"]) == ("Courier New", True, (1.0, 0.0, 0.0))
    assert doc.xref_get_key(a.xref, "IT")[1] == "/FreeTextTypewriter"


def test_the_redrawn_foxit_mark_is_red_bold_courier_new_on_the_page():
    doc, page, a = page_with()
    set_mark_text(a, "REDRAWN")
    pix = page.get_pixmap(dpi=144, clip=pymupdf.Rect(95, 95, 305, 125), alpha=False)
    px = [pix.pixel(x, y) for x in range(pix.width) for y in range(pix.height)]
    reds = [p for p in px if p[0] > 200 and p[1] < 80 and p[2] < 80]
    assert len(reds) > 100  # the ink is red
    assert sum(1 for p in px if sum(p) < 150) < 20  # and none of it is black
    base = [doc.xref_get_key(x, "BaseFont")[1] for x in range(1, doc.xref_length()) if doc.xref_get_key(x, "BaseFont")[0] != "null"]
    assert any(b.startswith("/PAHINA") and "Courier" in b and "Bold" in b for b in base), base


# ---- in the editor ---------------------------------------------------------------------------------------

_KEEP = []


def first_mark(t):
    _KEEP.append(t.pdf.doc[0])  # PyMuPDF frees a mark with its page
    return list(_KEEP[-1].annots())[0]


def foxit_file(tmp_path, **kw):
    doc, page, a = page_with(**kw)
    path = tmp_path / "foxit.pdf"
    doc.save(path)
    return str(path)


def test_double_click_edit_shows_courier_new_bold_red_and_commit_keeps_it(qapp, tmp_path):
    w = MainWindow()
    t = shown(w, foxit_file(tmp_path))
    double_click(t, 0, (150, 109))
    ed = t.view.editor
    assert ed is not None and ed.font().family() == "Courier New" and ed.font().bold() and not ed.font().italic()
    assert "#ff0000" in ed.styleSheet().lower() and ed.font().pixelSize() in (9, 10)
    t.view.editor.moveCursor(t.view.editor.textCursor().MoveOperation.End)  # (a double-click puts the cursor at the clicked letter)
    type_and_commit(t, " today")
    mark = first_mark(t)
    st = text_style(mark)
    assert (st["font"], st["bold"], st["fontsize"], st["color"]) == ("Courier New", True, 9.5, (1.0, 0.0, 0.0))
    assert mark.info["content"].endswith("today") and "today" in spans(t.pdf.doc, mark.xref)[0]


def test_opening_and_leaving_the_editor_does_not_touch_the_mark(qapp, tmp_path):
    w = MainWindow()
    t = shown(w, foxit_file(tmp_path))
    mark = first_mark(t)
    before = ap_bytes(t.pdf.doc, mark.xref)
    double_click(t, 0, (150, 109))
    QTest.keyClick(t.view.editor, Qt.Key_Escape)
    mark = first_mark(t)
    assert ap_bytes(t.pdf.doc, mark.xref) == before and not t.pdf.can_undo
    double_click(t, 0, (150, 109))
    type_and_commit(t, "")  # commit with the text as it was: nothing changes either
    mark = first_mark(t)
    assert ap_bytes(t.pdf.doc, mark.xref) == before and not t.pdf.can_undo
