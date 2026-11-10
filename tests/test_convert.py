import os

import docx
import openpyxl
import pymupdf
import pytest
from helpers import make_png, open_

from pdfcore.convert import (
    ConvertError, images_to_pdf, to_excel, to_images, to_text, to_word, word_to_pdf,
)


def test_to_word(text_pdf, tmp_path):
    out = tmp_path / "o.docx"; to_word(text_pdf, str(out))
    assert "Page 1" in "\n".join(p.text for p in docx.Document(out).paragraphs)


def test_to_word_progress(text_pdf, tmp_path):
    seen = []; to_word(text_pdf, str(tmp_path / "o.docx"), progress=lambda done, total: seen.append((done, total)))
    assert seen and seen[-1][0] == seen[-1][1] and all(0 < d <= t for d, t in seen)


def test_to_excel(table_pdf, tmp_path):
    out = tmp_path / "o.xlsx"; assert to_excel(open_(table_pdf), str(out)) >= 1
    assert openpyxl.load_workbook(out).active["A1"].value == "Item"


def test_to_excel_no_tables(text_pdf, tmp_path):
    with pytest.raises(ValueError) as e:
        to_excel(open_(text_pdf), str(tmp_path / "o.xlsx"))
    assert str(e.value) == "No tables were found in this PDF."


def test_to_excel_one_sheet_per_page_with_tables(table_pdf, text_pdf, tmp_path):
    d = open_(table_pdf); d.insert_pdf(open_(text_pdf), from_page=0, to_page=0); d.insert_pdf(open_(table_pdf))
    out = tmp_path / "o.xlsx"; assert to_excel(d, str(out)) == 2
    assert openpyxl.load_workbook(out).sheetnames == ["Page 1", "Page 3"]  # the text page has no table


def test_to_images(text_pdf, tmp_path):
    files = to_images(open_(text_pdf), [0, 1, 2], str(tmp_path), "png", 100)
    assert [os.path.basename(f) for f in files] == ["text_p001.png", "text_p002.png", "text_p003.png"]
    assert pymupdf.Pixmap(files[0]).width == pytest.approx(595 * 100 / 72, abs=1)  # MuPDF rounds a page up to whole pixels


def test_to_images_jpg(text_pdf, tmp_path):
    f = to_images(open_(text_pdf), [4], str(tmp_path), "jpg", 72)[0]
    assert f.endswith("_p005.jpg") and open(f, "rb").read(2) == b"\xff\xd8"


def test_to_text(text_pdf, tmp_path):
    out = tmp_path / "o.txt"; to_text(open_(text_pdf), str(out)); assert out.read_text("utf-8").count("\f") == 9


def test_to_text_is_utf8(text_pdf, tmp_path):
    d = open_(text_pdf); d[0].insert_text((100, 300), "Señor", fontsize=12)
    out = tmp_path / "o.txt"; to_text(d, str(out)); assert "Señor" in out.read_text("utf-8")


def test_images_to_pdf(tmp_path):
    a, b = make_png(tmp_path / "a.png", 800, 600), make_png(tmp_path / "b.png", 600, 800)
    d = images_to_pdf([a, b]); assert d.page_count == 2 and d[0].rect.width > d[0].rect.height
    assert d[1].rect.height > d[1].rect.width and d[0].rect.width == pytest.approx(800 * 72 / 96, abs=1)


def test_images_to_pdf_keeps_given_order(tmp_path):
    a, b = make_png(tmp_path / "a.png", 800, 600), make_png(tmp_path / "b.png", 600, 800)
    assert images_to_pdf([b, a])[0].rect.height > images_to_pdf([b, a])[0].rect.width


def test_word_to_pdf(tmp_path):
    src = tmp_path / "w.docx"; doc = docx.Document(); doc.add_paragraph("Hello from Word"); doc.save(src)
    try:
        how = word_to_pdf(str(src), str(tmp_path / "w.pdf"))
    except ConvertError:
        pytest.skip("no Word or LibreOffice")
    assert how in ("word", "libreoffice") and "Hello from Word" in open_(tmp_path / "w.pdf")[0].get_text()


def _docx(tmp_path):
    src = tmp_path / "w.docx"; doc = docx.Document(); doc.add_paragraph("Hello from LibreOffice"); doc.save(src)
    return src


def test_word_to_pdf_falls_back_to_libreoffice(tmp_path, monkeypatch):
    import pdfcore.convert as convert
    monkeypatch.setattr(convert, "_word", lambda src, out: (_ for _ in ()).throw(OSError("no Word")))
    try:
        how = word_to_pdf(str(_docx(tmp_path)), str(tmp_path / "w.pdf"))
    except ConvertError:
        pytest.skip("no LibreOffice")
    assert how == "libreoffice" and "Hello from LibreOffice" in open_(tmp_path / "w.pdf")[0].get_text()


def test_word_to_pdf_neither_available(tmp_path, monkeypatch):
    import pdfcore.convert as convert
    def boom(src, out): raise OSError("missing")
    monkeypatch.setattr(convert, "_word", boom); monkeypatch.setattr(convert, "_libreoffice", boom)
    with pytest.raises(ConvertError) as e:
        word_to_pdf(str(_docx(tmp_path)), str(tmp_path / "w.pdf"))
    assert "Microsoft Word or LibreOffice" in str(e.value) and not (tmp_path / "w.pdf").exists()
    assert [p.name for p in tmp_path.iterdir()] == ["w.docx"]  # no scratch folder left behind


def test_to_images_stem_can_be_given(text_pdf, tmp_path):
    d = pymupdf.open(stream=open_(text_pdf).tobytes(), filetype="pdf")  # from memory, as PdfDoc opens files: no file name
    assert [os.path.basename(f) for f in to_images(d, [0, 1], str(tmp_path), "png", 50, stem="scan")] == ["scan_p001.png", "scan_p002.png"]
    assert os.path.basename(to_images(d, [2], str(tmp_path), "png", 50)[0]) == "page_p003.png"
