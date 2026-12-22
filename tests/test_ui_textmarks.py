"""Text marks edited like Foxit: select one, change font, size, colour, fill, alignment and border from the mark bar,
resize it by its handles (the text wraps), edit it in place. Real widgets and real mouse events throughout."""
import pymupdf
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from helpers import baked_lines, open_
from PySide6.QtWidgets import QApplication
from uihelpers import click, double_click, drag, shown, type_and_commit

from pdfcore.marks import add_box, add_callout, add_shape, add_text, mark_box, text_style
from ui.app import MainWindow
from ui.tools import BoxTool, CalloutTool, SelectTool, TypewriterTool

PESO = "₱1,250,000.00 Señor"
LONG = "Contract price ₱1,250,000.00 for Señor Juan, to be paid on delivery of the whole item"
_KEEP: list = []


@pytest.fixture(autouse=True)
def _hold_pages():
    yield
    _KEEP.clear()


def marks(t, page=0):
    _KEEP.append(t.pdf.doc[page])  # PyMuPDF frees a mark with its page
    return list(_KEEP[-1].annots())


def style(t, page=0):
    return text_style(marks(t, page)[0])


def selected_text_mark(path, page_no=0, **kw):
    """A window with one text box on the page, selected with a real click."""
    w = MainWindow(); t = shown(w, path); p = t.pdf.doc[page_no]
    add_box(p, (50, 300, 350, 380), kw.pop("text", "Hello there"), kw.pop("fontsize", 14), **kw); t.refresh()
    t.view.goto(page_no); click(t, page_no, (60, 340))
    assert isinstance(t.view.tool, SelectTool) and t.view.tool.selected() is not None
    return w, t


def bar(w):
    return w.mark_bar


# ---- the bar shows the selected mark ---------------------------------------------------------------------------

def test_the_bar_shows_the_selected_marks_values_and_the_defaults_again_after(qapp, text_pdf):
    w, t = selected_text_mark(text_pdf, fontsize=18, color=(0, 0, 0.5), width=2, font="Times New Roman", fill=(1, 1, 0.5), align=2)
    b = bar(w)
    assert (b.font_box.currentText(), b.size_box.value(), b.align_box.currentText(), b.width_box.value()) == ("Times New Roman", 18, "Right", 2.0)
    assert b.fill_button.icon().pixmap(16, 16).toImage().pixelColor(8, 8).name() == "#ffff80"
    assert all(x.isEnabled() for x in (b.font_box, b.size_box, b.fill_button, b.align_box))
    click(t, 0, (300, 700))  # empty page: nothing selected
    assert (b.font_box.currentText(), b.size_box.value(), b.align_box.currentText()) == ("Courier New", 12, "Left") and not b.fill_button.isVisible()  # no tool that draws: the control is gone


def test_a_shape_selected_shows_colour_and_width_and_no_text_controls(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); add_shape(t.pdf.doc[0], "rect", (50, 300), (150, 360), color=(0, 0, 1), width=3); t.refresh(); click(t, 0, (50, 330))
    b = bar(w); assert b.width_box.value() == 3 and not any(x.isEnabled() for x in (b.font_box, b.size_box, b.align_box))
    assert b.fill_button.isEnabled()  # a shape has a fill
    click(t, 0, (300, 700)); assert not any(x.isVisible() for x in (b.font_box, b.size_box, b.fill_button, b.align_box))


# ---- each bar value changes the mark, as one undo step -----------------------------------------------------------

def swatch_of(button, section, name):
    return next(x for x in button.menu().buttons(section) if x.toolTip() == name)


def one_step(t, before):
    """The change is exactly one undo step: after one undo the mark looks like `before`."""
    t.undo(); after_undo = style(t)
    assert all(after_undo[k] == pytest.approx(before[k]) if not isinstance(before[k], (str, type(None))) else after_undo[k] == before[k] for k in before)
    t.redo()


@pytest.mark.parametrize("what", ["font", "size", "colour", "fill", "no fill", "align", "border"])
@pytest.mark.parametrize("page_no", [0, 1])
def test_changing_the_bar_changes_the_selected_mark_and_undo_restores_it(qapp, text_pdf, rotated_pdf, what, page_no):
    w, t = selected_text_mark(text_pdf if page_no == 0 else rotated_pdf, page_no, fill=(0.9, 0.9, 0.9)); b = bar(w); before = style(t, page_no)
    if what == "font":
        b.font_box.setCurrentText("Courier New"); assert style(t, page_no)["font"] == "Courier New"
    elif what == "size":
        b.size_box.setValue(30); assert style(t, page_no)["fontsize"] == 30
    elif what == "colour":
        swatch_of(b.color_button, "theme", "Green").click(); assert style(t, page_no)["color"][1] > 0.4
    elif what == "fill":
        swatch_of(b.fill_button, "theme", "Gold").click(); assert style(t, page_no)["fill"][0] == pytest.approx(1)
    elif what == "no fill":
        swatch_of(b.fill_button, "none", "No fill").click(); assert style(t, page_no)["fill"] is None
    elif what == "align":
        b.align_box.setCurrentText("Centre"); assert style(t, page_no)["align"] == 1
    else:
        b.width_box.setValue(0); assert style(t, page_no)["width"] == 0
    assert t.pdf.modified and t.view.tool.selected() is not None  # still selected after the change
    t.undo(); got = style(t, page_no)
    assert got["font"] == before["font"] and got["fontsize"] == before["fontsize"] and got["align"] == before["align"] and got["width"] == before["width"]
    assert got["fill"] == (pytest.approx(before["fill"]) if before["fill"] else None) and got["color"] == pytest.approx(before["color"])
    assert b.font_box.currentText() == before["font"] and b.size_box.value() == before["fontsize"]  # the bar shows the restored mark


def test_each_change_is_one_undo_step_and_the_defaults_for_new_marks_do_not_move(qapp, text_pdf):
    w, t = selected_text_mark(text_pdf); b = bar(w)
    b.font_box.setCurrentText("Times New Roman"); b.size_box.setValue(20); b.align_box.setCurrentText("Right")
    assert style(t)["font"] == "Times New Roman" and style(t)["fontsize"] == 20 and style(t)["align"] == 2
    t.undo(); assert style(t)["align"] == 0 and style(t)["fontsize"] == 20
    t.undo(); assert style(t)["fontsize"] == 14 and style(t)["font"] == "Times New Roman"
    t.undo(); assert style(t)["font"] == "Arial" and not t.pdf.can_undo
    assert (b.style.font, b.style.fontsize, b.style.align) == ("Courier New", 12, 0)  # editing a mark does not change what new marks get


def test_the_text_stays_and_wraps_after_a_style_change(qapp, text_pdf):
    w, t = selected_text_mark(text_pdf, text=LONG); bar(w).font_box.setCurrentText("Courier New"); bar(w).size_box.setValue(20)
    lines = [x for x, b in baked_lines(t.pdf.doc, 0) if b.y0 > 290]
    assert len(lines) >= 3 and "Contract" in " ".join(lines) and "Señor" in " ".join(lines)


# ---- new marks get what the bar says --------------------------------------------------------------------------

def test_a_typed_text_gets_the_bars_font_size_fill_and_alignment(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); b = bar(w)
    b.set_font("Times New Roman"); b.set_fontsize(20); b.set_align(1); b.set_fill((1, 1, 0.5)); b.set_color((0, 0, 0.5))
    t.view.set_tool(TypewriterTool(t)); click(t, 0, (100, 300)); assert t.view.editor.font().family() == "Times New Roman"
    type_and_commit(t, PESO)
    st = style(t); assert st["font"] == "Times New Roman" and st["fontsize"] == 20 and st["align"] == 1 and st["fill"] == pytest.approx((1, 1, 0.5)) and st["color"] == pytest.approx((0, 0, 0.5))
    assert st["width"] == 0 and marks(t)[0].info["content"] == PESO


@pytest.mark.parametrize("font", ["Arial", "Times New Roman", "Courier New"])
@pytest.mark.parametrize("tool", ["typewriter", "box", "callout"])
def test_peso_and_enye_typed_in_every_font_survive_save_and_reopen(qapp, text_pdf, tmp_path, font, tool):
    w = MainWindow(); t = shown(w, text_pdf); bar(w).set_font(font)
    if tool == "typewriter":
        t.view.set_tool(TypewriterTool(t)); click(t, 0, (100, 300))
    elif tool == "box":
        t.view.set_tool(BoxTool(t)); drag(t, 0, (100, 300), (300, 360))
    else:
        t.view.set_tool(CalloutTool(t)); drag(t, 0, (100, 300), (300, 360)); click(t, 0, (350, 500))
    type_and_commit(t, PESO)
    assert style(t)["font"] == font
    out = tmp_path / "o.pdf"; t.pdf.save(str(out)); saved = open_(out); pg = saved[0]
    assert pg.first_annot.info["content"] == PESO and PESO in " ".join(x for x, _ in baked_lines(saved, 0)) and text_style(pg.first_annot)["font"] == font


# ---- resize by a handle, the text wraps ------------------------------------------------------------------------

@pytest.mark.parametrize("page_no", [0, 1])
def test_dragging_a_side_handle_resizes_the_box_and_the_text_wraps(qapp, text_pdf, rotated_pdf, page_no):
    w, t = selected_text_mark(text_pdf if page_no == 0 else rotated_pdf, page_no, text=LONG, fontsize=12); p = t.pdf.doc[page_no]
    before = len([x for x, b in baked_lines(t.pdf.doc, page_no) if b.y0 > 290])
    box = mark_box(p, marks(t, page_no)[0]); y = (box.y0 + box.y1) / 2
    drag(t, page_no, (box.x1, y), (box.x1 - 200, y))  # the right handle, 200 points to the left
    got = mark_box(p, marks(t, page_no)[0]); assert got.width == pytest.approx(box.width - 200, abs=2) and got.height >= box.height  # narrower; taller only if the text needs it
    lines = [(x, b) for x, b in baked_lines(t.pdf.doc, page_no) if b.y0 > 290]
    assert len(lines) > before and all(b.x1 <= got.x1 + 1 for _, b in lines)
    assert t.view.tool.selected() is not None
    t.undo(); assert mark_box(p, marks(t, page_no)[0]).width == pytest.approx(box.width, abs=1)


def test_a_typed_text_has_handles_and_resizes(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); t.view.set_tool(TypewriterTool(t)); click(t, 0, (100, 300))
    type_and_commit(t, "A long typed line that must wrap when the box is made narrower")
    t.view.set_tool(t.select_tool); box = mark_box(t.pdf.doc[0], marks(t)[0]); click(t, 0, ((box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2))
    assert t.view.tool.selected() is not None  # selected with the Select tool, with its handles
    drag(t, 0, (box.x1, box.y1), (box.x0 + 90, box.y1 + 50))  # the bottom right handle: narrower and taller (a box too short for its wrapped text clips it)
    got = mark_box(t.pdf.doc[0], marks(t)[0]); assert got.width == pytest.approx(90, abs=2) and got.height >= box.height + 50  # the dragged height, or more if the wrapped text needs it
    assert len([x for x, b in baked_lines(t.pdf.doc, 0) if b.y0 > 290]) >= 3


@pytest.mark.parametrize("page_no", [0, 1])
def test_resizing_a_callout_by_its_box_keeps_the_arrow_tip(qapp, text_pdf, rotated_pdf, page_no):
    from pdfcore.marks import _callout_parts, to_displayed
    w = MainWindow(); t = shown(w, text_pdf if page_no == 0 else rotated_pdf); p = t.pdf.doc[page_no]
    c = add_callout(p, (100, 300, 250, 360), "Look at this", (400, 560)); t.refresh(); t.view.goto(page_no)
    click(t, page_no, (110, 330)); tool = t.view.tool; assert isinstance(tool, SelectTool) and tool.selected() is not None
    tip = lambda: to_displayed(p, _callout_parts(p, marks(t, page_no)[0])[1])
    t0 = tip(); box = mark_box(p, marks(t, page_no)[0]); assert box.width == pytest.approx(150, abs=2)
    drag(t, page_no, (box.x1, (box.y0 + box.y1) / 2), (box.x1 + 80, (box.y0 + box.y1) / 2))
    assert mark_box(p, marks(t, page_no)[0]).width == pytest.approx(230, abs=2) and tip().distance_to(t0) < 0.5
    t1 = tip(); drag(t, page_no, (130, 330), (150, 350))  # a plain move of 20 right and 20 down: the arrow goes with the box
    assert (tip().x - t1.x, tip().y - t1.y) == pytest.approx((20, 20), abs=1)


# ---- double-click edits in place, looking like the mark ----------------------------------------------------------

def test_double_click_edit_uses_the_marks_font_size_alignment_and_fill(qapp, text_pdf):
    w, t = selected_text_mark(text_pdf, text="Old", fontsize=18, font="Courier New", fill=(1, 1, 0.5), align=1, color=(0, 0, 0.5))
    double_click(t, 0, (60, 340)); ed = t.view.editor
    assert ed is not None and ed.font().family() == "Courier New" and ed.font().pixelSize() == 18
    assert ed.document().defaultTextOption().alignment() == Qt.AlignmentFlag.AlignHCenter
    assert tuple(ed.style["fill"]) == (1, 1, 0.5) and "#000080" in ed.styleSheet()  # the fill is painted by the editor, the text colour is its own
    type_and_commit(t, " ₱5"); st = style(t)
    assert marks(t)[0].info["content"].endswith("₱5") and st["font"] == "Courier New" and st["fontsize"] == 18 and st["align"] == 1  # edit kept the look


def test_editing_the_text_is_one_undo_step(qapp, text_pdf):
    w, t = selected_text_mark(text_pdf, text="Old"); double_click(t, 0, (60, 340)); type_and_commit(t, " new")
    assert "new" in marks(t)[0].info["content"]; t.undo(); assert marks(t)[0].info["content"] == "Old"


# ---- a text mark never hides what was typed -----------------------------------------------------------------------

def drawn(t, page_no):
    import unicodedata
    return "".join(unicodedata.normalize("NFKC", " ".join(x for x, _ in baked_lines(t.pdf.doc, page_no))).split())


@pytest.mark.parametrize("page_no", [0, 1])
def test_dragging_a_typewriter_texts_right_handle_to_40_percent_loses_no_text(qapp, text_pdf, rotated_pdf, page_no):
    text = "Contract price ₱1,250,000.00 - Señor"
    w = MainWindow(); t = shown(w, text_pdf if page_no == 0 else rotated_pdf); t.view.goto(page_no)
    t.view.set_tool(TypewriterTool(t)); click(t, page_no, (80, 300)); type_and_commit(t, text)
    t.view.set_tool(t.select_tool)  # the Typewriter stays on after a text: select the text with the Select tool to drag its handle
    p = t.pdf.doc[page_no]; box = mark_box(p, marks(t, page_no)[0]); assert "".join(text.split()) in drawn(t, page_no)
    y = (box.y0 + box.y1) / 2; click(t, page_no, ((box.x0 + box.x1) / 2, y)); drag(t, page_no, (box.x1, y), (box.x0 + box.width * 0.4, y))
    got = mark_box(p, marks(t, page_no)[0]); assert got.height > box.height + 10 and got.x0 == pytest.approx(box.x0, abs=1)  # it grew downward
    assert "".join(text.split()) in drawn(t, page_no)  # every character is still on the page
    t.undo(); assert mark_box(p, marks(t, page_no)[0]).width == pytest.approx(box.width, abs=1) and "".join(text.split()) in drawn(t, page_no)


def test_a_bigger_font_from_the_bar_grows_the_box_and_keeps_the_text(qapp, text_pdf):
    text = "Contract price ₱1,250,000.00 - Señor"
    w, t = selected_text_mark(text_pdf, text=text, fontsize=12); before = mark_box(t.pdf.doc[0], marks(t)[0])
    bar(w).size_box.setValue(30)
    after = mark_box(t.pdf.doc[0], marks(t)[0]); assert after.height >= before.height and "".join(text.split()) in drawn(t, 0)
    bar(w).font_box.setCurrentText("Courier New"); assert "".join(text.split()) in drawn(t, 0)


# ---- real Courier New ---------------------------------------------------------------------------------------------

def ours(t, page_no=0):
    """Is the first mark's appearance the app's own Courier New (an embedded subset of cour.ttf)?"""
    import re
    doc = t.pdf.doc; a = marks(t, page_no)[0]
    ap = int(doc.xref_get_key(a.xref, "AP/N")[1].split()[0]); res = doc.xref_get_key(ap, "Resources/Font")[1]
    m = re.search(r"(\d+) 0 R", res)
    return bool(m) and doc.xref_get_key(int(m.group(1)), "BaseFont")[1].endswith("+CourierNewPSMT")


@pytest.mark.parametrize("page_no", [0, 1])
def test_picking_courier_new_in_the_bar_redraws_the_selected_text_in_courier_new_and_undo_puts_it_back(qapp, text_pdf, rotated_pdf, page_no):
    from pdfcore import textfont
    if not textfont.available("Courier New"):
        pytest.skip("no cour.ttf on this PC")
    w, t = selected_text_mark(text_pdf if page_no == 0 else rotated_pdf, page_no, text=PESO)
    assert not ours(t, page_no) and bar(w).font_box.findText("Courier New") >= 0
    bar(w).font_box.setCurrentText("Courier New")
    assert style(t, page_no)["font"] == "Courier New" and ours(t, page_no) and "".join(PESO.split()) in drawn(t, page_no)
    assert t.view.tool.selected() is not None and bar(w).font_box.currentText() == "Courier New"
    t.undo(); assert style(t, page_no)["font"] == "Arial" and not ours(t, page_no) and bar(w).font_box.currentText() == "Arial"
    t.redo(); assert ours(t, page_no) and bar(w).font_box.currentText() == "Courier New"


def test_typing_in_courier_new_through_the_editor_makes_a_courier_new_text(qapp, text_pdf, tmp_path):
    from pdfcore import textfont
    if not textfont.available("Courier New"):
        pytest.skip("no cour.ttf on this PC")
    w = MainWindow(); t = shown(w, text_pdf); bar(w).set_font("Courier New")
    t.view.set_tool(TypewriterTool(t)); click(t, 0, (100, 300)); assert t.view.editor.font().family() == "Courier New"
    type_and_commit(t, PESO)
    assert ours(t) and style(t)["font"] == "Courier New" and marks(t)[0].info["content"] == PESO and "".join(PESO.split()) in drawn(t, 0)
    out = tmp_path / "cn.pdf"; t.pdf.save(str(out)); saved = open_(out); pg = saved[0]
    assert "".join(PESO.split()) in "".join(" ".join(x for x, _ in baked_lines(saved, 0)).split()) and text_style(pg.first_annot)["font"] == "Courier New"


def test_a_font_whose_file_is_missing_is_greyed_in_the_bar_and_the_others_are_not(qapp, monkeypatch):
    from pdfcore import textfont
    real = textfont.path
    monkeypatch.setattr(textfont, "path", lambda family, bold=False, italic=False: "no-such-folder/cour.ttf" if "Courier" in family else real(family, bold, italic))
    w = MainWindow(); box = w.mark_bar.font_box; item = box.model().item(box.findText("Courier New"))
    assert not item.isEnabled() and "Courier New is not installed on this PC" in item.toolTip()
    assert box.model().item(box.findText("Arial")).isEnabled() and box.model().item(box.findText("Times New Roman")).isEnabled()


# ---- bold, italic, underline; Courier New is the default -----------------------------------------------------------

def click_button(button):
    QTest.mouseClick(button, Qt.MouseButton.LeftButton); QApplication.processEvents()


def ps_of(t, page_no=0):
    from pdfcore import textfont
    from test_textfonts import ap_font
    return ap_font(t.pdf.doc, marks(t, page_no)[0])[0]


def test_new_marks_start_as_courier_new_12_regular(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); b = bar(w)
    assert (b.font_box.currentText(), b.size_box.value()) == ("Courier New", 12) and not any(x.isChecked() for x in b.style_buttons.values())
    t.view.set_tool(TypewriterTool(t)); click(t, 0, (100, 300)); type_and_commit(t, PESO); st = style(t)
    assert (st["font"], st["fontsize"], st["bold"], st["italic"], st["underline"]) == ("Courier New", 12, False, False, False) and ps_of(t).endswith("+CourierNewPSMT")


@pytest.mark.parametrize("name,letter,ps", [("bold", "B", "CourierNewPS-BoldMT"), ("italic", "I", "CourierNewPS-ItalicMT"), ("underline", "U", "CourierNewPSMT")])
def test_the_b_i_u_buttons_change_the_selected_mark_one_undo_step_each(qapp, text_pdf, name, letter, ps):
    w, t = selected_text_mark(text_pdf, text=PESO, font="Courier New"); b = bar(w); button = b.style_buttons[name]
    assert button.text() == letter and not button.isChecked()
    click_button(button)
    assert style(t)[name] and button.isChecked() and ps_of(t).endswith("+" + ps) and "".join(PESO.split()) in drawn(t, 0)
    t.undo(); assert not style(t)[name] and not button.isChecked()
    t.redo(); assert style(t)[name] and button.isChecked()
    click_button(button); assert not style(t)[name] and not button.isChecked()  # a second click puts it back


def test_the_buttons_show_the_state_of_whatever_is_selected(qapp, text_pdf):
    w, t = selected_text_mark(text_pdf, text=PESO, font="Arial", bold=True, underline=True); b = bar(w)
    assert [b.style_buttons[n].isChecked() for n in ("bold", "italic", "underline")] == [True, False, True]
    click(t, 0, (300, 700))  # nothing selected: the defaults again
    assert not any(x.isChecked() for x in b.style_buttons.values())


def test_the_buttons_are_greyed_for_a_shape(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); add_shape(t.pdf.doc[0], "rect", (50, 300), (150, 360)); t.refresh(); click(t, 0, (50, 330))
    assert not any(x.isEnabled() for x in bar(w).style_buttons.values())


@pytest.mark.parametrize("name,qtkey", [("bold", Qt.Key_B), ("italic", Qt.Key_I), ("underline", Qt.Key_U)])
def test_ctrl_b_i_u_on_a_selected_mark(qapp, text_pdf, name, qtkey):
    w, t = selected_text_mark(text_pdf, text=PESO, font="Times New Roman"); w.activateWindow(); t.view.setFocus()
    QTest.keyClick(t.view, qtkey, Qt.ControlModifier); QApplication.processEvents()
    assert style(t)[name] and bar(w).style_buttons[name].isChecked() and "".join(PESO.split()) in drawn(t, 0)
    QTest.keyClick(t.view, qtkey, Qt.ControlModifier); QApplication.processEvents(); assert not style(t)[name]
    t.undo(); assert style(t)[name]


def test_ctrl_keys_while_typing_style_the_new_text(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); t.view.set_tool(TypewriterTool(t)); click(t, 0, (100, 300)); ed = t.view.editor
    ed.insertPlainText(PESO)
    for k in (Qt.Key_B, Qt.Key_I, Qt.Key_U):
        QTest.keyClick(ed, k, Qt.ControlModifier)
    assert ed.font().bold() and ed.font().italic() and ed.font().underline()  # the editor shows it as you type
    QTest.keyClick(ed, Qt.Key_B, Qt.ControlModifier); assert not ed.font().bold()  # and a second press takes it off again
    QTest.keyClick(ed, Qt.Key_B, Qt.ControlModifier)
    QTest.keyClick(ed, Qt.Key_Return, Qt.ControlModifier); QApplication.processEvents()
    st = style(t); assert (st["bold"], st["italic"], st["underline"]) == (True, True, True) and ps_of(t).endswith("+CourierNewPS-BoldItalicMT")


def test_ctrl_keys_while_editing_an_existing_text_are_one_undo_step_with_the_text(qapp, text_pdf):
    w, t = selected_text_mark(text_pdf, text="Old", font="Arial"); double_click(t, 0, (60, 340)); ed = t.view.editor
    QTest.keyClick(ed, Qt.Key_B, Qt.ControlModifier); ed.insertPlainText(" new"); QTest.keyClick(ed, Qt.Key_Return, Qt.ControlModifier); QApplication.processEvents()
    assert style(t)["bold"] and marks(t)[0].info["content"].endswith("new")
    t.undo(); assert not style(t)["bold"] and marks(t)[0].info["content"] == "Old"  # text and style went back together


def test_every_family_and_style_from_the_bar_gives_that_files_font(qapp, text_pdf):
    from pdfcore import textfont
    from test_textfonts import FACES, ps_name
    w = MainWindow(); t = shown(w, text_pdf); b = bar(w)
    for family, bold, italic in FACES:
        b.set_font(family); b.style_buttons["bold"].setChecked(bold); b.style_buttons["italic"].setChecked(italic)
        t.view.set_tool(TypewriterTool(t)); click(t, 0, (100, 300)); type_and_commit(t, PESO)
        assert ps_of(t) == "PAHINA+" + ps_name((family, bold, italic)), (family, bold, italic)
        t.undo()
