"""Task 36: typewriter (and date) text starts where you click: the first letter's left edge at the click's x, the middle of the first line
(half way between the top of the capitals and the baseline) at the click's y, within 1 pt. Measured on the ink of the rendered page."""
import datetime

import pymupdf
import pytest
from PySide6.QtCore import Qt
from uihelpers import click, shown, type_and_commit

from pdfcore import marks
from ui.app import MainWindow
from ui.tools import DateTool, TypewriterTool


def blank(tmp_path, rotate=0, crop=None):
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    if crop:
        page.set_cropbox(pymupdf.Rect(*crop))
    page.set_rotation(rotate)
    path = tmp_path / f"blank{rotate}{'c' if crop else ''}.pdf"
    doc.save(path)
    return str(path)


def first_letter_ink(page, pt, size):
    """(left edge x, vertical middle y) of the dark ink nearest the point, in displayed points, read from a 4x render."""
    clip = pymupdf.Rect(pt[0] - 6, pt[1] - 1.2 * size, pt[0] + 1.5 * size, pt[1] + 1.2 * size) & page.rect
    pix = page.get_pixmap(dpi=288, clip=clip, alpha=False)
    rows = [y for y in range(pix.height) if any(pix.pixel(x, y)[0] < 128 for x in range(pix.width))]
    cols = [x for x in range(pix.width) if any(pix.pixel(x, y)[0] < 128 for y in rows)]
    assert rows, "no ink near the click"
    # the first letter is the first run of ink columns
    first = [cols[0]]
    for x in cols[1:]:
        if x - first[-1] > 2:
            break
        first.append(x)
    ys = [y for y in rows if any(pix.pixel(x, y)[0] < 128 for x in first)]
    return clip.x0 + first[0] / 4, clip.y0 + (ys[0] + ys[-1] + 1) / 8


def recording(monkeypatch, cls):
    got = []
    original = cls.press if cls is TypewriterTool else cls.place

    def spy(self, page, pt):
        got.append((page, tuple(pt)))
        return original(self, page, pt)
    monkeypatch.setattr(cls, "press" if cls is TypewriterTool else "place", spy)
    return got


@pytest.mark.parametrize("zoom", [0.5, 1.0, 2.0])
@pytest.mark.parametrize("rotate", [0, 90, 180, 270])
@pytest.mark.parametrize("font,size", [("Arial", 12), ("Times New Roman", 12), ("Courier New", 12)])
def test_the_first_letter_starts_at_the_click_and_its_line_is_centred_on_it(qapp, tmp_path, monkeypatch, font, size, rotate, zoom):
    w = MainWindow(); t = shown(w, blank(tmp_path, rotate)); w.show()
    w.mark_bar.set_font(font); w.mark_bar.set_fontsize(size)
    t.view.set_zoom(zoom)
    got = recording(monkeypatch, TypewriterTool)
    t.view.set_tool(TypewriterTool(t))
    click(t, 0, (200, 300))
    type_and_commit(t, "H")
    pt = got[0][1]
    x, y = first_letter_ink(t.pdf.doc[0], pt, size)
    assert x == pytest.approx(pt[0], abs=1.0), (x, pt)
    assert y == pytest.approx(pt[1], abs=1.0), (y, pt)


@pytest.mark.parametrize("size", [9.5, 14, 24])
def test_other_sizes(qapp, tmp_path, monkeypatch, size):
    w = MainWindow(); t = shown(w, blank(tmp_path)); w.show()
    w.mark_bar.set_font("Arial"); w.mark_bar.set_fontsize(size)
    got = recording(monkeypatch, TypewriterTool)
    t.view.set_tool(TypewriterTool(t))
    click(t, 0, (200, 300))
    type_and_commit(t, "T")
    pt = got[0][1]
    x, y = first_letter_ink(t.pdf.doc[0], pt, size)
    assert x == pytest.approx(pt[0], abs=1.0) and y == pytest.approx(pt[1], abs=1.0), ((x, y), pt)


def test_on_a_page_whose_cropbox_does_not_start_at_zero(qapp, tmp_path, monkeypatch):
    w = MainWindow(); t = shown(w, blank(tmp_path, 0, crop=(40, 60, 540, 780))); w.show()
    w.mark_bar.set_font("Arial"); w.mark_bar.set_fontsize(12)
    got = recording(monkeypatch, TypewriterTool)
    t.view.set_tool(TypewriterTool(t))
    click(t, 0, (150, 250))
    type_and_commit(t, "H")
    pt = got[0][1]
    x, y = first_letter_ink(t.pdf.doc[0], pt, 12)
    assert x == pytest.approx(pt[0], abs=1.0) and y == pytest.approx(pt[1], abs=1.0), ((x, y), pt)


def test_the_editor_shows_the_text_where_the_finished_mark_will_be(qapp, tmp_path):
    w = MainWindow(); t = shown(w, blank(tmp_path)); w.show()
    w.mark_bar.set_font("Courier New"); w.mark_bar.set_fontsize(12)
    t.view.set_tool(TypewriterTool(t))
    click(t, 0, (200, 300))
    proxy = t.view.editor.graphicsProxyWidget()
    top_left = t.view.scene_to_page(proxy.scenePos())[1]
    mark_origin = marks.click_origin((200, 300), 12, "Courier New")
    assert top_left[0] == pytest.approx(mark_origin[0], abs=0.6) and top_left[1] == pytest.approx(mark_origin[1], abs=0.6)
    assert top_left[1] < 300 - 5  # the box starts above the click: the click is the middle of the first line, not the top of the box


def test_the_date_stamp_starts_where_you_click_too(qapp, tmp_path, monkeypatch):
    class Day(datetime.date):
        @classmethod
        def today(cls):
            return cls(2026, 3, 5)
    monkeypatch.setattr(marks.datetime, "date", Day)
    w = MainWindow(); t = shown(w, blank(tmp_path)); w.show()
    w.mark_bar.set_font("Arial"); w.mark_bar.set_fontsize(12)
    got = recording(monkeypatch, DateTool)
    t.view.set_tool(DateTool(t))
    click(t, 0, (200, 300))
    pt = got[0][1]
    assert "03/05/2026" in [a.info["content"] for a in t.pdf.doc[0].annots()]
    x, y = first_letter_ink(t.pdf.doc[0], pt, 12)
    assert x == pytest.approx(pt[0], abs=1.0) and y == pytest.approx(pt[1], abs=1.0), ((x, y), pt)


def test_a_dragged_text_box_stays_where_it_was_dragged(qapp, tmp_path):
    from uihelpers import drag

    from ui.tools import BoxTool
    w = MainWindow(); t = shown(w, blank(tmp_path)); w.show()
    t.view.set_tool(BoxTool(t))
    drag(t, 0, (100, 200), (300, 260))
    type_and_commit(t, "Boxed")
    page = t.pdf.doc[0]  # PyMuPDF frees a mark with its page
    box = marks.mark_box(page, list(page.annots())[0])
    assert box.x0 == pytest.approx(100, abs=1.5) and box.y0 == pytest.approx(200, abs=1.5) and box.x1 == pytest.approx(300, abs=1.5)


def test_the_typewriter_pointer_is_an_i_beam(qapp, tmp_path):
    w = MainWindow(); t = shown(w, blank(tmp_path)); w.show()
    t.view.set_tool(TypewriterTool(t))
    assert t.view.viewport().cursor().shape() == Qt.CursorShape.IBeamCursor
    t.view.set_tool(DateTool(t))
    assert t.view.viewport().cursor().shape() == Qt.CursorShape.IBeamCursor
