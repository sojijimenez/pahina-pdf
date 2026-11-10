"""The update notice: version compare, the 12-hour gate, and what the window does with the answer (no network)."""
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import ui.app
from ui import updatecheck as uc

ROOT = Path(__file__).resolve().parent.parent
NOW = datetime(2026, 11, 9, 12, 0, tzinfo=timezone.utc)


def test_versions_compare_by_number_not_text():
    assert uc.is_newer("1.10.0", "1.9.0") and uc.is_newer("1.0.1", "1.0.0")
    assert not uc.is_newer("1.0.0", "1.0.0") and not uc.is_newer("0.9", "1.0.0")
    assert not uc.is_newer("junk", "1.0.0") and not uc.is_newer(None, "1.0.0")


def test_latest_version_reads_json_and_hides_every_failure():
    assert uc.latest_version(lambda: json.dumps({"version": "1.2.3"}).encode()) == "1.2.3"
    def boom():
        raise OSError("offline")
    assert uc.latest_version(boom) is None
    assert uc.latest_version(lambda: b"not json") is None
    assert uc.latest_version(lambda: b'{"version": "x"}') is None
    assert uc.latest_version(lambda: b'{}') is None


def test_due_after_twelve_hours_or_when_unknown():
    stamp = lambda d: (NOW - d).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert uc.due(None, NOW) and uc.due("garbage", NOW)
    assert not uc.due(stamp(timedelta(hours=11)), NOW) and uc.due(stamp(timedelta(hours=12)), NOW)


def test_version_is_the_same_in_app_and_setup_script():
    iss = re.search(r'#define AppVersion "([^"]+)"', (ROOT / "installer" / "pahinapdf.iss").read_text("utf-8")).group(1)
    assert iss == ui.app.VERSION


@pytest.fixture
def win(qapp, monkeypatch, tmp_path):
    from PySide6.QtCore import QSettings
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path))
    w = ui.app.MainWindow()
    asked, opened = [], []
    monkeypatch.setattr(w, "_ask_update", lambda v: asked.append(v) or True)
    monkeypatch.setattr(w, "_say", lambda text: asked.append(text))
    monkeypatch.setattr(ui.app.QDesktopServices, "openUrl", lambda u: opened.append(u.toString()))
    w.asked, w.opened = asked, opened
    return w


def test_newer_version_asks_and_download_opens_the_page(win):
    win._update_result("99.0.0", manual=False)
    assert win.asked == ["99.0.0"] and win.opened == [uc.DOWNLOAD_URL]


def test_later_is_remembered_but_a_manual_check_asks_again(win, monkeypatch):
    monkeypatch.setattr(win, "_ask_update", lambda v: win.asked.append(v) or False)
    win._update_result("99.0.0", manual=False)
    win._update_result("99.0.0", manual=False)
    assert win.asked == ["99.0.0"] and win.opened == []
    win._update_result("99.0.0", manual=True)
    assert win.asked == ["99.0.0", "99.0.0"]


def test_same_version_and_no_answer(win):
    win._update_result(ui.app.VERSION, manual=False)
    win._update_result(None, manual=False)
    assert win.asked == []
    win._update_result(ui.app.VERSION, manual=True)
    win._update_result(None, manual=True)
    assert len(win.asked) == 2 and "newest" in win.asked[0] and "internet" in win.asked[1]


def test_startup_uses_saved_answer_inside_twelve_hours_and_respects_the_switch(win, monkeypatch):
    started = []
    monkeypatch.setattr(uc.Fetch, "start", lambda self: started.append(1))
    win._settings.setValue("update_last_check", NOW.strftime("%Y-%m-%dT%H:%M:%SZ"))
    win._settings.setValue("update_latest", "99.0.0")
    win._check_updates(now=NOW + timedelta(hours=1))
    assert win.asked == ["99.0.0"] and not started
    win._check_updates(now=NOW + timedelta(hours=13))
    assert started == [1]
    win._settings.setValue("check_for_updates", False)
    win._check_updates(now=NOW + timedelta(hours=40))
    assert started == [1]
