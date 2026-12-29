"""A made-up name hidden in many places: after redaction and clean-up it must be nowhere in the saved file."""
import shutil
import subprocess

import pymupdf
import pytest

from pdfcore.document import PdfDoc
from pdfcore.marks import to_displayed
from pdfcore.edits import mark_redaction
from pdfcore.redact import apply_all, find_hidden, remove_hidden

NAME = "Zorvina Quellmar"


def make(path, under=True):
    """The name in page text, a note, a form field, the title, XMP, a bookmark, a link and an attachment."""
    d = pymupdf.open()
    page = d.new_page()
    page.insert_text((72, 100), NAME, fontsize=14)
    page.insert_text((72, 300), "other words stay", fontsize=14)
    note = page.add_text_annot((400, 400), f"Call {NAME} today")
    w = pymupdf.Widget()
    w.field_type, w.field_name, w.field_value = pymupdf.PDF_WIDGET_TYPE_TEXT, "payee", NAME
    w.rect = pymupdf.Rect(72, 500, 300, 520)
    page.add_widget(w)
    page.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(72, 600, 200, 620),
                      "uri": "mailto:zorvina.quellmar@example.test"})
    d.set_metadata({"title": f"Audit of {NAME}"})
    d.set_xml_metadata(f"<x:xmpmeta xmlns:x='adobe:ns:meta/'><t>{NAME}</t></x:xmpmeta>")
    d.set_toc([[1, f"{NAME} claim", 1]])
    d.embfile_add("memo.txt", f"paid to {NAME}".encode(), desc="memo")
    d.save(path)
    return str(path)


def everything(data: bytes) -> str:
    """All bytes, all objects, all unpacked streams, and attachments, as one lower-case string."""
    d = pymupdf.open("pdf", data)
    parts = [data.decode("latin-1")]
    for x in range(1, d.xref_length()):
        parts.append(d.xref_object(x))
        if d.xref_is_stream(x):
            s = d.xref_stream(x) or b""
            parts += [s.decode("latin-1"), s.decode("utf-16-be", "ignore")]
    parts += [d.metadata.get("title") or "", str(d.get_toc()), d.get_xml_metadata()]
    for p in d:
        parts.append(p.get_text())
        parts += [a.info["content"] for a in p.annots()] + [str(w.field_value) for w in p.widgets()]
        parts += [str(l.get("uri")) for l in p.get_links()]
    return "\n".join(parts).lower()


def leftovers(data):
    text = everything(data)
    hexed = [s.encode(e).hex() for s in ("zorvina", "quellmar") for e in ("latin-1", "utf-16-be")]
    return [s for s in ["zorvina", "quellmar", *hexed] if s in text]


def boxed(tmp_path):
    pdf = PdfDoc.open(make(tmp_path / "n.pdf"))
    page = pdf.doc[0]
    mark_redaction(page, to_displayed(page, page.search_for(NAME)[0]))
    return pdf


def test_every_place_is_listed(tmp_path):
    pdf = boxed(tmp_path)
    report = apply_all(pdf.doc)
    assert NAME in report.terms and not report.picture
    places = {f.kind for f in find_hidden(pdf.doc, report.terms)}
    assert places >= {"note", "field", "title", "xmp", "bookmark", "link", "attachment"}


def test_saved_file_holds_the_name_nowhere(tmp_path):
    pdf = boxed(tmp_path)
    report = apply_all(pdf.doc)
    remove_hidden(pdf.doc, find_hidden(pdf.doc, report.terms), report.terms)
    assert find_hidden(pdf.doc, report.terms) == []
    pdf.seal()
    out = tmp_path / "out.pdf"
    pdf.save(str(out))
    assert leftovers(out.read_bytes()) == []
    assert "other words stay" in pymupdf.open(out)[0].get_text()


def test_second_engine_sees_no_name(tmp_path):
    """pdfium (not MuPDF), from the system Python: it is not a dependency of the app."""
    probe = ["py", "-3", "-I", "-c"]
    if not shutil.which("py") or subprocess.run([*probe, "import pypdfium2"], capture_output=True).returncode:
        pytest.skip("no pypdfium2 on this computer")
    pdf = boxed(tmp_path)
    report = apply_all(pdf.doc)
    remove_hidden(pdf.doc, find_hidden(pdf.doc, report.terms), report.terms)
    pdf.seal()
    out = tmp_path / "out.pdf"
    pdf.save(str(out))
    code = ("import sys,pypdfium2 as p; d=p.PdfDocument(sys.argv[1]); d.init_forms(); "
            "print(d.get_metadata_dict(), [b.get_title() for b in d.get_toc()], "
            "*[pg.get_textpage().get_text_range() for pg in d])")
    done = subprocess.run([*probe, code, str(out)], capture_output=True, text=True, check=True)
    text = done.stdout.lower()
    assert "zorvina" not in text and "quellmar" not in text and "other words stay" in text


def test_note_field_and_link_under_a_box_go_at_apply(tmp_path):
    pdf = PdfDoc.open(make(tmp_path / "n.pdf"))
    page = pdf.doc[0]
    for rect in ((390, 390, 440, 440), (72, 500, 300, 520), (72, 600, 200, 620)):
        mark_redaction(page, pymupdf.Rect(rect))
    report = apply_all(pdf.doc)
    page = pdf.doc[0]
    assert list(page.annots()) == [] and list(page.widgets()) == [] and page.get_links() == []
    assert any(NAME in t for t in report.terms)  # words in the removed note and field are searched for too


def test_box_over_a_picture_says_so(scanned_pdf):
    pdf = PdfDoc.open(scanned_pdf)
    mark_redaction(pdf.doc[0], pymupdf.Rect(100, 100, 300, 200))
    report = apply_all(pdf.doc)
    assert report.picture and report.terms == []


def test_common_words_and_parts_of_words_are_not_matched(tmp_path):
    d = pymupdf.open()
    d.new_page().insert_text((72, 100), "Ann and the Lee", fontsize=14)
    d.set_metadata({"title": "Annual plan and the budget"})
    page = d[0]
    mark_redaction(page, to_displayed(page, page.search_for("Ann and the Lee")[0]))
    report = apply_all(d)
    assert find_hidden(d, report.terms) == []


def test_seal_leaves_no_undo_copy(tmp_path):
    pdf = boxed(tmp_path)
    pdf.checkpoint()
    apply_all(pdf.doc)
    pdf.seal()
    assert not pdf.can_undo and not pdf.can_redo and pdf.modified and pdf.redacted
