"""pdfcore: highlight/underline/strikeout, pen, fill and see-through, tick marks and their legend."""
import pymupdf
import pytest

from helpers import open_, open_bytes, render
from pdfcore.marks import (
    add_legend, add_markup, add_pen, add_shape, add_tick, mark_at, set_mark_style, tick_of, ticks_used, to_displayed,
)


def reopen(doc):
    return open_bytes(doc.tobytes())


def first(page):
    return next(page.annots())


def word(page, text):
    return to_displayed(page, page.search_for(text)[0])


def mid(r):
    return ((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2)


@pytest.mark.parametrize("kind,pdftype", [("highlight", "Highlight"), ("underline", "Underline"), ("strikeout", "StrikeOut")])
@pytest.mark.parametrize("page_no", [0, 1])
def test_markup_saves_its_colour_and_see_through_and_can_be_hit(rotated_pdf, kind, pdftype, page_no):
    d = open_(rotated_pdf); page = d[page_no]; r = word(page, "beta")
    add_markup(page, kind, [r], color=(0, 1, 0), see_through=40)
    d2 = reopen(d); page = d2[page_no]; a = first(page)
    assert a.type[1] == pdftype and a.colors["stroke"] == pytest.approx((0, 1, 0)) and a.opacity == pytest.approx(0.6, abs=0.01)
    assert mark_at(page, mid(r)) is not None and mark_at(page, (r.x1 + 80, r.y1 + 80)) is None


def test_one_markup_over_two_lines_is_hit_on_each_line_only(text_pdf):
    d = open_(text_pdf); page = d[0]; a, b = word(page, "Page"), word(page, "gamma")
    add_markup(page, "highlight", [a, b], color=(1, 1, 0))
    assert mark_at(page, mid(a)) is not None and mark_at(page, mid(b)) is not None
    assert mark_at(page, (b.x0, a.y0 + 2)) is None  # inside the whole mark's rectangle, but on neither line


@pytest.mark.parametrize("page_no", [0, 1])
def test_pen_stroke_lands_where_drawn(rotated_pdf, page_no):
    d = open_(rotated_pdf); add_pen(d[page_no], [(100, 100), (150, 140), (200, 110)], color=(0, 0, 1), width=3)
    page = reopen(d)[page_no]
    d2 = page.parent; a = first(page)
    assert a.type[1] == "Ink" and a.colors["stroke"] == pytest.approx((0, 0, 1)) and a.border["width"] == 3
    r = to_displayed(page, a.rect); assert r.x0 < 101 and r.x1 > 199 and r.y0 < 101 and r.y1 > 139 and r.width < 120
    assert not d2.is_closed


def pixel(page, pt):
    pix = page.get_pixmap(matrix=pymupdf.Identity)
    return pix.pixel(int(pt[0]), int(pt[1]))


@pytest.mark.parametrize("kind", ["rect", "ellipse", "cloud"])
def test_shape_fill_line_none_and_see_through(text_pdf, kind):
    d = open_(text_pdf); add_shape(d[0], kind, (200, 200), (300, 300), color=(1, 0, 0), width=4, fill=(0, 0, 1))
    page = reopen(d)[0]; a = first(page)
    assert a.colors["fill"] == pytest.approx((0, 0, 1)) and a.colors["stroke"] == pytest.approx((1, 0, 0))
    assert pixel(page, (250, 250)) == (0, 0, 255)

    set_mark_style(a, color=None, see_through=50); page = reopen(page.parent)[0]; a = first(page)
    assert not a.colors["stroke"] and a.opacity == pytest.approx(0.5, abs=0.01)
    r, g, b = pixel(page, (250, 250)); assert b == 255 and 100 < r < 155
    assert pixel(page, (201, 250))[1] > 100  # no red line left at the edge

    set_mark_style(a, fill=None, color=(1, 0, 0), see_through=0); page = reopen(page.parent)[0]; a = first(page)
    assert not a.colors["fill"] and pixel(page, (250, 250)) == (255, 255, 255)


def test_a_shape_is_never_left_invisible(text_pdf):
    d = open_(text_pdf); a = add_shape(d[0], "rect", (200, 200), (300, 300), color=None, width=0, fill=None)
    assert a.colors["stroke"] and a.border["width"] >= 0.5
    set_mark_style(a, width=0); assert a.border["width"] >= 0.5
    set_mark_style(a, color=None); assert a.colors["stroke"]  # no fill, so the line stays


def test_a_line_cannot_lose_its_colour(text_pdf):
    d = open_(text_pdf); a = add_shape(d[0], "line", (200, 200), (300, 300), color=None, fill=(0, 0, 1))
    assert a.colors["stroke"]
    set_mark_style(a, color=None); assert a.colors["stroke"]


TICKS = ["✓", "✓✓", "✗", "○", "▲", "AB"]


@pytest.mark.parametrize("symbol", TICKS)
@pytest.mark.parametrize("page_no", [0, 1])
def test_ticks_are_drawn_where_clicked_in_their_colour(rotated_pdf, symbol, page_no):
    d = open_(rotated_pdf); add_tick(d[page_no], (300, 300), symbol, color=(0, 0.5, 0), size=30, meaning="Footed")
    page = reopen(d)[page_no]; a = first(page)
    assert tick_of(a) == (symbol, "Footed")
    r = to_displayed(page, a.rect); assert r.contains(pymupdf.Point(300, 300)) and r.height < 80 and r.width < 90
    pix = page.get_pixmap(matrix=pymupdf.Matrix(2, 2), clip=r)
    assert any(pix.pixel(x, y)[1] > 80 and pix.pixel(x, y)[0] < 100 for x in range(pix.width) for y in range(pix.height))


def test_legend_lists_exactly_the_ticks_used_and_is_replaced_not_doubled(rotated_pdf):
    d = open_(rotated_pdf)
    add_tick(d[0], (300, 300), "✓", color=(0, 0, 0), meaning="Footed")
    add_tick(d[0], (340, 300), "▲", color=(1, 0, 0), meaning="Traced to ledger")
    add_tick(d[1], (300, 300), "AB", color=(0, 0, 1))
    add_tick(d[1], (340, 300), "✓", color=(0, 0, 0))
    used = ticks_used(d)
    assert [(s, m) for s, _, m in used] == [("✓", "Footed"), ("▲", "Traced to ledger"), ("AB", "")]
    for page_no in (1, 1):  # placed twice
        add_legend(d, page_no, (36, 36), used)
    d2 = reopen(d); pages = [d2[i] for i in range(d2.page_count)]
    stamps = [(p.number, a.type[1]) for p in pages for a in p.annots() if a.type[1] == "Stamp"]
    assert stamps == [(1, "Stamp")]
    page = d2[1]; a = next(a for a in page.annots() if a.type[1] == "Stamp")
    r = to_displayed(page, a.rect)
    assert r.x0 == pytest.approx(36, abs=1) and r.y0 == pytest.approx(36, abs=1) and r.width > 80 and r.height > 40
    assert [(s, m) for s, _, m in ticks_used(d2)] == [("✓", "Footed"), ("▲", "Traced to ledger"), ("AB", "")]
    assert render(page)
