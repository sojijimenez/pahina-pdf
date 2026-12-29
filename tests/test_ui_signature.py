"""The Signature button, the add and draw boxes, placing and resizing, and "Save a locked copy", driven like a person."""
import os

import pymupdf
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QMessageBox, QPushButton

from pdfcore.marks import is_signature, to_displayed
from test_signature import paper
from ui.app import MainWindow
from ui.signatures import DrawDialog, ManageDialog, NameDialog, SignatureTool
from uihelpers import click, drag, key, shown


@pytest.fixture
def window(qapp, text_pdf):
    w = MainWindow()
    shown(w, text_pdf)
    return w


def labels(menu):
    menu.fill()
    return [a.text() for a in menu.actions() if a.text()]


def trigger(menu, text):
    menu.fill()
    next(a for a in menu.actions() if a.text() == text).trigger()
    QApplication.processEvents()


def marks(t, page=0):
    p = t.pdf.doc[page]
    return [(to_displayed(p, a.rect), is_signature(a), a.xref) for a in p.annots()]


def add_from_picture(w, monkeypatch, tmp_path, name):
    photo = paper(tmp_path / "photo.png")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (photo, ""))

    def ok(dialog):
        dialog.name_box.setText(name)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(NameDialog, "exec", ok)
    trigger(w.signature_menu, "Add from a picture…")
    return photo


def test_add_from_a_picture_then_place_it_after_the_picture_is_deleted(window, monkeypatch, tmp_path):
    w, t = window, window.current_tab()
    assert labels(w.signature_menu) == ["Add from a picture…", "Draw a signature…", "Type your name…", "Manage signatures…"]
    photo = add_from_picture(w, monkeypatch, tmp_path, "Full name")
    os.remove(photo)
    assert labels(w.signature_menu)[0] == "Full name"
    assert isinstance(t.view.tool, SignatureTool) and w.act_signature.isChecked()  # ready to place what was just added
    key(t, Qt.Key_Escape)
    trigger(w.signature_menu, "Full name")
    click(t, 0, (300, 300))
    (r, signed, xref), = marks(t)
    assert signed and r.width == pytest.approx(150, abs=1) and ((r.tl + r.br) / 2).distance_to((300, 300)) < 3
    assert t.view.tool is t.select_tool and t.select_tool.xref == xref and w.act_undo.isEnabled()
    w.act_undo.trigger()
    assert marks(t) == []


def test_drag_to_move_and_resize_keeps_the_shape(window, monkeypatch, tmp_path):
    w, t = window, window.current_tab()
    add_from_picture(w, monkeypatch, tmp_path, "Me")
    click(t, 0, (250, 300))
    r = marks(t)[0][0]
    ratio = r.width / r.height
    drag(t, 0, tuple((r.tl + r.br) / 2), tuple((r.tl + r.br) / 2 + pymupdf.Point(40, 60)))
    moved = marks(t)[0][0]
    assert moved.x0 == pytest.approx(r.x0 + 40, abs=2) and moved.y0 == pytest.approx(r.y0 + 60, abs=2)
    drag(t, 0, tuple(moved.br), (moved.br.x + 90, moved.br.y))  # a corner, pulled sideways only
    big = marks(t)[0][0]
    assert big.width == pytest.approx(moved.width + 90, abs=3) and big.width / big.height == pytest.approx(ratio, rel=0.03)
    assert big.tl.distance_to(moved.tl) < 2
    bottom = ((big.x0 + big.x1) / 2, big.y1)
    drag(t, 0, bottom, (bottom[0], big.y1 - big.height / 2))  # an edge handle
    small = marks(t)[0][0]
    assert small.height == pytest.approx(big.height / 2, abs=3) and small.width / small.height == pytest.approx(ratio, rel=0.03)


def test_draw_a_signature(window, monkeypatch):
    w, t = window, window.current_tab()

    def draw(dialog):
        dialog.show()
        QApplication.processEvents()
        assert not dialog.save_button.isEnabled()  # nothing drawn yet
        pad = dialog.pad
        QTest.mousePress(pad, Qt.LeftButton, Qt.NoModifier, QPoint(60, 120))
        for x in range(80, 400, 40):
            QTest.mouseMove(pad, QPoint(x, 60 + x % 80))
        QTest.mouseRelease(pad, Qt.LeftButton, Qt.NoModifier, QPoint(400, 80))
        assert dialog.save_button.isEnabled()
        dialog.clear_button.click()
        assert not dialog.save_button.isEnabled()
        QTest.mousePress(pad, Qt.LeftButton, Qt.NoModifier, QPoint(60, 60))
        QTest.mouseMove(pad, QPoint(360, 140))
        QTest.mouseRelease(pad, Qt.LeftButton, Qt.NoModifier, QPoint(360, 140))
        dialog.name_box.setText("Drawn")
        dialog.save_button.click()
        return dialog.result()

    monkeypatch.setattr(DrawDialog, "exec", draw)
    trigger(w.signature_menu, "Draw a signature…")
    assert labels(w.signature_menu)[0] == "Drawn"
    click(t, 0, (300, 300))
    (r, signed, _), = marks(t)
    assert signed and r.width / r.height == pytest.approx(300 / 80, rel=0.15)


def test_five_at_most_and_each_has_a_delete_button(window, monkeypatch, tmp_path):
    w, t = window, window.current_tab()
    for i in range(5):
        add_from_picture(w, monkeypatch, tmp_path, f"S{i}")
    w.signature_menu.fill()
    enabled = {a.text(): a.isEnabled() for a in w.signature_menu.actions()}
    assert not enabled["Add from a picture…"] and not enabled["Draw a signature…"] and enabled["Manage signatures…"]
    assert any("5" in a.text() for a in w.signature_menu.actions())  # and it says why
    seen = []

    def manage(dialog):
        dialog.show()
        QApplication.processEvents()
        buttons = [b for b in dialog.findChildren(QPushButton) if b.text() == "Delete"]
        seen.append(len(buttons))
        monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
        buttons[4].click()
        seen.append(len(dialog.store.list()))
        monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
        buttons[4].click()  # S4: the one that is ready to be placed
        seen.append(len(dialog.store.list()))
        return 0

    monkeypatch.setattr(ManageDialog, "exec", manage)
    trigger(w.signature_menu, "Manage signatures…")
    assert seen == [5, 5, 4] and labels(w.signature_menu)[:4] == ["S0", "S1", "S2", "S3"]
    assert t.view.tool is t.select_tool  # a deleted signature is not left in the hand


def test_the_signatures_are_kept_in_the_apps_own_folder(window, monkeypatch, tmp_path, tmp_settings):
    add_from_picture(window, monkeypatch, tmp_path, "Me")
    sig, = window.signature_menu.store.list()
    assert os.path.dirname(sig.path) == os.path.join(os.path.dirname(os.path.normpath(window._settings.fileName())), "signatures")
    assert os.path.normcase(sig.path).startswith(os.path.normcase(str(tmp_settings)))


def test_a_bad_picture_is_explained_and_nothing_is_saved(window, monkeypatch, tmp_path):
    bad = tmp_path / "bad.png"
    bad.write_text("no")
    said = []
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(bad), ""))
    monkeypatch.setattr(QMessageBox, "warning", lambda parent, title, text: said.append(text))
    trigger(window.signature_menu, "Add from a picture…")
    assert said and "picture" in said[0] and window.signature_menu.store.list() == []


# ---- locked copy ----------------------------------------------------------------------------------

def test_save_a_locked_copy_from_the_file_menu(window, monkeypatch, tmp_path, text_pdf):
    w, t = window, window.current_tab()
    add_from_picture(w, monkeypatch, tmp_path, "Me")
    click(t, 0, (300, 300))
    modified, before = t.pdf.modified, open(text_pdf, "rb").read()
    out, asked, said = str(tmp_path / "copy.pdf"), [], []

    def ask(parent, title, suggest, kinds):
        asked.append(suggest)
        return out[:-4], ""

    monkeypatch.setattr(QFileDialog, "getSaveFileName", ask)
    monkeypatch.setattr(MainWindow, "_say", lambda self, text: said.append(text))
    assert w.act_locked.isEnabled()
    w.act_locked.trigger()
    assert asked[0].endswith(" (locked).pdf")
    with pymupdf.open(out) as copy:
        assert list(copy[0].annots()) == []
    assert open(text_pdf, "rb").read() == before and t.pdf.modified == modified and t.pdf.path == str(text_pdf)
    assert len(marks(t)) == 1 and w.tabs.count() == 1
    assert "does not prove who signed" in said[0]


def test_a_locked_copy_over_the_original_is_refused(window, monkeypatch, text_pdf):
    before, said = open(text_pdf, "rb").read(), []
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(text_pdf), ""))
    monkeypatch.setattr(QMessageBox, "warning", lambda parent, title, text: said.append(text))
    window.act_locked.trigger()
    assert "new name" in said[0] and open(text_pdf, "rb").read() == before


def test_the_buttons_need_an_open_file(qapp):
    w = MainWindow()
    assert not w.act_signature.isEnabled() and not w.act_locked.isEnabled()
