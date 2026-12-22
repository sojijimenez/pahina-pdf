import os
import subprocess
import sys
from pathlib import Path

import main as app_main
from ui import selftest

ROOT = Path(__file__).resolve().parent.parent


def test_selftest_steps_all_pass():
    lines = selftest.run()
    assert [name for name, _ in lines] == ["render", "ocr", "word", "compress", "window", "single_window", "fonts", "signature"] and all(detail for _, detail in lines)


def test_main_selftest_prints_ok_and_exits_zero(capsys, tmp_path, monkeypatch):
    monkeypatch.setenv("TEMP", str(tmp_path)); monkeypatch.setenv("TMP", str(tmp_path))
    assert app_main.main(["PahinaPDF", "--selftest"]) == 0
    assert "SELFTEST OK" in capsys.readouterr().out
    assert "SELFTEST OK" in (tmp_path / "PahinaPDF-selftest.txt").read_text("utf-8")  # a windowed exe has no console, so it also writes a file


def test_a_failing_step_is_reported_and_exits_one(capsys, tmp_path, monkeypatch):
    monkeypatch.setenv("TEMP", str(tmp_path)); monkeypatch.setenv("TMP", str(tmp_path))
    import pdfcore.ocr as ocr
    monkeypatch.setattr(ocr, "tessdata_dir", lambda: str(tmp_path / "no-tessdata-here"))
    assert app_main.main(["PahinaPDF", "--selftest"]) == 1
    out = capsys.readouterr().out
    assert "SELFTEST FAILED" in out and "ocr" in out and "SELFTEST OK" not in out
    assert "SELFTEST FAILED" in (tmp_path / "PahinaPDF-selftest.txt").read_text("utf-8")


def test_selftest_in_a_fresh_process_via_the_command_line(tmp_path):
    env = dict(os.environ, TEMP=str(tmp_path), TMP=str(tmp_path))
    done = subprocess.run([sys.executable, str(ROOT / "main.py"), "--selftest"], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0 and "SELFTEST OK" in done.stdout, done.stdout + done.stderr


def test_selftest_does_not_touch_the_users_settings(qapp, tmp_settings):
    selftest.run()
    assert not list(tmp_settings.rglob("PahinaPDF.ini"))  # no recent file, no last page


def test_selftest_leaves_no_files_behind_but_the_report(tmp_path, monkeypatch):
    monkeypatch.setenv("TEMP", str(tmp_path)); monkeypatch.setenv("TMP", str(tmp_path)); import tempfile
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    selftest.run(); assert [p.name for p in tmp_path.iterdir()] == []


def test_normal_start_still_opens_the_window_and_files(qapp, text_pdf, monkeypatch):
    """main() without --selftest must still build the window and open the files named on the command line."""
    opened = []
    import ui.app
    monkeypatch.setattr(ui.app.MainWindow, "open_file", lambda self, p, page=None: opened.append(p))
    monkeypatch.setattr("PySide6.QtWidgets.QApplication.exec", lambda self: 0)
    assert app_main.main(["PahinaPDF", text_pdf]) == 0 and opened == [text_pdf]



def test_the_fonts_step_proves_all_three_fonts_in_bold_italic_underline_and_says_so_when_the_files_are_missing(monkeypatch):
    from pdfcore import textfont
    detail = dict(selftest.run())["fonts"]
    assert all(textfont.available(f) for f in ("Arial", "Times New Roman", "Courier New")) and "3 fonts" in detail and "embedded" in detail
    monkeypatch.setattr(textfont, "FONTS_DIR", r"C:\no\such\folder")
    assert "no Arial" in dict(selftest.run())["fonts"]  # not a failure: the app then falls back to MuPDF's own fonts
