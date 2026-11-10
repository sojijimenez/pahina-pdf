"""Typing in the mark itself: what the editor shows is what the finished mark looks like, at any zoom; Tab goes to a stop and is never a
box glyph; the box grows as you type; Esc restores; a mark turned by a later page turn is edited turned. Real events throughout."""
import pymupdf
import pytest
from helpers import baked_lines
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QGraphicsPixmapItem
from uihelpers import click, double_click, shown, type_and_commit

from pdfcore import textfont
from pdfcore.marks import add_box, add_text, click_origin, mark_box, text_style, to_displayed
from pdfcore.pageops import rotate_pages
from ui.app import MainWindow
from ui.tools import BoxTool, TypewriterTool

TAB_TEXT = "Soji\tSoji"
_KEEP: list = []
pytestmark = pytest.mark.skipif(not textfont.available("Courier New"), reason="no Windows fonts on this PC")


@pytest.fixture(autouse=True)
def _hold_pages():
    yield
    _KEEP.clear()


def marks(t, page=0):
    _KEEP.append(t.pdf.doc[page])
    return list(_KEEP[-1].annots())


def window_with_mark(path, text, page_no=0, zoom=1.0, **style):
    w = MainWindow(); t = shown(w, path); w.resize(1500, 1100); w.show()
    add_box(t.pdf.doc[page_no], style.pop("rect", (60, 100, 300, 170)), text, style.pop("fontsize", 14), style.pop("color", (0, 0, 0.5)),
            style.pop("width", 1), style.pop("font", "Arial"), style.pop("fill", (1, 1, 0.8)), style.pop("align", 0), **style)
    t.refresh(); t.view.goto(page_no); t.view.set_zoom(t.view.zoom * zoom)
    t.view.centerOn(t.view.page_to_scene(page_no, mark_box(t.pdf.doc[page_no], marks(t, page_no)[0])).center())  # the mark is on screen
    QApplication.processEvents()
    return w, t


def region(t, page_no=0):
    """The viewport rectangle holding the first mark, as displayed."""
    box = mark_box(t.pdf.doc[page_no], marks(t, page_no)[0])
    r = t.view.mapFromScene(t.view.page_to_scene(page_no, box)).boundingRect()
    return r.adjusted(-2, -2, 2, 2).intersected(t.view.viewport().rect())


def picture(t, rect) -> QImage:
    QApplication.processEvents()
    return t.view.viewport().grab(rect).toImage().convertToFormat(QImage.Format.Format_RGB888)


def dark_columns(img, fill=(255, 255, 204), margin=6):
    """x positions of columns that hold ink (clearly darker than the fill) inside the picture, leaving the border and outline out."""
    cols = []
    for x in range(margin, img.width() - margin):
        for y in range(margin, img.height() - margin):
            c = img.pixelColor(x, y)
            if c.red() + c.green() + c.blue() < sum(fill) - 250:
                cols.append(x); break
    return cols


def ink_box(img, margin=6):
    xs, ys = [], []
    for x in range(margin, img.width() - margin):
        for y in range(margin, img.height() - margin):
            c = img.pixelColor(x, y)
            if c.red() + c.green() + c.blue() < 600:
                xs.append(x); ys.append(y)
    return (min(xs), min(ys), max(xs), max(ys)) if xs else None


def word_starts(cols, gap):
    """Where each run of ink columns starts (runs closer than `gap` pixels are one word)."""
    starts, last = [], None
    for x in cols:
        if last is None or x - last > gap:
            starts.append(x)
        last = x
    return starts


# ---- the editor looks like the finished mark ---------------------------------------------------------------------------

@pytest.mark.parametrize("zoom", [1.0, 2.0])
@pytest.mark.parametrize("font,bold,italic", [("Arial", False, False), ("Times New Roman", True, False), ("Courier New", False, True)])
def test_the_editor_shows_what_the_finished_mark_shows(qapp, text_pdf, zoom, font, bold, italic):
    w, t = window_with_mark(text_pdf, TAB_TEXT + "\nSecond line here", zoom=zoom, font=font, bold=bold, italic=italic, underline=False)
    r = region(t); before = picture(t, region(t))
    double_click(t, 0, (70, 120)); assert t.view.editor is not None
    t.view.editor.setTextInteractionFlags(Qt.NoTextInteraction)  # (the caret is not part of what is compared)
    editing = picture(t, region(t))
    type_and_commit(t, "")  # commit with the text as it was: nothing changes
    assert t.view.editor is None
    t.view.tool.deselect()  # (the finished mark is selected: its frame and handles are not part of what is compared)
    after = picture(t, region(t))
    scale = 2.0 if zoom == 2.0 else 1.0
    eb, fb = ink_box(editing), ink_box(after)
    assert eb and fb
    tol = 2.2 * scale  # a pixel or two of difference between two text engines, at this zoom
    assert all(abs(a - b) <= tol for a, b in zip(eb, fb)), (eb, fb)  # the text sits in the same place and takes the same room
    gap = 3 * t.view.zoom  # 3 pt: more than the room between two letters, less than a space
    assert len(word_starts(dark_columns(editing), gap)) == len(word_starts(dark_columns(after), gap))


@pytest.mark.parametrize("zoom", [1.0, 2.0])
def test_the_second_word_starts_on_a_36_pt_stop_in_the_editor_and_in_the_mark(qapp, text_pdf, zoom):
    w, t = window_with_mark(text_pdf, "Hi	Hi", zoom=zoom, font="Courier New", fontsize=14, rect=(60, 100, 300, 140))
    scale = t.view.zoom; r = region(t)
    left_edge_in_pixels = t.view.mapFromScene(t.view.page_to_scene(0, mark_box(t.pdf.doc[0], marks(t)[0]))).boundingRect().x() - r.x()
    pad = textfont.pad(1) * scale
    # pdfcore's own layout: the second word is at pad + 36 points
    m = textfont.metrics(textfont.path("Courier New")); assert m.width("Hi", 14) < 20
    double_click(t, 0, (70, 120)); t.view.editor.setTextInteractionFlags(Qt.NoTextInteraction); editing = picture(t, region(t)); type_and_commit(t, "")
    t.view.tool.deselect(); after = picture(t, region(t))
    gap = 8 * scale  # wider than the room between two letters, narrower than the room a tab leaves
    for img in (editing, after):
        starts = word_starts(dark_columns(img, margin=int(2 * scale) + 6), gap)  # (the border is thicker at this zoom)
        assert len(starts) == 2
        assert (starts[1] - starts[0]) / scale == pytest.approx(36, abs=1.6)  # the same stop, drawn by two different engines


def test_a_tab_is_never_a_box_and_a_mark_with_tabs_draws_them_as_room(qapp, text_pdf):
    d = pymupdf.open(text_pdf); page = d[0]
    a = page.add_freetext_annot((60, 100, 300, 140), "one\ttwo\tthree", fontsize=12, fontname="helv")  # a mark of an earlier build, with tabs in it
    from pdfcore.marks import set_text_style
    set_text_style(a, fontsize=12)  # its next change: drawn by the app
    base, data = None, None
    from test_textfonts import ap_font
    base, data = ap_font(d, a)
    sub = pymupdf.Font(fontbuffer=data); assert not sub.has_glyph(9) and base.startswith("PAHINA+")
    lines = baked_lines(d, 0); text = "".join(t for t, r in lines).replace(" ", "")
    assert "onetwothree" in text and "�" not in text and "□" not in text
    xs = {t: r.x0 for t, r in lines if t in ("one", "two", "three")} or None
    words = {}
    copy = pymupdf.open("pdf", d.tobytes()); copy.bake()
    for w in copy[0].get_text("words"):
        words[w[4]] = w[0]
    assert words["two"] - words["one"] == pytest.approx(36, abs=1.5)  # the stops are 36 pt apart, from the left text edge
    assert words["three"] - words["two"] == pytest.approx(36, abs=1.5) or words["three"] - words["one"] == pytest.approx(72, abs=1.5)


# ---- editing, growing, cancelling ----------------------------------------------------------------------------------

def test_no_frame_no_scroll_bar_no_white_box(qapp, text_pdf):
    w, t = window_with_mark(text_pdf, "Hello", fill=None)
    double_click(t, 0, (70, 120)); ed = t.view.editor
    assert ed.frameShape() == ed.Shape.NoFrame and not ed.verticalScrollBar().isVisible() and not ed.horizontalScrollBar().isVisible()
    assert not ed.viewport().autoFillBackground() and "transparent" in ed.styleSheet()
    assert ed.graphicsProxyWidget().rotation() == 0


def test_the_old_drawing_is_hidden_while_editing_and_comes_back(qapp, text_pdf):
    w, t = window_with_mark(text_pdf, "Old words here", fill=None, width=0, color=(0, 0, 0), rect=(60, 300, 300, 370))  # (blank page area)
    r = region(t)
    double_click(t, 0, (70, 320)); ed = t.view.editor
    covers = [i for i in t.view.scene().items() if isinstance(i, QGraphicsPixmapItem) and i.zValue() == 5]
    assert len(covers) == 1  # the page as it is under the mark, laid over the old drawing
    QTest.keyClick(ed, Qt.Key_A, Qt.ControlModifier); QTest.keyClick(ed, Qt.Key_Delete)  # the text is gone
    img = picture(t, region(t))
    assert ink_box(img, margin=9) is None  # nothing of the old text shows through
    QTest.keyClick(ed, Qt.Key_Escape); QApplication.processEvents()
    assert marks(t)[0].info["content"] == "Old words here" and not t.pdf.can_undo
    QTimer_wait(); assert not [i for i in t.view.scene().items() if isinstance(i, QGraphicsPixmapItem) and i.zValue() == 5]
    assert ink_box(picture(t, region(t)), margin=5) is not None  # and the mark shows again


def QTimer_wait():
    QTest.qWait(50)


def test_the_box_grows_as_you_type_and_the_mark_ends_up_that_size(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); w.show()
    w.mark_bar.set_font("Arial"); w.mark_bar.set_fontsize(14)
    t.view.set_tool(BoxTool(t)); from uihelpers import drag
    drag(t, 0, (60, 300), (200, 330)); ed = t.view.editor; h0 = ed.height()
    ed.insertPlainText("This is a long sentence that has to wrap onto several lines when it is typed into this narrow box.")
    QApplication.processEvents(); live = ed.height(); assert live > h0 + 20
    type_and_commit(t, "")
    got = mark_box(t.pdf.doc[0], marks(t)[0]); assert got.height == pytest.approx(live, abs=3) and got.height > 60
    assert "sentence" in marks(t)[0].info["content"]


def test_escape_restores_the_old_text_and_makes_no_undo_step(qapp, text_pdf):
    w, t = window_with_mark(text_pdf, "Keep me")
    double_click(t, 0, (70, 120)); ed = t.view.editor; ed.insertPlainText(" and more")
    QTest.keyClick(ed, Qt.Key_Escape); QApplication.processEvents()
    assert marks(t)[0].info["content"] == "Keep me" and not t.pdf.can_undo and not t.pdf.modified


def test_a_click_outside_commits_and_it_is_one_undo_step(qapp, text_pdf):
    w, t = window_with_mark(text_pdf, "Old")
    double_click(t, 0, (70, 120)); t.view.editor.insertPlainText(" new"); click(t, 0, (300, 700))
    assert marks(t)[0].info["content"].endswith("new") and t.pdf.can_undo
    t.undo(); assert marks(t)[0].info["content"] == "Old" and not t.pdf.can_undo


def test_typing_a_new_text_shows_it_in_the_bars_font_with_its_fill(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf); w.show(); b = w.mark_bar
    b.set_font("Times New Roman"); b.set_fontsize(18); b.set_fill((1, 1, 0.5)); b.style_buttons["bold"].setChecked(True)
    t.view.set_tool(TypewriterTool(t)); click(t, 0, (100, 300)); ed = t.view.editor
    assert ed.font().family() == "Times New Roman" and ed.font().bold() and ed.font().pixelSize() == 18
    ed.insertPlainText("Typed"); QApplication.processEvents()
    o = click_origin((100, 300), 18, "Times New Roman", True)  # the box starts above and left of the click now
    r = t.view.mapFromScene(t.view.page_to_scene(0, pymupdf.Rect(o.x, o.y, o.x + 10, o.y + 10))).boundingRect()
    px = t.view.viewport().grab(QRect(r.x() + 1, r.y() + int(18 * t.view.zoom) - 2, 3, 3)).toImage().pixelColor(1, 1)
    assert (px.red(), px.green(), px.blue()) == (255, 255, 128)  # the fill shows in the editor (here under the first letter's gap)
    type_and_commit(t, "")
    assert text_style(marks(t)[0])["fill"] == pytest.approx((1, 1, 0.5)) and text_style(marks(t)[0])["bold"]


# ---- turned marks ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("turn", [90, 180, 270])
def test_a_mark_turned_by_a_later_page_turn_is_edited_turned(qapp, text_pdf, turn):
    d = pymupdf.open(); d.new_page(width=595, height=842); path = text_pdf  # (the fixture's file, then turned)
    w = MainWindow(); t = shown(w, path); w.show()
    add_box(t.pdf.doc[0], (60, 100, 300, 160), "Turned words", 14, (0, 0, 0), 1, "Arial", (1, 1, 0.8)); t.refresh()
    rotate_pages(t.pdf.doc, [0], turn); t.refresh(); QApplication.processEvents()
    box = mark_box(t.pdf.doc[0], marks(t)[0]); centre = ((box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2)
    double_click(t, 0, centre); ed = t.view.editor
    assert ed is not None and ed.graphicsProxyWidget().rotation() == turn  # it shows turned, so the editor is turned the same way
    ed.insertPlainText(" more"); type_and_commit(t, "")
    assert marks(t)[0].info["content"] == "Turned words more"
    assert text_style(marks(t)[0])["font"] == "Arial" and t.pdf.doc[0].rotation == turn


def test_editing_on_a_page_that_was_turned_when_the_mark_was_made_is_upright(qapp, rotated_pdf):
    w = MainWindow(); t = shown(w, rotated_pdf); w.show(); t.view.goto(1)
    add_box(t.pdf.doc[1], (60, 100, 300, 160), "Upright", 14, (0, 0, 0), 1, "Arial", None); t.refresh(); t.view.goto(1)
    box = mark_box(t.pdf.doc[1], marks(t, 1)[0]); double_click(t, 1, ((box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2))
    assert t.view.editor is not None and t.view.editor.graphicsProxyWidget().rotation() == 0
    t.view.editor.insertPlainText("!"); type_and_commit(t, "")
    assert marks(t, 1)[0].info["content"] == "Upright!"
