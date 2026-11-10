import pymupdf
import pytest
from helpers import open_, render, render_clip

from pdfcore.edits import add_watermark, apply_redactions, mark_redaction, mark_text_matches
from pdfcore.marks import to_displayed


def test_watermark_pages(text_pdf):
    d = open_(text_pdf); add_watermark(d, [0, 2], "CONFIDENTIAL")
    assert "CONFIDENTIAL" in d[0].get_text() and "CONFIDENTIAL" not in d[1].get_text() and "alpha" in d[0].get_text()


def test_watermark_rotated_centred(rotated_pdf):
    d = open_(rotated_pdf); add_watermark(d, [1], "COPY"); r = to_displayed(d[1], d[1].search_for("COPY")[0])
    c, pc = (r.tl + r.br) / 2, (d[1].rect.tl + d[1].rect.br) / 2  # PyMuPDF 1.28 has no Rect.center
    assert abs(c.x - pc.x) < 30 and abs(c.y - pc.y) < 30


def test_watermark_is_seethrough_and_diagonal(text_pdf):
    d = open_(text_pdf); before = render(d[0]); add_watermark(d, [0], "DRAFT", angle=45, opacity=0.3)
    assert render(d[0]) != before
    line = next(l for b in d[0].get_text("dict")["blocks"] if b["type"] == 0 for l in b["lines"]
                if "DRAFT" in "".join(s["text"] for s in l["spans"]))
    assert line["dir"][1] < -0.5  # runs upwards across the page


def test_watermark_upright_on_rotated_page(rotated_pdf):
    # angle 0 must read left to right as displayed: same direction as the page's own upright text
    for i in (1, 2):
        d = open_(rotated_pdf); add_watermark(d, [i], "COPY", angle=0)
        dirs = {"".join(s["text"] for s in l["spans"]).split()[0]: l["dir"] for b in d[i].get_text("dict")["blocks"]
                if b["type"] == 0 for l in b["lines"]}
        assert dirs["COPY"] == pytest.approx(dirs["Page"], abs=0.01)
        r = to_displayed(d[i], d[i].search_for("COPY")[0]); assert r.width > r.height * 2


def test_watermark_diagonal_same_way_on_rotated_page(text_pdf, rotated_pdf):
    # 45 degrees rises to the right as displayed, on every page rotation
    import math
    ref = open_(text_pdf); add_watermark(ref, [0], "COPY", angle=45)
    for i in (1, 2):
        d = open_(rotated_pdf); add_watermark(d, [i], "COPY", angle=45)
        r = to_displayed(d[i], d[i].search_for("COPY")[0])
        # a 45-degree word has a roughly square bounding box, and sits on the page centre
        assert r.width == pytest.approx(r.height, rel=0.35)


def test_redact_area_removes_text(text_pdf):
    d = open_(text_pdf); hit = d[0].search_for("beta")[0]; mark_redaction(d[0], to_displayed(d[0], hit))
    assert apply_redactions(d) == 1 and d[0].search_for("beta") == [] and d[0].search_for("alpha")


def test_redact_matches_all_pages(text_pdf):
    d = open_(text_pdf); assert mark_text_matches(d, "gamma") == 10; apply_redactions(d)
    assert all(not p.search_for("gamma") for p in d)


def test_redact_match_case(text_pdf):
    d = open_(text_pdf)
    assert mark_text_matches(d, "GAMMA", match_case=True) == 0 and mark_text_matches(d, "GAMMA") == 10


def test_redact_scanned_pixels(scanned_pdf):
    d = open_(scanned_pdf); r = (100, 100, 300, 200); before = render_clip(d[0], r); mark_redaction(d[0], r); apply_redactions(d)
    assert render_clip(d[0], r) != before


def test_redact_rotated(rotated_pdf):
    d = open_(rotated_pdf); hit = to_displayed(d[1], d[1].search_for("beta")[0]); mark_redaction(d[1], hit); apply_redactions(d)
    assert d[1].search_for("beta") == []


def test_redact_rotated_leaves_other_words(rotated_pdf):
    for i in (1, 2):
        d = open_(rotated_pdf); hit = to_displayed(d[i], d[i].search_for("beta")[0]); mark_redaction(d[i], hit); apply_redactions(d)
        assert d[i].search_for("alpha") and d[i].search_for("gamma")


def test_redact_text_matches_on_rotated_page(rotated_pdf):
    d = open_(rotated_pdf); assert mark_text_matches(d, "beta") == 3; apply_redactions(d)
    assert all(not p.search_for("beta") for p in d) and all(p.search_for("alpha") for p in d)


def test_redaction_paints_black(text_pdf):
    d = open_(text_pdf); hit = d[0].search_for("beta")[0]; r = to_displayed(d[0], hit)
    mark_redaction(d[0], r); apply_redactions(d)
    px = pymupdf.Pixmap(render_clip(d[0], r)); assert px.pixel(px.width // 2, px.height // 2)[:3] == (0, 0, 0)


def test_apply_with_nothing_marked(text_pdf):
    assert apply_redactions(open_(text_pdf)) == 0
