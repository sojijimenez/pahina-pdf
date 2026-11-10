"""Text marks drawn by the app from Windows' own fonts: Arial, Times New Roman, Courier New, each regular, bold, italic and bold italic,
with underline. The app writes every text mark's appearance itself, as an embedded subset of the font file."""
import re
import unicodedata

import pymupdf
import pytest
from fontTools.ttLib import TTFont
from helpers import baked_lines

from pdfcore import textfont
from pdfcore.document import PdfDoc
from pdfcore.marks import (
    FONTS, add_box, add_callout, add_text, mark_box, move_mark, set_mark_text, set_text_style, text_style, to_displayed,
)

PESO = "₱1,250,000.00 Señor"
LONG = "Contract price ₱1,250,000.00 for Señor Juan, to be paid on delivery of the whole item"
FACES = [(family, bold, italic) for family in textfont.FAMILIES for bold in (False, True) for italic in (False, True)]
FACE_IDS = [f"{family.replace(' ', '')}{'-bold' if b else ''}{'-italic' if i else ''}" for family, b, i in FACES]
ROTATIONS = [0, 90, 180, 270]
pytestmark = pytest.mark.skipif(not all(textfont.available(f, b, i) for f, b, i in FACES), reason="this PC lacks some Windows font files")


def page_with(rotation=0, width=595, height=842):
    d = pymupdf.open(); p = d.new_page(width=width, height=height); p.set_rotation(rotation)
    return d, p


def squeezed(text):
    return "".join(unicodedata.normalize("NFKC", text).split())


def drawn(d, page_no=0):
    return squeezed(" ".join(t for t, _ in baked_lines(d, page_no)))


def ps_name(face):
    return TTFont(textfont.path(*face), lazy=True)["name"].getDebugName(6)


def ap_font(doc, annot):
    """(BaseFont of the font the mark's appearance uses, its embedded font file as bytes or None)."""
    ap = int(doc.xref_get_key(annot.xref, "AP/N")[1].split()[0])
    res = doc.xref_get_key(ap, "Resources/Font")[1]
    xref = int(re.search(r"(\d+) 0 R", res).group(1))
    base = doc.xref_get_key(xref, "BaseFont")[1].lstrip("/")
    if "Type0" not in doc.xref_get_key(xref, "Subtype")[1]:
        return base, None
    cid = int(re.search(r"(\d+) 0 R", doc.xref_get_key(xref, "DescendantFonts")[1]).group(1))
    desc = re.search(r"(\d+) 0 R", doc.xref_get_key(cid, "FontDescriptor")[1])
    file_ = re.search(r"(\d+) 0 R", doc.xref_get_key(int(desc.group(1)), "FontFile2")[1]) if desc else None
    return base, (doc.xref_stream(int(file_.group(1))) if file_ else None)


def is_ours(doc, annot, face=None):
    base, data = ap_font(doc, annot)
    return base.startswith("PAHINA+") and data is not None and (face is None or base == "PAHINA+" + ps_name(face))


def ink(page, clip, dpi=150):
    pix = page.get_pixmap(dpi=dpi, clip=clip, colorspace=pymupdf.csGRAY)
    return sum(255 - v for v in pix.samples) / 255, pix


@pytest.fixture(params=ROTATIONS, ids=[f"rotate{r}" for r in ROTATIONS])
def doc_page(request):
    d, p = page_with(request.param)
    yield d, p, request.param


# ---- every font, every style, underline, every rotation --------------------------------------------------------------

@pytest.mark.parametrize("underline", [False, True], ids=["plain", "underlined"])
@pytest.mark.parametrize("face", FACES, ids=FACE_IDS)
def test_every_face_is_drawn_from_its_own_font_file_on_every_rotation(face, underline, tmp_path):
    family, bold, italic = face
    for rot in ROTATIONS:
        d, p = page_with(rot)
        a = add_box(p, (60, 100, 340, 170), PESO, 14, (0, 0, 0.5), 1, family, (1, 1, 0.8), 0, bold, italic, underline)
        st = text_style(a)
        assert (st["font"], st["bold"], st["italic"], st["underline"]) == (family, bold, italic, underline)
        assert is_ours(d, a, face), (rot, ap_font(d, a)[0])
        assert squeezed(PESO) in drawn(d), rot  # every character, in order
        sub = pymupdf.Font(fontbuffer=ap_font(d, a)[1]); assert sub.has_glyph(0x20B1) and sub.has_glyph(0xF1)
    out = tmp_path / "f.pdf"; d.save(out); saved = pymupdf.open(str(out)); pg = saved[0]; b = pg.first_annot
    assert is_ours(saved, b, face) and squeezed(PESO) in drawn(saved) and text_style(b)["font"] == family and text_style(b)["underline"] == underline


@pytest.mark.parametrize("face", FACES, ids=FACE_IDS)
def test_the_letters_are_that_files_glyphs_glyph_for_glyph(face, doc_page):
    """The mark's picture equals the same text drawn straight from the .ttf by PyMuPDF (on every rotation)."""
    family, bold, italic = face
    d, p, rot = doc_page
    size, box = 14, pymupdf.Rect(60, 100, 330, 140)
    add_box(p, tuple(box), PESO, size, (0, 0, 0), 0, family, None, 0, bold, italic)
    ref, rp = page_with(rot); pad = textfont.pad(0); base = box.y0 + pad + 0.95 * size
    rp.insert_text(pymupdf.Point(box.x0 + pad, base) * rp.derotation_matrix, PESO, fontsize=size, fontname="f", fontfile=textfont.path(*face), rotate=rot)
    clip = pymupdf.Rect(50, 90, 340, 150)
    got, want = ink(p, clip)[1], ink(rp, clip)[1]
    assert (got.width, got.height) == (want.width, want.height)
    diff = sum(abs(x - y) for x, y in zip(got.samples, want.samples)) / len(got.samples)
    total = sum(255 - x for x in got.samples) / len(got.samples)
    assert total > 1.5 and diff < 0.12 * total


@pytest.mark.parametrize("face", [("Arial", False, False), ("Times New Roman", True, True), ("Courier New", True, False)], ids=["arial", "times-bi", "courier-bold"])
@pytest.mark.parametrize("rot", ROTATIONS)
def test_the_underline_is_a_line_under_the_text_in_the_text_colour(face, rot):
    family, bold, italic = face
    box = pymupdf.Rect(60, 100, 330, 150); size = 16
    d, p = page_with(rot); a = add_box(p, tuple(box), "Underlined words", size, (1, 0, 0), 0, family, None, 0, bold, italic, False)
    d2, p2 = page_with(rot); add_box(p2, tuple(box), "Underlined words", size, (1, 0, 0), 0, family, None, 0, bold, italic, True)
    m = textfont.metrics(textfont.path(*face)); width = textfont.line_width(m, "Underlined words", size)
    base = box.y0 + textfont.pad(0) + 0.95 * size; line_y = base + m.underline_at * size
    # a strip just under the baseline, as displayed, holds the line in the underlined page and not in the plain one
    strip = pymupdf.Rect(box.x0 + textfont.pad(0), line_y - 1.5, box.x0 + textfont.pad(0) + width, line_y + 1.5)
    plain, with_line = ink(p, strip, 300)[0], ink(p2, strip, 300)[0]
    assert with_line > plain + width * max(m.underline_thickness * size, 0.3) * (300 / 72) ** 2 * 0.3  # a good part of the line's own ink is new (descenders hide the rest)
    # and it is red, like the text
    pix = p2.get_pixmap(dpi=300, clip=strip, colorspace=pymupdf.csRGB); px = [pix.samples[i:i + 3] for i in range(0, len(pix.samples), 3)]
    reds = [c for c in px if c[0] > 200 and c[1] < 90 and c[2] < 90]
    assert len(reds) > 20


def test_underline_is_off_unless_asked_and_toggles_alone(doc_page):
    d, p, rot = doc_page
    a = add_box(p, (60, 100, 340, 170), PESO, 14, (0, 0, 0), 1, "Arial")
    assert not text_style(a)["underline"]
    set_text_style(a, underline=True); st = text_style(a); assert st["underline"] and not st["bold"] and not st["italic"]
    set_text_style(a, bold=True); st = text_style(a); assert st["underline"] and st["bold"] and not st["italic"] and is_ours(d, a, ("Arial", True, False))
    set_text_style(a, underline=False, bold=False, italic=True); st = text_style(a)
    assert not st["underline"] and not st["bold"] and st["italic"] and is_ours(d, a, ("Arial", False, True))


def test_five_marks_in_each_font_add_under_100_kb():
    for family in textfont.FAMILIES:
        d, p = page_with(); base = len(d.tobytes(garbage=1, deflate=True))
        for i in range(5):
            add_box(p, (60, 60 + i * 80, 400, 120 + i * 80), LONG, 12, (0, 0, 0), 1, family, None, 0, i % 2 == 0, i % 3 == 0, i == 1)
        grown = len(d.tobytes(garbage=1, deflate=True)) - base
        assert 0 < grown < 100_000, (family, grown)


def test_an_earlier_helvetica_mark_becomes_arial_on_its_next_change(doc_page):
    d, p, rot = doc_page
    a = add_box(p, (60, 100, 330, 160), PESO, 14, (0, 0, 0), 1, "Helvetica")
    d.xref_set_key(a.xref, textfont.MARKER, "null"); d.xref_set_key(a.xref, textfont.OBJECTS, "null")
    d.xref_set_key(a.xref, "RC", "null"); d.xref_set_key(a.xref, "DS", "null")  # exactly what an earlier build wrote (no /RC or /DS then)
    assert text_style(a)["font"] == "Arial"
    a.update(fontname="tiro"); assert text_style(a)["font"] == "Times New Roman"  # (/TiRo, no marker)
    set_text_style(a, fontsize=16); assert is_ours(d, a, ("Times New Roman", False, False)) and squeezed(PESO) in drawn(d)


@pytest.mark.parametrize("what", ["bold", "italic", "underline", "font"])
def test_each_toggle_is_one_undo_step_and_redo_brings_it_back(what, tmp_path):
    d0, p0 = page_with(90); path = tmp_path / "u.pdf"; d0.save(path)
    pdf = PdfDoc.open(str(path)); pdf.checkpoint(); add_box(pdf.doc[0], (60, 100, 330, 160), PESO, 14, (0, 0, 0), 1, "Arial")
    pdf.checkpoint(); pg = pdf.doc[0]
    set_text_style(pg.first_annot, **{what: "Times New Roman" if what == "font" else True})
    after = text_style(pg.first_annot)
    pdf.undo(); pg = pdf.doc[0]; before = text_style(pg.first_annot)
    assert before[what] != after[what] and is_ours(pdf.doc, pg.first_annot) and squeezed(PESO) in drawn(pdf.doc)
    pdf.redo(); pg = pdf.doc[0]; assert text_style(pg.first_annot)[what] == after[what] and is_ours(pdf.doc, pg.first_annot)


# ---- sizing, wrapping, growing with the real face -------------------------------------------------------------------

def test_bold_is_wider_and_needs_more_room_than_regular():
    for family in textfont.FAMILIES:
        regular = textfont.needed_size(LONG, 12, family, False, False, 200, 1); bold = textfont.needed_size(LONG, 12, family, True, False, 200, 1)
        assert bold[1] >= regular[1] and textfont.metrics(textfont.path(family, True)).width(LONG, 12) > textfont.metrics(textfont.path(family)).width(LONG, 12) * 0.999


def test_a_bold_mark_grows_to_hold_its_wider_letters(doc_page):
    d, p, rot = doc_page
    a = add_box(p, (60, 100, 260, 130), LONG, 12, (0, 0, 0), 1, "Arial"); h0 = mark_box(p, a).height
    set_text_style(a, bold=True, fontsize=16); assert mark_box(p, a).height > h0 and squeezed(LONG) in drawn(d) and is_ours(d, a, ("Arial", True, False))


def test_wrap_breaks_at_spaces_cuts_a_longer_word_and_keeps_every_character():
    m = textfont.metrics(textfont.path("Courier New")); six = m.width("a", 10) + 1e-6  # 10 pt Courier New: 6.0009 pt a letter
    assert textfont.wrap("aaa bbb cc dddd", m, 10, 7 * six) == ["aaa bbb", "cc dddd"]
    assert textfont.wrap("one\ntwo three", m, 10, 5 * six) == ["one", "two", "three"]
    assert textfont.wrap("abcdefghij", m, 10, 4 * six) == ["abcd", "efgh", "ij"]
    assert "".join(textfont.wrap(LONG, textfont.metrics(textfont.path("Arial")), 12, 80)).replace(" ", "") == LONG.replace(" ", "")


@pytest.mark.parametrize("family", list(textfont.FAMILIES))
def test_alignment_places_the_text_exactly(family, doc_page):
    d, p, rot = doc_page
    box = pymupdf.Rect(60, 100, 400, 140); size = 14; a = add_box(p, tuple(box), "Hello", size, (0, 0, 0), 0, family)
    m = textfont.metrics(textfont.path(family)); w = m.width("Hello", size); pad = textfont.pad(0); got = {}
    for name, q in (("left", 0), ("center", 1), ("right", 2)):
        set_text_style(a, align=q); got[name] = [r for t, r in baked_lines(d, 0) if t == "Hello"][0]
    assert got["left"].x0 == pytest.approx(box.x0 + pad, abs=1.8) and got["right"].x1 == pytest.approx(box.x1 - pad, abs=1.8)
    assert (got["center"].x0 + got["center"].x1) / 2 == pytest.approx((box.x0 + box.x1) / 2, abs=1.8) and got["left"].width == pytest.approx(w, abs=2.5)


@pytest.mark.parametrize("family", list(textfont.FAMILIES))
def test_resize_wraps_and_grows_with_the_faces_own_widths(family, doc_page):
    d, p, rot = doc_page
    a = add_box(p, (60, 100, 400, 130), LONG, 12, (0, 0, 0), 1, family)
    move_mark(p, a, (60, 100, 60 + 340 * 0.4, 130)); box = mark_box(p, a)
    m = textfont.metrics(textfont.path(family)); lines = textfont.wrap(LONG, m, 12, box.width - 2 * textfont.pad(1))
    assert box.height >= len(lines) * 1.2 * 12 and squeezed(LONG) in drawn(d) and is_ours(d, a)
    move_mark(p, a, (60, 100, 90, 130)); narrow = mark_box(p, a)  # far narrower than the longest word
    assert narrow.width >= max(m.width(w, 12) for w in LONG.split()) and squeezed(LONG) in drawn(d)


def test_retyping_longer_text_grows_the_box_and_redraws(doc_page):
    d, p, rot = doc_page
    a = add_box(p, (60, 100, 330, 130), "Short", 12, (0, 0, 0), 1, "Times New Roman"); h0 = mark_box(p, a).height
    set_mark_text(a, LONG + " and a good deal more text than fits on one line")
    assert mark_box(p, a).height > h0 and squeezed(LONG) in drawn(d) and is_ours(d, a)


def test_a_typed_text_is_sized_to_its_own_letters(doc_page):
    d, p, rot = doc_page
    for family in textfont.FAMILIES:
        t = add_text(p, (60, 100), PESO, 15, (0, 0, 0), font=family)
        assert is_ours(d, t) and mark_box(p, t).width >= textfont.metrics(textfont.path(family)).width(PESO, 15)
        p.delete_annot(t)


def test_a_callout_draws_its_arrow_and_keeps_the_tip(doc_page):
    from pdfcore.marks import _callout_parts
    d, p, rot = doc_page
    tip = (400, 400); c = add_callout(p, (100, 100, 280, 160), "Look at this ₱5", tip, 12, (0.75, 0, 0), 1, "Times New Roman", (1, 0.95, 0.95), 0, True)
    assert is_ours(d, c) and d.xref_get_key(c.xref, "IT")[1] == "/FreeTextCallout"

    def dark(pt):
        pix = p.get_pixmap(dpi=144, clip=pymupdf.Rect(pt[0] - 2, pt[1] - 2, pt[0] + 2, pt[1] + 2), colorspace=pymupdf.csRGB)
        return any(pix.samples[i] > 140 and pix.samples[i + 1] < 90 for i in range(0, len(pix.samples), 3))
    box, t = _callout_parts(p, c); t0 = to_displayed(p, t); s = pymupdf.Point(*map(float, d.xref_get_key(c.xref, "CL")[1].strip("[]").split()[2:4]))
    start = to_displayed(p, s * p.transformation_matrix)
    assert dark(((t0.x + start.x) / 2, (t0.y + start.y) / 2)) and dark((t0.x, t0.y))
    move_mark(p, c, (100, 100, 360, 220)); t1 = to_displayed(p, _callout_parts(p, c)[1])
    assert t1.distance_to(t0) < 0.5 and is_ours(d, c) and "Look" in drawn(d)


# ---- a missing font file ---------------------------------------------------------------------------------------------

def test_without_the_fonts_marks_keep_mupdfs_drawing_and_the_text_stays(monkeypatch):
    monkeypatch.setattr(textfont, "FONTS_DIR", r"C:\no\such\folder")
    assert not any(textfont.available(f) for f in textfont.FAMILIES)
    d, p = page_with(90)
    for family in textfont.FAMILIES:
        a = add_box(p, (60, 100, 330, 160), PESO, 14, (0, 0, 0), 1, family)
        set_text_style(a, align=1, fontsize=16); move_mark(p, a, (60, 100, 200, 160))
        assert text_style(a)["font"] == family and not is_ours(d, a) and squeezed(PESO) in drawn(d)
        p.delete_annot(a)


def test_a_missing_style_file_falls_back_for_that_style_only(monkeypatch):
    real = textfont.path
    monkeypatch.setattr(textfont, "path", lambda family, bold=False, italic=False: "no-such/file.ttf" if (bold and family == "Arial") else real(family, bold, italic))
    d, p = page_with(); a = add_box(p, (60, 100, 330, 160), PESO, 14, (0, 0, 0), 1, "Arial")
    assert is_ours(d, a); set_text_style(a, bold=True)
    assert text_style(a)["bold"] and not is_ours(d, a) and squeezed(PESO) in drawn(d)
    set_text_style(a, bold=False); assert is_ours(d, a)


def test_the_font_table_names_the_three_families():
    assert list(FONTS) == ["Arial", "Times New Roman", "Courier New"] and set(textfont.LEGACY.values()) == set(FONTS)
