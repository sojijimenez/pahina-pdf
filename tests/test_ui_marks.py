import pymupdf
import pytest
from helpers import make_png, open_bytes
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox
from uihelpers import click, double_click, drag, drag_over_word, drag_over_words, key, shown, type_and_commit

from pdfcore.edits import apply_redactions
from ui.redactdialog import HiddenWordsDialog
from pdfcore.marks import add_box, add_callout, add_shape, to_displayed, click_origin
from ui import theme
from ui.app import MainWindow
from ui.markbar import StampMenu
from ui.tools import (
    BoxTool, CalloutTool, CheckTool, CrossTool, DateTool, HandTool, RedactTool, SelectTool, ShapeTool, StampTool,
    TypewriterTool,
)


_KEEP: list = []


@pytest.fixture(autouse=True)
def _hold_pages():
    yield
    _KEEP.clear()


def annots(t, page=0):
    """The page's marks. The page object is kept for the rest of the test: PyMuPDF frees an annotation with its page."""
    _KEEP.append(t.pdf.doc[page])
    return list(_KEEP[-1].annots())


def first_annot(t, page=0):
    _KEEP.append(t.pdf.doc[page])
    return _KEEP[-1].first_annot


# ---- the plan's tests ------------------------------------------------------------------------------

def test_typewriter_click_type(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); t.view.set_tool(TypewriterTool(t)); click(t, 0, (100, 100)); type_and_commit(t, "Hi ₱5")
    a = first_annot(t, 0); assert a.info["content"] == "Hi ₱5" and to_displayed(t.pdf.doc[0], a.rect).tl.distance_to(click_origin((100, 100), 12, "Courier New")) < 4


def test_typewriter_rotated_page_with_rotated_view(qapp, rotated_pdf):
    t = shown(MainWindow(), rotated_pdf); t.view.rotate_view(90); t.view.set_tool(TypewriterTool(t)); click(t, 1, (100, 100)); type_and_commit(t, "X")
    assert to_displayed(t.pdf.doc[1], first_annot(t, 1).rect).tl.distance_to(click_origin((100, 100), 12, "Courier New")) < 4


def test_shape_drag(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); t.view.set_tool(ShapeTool(t, "rect")); drag(t, 0, (50, 50), (150, 120))
    assert first_annot(t, 0).type[1] == "Square"


def test_select_move_delete_undo(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); add_box(t.pdf.doc[0], (50, 50, 200, 100), "B"); t.refresh(); t.view.set_tool(SelectTool(t))
    drag(t, 0, (60, 60), (160, 160)); assert to_displayed(t.pdf.doc[0], first_annot(t, 0).rect).tl.distance_to((150, 150)) < 4
    key(t, Qt.Key_Delete); assert first_annot(t, 0) is None
    t.undo(); assert first_annot(t, 0) is not None


def test_markbar_recolours_selected(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); add_shape(t.pdf.doc[0], "rect", (50, 50), (150, 150)); t.refresh()
    t.view.set_tool(SelectTool(t)); click(t, 0, (50, 100)); w.mark_bar.set_color((0, 0, 1))
    assert first_annot(t, 0).colors["stroke"] == pytest.approx((0, 0, 1))


def test_redact_tool_marks_only_until_apply(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); t.view.set_tool(RedactTool(t)); drag_over_word(t, 0, "beta")
    assert t.pdf.doc[0].search_for("beta") and first_annot(t, 0).type[1] == "Redact"


def test_redact_selection(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); drag_over_words(t, 0, "beta", "beta"); assert t.redact_selection() == 1
    apply_redactions(t.pdf.doc); assert not t.pdf.doc[0].search_for("beta") and t.pdf.doc[0].search_for("alpha")


# ---- Ctrl+Z after every tool: one undo step per finished mark ---------------------------------------

def _typewriter(t, page):
    click(t, page, (100, 100)); type_and_commit(t, "Hello")


def _box(t, page):
    drag(t, page, (100, 100), (260, 150)); type_and_commit(t, "Box")


def _callout(t, page):
    drag(t, page, (100, 100), (260, 150)); click(t, page, (200, 300)); type_and_commit(t, "Call")


TOOLS = {
    "typewriter": (TypewriterTool, _typewriter),
    "box": (BoxTool, _box),
    "callout": (CalloutTool, _callout),
    "rect": (lambda t: ShapeTool(t, "rect"), lambda t, p: drag(t, p, (100, 100), (200, 160))),
    "ellipse": (lambda t: ShapeTool(t, "ellipse"), lambda t, p: drag(t, p, (100, 100), (200, 160))),
    "line": (lambda t: ShapeTool(t, "line"), lambda t, p: drag(t, p, (100, 100), (200, 160))),
    "arrow": (lambda t: ShapeTool(t, "arrow"), lambda t, p: drag(t, p, (100, 100), (200, 160))),
    "cloud": (lambda t: ShapeTool(t, "cloud"), lambda t, p: drag(t, p, (100, 100), (200, 160))),
    "stamp": (lambda t: StampTool(t, 0), lambda t, p: click(t, p, (200, 200))),
    "stamp_dragged": (lambda t: StampTool(t, 9), lambda t, p: drag(t, p, (100, 100), (300, 170))),
    "check": (CheckTool, lambda t, p: click(t, p, (200, 200))),
    "cross": (CrossTool, lambda t, p: click(t, p, (200, 200))),
    "date": (DateTool, lambda t, p: click(t, p, (200, 200))),
    "redact": (RedactTool, lambda t, p: drag(t, p, (100, 100), (200, 160))),
}


@pytest.mark.parametrize("name", list(TOOLS))
@pytest.mark.parametrize("page_no", [0, 1])
def test_every_tool_is_one_undo_step(qapp, rotated_pdf, name, page_no):
    make, act = TOOLS[name]
    t = shown(MainWindow(), rotated_pdf); t.view.set_tool(make(t)); assert not t.pdf.can_undo and not t.pdf.modified
    act(t, page_no)
    assert len(annots(t, page_no)) == 1 and t.pdf.modified
    t.undo()  # one Ctrl+Z takes the whole mark away and nothing else is left to undo
    assert annots(t, page_no) == [] and not t.pdf.can_undo
    t.redo(); assert len(annots(t, page_no)) == 1


def test_ctrl_z_key_undoes_the_mark(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); w.activateWindow(); t.view.set_tool(ShapeTool(t, "rect")); drag(t, 0, (50, 50), (150, 120))
    assert annots(t); QTest.keyClick(t.view, Qt.Key_Z, Qt.ControlModifier); QApplication.processEvents()
    assert annots(t) == []
    QTest.keyClick(t.view, Qt.Key_Y, Qt.ControlModifier); QApplication.processEvents(); assert len(annots(t)) == 1


def test_mouse_moves_do_not_make_undo_steps(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); t.view.set_tool(ShapeTool(t, "rect")); drag(t, 0, (50, 50), (150, 120))
    t.undo(); assert not t.pdf.can_undo  # exactly one checkpoint for the whole drag


def test_tiny_drag_makes_no_shape_and_no_undo_step(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); t.view.set_tool(ShapeTool(t, "rect")); click(t, 0, (100, 100))
    assert annots(t) == [] and not t.pdf.can_undo


# ---- rotated pages: marks land where the user pointed ---------------------------------------------

@pytest.mark.parametrize("view_rot", [0, 90])
@pytest.mark.parametrize("page_no", [1, 2])
def test_marks_land_where_pointed_on_rotated_pages(qapp, rotated_pdf, page_no, view_rot):
    t = shown(MainWindow(), rotated_pdf); t.view.rotate_view(view_rot); page = t.pdf.doc[page_no]

    def rect_of(i):
        return to_displayed(t.pdf.doc[page_no], annots(t, page_no)[i].rect)

    t.view.set_tool(ShapeTool(t, "rect")); drag(t, page_no, (100, 100), (200, 160))
    r = rect_of(0); assert r.tl.distance_to((100, 100)) < 4 and r.br.distance_to((200, 160)) < 4
    t.view.set_tool(BoxTool(t)); drag(t, page_no, (300, 100), (460, 150)); type_and_commit(t, "B")
    r = rect_of(1); assert r.tl.distance_to((300, 100)) < 4 and r.width == pytest.approx(160, abs=4)
    t.view.set_tool(CheckTool(t)); click(t, page_no, (300, 300))
    r = rect_of(2); assert r.x0 < 300 < r.x1 and r.y0 < 300 < r.y1
    t.view.set_tool(StampTool(t, 0)); click(t, page_no, (300, 400))
    r = rect_of(3); assert r.x0 < 300 < r.x1 and r.y0 < 400 < r.y1 and r.width > r.height  # upright
    t.view.set_tool(DateTool(t)); click(t, page_no, (100, 500))
    r = rect_of(4); assert r.tl.distance_to(click_origin((100, 500), 12, "Courier New")) < 4 and r.width > r.height
    assert page.rotation == (90 if page_no == 1 else 270)


@pytest.mark.parametrize("page_no", [1, 2])
def test_redact_tool_on_rotated_page(qapp, rotated_pdf, page_no):
    t = shown(MainWindow(), rotated_pdf); t.view.set_tool(RedactTool(t)); drag_over_word(t, page_no, "beta")
    apply_redactions(t.pdf.doc); doc = t.pdf.doc[page_no]
    assert not doc.search_for("beta") and doc.search_for("alpha") and doc.search_for("gamma")


def test_redact_selection_on_rotated_page_and_per_line(qapp, rotated_pdf):
    t = shown(MainWindow(), rotated_pdf); drag_over_words(t, 1, "Page", "gamma")  # two lines: "Page 2" and "alpha beta gamma"
    assert t.redact_selection() == 2 and t.pdf.can_undo
    apply_redactions(t.pdf.doc); assert t.pdf.doc[1].get_text().strip() == ""
    t.undo(); assert t.pdf.doc[1].search_for("beta")


# ---- the text box editor ---------------------------------------------------------------------------

def test_editor_enter_is_newline_and_ctrl_enter_commits(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); t.view.set_tool(TypewriterTool(t)); click(t, 0, (100, 100)); ed = t.view.editor
    QTest.keyClicks(ed, "one"); QTest.keyClick(ed, Qt.Key_Return); QTest.keyClicks(ed, "two")
    assert annots(t) == [] and ed.toPlainText() == "one\ntwo"
    QTest.keyClick(ed, Qt.Key_Return, Qt.ControlModifier); QApplication.processEvents()
    assert annots(t)[0].info["content"] == "one\ntwo" and t.view.editor is None


def test_editor_escape_keeps_new_text_and_blank_makes_nothing(qapp, text_pdf):
    # (Task 35: typed text is never thrown away; Esc used to cancel new text, which looked like text that "disappears")
    t = shown(MainWindow(), text_pdf); t.view.set_tool(TypewriterTool(t)); click(t, 0, (100, 100))
    QTest.keyClicks(t.view.editor, "oops"); QTest.keyClick(t.view.editor, Qt.Key_Escape); QApplication.processEvents()
    assert [a.info["content"] for a in annots(t)] == ["oops"] and t.view.editor is None and t.pdf.can_undo
    t.view.set_tool(TypewriterTool(t)); click(t, 0, (100, 300)); QTest.keyClick(t.view.editor, Qt.Key_Escape); QApplication.processEvents()
    assert len(annots(t)) == 1  # Esc on nothing typed makes nothing
    click(t, 0, (100, 400)); type_and_commit(t, "   "); assert len(annots(t)) == 1


def test_clicking_elsewhere_commits_the_text_and_the_typewriter_stays_on(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); t.view.set_tool(TypewriterTool(t)); click(t, 0, (100, 100)); t.view.editor.insertPlainText("first")
    click(t, 0, (100, 300)); QApplication.processEvents()
    assert [a.info["content"] for a in annots(t)] == ["first"] and t.view.editor is not None and t.view.editor.toPlainText() == "" and isinstance(t.view.tool, TypewriterTool)  # the click opened the next text


def test_home_end_pageup_stay_in_the_text_box(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); w.activateWindow(); t.view.set_tool(TypewriterTool(t)); click(t, 0, (100, 100)); ed = t.view.editor
    ed.insertPlainText("hello"); t.view.goto(3, emit=False); before = t.view.current_page()
    for k in (Qt.Key_Home, Qt.Key_End, Qt.Key_PageUp, Qt.Key_PageDown):
        QTest.keyClick(ed, k)
    assert t.view.current_page() == before == 3
    QTest.keyClick(ed, Qt.Key_Home); QTest.keyClicks(ed, "X"); assert ed.toPlainText() == "Xhello"  # Home moved the text cursor


def test_switching_tool_commits_the_text(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); w.use_tool("typewriter", TypewriterTool); click(t, 0, (100, 100)); t.view.editor.insertPlainText("kept")
    w.use_tool("hand", HandTool); QApplication.processEvents()
    assert [a.info["content"] for a in annots(t)] == ["kept"]


# ---- select, move, resize, edit, delete ------------------------------------------------------------

def test_select_frame_and_deselect(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); add_box(t.pdf.doc[0], (50, 50, 200, 100), "B"); t.refresh(); tool = SelectTool(t); t.view.set_tool(tool)
    click(t, 0, (100, 70)); assert tool.selected() is not None and len(t.view._frame_items) == 9  # frame + 8 handles
    click(t, 0, (400, 600)); assert tool.selected() is None and t.view._frame_items == []


def test_select_resize_by_handle_is_one_step(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); add_shape(t.pdf.doc[0], "rect", (100, 100), (200, 200)); t.refresh(); tool = SelectTool(t); t.view.set_tool(tool)
    click(t, 0, (100, 150)); r = to_displayed(t.pdf.doc[0], tool.selected().rect)
    drag(t, 0, (r.x1, (r.y0 + r.y1) / 2), (r.x1 + 80, (r.y0 + r.y1) / 2))  # the right-hand handle
    new = to_displayed(t.pdf.doc[0], first_annot(t, 0).rect)
    assert new.x0 == pytest.approx(r.x0, abs=1) and new.width == pytest.approx(r.width + 80, abs=3) and new.height == pytest.approx(r.height, abs=1)
    t.undo(); assert to_displayed(t.pdf.doc[0], first_annot(t, 0).rect).width == pytest.approx(r.width, abs=1)


@pytest.mark.parametrize("page_no", [0, 1, 2])
def test_select_move_on_rotated_pages(qapp, rotated_pdf, page_no):
    t = shown(MainWindow(), rotated_pdf); add_box(t.pdf.doc[page_no], (50, 50, 200, 100), "B"); t.refresh(); t.view.set_tool(SelectTool(t))
    drag(t, page_no, (60, 60), (160, 160))
    assert to_displayed(t.pdf.doc[page_no], annots(t, page_no)[0].rect).tl.distance_to((150, 150)) < 4


def test_select_moves_line_and_callout(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); doc = t.pdf.doc
    add_shape(doc[0], "arrow", (50, 50), (150, 100)); add_callout(doc[0], (250, 50, 400, 100), "Look", anchor=(300, 300)); t.refresh()
    t.view.set_tool(SelectTool(t))
    drag(t, 0, (100, 75), (100, 275))  # on the arrow
    arrow = [a for a in annots(t) if a.type[1] == "Line"][0]; assert arrow.rect.y0 > 200
    drag(t, 0, (260, 60), (260, 160))  # in the callout box
    callout = [a for a in annots(t) if t.pdf.doc.xref_get_key(a.xref, "IT")[1] == "/FreeTextCallout"][0]
    assert callout.rect.y0 > 100
    baked = open_bytes(t.pdf.doc.tobytes()); baked.bake(); assert "Look" in baked[0].get_text()


def test_select_callout_has_no_resize_handles_effect(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); add_callout(t.pdf.doc[0], (250, 50, 400, 100), "Look", anchor=(300, 300)); t.refresh()
    tool = SelectTool(t); t.view.set_tool(tool); click(t, 0, (260, 60)); r = to_displayed(t.pdf.doc[0], tool.selected().rect)
    drag(t, 0, (r.x1, r.y1), (r.x1 + 50, r.y1 + 50))  # the bottom-right corner: moves, never resizes
    after = to_displayed(t.pdf.doc[0], first_annot(t, 0).rect)
    assert after.width == pytest.approx(r.width, abs=1) and after.height == pytest.approx(r.height, abs=1)


def test_double_click_edits_text_in_one_step(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); add_box(t.pdf.doc[0], (50, 50, 250, 100), "Old"); t.refresh(); t.view.set_tool(SelectTool(t))
    double_click(t, 0, (100, 70)); assert t.view.editor is not None and t.view.editor.toPlainText() == "Old"
    t.view.editor.setPlainText("New text"); QTest.keyClick(t.view.editor, Qt.Key_Return, Qt.ControlModifier); QApplication.processEvents()
    assert first_annot(t, 0).info["content"] == "New text"
    t.undo(); assert first_annot(t, 0).info["content"] == "Old" and not t.pdf.can_undo


def test_double_click_unchanged_text_is_not_an_undo_step(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); add_box(t.pdf.doc[0], (50, 50, 250, 100), "Same"); t.refresh(); t.view.set_tool(SelectTool(t))
    double_click(t, 0, (100, 70)); QTest.keyClick(t.view.editor, Qt.Key_Return, Qt.ControlModifier); QApplication.processEvents()
    assert not t.pdf.can_undo


def test_delete_each_kind_and_undo(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); t.view.set_tool(StampTool(t, 0)); click(t, 0, (300, 300))
    t.view.set_tool(RedactTool(t)); drag(t, 0, (100, 100), (200, 160)); t.view.set_tool(SelectTool(t))
    click(t, 0, (150, 130)); key(t, Qt.Key_Delete); assert [a.type[1] for a in annots(t)] == ["Stamp"]  # the redaction mark can be removed
    click(t, 0, (300, 300)); key(t, Qt.Key_Delete); assert annots(t) == []
    t.undo(); t.undo(); assert len(annots(t)) == 2


def test_escape_deselects(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); add_box(t.pdf.doc[0], (50, 50, 200, 100), "B"); t.refresh(); tool = SelectTool(t); t.view.set_tool(tool)
    click(t, 0, (100, 70)); assert tool.selected(); t.view.setFocus(); key(t, Qt.Key_Escape); assert tool.selected() is None


def test_undo_clears_a_stale_selection(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); t.view.set_tool(ShapeTool(t, "rect")); drag(t, 0, (50, 50), (150, 120))
    tool = SelectTool(t); t.view.set_tool(tool); click(t, 0, (50, 80)); assert tool.selected()
    t.undo(); assert tool.selected() is None and t.view._frame_items == []


# ---- the mark bar ---------------------------------------------------------------------------------

def test_markbar_picker_offers_the_app_colours_and_new_marks_take_the_one_picked(qapp):
    w = MainWindow(); w.mark_bar.set_context("text"); w.mark_bar.show_style(None); menu = w.mark_bar.color_button.menu()
    for name, hex_ in (("Navy", theme.NAVY), ("Gold", theme.GOLD), ("Slate", theme.SLATE), ("White", theme.WHITE)):
        next(b for b in menu.buttons("theme") if b.toolTip() == name).click()
        assert "#%02X%02X%02X" % tuple(round(c * 255) for c in w.mark_bar.style.color_for("text")) == hex_


def test_default_colours_text_black_shapes_red(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf)
    t.view.set_tool(TypewriterTool(t)); click(t, 0, (100, 100)); type_and_commit(t, "T")
    t.view.set_tool(ShapeTool(t, "rect")); drag(t, 0, (200, 200), (300, 260))
    a, b = annots(t)
    assert t.pdf.doc.xref_get_key(a.xref, "DA")[1].startswith("0 0 0 rg") and b.colors["stroke"] == pytest.approx((0.7529, 0, 0), abs=0.01)


def test_picked_colour_applies_to_new_marks_and_bar_values_too(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); w.mark_bar.set_color((0, 0.125, 0.376)); w.mark_bar.set_width(4); w.mark_bar.set_fontsize(20)
    t.view.set_tool(ShapeTool(t, "rect")); drag(t, 0, (50, 50), (150, 120)); a = annots(t)[0]
    assert a.colors["stroke"] == pytest.approx((0, 0.125, 0.376)) and a.border["width"] == 4
    t.view.set_tool(TypewriterTool(t)); click(t, 0, (100, 300)); type_and_commit(t, "Big")
    assert "20 Tf" in t.pdf.doc.xref_get_key(annots(t)[1].xref, "DA")[1]


def test_markbar_width_and_font_change_the_selected_mark_in_one_step(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); add_box(t.pdf.doc[0], (50, 50, 250, 100), "Hi"); t.refresh(); t.view.set_tool(SelectTool(t))
    click(t, 0, (100, 70)); w.mark_bar.set_width(3); w.mark_bar.set_fontsize(18)
    assert "18" in t.pdf.doc.xref_get_key(first_annot(t, 0).xref, "DA")[1] and first_annot(t, 0).border["width"] == 3
    t.undo(); t.undo(); assert not t.pdf.can_undo


def test_markbar_change_without_selection_does_nothing(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); t.view.set_tool(SelectTool(t)); w.mark_bar.set_color((1, 0, 0))
    assert not t.pdf.can_undo and not t.pdf.modified


# ---- stamps ---------------------------------------------------------------------------------------

def test_stamp_menu_lists_builtin_and_pictures(qapp, tmp_settings, tmp_path):
    from PySide6.QtCore import QSettings
    s = QSettings(QSettings.IniFormat, QSettings.UserScope, "PahinaPDF", "PahinaPDF"); picked = []
    menu = StampMenu(s, picked.append); png = make_png(tmp_path / "Received.png", 300, 100)
    menu.fill(); labels = [a.text() for a in menu.actions() if a.text()]
    assert labels[:3] == ["Approved", "As Is", "Confidential"] and "Not Approved" in labels and labels[-1] == "Add picture stamp…" and len(labels) == 15
    menu.add_picture(png); assert picked == [png]
    menu.fill(); labels = [a.text() for a in menu.actions() if a.text()]
    assert "Received" in labels and len(labels) == 16
    next(a for a in menu.actions() if a.text() == "Received").trigger(); assert picked[-1] == png


def test_picture_stamp_keeps_its_shape(qapp, text_pdf, tmp_path):
    png = make_png(tmp_path / "sig.png", 300, 100); t = shown(MainWindow(), text_pdf); t.view.set_tool(StampTool(t, png)); click(t, 0, (300, 300))
    r = to_displayed(t.pdf.doc[0], annots(t)[0].rect); assert r.width == pytest.approx(150, abs=2) and r.height == pytest.approx(50, abs=2)
    assert ((r.tl + r.br) / 2).distance_to((300, 300)) < 3


# ---- toolbar, context menu, apply redactions ------------------------------------------------------

def test_tool_buttons_are_exclusive_and_follow_the_tab(qapp, text_pdf, rotated_pdf):
    w = MainWindow(); a = shown(w, text_pdf); assert w.tool_actions["select"].isChecked() and not w.tool_actions["hand"].isChecked()
    w.tool_actions["typewriter"].trigger(); assert isinstance(a.view.tool, TypewriterTool)
    assert w.tool_actions["typewriter"].isChecked() and not w.tool_actions["select"].isChecked()
    b = w.open_file(rotated_pdf); assert w.tool_actions["select"].isChecked() and b.view.tool is b.select_tool
    w.tabs.setCurrentIndex(0); assert w.tool_actions["typewriter"].isChecked()
    w.tool_actions["hand"].trigger(); assert a.view.dragMode() == a.view.DragMode.ScrollHandDrag and w.tool_actions["hand"].isChecked()


def test_hand_tool_scrolls_and_does_not_mark(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); t.view.set_tool(HandTool(t)); drag(t, 0, (100, 100), (200, 200))
    assert annots(t) == [] and not t.pdf.modified


def test_shape_and_stamp_menus_pick_tools(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf)
    next(a for a in w.shape_menu.actions() if a.text() == "Cloud").trigger()
    assert isinstance(t.view.tool, ShapeTool) and t.view.tool.shape == "cloud" and w.act_shapes.isChecked()
    w.stamp_menu.fill(); next(a for a in w.stamp_menu.actions() if a.text() == "Draft").trigger()
    assert isinstance(t.view.tool, StampTool) and t.view.tool.stamp == 13 and w.act_stamps.isChecked()


def test_context_menu_copy_and_redact(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf); assert t.context_menu().actions() == []
    drag_over_word(t, 0, "gamma"); acts = {a.text(): a for a in t.context_menu().actions()}
    assert set(acts) == {"Copy", "Highlight", "Underline", "Strikeout", "Mark for redaction"}
    acts["Copy"].trigger(); assert QApplication.clipboard().text() == "gamma"
    acts["Mark for redaction"].trigger(); assert annots(t)[0].type[1] == "Redact"


def test_apply_redactions_button_asks_first(qapp, text_pdf, monkeypatch):
    monkeypatch.setattr(HiddenWordsDialog, "exec", lambda self: 0)
    w = MainWindow(); t = shown(w, text_pdf); msgs = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: msgs.append(a[2]))
    w.act_apply_redactions.trigger(); assert "no redaction marks" in msgs[0] and not t.pdf.can_undo
    t.view.set_tool(RedactTool(t)); drag_over_word(t, 0, "beta")
    asked = []; monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[2]) or QMessageBox.No)
    w.act_apply_redactions.trigger(); assert "cannot be undone" in asked[0] and t.pdf.doc[0].search_for("beta")
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    w.act_apply_redactions.trigger(); assert not t.pdf.doc[0].search_for("beta") and t.pdf.doc[0].search_for("alpha")
    t.undo(); assert not t.pdf.doc[0].search_for("beta") and not t.pdf.can_undo  # no way back after Apply


def test_marks_survive_save_and_reopen(qapp, text_pdf, tmp_path):
    t = shown(MainWindow(), text_pdf); t.view.set_tool(BoxTool(t)); drag(t, 0, (100, 100), (260, 150)); type_and_commit(t, "Saved ₱1")
    out = tmp_path / "o.pdf"; t.pdf.save(str(out)); saved = pymupdf.open(str(out))
    assert saved[0].first_annot.info["content"] == "Saved ₱1"
