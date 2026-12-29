import datetime

import pytest
from helpers import baked_lines, baked_text, make_red_png, open_, open_bytes, red_ratio, render

from pdfcore.marks import (
    ALIGNS, FONTS, STAMPS, add_box, add_callout, add_check, add_cross, add_date, add_shape,
    add_stamp, add_text, delete_mark, mark_at, mark_box, move_mark, set_mark_style,
    set_mark_text, set_text_style, text_style, to_displayed, to_unrotated,
)


def test_add_text_where_clicked(text_pdf):
    d = open_(text_pdf); a = add_text(d[0], (100, 100), "Hello")
    assert a.type[1] == "FreeText" and to_displayed(d[0], a.rect).tl.distance_to((100, 100)) < 3


def test_add_text_rotated(rotated_pdf):
    d = open_(rotated_pdf)
    for i in (1, 2):
        a = add_text(d[i], (100, 100), "Hello"); r = to_displayed(d[i], a.rect)
        assert r.tl.distance_to((100, 100)) < 3 and r.width > r.height  # upright: wider than tall


def test_add_text_peso_and_enye(text_pdf):
    d = open_(text_pdf); add_text(d[0], (100, 100), "₱1,250,000.00 Señor")
    assert "₱1,250,000.00 Señor" in baked_text(d, 0)


def test_to_unrotated_roundtrip(rotated_pdf):
    d = open_(rotated_pdf)
    for i in (0, 1, 2):
        r = to_displayed(d[i], to_unrotated(d[i], (100, 120, 200, 150)))
        assert (r.x0, r.y0, r.x1, r.y1) == pytest.approx((100, 120, 200, 150))


def test_box_and_callout(text_pdf):
    d = open_(text_pdf); add_box(d[0], (50, 50, 200, 100), "Box")
    c = add_callout(d[0], (250, 50, 400, 100), "Look", anchor=(300, 300))
    assert d.xref_get_key(c.xref, "IT")[1] == "/FreeTextCallout"


@pytest.mark.parametrize("kind,ptype", [("rect", "Square"), ("ellipse", "Circle"), ("line", "Line"), ("arrow", "Line"), ("cloud", "Square")])
def test_shapes(text_pdf, kind, ptype):
    d = open_(text_pdf); a = add_shape(d[0], kind, (50, 50), (150, 120), color=(0, 0, 1), width=2)
    assert a.type[1] == ptype and a.colors["stroke"] == pytest.approx((0, 0, 1)) and a.border["width"] == 2
    if kind == "arrow":
        assert a.line_ends[1] != 0
    if kind == "cloud":
        assert a.border.get("clouds", 0) > 0


def test_stamps(text_pdf, tmp_path):
    d = open_(text_pdf); assert len(STAMPS) == 14
    add_stamp(d[0], (50, 50, 200, 100), 0)
    png = tmp_path / "s.png"; make_red_png(png); a = add_stamp(d[0], (50, 200, 200, 260), str(png))
    assert a.type[1] == "Stamp" and red_ratio(render(d[0]), to_displayed(d[0], a.rect)) > 0.5


def test_fill_and_sign(text_pdf):
    d = open_(text_pdf); add_check(d[0], (50, 50, 70, 70)); add_cross(d[0], (80, 50, 100, 70)); add_date(d[0], (120, 55))
    assert datetime.date.today().strftime("%m/%d/%Y") in baked_text(d, 0)


def test_check_and_cross_are_ink(text_pdf):
    d = open_(text_pdf)
    chk = add_check(d[0], (50, 50, 70, 70)); crs = add_cross(d[0], (80, 50, 100, 70))
    assert chk.type[1] == crs.type[1] == "Ink"
    assert [len(chk.vertices), len(crs.vertices)] == [2, 2]  # check: 2 strokes, cross: 2 strokes


def test_select_move_edit_delete(text_pdf):
    d = open_(text_pdf); a = add_box(d[0], (50, 50, 200, 100), "Box")
    assert mark_at(d[0], (60, 60)).xref == a.xref and mark_at(d[0], (500, 500)) is None
    move_mark(d[0], a, (300, 300, 450, 350)); assert to_displayed(d[0], a.rect).tl.distance_to((300, 300)) < 1
    set_mark_text(a, "New"); assert "New" in baked_text(d, 0)
    delete_mark(d[0], a); assert d[0].first_annot is None


def test_mark_at_finds_foreign_highlights_but_ignores_other_annotations(text_pdf):
    page = open_(text_pdf)[0]; page.add_highlight_annot(page.search_for("alpha")[0]); page.add_text_annot((300, 300), "note"); page.add_caret_annot((400, 400))
    assert mark_at(page, (80, 108)).type[1] == "Highlight" and mark_at(page, (405, 405)) is None
    assert mark_at(page, (305, 305)).type[1] == "Text"  # sticky notes can be picked up, moved and deleted


def test_set_mark_style(text_pdf):
    d = open_(text_pdf); a = add_shape(d[0], "rect", (50, 50), (150, 120))
    set_mark_style(a, color=(0, 1, 0), width=4)
    assert a.colors["stroke"] == pytest.approx((0, 1, 0)) and a.border["width"] == 4


@pytest.mark.parametrize("kind", ["rect", "ellipse", "cloud"])
def test_moving_a_shape_again_and_again_does_not_grow_it(text_pdf, kind):
    d = open_(text_pdf); page = d[0]; a = add_shape(page, kind, (50, 50), (150, 150), width=3)
    start = to_displayed(page, a.rect)
    for _ in range(5):
        r = to_displayed(page, a.rect); move_mark(page, a, r + (10, 10, 10, 10))
    end = to_displayed(page, a.rect)
    assert end.width == pytest.approx(start.width, abs=0.01) and end.height == pytest.approx(start.height, abs=0.01)
    assert end.x0 == pytest.approx(start.x0 + 50, abs=0.01)


def test_move_mark_rotated(rotated_pdf):
    d = open_(rotated_pdf); a = add_box(d[1], (50, 50, 200, 100), "Box")
    move_mark(d[1], a, (300, 300, 450, 350))
    r = to_displayed(d[1], a.rect)
    assert r.tl.distance_to((300, 300)) < 1 and r.width == pytest.approx(150, abs=1)


def test_marks_survive_save_and_show_elsewhere(text_pdf, tmp_path):
    d = open_(text_pdf); add_box(d[0], (50, 50, 200, 100), "Box"); out = tmp_path / "o.pdf"; d.save(out)
    saved = open_(out)  # keep the document alive: a temporary one is freed mid-expression and reads ""
    assert saved[0].first_annot.info["content"] == "Box"
    assert "Box" in baked_text(saved, 0)  # appearance stream present -> other readers show it


def test_stamp_names_match_mupdf_index():
    import pymupdf
    for i, name in enumerate(STAMPS):
        assert getattr(pymupdf, "STAMP_" + name.replace(" ", "")) == i


def test_text_reads_upright_on_rotated_page(rotated_pdf):
    d = open_(rotated_pdf); add_text(d[1], (100, 100), "Hello")
    copy = open_bytes(d.tobytes()); copy.bake()
    dirs = {"".join(s["text"] for s in l["spans"]).split()[0]: l["dir"] for b in copy[1].get_text("dict")["blocks"]
            if b["type"] == 0 for l in b["lines"]}
    assert dirs["Hello"] == pytest.approx(dirs["Page"], abs=0.01)  # same direction as the page's own upright text


@pytest.mark.parametrize("page_no", [1, 2])
def test_shapes_and_callout_land_where_clicked_on_rotated_page(rotated_pdf, page_no):
    d = open_(rotated_pdf); p = d[page_no]
    r = to_displayed(p, add_shape(p, "rect", (100, 100), (200, 150)).rect)
    assert (r.x0, r.y0) == pytest.approx((100, 100), abs=3) and r.width > r.height
    c = add_callout(p, (250, 50, 400, 100), "Look", anchor=(300, 300))
    assert to_displayed(p, c.rect).y1 == pytest.approx(300, abs=4)  # arrow tip reaches the anchor
    k = to_displayed(p, add_check(p, (50, 200, 90, 240)).rect)
    assert k.x0 >= 45 and k.x1 <= 95 and k.y0 >= 195 and k.y1 <= 245


def test_move_line_and_ink_by_transform(text_pdf):
    d = open_(text_pdf); ln = add_shape(d[0], "arrow", (50, 50), (150, 100))
    (x0, y0), (x1, y1) = ln.vertices; r = ln.rect
    move_mark(d[0], ln, r + (150, 250, 150, 250))
    assert tuple(ln.vertices[0]) + tuple(ln.vertices[1]) == pytest.approx((x0 + 150, y0 + 250, x1 + 150, y1 + 250), abs=0.01)
    assert ln.line_ends[1] != 0
    ck = add_check(d[0], (50, 50, 90, 90)); r = ck.rect; v = ck.vertices
    move_mark(d[0], ck, r + (150, 150, 150, 150))
    flat = lambda strokes: [c for s in strokes for pt in s for c in pt]
    assert flat(ck.vertices) == pytest.approx([c + 150 for c in flat(v)], abs=0.01)


def test_move_callout_keeps_arrow_pointing_at_same_offset(text_pdf):
    d = open_(text_pdf); c = add_callout(d[0], (250, 50, 400, 100), "Look", anchor=(300, 300))
    before, box = c.rect, mark_box(d[0], c)  # the box: the whole mark's rectangle also holds the arrow
    move_mark(d[0], c, box + (100, 40, 100, 40))
    assert tuple(c.rect) == pytest.approx(tuple(before + (100, 40, 100, 40)), abs=0.01) and "Look" in baked_text(d, 0)
    assert d.xref_get_key(c.xref, "IT")[1] == "/FreeTextCallout"


@pytest.mark.parametrize("page_no", [1, 2])
@pytest.mark.parametrize("kind", ["image", "builtin"])
def test_stamp_upright_on_rotated_page(rotated_pdf, tmp_path, page_no, kind):
    import pymupdf
    d = open_(rotated_pdf); p = d[page_no]
    rect = pymupdf.Rect(100, 200, 300, 300)  # displayed, same 2:1 shape as the test picture (stamps keep their shape)
    if kind == "image":  # red only in the top half, so a sideways or upside-down stamp is caught
        pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 100, 50), False)
        pix.set_rect(pix.irect, (255, 255, 255)); pix.set_rect(pymupdf.IRect(0, 0, 100, 25), (255, 0, 0))
        png = tmp_path / "half.png"; pix.save(str(png)); a = add_stamp(p, rect, str(png))
        top, bottom = (pymupdf.Rect(rect.x0, y0, rect.x1, y1) for y0, y1 in ((200, 250), (250, 300)))
        png_bytes = render(p)
        assert red_ratio(png_bytes, top) > 0.8 and red_ratio(png_bytes, bottom) < 0.2
    else:
        a = add_stamp(p, rect, 9)
        r = to_displayed(p, a.rect)
        assert r.width > r.height and r.tl.distance_to(rect.tl) < 4
    assert to_displayed(p, a.rect).width == pytest.approx(200, abs=4)


# ---- text marks: font, size, colour, fill, alignment, border, resize ---------------------------------------------

PESO = "₱1,250,000.00 Señor"
LONG = "Contract price ₱1,250,000.00 for Señor Juan, to be paid on delivery of the whole item"


def close(a, b):
    return a == pytest.approx(b) if not isinstance(a, str) and a is not None else a == b


@pytest.mark.parametrize("font", list(FONTS))
@pytest.mark.parametrize("page_no", [0, 1])
def test_every_font_shows_peso_and_enye_and_saves(text_pdf, rotated_pdf, tmp_path, font, page_no):
    d = open_(text_pdf if page_no == 0 else rotated_pdf); a = add_box(d[page_no], (50, 300, 300, 360), PESO, 14, font=font)
    assert text_style(a)["font"] == font
    assert PESO in " ".join(t for t, _ in baked_lines(d, page_no))  # the glyphs are in the appearance, as real text
    out = tmp_path / f"{font}.pdf"; d.save(out); saved = open_(out)
    assert saved[page_no].first_annot.info["content"] == PESO and PESO in " ".join(t for t, _ in baked_lines(saved, page_no))
    pix = saved[page_no].get_pixmap(dpi=100); assert min(pix.samples) < 100  # ink on the page


def test_text_style_reads_back_what_was_added(text_pdf):
    d = open_(text_pdf)
    a = add_box(d[0], (50, 50, 300, 120), "Hi", 17, (0, 0, 0.5), 3, font="Times New Roman", fill=(1, 1, 0.5), align=2)
    st = text_style(a)
    assert st["font"] == "Times New Roman" and st["fontsize"] == 17 and st["color"] == pytest.approx((0, 0, 0.5)) and st["fill"] == pytest.approx((1, 1, 0.5))
    assert st["align"] == 2 and st["width"] == 3
    plain = text_style(add_text(d[0], (50, 200), "Plain"))
    assert plain["fill"] is None and plain["align"] == 0 and plain["width"] == 0 and plain["font"] == "Arial"
    assert text_style(add_shape(d[0], "rect", (50, 300), (100, 340))) is None


@pytest.mark.parametrize("change", [dict(font="Courier New"), dict(font="Times New Roman"), dict(fontsize=30), dict(color=(1, 0, 0)), dict(fill=(0, 1, 0)),
                                    dict(fill=None), dict(align=1), dict(align=2), dict(width=0), dict(width=4)])
@pytest.mark.parametrize("page_no", [0, 1])
def test_each_text_change_applies_alone_and_survives_save(text_pdf, rotated_pdf, tmp_path, change, page_no):
    d = open_(text_pdf if page_no == 0 else rotated_pdf); p = d[page_no]
    a = add_box(p, (50, 100, 300, 180), LONG, 12, (0, 0, 0), 1, fill=(0.9, 0.9, 0.9)); before = text_style(a)
    set_text_style(a, **change); after = text_style(a)
    for key, value in change.items():
        assert close(after[key], value), key
    for key in before:  # nothing else moved
        if key not in change:
            assert close(after[key], before[key]), key
    assert "Contract" in " ".join(t for t, _ in baked_lines(d, page_no))
    out = tmp_path / "s.pdf"; d.save(out); saved = open_(out); page = saved[page_no]; again = text_style(page.first_annot)  # keep the page: it owns the mark
    assert all(close(again[k], after[k]) for k in after)


def test_fill_can_be_removed_and_put_back(text_pdf):
    d = open_(text_pdf); a = add_box(d[0], (50, 50, 300, 120), "Hi", fill=(1, 1, 0))
    set_text_style(a, fill=None); assert text_style(a)["fill"] is None
    set_text_style(a, fill=(0, 0, 1)); assert text_style(a)["fill"] == pytest.approx((0, 0, 1))
    set_text_style(a, fontsize=20); assert text_style(a)["fill"] == pytest.approx((0, 0, 1))  # other changes keep it


def test_fill_shows_on_the_page_and_none_leaves_the_page_white(text_pdf):
    d = open_(text_pdf); a = add_box(d[0], (50, 300, 300, 360), "Hi", fill=(1, 1, 0), width=0)
    r = to_displayed(d[0], a.rect); px = d[0].get_pixmap(dpi=72).pixel(int(r.x0) + 150, int(r.y0) + 25)
    assert px[0] > 240 and px[1] > 240 and px[2] < 40  # yellow
    set_text_style(a, fill=None); px = d[0].get_pixmap(dpi=72).pixel(int(r.x0) + 150, int(r.y0) + 25); assert min(px) > 240


def test_alignment_moves_the_text_inside_the_box(text_pdf):
    d = open_(text_pdf); a = add_box(d[0], (50, 300, 350, 360), "Hello", 14, width=0); xs = {}
    for name, q in zip(ALIGNS, range(3)):
        set_text_style(a, align=q); line = [r for t, r in baked_lines(d, 0) if t == "Hello"][0]; xs[name] = (line.x0, line.x1)
    assert xs["left"][0] < 70 and abs((xs["center"][0] + xs["center"][1]) / 2 - 200) < 6 and xs["right"][1] > 330


@pytest.mark.parametrize("page_no", [0, 1])
def test_resize_wraps_the_text_to_the_new_width(text_pdf, rotated_pdf, page_no):
    d = open_(text_pdf if page_no == 0 else rotated_pdf); p = d[page_no]
    a = add_box(p, (50, 300, 450, 420), LONG, 12, width=1)
    wide = [t for t, b in baked_lines(d, page_no) if b.y0 > 290]
    move_mark(p, a, (50, 300, 170, 460)); r = to_displayed(p, a.rect)
    assert r.width == pytest.approx(120, abs=1) and r.height == pytest.approx(160, abs=1)
    lines = [(t, b) for t, b in baked_lines(d, page_no) if b.y0 > 290]
    assert len(lines) > len(wide) and all(b.x1 <= 171 and b.x0 >= 49 for _, b in lines) and "Contract" in " ".join(t for t, _ in lines)


def test_typewriter_text_resizes_like_any_text_mark(text_pdf):
    d = open_(text_pdf); a = add_text(d[0], (100, 300), "A long typed line that must wrap when the box is made narrower", 12)
    move_mark(d[0], a, (100, 300, 180, 380)); lines = [t for t, b in baked_lines(d, 0) if b.y0 > 290]
    assert len(lines) >= 4 and to_displayed(d[0], a.rect).width == pytest.approx(80, abs=1)


@pytest.mark.parametrize("page_no", [0, 1, 2])
def test_callout_resize_keeps_the_arrow_tip(text_pdf, rotated_pdf, page_no):
    from pdfcore.marks import _callout_parts
    d = open_(rotated_pdf if page_no else text_pdf); p = d[page_no]
    tip = (300, 420); c = add_callout(p, (100, 100, 250, 160), "Look at this", tip)

    def now():
        box, t = _callout_parts(p, c)
        return to_displayed(p, t), to_displayed(p, box)
    t0, b0 = now(); assert t0.distance_to(tip) < 2 and mark_box(p, c).width == pytest.approx(150, abs=1.5)
    move_mark(p, c, (100, 100, 330, 220))  # wider and taller
    t1, b1 = now(); assert t1.distance_to(tip) < 0.5 and b1.width == pytest.approx(230, abs=1) and b1.height == pytest.approx(120, abs=1)
    assert d.xref_get_key(c.xref, "IT")[1] == "/FreeTextCallout" and "Look at this" in " ".join(t for t, _ in baked_lines(d, page_no))
    move_mark(p, c, mark_box(p, c) + (40, 30, 40, 30))  # moved, same size: the arrow goes along
    t2, b2 = now(); assert (t2.x - t1.x, t2.y - t1.y) == pytest.approx((40, 30), abs=0.5)
    move_mark(p, c, (400, 600, 500, 650)); t3, b3 = now(); assert t3.distance_to(t2) < 0.5  # box far from the tip: still pointing at it


def test_callout_style_and_resize_survive_save(text_pdf, tmp_path):
    d = open_(text_pdf); c = add_callout(d[0], (100, 100, 250, 160), "Look", (300, 420), font="Courier New", fill=(1, 1, 0.8))
    move_mark(d[0], c, (100, 100, 200, 140)); set_text_style(c, align=1, fontsize=14)
    out = tmp_path / "c.pdf"; d.save(out); r = open_(out); pg = r[0]; a = pg.first_annot
    assert text_style(a)["font"] == "Courier New" and text_style(a)["align"] == 1 and mark_box(pg, a).width == pytest.approx(100, abs=1)
    assert "Look" in " ".join(t for t, _ in baked_lines(r, 0))


# ---- a text mark never hides what was typed: the box grows downward until the wrapped text fits -----------------

SENTENCE = "Contract price ₱1,250,000.00 - Señor"


def squeezed(text):
    import unicodedata
    return "".join(unicodedata.normalize("NFKC", text).split())  # NFKC: Times draws "fi" as one ligature; spaces and line breaks do not matter


def all_words_shown(d, page_no, text=SENTENCE):
    """Every character of the typed text is drawn, in order (a word wider than the box is broken across lines, which is fine)."""
    return squeezed(text) in squeezed(" ".join(t for t, _ in baked_lines(d, page_no)))


@pytest.fixture(params=[0, 1], ids=["normal", "rotated90"])
def page_of(request, text_pdf, rotated_pdf):
    d = open_(text_pdf if request.param == 0 else rotated_pdf)
    return d, d[request.param], request.param


def make_boxed(page, **kw):
    a = add_box(page, (60, 80, 400, 102), kw.pop("text", SENTENCE), kw.pop("fontsize", 14), kw.pop("color", (0, 0, 0)), kw.pop("width", 1),
                kw.pop("font", "Times New Roman"), (1, 1, 0.8), 1)
    return a


def test_the_clip_the_lead_found_is_gone_bigger_font(page_of):
    d, p, n = page_of; a = make_boxed(p); assert all_words_shown(d, n)
    h0 = mark_box(p, a).height; set_text_style(a, fontsize=18)
    assert all_words_shown(d, n) and mark_box(p, a).height > h0 and mark_box(p, a).width == pytest.approx(340, abs=1) and mark_box(p, a).y0 == pytest.approx(80, abs=1)


def test_narrower_box_grows_taller(page_of):
    d, p, n = page_of; a = make_boxed(p)
    move_mark(p, a, (60, 80, 60 + 340 * 0.4, 102))  # 40 % width, same height
    box = mark_box(p, a); assert all_words_shown(d, n) and box.height > 22 and box.width == pytest.approx(136, abs=1) and box.y0 == pytest.approx(80, abs=1)


@pytest.mark.parametrize("font", ["Arial", "Times New Roman", "Courier New"])
def test_a_wider_font_grows_the_box(page_of, font):
    d, p, n = page_of; a = make_boxed(p, font="Arial", fontsize=12, text=SENTENCE + " and more words after")
    move_mark(p, a, (60, 80, 250, 100)); set_text_style(a, font=font, fontsize=16)
    assert all_words_shown(d, n, SENTENCE + " and more words after")


def test_a_typewriter_text_made_narrower_keeps_every_word(page_of):
    d, p, n = page_of; a = add_text(p, (60, 80), "A long typed line that must wrap when the box is made narrower", 12)
    move_mark(p, a, (60, 80, 60 + 80, 80 + mark_box(p, a).height)); text = "A long typed line that must wrap when the box is made narrower"
    assert all_words_shown(d, n, text) and mark_box(p, a).height > 40


def test_a_taller_box_is_never_shrunk(page_of):
    d, p, n = page_of; a = make_boxed(p); move_mark(p, a, (60, 80, 400, 300)); assert mark_box(p, a).height == pytest.approx(220, abs=1)
    set_text_style(a, fontsize=16); set_text_style(a, font="Courier New"); move_mark(p, a, (60, 80, 300, 300))
    assert mark_box(p, a).height == pytest.approx(220, abs=1) and all_words_shown(d, n)


def test_a_plain_move_does_not_change_the_size(page_of):
    d, p, n = page_of; a = make_boxed(p); set_text_style(a, fontsize=18); size = (mark_box(p, a).width, mark_box(p, a).height)
    move_mark(p, a, mark_box(p, a) + (100, 100, 100, 100)); box = mark_box(p, a)
    assert (box.width, box.height) == pytest.approx(size, abs=0.01) and box.x0 == pytest.approx(160, abs=1)


def test_longer_text_typed_into_a_mark_grows_the_box(page_of):
    d, p, n = page_of; a = make_boxed(p); text = SENTENCE + " and a good deal more than fits on one line of this narrow box here"
    set_mark_text(a, text); assert all_words_shown(d, n, text) and mark_box(p, a).height > 22


def test_a_small_box_dragged_for_a_long_text_grows_at_creation(page_of):
    d, p, n = page_of; text = "This text is far longer than the little box that was dragged for it"
    a = add_box(p, (60, 80, 160, 100), text, 12, width=1); assert all_words_shown(d, n, text) and mark_box(p, a).height > 40


def test_a_callout_grows_downward_and_the_tip_stays(page_of):
    from pdfcore.marks import _callout_parts
    d, p, n = page_of; c = add_callout(p, (60, 80, 250, 104), "Look", (400, 300), 12, width=1)
    text = "Look at this amount: ₱1,250,000.00 for Señor Juan, due on delivery"; set_mark_text(c, text)
    t0 = to_displayed(p, _callout_parts(p, c)[1]); move_mark(p, c, (60, 80, 140, mark_box(p, c).y1)); set_text_style(c, fontsize=16)
    t1 = to_displayed(p, _callout_parts(p, c)[1])
    assert all_words_shown(d, n, text) and t1.distance_to(t0) < 0.5 and mark_box(p, c).y0 == pytest.approx(80, abs=1) and d.xref_get_key(c.xref, "IT")[1] == "/FreeTextCallout"


def test_grown_boxes_survive_save(page_of, tmp_path):
    d, p, n = page_of; a = make_boxed(p); move_mark(p, a, (60, 80, 150, 102)); set_text_style(a, font="Courier New", fontsize=15)
    out = tmp_path / "g.pdf"; d.save(out); saved = open_(out)
    assert all_words_shown(saved, n) and mark_box(saved[n], saved[n].first_annot).height > 40


def test_a_word_wider_than_the_box_widens_it_instead_of_being_cut_off(page_of):
    from pdfcore.marks import needed_size
    d, p, n = page_of; a = make_boxed(p)
    move_mark(p, a, (60, 80, 100, 102))  # 40 pt wide: the amount is wider than that
    box = mark_box(p, a); widest = max(__import__("pdfcore.marks", fromlist=["_width"])._width(w, 14, "Times New Roman") for w in SENTENCE.split())
    assert box.width >= widest and box.x0 == pytest.approx(60, abs=1) and all_words_shown(d, n)
    set_text_style(a, fontsize=30); assert all_words_shown(d, n) and mark_box(p, a).width > box.width  # a bigger size needs a wider box too
    assert needed_size("a b", 12, "Arial", 500)[0] == 500  # a box that is wide enough is left as it is
