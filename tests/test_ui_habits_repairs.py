"""Cases REVIEW found in batch 2."""
import pymupdf

from pdfcore.marks import add_text, mark_to_bytes, paste_mark
from ui.app import MainWindow
from uihelpers import drag_over_words, shown


def _form_and_link_page(tmp_path, link_first):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 60), "PAGETEXT")
    link = {"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(300, 300, 380, 320), "uri": "https://example.test/"}
    if link_first:
        page.insert_link(link)
    w = pymupdf.Widget()
    w.field_name, w.field_type, w.field_value = "f", pymupdf.PDF_WIDGET_TYPE_TEXT, "FIELDVALUE"
    w.rect = pymupdf.Rect(300, 400, 420, 420)
    page.add_widget(w)
    for i, words in enumerate(("FIRSTBOX", "SECONDBOX")):
        add_text(page, (72, 150 + 60 * i), words)
    if not link_first:
        page.insert_link(link)
    path = tmp_path / "form.pdf"
    doc.save(path)
    return str(path)


def test_copy_takes_the_chosen_mark_on_a_page_with_a_link_and_a_field(tmp_path):
    for link_first in (True, False):
        doc = pymupdf.open(_form_and_link_page(tmp_path, link_first))
        for i, want in enumerate(("FIRSTBOX", "SECONDBOX")):
            page = doc[0]
            annot = list(page.annots())[i]
            data = mark_to_bytes(page, annot)
            with pymupdf.open("pdf", data) as one:
                assert [a.info["content"] for a in one[0].annots()] == [want]
                assert not one[0].get_links() and not list(one[0].widgets()) and not one.is_form_pdf
                everything = " ".join(one.xref_object(x) for x in range(1, one.xref_length()))
                assert "FIELDVALUE" not in everything and "example.test" not in everything
            target = pymupdf.open()
            target.new_page()
            paste_mark(target, 0, data)
            assert target.page_count == 1 and [a.info["content"] for a in target[0].annots()] == [want]
        doc.close()


def _letter(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    for pt, words in (((72, 100), "Dear Sir,"), ((380, 120), "RIGHTDATE"), ((270, 140), "CENTRED"),
                      ((72, 160), "This body line runs the whole width of the page from the left margin to the right one"),
                      ((72, 180), "Sincerely,")):
        page.insert_text(pt, words, fontsize=12)
    path = tmp_path / "letter.pdf"
    doc.save(path)
    return str(path)


def test_a_selection_down_a_letter_keeps_the_indented_lines(qapp, tmp_path):
    t = shown(MainWindow(), _letter(tmp_path))
    drag_over_words(t, 0, "Dear", "Sincerely,")
    text = t.text_tool.text()
    assert "RIGHTDATE" in text and "CENTRED" in text and "whole width" in text
