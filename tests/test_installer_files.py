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


def _check_setup():
    import importlib.util
    spec = importlib.util.spec_from_file_location("check_setup", ROOT / "installer" / "check_setup.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m


def source_lines():
    """(pattern, folder it goes to) for every line of [Files] that packs source code."""
    return re.findall(r'^Source: "([^"]+)"; DestDir: "\{app\}\\source([^"]*)"', ISS, re.M)


def test_installer_copies_the_source_by_a_safe_list():
    """Named files and *.py only, never the whole project folder: a file left lying there must not travel."""
    lines = source_lines()
    assert len(lines) >= 18 and '"..\\*"' not in ISS and "recursesubdirs" not in ISS[ISS.index("AGPL-3.0"):]
    for pattern, _ in lines:
        assert "*" not in pattern or pattern.endswith("\\*.py"), pattern
    assert "InfoAfterFile=README_FIRST.txt" in ISS and (ROOT / "installer" / "README_FIRST.txt").exists()


def test_the_safe_list_holds_all_the_source_and_passes_its_own_check():
    m, got = _check_setup(), set()
    for pattern, _ in source_lines():
        base = ROOT / "installer"
        got |= {p.resolve() for p in (base / pattern).parent.glob(Path(pattern).name)}
    assert m.private([str(p) for p in got]) == []
    for folder in ("ui", "pdfcore", "tests", "tools", "installer"):
        missing = {p.resolve() for p in (ROOT / folder).iterdir() if p.is_file() and p.suffix not in (".tmp", ".pyc")} - got
        assert missing == set(), folder


def test_an_update_leaves_only_source_code_in_the_source_folder():
    part = ISS[ISS.index("[InstallDelete]"):ISS.index("[Icons]")]
    assert r'Type: files; Name: "{app}\source\*.pdf"' in part


def test_the_check_names_every_file_that_does_not_belong(tmp_path):
    m = _check_setup(); r = str(ROOT)
    good = [r + p for p in (r"\installer\..\ui\app.py", r"\installer\..\LICENSE", r"\dist\PahinaPDF\PahinaPDF.exe",
                            r"\dist\PahinaPDF\_internal\docx\templates\default.docx", r"\dist\PahinaPDF\_internal\base_library.zip",
                            r"\dist\PahinaPDF\_internal\resources\tick.png")]  # the app's own white tick
    bad = [r + p for p in (r"\installer\..\Audit memo (OCR).pdf", r"\installer\..\notes.txt", r"\installer\..\AGENTS.md", r"\installer\..\ui\photo.jpg",
                           r"\installer\..\_working\x.py", r"\dist\PahinaPDF\_internal\memo.PDF")] + [r"C:\Users\x\secret.key"]
    log = "Reading file\n" + "".join(f"   Compressing: {p}\n" for p in good + bad) + "   Compressing Setup program executable\n"
    assert m.packed(log) == [str(Path(p).resolve()) if ".." in p else p for p in good + bad]
    assert len(m.private(m.packed(log))) == len(bad) and m.private(m.packed("\n".join(f" Compressing: {p}" for p in good))) == []


def test_a_setup_file_with_a_private_file_is_deleted_and_the_build_stops(tmp_path, capsys):
    m = _check_setup(); log, setup = tmp_path / "log.txt", tmp_path / "setup.exe"
    for text in (f"Compressing: {ROOT}\\memo.pdf\n", "nothing listed\n"):
        log.write_text(text); setup.write_text("x"); assert m.main(["", str(log), str(setup)]) == 1 and not setup.exists()
    assert "memo.pdf" in capsys.readouterr().out
    log.write_text(f"Compressing: {ROOT}\\main.py\n"); setup.write_text("x"); assert m.main(["", str(log), str(setup)]) == 0 and setup.exists()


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
    assert cmd.index("get_tessdata.py") < cmd.index("PyInstaller") < cmd.index("pahinapdf.iss") < cmd.index("check_setup.py")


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
