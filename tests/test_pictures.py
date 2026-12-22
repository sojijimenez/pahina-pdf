"""pdfcore/pictures.py: a picture as PDF pages, upright and fitted to paper (or at its own size)."""
import struct

import cv2
import numpy as np
import pymupdf
import pytest
from helpers import make_png

from pdfcore import pictures
from pdfcore.pageops import merge

RED, BLUE = (255, 0, 0), (0, 0, 255)


def make_jpg(path, w, h, orientation=None):
    """A blue picture with a red top-left quarter (as stored), with the camera's "which way up" note if given."""
    img = np.zeros((h, w, 3), np.uint8)
    img[:] = BLUE[::-1]  # OpenCV counts blue first
    img[:h // 2, :w // 2] = RED[::-1]
    data = cv2.imencode(".jpg", img)[1].tobytes()
    if orientation:
        tiff = b"II*\x00" + struct.pack("<IHHHIHHI", 8, 1, 0x0112, 3, 1, orientation, 0, 0)
        app1 = b"Exif\x00\x00" + tiff
        data = data[:2] + b"\xff\xe1" + struct.pack(">H", len(app1) + 2) + app1 + data[2:]
    path.write_bytes(data)
    return str(path)


def red_corner(page):
    """Which quarter of the page is red: "tl", "tr", "bl" or "br"."""
    pix = page.get_pixmap(dpi=36)
    found = [name for name, fx, fy in (("tl", .25, .25), ("tr", .75, .25), ("bl", .25, .75), ("br", .75, .75))
             if pix.pixel(int(pix.width * fx), int(pix.height * fy))[0] > 200
             and pix.pixel(int(pix.width * fx), int(pix.height * fy))[2] < 80]
    assert len(found) == 1, found
    return found[0]


def size(page):
    return round(page.rect.width), round(page.rect.height)


@pytest.mark.parametrize("name", ["a.png", "A.JPG", "b.jpeg", "c.bmp", "d.tif", "e.tiff", "f.gif"])
def test_picture_names(name):
    assert pictures.is_picture(name)


def test_other_names_are_not_pictures():
    assert not pictures.is_picture("a.pdf") and not pictures.is_picture("png")


# the red quarter starts top left as stored; the camera note says how to turn or mirror it
@pytest.mark.parametrize("orientation, corner, upright", [
    (None, "tl", False), (1, "tl", False), (2, "tr", False), (3, "br", False), (4, "bl", False),
    (5, "tl", True), (6, "tr", True), (7, "br", True), (8, "bl", True)])
def test_photo_is_turned_upright(tmp_path, orientation, corner, upright):
    path = make_jpg(tmp_path / "p.jpg", 400, 300, orientation)
    page = pictures.to_doc(path)[0]
    assert size(page) == ((595, 842) if upright else (842, 595))
    box = page.get_image_rects(page.get_images()[0][0])[0]
    assert (box.height > box.width) == upright
    # the picture fills most of the page, so the page's quarters are the picture's
    assert red_corner(page) == corner


def test_turned_photo_keeps_its_jpeg_bytes(tmp_path):
    path = make_jpg(tmp_path / "p.jpg", 400, 300, 6)
    doc = pictures.to_doc(path)
    assert doc.extract_image(doc[0].get_images()[0][0])["ext"] == "jpeg"


@pytest.mark.parametrize("paper, expected", [("A4", (595, 842)), ("Letter", (612, 792)), ("Long", (612, 936))])
def test_fitted_to_paper(tmp_path, paper, expected):
    page = pictures.to_doc(make_png(tmp_path / "tall.png", 600, 800), paper)[0]
    assert size(page) == expected
    box = page.get_image_rects(page.get_images()[0][0])[0]
    assert box in page.rect + (-1, -1, 1, 1)
    assert box.width / box.height == pytest.approx(600 / 800, rel=.01)  # not stretched
    assert abs(box.width - expected[0]) < 1 or abs(box.height - expected[1]) < 1  # as big as it can be
    assert box.x0 + box.x1 == pytest.approx(expected[0], abs=1) and box.y0 + box.y1 == pytest.approx(expected[1], abs=1)


def test_wide_picture_gets_a_wide_page(tmp_path):
    assert size(pictures.to_doc(make_png(tmp_path / "w.png", 800, 600), "Letter")[0]) == (792, 612)


def test_keep_picture_size(tmp_path):
    page = pictures.to_doc(make_png(tmp_path / "w.png", 800, 600), None)[0]
    assert size(page) == (600, 450)  # 96 dots per inch
    assert size(pictures.to_doc(make_jpg(tmp_path / "p.jpg", 400, 300, 6), None)[0]) == (225, 300)


def test_very_large_photo(tmp_path):
    path = make_jpg(tmp_path / "big.jpg", 9000, 12000)
    assert size(pictures.to_doc(path)[0]) == (595, 842)
    wide = tmp_path / "huge.png"
    wide.write_bytes(cv2.imencode(".png", np.zeros((100, 24000, 3), np.uint8))[1].tobytes())
    w, h = size(pictures.to_doc(str(wide), None)[0])
    assert w == 14400 and h == 60  # the biggest page a PDF allows


def test_tiff_with_several_pages(tmp_path):
    frames = [np.full((100, 60, 3), v, np.uint8) for v in (0, 128, 255)]
    path = tmp_path / "scan.tif"
    ok, data = cv2.imencodemulti(".tif", frames)
    assert ok
    path.write_bytes(data.tobytes())
    assert pictures.page_count(str(path)) == 3 == pictures.to_doc(str(path)).page_count


def test_see_through_png_and_unusual_names(tmp_path):
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 40), True)
    pix.set_rect(pix.irect, (0, 0, 0, 0))
    path = tmp_path / "Se\u00f1or \u20b1.png"
    path.write_bytes(pix.tobytes("png"))
    page = pictures.to_doc(str(path))[0]
    assert page.get_pixmap(dpi=20).pixel(50, 80) == (255, 255, 255)


@pytest.mark.parametrize("data", [b"", b"nope", b"\xff\xd8\xff\xe0half", b"\x89PNG\r\n\x1a\nbroken", b"II*\x00junk"])
def test_damaged_picture(tmp_path, data):
    for name in ("bad.jpg", "bad.tif"):
        path = tmp_path / name
        path.write_bytes(data)
        with pytest.raises(pictures.PictureError, match="damaged"):
            pictures.to_doc(str(path))
        with pytest.raises(pictures.PictureError):
            pictures.page_count(str(path))


def test_missing_picture(tmp_path):
    with pytest.raises(pictures.PictureError, match="cannot be read"):
        pictures.to_doc(str(tmp_path / "gone.png"))


def test_merge_mixes_pictures_and_pdfs_in_order(tmp_path, text_pdf):
    a, b = make_png(tmp_path / "a.png", 800, 600), make_jpg(tmp_path / "b.jpg", 400, 300, 6)
    out = merge([(pictures.to_doc(a, "Letter"), None), (text_pdf, [0, 1]), (pictures.to_doc(b, "Letter"), None)])
    assert out.page_count == 4
    assert [size(p) for p in out] == [(792, 612), (595, 842), (595, 842), (612, 792)]  # PDF pages keep their size
    assert "Page 2" in out[2].get_text() and out[0].get_images() and out[3].get_images()
