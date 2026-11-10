"""Replacing the text of an existing mark with other digits must draw the new digits (MuPDF kept the old embedded font by object number)."""
import pymupdf, pytest
from helpers import foxit_mark
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from uihelpers import click, double_click, shown
from ui.app import MainWindow
from pdfcore.marks import add_box

@pytest.mark.parametrize("kind", ["pahina", "foxit"])
def test_replace_all(qapp, text_pdf, tmp_path, kind):
    w = MainWindow()
    if kind == "foxit":
        doc = pymupdf.open(text_pdf)
        foxit_mark(doc[0], (60, 300, 300, 330), "TO 2024-10-406\nTO 2024-10-406", 12)
        p = tmp_path / "f.pdf"; doc.save(p); t = shown(w, str(p))
    else:
        t = shown(w, text_pdf)
        add_box(t.pdf.doc[0], (60, 300, 300, 330), "TO 2024-10-406\nTO 2024-10-406", 12, (.75,0,0), 0, "Courier New", None, bold=True)
        t.refresh()
    w.show(); QApplication.processEvents()
    double_click(t, 0, (100, 309))
    ed = t.view.editor; assert ed is not None
    ed.selectAll(); ed.insertPlainText("TO 2026-10-607\nTO 2026-10-607")
    click(t, 0, (400, 700))
    QTest.qWait(50)
    page = t.pdf.doc[0]
    got = [m.info["content"] for m in page.annots()]
    want = "TO 2026-10-607\nTO 2026-10-607"
    assert got == [want]
    assert page.get_text("text", clip=pymupdf.Rect(40, 290, 330, 340)) == want + "\n"
