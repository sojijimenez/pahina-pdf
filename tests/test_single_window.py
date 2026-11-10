"""A second file opens as a tab in the window that is already running (no second window)."""
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from PySide6.QtNetwork import QLocalSocket
from PySide6.QtTest import QTest

from ui.app import MainWindow
from ui.single import FileServer, send_files

ROOT = Path(__file__).resolve().parent.parent


def running(qapp):
    server = FileServer()
    assert server.start()
    w = MainWindow(); w.show(); server.attach(w)
    return server, w


def pump(qapp, ms=300):
    QTest.qWait(ms)


def send(paths, **kw) -> bool:
    """send_files as a second process would call it: it blocks, while the running window keeps handling events."""
    out = []
    t = threading.Thread(target=lambda: out.append(send_files(paths, **kw)))
    t.start()
    while t.is_alive():
        QTest.qWait(20)
    return out[0]


def test_two_files_from_a_second_launch_become_two_tabs(qapp, text_pdf, rotated_pdf):
    server, w = running(qapp)
    assert send([text_pdf, rotated_pdf])
    pump(qapp)
    assert [w.tabs.tabText(i) for i in range(w.tabs.count())] == [Path(text_pdf).name, Path(rotated_pdf).name]
    server.close()


def test_a_second_process_cannot_also_become_the_window(qapp):
    first = FileServer(); second = FileServer()
    assert first.start() and not second.start()
    first.close()


def test_sending_to_nobody_says_so_quickly(qapp, text_pdf):
    assert not send([text_pdf], wait=0.3)


def test_a_stale_name_does_not_stop_start_up(qapp):
    FileServer().close()  # never started: nothing to clean, still no error
    server = FileServer()
    assert server.start()  # removeServer first, so a name left by a crash is taken over
    server.close()


def test_files_that_arrive_before_the_window_exists_are_opened_once_it_does(qapp, text_pdf):
    server = FileServer(); assert server.start()
    assert send([text_pdf]); pump(qapp, 100)
    w = MainWindow(); w.show(); server.attach(w); pump(qapp)
    assert w.tabs.count() == 1
    server.close()


def test_a_path_with_n_tilde_arrives_intact(qapp, text_pdf, tmp_path):
    import shutil
    odd = tmp_path / "Señor ₱.pdf"; shutil.copy(text_pdf, odd)
    server, w = running(qapp)
    assert send([str(odd)]); pump(qapp)
    assert w.tabs.tabText(0) == "Señor ₱.pdf"
    server.close()


def test_the_window_comes_to_the_front(qapp, text_pdf):
    server, w = running(qapp)
    w.showMinimized(); pump(qapp, 100)
    assert w.isMinimized() and send([text_pdf]); pump(qapp)
    assert not w.isMinimized()
    server.close()


def test_no_files_just_brings_the_window_forward(qapp):
    server, w = running(qapp)
    assert send([]); pump(qapp)
    assert w.tabs.count() == 0
    server.close()


def test_selftest_never_listens(tmp_path):
    env = dict(os.environ, PAHINAPDF_PIPE="PahinaPDF-test-selftest", TEMP=str(tmp_path), TMP=str(tmp_path))
    out = subprocess.run([sys.executable, str(ROOT / "main.py"), "--selftest"], capture_output=True, text=True, env=env, cwd=ROOT, timeout=120)
    assert "SELFTEST OK" in out.stdout
    assert not send([], name="PahinaPDF-test-selftest", wait=0.3)  # nothing is listening under that name


def test_main_hands_its_files_to_the_running_window_and_exits(qapp, text_pdf, rotated_pdf, monkeypatch):
    import main as app_main
    import ui.single
    monkeypatch.setattr("PySide6.QtWidgets.QApplication.exec", lambda self: pytest.fail("main fell through and started its own window"))
    server, w = running(qapp)
    monkeypatch.setattr(ui.single, "send_files", lambda paths: send(paths))  # here the window shares this thread: keep it pumping
    assert app_main.main(["PahinaPDF", text_pdf, rotated_pdf]) == 0  # nothing is opened here, nothing blocks
    pump(qapp)
    assert w.tabs.count() == 2
    server.close()


def test_main_alone_becomes_the_window_and_opens_its_files(qapp, text_pdf, monkeypatch):
    import main as app_main
    import ui.app
    opened = []
    monkeypatch.setattr(ui.app.MainWindow, "open_file", lambda self, p, page=None: opened.append(p))
    monkeypatch.setattr("PySide6.QtWidgets.QApplication.exec", lambda self: 0)
    assert app_main.main(["PahinaPDF", text_pdf]) == 0 and opened == [text_pdf]


class Recorder:
    """A stand-in for the window: records the files it is given."""
    def __init__(self):
        self.files = []
    def open_file(self, path, page=None):
        self.files.append(path)
    def isMinimized(self): return False
    def show(self): pass
    def raise_(self): pass
    def activateWindow(self): pass


def test_sixty_sends_in_a_row_all_arrive_and_none_is_slow(qapp):
    """Every send must say True and arrive. (With QLocalSocket.waitForBytesWritten about one in three stalled 3 s and said False.)"""
    import time
    server = FileServer(); assert server.start(); rec = Recorder(); server.attach(rec)
    slowest = 0.0
    for i in range(60):
        t0 = time.monotonic(); assert send([f"C:/x/file{i}.pdf", "C:/x/Señor ₱.pdf"]); slowest = max(slowest, time.monotonic() - t0)
    pump(qapp, 500)
    assert len(rec.files) == 120 and rec.files[::2] == [os.path.abspath(f"C:/x/file{i}.pdf") for i in range(60)] and slowest < 1.0
    assert all(f.endswith("Señor ₱.pdf") for f in rec.files[1::2])
    server.close()


def test_send_is_false_only_when_nobody_answers(qapp, text_pdf, monkeypatch):
    import ui.single
    assert not send([text_pdf], wait=0.3)  # nobody listening
    def refuse(*a, **k): raise PermissionError("busy")
    monkeypatch.setattr(ui.single, "open", refuse, raising=False)
    server, w = running(qapp); assert not send([text_pdf], wait=0.3); server.close()


def test_the_claim_check_reads_the_error_of_its_own_call(qapp):
    import ui.single
    a = ui.single._claim("PahinaPDF-test-claim-check"); assert a is not None
    assert ui.single._claim("PahinaPDF-test-claim-check") is None  # taken: ERROR_ALREADY_EXISTS, read per thread
    ui.single._release(a)
    b = ui.single._claim("PahinaPDF-test-claim-check"); assert b is not None; ui.single._release(b)
