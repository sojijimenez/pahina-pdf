"""Signatures from a made-up picture, the saved list, sharpness on turned pages, and the locked copy (no Qt here)."""
import os

import cv2
import numpy as np
import pymupdf
import pytest

from pdfcore import signature
from pdfcore.document import PdfDoc, SaveError
from pdfcore.locked import save_locked_copy
from pdfcore.marks import add_box, add_markup, add_shape, add_signature, add_stamp, add_tick, is_signature, move_mark, to_displayed


def paper(path, w=600, h=300, orientation_noise=True):
    """A "photo" of a made-up signature: greyish, unevenly lit paper with one blue stroke and a dot."""
    img = np.zeros((h, w, 3), np.uint8)
    img[:] = np.linspace(235, 175, w, dtype=np.uint8)[None, :, None]  # a shadow across the sheet
    if orientation_noise:
        img = cv2.add(img, np.random.default_rng(1).integers(0, 8, img.shape, dtype=np.uint8))
    cv2.line(img, (100, 200), (500, 100), (150, 50, 20), 9, cv2.LINE_AA)  # BGR: blue ink
    cv2.circle(img, (300, 80), 8, (150, 50, 20), -1)
    cv2.imencode(".png", img)[1].tofile(str(path))
    return str(path)


def decode(png: bytes):
    return cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_UNCHANGED)


def test_clean_removes_the_paper_keeps_the_strokes_and_crops(tmp_path):
    img = decode(signature.clean(paper(tmp_path / "photo.png")))
    h, w = img.shape[:2]
    assert img.shape[2] == 4 and 390 < w < 440 and 110 < h < 160  # cropped to the ink
    alpha = img[:, :, 3]
    assert (alpha == 0).mean() > 0.85 and (alpha > 200).sum() > 2500  # paper gone, stroke kept
    ink = img[alpha == 255][:, :3].mean(axis=0)
    assert ink[0] > ink[2] + 60  # still blue


def test_clean_accepts_a_drawing_on_a_clear_background(tmp_path):
    img = np.zeros((200, 400, 4), np.uint8)
    cv2.line(img, (50, 150), (350, 50), (0, 0, 0, 255), 6, cv2.LINE_AA)
    cv2.imencode(".png", img)[1].tofile(str(tmp_path / "drawn.png"))
    out = decode(signature.clean(str(tmp_path / "drawn.png")))
    assert out.shape[1] < 340 and (out[:, :, 3] > 200).sum() > 1000 and (out[:, :, 3] == 0).mean() > 0.8


@pytest.mark.parametrize("value", [255, 20])
def test_clean_says_plainly_when_there_is_no_signature(tmp_path, value):
    cv2.imencode(".png", np.full((200, 300, 3), value, np.uint8))[1].tofile(str(tmp_path / "blank.png"))
    with pytest.raises(signature.SignatureError, match="paper"):
        signature.clean(str(tmp_path / "blank.png"))


def test_clean_says_plainly_when_the_file_is_not_a_picture(tmp_path):
    (tmp_path / "no.png").write_text("not a picture")
    with pytest.raises(signature.SignatureError, match="picture"):
        signature.clean(str(tmp_path / "no.png"))


def test_the_saved_list_keeps_its_own_copy_up_to_five(tmp_path):
    photo = paper(tmp_path / "photo.png")
    store = signature.SignatureStore(tmp_path / "data")
    first = store.add("Mine", signature.clean(photo))
    os.remove(photo)
    assert [s.name for s in store.list()] == ["Mine"] and os.path.exists(first.path)
    for i in range(4):
        store.add(f"More {i}", signature.clean(paper(tmp_path / "p.png")))
    with pytest.raises(signature.SignatureError, match="5"):
        store.add("Sixth", b"x")
    store.delete(first)
    again = signature.SignatureStore(tmp_path / "data")  # read back from disk
    assert [s.name for s in again.list()] == [f"More {i}" for i in range(4)] and not os.path.exists(first.path)


def test_a_damaged_list_is_treated_as_empty_and_blank_names_get_one(tmp_path):
    os.makedirs(tmp_path / "data")
    (tmp_path / "data" / "index.json").write_text("{broken")
    store = signature.SignatureStore(tmp_path / "data")
    assert store.list() == []
    assert store.add("  ", b"png").name == "Signature 1"


# ---- on the page --------------------------------------------------------------------------------

def arrow_png(path, w=900, h=300):
    """Fine vertical stripes on the left half: a picture that goes to mush when redrawn at low quality."""
    img = np.zeros((h, w, 4), np.uint8)
    img[:, : w // 2 : 4] = (0, 0, 0, 255)
    img[:, 1 : w // 2 : 4] = (0, 0, 0, 255)
    img[: h // 3, w // 2 :] = (0, 0, 255, 255)  # red block top right: shows which way up it is
    cv2.imencode(".png", img)[1].tofile(str(path))
    return str(path)


def image_sizes(doc):
    return sorted((int(doc.xref_get_key(x, "Width")[1]), int(doc.xref_get_key(x, "Height")[1]))
                  for x in range(1, doc.xref_length()) if doc.xref_get_key(x, "Subtype")[1] == "/Image")


@pytest.mark.parametrize("turn", [0, 90, 180, 270])
def test_a_picture_on_a_turned_page_keeps_full_quality_and_stands_upright(tmp_path, turn):
    doc = pymupdf.open()
    page = doc.new_page()
    page.set_rotation(turn)
    a = add_stamp(page, (100, 100, 250, 150), arrow_png(tmp_path / "s.png"))
    assert max(max(s) for s in image_sizes(doc)) == 900
    r = to_displayed(page, a.rect)
    assert (r.width, r.height) == (pytest.approx(150, abs=1), pytest.approx(50, abs=1))
    pix = page.get_pixmap()
    assert pix.pixel(int(r.x0 + 120), int(r.y0 + 6)) == (255, 0, 0)
    assert pix.pixel(int(r.x0 + 120), int(r.y0 + 40)) == (255, 255, 255)


def test_a_built_in_stamp_on_a_turned_page_is_drawn_finely():
    doc = pymupdf.open()
    page = doc.new_page()
    page.set_rotation(90)
    add_stamp(page, (100, 100, 260, 160), 0)
    assert max(max(s) for s in image_sizes(doc)) >= 600


def test_a_signature_is_marked_as_one_and_survives_save_and_move(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page()
    a = add_signature(page, (100, 100, 250, 200), arrow_png(tmp_path / "s.png"))
    xref = a.xref
    move_mark(page, a, pymupdf.Rect(200, 300, 500, 400))
    with pymupdf.open("pdf", doc.tobytes()) as saved:
        p = saved[0]
        mark = next(p.annots())
        assert is_signature(mark) and mark.rect.x0 == pytest.approx(200, abs=1)
        assert p.get_pixmap().pixel(440, 310) == (255, 0, 0)
    stamp = add_stamp(page, (10, 10, 100, 60), 0)
    assert xref and not is_signature(stamp)


# ---- locked copy ----------------------------------------------------------------------------------

def marked_pdf(tmp_path, password=None):
    doc = pymupdf.open()
    for turn in (0, 90, 180, 270):
        page = doc.new_page()
        page.insert_text((72, 72), "Original words", fontsize=14)
        page.set_rotation(turn)
        add_box(page, (80, 120, 300, 180), "A note ₱1,000", 14, (0, 0, 0), 1, "Arial", (1, 1, 0.8))
        add_shape(page, "ellipse", (100, 220), (220, 300), see_through=40)
        add_markup(page, "highlight", [pymupdf.Rect(70, 60, 180, 78)], (1, 1, 0))
        add_tick(page, (320, 320), "✓")
        add_signature(page, (100, 350, 250, 400), arrow_png(tmp_path / "s.png"))
        add_stamp(page, (100, 430, 260, 490), 0)
    path = tmp_path / "orig.pdf"
    if password:
        doc.save(path, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw=password, owner_pw=password)
    else:
        doc.save(path)
    return str(path)


def pixels(page):
    return np.frombuffer(page.get_pixmap(dpi=100).samples, np.uint8).astype(int)


def test_the_locked_copy_has_no_marks_looks_the_same_and_leaves_the_original(tmp_path):
    path = marked_pdf(tmp_path)
    before = open(path, "rb").read()
    pdf = PdfDoc.open(path)
    out = str(tmp_path / "locked.pdf")
    save_locked_copy(pdf, out)
    assert open(path, "rb").read() == before and pdf.path == path and not pdf.modified
    assert len(list(pdf.doc[0].annots())) == 6  # the open document keeps its marks
    with pymupdf.open(out) as copy, pymupdf.open(path) as original:
        for a, b in zip(original, copy):
            assert list(b.annots()) == [] and b.rotation == a.rotation
            diff = np.abs(pixels(a) - pixels(b))
            assert (diff > 40).mean() < 0.001, f"page {a.number + 1} looks different"
        assert "Original words" in copy[0].get_text()


def test_form_fields_are_locked_too(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page()
    w = pymupdf.Widget()
    w.field_type, w.field_name, w.rect, w.field_value = pymupdf.PDF_WIDGET_TYPE_TEXT, "name", pymupdf.Rect(50, 50, 250, 80), "Juan"
    page.add_widget(w)
    doc.save(tmp_path / "form.pdf")
    save_locked_copy(PdfDoc.open(str(tmp_path / "form.pdf")), str(tmp_path / "out.pdf"))
    with pymupdf.open(tmp_path / "out.pdf") as copy:
        page = copy[0]
        assert list(page.widgets()) == [] and "Juan" in page.get_text()


def test_a_protected_file_stays_protected(tmp_path):
    pdf = PdfDoc.open(marked_pdf(tmp_path, password="secret"), "secret")
    save_locked_copy(pdf, str(tmp_path / "locked.pdf"))
    with pymupdf.open(tmp_path / "locked.pdf") as copy:
        assert copy.needs_pass and copy.authenticate("secret") and list(copy[0].annots()) == []


def test_the_locked_copy_is_always_a_new_file(tmp_path):
    path = marked_pdf(tmp_path)
    pdf = PdfDoc.open(path)
    (tmp_path / "other.pdf").write_bytes(b"keep me")
    for target in (path, path.upper(), str(tmp_path / "other.pdf")):
        with pytest.raises(SaveError, match="new name"):
            save_locked_copy(pdf, target)
    assert (tmp_path / "other.pdf").read_bytes() == b"keep me"
    with pytest.raises(SaveError):
        save_locked_copy(pdf, str(tmp_path / "no such folder" / "x.pdf"))


def test_redaction_marks_that_are_not_applied_stop_the_locked_copy(tmp_path):
    from pdfcore.edits import mark_redaction
    path = marked_pdf(tmp_path)
    pdf = PdfDoc.open(path)
    mark_redaction(pdf.doc[2], pymupdf.Rect(70, 60, 180, 78))
    with pytest.raises(SaveError, match="redaction"):
        save_locked_copy(pdf, str(tmp_path / "locked.pdf"))
    assert not os.path.exists(tmp_path / "locked.pdf")
