"""A file that opens only by repair and has lost something is flagged; ordinary files are not."""
import pymupdf
import pytest
from PySide6.QtGui import QPageSize, QPainter, QPdfWriter
from PySide6.QtWidgets import QFileDialog

from pdfcore.document import PdfDoc
from ui.app import MainWindow
from tests.uihelpers import shown


def twelve(**save):
    doc = pymupdf.open()
    for n in range(12):
        page = doc.new_page()
        for line in range(30):
            page.insert_text((72, 72 + 20 * line), f"Page {n + 1} line {line} of the made up report", fontsize=11)
    return doc.tobytes(**save)


def opened(tmp_path, data):
    path = tmp_path / "f.pdf"
    path.write_bytes(data)
    return str(path)


@pytest.mark.parametrize("save", [{}, {"deflate": True, "garbage": 3}, {"deflate": True, "use_objstms": True}])
@pytest.mark.parametrize("share", [0.3, 0.6, 0.85, 0.97])
def test_cut_off_partway_is_flagged(tmp_path, save, share):
    data = twelve(**save)
    path = opened(tmp_path, data[:int(len(data) * share)])
    try:
        pdf = PdfDoc.open(path)
    except Exception:
        return  # refusing to open it is a warning too
    assert pdf.damaged


def test_missing_page_content_is_flagged(tmp_path):
    doc = pymupdf.open("pdf", twelve())
    x = doc[3].get_contents()[0]
    doc.update_object(x, "null")
    assert PdfDoc.open(opened(tmp_path, doc.tobytes())).damaged


def broken_offset(d):
    i = d.rindex(b"startxref")
    return d[:i] + b"startxref\n7\n%%EOF\n"


@pytest.mark.parametrize("change", [
    lambda d: d,
    lambda d: d + b"\n" + b"x" * 5000,        # something appended by a mail gateway
    lambda d: b"junk before the header\n" + d,
    broken_offset,                            # needs repair, but nothing is missing
    lambda d: d.rstrip(),
])
def test_ordinary_files_are_not_flagged(tmp_path, change):
    assert not PdfDoc.open(opened(tmp_path, change(twelve()))).damaged


def test_files_from_other_programs_are_not_flagged(qapp, tmp_path):
    path = str(tmp_path / "qt.pdf")
    writer = QPdfWriter(path)
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    p = QPainter(writer)
    p.drawText(200, 200, "hello")
    writer.newPage()
    p.end()
    assert not PdfDoc.open(path).damaged
    blank = pymupdf.open(); blank.new_page()
    assert not PdfDoc.open(opened(tmp_path, blank.tobytes())).damaged


def test_banner_and_save_to_a_new_name(qapp, tmp_path, monkeypatch):
    data = twelve()
    cut = data[:int(len(data) * 0.8)]
    path = opened(tmp_path, cut)
    w = MainWindow(); t = shown(w, path)
    assert t.damage_line.isVisible() and t.damage_line.text() == "This file is damaged. Some pages may be missing."
    asked = []
    out = tmp_path / "new.pdf"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda p, title, suggest, f: (asked.append(suggest) or str(out), f))
    assert w.save() and asked[0].endswith("f (repaired).pdf") and out.exists()
    assert (tmp_path / "f.pdf").read_bytes() == cut and not t.damage_line.isVisible()


def test_no_banner_on_a_good_file(qapp, text_pdf):
    w = MainWindow(); t = shown(w, text_pdf)
    assert not t.damage_line.isVisible()
