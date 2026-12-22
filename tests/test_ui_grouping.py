"""1.2.0 step 5: one home for every command, the bottom bar, the start screen and the audit fixes. Made-up files only."""
import os

import pymupdf
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QPushButton, QToolButton

from pdfcore.convert import Cancelled, to_images
from pdfcore.marks import add_box, add_shape, set_text_style, text_style
from ui.app import BRAND, DISCLAIMER, MainWindow, glyph_icon
from uihelpers import click, shown

NAMES = ["Home", "Mark up and sign", "Pages", "Convert", "Redact"]
HOMES = {  # every command of the old menus and toolbars, and where it lives now
    "Home": ["Open…", "Save", "Save As…", "Save a locked copy…", "Close", "Print…", "Exit", "Undo", "Redo", "Select", "Hand", "Copy text",
             "Find…", "Find next", "Find previous", "Find in a folder…", "Check for updates...",
             "Check for updates when the program starts", "About Pahina PDF"],
    "Mark up and sign": ["Highlight", "Underline", "Strikeout", "Pen", "Type text", "Text box", "Callout", "Shapes", "Tick mark", "Cross",
                         "Tick mark legend", "Date", "Stamps", "Signature"],
    "Pages": ["Combine files…", "Split this file…", "Insert pages from a file…", "Insert a blank page before",
              "Insert a blank page after", "Replace pages with pages from a file…", "Extract selected pages to a new file…",
              "Delete selected pages", "Delete pages by number…", "Left", "Right", "180°", "Watermark…"],
    "Convert": ["Pictures to PDF…", "Word to PDF…", "PDF to Word…", "PDF to Excel…", "PDF to Pictures…", "PDF to Text…",
                "Make searchable (OCR)…", "Compress…"],
    "Redact": ["Mark an area", "Mark text…", "Redact selected text", "Apply redactions"],
}
BOTTOM = ["Thumbnails", "First page", "Previous page", "Next page", "Last page", "Zoom out", "Zoom in", "Fit page", "Fit width",
          "Actual size", "Single page", "Continuous", "Two pages", "Turn view left", "Turn view right"]


def names_in(menu):
    out = []
    for a in menu.actions():
        if a.isSeparator():
            continue
        sub = a.menu()
        if sub is not None and a.text().replace("&", "") not in ("Shapes", "Stamps", "Signature"):
            if a.text().replace("&", "") != "Open Recent":
                out += names_in(sub)
        else:
            out.append(a.text().replace("&", ""))
    return out


def menus(w):
    return {a.text().replace("&", ""): a.menu() for a in w.menuBar().actions()}


def test_five_menus_and_tabs(qapp):
    w = MainWindow()
    assert list(menus(w)) == NAMES
    assert [w.ribbon.tabText(i).replace("&", "") for i in range(w.ribbon.count())] == NAMES


def test_every_command_has_exactly_one_home(qapp):
    w = MainWindow()
    found = {name: names_in(menu) for name, menu in menus(w).items()}
    for group, commands in HOMES.items():
        for command in commands:
            homes = [g for g, items in found.items() if command in items]
            assert homes == [group], (command, homes)
    bottom = [a.text().replace("&", "") for a in w.bottom_actions]
    for command in BOTTOM:
        assert command in bottom and not any(command in items for items in found.values()), command
    everything = [n for items in found.values() for n in items if n not in ("Left", "Right", "180°")] + bottom
    assert len(everything) == len(set(everything))


def test_ribbon_buttons_have_names_and_pictures(qapp):
    w = MainWindow()
    for i in range(w.ribbon.count()):
        for a in w.ribbon.widget(i).actions():
            if not a.isSeparator():
                assert a.iconText() and (glyph_icon("\uE74E").isNull() or not a.icon().isNull()), a.text()


def test_shortcuts_are_unchanged(qapp, text_pdf):
    w = MainWindow()
    t = shown(w, text_pdf)
    w.activateWindow()
    QTest.keyClick(t.view, Qt.Key_2, Qt.ControlModifier)
    assert t.view.mode == "width"
    QTest.keyClick(t.view, Qt.Key_PageDown)
    assert t.view.current_page() == 1
    QTest.keyClick(t.view, Qt.Key_F4)
    assert not t.thumbs.isVisible()


def test_page_number_and_zoom_once(qapp, text_pdf):
    w = MainWindow()
    shown(w, text_pdf)
    assert not hasattr(w, "page_edit") and not hasattr(w, "zoom_label")
    assert w.statusBar().isAncestorOf(w.page_box) and w.statusBar().isAncestorOf(w.zoom_box)


def test_start_screen(qapp, text_pdf, monkeypatch):
    w = MainWindow()
    w.show()
    QApplication.processEvents()
    assert w.start.isVisible() and not w.tabs.isVisible() and not w.mark_bar.isVisible()
    assert [b.text() for b in w.start.findChildren(QPushButton)] == ["Open a PDF…", "Combine files…", "Pictures to PDF…"]
    texts = w.start.texts()
    assert BRAND in texts and DISCLAIMER in texts and w.windowTitle() == BRAND
    called = []
    monkeypatch.setattr(MainWindow, "combine", lambda self, paths=(): called.append(paths))
    w.start.findChildren(QPushButton)[1].click()
    assert called == [()]
    w.open_file(text_pdf)
    QApplication.processEvents()
    assert not w.start.isVisible() and w.tabs.isVisible() and w.windowTitle() == f"text.pdf - {BRAND}"
    w.close_tab(0)
    QApplication.processEvents()
    recent = [b for b in w.start.findChildren(QToolButton) if b.isVisible()]
    assert [b.text() for b in recent] == ["text.pdf"]
    recent[0].click()
    assert w.tabs.count() == 1


def test_about_says_who_and_what(qapp, monkeypatch):
    seen = []
    monkeypatch.setattr(QMessageBox, "exec", lambda box: seen.append(box.text()) or 0)
    MainWindow().about()
    assert BRAND in seen[0] and DISCLAIMER in seen[0] and "helper" not in seen[0].lower()


def test_no_file_greys_out(qapp):
    w = MainWindow()
    off = [w.act_copy, w.act_find, w.act_find_next, w.act_find_prev, w.act_redact_sel, *w.fit_actions]
    assert not any(a.isEnabled() for a in off)


def test_controls_only_for_the_tool_that_uses_them(qapp, text_pdf):
    w = MainWindow()
    shown(w, text_pdf)
    b = w.mark_bar

    def visible():
        QApplication.processEvents()
        widgets = dict(colour=b.color_button, fill=b.fill_button, line=b.width_box, border=b.border_button, font=b.font_box,
                       tick=b.tick_box)
        return {k for k, v in widgets.items() if v.isVisible()}

    height = b.height()
    assert visible() == set()
    expect = {"highlight": {"colour"}, "underline": {"colour"}, "pen": {"colour", "line"}, "typewriter": {"colour", "fill", "font"},
              "box": {"colour", "fill", "line", "border", "font"}, "check": {"colour", "tick"}, "redact": set(), "hand": set()}
    for tool, controls in expect.items():
        w.tool_actions[tool].trigger()
        assert visible() == controls, tool
        assert b.isVisible() and b.height() == height, tool  # the page does not move when the controls change


def test_clicking_never_jumps_to_the_top(qapp, text_pdf):
    w = MainWindow()
    t = shown(w, text_pdf)
    t.view.goto(4)
    QApplication.processEvents()
    bar = t.view.verticalScrollBar()
    for i in range(w.ribbon.count()):
        w.ribbon.setCurrentIndex(i)
    for tool in w.tool_actions.values():
        tool.trigger()
    w.act_thumbs.trigger()
    w.act_thumbs.trigger()
    QApplication.processEvents()
    assert t.view.current_page() == 4 and bar.value() > 0


def test_thumbnails_choice_is_kept_for_new_files(qapp, text_pdf, table_pdf):
    w = MainWindow()
    shown(w, text_pdf)
    w.act_thumbs.trigger()
    assert not shown(w, table_pdf).thumbs.isVisible()


def test_line_cannot_be_zero_without_a_fill(qapp, text_pdf):
    w = MainWindow()
    shown(w, text_pdf)
    b = w.mark_bar
    w.tool_actions["pen"].trigger()
    b.width_box.setValue(0)
    assert b.width_box.value() == 0.5
    w.use_tool("shape", lambda tab: __import__("ui.tools").tools.ShapeTool(tab, "rect"), keep=False)
    b.width_box.setValue(0)
    assert b.width_box.value() == 0.5
    b.set_fill((1, 1, 0))
    b.width_box.setValue(0)
    assert b.width_box.value() == 0
    b.set_fill(None)
    assert b.width_box.value() == 0.5


def _answers(monkeypatch, *answers):
    queue = list(answers)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: queue.pop(0))
    return queue


def test_cancel_while_closing_several_files_closes_none(qapp, text_pdf, table_pdf, monkeypatch):
    w = MainWindow()
    for path in (text_pdf, table_pdf):
        t = shown(w, path)
        t.pdf.checkpoint()
        add_shape(t.pdf.doc[0], "rect", (50, 50), (90, 90))
    before = open(table_pdf, "rb").read()
    _answers(monkeypatch, QMessageBox.StandardButton.Discard, QMessageBox.StandardButton.Cancel)
    assert not w.close() and w.tabs.count() == 2
    assert open(table_pdf, "rb").read() == before
    _answers(monkeypatch, QMessageBox.StandardButton.Discard, QMessageBox.StandardButton.Discard)
    assert w.close() and w.tabs.count() == 0


@pytest.mark.parametrize("turn", [90, 180, 270])
def test_editing_box_follows_a_turned_view(qapp, text_pdf, turn):
    w = MainWindow()
    t = shown(w, text_pdf)
    t.view.rotate_view(turn)
    w.tool_actions["typewriter"].trigger()
    click(t, 0, (200, 300))
    ed = t.view.editor
    assert ed is not None and ed.graphicsProxyWidget().rotation() == turn
    t.view.rotate_view(90)  # turning again closes the box first
    assert t.view.editor is None


def test_text_box_border_has_its_own_colour(qapp, text_pdf, tmp_path):
    doc = pymupdf.open(text_pdf)
    page = doc[0]
    a = add_box(page, (100, 300, 300, 380), "Note", color=(0, 0, 0), width=3, border_color=(1, 0, 0))
    assert text_style(a)["border_color"] == (1, 0, 0) and text_style(a)["color"] == (0, 0, 0)
    out = tmp_path / "border.pdf"
    doc.save(out)
    pix = pymupdf.open(out)[0].get_pixmap()
    assert pix.pixel(100, 340) == (255, 0, 0)
    saved = pymupdf.open(out)
    page = saved[0]
    a = next(page.annots())
    set_text_style(a, fontsize=14)
    assert text_style(a)["border_color"] == (1, 0, 0)
    set_text_style(a, border_color=None)
    assert text_style(a)["border_color"] is None


def test_border_colour_from_the_bar_reaches_a_new_box(qapp, text_pdf):
    w = MainWindow()
    t = shown(w, text_pdf)
    w.tool_actions["box"].trigger()
    w.mark_bar.border_menu.picked.emit("#008000")
    click(t, 0, (100, 300))
    t.view.editor.insertPlainText("Hi")
    t.view.close_editor()
    page = t.pdf.doc[0]
    style = text_style(next(page.annots()))
    assert style["border_color"][1] > 0.4 and style["color"][0] > 0.7 and style["color"][1] == 0  # text keeps its own (red)


@pytest.mark.parametrize("kind", ["word", "excel", "text", "images"])
def test_convert_can_be_cancelled_and_leaves_nothing(qapp, table_pdf, tmp_path, kind):
    from ui.tooldialogs import _convert
    out = tmp_path / "out"
    out.mkdir()
    target = out if kind == "images" else out / ("result." + kind)
    if kind != "images":
        target.write_bytes(b"old")
    work = pymupdf.open(table_pdf)
    assert _convert(work, kind, str(target), [0], "png", 72, "t", cancel=lambda: True) is None
    assert [p.name for p in out.iterdir()] == ([] if kind == "images" else [target.name])
    assert kind == "images" or target.read_bytes() == b"old"
    assert _convert(work, kind, str(target), [0], "png", 72, "t", cancel=lambda: False)


def test_cancelled_pictures_are_removed(table_pdf, tmp_path):
    doc = pymupdf.open(table_pdf)
    doc.fullcopy_page(0)
    calls = iter([False, True])
    with pytest.raises(Cancelled):
        to_images(doc, [0, 1], str(tmp_path / "p"), "png", 72, "t", cancel=lambda: next(calls))
    assert os.listdir(tmp_path / "p") == []


def test_small_window_keeps_every_command(qapp, text_pdf):
    w = MainWindow()
    shown(w, text_pdf)
    w.resize(800, 600)
    QApplication.processEvents()
    w.ribbon.setCurrentIndex(1)
    QApplication.processEvents()
    page = w.ribbon.currentWidget()
    more = page.findChild(QToolButton, "qt_toolbar_ext_button")
    hidden = [a for a in page.actions() if not a.isSeparator() and not page.widgetForAction(a).isVisible()]
    assert not hidden or (more.isVisible() and more.menu() is not None and set(hidden) <= set(more.menu().actions()))
