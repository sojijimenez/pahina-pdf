"""Tell the person when a newer Pahina PDF is out. A notice only: nothing is downloaded or installed here.

Each release on GitHub carries a small latest.json, e.g. {"version": "1.1.0"}. Every failure (no internet, timeout,
404, bad JSON, missing key) means "no update"; nothing is raised or shown unless the person asked for the check."""
import json
import re
import urllib.request
from datetime import datetime, timedelta, timezone

from PySide6.QtCore import QThread, Signal

RELEASES_URL = "https://github.com/sojijimenez/pahina-pdf/releases/latest"
DOWNLOAD_URL = "https://bit.ly/Pahina-download"  # short link to RELEASES_URL; the destination is never edited (paid on this plan)
LATEST_URL = RELEASES_URL + "/download/latest.json"
TIMEOUT_SECONDS = 5
RECHECK_AFTER = timedelta(hours=12)
STAMP = "%Y-%m-%dT%H:%M:%SZ"
_VERSION = re.compile(r"^\d+(\.\d+)*$")


def parse_version(text):
    """"1.10.0" -> (1, 10, 0); anything that is not dotted whole numbers -> None."""
    return tuple(int(p) for p in text.split(".")) if isinstance(text, str) and _VERSION.match(text.strip()) else None


def is_newer(latest, current) -> bool:
    a, b = parse_version(latest), parse_version(current)
    return a is not None and b is not None and a > b


def fetch_latest_json() -> bytes:
    with urllib.request.urlopen(LATEST_URL, timeout=TIMEOUT_SECONDS) as response:
        return response.read(65536)


def latest_version(fetch=fetch_latest_json):
    """The "version" value of latest.json, or None on any failure."""
    try:
        value = json.loads(fetch())["version"]
    except Exception:  # deliberately silent: the check must never disturb the program
        return None
    return value if parse_version(value) is not None else None


def due(last_check_utc, now: datetime) -> bool:
    try:
        return now - datetime.strptime(last_check_utc, STAMP).replace(tzinfo=timezone.utc) >= RECHECK_AFTER
    except (TypeError, ValueError):
        return True


class Fetch(QThread):
    """Reads latest.json off the screen thread; `done` carries the version text, or "" when it could not be read."""
    done = Signal(str)

    def run(self):
        self.done.emit(latest_version() or "")
