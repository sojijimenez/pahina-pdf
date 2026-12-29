"""The markup tools, the colour picker, line and fill, tick marks and the legend, driven like a person."""
import pymupdf
import pytest
from PySide6.QtCore import QPoint, QSettings, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QColorDialog, QMessageBox

from helpers import open_
from pdfcore.marks import tick_of, ticks_used, to_displayed
from ui import theme
from ui.app import MainWindow
from uihelpers import _scroll_to, _viewport_pos, _word_rect, click, drag, drag_over_word, drag_over_words, key, shown


def rgb(hex_):
    c = QColor(hex_)
    return pytest.approx((c.redF(), c.greenF(), c.blueF()), abs=0.002)


def annots(t, page=0):
    p = t.pdf.doc[page]
    out = []
    for a in p.annots():
        out.append(dict(type=a.type[1], color=tuple(a.colors["stroke"] or ()), fill=tuple(a.colors["fill"] or ()), opacity=a.opacity,
                        rect=to_displayed(p, a.rect), tick=tick_of(a), width=a.border.get("width"), xref=a.xref))
    return out


def drawn(t, page=0):
    """Where the first mark's own points are, as displayed (a highlight's or ink's box has a margin round them)."""
    p = t.pdf.doc[page]
    a = next(p.annots())
    v = a.vertices
    points = [q for stroke in v for q in stroke] if isinstance(v[0], list) else v
    shown_ = [to_displayed(p, pymupdf.Rect(x, y, x, y)) for x, y in points]
    return pymupdf.Rect(min(r.x0 for r in shown_), min(r.y0 for r in shown_), max(r.x0 for r in shown_), max(r.y0 for r in shown_))


def open_menu(button):
    """The button's drop-down, shown as a click would show it."""
    menu = button.menu()
    menu.popup(button.mapToGlobal(QPoint(0, button.height())))
    QApplication.processEvents()
    return menu


def pick(button, name, section=None):
    """Click a swatch (by its name) in the button's colour picker."""
    menu = open_menu(button)
    found = [b for b in menu.buttons(section) if b.toolTip() == name]
    assert found, f"no swatch {name!r} in {section!r}: {[b.toolTip() for b in menu.buttons(section)]}"
    QTest.mouseClick(found[0], Qt.LeftButton)
    QApplication.processEvents()


def use(w, kind):
    w.tool_actions[kind].trigger()
    QApplication.processEvents()


# ---- highlight, underline, strikeout ---------------------------------------------------------------

@pytest.mark.parametrize("kind,pdftype", [("highlight", "Highlight"), ("underline", "Underline"), ("strikeout", "StrikeOut")])
def test_dragging_over_words_marks_them_in_one_undo_step_and_the_tool_stays_on(qapp, text_pdf, kind, pdftype):
    w = MainWindow(); t = shown(w, text_pdf); use(w, kind)
    drag_over_words(t, 0, "Page", "gamma")  # two lines
    (a,) = annots(t)
    assert a["type"] == pdftype and t.view.tool.kind == kind and w.tool_actions[kind].isChecked()
    assert a["rect"].height > 30
    t.undo(); assert annots(t) == [] and not t.pdf.can_undo


@pytest.mark.parametrize("page_no", [1, 2])
def test_highlight_on_a_turned_page(qapp, rotated_pdf, page_no):
    w = MainWindow(); t = shown(w, rotated_pdf); use(w, "highlight"); word = _word_rect(t, page_no, "beta")
    drag_over_word(t, page_no, "beta")
    (a,) = annots(t, page_no)
    assert abs(a["rect"].x0 - word.x0) < 6 and abs(a["rect"].y0 - word.y0) < 6 and abs(a["rect"].x1 - word.x1) < 6


def test_a_click_marks_nothing(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); use(w, "highlight"); click(t, 0, (80, 108))
    assert annots(t) == [] and not t.pdf.can_undo


@pytest.mark.parametrize("page_no", [0, 1])
def test_on_a_scan_highlight_is_a_dragged_box(qapp, scanned_pdf, page_no):
    w = MainWindow(); t = shown(w, scanned_pdf); use(w, "highlight"); drag(t, page_no, (100, 100), (260, 130))
    (a,) = annots(t, page_no)
    r = drawn(t, page_no)
    assert a["type"] == "Highlight" and tuple(r) == pytest.approx((100, 100, 260, 130), abs=4)


def test_on_a_scan_underline_says_why_nothing_happened(qapp, scanned_pdf):
    w = MainWindow(); t = shown(w, scanned_pdf); use(w, "underline"); drag(t, 0, (100, 100), (260, 130))
    assert annots(t) == [] and t.scan_line.isVisible() and "picture" in t.scan_text.text()


@pytest.mark.parametrize("kind", ["highlight", "underline", "strikeout", "pen", "check", "cross"])
def test_the_tool_stays_on_until_esc(qapp, text_pdf, kind):
    w = MainWindow(); t = shown(w, text_pdf); use(w, kind)
    drag_over_word(t, 0, "beta"); drag_over_word(t, 0, "gamma")
    assert len(annots(t)) == 2 and w.tool_actions[kind].isChecked()
    key(t, Qt.Key_Escape)
    assert w.tool_actions["select"].isChecked() and t.view.tool is t.select_tool


# ---- selecting and deleting ------------------------------------------------------------------------

def foreign(path, tmp_path):
    d = pymupdf.open(path)
    page = d[0]; a = page.add_highlight_annot(page.search_for("alpha")[0]); a.set_info(title="Foxit user"); a.update()
    out = str(tmp_path / "foreign.pdf"); d.save(out)
    return out


def test_a_highlight_made_elsewhere_can_be_selected_and_deleted(qapp, text_pdf, tmp_path):
    w = MainWindow(); t = shown(w, foreign(text_pdf, tmp_path))
    at = _word_rect(t, 0, "alpha"); click(t, 0, ((at.x0 + at.x1) / 2, (at.y0 + at.y1) / 2))
    assert t.select_tool.selected() is not None
    key(t, Qt.Key_Delete); assert annots(t) == []
    t.undo(); assert [a["type"] for a in annots(t)] == ["Highlight"]


def test_a_highlight_is_not_moved_and_text_under_it_can_still_be_selected(qapp, text_pdf, tmp_path):
    w = MainWindow(); t = shown(w, foreign(text_pdf, tmp_path)); before = annots(t)[0]["rect"]
    drag_over_words(t, 0, "alpha", "gamma")
    assert annots(t)[0]["rect"] == before and not t.pdf.can_undo and t.text_tool.text() == "alpha beta gamma"


def test_a_selected_highlight_takes_a_new_colour(qapp, text_pdf, tmp_path):
    w = MainWindow(); t = shown(w, foreign(text_pdf, tmp_path))
    at = _word_rect(t, 0, "alpha"); click(t, 0, ((at.x0 + at.x1) / 2, (at.y0 + at.y1) / 2))
    pick(w.mark_bar.color_button, "Pink", "highlighter")
    assert annots(t)[0]["color"] == rgb(theme.HIGHLIGHTER_COLORS["Pink"])


# ---- pen -------------------------------------------------------------------------------------------

def stroke(t, page, points):
    _scroll_to(t, page, points[0], points[-1])
    vp = t.view.viewport()
    QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, _viewport_pos(t, page, points[0]))
    for p in points[1:]:
        QTest.mouseMove(vp, _viewport_pos(t, page, p))
    QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, _viewport_pos(t, page, points[-1]))
    QApplication.processEvents()


@pytest.mark.parametrize("page_no", [0, 1])
def test_the_pen_follows_the_mouse_on_any_page_turn(qapp, rotated_pdf, page_no):
    w = MainWindow(); t = shown(w, rotated_pdf); use(w, "pen"); stroke(t, page_no, [(100, 300), (150, 360), (200, 300), (250, 340)])
    (a,) = annots(t, page_no)
    assert a["type"] == "Ink" and tuple(drawn(t, page_no)) == pytest.approx((100, 300, 250, 360), abs=4)
    assert a["color"] == rgb(theme.RED)


# ---- the colour picker -----------------------------------------------------------------------------

def test_the_picker_has_the_office_rows(qapp, text_pdf):
    w = MainWindow(); shown(w, text_pdf); use(w, "highlight"); menu = open_menu(w.mark_bar.color_button)
    assert len(menu.buttons("highlighter")) >= 6 and len(menu.buttons("theme")) == 60 and len(menu.buttons("standard")) == 10
    assert not menu.buttons("none")
    use(w, "pen"); menu = open_menu(w.mark_bar.color_button); assert not menu.buttons("highlighter") and not menu.buttons("none")


@pytest.mark.parametrize("tool,section,name", [("highlight", "highlighter", "Bright green"), ("highlight", "theme", "Navy"),
                                               ("underline", "standard", "Purple"), ("strikeout", "theme", "Navy, lighter 40%"),
                                               ("pen", "standard", "Light blue"), ("check", "theme", "Green")])
def test_each_tool_uses_exactly_the_colour_picked_and_the_button_shows_it(qapp, text_pdf, tool, section, name):
    w = MainWindow(); t = shown(w, text_pdf); use(w, tool); pick(w.mark_bar.color_button, name, section)
    shown_colour = w.mark_bar.color_button.icon().pixmap(16, 16).toImage().pixelColor(8, 8)
    drag_over_word(t, 0, "beta")
    color = annots(t)[0]["color"]
    assert color == pytest.approx((shown_colour.redF(), shown_colour.greenF(), shown_colour.blueF()), abs=0.003)


def test_the_button_shows_red_while_a_shape_tool_is_on(qapp, text_pdf):
    w = MainWindow(); shown(w, text_pdf)
    w.shape_menu.actions()[0].trigger()
    assert w.mark_bar.color_button.icon().pixmap(16, 16).toImage().pixelColor(8, 8) == QColor(theme.RED)


def test_each_tool_remembers_its_own_colour_and_recent_colours_survive_a_restart(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf)
    use(w, "pen"); pick(w.mark_bar.color_button, "Purple", "standard")
    use(w, "highlight"); pick(w.mark_bar.color_button, "Pink", "highlighter")
    use(w, "pen"); drag_over_word(t, 0, "beta"); assert annots(t)[0]["color"] == rgb(theme.STANDARD_COLORS["Purple"])
    again = MainWindow(); t2 = shown(again, text_pdf); use(again, "highlight"); drag_over_word(t2, 0, "gamma")
    assert annots(t2)[0]["color"] == rgb(theme.HIGHLIGHTER_COLORS["Pink"])
    use(again, "underline")
    recent = [b.toolTip() for b in open_menu(again.mark_bar.color_button).buttons("recent")]
    assert recent == [theme.HIGHLIGHTER_COLORS["Pink"].upper(), theme.STANDARD_COLORS["Purple"].upper()]


def test_more_colours_takes_any_colour(qapp, text_pdf, monkeypatch):
    monkeypatch.setattr(QColorDialog, "getColor", lambda *a, **k: QColor.fromRgb(12, 34, 56))
    w = MainWindow(); t = shown(w, text_pdf); use(w, "pen"); menu = open_menu(w.mark_bar.color_button)
    QTest.mouseClick(menu.more_button, Qt.LeftButton); QApplication.processEvents()
    drag_over_word(t, 0, "beta")
    assert annots(t)[0]["color"] == pytest.approx((12 / 255, 34 / 255, 56 / 255), abs=0.001)


def see_through(button, percent):
    menu = open_menu(button)
    menu.see_through_box.setValue(percent)
    menu.close()
    QApplication.processEvents()


# ---- line and fill ---------------------------------------------------------------------------------

def rect_tool(w):
    w.shape_menu.actions()[0].trigger()
    QApplication.processEvents()


def test_a_new_shape_takes_line_fill_and_see_through(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); rect_tool(w)
    pick(w.mark_bar.color_button, "Navy", "theme"); pick(w.mark_bar.fill_button, "Yellow", "standard"); see_through(w.mark_bar.fill_button, 40)
    drag(t, 0, (100, 200), (220, 280))
    (a,) = annots(t)
    assert a["color"] == rgb(theme.NAVY) and a["fill"] == rgb(theme.STANDARD_COLORS["Yellow"]) and a["opacity"] == pytest.approx(0.6, abs=0.01)


def test_no_line_is_offered_once_there_is_a_fill(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); rect_tool(w)
    pick(w.mark_bar.fill_button, "Gold", "theme"); pick(w.mark_bar.color_button, "No line", "none")
    drag(t, 0, (100, 200), (220, 280))
    (a,) = annots(t)
    assert a["color"] == () and a["fill"] == rgb(theme.GOLD)


@pytest.mark.parametrize("page_no", [0, 1])
def test_an_existing_shape_can_be_recoloured_filled_unfilled_moved_and_undone(qapp, rotated_pdf, tmp_path, page_no):
    w = MainWindow(); t = shown(w, rotated_pdf); rect_tool(w); drag(t, page_no, (100, 200), (220, 280))
    assert t.view.tool is t.select_tool  # a shape is selected as soon as it is drawn
    pick(w.mark_bar.color_button, "Green", "theme"); pick(w.mark_bar.fill_button, "Gold", "theme")
    a = annots(t, page_no)[0]; assert a["color"] == rgb(theme.GREEN) and a["fill"] == rgb(theme.GOLD)
    drag(t, page_no, (160, 240), (200, 300))  # move
    a = annots(t, page_no)[0]
    assert a["rect"].x0 == pytest.approx(140, abs=4) and a["fill"] == rgb(theme.GOLD) and a["color"] == rgb(theme.GREEN)
    pick(w.mark_bar.fill_button, "No fill", "none"); assert annots(t, page_no)[0]["fill"] == ()
    t.undo(); assert annots(t, page_no)[0]["fill"] == rgb(theme.GOLD)
    out = str(tmp_path / "saved.pdf"); t.pdf.save(out)
    saved = open_(out); page = saved[page_no]; first = next(page.annots())
    assert tuple(first.colors["fill"]) == rgb(theme.GOLD) and tuple(first.colors["stroke"]) == rgb(theme.GREEN)


def test_the_fill_of_text_boxes_and_of_shapes_are_separate(qapp, text_pdf):
    w = MainWindow(); shown(w, text_pdf); rect_tool(w); pick(w.mark_bar.fill_button, "Gold", "theme")
    use(w, "box")
    assert w.mark_bar.style.fill is None and w.mark_bar.style.shape_fill is not None


# ---- tick marks and the legend ---------------------------------------------------------------------

@pytest.mark.parametrize("symbol", ["✓", "✓✓", "✗", "○", "▲"])
def test_each_tick_with_its_size_and_meaning(qapp, text_pdf, symbol):
    w = MainWindow(); t = shown(w, text_pdf); use(w, "check"); bar = w.mark_bar
    bar.tick_box.setCurrentText(symbol); bar.tick_size_box.setValue(32)
    bar.meaning_edit.clear(); QTest.keyClicks(bar.meaning_edit, "Footed")
    click(t, 0, (200, 300)); click(t, 0, (300, 300))
    a, b = annots(t)
    assert a["tick"] == (symbol, "Footed") and b["tick"] == (symbol, "Footed") and a["rect"].height >= 28
    assert w.tool_actions["check" if symbol != "✗" else "cross"].isChecked()


def test_a_tick_of_your_own_letters(qapp, text_pdf, monkeypatch):
    from PySide6.QtWidgets import QInputDialog
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("tbrx", True))
    w = MainWindow(); t = shown(w, text_pdf); use(w, "check"); box = w.mark_bar.tick_box
    box.setCurrentIndex(box.count() - 1); box.activated.emit(box.count() - 1)
    click(t, 0, (200, 300))
    assert annots(t)[0]["tick"][0] == "tbr" and box.currentText() == "tbr"  # three letters at most


def test_the_meaning_is_remembered_for_each_tick(qapp, text_pdf):
    w = MainWindow(); shown(w, text_pdf); use(w, "check"); bar = w.mark_bar
    QTest.keyClicks(bar.meaning_edit, "Footed")
    use(w, "cross"); assert bar.meaning_edit.text() == ""
    QTest.keyClicks(bar.meaning_edit, "Wrong")
    use(w, "check"); assert bar.meaning_edit.text() == "Footed"


def test_the_legend_lists_the_ticks_used_in_the_file(qapp, rotated_pdf):
    w = MainWindow(); t = shown(w, rotated_pdf); bar = w.mark_bar
    for symbol, meaning, at in (("✓", "Footed", (200, 300)), ("▲", "Traced", (260, 300)), ("✗", "Wrong", (320, 300))):
        use(w, "check"); bar.tick_box.setCurrentText(symbol); bar.meaning_edit.clear(); QTest.keyClicks(bar.meaning_edit, meaning)
        click(t, 1, at)
    t.view.goto(1); QApplication.processEvents()
    w.act_legend.trigger(); QApplication.processEvents()
    assert [(s, m) for s, _, m in ticks_used(t.pdf.doc)] == [("✓", "Footed"), ("▲", "Traced"), ("✗", "Wrong")]
    legend = [a for a in annots(t, 1) if a["type"] == "Stamp"]
    assert len(legend) == 1 and t.select_tool.selected().xref == legend[0]["xref"]  # selected, so it can be dragged where it belongs
    assert legend[0]["rect"].x0 == pytest.approx(36, abs=2) and legend[0]["rect"].width > legend[0]["rect"].height
    t.undo(); assert not [a for a in annots(t, 1) if a["type"] == "Stamp"]


def test_a_legend_with_no_ticks_says_so(qapp, text_pdf, monkeypatch):
    said = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: said.append(a[2]))
    w = MainWindow(); t = shown(w, text_pdf); w.act_legend.trigger()
    assert said and "tick" in said[0] and not t.pdf.can_undo


def test_the_new_buttons_are_off_with_no_file(qapp):
    w = MainWindow()
    assert not w.tool_actions["highlight"].isEnabled() and not w.tool_actions["pen"].isEnabled() and not w.act_legend.isEnabled()


def test_the_whole_mark_bar_is_reachable_on_a_laptop_screen(qapp, text_pdf):
    w = MainWindow(); w.resize(1280, 800); shown(w, text_pdf); use(w, "check"); w.resize(1280, 800); QApplication.processEvents()
    assert w.mark_bar.meaning_edit.isVisible()
