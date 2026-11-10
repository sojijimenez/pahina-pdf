"""F2 edits the selected text; the Typewriter and Text box tools stay on after a text is finished."""
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from uihelpers import click, drag, shown, type_and_commit
from ui.app import MainWindow
from ui.tools import BoxTool, SelectTool, TypewriterTool

from pdfcore.marks import add_box


def test_f2_edits_the_selected_text_with_the_cursor_at_the_end(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf)
    add_box(t.pdf.doc[0], (60, 300, 300, 330), "Hello", 14, (0, 0, 0), 0, "Courier New", None)
    t.refresh()
    click(t, 0, (100, 315))
    assert isinstance(t.view.tool, SelectTool) and t.view.editor is None
    QTest.keyClick(t.view.viewport(), Qt.Key_F2)
    ed = t.view.editor
    assert ed is not None and ed.toPlainText() == "Hello" and ed.textCursor().position() == 5


def test_typewriter_stays_on_after_a_text_and_a_click_outside(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf)
    t.view.set_tool(TypewriterTool(t))
    click(t, 0, (100, 300)); t.view.editor.insertPlainText("one")
    click(t, 0, (300, 500))  # click outside ends the first text
    QApplication.processEvents()
    assert isinstance(t.view.tool, TypewriterTool)
    click(t, 0, (300, 500)); type_and_commit(t, "two")
    assert sorted(m.info["content"] for m in t.pdf.doc[0].annots()) == ["one", "two"]
    assert isinstance(t.view.tool, TypewriterTool)


def test_text_box_tool_stays_on_after_a_box(qapp, text_pdf):
    t = shown(MainWindow(), text_pdf)
    t.view.set_tool(BoxTool(t))
    drag(t, 0, (100, 100), (260, 150)); type_and_commit(t, "box")
    assert isinstance(t.view.tool, BoxTool)
