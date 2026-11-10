"""The shared fixtures must be what the plan says, or later tests prove nothing."""
import pymupdf
import pytest
from conftest import KNOWN_INVOICE_POS
from helpers import labels, open_, red_ratio, render, render_clip, make_red_png


def test_text_pdf(text_pdf):
    d = open_(text_pdf)
    assert d.page_count == 10 and labels(d) == [str(i) for i in range(1, 11)]
    assert "alpha beta gamma" in d[4].get_text() and d[0].rect == pymupdf.Rect(0, 0, 595, 842)


def test_rotated_pdf_reads_upright(rotated_pdf):
    d = open_(rotated_pdf)
    assert [p.rotation for p in d] == [0, 90, 270]
    for p in d:
        hit = p.search_for("alpha")[0] * p.rotation_matrix
        assert hit.width > hit.height and hit.tl.distance_to((72, 100)) < 20
        # text is upright (not mirrored or upside down): the render has ink under it
        assert render_clip(p, (60, 60, 200, 120)) != render_clip(p, (300, 500, 440, 560))


def test_scanned_pdf_is_only_pictures(scanned_pdf):
    d = open_(scanned_pdf)
    assert d.page_count == 2 and d[1].rotation == 90
    assert all(p.get_text().strip() == "" and len(p.get_images()) == 1 for p in d)
    assert d[1].rect.width > d[1].rect.height
    assert KNOWN_INVOICE_POS[0] == pytest.approx(72, abs=4) and 110 < KNOWN_INVOICE_POS[1] < 130


def test_bookmarks_encrypted_table_big(bookmarks_pdf, encrypted_pdf, table_pdf, big_pdf):
    b = open_(bookmarks_pdf)
    assert b.page_count == 6 and [t[2] for t in b.get_toc()] == [1, 3, 5]
    e = open_(encrypted_pdf)
    assert e.needs_pass and e.authenticate("secret") and e.page_count == 3
    t = open_(table_pdf)[0].find_tables().tables
    assert len(t) == 1 and t[0].extract()[0][0] == "Item" and len(t[0].extract()) == 3
    assert open_(big_pdf).page_count == 1000


def test_red_png_helpers(tmp_path):
    p = tmp_path / "r.png"
    make_red_png(p)
    d = pymupdf.open()
    page = d.new_page(width=200, height=200)
    page.insert_image(pymupdf.Rect(0, 0, 100, 50), filename=str(p))
    assert red_ratio(render(page), (0, 0, 100, 50)) > 0.95 and red_ratio(render(page), (120, 120, 190, 190)) == 0


def test_qapp_and_settings(qapp, tmp_settings):
    from PySide6.QtCore import QSettings

    def ini():
        return QSettings(QSettings.IniFormat, QSettings.UserScope, "PahinaPDF", "PahinaPDF")

    ini().setValue("k", "v")
    assert ini().value("k") == "v"
    assert list(tmp_settings.rglob("*.ini"))
