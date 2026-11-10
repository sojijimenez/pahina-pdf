import pymupdf
import pytest
from helpers import open_, open_bytes, render

from pdfcore.compress import LEVELS, compress


@pytest.fixture
def jpeg_scan_pdf(scanned_pdf, tmp_path):
    """Two pages that are a 300-dpi JPEG, as scanners usually make them. (The shared scanned_pdf stores a raw
    picture that flate squeezes to 46 KB, so basic compress would already beat JPEG re-encoding there.)"""
    src = open_(scanned_pdf); doc = pymupdf.open()
    for i in range(2):
        jpg = src[i].get_pixmap(dpi=300).tobytes("jpeg", jpg_quality=95)
        page = doc.new_page(width=595, height=842); page.insert_image(page.rect, stream=jpg)
    path = tmp_path / "jpeg_scan.pdf"; doc.save(path)
    return str(path)


def test_basic_lossless(text_pdf):
    d = open_(text_pdf); out = open_bytes(compress(d, "basic"))
    assert out.page_count == 10 and out[3].get_text() == d[3].get_text()


def test_strong_smaller(jpeg_scan_pdf):
    d = open_(jpeg_scan_pdf); sizes = [len(compress(d, lv)) for lv in ("basic", "high", "medium", "low")]
    assert sizes[1] < sizes[0] and sizes[3] <= sizes[2] <= sizes[1]


def test_does_not_touch_input(jpeg_scan_pdf):
    # tobytes() differs call to call (random file ID), so compare what compress could change: the pictures
    d = open_(jpeg_scan_pdf); img = d.get_page_images(0)[0]; before = (d.xref_length(), img, d.xref_stream_raw(img[0]))
    compress(d, "low")
    assert (d.xref_length(), d.get_page_images(0)[0], d.xref_stream_raw(img[0])) == before and not d.is_dirty


def test_output_opens_and_keeps_page_size(jpeg_scan_pdf):
    out = open_bytes(compress(open_(jpeg_scan_pdf), "low"))
    assert out.page_count == 2 and out[0].rect == open_(jpeg_scan_pdf)[0].rect and render(out[0])


def test_unknown_level(text_pdf):
    with pytest.raises(ValueError):
        compress(open_(text_pdf), "extreme")


def test_levels():
    assert LEVELS == {"basic": None, "high": (200, 80), "medium": (150, 65), "low": (100, 50)}


@pytest.mark.parametrize("level", ["basic", "low"])
def test_encrypted_stays_protected(encrypted_pdf, level):
    d = pymupdf.open(encrypted_pdf); assert d.authenticate("secret")
    out = open_bytes(compress(d, level, password="secret"))
    assert out.needs_pass and out.authenticate("secret")
    assert out.page_count == 3 and out[1].get_text() == d[1].get_text()


def test_encrypted_without_password_refused(encrypted_pdf):
    d = pymupdf.open(encrypted_pdf); d.authenticate("secret")
    with pytest.raises(ValueError) as e:
        compress(d, "basic")
    assert "password" in str(e.value).lower()


def test_pdfdoc_exposes_password(encrypted_pdf, text_pdf):
    from pdfcore.document import PdfDoc
    assert PdfDoc.open(encrypted_pdf, "secret").password == "secret" and PdfDoc.open(text_pdf).password is None
