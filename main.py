import os
import sys
import tempfile

SELFTEST_FILE = "PahinaPDF-selftest.txt"


def selftest() -> int:
    """PahinaPDF.exe --selftest. Prints SELFTEST OK (or the step that failed) and also writes it to a file in the
    temp folder, because the installed program has no console."""
    from ui import selftest as steps
    try:
        lines = [f"ok  {name}: {detail}" for name, detail in steps.run()] + ["SELFTEST OK"]
        code = 0
    except steps.SelftestError as e:
        lines, code = [f"SELFTEST FAILED: {e}"], 1
    text = "\n".join(lines)
    if sys.stdout is not None:
        print(text)
    folder = os.environ.get("TEMP") or tempfile.gettempdir()
    try:
        with open(os.path.join(folder, SELFTEST_FILE), "w", encoding="utf-8") as f:
            f.write(text + "\n")
    except OSError:
        pass
    return code


def main(argv=None) -> int:
    argv = sys.argv if argv is None else argv
    if "--selftest" in argv:
        return selftest()
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from ui import theme
    from ui.app import MainWindow, app_icon
    from ui.single import FileServer, send_files
    app = QApplication.instance() or QApplication(argv)
    app.setOrganizationName("PahinaPDF")
    app.setApplicationName("PahinaPDF")
    app.setWindowIcon(app_icon())
    from ui import driver
    driver.recover()  # a job that died while the printer's own settings were in use left its saved default changed
    # One window: the first process claims the pipe name before the slow part (making the window), so files that
    # Explorer starts at the same moment find it and are handed over. If nothing answers, this one goes on alone.
    server = FileServer()
    if not server.start() and send_files(argv[1:]):
        return 0
    theme.apply(app)
    win = MainWindow()
    server.attach(win)
    win.showMaximized()  # opens full screen, as the user prefers
    for path in argv[1:]:
        win.open_file(path)
    def carry_on():
        win.offer_recovery()  # work left unsaved when the app or the computer stopped
        if not argv[1:]:
            win.restore_session()  # after it, so a recovered file is not opened a second time

    QTimer.singleShot(0, carry_on)
    QTimer.singleShot(3000, win._check_updates)  # a moment after the window is up
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
