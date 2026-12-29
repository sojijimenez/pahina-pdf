"""Sticky note, typed signature, page numbers, and that redaction covers what forms and notes add."""
import os
import shutil

import pymupdf
import pytest
from PySide6.QtWidgets import QApplication

import ui.app
from pdfcore import forms
from pdfcore.edits import add_page_numbers, mark_redaction
from pdfcore.redact import apply_all
from ui.app import MainWindow
from ui.signatures import TypeDialog, type_styles
from ui.tooldialogs import PageNumbersDialog
from uihelpers import click, shown


@pytest.fixture
def tab(qapp, tmp_path):
    path = str(tmp_path / "plain.pdf")
    d = pymupdf.open()
    for i in range(3):
        d.new_page().insert_text((72, 100), f"Made-up page {i}")
    d[2].set_rotation(90)
    d.save(path)
    w = MainWindow()
    t = shown(w, path)
    yield t
    w.deleteLater()


def notes(tab, page=0):
    pg = tab.pdf.doc[page]
    return [a.info["content"] for a in pg.annots() if a.type[1] == "Text"]


def test_sticky_note_is_placed_read_and_changed(tab, monkeypatch):
    answers = iter(["first words", "second words"])
    seen = []
    monkeypatch.setattr(ui.app.DocTab, "_ask_note", lambda self, old: seen.append(old) or next(answers))
    tab.window().tool_actions["note"].trigger()
    click(tab, 0, (200, 200))
    assert notes(tab) == ["first words"]
    tab.select_tool.double_click(0, (208, 208))
    assert seen == ["", "first words"] and notes(tab) == ["second words"]
    tab.undo()
    assert notes(tab) == ["first words"]


def test_cancelling_a_new_note_adds_nothing(tab, monkeypatch):
    monkeypatch.setattr(ui.app.DocTab, "_ask_note", lambda self, old: None)
    tab.window().tool_actions["note"].trigger()
    click(tab, 0, (200, 200))
    assert notes(tab) == [] and not tab.pdf.can_undo


@pytest.mark.parametrize("top", [True, False])
@pytest.mark.parametrize("align", ["left", "center", "right"])
def test_page_numbers_sit_where_asked_and_upright(top, align):
    d = pymupdf.open()
    for rot in (0, 90, 180, 270):
        d.new_page().set_rotation(rot)
    add_page_numbers(d, [1, 2, 3], start=5, top=top, align=align)
    assert d[0].get_text().strip() == ""
    for n, page in enumerate(d):
        if not n:
            continue
        (word,) = page.get_text("words")
        assert word[4] == str(4 + n)
        r = pymupdf.Rect(word[:4]) * page.rotation_matrix
        assert r.width < 30 and r.height < 30
        assert (r.y1 < 50) if top else (r.y0 > page.rect.height - 50)
        x = {"left": r.x0 < 60, "center": abs((r.x0 + r.x1) / 2 - page.rect.width / 2) < 3, "right": r.x1 > page.rect.width - 60}
        assert x[align]
        line = next(line for b in page.get_text("dict")["blocks"] for line in b["lines"])
        d_shown = pymupdf.Point(line["dir"]) * pymupdf.Matrix(page.rotation)
        assert round(d_shown.x) == 1 and round(d_shown.y) == 0  # reads left to right as shown


def test_page_numbers_window(tab):
    dlg = PageNumbersDialog(tab)
    dlg.start_box.setValue(10)
    dlg.pages.setText("2-3")
    assert dlg.accept_and_apply()
    assert [p.get_text().split()[-1] for p in tab.pdf.doc] == ["0", "10", "11"]
    tab.undo()
    assert tab.pdf.doc[1].get_text().split()[-1] == "1"


def test_a_typed_signature_in_each_style(qapp):
    styles = type_styles()
    assert 2 <= len(styles) <= 3
    pictures = []
    for i in range(len(styles)):
        dlg = TypeDialog(None)
        assert not dlg.save_button.isEnabled()
        dlg.text_box.setText("Juan Made-Up")
        dlg.style_buttons[i].setChecked(True)
        assert dlg.save_button.isEnabled()
        png = dlg.png()
        assert png.startswith(b"\x89PNG")
        pictures.append(png)
    assert len(set(pictures)) == len(styles)
    assert any(a.text() == "Type your name…" for a in _menu_actions())


def _menu_actions():
    w = MainWindow()
    w.signature_menu.fill()
    return w.signature_menu.actions()


def test_redaction_removes_a_filled_field_and_a_note(tmp_path):
    path = str(tmp_path / "f.pdf")
    shutil.copy(os.path.join(os.path.dirname(__file__), "data", "form_reportlab.pdf"), path)
    d = pymupdf.open(path)
    name = next(f for f in forms.fields(d[0]) if f.name == "name")
    forms.set_value(d, 0, name.xref, "SECRETFIELD")
    d[0].add_text_annot((400, 100), "SECRETNOTE")
    name = next(f for f in forms.fields(d[0]) if f.name == "name")
    mark_redaction(d[0], name.rect)
    mark_redaction(d[0], pymupdf.Rect(395, 95, 430, 130))
    apply_all(d)
    out = str(tmp_path / "out.pdf")
    d.save(out, garbage=4, deflate=False, expand=255)
    raw = open(out, "rb").read()
    for word in (b"SECRETFIELD", b"SECRETNOTE"):
        assert word not in raw
        assert word.hex().encode() not in raw.lower()
        assert word.decode().encode("utf-16-be") not in raw
