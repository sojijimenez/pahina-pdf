"""One row of group names: the ribbon tabs. The menu row under the title bar is gone."""
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from ui.app import MainWindow


def shown(qapp):
    w = MainWindow()
    w.show()
    w.activateWindow()
    qapp.processEvents()
    return w


def test_the_menu_row_is_gone(qapp):
    w = shown(qapp)
    assert w.menuBar().isHidden()
    w.close()


def test_every_home_command_is_a_button_or_under_more(qapp):
    w = shown(qapp)
    page = w.ribbon.widget(0).actions()
    more = [a for a in page if a.text() == "More"][0].menu().actions()
    for a in w.menu_home.actions():
        if not a.isSeparator():
            assert (a in page) != (a in more), a.text()
    w.close()


def test_shortcuts_work_without_the_menu_row(qapp, monkeypatch):
    seen = []
    monkeypatch.setattr(MainWindow, "open_folder_search", lambda self: seen.append("folder"))
    monkeypatch.setattr(MainWindow, "open_dialog", lambda self: seen.append("open"))
    w = shown(qapp)
    w.ribbon.setCurrentIndex(2)  # shortcuts must not depend on the tab in front
    QTest.keyClick(w, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
    QTest.keyClick(w, Qt.Key.Key_O, Qt.KeyboardModifier.ControlModifier)
    assert seen == ["folder", "open"]
    w.close()


def test_alt_and_a_letter_still_changes_the_tab(qapp):
    w = shown(qapp)
    QTest.keyClick(w, Qt.Key.Key_P, Qt.KeyboardModifier.AltModifier)
    assert w.ribbon.currentIndex() == 2
    w.close()
