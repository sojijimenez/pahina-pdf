"""The app is called Pahina PDF. The old name may remain only in the project folder name, the commit-message prefix
and the chat/project notes (AGENTS.md, plan, spec), never in code, tests, the installer or what the user sees."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OLD = ["PDF " + "Reader", "PDF" + "Reader", "pdf" + "reader"]  # written in pieces so this file does not match itself
SKIP = {".venv", "_working", "dist", "build", ".git", "__pycache__", ".pytest_cache", "tessdata"}


def code_and_installer_files():
    for f in ROOT.rglob("*"):
        if f.is_file() and f.suffix in {".py", ".iss", ".spec", ".cmd", ".txt", ".ini", ".toml"} and not SKIP & set(f.relative_to(ROOT).parts) and f.name != "test_app_name.py":
            yield f


def test_no_old_app_name_in_code_tests_or_installer():
    hits = [f"{f.relative_to(ROOT)}: {old}" for f in code_and_installer_files() for old in OLD
            if old.lower() in f.read_text("utf-8", "ignore").replace("Apps/" + OLD[0], "").lower()]  # the project folder keeps the old name (release.cmd)
    assert hits == []


def test_no_old_app_name_in_file_names():
    names = [str(f.relative_to(ROOT)) for f in ROOT.rglob("*") if not SKIP & set(f.relative_to(ROOT).parts) and any(o.lower().replace(" ", "") in f.name.lower() for o in OLD)]
    assert names == []


def test_the_new_names_are_in_place(qapp):
    from PySide6.QtCore import QSettings

    import main
    from ui.app import APP, MainWindow
    iss = (ROOT / "installer" / "pahinapdf.iss").read_text("utf-8")
    spec = (ROOT / "installer" / "pahinapdf.spec").read_text("utf-8")
    assert APP == "Pahina PDF" and MainWindow().windowTitle() == "Pahina PDF by sojicreates" and main.SELFTEST_FILE == "PahinaPDF-selftest.txt"
    assert 'AppExe "PahinaPDF.exe"' in iss and r"DefaultDirName={localappdata}\Programs\Pahina PDF" in iss
    assert "OutputBaseFilename=PahinaPDF-Setup-" in iss and 'ValueName: "PahinaPDF.pdf"' in iss and r"Software\Classes\PahinaPDF.pdf" in iss
    assert 'name="PahinaPDF"' in spec
    s = MainWindow()._settings
    assert (s.organizationName(), s.applicationName()) == ("PahinaPDF", "PahinaPDF") and QSettings is not None


def test_about_box_text_uses_the_new_name(qapp):
    import ui.app
    from PySide6.QtWidgets import QMessageBox
    texts = []
    orig = QMessageBox.exec
    QMessageBox.exec = lambda self: texts.append((self.windowTitle(), self.text())) or 0
    try:
        ui.app.MainWindow().about()
    finally:
        QMessageBox.exec = orig
    assert texts[0][0] == "About Pahina PDF" and f"Version {ui.app.VERSION}" in texts[0][1] and "Pahina PDF by sojicreates" in texts[0][1]
