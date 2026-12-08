import pymupdf
import pytest
from conftest import KNOWN_INVOICE_POS
from helpers import open_, render

from pdfcore.marks import to_displayed
from pdfcore.ocr import ocr_document, tessdata_dir


def test_tessdata_present():
    import os
    assert os.path.getsize(os.path.join(tessdata_dir(), "eng.traineddata")) > 1_000_000


def test_ocr_makes_searchable(scanned_pdf):
    d = open_(scanned_pdf); assert d[0].get_text().strip() == ""
    assert ocr_document(d) == 2; assert d[0].search_for("Invoice")


def test_ocr_text_lines_up(scanned_pdf):
    d = open_(scanned_pdf); ocr_document(d, [0]); hit = d[0].search_for("Invoice")[0]
    assert hit.tl.distance_to(KNOWN_INVOICE_POS) < 6  # KNOWN_INVOICE_POS: where conftest drew the word
    assert hit.height == pytest.approx(27, abs=6) and hit.width == pytest.approx(108, abs=8)  # covers just the word


def test_ocr_rotated(scanned_pdf):
    d = open_(scanned_pdf); ocr_document(d, [1]); assert d[1].search_for("Total")


def test_ocr_rotated_lines_up_and_reads_every_word(scanned_pdf):
    d = open_(scanned_pdf); ocr_document(d, [1])
    for word in ("Invoice", "2026", "Total"):
        assert d[1].search_for(word), word
    # same words, same displayed place as on the upright page
    up = open_(scanned_pdf); ocr_document(up, [0])
    for word in ("Invoice", "2026", "Total"):
        a, b = to_displayed(d[1], d[1].search_for(word)[0]), up[0].search_for(word)[0]
        assert a.tl.distance_to(b.tl) < 4 and a.width == pytest.approx(b.width, abs=4), word


def test_ocr_text_reads_upright_on_rotated_page(scanned_pdf, rotated_pdf):
    d = open_(scanned_pdf); ocr_document(d, [1])
    line = next(l for b in d[1].get_text("dict")["blocks"] if b["type"] == 0 for l in b["lines"])
    ref = open_(rotated_pdf)[1]  # a /Rotate 90 page whose text is known to read upright
    ref_line = next(l for b in ref.get_text("dict")["blocks"] if b["type"] == 0 for l in b["lines"])
    assert line["dir"] == pytest.approx(ref_line["dir"], abs=0.01)


def test_ocr_invisible_and_small(scanned_pdf):
    d = open_(scanned_pdf); before_png = render(d[0]); before = len(d.tobytes(garbage=3, deflate=True)); ocr_document(d)
    assert render(d[0]) == before_png and len(d.tobytes(garbage=3, deflate=True)) < before * 1.10


def test_ocr_skips_text_pages(text_pdf):
    assert ocr_document(open_(text_pdf)) == 0


def test_ocr_text_pages_when_asked(text_pdf):
    d = open_(text_pdf); assert ocr_document(d, [0], skip_text_pages=False) == 1


def test_ocr_progress_and_cancel(scanned_pdf):
    d = open_(scanned_pdf); seen = []
    assert ocr_document(d, progress=lambda done, total: seen.append((done, total))) == 2 and seen == [(1, 2), (2, 2)]
    d = open_(scanned_pdf); assert ocr_document(d, cancel=lambda: True) == 0 and d[0].get_text().strip() == ""


_TABLE_ROWS = [("1.", "Jerome Ivan L. Opinaldo", "Cardiology"), ("2.", "Michelle Cleo S. Arizabal", "Radiology"),
               ("3.", "Shanice M. Cabotage", "Pediatrics"), ("4.", "Christian D. Tabernero", "Oncology")]


def _scanned_table():
    """A scanned page holding a ruled table: draw text and lines, render at 300 dpi, keep only the picture."""
    src = pymupdf.open(); page = src.new_page(width=595, height=420)
    x = [60, 90, 330, 520]
    for i, row in enumerate(_TABLE_ROWS):
        for c, cell in enumerate(row):
            page.insert_text((x[c] + 5, 60 + 22 * i + 15), cell, fontname="tiro", fontsize=11)
    for i in range(len(_TABLE_ROWS) + 1):
        page.draw_line((60, 60 + 22 * i), (520, 60 + 22 * i), width=1)
    for xx in x:
        page.draw_line((xx, 60), (xx, 60 + 22 * len(_TABLE_ROWS)), width=1)
    pic = pymupdf.open("png", page.get_pixmap(dpi=300).tobytes("png"))
    return pymupdf.open("pdf", pic.convert_to_pdf())


def test_ocr_reads_ruled_table():
    d = _scanned_table(); ocr_document(d)
    words = [w[4] for w in d[0].get_text("words")]
    assert "|" not in words, words
    for _, name, dept in _TABLE_ROWS:
        assert d[0].search_for(name), (name, words)
        assert d[0].search_for(dept), (dept, words)


def test_ocr_table_picture_unchanged():
    d = _scanned_table(); before = render(d[0]); ocr_document(d)
    assert render(d[0]) == before
