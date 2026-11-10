import pymupdf
import pytest
from helpers import open_

from pdfcore.imposition import booklet_order, impose

A4 = (595, 842); A4L = (842, 595)


def test_one_per_sheet(text_pdf):
    out = impose(open_(text_pdf), [0, 1], A4); assert out.page_count == 2 and out[0].rect == pymupdf.Rect(0, 0, *A4)


def test_four_up(text_pdf):
    out = impose(open_(text_pdf), list(range(10)), A4, per_sheet=4); assert out.page_count == 3
    t = out[0].get_text(); assert all(f"Page {i}" in t for i in (1, 2, 3, 4)) and "Page 9" in out[2].get_text()


def test_four_up_reading_order(text_pdf):
    out = impose(open_(text_pdf), list(range(4)), A4, per_sheet=4); r = lambda s: out[0].search_for(s)[0]
    assert r("Page 1").x0 < r("Page 2").x0 and r("Page 1").y0 < r("Page 3").y0


def test_six_up_landscape_grid(text_pdf):
    out = impose(open_(text_pdf), list(range(6)), A4L, per_sheet=6)
    assert len({round(out[0].search_for(f"Page {i}")[0].y0) for i in range(1, 7)}) == 2


def test_actual_size_not_scaled(text_pdf):
    out = impose(open_(text_pdf), [0], (612, 1008), scale="actual"); w = out[0].search_for("alpha")[0].width
    assert w == pytest.approx(open_(text_pdf)[0].search_for("alpha")[0].width, rel=0.02)


def test_custom_percent(text_pdf):
    out = impose(open_(text_pdf), [0], A4, scale="custom", percent=50)
    assert out[0].search_for("alpha")[0].width == pytest.approx(open_(text_pdf)[0].search_for("alpha")[0].width * 0.5, rel=0.03)


def test_booklet_order():
    assert booklet_order(8) == [(7, 0), (1, 6), (5, 2), (3, 4)] and booklet_order(6) == [(-1, 0), (1, -1), (5, 2), (3, 4)]


def test_booklet(text_pdf):
    out = impose(open_(text_pdf), list(range(8)), A4, booklet=True)
    assert out.page_count == 4 and out[0].rect.width > out[0].rect.height


def test_booklet_pages_in_folding_order(text_pdf):
    out = impose(open_(text_pdf), list(range(8)), A4, booklet=True); r = lambda i, s: out[i].search_for(s)[0]
    assert r(0, "Page 8").x0 < r(0, "Page 1").x0 and r(1, "Page 2").x0 < r(1, "Page 7").x0  # outer sheet: 8|1 then 2|7


def test_booklet_blank_pad(text_pdf):
    out = impose(open_(text_pdf), list(range(6)), A4, booklet=True)
    assert out.page_count == 4 and "Page 1" in out[0].get_text() and "Page 7" not in out[0].get_text()


def _dir(page, word):
    return next(l["dir"] for b in page.get_text("dict")["blocks"] if b["type"] == 0 for l in b["lines"]
                if word in "".join(s["text"] for s in l["spans"]))


def test_rotated_pages_upright(rotated_pdf):
    for i in (0, 1, 2):
        out = impose(open_(rotated_pdf), [i], A4); r = out[0].search_for("alpha")[0]
        assert r.width > r.height and _dir(out[0], "alpha") == pytest.approx((1, 0), abs=0.01)


def test_rotated_pages_upright_in_n_up_and_booklet(rotated_pdf):
    for i in (1, 2):
        for kw in ({"per_sheet": 4}, {"booklet": True}):
            out = impose(open_(rotated_pdf), [i], A4, **kw)
            assert _dir(out[0], "alpha") == pytest.approx((1, 0), abs=0.01) and out[0].search_for("alpha")


def test_rotated_180_shows_as_displayed(text_pdf):
    d = open_(text_pdf); d[0].set_rotation(180)  # as displayed the text now runs right to left, upside down
    out = impose(d, [0], A4, per_sheet=2)
    assert _dir(out[0], "alpha") == pytest.approx((-1, 0), abs=0.01)


def test_rotated_page_keeps_its_displayed_shape(rotated_pdf):
    out = impose(open_(rotated_pdf), [1], A4, per_sheet=1); r = out[0].search_for("Page 2")[0]
    # displayed page is landscape (842x595) scaled to fit portrait A4: text near the top-left of the placed page
    assert r.x0 < 150 and 200 < r.y0 < 330


def test_n_up_never_enlarges(text_pdf):
    out = impose(open_(text_pdf), [0], (2000, 3000), per_sheet=4)
    assert out[0].search_for("alpha")[0].width == pytest.approx(open_(text_pdf)[0].search_for("alpha")[0].width, rel=0.02)


def test_bad_per_sheet(text_pdf):
    with pytest.raises(ValueError):
        impose(open_(text_pdf), [0], A4, per_sheet=3)


def test_source_not_changed(text_pdf):
    d = open_(text_pdf); impose(d, [0, 1], A4, per_sheet=2); assert d.page_count == 10 and not d.is_dirty


@pytest.mark.parametrize("rotation", [0, 90])
@pytest.mark.parametrize("per_sheet", [1, 4])
def test_marks_are_printed(text_pdf, rotation, per_sheet):
    from pdfcore.marks import add_box, add_shape, add_stamp
    plain = open_(text_pdf); plain[0].set_rotation(rotation)
    d = open_(text_pdf); d[0].set_rotation(rotation)
    add_box(d[0], (100, 200, 300, 260), "MARK"); add_shape(d[0], "ellipse", (100, 300), (200, 360)); add_stamp(d[0], (100, 400, 300, 460), 0)
    out, base = impose(d, [0], A4, per_sheet=per_sheet), impose(plain, [0], A4, per_sheet=per_sheet)
    assert out[0].search_for("MARK") and not base[0].search_for("MARK")
    assert out[0].get_pixmap().tobytes("png") != base[0].get_pixmap().tobytes("png")
    assert len(list(d[0].annots())) == 3  # the source keeps its marks, still editable


def test_box_upright_when_printed_from_rotated_page(text_pdf):
    from pdfcore.marks import add_box
    d = open_(text_pdf); d[0].set_rotation(90); add_box(d[0], (100, 200, 300, 260), "MARK")
    assert _dir(impose(d, [0], A4)[0], "MARK") == pytest.approx((1, 0), abs=0.01)


def test_pending_redaction_is_not_printed(text_pdf):
    from pdfcore.marks import to_displayed
    from pdfcore.edits import mark_redaction
    plain = open_(text_pdf); d = open_(text_pdf)
    mark_redaction(d[0], to_displayed(d[0], d[0].search_for("beta")[0]))
    a, b = impose(d, [0], A4), impose(plain, [0], A4)
    assert a[0].get_pixmap().tobytes("png") == b[0].get_pixmap().tobytes("png") and a[0].search_for("beta")
    assert len(list(d[0].annots())) == 1  # still marked in the source


# ---- alignment at actual size and custom % (Task 32) ---------------------------------------------------

def black_page(w=200, h=250):
    d = pymupdf.open(); p = d.new_page(width=w, height=h); p.draw_rect(p.rect, color=None, fill=(0, 0, 0)); return d


def ink(page):
    """The box (x0, y0, x1, y1) of the dark pixels of a sheet drawn at 72 dpi: where the page landed."""
    import numpy as np
    pix = page.get_pixmap(dpi=72, alpha=False); a = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, pix.n)[:, :, 0] < 128
    ys, xs = np.where(a); return (xs.min(), ys.min(), xs.max() + 1, ys.max() + 1)


def expected(cell, size, v, h):
    (cx, cy, cw, ch), (pw, ph) = cell, size
    x = {"left": 0, "center": (cw - pw) / 2, "right": cw - pw}[h]; y = {"top": 0, "middle": (ch - ph) / 2, "bottom": ch - ph}[v]
    return (cx + x, cy + y, cx + x + pw, cy + y + ph)


@pytest.mark.parametrize("v", ["top", "middle", "bottom"])
@pytest.mark.parametrize("h", ["left", "center", "right"])
@pytest.mark.parametrize("sheet", [A4, A4L], ids=["portrait", "landscape"])
@pytest.mark.parametrize("scale,percent,size", [("actual", 100, (200, 250)), ("custom", 50, (100, 125))])
def test_alignment_places_the_page_in_the_sheet(sheet, h, v, scale, percent, size):
    out = impose(black_page(), [0], sheet, scale=scale, percent=percent, valign=v, halign=h)
    assert ink(out[0]) == pytest.approx(expected((0, 0, *sheet), size, v, h), abs=1.5)


@pytest.mark.parametrize("v", ["top", "middle", "bottom"])
@pytest.mark.parametrize("h", ["left", "center", "right"])
@pytest.mark.parametrize("sheet", [A4, A4L], ids=["portrait", "landscape"])
def test_alignment_is_inside_each_cell_with_four_to_a_sheet(sheet, h, v):
    out = impose(black_page(), [0, 0, 0, 0], sheet, per_sheet=4, scale="actual", valign=v, halign=h)
    import numpy as np
    pix = out[0].get_pixmap(dpi=72, alpha=False); a = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, pix.n)[:, :, 0] < 128
    w, hh = sheet; cw, ch = w / 2, hh / 2
    for r in range(2):
        for c in range(2):
            cell = a[int(r * ch):int((r + 1) * ch), int(c * cw):int((c + 1) * cw)]; ys, xs = np.where(cell)
            got = (c * cw + xs.min(), r * ch + ys.min(), c * cw + xs.max() + 1, r * ch + ys.max() + 1)
            assert got == pytest.approx(expected((c * cw, r * ch, cw, ch), (200, 250), v, h), abs=1.5)


def test_the_default_is_top_and_centre_and_fit_ignores_alignment():
    out = impose(black_page(), [0], A4, scale="actual"); assert ink(out[0]) == pytest.approx(expected((0, 0, *A4), (200, 250), "top", "center"), abs=1.5)
    fit_a = impose(black_page(), [0], A4, scale="fit", valign="bottom", halign="right"); fit_b = impose(black_page(), [0], A4, scale="fit")
    assert ink(fit_a[0]) == ink(fit_b[0])  # fit stays centred however alignment is set


def test_booklet_halves_align_inside_their_half():
    out = impose(black_page(), [0, 0, 0, 0], A4, booklet=True, scale="actual", valign="bottom", halign="right")
    w, h = A4L; box = ink(out[0]); assert box[3] == pytest.approx(h, abs=1.5) and box[2] == pytest.approx(w, abs=1.5)  # right half, right edge, bottom


def test_a_bad_alignment_is_refused():
    with pytest.raises(ValueError):
        impose(black_page(), [0], A4, valign="up")
    with pytest.raises(ValueError):
        impose(black_page(), [0], A4, halign="middle")
