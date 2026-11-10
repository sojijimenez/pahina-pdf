"""A text mark keeps the turn it was made with. If the page is turned afterwards (Pages > Rotate) the mark turns with it, and
every later edit must still lay the text out in the mark's own direction, and never push the mark off the page."""
import unicodedata

import pymupdf
import pytest
from helpers import open_bytes

from pdfcore import textfont
from pdfcore.marks import (
    _unrotated_box, add_box, add_callout, add_text, mark_box, move_mark, set_mark_text, set_text_style, text_style, to_displayed,
)
from pdfcore.pageops import rotate_pages

PESO = "Contract price ₱1,250,000.00 Señor"
FONTS = ["Arial", "Times New Roman"] + (["Courier New"] if textfont.available("Courier New") else [])


def squeezed(text):
    return "".join(unicodedata.normalize("NFKC", text).split())


def baked(d, page_no=0):
    copy = open_bytes(d.tobytes()); copy.bake()
    return copy[page_no]


def drawn(d, page_no=0):
    return squeezed(baked(d, page_no).get_text())


def direction(d, page_no=0):
    """The direction the mark's text runs (a unit vector in unrotated page space), read from the burned-in page."""
    page = baked(d, page_no)
    for b in page.get_text("dict")["blocks"]:
        for l in b.get("lines", []):
            if "Contract" in "".join(s["text"] for s in l["spans"]):
                return tuple(round(v) for v in l["dir"])
    raise AssertionError("the mark's text is not on the page")


def inside(page, annot, tol=1.0):
    """The mark's rectangle lies within the page (unrotated space)."""
    r = pymupdf.Rect(annot.rect); full = page.rect * page.derotation_matrix
    return r.x0 >= full.x0 - tol and r.y0 >= full.y0 - tol and r.x1 <= full.x1 + tol and r.y1 <= full.y1 + tol


def make(font, made_on, kind):
    d = pymupdf.open(); p = d.new_page(width=595, height=842); p.set_rotation(made_on)
    if kind == "box":
        a = add_box(p, (60, 80, 330, 140), PESO, 14, (0, 0, 0), 1, font, (1, 1, 0.8), 1)
    elif kind == "text":
        a = add_text(p, (60, 80), PESO, 14, (0, 0, 0), 0, font, (1, 1, 0.8))
    else:
        a = add_callout(p, (60, 80, 300, 140), PESO, (400, 300), 14, (0, 0, 0), 1, font, (1, 1, 0.8), 1)
    return d, p, a


def inward(page, annot, dist):
    """A displayed offset that moves the mark towards the middle of the page (a person drags a mark onto the page, not off it)."""
    box, centre = mark_box(page, annot), page.rect
    return (dist if (centre.x0 + centre.x1) / 2 > (box.x0 + box.x1) / 2 else -dist,
            dist if (centre.y0 + centre.y1) / 2 > (box.y0 + box.y1) / 2 else -dist)


def narrow_along_the_text(page, annot, width):
    """Resize so the mark is `width` wide in the direction its text runs (whatever the page's turn), by the displayed rectangle a
    person would drag to."""
    r = _unrotated_box(page, annot)
    return to_displayed(page, pymupdf.Rect(r.x0, r.y0, r.x0 + width, r.y1)).normalize()


CASES = [(font, made_on, turn, kind) for font in FONTS for made_on in (0, 90) for turn in (90, 180, 270) for kind in ("box", "text", "callout")]
IDS = [f"{f.replace(' ', '')}-made{m}-turn{t}-{k}" for f, m, t, k in CASES]


@pytest.mark.parametrize("font,made_on,turn,kind", CASES, ids=IDS)
def test_edits_after_the_page_was_turned_keep_the_marks_direction_and_stay_on_the_page(font, made_on, turn, kind):
    d, p, a = make(font, made_on, kind)
    rotate_pages(d, [0], turn); p = d[0]; a = p.first_annot  # the page object changed: look the mark up again
    start = direction(d); assert squeezed(PESO) in drawn(d)
    for step, edit in enumerate([
        lambda: set_text_style(a, fontsize=18),
        lambda: set_text_style(a, fontsize=12, align=1),
        lambda: set_text_style(a, fill=None, width=3),
        lambda: move_mark(p, a, mark_box(p, a) + inward(p, a, 40) * 2),
        lambda: move_mark(p, a, narrow_along_the_text(p, a, 90)),
        lambda: set_mark_text(a, PESO + " and some more words to make it longer"),
        lambda: move_mark(p, a, mark_box(p, a) + inward(p, a, 25) * 2),
    ]):
        edit()
        assert direction(d) == start, f"step {step}: the text turned"
        assert inside(p, a), f"step {step}: the mark left the page: {a.rect}"
        assert squeezed(PESO) in drawn(d) or squeezed(PESO + " and some more words to make it longer") in drawn(d), f"step {step}: text lost"
    assert squeezed(PESO + " and some more words to make it longer") in drawn(d)


@pytest.mark.parametrize("font", FONTS)
def test_a_turned_mark_saves_and_reopens_with_every_character(font, tmp_path):
    d, p, a = make(font, 0, "box"); rotate_pages(d, [0], 90); p = d[0]; a = p.first_annot
    set_text_style(a, fontsize=17); move_mark(p, a, mark_box(p, a) + inward(p, a, 30) * 2); before = direction(d)
    out = tmp_path / "t.pdf"; d.save(out); saved = pymupdf.open(str(out)); page = saved[0]  # (keep the page: it owns the mark)
    assert direction(saved) == before and squeezed(PESO) in drawn(saved) and text_style(page.first_annot)["font"] == font


def test_a_mark_made_on_a_turned_page_is_still_upright_after_the_same_edits(tmp_path):
    for font in FONTS:
        d, p, a = make(font, 90, "box"); start = direction(d)
        set_text_style(a, fontsize=18); move_mark(p, a, narrow_along_the_text(p, a, 150)); set_mark_text(a, PESO + " more")
        assert direction(d) == start and inside(p, a) and squeezed(PESO + " more") in drawn(d)
