"""Batch 5: links, bookmarks, Back, and coming back to the same files and zoom."""
import pymupdf
import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication

import ui.app
from ui.app import MainWindow
from uihelpers import click, shown

WEB = "https://example.org/a/very/plain?page=1"


@pytest.fixture
def links_pdf(tmp_path):
    d = pymupdf.open()
    for i in range(3):
        d.new_page().insert_text((72, 72), f"Page {i + 1}")
    p = d[0]
    at = lambda y: pymupdf.Rect(60, y, 200, y + 20)
    p.insert_link({"kind": pymupdf.LINK_GOTO, "from": at(100), "page": 2, "to": pymupdf.Point(0, 0)})
    p.insert_link({"kind": pymupdf.LINK_URI, "from": at(140), "uri": WEB})
    p.insert_link({"kind": pymupdf.LINK_URI, "from": at(180), "uri": "file:///C:/Windows/notepad.exe"})
    p.insert_link({"kind": pymupdf.LINK_LAUNCH, "from": at(220), "file": "other.exe"})
    d.set_toc([[1, "Start", 1], [2, "Middle", 2], [1, "End", 3]])
    path = tmp_path / "links.pdf"
    d.save(path)
    return str(path)


@pytest.fixture
def opened(monkeypatch):
    urls = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda u: urls.append(u.toString()) or True)
    return urls


@pytest.fixture
def said(monkeypatch):
    notes = []
    monkeypatch.setattr(ui.app.DocTab, "_say", lambda self, text: notes.append(text))
    return notes


def test_a_page_link_jumps_and_back_returns(qapp, links_pdf, opened):
    w = MainWindow(); t = shown(w, links_pdf)
    assert not w.back_button.isVisible()
    click(t, 0, (100, 110))
    assert t.view.current_page() == 2 and w.back_button.isVisible() and not opened
    w.act_back.trigger()
    assert t.view.current_page() == 0 and not w.back_button.isVisible()


def test_a_web_link_opens_only_after_yes_and_shows_the_address(qapp, links_pdf, opened, monkeypatch):
    w = MainWindow(); t = shown(w, links_pdf); asked = []
    monkeypatch.setattr(ui.app.DocTab, "_ask_web", lambda self, url: asked.append(url) or False)
    click(t, 0, (100, 150))
    assert asked == [WEB] and opened == []
    monkeypatch.setattr(ui.app.DocTab, "_ask_web", lambda self, url: True)
    click(t, 0, (100, 150))
    assert opened == [WEB]


def test_links_that_run_things_or_open_files_are_not_followed(qapp, links_pdf, opened, said, monkeypatch):
    w = MainWindow(); t = shown(w, links_pdf)
    monkeypatch.setattr(ui.app.DocTab, "_ask_web", lambda self, url: pytest.fail("never offered"))
    click(t, 0, (100, 190))
    click(t, 0, (100, 230))
    assert opened == [] and len(said) == 2 and t.view.current_page() == 0


def test_the_pointer_is_a_hand_over_a_link_and_the_hand_tool_follows_it_too(qapp, links_pdf):
    w = MainWindow(); t = shown(w, links_pdf)
    assert t.select_tool.hover(0, pymupdf.Point(100, 110)) == Qt.CursorShape.PointingHandCursor
    w.tool_actions["hand"].trigger()
    click(t, 0, (100, 110))
    assert t.view.current_page() == 2


def test_bookmarks_share_the_left_panel(qapp, links_pdf, text_pdf):
    w = MainWindow(); t = shown(w, links_pdf)
    assert t.side_tabs.isVisible() and [t.side_tabs.tabText(i) for i in range(2)] == ["Pages", "Bookmarks"]
    t.side_tabs.setCurrentIndex(1); QApplication.processEvents()
    assert t.bookmarks.isVisible() and not t.thumbs.isVisible()
    end = t.bookmarks.topLevelItem(1)
    assert end.text(0) == "End" and t.bookmarks.topLevelItem(0).child(0).text(0) == "Middle"
    t.bookmarks.itemClicked.emit(end, 0)
    assert t.view.current_page() == 2 and w.back_button.isVisible()
    w.act_thumbs.trigger()
    assert not t.side.isVisible()
    w.act_thumbs.trigger()
    plain = shown(w, text_pdf)
    assert not plain.side_tabs.isVisible() and plain.thumbs.isVisible()


def test_no_empty_strip_between_the_left_panel_and_the_page(qapp, links_pdf):
    w = MainWindow(); t = shown(w, links_pdf)
    assert t.view.x() - t.side.width() <= 8, (t.view.x(), t.side.width())


def test_zoom_and_open_files_come_back(qapp, links_pdf, text_pdf):
    w = MainWindow(); shown(w, links_pdf); t = shown(w, text_pdf)
    t.view.set_zoom(t.view.zoom * 1.5); percent = t.view.zoom_percent()
    w.close()
    again = MainWindow(); again.show(); again.restore_session(); QApplication.processEvents()
    assert [again.tabs.widget(i).pdf.path for i in range(again.tabs.count())] == [links_pdf, str(text_pdf)]
    assert again.tabs.currentIndex() == 1 and again.current_tab().view.zoom_percent() == percent


def test_a_file_that_is_gone_is_skipped_quietly(qapp, links_pdf, tmp_path):
    w = MainWindow(); w._settings.setValue("session", [str(tmp_path / "gone.pdf"), links_pdf])
    w.restore_session()
    assert w.tabs.count() == 1
