"""Bar changes while a text is being typed go to the text being typed (the editor), and go into the mark with the text as ONE undo step:
nothing is checkpointed, restyled or redrawn in the document while the editor is open. Through the real bar buttons."""
import pymupdf
import pytest
from helpers import ap_bytes, foxit_mark
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from uihelpers import click, double_click, shown

from pdfcore.marks import add_box, text_style
from ui.app import MainWindow
from ui.tools import TypewriterTool

_KEEP: list = []


@pytest.fixture(autouse=True)
def _hold_pages():
    yield
    _KEEP.clear()


def first(t, page=0):
    _KEEP.append(t.pdf.doc[page])  # PyMuPDF frees a mark with its page
    return list(_KEEP[-1].annots())[0]


def ink(t, rect):
    t.view.centerOn(t.view.page_to_scene(0, pymupdf.Rect(rect)).center())
    QApplication.processEvents()
    r = t.view.mapFromScene(t.view.page_to_scene(0, pymupdf.Rect(rect))).boundingRect()
    img = t.view.viewport().grab(r).toImage()
    return sum(1 for x in range(img.width()) for y in range(img.height()) if (lambda c: c.red() + c.green() + c.blue() < 600)(img.pixelColor(x, y)))


def window(kind, text_pdf, tmp_path):
    w = MainWindow()
    if kind == "foxit":
        doc = pymupdf.open(text_pdf)
        foxit_mark(doc[0], (60, 300, 300, 312), "Old words", 9.5)
        path = tmp_path / "foxit.pdf"
        doc.save(path)
        t = shown(w, str(path))
    else:
        t = shown(w, text_pdf)
        if kind == "pahina":
            add_box(t.pdf.doc[0], (60, 300, 300, 330), "Old words", 14, (0, 0, 0), 0, "Arial", None)
            t.refresh()
    w.show()
    QApplication.processEvents()
    return w, t


@pytest.mark.parametrize("kind", ["foxit", "pahina"])
def test_b_i_u_while_editing_an_existing_text_change_only_the_editor_until_the_commit(qapp, text_pdf, tmp_path, kind):
    w, t = window(kind, text_pdf, tmp_path)
    mark = first(t)
    was = text_style(mark)
    ap_before = ap_bytes(t.pdf.doc, mark.xref)
    double_click(t, 0, (100, 306))
    ed = t.view.editor
    assert ed is not None
    for name in ("bold", "italic", "underline"):
        w.mark_bar.style_buttons[name].click()  # the real buttons
    QApplication.processEvents()
    assert t.view.editor is ed  # still typing
    assert not t.pdf.can_undo and not t.pdf.modified  # nothing was checkpointed or changed in the document
    assert ap_bytes(t.pdf.doc, first(t).xref) == ap_before and text_style(first(t))["bold"] == was["bold"]  # the stored mark is as it was
    assert ed.font().bold() == (not was["bold"]) and ed.font().italic() and ed.font().underline()  # what is typed shows the change
    ed.moveCursor(ed.textCursor().MoveOperation.End)
    ed.insertPlainText(" more")
    click(t, 0, (400, 700))  # click outside commits
    QTest.qWait(50)
    assert t.view.editor is None
    m = first(t)
    st = text_style(m)
    assert m.info["content"].replace("\r\n", "\n").startswith("Old words more")
    assert (st["bold"], st["italic"], st["underline"]) == (not was["bold"], True, True) and st["font"] == was["font"]
    assert ink(t, (40, 292, 340, 336)) > 30  # the mark is on the page
    assert t.pdf.modified
    t.undo()  # ONE step takes back text and style together
    m = first(t)
    assert m.info["content"] == "Old words" and text_style(m)["bold"] == was["bold"] and not text_style(m)["italic"] and not t.pdf.can_undo


@pytest.mark.parametrize("kind", ["foxit", "pahina"])
def test_every_bar_value_while_editing_goes_into_the_mark_at_the_commit(qapp, text_pdf, tmp_path, kind):
    w, t = window(kind, text_pdf, tmp_path)
    double_click(t, 0, (100, 306))
    ed = t.view.editor
    bar = w.mark_bar
    bar.font_box.setCurrentText("Times New Roman")
    bar.size_box.setValue(16)
    bar.set_color((0, 0, 1))
    bar.set_fill((1, 1, 0.5))
    bar.align_box.setCurrentIndex(1)
    QApplication.processEvents()
    assert ed.font().family() == "Times New Roman" and ed.font().pixelSize() == 16 and ed.look()["color"] == (0, 0, 1)
    assert not t.pdf.can_undo and not t.pdf.modified
    QTest.keyClick(ed, Qt.Key_Return, Qt.ControlModifier)
    QTest.qWait(50)
    st = text_style(first(t))
    assert (st["font"], st["fontsize"], st["color"], st["fill"], st["align"]) == ("Times New Roman", 16, (0, 0, 1), (1, 1, 0.5), 1)
    t.undo()
    assert not t.pdf.can_undo and text_style(first(t))["font"] != "Times New Roman"


def test_nothing_is_committed_when_nothing_changed_and_the_bar_goes_back_to_the_selection(qapp, text_pdf, tmp_path):
    w, t = window("pahina", text_pdf, tmp_path)
    double_click(t, 0, (100, 310))
    QTest.keyClick(t.view.editor, Qt.Key_Return, Qt.ControlModifier)
    assert not t.pdf.can_undo
    double_click(t, 0, (100, 310))
    w.mark_bar.style_buttons["bold"].click()
    w.mark_bar.style_buttons["bold"].click()  # bold on and off again: no change
    QTest.keyClick(t.view.editor, Qt.Key_Return, Qt.ControlModifier)
    assert not t.pdf.can_undo


def test_the_typewriter_edits_an_existing_text_with_the_bar_too_and_the_bar_goes_back_after(qapp, text_pdf, tmp_path):
    w, t = window("foxit", text_pdf, tmp_path)
    t.view.set_tool(TypewriterTool(t))
    click(t, 0, (100, 306))
    ed = t.view.editor
    assert w.mark_bar.style_buttons["bold"].isChecked()  # the bar shows this text (it is bold), not what new texts get
    w.mark_bar.style_buttons["bold"].click()
    assert not ed.look()["bold"] and not t.pdf.can_undo
    QTest.keyClick(ed, Qt.Key_Return, Qt.ControlModifier)
    QTest.qWait(50)
    assert not text_style(first(t))["bold"] and not w.mark_bar.style_buttons["bold"].isChecked()  # and the bar shows what new texts get again
    assert not w.mark_bar.style.bold  # the new-text default was not changed by a change made for this text


def test_new_text_takes_the_whole_bar_style_and_is_one_undo_step(qapp, text_pdf, tmp_path):
    w, t = window("new", text_pdf, tmp_path)
    bar = w.mark_bar
    t.view.set_tool(TypewriterTool(t))
    click(t, 0, (80, 400))
    ed = t.view.editor
    ed.insertPlainText("Typed here")
    for name in ("bold", "italic", "underline"):
        bar.style_buttons[name].click()
    bar.font_box.setCurrentText("Arial")
    bar.size_box.setValue(18)
    bar.set_color((0.8, 0, 0))
    bar.align_box.setCurrentIndex(0)
    QApplication.processEvents()
    assert ed.font().bold() and ed.font().italic() and ed.font().underline() and ed.font().pixelSize() == 18
    assert not t.pdf.can_undo
    click(t, 0, (400, 700))
    QTest.qWait(50)
    m = first(t)
    st = text_style(m)
    assert m.info["content"] == "Typed here"
    assert (st["bold"], st["italic"], st["underline"], st["font"], st["fontsize"], st["color"]) == (True, True, True, "Arial", 18, (0.8, 0, 0))
    assert ink(t, (70, 385, 330, 425)) > 30
    QTest.keyClick(t.view.editor, Qt.Key_Escape)  # the Typewriter stays on: the click outside opened the next (empty) text
    t.undo()
    assert list(t.pdf.doc[0].annots()) == [] and not t.pdf.can_undo  # one step takes the whole new text away


def test_a_text_box_and_a_callout_take_the_bar_style_too(qapp, text_pdf, tmp_path):
    from uihelpers import drag

    from ui.tools import BoxTool
    w, t = window("new", text_pdf, tmp_path)
    t.view.set_tool(BoxTool(t))
    drag(t, 0, (60, 500), (260, 560))
    w.mark_bar.style_buttons["italic"].click()
    w.mark_bar.size_box.setValue(15)
    t.view.editor.insertPlainText("Boxed")
    QTest.keyClick(t.view.editor, Qt.Key_Return, Qt.ControlModifier)
    QTest.qWait(50)
    st = text_style(first(t))
    assert st["italic"] and st["fontsize"] == 15


def test_with_no_editor_open_the_bar_still_restyles_the_selected_mark_as_before(qapp, text_pdf, tmp_path):
    w, t = window("pahina", text_pdf, tmp_path)
    click(t, 0, (100, 310))
    assert t.view.tool.selected() is not None and t.view.editor is None
    w.mark_bar.style_buttons["bold"].click()
    assert text_style(first(t))["bold"] and t.pdf.can_undo
