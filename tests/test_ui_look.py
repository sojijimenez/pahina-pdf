"""Batch 4, look and brand (findings 13, 15, 16, 20, 21, 22)."""
from pathlib import Path

import pytest
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox, QMessageBox, QPushButton, QToolButton

import ui.app
from ui import theme, updatecheck
from ui.app import MainWindow
from uihelpers import shown

ROOT = Path(__file__).resolve().parent.parent
SITE = "https://sojijimenez-creates.pages.dev"


@pytest.fixture
def styled(qapp):
    old = qapp.styleSheet()
    theme.apply(qapp)
    yield qapp
    qapp.setStyleSheet(old)


def test_options_sit_right_of_the_main_buttons_and_the_page_never_jumps(styled, text_pdf):
    w = MainWindow(); w.resize(1366, 700); t = shown(w, text_pdf); w.resize(1366, 700); QApplication.processEvents()
    top = t.view.mapTo(w, t.view.rect().topLeft()).y()
    for tab in (0, 1):
        w.ribbon.setCurrentIndex(tab); w.tool_actions["pen"].trigger(); QApplication.processEvents()
        page = w.ribbon.currentWidget()
        assert w.mark_bar.isVisible()
        QTest.qWait(50)
        assert w.ribbon.rect().contains(w.ribbon.mapFrom(w, w.mark_bar.geometry().center()))
        assert w.mark_bar.x() >= page.mapTo(w, page.rect().topLeft()).x() + page.sizeHint().width()
        assert w.mark_bar.width_box.isVisible()
        assert t.view.mapTo(w, t.view.rect().topLeft()).y() == top


def test_start_screen_has_one_main_button_and_a_drop_hint(qapp):
    w = MainWindow(); w.show(); QApplication.processEvents()
    buttons = w.start.findChildren(QPushButton)
    assert [b.text() for b in buttons] == ["Open a PDF…", "Combine files and pictures…"]
    assert [bool(b.property("primary")) for b in buttons] == [True, False]
    assert "or drop a file here" in w.start.texts() and w.start.logo.pixmap().width() > 0


def test_page_controls_only_with_a_file(qapp, text_pdf):
    w = MainWindow(); w.show(); QApplication.processEvents()
    controls = [w.page_box, w.page_total, w.zoom_box, w.layout_button]
    assert not any(c.isVisible() for c in controls) and w.footer.isVisible()
    shown(w, text_pdf)
    assert all(c.isVisible() for c in controls)


def test_no_second_fit_width_button(qapp, text_pdf):
    w = MainWindow(); shown(w, text_pdf)
    assert not [b for b in w.statusBar().findChildren(QToolButton) if b.defaultAction() is w.fit_actions[1]]
    assert "Fit width" in [w.zoom_box.itemText(i) for i in range(w.zoom_box.count())]


def pixels(widget):
    image = widget.grab().toImage().convertToFormat(QImage.Format.Format_RGB32)
    return [image.pixelColor(x, y).name() for x in range(image.width()) for y in range(image.height())]


def test_a_ticked_box_has_a_white_tick(styled):
    box = QCheckBox(); box.setChecked(True); box.resize(20, 20); box.show(); QApplication.processEvents()
    seen = pixels(box)
    assert seen.count(theme.NAVY.lower()) > 40 and seen.count("#ffffff") >= 6


def test_the_main_button_is_gold_also_in_a_three_button_box(styled):
    box = QMessageBox()
    made = [box.addButton(n, QMessageBox.ButtonRole.AcceptRole) for n in ("Open them", "Delete them")]
    box.addButton(QMessageBox.StandardButton.Cancel); box.setDefaultButton(made[0]); box.show(); QApplication.processEvents()
    assert pixels(made[0]).count(theme.GOLD.lower()) > 200 and theme.GOLD.lower() not in pixels(made[1])


def test_installer_names_the_maker():
    iss = (ROOT / "installer" / "pahinapdf.iss").read_text(encoding="utf-8")
    assert "AppPublisher=sojicreates" in iss and f"AppPublisherURL={SITE}" in iss
    assert r"resources\tick.png" in iss and "tick.png" in (ROOT / "installer" / "pahinapdf.spec").read_text(encoding="utf-8")


def test_about_links_to_the_website(qapp, monkeypatch):
    seen = []
    monkeypatch.setattr(QMessageBox, "exec", lambda box: seen.append(box.text()) or 0)
    MainWindow().about()
    assert f'href="{SITE}"' in seen[0]


def test_new_version_is_a_thin_line_with_download_and_later(qapp, monkeypatch):
    opened = []
    monkeypatch.setattr(ui.app.QDesktopServices, "openUrl", lambda u: opened.append(u.toString()))
    monkeypatch.setattr(QMessageBox, "exec", lambda box: pytest.fail("no pop-up"))
    w = MainWindow(); w.show(); QApplication.processEvents()
    assert not w.update_line.isVisible()
    w._update_result("99.0.0", manual=False); QApplication.processEvents()
    assert w.update_line.isVisible() and "99.0.0" in w.update_text.text() and w.update_line.height() < 45
    w.update_download.click()
    assert opened == [updatecheck.DOWNLOAD_URL]
    w.update_later.click()
    assert not w.update_line.isVisible() and w._settings.value("update_dismissed") == "99.0.0"


def test_on_a_narrow_window_the_arrow_for_more_buttons_can_be_seen_and_holds_the_rest(styled, text_pdf):
    w = MainWindow(); shown(w, text_pdf); w.resize(800, 700); w.ribbon.setCurrentIndex(1)
    w.tool_actions["pen"].trigger(); QTest.qWait(50)
    arrow = w.ribbon.currentWidget().findChild(QToolButton, "qt_toolbar_ext_button")
    assert arrow.isVisible() and arrow.width() >= 18 and arrow.text() == "»"
    assert pixels(arrow).count(theme.NAVY.lower()) > 5


@pytest.mark.parametrize("width", [683, 800])
def test_every_choice_is_on_screen_in_a_narrow_window(styled, text_pdf, width):
    w = MainWindow(); t = shown(w, text_pdf); w.resize(width, 700); w.ribbon.setCurrentIndex(1); QTest.qWait(50)
    assert w.width() == width
    top = t.view.mapTo(w, t.view.rect().topLeft()).y()
    bar = w.mark_bar
    for tool in ("select", "highlight", "pen", "typewriter", "box", "callout", "check", "date"):
        w.tool_actions[tool].trigger(); QTest.qWait(50)
        for action in bar.actions():
            control = bar.widgetForAction(action)
            if action.isVisible() and control:
                assert control.isVisible() and control.mapTo(w, control.rect().topRight()).x() < width, (tool, action.text())
        assert t.view.mapTo(w, t.view.rect().topLeft()).y() == top, tool


@pytest.mark.parametrize("width", [683, 800])
def test_the_narrow_strip_leaves_the_file_names_and_the_update_line_free(styled, text_pdf, width):
    w = MainWindow(); shown(w, text_pdf); w.resize(width, 700); w.ribbon.setCurrentIndex(1); QTest.qWait(50)

    def area(widget):
        return widget.rect().translated(widget.mapTo(w, widget.rect().topLeft()))

    for update in (False, True):
        if update:
            w._update_result("99.0.0", manual=False)
        for tool in ("highlight", "callout", "typewriter"):
            w.tool_actions[tool].trigger(); QTest.qWait(50)
            strip = w.mark_bar.geometry()
            assert strip.height() <= 40, (tool, strip)  # one row, wherever it went
            if tool == "callout":
                assert strip.width() == width, (tool, strip)  # too many choices for the tab row: the strip
            assert not strip.intersects(area(w.tabs.tabBar())), (tool, strip, area(w.tabs.tabBar()))
            if update:
                assert w.update_line.isVisible() and not strip.intersects(area(w.update_line)), (tool, strip)


@pytest.mark.parametrize("size", [(1366, 728), (1000, 700)])
def test_every_choice_can_be_reached_for_every_tool_and_the_page_stays_put(styled, text_pdf, size):
    w = MainWindow(); t = shown(w, text_pdf); w.resize(*size); w.ribbon.setCurrentIndex(1); QTest.qWait(50)
    top = t.view.mapTo(w, t.view.rect().topLeft()).y()
    bar = w.mark_bar
    for tool in ("select", "highlight", "pen", "typewriter", "box", "callout", "check", "date"):
        w.tool_actions[tool].trigger(); QTest.qWait(50)
        hidden = [a.text() for a in bar.actions() if a.isVisible() and bar.widgetForAction(a) and not bar.widgetForAction(a).isVisible()]
        page = w.ribbon.currentWidget()
        buttons = page.rect().translated(page.mapTo(w, page.rect().topLeft()))
        buttons.setWidth(page.sizeHint().width())
        over = bar.isVisible() and bar.geometry().intersects(buttons)
        assert not over, (tool, bar.geometry())
        assert not hidden and t.view.mapTo(w, t.view.rect().topLeft()).y() == top, (tool, hidden)
