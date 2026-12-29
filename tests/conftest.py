"""Test files built on the fly. Every file fixture writes into tmp_path and returns its path."""
import os

import pymupdf
import pytest
from PySide6.QtCore import QEvent

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

A4 = (595, 842)
WORDS = "alpha beta gamma"


def _put(page, pt, text, fontsize=12):
    """Write text so it reads upright at displayed point pt, whatever /Rotate is."""
    page.insert_text(pymupdf.Point(pt) * page.derotation_matrix, text, fontsize=fontsize, rotate=page.rotation)


def _page_with_text(doc, n, rotation=0):
    page = doc.new_page(width=A4[0], height=A4[1])
    page.set_rotation(rotation)
    _put(page, (72, 72), f"Page {n}", 18)
    _put(page, (72, 110), WORDS, 14)
    return page


def _scan_source(w, h):
    src = pymupdf.open()
    page = src.new_page(width=w, height=h)
    page.insert_text((72, 144), "Invoice 2026 Total", fontsize=36)
    return page


def _ink_origin(page, word_pos=(72, 144), dpi=300):
    """Displayed top-left of the dark pixels of the word drawn at word_pos (fontsize 36)."""
    solo = pymupdf.open().new_page(width=page.rect.width, height=page.rect.height)
    solo.insert_text(word_pos, "Invoice", fontsize=36)
    clip = pymupdf.Rect(word_pos[0] - 10, word_pos[1] - 50, word_pos[0] + 150, word_pos[1] + 20)
    pix = solo.get_pixmap(dpi=dpi, clip=clip, colorspace=pymupdf.csGRAY)
    dark = [(x, y) for y in range(pix.height) for x in range(pix.width) if pix.pixel(x, y)[0] < 128]
    k = 72 / dpi
    return (clip.x0 + min(x for x, _ in dark) * k, clip.y0 + min(y for _, y in dark) * k)


# Where the word "Invoice" is drawn on page 1 of scanned_pdf (displayed top-left of its ink).
KNOWN_INVOICE_POS = _ink_origin(_scan_source(*A4))


@pytest.fixture
def text_pdf(tmp_path):
    doc = pymupdf.open()
    for i in range(10):
        _page_with_text(doc, i + 1)
    path = tmp_path / "text.pdf"
    doc.save(path)
    return str(path)


@pytest.fixture
def rotated_pdf(tmp_path):
    doc = pymupdf.open()
    for i, rot in enumerate((0, 90, 270)):
        _page_with_text(doc, i + 1, rot)
    path = tmp_path / "rotated.pdf"
    doc.save(path)
    return str(path)


@pytest.fixture
def scanned_pdf(tmp_path):
    """Two pages that are only a 300-dpi picture of text. Page 2 is stored portrait with /Rotate 90."""
    doc = pymupdf.open()
    page1 = doc.new_page(width=A4[0], height=A4[1])
    page1.insert_image(page1.rect, pixmap=_scan_source(*A4).get_pixmap(dpi=300, colorspace=pymupdf.csGRAY))
    page2 = doc.new_page(width=A4[0], height=A4[1])
    page2.set_rotation(90)
    pix = _scan_source(A4[1], A4[0]).get_pixmap(dpi=300, colorspace=pymupdf.csGRAY)
    page2.insert_image(page2.rect * page2.derotation_matrix, pixmap=pix, rotate=90)
    path = tmp_path / "scanned.pdf"
    doc.save(path)
    return str(path)


@pytest.fixture
def bookmarks_pdf(tmp_path):
    doc = pymupdf.open()
    for i in range(6):
        _page_with_text(doc, i + 1)
    doc.set_toc([[1, "Part A", 1], [1, "Part B", 3], [1, "Part C", 5]])
    path = tmp_path / "bookmarks.pdf"
    doc.save(path)
    return str(path)


@pytest.fixture
def encrypted_pdf(tmp_path):
    doc = pymupdf.open()
    for i in range(3):
        _page_with_text(doc, i + 1)
    path = tmp_path / "encrypted.pdf"
    doc.save(path, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="secret", owner_pw="owner")
    return str(path)


@pytest.fixture
def table_pdf(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page(width=A4[0], height=A4[1])
    x0, y0, w, h = 72, 100, 120, 30
    for i in range(4):
        page.draw_line((x0, y0 + i * h), (x0 + 3 * w, y0 + i * h))
        page.draw_line((x0 + i * w, y0), (x0 + i * w, y0 + 3 * h))
    cells = [["Item", "Qty", "Cost"], ["Nails", "10", "50"], ["Sand", "4", "300"]]
    for r, row in enumerate(cells):
        for c, text in enumerate(row):
            page.insert_text((x0 + c * w + 6, y0 + r * h + 20), text, fontsize=12)
    path = tmp_path / "table.pdf"
    doc.save(path)
    return str(path)


@pytest.fixture
def big_pdf(tmp_path):
    doc = pymupdf.open()
    for i in range(1000):
        page = doc.new_page(width=A4[0], height=A4[1])
        page.insert_text((72, 72), f"Page {i + 1}", fontsize=18)
    path = tmp_path / "big.pdf"
    doc.save(path, deflate=True)
    return str(path)


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication

    from ui import theme

    app = QApplication.instance() or QApplication([])
    from PySide6.QtGui import QFontDatabase

    from pdfcore import textfont
    for files in textfont.FAMILIES.values():  # the offscreen test platform has no fonts of its own: give it the ones the app uses
        for name in files:
            QFontDatabase.addApplicationFont(os.path.join(textfont.FONTS_DIR, name))
    theme.apply(app)
    yield app
    # A test's dialog with no parent stays alive (its own signals hold it) until Python shuts down, after the application:
    # that crashed about half of the runs. The app gives every window a parent, so only tests leave these behind.
    for w in [w for w in app.topLevelWidgets() if w.parent() is None]:  # menus with a parent go with it
        w.deleteLater()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture
def tmp_settings(tmp_path):
    """The app's ini-format QSettings (QSettings(IniFormat, UserScope, "PahinaPDF", "PahinaPDF")) write into tmp_path."""
    from PySide6.QtCore import QSettings

    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path))
    return tmp_path


@pytest.fixture(autouse=True)
def _isolate_ui_settings(request):
    """Any test that uses a Qt app writes its settings under tmp_path, never into the real user profile."""
    if "qapp" in request.fixturenames:
        request.getfixturevalue("tmp_settings")


@pytest.fixture(autouse=True)
def _own_pipe_name(monkeypatch, request):
    """Tests never talk to (or listen as) a real running Pahina PDF: each gets its own single-window pipe name."""
    monkeypatch.setenv("PAHINAPDF_PIPE", f"PahinaPDF-test-{os.getpid()}-{abs(hash(request.node.nodeid))}")


@pytest.fixture(autouse=True)
def _empty_clipboard():
    """A copied mark left on the offscreen clipboard crashes Qt as the test process closes (the real Windows one does not)."""
    yield
    from PySide6.QtWidgets import QApplication
    if QApplication.instance():
        QApplication.clipboard().clear()


@pytest.fixture(autouse=True)
def _own_recovery_folder(monkeypatch, tmp_path_factory):
    """Recovery copies of test work never go near the real ones."""
    monkeypatch.setenv("PAHINAPDF_RECOVERY", str(tmp_path_factory.mktemp("recovery")))
    yield
    from PySide6.QtWidgets import QApplication
    if QApplication.instance():  # a window a test left open must not write copies into the next test's folder
        for w in QApplication.topLevelWidgets():
            if getattr(w, "_keeper", None):
                w._keeper.stop()

