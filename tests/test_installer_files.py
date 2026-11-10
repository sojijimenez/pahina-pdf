"""The packaging files say what the spec promises (the real proof is installing the built setup file: see Task 17)."""
import re
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ISS = (ROOT / "installer" / "pahinapdf.iss").read_text("utf-8")
SPEC = (ROOT / "installer" / "pahinapdf.spec").read_text("utf-8")


def test_icon_has_the_four_sizes():
    data = (ROOT / "resources" / "app.ico").read_bytes()
    reserved, kind, count = struct.unpack_from("<HHH", data)
    sizes = sorted((data[6 + 16 * i] or 256) for i in range(count))
    assert (reserved, kind, sizes) == (0, 1, [16, 32, 48, 256])


def test_app_icon_loads(qapp):
    from ui.app import app_icon
    assert not app_icon().isNull()


def test_installer_is_per_user_with_open_with_and_start_menu():
    assert "PrivilegesRequired=lowest" in ISS and r"DefaultDirName={localappdata}\Programs\Pahina PDF" in ISS
    assert 'Name: "{group}\\{#AppName}"' in ISS and "ChangesAssociations=yes" in ISS
    assert r"Software\Classes\.pdf\OpenWithProgids" in ISS and 'ValueName: "PahinaPDF.pdf"' in ISS and "uninsdeletevalue" in ISS
    assert '"{app}\\{#AppExe}"" ""%1""' in ISS  # the open command passes the file
    assert "HKLM" not in ISS and "HKCR" not in ISS  # nothing machine-wide
    assert r"Software\Classes\.pdf" in ISS and "UserChoice" not in ISS  # the default PDF program is not touched


def test_installer_copies_the_source_but_not_junk():
    line = next(ln for ln in ISS.splitlines() if ln.startswith('Source: "..\\*"'))
    assert r'DestDir: "{app}\source"' in line
    for junk in (".venv", ".claude", "build", "dist", "_working", "__pycache__", ".pyc", "traineddata"):
        assert junk in line.split("Excludes:")[1]
    assert "InfoAfterFile=README_FIRST.txt" in ISS and (ROOT / "installer" / "README_FIRST.txt").exists()


def test_desktop_shortcut_is_optional_and_app_id_is_a_guid():
    assert 'Name: "desktopicon"' in ISS and "unchecked" in ISS
    assert re.search(r"AppId=\{\{[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}\}", ISS)


def test_pyinstaller_bundles_the_ocr_data_and_leaves_out_the_heavy_extras():
    assert "eng.traineddata" in SPEC and "console=False" in SPEC
    for name in ("tkinter", "onnxruntime", "PySide6.QtWebEngineCore", "PySide6.Qt3DCore"):
        assert f'"{name}"' in SPEC


def test_readme_first_has_the_plain_steps():
    text = (ROOT / "installer" / "README_FIRST.txt").read_text("utf-8")
    for must in ("Windows protected your PC", "More info", "Run anyway", "Open with", "Default apps", ".pdf", "AGPL", "source"):
        assert must in text


def test_build_script_runs_the_three_steps_in_order():
    cmd = (ROOT / "installer" / "build.cmd").read_text("utf-8")
    assert cmd.index("get_tessdata.py") < cmd.index("PyInstaller") < cmd.index("ISCC")


def test_the_build_does_not_leave_out_anything_the_app_imports():
    """The packaged exe once started with 'No module named PySide6.QtNetwork' because the spec excluded a module the app had
    started to use, and the self-test did not touch it. Every module imported by the program's own files must stay in the build."""
    import re
    excluded = set(re.findall(r'"([\w.]+)"', SPEC[SPEC.index("excludes=["):SPEC.index("],", SPEC.index("excludes=["))]))
    used = set()
    for folder in ("ui", "pdfcore"):
        for f in (ROOT / folder).glob("*.py"):
            used |= set(re.findall(r"^\s*(?:from|import)\s+([\w.]+)", f.read_text("utf-8"), re.M))
    used |= set(re.findall(r"^\s*(?:from|import)\s+([\w.]+)", (ROOT / "main.py").read_text("utf-8"), re.M))
    clash = sorted(m for m in used for e in excluded if m == e or m.startswith(e + "."))
    assert clash == [], f"the spec excludes modules the app imports: {clash}"
