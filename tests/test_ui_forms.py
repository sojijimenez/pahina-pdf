"""Filling a form on the page: type, tick, choose and Tab, as a person does it."""
import os
import shutil

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from pdfcore import forms
from ui.app import MainWindow
from uihelpers import click, shown


@pytest.fixture
def form_tab(qapp, tmp_path):
    path = str(tmp_path / "form.pdf")
    shutil.copy(os.path.join(os.path.dirname(__file__), "data", "form_reportlab.pdf"), path)
    w = MainWindow()
    tab = shown(w, path)
    yield tab
    w.deleteLater()


def by_name(tab, name, on=""):
    return next(f for f in forms.fields(tab.pdf.doc[0]) if f.name == name and (not on or f.on == on))


def press_on(tab, name, on=""):
    r = by_name(tab, name, on).rect
    click(tab, 0, ((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2))


def type_in(tab, text):
    ed = tab.view.editor
    assert ed is not None, "no box to type in"
    QTest.keyClicks(ed, text)


def key(tab, k, mod=Qt.KeyboardModifier.NoModifier):
    QTest.keyClick(tab.view.editor or tab.view, k, mod)
    QApplication.processEvents()


def test_click_type_and_enter_fills_a_text_field(form_tab):
    press_on(form_tab, "name")
    type_in(form_tab, "Juan Made-Up")
    key(form_tab, Qt.Key.Key_Return)
    assert form_tab.view.editor is None
    assert by_name(form_tab, "name").value == "Juan Made-Up"
    form_tab.undo()
    assert by_name(form_tab, "name").value == ""


def test_escape_leaves_the_field_as_it_was(form_tab):
    press_on(form_tab, "name")
    type_in(form_tab, "no")
    key(form_tab, Qt.Key.Key_Escape)
    assert by_name(form_tab, "name").value == ""
    assert not form_tab.pdf.can_undo


def test_tab_keeps_what_was_typed_and_goes_to_the_next_field(form_tab):
    press_on(form_tab, "name")
    type_in(form_tab, "one")
    key(form_tab, Qt.Key.Key_Tab)
    type_in(form_tab, "two")  # the remarks box
    key(form_tab, Qt.Key.Key_Tab)  # on to the tick box
    key(form_tab, Qt.Key.Key_Space)
    assert by_name(form_tab, "name").value == "one"
    assert by_name(form_tab, "remarks").value == "two"
    assert by_name(form_tab, "agree").value is True
    key(form_tab, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)
    assert form_tab.view.editor is not None and form_tab.view.editor.toPlainText() == "two"


def test_click_ticks_and_unticks_a_box_and_picks_a_radio_button(form_tab):
    press_on(form_tab, "agree")
    assert by_name(form_tab, "agree").value is True
    press_on(form_tab, "agree")
    assert by_name(form_tab, "agree").value is False
    press_on(form_tab, "size", "small")
    press_on(form_tab, "size", "large")
    assert (by_name(form_tab, "size", "small").value, by_name(form_tab, "size", "large").value) == (False, True)


def test_a_list_field_offers_its_choices(form_tab):
    press_on(form_tab, "city")
    menu = form_tab.field_menu
    assert [a.text() for a in menu.actions()] == ["Manila", "Cebu", "Davao"]
    menu.actions()[2].trigger()
    menu.close()
    assert by_name(form_tab, "city").value == "Davao"


def test_the_hand_tool_fills_too(form_tab):
    form_tab.window().tool_actions["hand"].trigger()
    press_on(form_tab, "agree")
    assert by_name(form_tab, "agree").value is True


def test_fields_are_tinted_and_show_a_pointer(form_tab):
    assert len(form_tab.view.field_items()) == len(forms.fields(form_tab.pdf.doc[0]))
    r = by_name(form_tab, "name").rect
    assert form_tab.link_at(0, ((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2))[0] == "field"
