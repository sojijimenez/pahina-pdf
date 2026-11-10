"""The printer driver's own settings window (tray, quality, colour, paper type, ...), through pywin32; no new dependency.

The window works on a DEVMODE (the driver's settings block). Qt cannot be handed one, but it reads the printer's per-user default
DEVMODE when a QPrinter is made. So for the length of one print job the chosen DEVMODE is the per-user default (PRINTER_INFO_9),
and the one that was there is put back afterwards, always (see `chosen_settings`). Nothing here touches the printer-wide defaults."""
import base64
import contextlib
import ctypes
import json
import os
from ctypes import wintypes

import pywintypes
import win32con
import win32print

OFFLINE = 0x400  # PRINTER_ATTRIBUTE_WORK_OFFLINE: Windows has the printer set to "Use Printer Offline"
DUPLEX = {"off": 1, "long": 2, "short": 3}  # DMDUP_SIMPLEX, DMDUP_VERTICAL (flip on the long edge), DMDUP_HORIZONTAL


# every field of a DEVMODE we can read back and write again; DriverData is the driver's own private block
_DEVMODE_FIELDS = ["BitsPerPel", "Collate", "Color", "Copies", "DefaultSource", "DisplayFixedOutput", "DisplayFlags", "DisplayFrequency",
                   "DisplayOrientation", "DitherType", "DriverData", "DriverVersion", "Duplex", "Fields", "FormName", "ICMIntent", "ICMMethod",
                   "LogPixels", "MediaType", "Nup", "Orientation", "PanningHeight", "PanningWidth", "PaperLength", "PaperSize", "PaperWidth",
                   "PelsHeight", "PelsWidth", "Position_x", "Position_y", "PrintQuality", "Scale", "SpecVersion", "TTOption", "YResolution"]
RECOVERY_FILE = "printer-default-recovery.json"


class _Info9(ctypes.Structure):
    _fields_ = [("pDevMode", ctypes.c_void_p)]


@contextlib.contextmanager
def _printer(name):
    h = win32print.OpenPrinter(name)
    try:
        yield h
    finally:
        win32print.ClosePrinter(h)


def is_offline(name: str) -> bool:
    try:
        with _printer(name) as h:
            return bool(win32print.GetPrinter(h, 2)["Attributes"] & OFFLINE)
    except Exception:  # a printer Windows cannot open is "not working", not offline
        return False


def current_devmode(name: str):
    """The settings a new job would start with: this user's default for the printer, else the printer's own. None if there are none."""
    with _printer(name) as h:
        return win32print.GetPrinter(h, 9)["pDevMode"] or win32print.GetPrinter(h, 2)["pDevMode"]


def fill(devmode, paper_id=None, landscape=None, duplex=None, copies=None):
    """Put what our window shows into the DEVMODE (paper by Windows paper id, orientation, two-sided "off"/"long"/"short", copies)."""
    if paper_id:
        devmode.PaperSize = paper_id
        devmode.Fields |= win32con.DM_PAPERSIZE
    if landscape is not None:
        devmode.Orientation = 2 if landscape else 1
        devmode.Fields |= win32con.DM_ORIENTATION
    if duplex is not None:
        devmode.Duplex = DUPLEX[duplex]
        devmode.Fields |= win32con.DM_DUPLEX
    if copies:
        devmode.Copies = copies
        devmode.Fields |= win32con.DM_COPIES
    return devmode


def edit(hwnd: int, name: str, devmode) -> bool:
    """Open the driver's settings window on `devmode`, which is changed in place. Returns False if the user pressed Cancel (nothing changed)."""
    with _printer(name) as h:
        answer = win32print.DocumentProperties(hwnd, h, name, devmode, devmode, win32con.DM_IN_BUFFER | win32con.DM_IN_PROMPT | win32con.DM_OUT_BUFFER)
    return answer == win32con.IDOK


def _set_user_default(h, devmode):
    if devmode is not None:
        win32print.SetPrinter(h, 9, {"pDevMode": devmode}, 0)
    else:  # a NULL DEVMODE deletes the per-user default; pywin32 cannot pass None, so call Windows directly
        if not ctypes.WinDLL("winspool.drv").SetPrinterW(wintypes.HANDLE(int(h)), 9, ctypes.byref(_Info9(None)), 0):
            raise OSError("The printer's own settings could not be put back.")


def recovery_path() -> str:
    """Next to PahinaPDF.ini."""
    from PySide6.QtCore import QSettings
    return os.path.join(os.path.dirname(QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, "PahinaPDF", "PahinaPDF").fileName()), RECOVERY_FILE)


def _dump(devmode) -> dict | None:
    if devmode is None:
        return None
    return {k: base64.b64encode(bytes(getattr(devmode, k))).decode() if k == "DriverData" else getattr(devmode, k) for k in _DEVMODE_FIELDS}


def _load(h, saved: dict | None):
    """A DEVMODE with the saved values (started from the printer's own, so the sizes and names are right)."""
    if saved is None:
        return None
    dm = win32print.GetPrinter(h, 2)["pDevMode"]
    for k, v in saved.items():
        setattr(dm, k, base64.b64decode(v) if k == "DriverData" else v)
    return dm


def _write_recovery(name: str, before):
    """What was there, written down BEFORE it is changed, so a crash during the job can be undone at the next start."""
    path = recovery_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"printer": name, "devmode": _dump(before)}, f)


def _delete_recovery():
    try:
        os.remove(recovery_path())
    except FileNotFoundError:
        pass


@contextlib.contextmanager
def chosen_settings(name: str, devmode):
    """For the job inside the `with`: `devmode` is this user's default for the printer. Whatever was there before comes back afterwards,
    when the job ends, fails or is cancelled. With no DEVMODE, nothing is touched. What was there is also written to a recovery file
    first, deleted after the put-back; `recover` uses it if the program died mid-job."""
    if devmode is None:
        yield
        return
    with _printer(name) as h:
        before = win32print.GetPrinter(h, 9)["pDevMode"]
        _write_recovery(name, before)
        try:
            _set_user_default(h, devmode)
            yield
        finally:
            _set_user_default(h, before)
            _delete_recovery()  # not reached if the put-back failed: the file stays for the next start


def recover() -> bool:
    """At program start: if the last run died in the middle of a job, put the printer's per-user default back as the file says.
    Returns True if there was something to put back."""
    path = recovery_path()
    if not os.path.exists(path):
        return False
    try:
        with open(path, encoding="utf-8") as f:
            saved = json.load(f)
        name, before = saved["printer"], saved["devmode"]
        h = win32print.OpenPrinter(name)
    except (OSError, ValueError, KeyError, TypeError, pywintypes.error):  # a file we cannot read, or a printer that is gone: nothing to put back
        _delete_recovery()
        return True
    try:
        _set_user_default(h, _load(h, before))
    except Exception:  # could not put it back now: the file stays, the next start tries again
        return False
    finally:
        win32print.ClosePrinter(h)
    _delete_recovery()
    return True
