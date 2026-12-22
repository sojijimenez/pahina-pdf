"""The faster undo copy, print layout and find give the same results as before."""
import zlib

import pymupdf
import pytest

from pdfcore import imposition
from pdfcore.document import NeedsPassword, PdfDoc
from pdfcore.edits import apply_redactions, mark_redaction
from pdfcore.imposition import impose
from pdfcore.marks import add_box, add_callout, add_shape, add_stamp, add_text, to_displayed
from pdfcore.search import find_in_doc

A4 = (595, 842)


def state(doc):
    return [(p.get_text(), p.rotation, p.get_pixmap(dpi=40).samples, len(list(p.annots()))) for p in doc], doc.get_toc()


# ---- undo safety copy -----------------------------------------------------------------------------

def test_undo_copy_of_a_normal_file_is_not_a_full_rewrite(text_pdf, monkeypatch):
    d = PdfDoc.open(text_pdf)
    monkeypatch.setattr(d.doc, "tobytes", lambda *a, **k: pytest.fail("full rewrite"))
    d.checkpoint()


def _steps():
    def insert(doc):
        other = pymupdf.open(); other.new_page().insert_text((50, 50), "inserted"); doc.insert_pdf(other, start_at=2)
    return [
        lambda doc: doc.delete_page(1),
        lambda doc: doc.move_page(3, 0),
        insert,
        lambda doc: add_box(doc[0], (100, 200, 300, 260), "MARK") and None,
        lambda doc: add_stamp(doc[1], (100, 400, 300, 460), 0) and None,
        lambda doc: doc[2].insert_text((72, 500), "typed text"),
        lambda doc: doc[0].set_rotation(90),
        lambda doc: doc.delete_page(doc.page_count - 1),
        lambda doc: doc[0].delete_annot(next(doc[0].annots())) and None,
    ]


@pytest.mark.parametrize("protected", [False, True])
def test_undo_and_redo_through_many_steps(text_pdf, encrypted_pdf, tmp_path, protected):
    path, pw = (encrypted_pdf, "secret") if protected else (text_pdf, None)
    d = PdfDoc.open(path, pw)
    if protected:  # make it long enough for every step
        d.doc.insert_pdf(pymupdf.open(text_pdf))
    seen = [state(d.doc)]
    for n, step in enumerate(_steps()):
        d.checkpoint(); step(d.doc); seen.append(state(d.doc))
        if n == 4:
            d.save(str(tmp_path / "mid.pdf"))  # a save in the middle must not spoil later copies
    for want in reversed(seen[:-1]):
        assert d.undo() and state(d.doc) == want
    for want in seen[1:]:
        assert d.redo() and state(d.doc) == want
    d.undo(); d.undo(); d.checkpoint(); d.doc[0].set_rotation(180); last = state(d.doc)
    d.save(str(tmp_path / "end.pdf"))
    assert state(PdfDoc.open(str(tmp_path / "end.pdf"), pw).doc) == last


@pytest.mark.parametrize("which", ["user", "owner"])
@pytest.mark.parametrize("method", [pymupdf.PDF_ENCRYPT_AES_256, pymupdf.PDF_ENCRYPT_AES_128, pymupdf.PDF_ENCRYPT_RC4_128])
def test_protected_file_keeps_password_and_text_after_undo_and_save(text_pdf, tmp_path, which, method):
    path = str(tmp_path / "p.pdf")
    pymupdf.open(text_pdf).save(path, encryption=method, user_pw="user", owner_pw="owner")
    d = PdfDoc.open(path, which)
    d.checkpoint(); d.doc[0].insert_text((72, 500), "one")
    d.checkpoint(); d.doc[0].insert_text((72, 530), "two")
    assert d.undo() and d.redo() and d.undo()
    d.save(str(tmp_path / "o.pdf"))
    with pytest.raises(NeedsPassword):
        PdfDoc.open(str(tmp_path / "o.pdf"))
    for pw in ("user", "owner"):
        text = PdfDoc.open(str(tmp_path / "o.pdf"), pw).doc[0].get_text()
        assert "Page 1" in text and "one" in text and "two" not in text


def _damaged(tmp_path, text_pdf):
    p = tmp_path / "damaged.pdf"
    data = open(text_pdf, "rb").read()
    p.write_bytes(data[:data.rindex(b"startxref")])
    return PdfDoc.open(str(p))


def _unsaved(tmp_path, text_pdf):
    doc = pymupdf.open()
    for i in range(3):
        doc.new_page().insert_text((72, 72), f"Page {i + 1}")
    return PdfDoc.new(doc, "new")


@pytest.mark.parametrize("make", [_damaged, _unsaved])
def test_undo_still_works_for_damaged_and_new_documents(tmp_path, text_pdf, make):
    d = make(tmp_path, text_pdf)
    first = state(d.doc)
    d.checkpoint(); d.doc.delete_page(0); second = state(d.doc)
    d.checkpoint(); d.doc[0].set_rotation(90); third = state(d.doc)
    assert d.undo() and state(d.doc) == second and d.undo() and state(d.doc) == first
    assert d.redo() and d.redo() and state(d.doc) == third


def test_redacted_text_is_gone_from_the_saved_file_after_undo_and_redo(text_pdf, tmp_path):
    d = PdfDoc.open(text_pdf)
    d.checkpoint(); d.doc[0].insert_text((72, 500), "TOPSECRET")
    d = PdfDoc.new(d.doc, "x")
    d.save(str(tmp_path / "with.pdf")); d = PdfDoc.open(str(tmp_path / "with.pdf"))
    d.checkpoint()
    mark_redaction(d.doc[0], to_displayed(d.doc[0], d.doc[0].search_for("TOPSECRET")[0])); apply_redactions(d.doc)
    d.checkpoint(); d.doc[1].set_rotation(90)
    d.undo(); d.undo(); d.redo(); d.redo()
    d.checkpoint(); d.doc[2].set_rotation(90)
    d.save(str(tmp_path / "out.pdf"))
    saved = pymupdf.open(tmp_path / "out.pdf")
    assert "TOPSECRET" not in saved[0].get_text()
    raw = (tmp_path / "out.pdf").read_bytes()
    streams = b"".join(saved.xref_stream(x) or b"" for x in range(1, saved.xref_length()) if saved.xref_is_stream(x))
    for needle in (b"TOPSECRET", b"TOPSECRET".hex().encode(), b"TOPSECRET".hex().upper().encode()):
        assert needle not in raw and needle not in streams


# ---- print layout ---------------------------------------------------------------------------------

def sheets(doc, pages, **kw):
    return [(p.rect, p.get_text(), p.get_pixmap(dpi=60).samples) for p in impose(doc, pages, A4, **kw)]


def full_copy_sheets(doc, pages, monkeypatch, **kw):
    """The sheets made the old way, from a copy of the whole document."""
    with monkeypatch.context() as m:
        m.setattr(doc, "get_ocgs", lambda: {1: {}}, raising=False)
        return sheets(doc, pages, **kw)


def marked_doc(rotated_pdf):
    d = pymupdf.open(rotated_pdf)
    d.insert_pdf(pymupdf.open(rotated_pdf))
    for i in range(d.page_count):
        p = d[i]
        add_box(p, (100, 200, 300, 260), "BOX"); add_shape(p, "ellipse", (100, 300), (200, 360))
        add_stamp(p, (100, 400, 300, 460), 0); add_callout(p, (200, 520, 340, 580), "CALL", (50, 500))
        add_text(p, (100, 600), "typed"); p.add_highlight_annot(p.search_for("gamma"))
        p.add_underline_annot(p.search_for("alpha"))
        mark_redaction(p, to_displayed(p, p.search_for("beta")[0]))
    d[2].set_cropbox(pymupdf.Rect(20, 30, 560, 800))
    return d


@pytest.mark.parametrize("kw", [{}, {"per_sheet": 4}, {"booklet": True}, {"scale": "actual", "follow_page": True}])
def test_sheets_match_the_full_copy(rotated_pdf, monkeypatch, kw):
    d = marked_doc(rotated_pdf)
    pages = [4, 1, 2, 1, 5]
    assert sheets(d, pages, **kw) == full_copy_sheets(d, pages, monkeypatch, **kw)


def test_only_the_wanted_pages_are_copied(text_pdf, monkeypatch):
    d = pymupdf.open(text_pdf)
    monkeypatch.setattr(d, "tobytes", lambda *a, **k: pytest.fail("whole document copied"))
    out = impose(d, [7, 2], A4)
    assert [p.get_text().split()[1] for p in out] == ["8", "3"] and d.page_count == 10 and not d.is_dirty


def test_form_is_printed(text_pdf, monkeypatch):
    d = pymupdf.open(text_pdf)
    w = pymupdf.Widget(); w.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT; w.field_name = "f"; w.field_value = "FILLED"
    w.rect = pymupdf.Rect(100, 300, 300, 330); d[3].add_widget(w)
    assert impose(d, [3], A4)[0].search_for("FILLED")
    assert sheets(d, [3]) == full_copy_sheets(d, [3], monkeypatch)


def test_hidden_layer_prints_as_before(text_pdf, monkeypatch):
    d = pymupdf.open(text_pdf)
    hidden = d.add_ocg("hidden", on=False)
    d[1].insert_text((72, 500), "HIDDENWORD", oc=hidden)
    want = full_copy_sheets(d, [1], monkeypatch)
    monkeypatch.setattr(pymupdf.Document, "insert_pdf", lambda *a, **k: pytest.fail("layers need the whole document"))
    assert sheets(d, [1]) == want


def test_protected_file_prints_and_still_saves_readable(encrypted_pdf, tmp_path):
    d = PdfDoc.open(encrypted_pdf, "secret")
    out = impose(d.copy_doc(), [2, 0], A4)
    assert "Page 3" in out[0].get_text() and "Page 1" in out[1].get_text()
    d.save(str(tmp_path / "o.pdf"))
    assert "Page 1" in PdfDoc.open(str(tmp_path / "o.pdf"), "secret").doc[0].get_text()


# ---- find -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("match_case", [False, True])
def test_find_on_rotated_pages_gives_screen_rectangles(rotated_pdf, match_case):
    d = pymupdf.open(rotated_pdf)
    hits = find_in_doc(d, "beta", match_case)
    assert hits == [(i, [to_displayed(d[i], r) for r in d[i].search_for("beta")]) for i in range(3)]
    assert find_in_doc(d, "BETA", True) == []
