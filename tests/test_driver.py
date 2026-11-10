"""ui.driver on the real printers of this PC: the chosen settings reach Qt for one job, and the saved ones come back exactly."""
import pytest
import win32print
from PySide6.QtPrintSupport import QPrinter, QPrinterInfo

from ui import driver

NAMES = [n for n in ("Microsoft Print to PDF", "EPSON L5190 Series") if n in [i.printerName() for i in QPrinterInfo.availablePrinters()]]


def saved(name):
    """Everything saved for the printer: this user's default and the printer's own, down to the driver's private bytes."""
    with driver._printer(name) as h:
        out = []
        for level in (9, 2):
            d = win32print.GetPrinter(h, level)["pDevMode"]
            out.append(None if d is None else (bytes(d.DriverData), d.Orientation, d.Copies, d.Color, d.Duplex, d.PaperSize, d.Fields))
        return out


@pytest.mark.parametrize("name", NAMES or [pytest.param("", marks=pytest.mark.skip("no known printer on this PC"))])
@pytest.mark.parametrize("fails", [False, True])
def test_chosen_settings_reach_qt_for_one_job_and_the_saved_ones_are_identical_after(qapp, name, fails):
    before = saved(name)
    dm = driver.fill(driver.current_devmode(name), paper_id=9, landscape=True, duplex="short", copies=2)
    try:
        with driver.chosen_settings(name, dm):
            p = QPrinter(QPrinterInfo.printerInfo(name), QPrinter.PrinterMode.HighResolution)
            assert p.pageLayout().orientation().name == "Landscape" and p.copyCount() == 2
            if fails:
                raise RuntimeError("the job failed")
    except RuntimeError:
        assert fails
    assert saved(name) == before  # identical, also when the job failed


def test_no_devmode_touches_nothing(qapp):
    name = (NAMES or [None])[0]
    if name is None:
        pytest.skip("no known printer on this PC")
    before = saved(name)
    with driver.chosen_settings(name, None):
        assert saved(name) == before


def test_offline_flag_matches_windows(qapp):
    if "EPSON L5190 Series" not in NAMES:
        pytest.skip("this PC has no EPSON L5190")
    with driver._printer("EPSON L5190 Series") as h:
        flag = bool(win32print.GetPrinter(h, 2)["Attributes"] & 0x400)
    assert driver.is_offline("EPSON L5190 Series") is flag
    assert driver.is_offline("Microsoft Print to PDF") is False and driver.is_offline("no such printer") is False


def test_fill_sets_only_what_it_is_given():
    class D:
        PaperSize = Orientation = Duplex = Copies = 0
        Fields = 0
    d = driver.fill(D(), landscape=False, copies=3)
    assert (d.Orientation, d.Copies, d.PaperSize, d.Duplex) == (1, 3, 0, 0)


# ---- a crash in the middle of a job (REPAIR of Task 32) ----------------------------------------------------

import os

NAME = (NAMES or [None])[0]


def clear_user_default(name):
    with driver._printer(name) as h:
        driver._set_user_default(h, None)


def user_default(name):
    with driver._printer(name) as h:
        return driver._dump(win32print.GetPrinter(h, 9)["pDevMode"])


def crash_during_job(name):
    """What a job does up to the point the program dies: write the recovery file, change the per-user default, never put it back."""
    dm = driver.fill(driver.current_devmode(name), paper_id=9, landscape=True, duplex="short", copies=3)
    with driver._printer(name) as h:
        driver._write_recovery(name, win32print.GetPrinter(h, 9)["pDevMode"])
        driver._set_user_default(h, dm)


@pytest.mark.skipif(NAME is None, reason="no known printer on this PC")
@pytest.mark.parametrize("had_default", [False, True])
def test_a_crash_mid_job_is_undone_at_the_next_start(qapp, had_default):
    try:
        if had_default:  # this user already had a default of their own for the printer
            with driver._printer(NAME) as h:
                driver._set_user_default(h, driver.fill(driver.current_devmode(NAME), landscape=True, copies=2))
        before = user_default(NAME); saved_all = saved(NAME)
        crash_during_job(NAME)
        assert user_default(NAME) != before and os.path.exists(driver.recovery_path())  # the damage, and the note about it
        assert driver.recover() is True
        assert user_default(NAME) == before and saved(NAME) == saved_all and not os.path.exists(driver.recovery_path())  # identical, file gone
        assert driver.recover() is False  # nothing left to do
    finally:
        clear_user_default(NAME)


@pytest.mark.skipif(NAME is None, reason="no known printer on this PC")
def test_a_normal_job_leaves_no_recovery_file_and_writes_one_while_it_runs(qapp):
    dm = driver.fill(driver.current_devmode(NAME), copies=2)
    with driver.chosen_settings(NAME, dm):
        assert os.path.exists(driver.recovery_path())
    assert not os.path.exists(driver.recovery_path())
    try:
        with driver.chosen_settings(NAME, dm):
            raise RuntimeError("failed")
    except RuntimeError:
        pass
    assert not os.path.exists(driver.recovery_path())
    with driver.chosen_settings(NAME, None):  # nothing chosen: nothing written
        assert not os.path.exists(driver.recovery_path())


def test_recovery_with_no_file_or_a_bad_file_or_a_missing_printer_is_harmless(qapp):
    assert driver.recover() is False
    os.makedirs(os.path.dirname(driver.recovery_path()), exist_ok=True)
    open(driver.recovery_path(), "w").write("not json")
    assert driver.recover() is True and not os.path.exists(driver.recovery_path())
    open(driver.recovery_path(), "w").write('{"printer": "no such printer", "devmode": null}')
    assert driver.recover() is True and not os.path.exists(driver.recovery_path())


def test_the_program_start_runs_the_recovery_but_the_selftest_does_not(qapp, monkeypatch):
    import main as app_main
    calls = []
    monkeypatch.setattr(driver, "recover", lambda: calls.append(1))
    monkeypatch.setattr(app_main, "selftest", lambda: 0)
    assert app_main.main(["PahinaPDF", "--selftest"]) == 0 and calls == []
    import ui.app
    monkeypatch.setattr(ui.app.MainWindow, "open_file", lambda self, p, page=None: None)
    monkeypatch.setattr("PySide6.QtWidgets.QApplication.exec", lambda self: 0)
    assert app_main.main(["PahinaPDF"]) == 0 and calls == [1]
