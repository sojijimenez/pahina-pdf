"""Places REVIEW found the word surviving (or reported clean when it was not)."""
import pymupdf
import pytest

from pdfcore.edits import mark_redaction
from pdfcore.redact import apply_all, find_hidden, remove_hidden
from tests.test_redact_hidden import everything

W = "Zorvina"


def base():
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 100), f"Paid to {W} today")
    doc.new_page()
    return doc


def run(doc):
    """Box the word, apply, remove everything removable; returns the report, what is still found, and the saved bytes."""
    doc = pymupdf.open("pdf", doc.tobytes())
    mark_redaction(doc[0], doc[0].search_for(W)[0])
    report = apply_all(doc)
    doc = pymupdf.open("pdf", doc.tobytes(garbage=3, deflate=True))
    found = find_hidden(doc, report.terms)
    remove_hidden(doc, [f for f in found if f.removable], report.terms)
    data = doc.tobytes(garbage=3, deflate=True)
    doc = pymupdf.open("pdf", data)
    return found, find_hidden(doc, report.terms), data


def leaked(data):
    low = everything(data)  # already lower-case text
    return any(x in low for x in (W.lower(), W.encode().hex(), W.encode("utf-16-be").hex()))


def test_note_holding_only_the_word_goes(tmp_path):
    doc = base(); doc[1].add_text_annot((100, 100), W)
    found, left, data = run(doc)
    assert found and not left and not leaked(data)


def test_title_holding_only_the_word_goes():
    doc = base(); doc.set_metadata({"title": W})
    found, left, data = run(doc)
    assert not left and not leaked(data)


@pytest.mark.parametrize("value", [f"({W})", "<FEFF" + W.encode("utf-16-be").hex() + ">", "<" + W.encode().hex() + ">"])
def test_screen_reader_text_written_in_the_page_goes(value):
    doc = base(); page = doc[1]
    page.insert_text((72, 100), "hello")
    x = page.get_contents()[0]
    doc.update_stream(x, doc.xref_stream(x) + f"\n/Span <</ActualText {value}>> BDC BT ET EMC\n".encode())
    found, left, data = run(doc)
    assert [f.kind for f in found] == ["reader"] and not left and not leaked(data)


def test_xfa_and_page_thumbnails_are_dropped():
    doc = base()
    xfa = doc.get_new_xref(); doc.update_object(xfa, "<<>>"); doc.update_stream(xfa, f"<xfa>{W}</xfa>".encode())
    doc.xref_set_key(doc.pdf_catalog(), "AcroForm", f"<</Fields[]/XFA {xfa} 0 R>>")
    thumb = doc.get_new_xref(); doc.update_object(thumb, "<<>>"); doc.update_stream(thumb, f"old picture {W}".encode())
    doc.xref_set_key(doc[0].xref, "Thumb", f"{thumb} 0 R")
    found, left, data = run(doc)
    assert not left and not leaked(data)


def piece_info(doc):
    doc.xref_set_key(doc[1].xref, "PieceInfo", f"<</App<</Private({W})>>>>")


def javascript(doc):
    doc.xref_set_key(doc.pdf_catalog(), "OpenAction", f"<</S/JavaScript/JS(app.alert\\('{W}'\\))>>")


def page_labels(doc):
    doc.set_page_labels([{"startpage": 0, "prefix": W, "style": "D", "firstpagenum": 1}])


def named_destination(doc):
    doc.xref_set_key(doc.pdf_catalog(), "Names", f"<</Dests<</Names[({W})[{doc[0].xref} 0 R/Fit]]>>>>")


def odd_stream(doc):
    x = doc.get_new_xref(); doc.update_object(x, "<<>>"); doc.update_stream(x, f"note about {W}".encode())
    doc.xref_set_key(doc.pdf_catalog(), "Extra", f"{x} 0 R")


def outside_the_page(doc):
    doc[1].insert_text((5000, 5000), W)


@pytest.mark.parametrize("hide", [piece_info, javascript, page_labels, named_destination, odd_stream, outside_the_page])
def test_never_says_clean_while_the_word_is_in_the_file(hide):
    doc = base(); hide(doc)
    found, left, data = run(doc)
    assert not leaked(data) or left


def form_field(doc):
    w = pymupdf.Widget(); w.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT; w.field_name = "f"; w.field_value = W
    w.rect = pymupdf.Rect(72, 200, 300, 220); doc[1].add_widget(w)


def free_text(doc):
    doc[1].add_freetext_annot(pymupdf.Rect(72, 300, 300, 330), W)


def pinned_file(doc):
    doc[1].add_file_annot((100, 100), f"paid to {W}".encode(), "a.txt")


def attached_file(doc):
    doc.embfile_add("a.txt", f"paid to {W}".encode())


@pytest.mark.parametrize("hide", [form_field, free_text, pinned_file, attached_file])
def test_a_listed_item_is_not_counted_a_second_time(hide):
    doc = base(); hide(doc)
    found, left, data = run(doc)
    assert found and "other" not in [f.kind for f in found] and not left and not leaked(data)
