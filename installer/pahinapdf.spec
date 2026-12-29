# PyInstaller spec: a one-folder build of Pahina PDF (dist\PahinaPDF\PahinaPDF.exe, no console window).
# Run from the project root:  .venv\Scripts\python -m PyInstaller --noconfirm --clean installer\pahinapdf.spec
import os

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

a = Analysis(
    [os.path.join(ROOT, "main.py")],
    pathex=[ROOT],
    datas=[
        (os.path.join(ROOT, "resources", "app.ico"), "resources"),
        (os.path.join(ROOT, "resources", "tick.png"), "resources"),
        (os.path.join(ROOT, "resources", "tessdata", "eng.traineddata"), os.path.join("resources", "tessdata")),
    ],
    # pdf2docx and win32com are imported inside functions (they are slow to load), so name them here
    hiddenimports=["pdf2docx", "docx", "win32com.client", "pythoncom", "pywintypes"],
    excludes=[
        "tkinter", "onnxruntime", "pytest", "PIL", "matplotlib", "scipy", "IPython", "notebook",
        "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick", "PySide6.Qt3DCore",
        "PySide6.Qt3DRender", "PySide6.Qt3DInput", "PySide6.Qt3DLogic", "PySide6.Qt3DAnimation", "PySide6.Qt3DExtras",
        "PySide6.QtQuick", "PySide6.QtQml", "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtMultimedia",
        "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtSql",
        "PySide6.QtBluetooth", "PySide6.QtNfc", "PySide6.QtSensors", "PySide6.QtSerialPort", "PySide6.QtRemoteObjects",
    ],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="PahinaPDF",
    console=False,  # a windowed program: --selftest therefore also writes %TEMP%\PahinaPDF-selftest.txt
    icon=os.path.join(ROOT, "resources", "app.ico"),
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="PahinaPDF", upx=False)
