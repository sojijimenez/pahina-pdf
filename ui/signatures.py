"""The Signature button: its menu, adding from a picture or by drawing, the list of saved ones, and placing one."""
import os
import tempfile

import pymupdf
from PySide6.QtCore import QSettings, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetrics, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMenu, QMessageBox,
                               QPushButton, QRadioButton, QVBoxLayout, QWidget)

from pdfcore import signature
from pdfcore.marks import add_signature
from ui import theme
from ui.tools import StampTool

WHAT_IT_IS = ("This puts a picture of your signature on the page. It does not prove who signed. "
              "Your signatures are kept on this computer only.")
PAD = QSize(480, 180)  # the drawing area


def store_for(settings: QSettings) -> signature.SignatureStore:
    """Beside the app's settings file, in the user's own profile."""
    return signature.SignatureStore(os.path.join(os.path.dirname(settings.fileName()), "signatures"))


def _note(text) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    return label


def _picture(png: bytes | str, width, height) -> QLabel:
    """A signature (PNG bytes or its file) on a white box."""
    pix = QPixmap()
    if isinstance(png, str):
        pix.load(png)
    else:
        pix.loadFromData(png)
    label = QLabel()
    label.setPixmap(pix.scaled(width, height, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    label.setStyleSheet(f"background: {theme.WHITE}; border: 1px solid {theme.BORDER};")
    label.setMinimumSize(width + 8, height + 8)
    return label


class SignatureTool(StampTool):
    """Click or drag to place a saved signature; the Select tool then has it, to move or resize."""
    kind = "signature"

    def default_rect(self, pt) -> pymupdf.Rect:
        pix = pymupdf.Pixmap(self.stamp)
        w, h = 150, 150 * pix.height / pix.width
        return pymupdf.Rect(pt.x - w / 2, pt.y - h / 2, pt.x + w / 2, pt.y + h / 2)

    def add(self, page, rect):
        return add_signature(page, rect, self.stamp)


class SignaturePad(QWidget):
    """Draw with the mouse, a pen or a finger. Black on a clear background."""
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(PAD)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.clear()

    def clear(self):
        # drawn at 3 times the size on screen, so it stays sharp on paper
        self.image = QImage(PAD * 3, QImage.Format.Format_ARGB32_Premultiplied)
        self.image.fill(Qt.GlobalColor.transparent)
        self.empty, self._last = True, None
        self.update()
        self.changed.emit()

    def _line(self, a, b):
        p = QPainter(self.image)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(3, 3)
        p.setPen(QPen(QColor(theme.BLACK), 2.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawLine(a, b)
        p.end()
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._last = e.position()

    def mouseMoveEvent(self, e):
        if self._last is not None:
            self._line(self._last, e.position())
            self._last = e.position()
            if self.empty:
                self.empty = False
                self.changed.emit()

    def mouseReleaseEvent(self, e):
        self.mouseMoveEvent(e)
        self._last = None

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(theme.WHITE))
        p.setPen(QPen(QColor(theme.BORDER), 1))
        p.drawRect(0, 0, self.width() - 1, self.height() - 1)
        p.drawLine(30, self.height() - 40, self.width() - 30, self.height() - 40)  # where to sign
        p.drawImage(self.rect(), self.image)
        p.end()


class _SignatureBox(QDialog):
    """Name the signature and save it."""

    def __init__(self, parent, title):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.lay = QVBoxLayout(self)
        self.name_box = QLineEdit()
        self.name_box.setPlaceholderText("For example: Full name, or Initials")
        self.name_box.setMaxLength(40)

    def finish_layout(self):
        self.lay.addWidget(QLabel("Name of this signature:"))
        self.lay.addWidget(self.name_box)
        self.lay.addWidget(_note(WHAT_IT_IS))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        self.save_button = buttons.button(QDialogButtonBox.StandardButton.Save)
        self.save_button.setProperty("primary", True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.lay.addWidget(buttons)
        self.name_box.setFocus()


class NameDialog(_SignatureBox):
    def __init__(self, parent, png: bytes):
        super().__init__(parent, "Add a signature")
        self.lay.addWidget(_note("The white paper has been removed. If this does not look right, click Cancel "
                                 "and take the picture again."))
        self.lay.addWidget(_picture(png, PAD.width(), PAD.height()))
        self.finish_layout()


class DrawDialog(_SignatureBox):
    def __init__(self, parent):
        super().__init__(parent, "Draw a signature")
        self.lay.addWidget(_note("Hold the left mouse button and sign on the line."))
        self.pad = SignaturePad()
        self.lay.addWidget(self.pad)
        self.clear_button = QPushButton("Clear")
        self.clear_button.setAutoDefault(False)
        self.clear_button.clicked.connect(self.pad.clear)
        self.lay.addWidget(self.clear_button, 0, Qt.AlignmentFlag.AlignRight)
        self.finish_layout()
        self.pad.changed.connect(lambda: self.save_button.setEnabled(not self.pad.empty))
        self.save_button.setEnabled(False)

    def png(self) -> bytes:
        """The drawing, cropped to the ink the same way a picture is."""
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "drawn.png")
            self.pad.image.save(path)
            return signature.clean(path)


# Writing fonts that come with Windows, with their files (not every Qt setup lists them by itself)
STYLES = (("Segoe Script", "segoesc.ttf"), ("Ink Free", "Inkfree.ttf"), ("Gabriola", "Gabriola.ttf"))


def type_styles() -> list[str]:
    have = set(QFontDatabase.families())
    for family, file in STYLES:
        if family not in have:
            path = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", file)
            if os.path.exists(path):
                have.update(QFontDatabase.applicationFontFamilies(QFontDatabase.addApplicationFont(path)))
    return [f for f, _ in STYLES if f in have]


class TypeDialog(_SignatureBox):
    def __init__(self, parent):
        super().__init__(parent, "Type a signature")
        self.lay.addWidget(_note("Type your name, then pick how it is written."))
        self.text_box = QLineEdit()
        self.text_box.setPlaceholderText("Your name")
        self.text_box.setMaxLength(60)
        self.lay.addWidget(self.text_box)
        self.style_buttons = []
        for family in type_styles():
            button = QRadioButton("Your name")
            button.setFont(QFont(family, 20))
            button.setStyleSheet(f'font-family: "{family}"; font-size: 20pt;')
            self.lay.addWidget(button)
            self.style_buttons.append(button)
        if self.style_buttons:
            self.style_buttons[0].setChecked(True)
        self.finish_layout()
        self.text_box.textChanged.connect(self._typed)
        self._typed("")
        self.text_box.setFocus()

    def _typed(self, text):
        for button in self.style_buttons:
            button.setText(text.replace("&", "&&") or "Your name")
        self.save_button.setEnabled(bool(text.strip()) and bool(self.style_buttons))
        if not self.name_box.isModified():
            self.name_box.setText(text.strip()[:40])

    def png(self) -> bytes:
        """The typed name in the picked writing, cropped to the ink the same way a picture is."""
        family = next(f for f, b in zip(type_styles(), self.style_buttons) if b.isChecked())
        text = self.text_box.text().strip()
        font = QFont(family)
        font.setPixelSize(110)
        box = QFontMetrics(font).boundingRect(text)
        image = QImage(box.width() + 160, box.height() + 120, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        p = QPainter(image)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.setFont(font)
        p.setPen(QColor(theme.BLACK))
        p.drawText(80 - box.x(), 60 - box.y(), text)
        p.end()
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "typed.png")
            image.save(path)
            return signature.clean(path)


class ManageDialog(QDialog):
    def __init__(self, parent, store: signature.SignatureStore):
        super().__init__(parent)
        self.setWindowTitle("Manage signatures")
        self.setMinimumWidth(420)
        self.store = store
        lay = QVBoxLayout(self)
        self.rows = QVBoxLayout()
        lay.addLayout(self.rows)
        lay.addWidget(_note(WHAT_IT_IS + " Deleting one here does not change files you have already signed."))
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        lay.addWidget(close, 0, Qt.AlignmentFlag.AlignRight)
        items = store.list()
        for sig in items:
            self._row(sig)
        self.none_label = QLabel("No saved signatures.")
        self.none_label.setVisible(not items)
        self.rows.addWidget(self.none_label)

    def _row(self, sig):
        row = QWidget()
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        line.addWidget(_picture(sig.path, 150, 50))
        name = QLabel(sig.name)
        name.setTextFormat(Qt.TextFormat.PlainText)
        line.addWidget(name, 1)
        delete = QPushButton("Delete")
        delete.setAutoDefault(False)
        delete.clicked.connect(lambda: self._delete(sig, row))
        line.addWidget(delete)
        self.rows.addWidget(row)

    def _delete(self, sig, row):
        ask = QMessageBox.question(self, "Delete signature", f"Delete the signature \"{sig.name}\"? This cannot be undone.")
        if ask != QMessageBox.StandardButton.Yes:
            return
        try:
            self.store.delete(sig)
        except signature.SignatureError as e:
            QMessageBox.warning(self, "Delete signature", str(e))
            return
        row.hide()
        row.deleteLater()
        self.none_label.setVisible(not self.store.list())


class SignatureMenu(QMenu):
    """The saved signatures (pick one to place it), then adding and managing. `on_pick(path)`; `on_change()` after a delete."""

    def __init__(self, settings: QSettings, on_pick, on_change, parent=None):
        super().__init__(parent)
        self.settings, self.on_pick, self.on_change = settings, on_pick, on_change
        self.aboutToShow.connect(self.fill)

    @property
    def store(self) -> signature.SignatureStore:
        return store_for(self.settings)

    def fill(self):
        self.clear()
        items = self.store.list()
        for sig in items:
            self.addAction(sig.name.replace("&", "&&"), lambda path=sig.path: self.on_pick(path))
        if items:
            self.addSeparator()
        full = len(items) >= signature.MAX_SAVED
        for text, slot in (("Add from a picture…", self.add_from_picture), ("Draw a signature…", self.draw),
                           ("Type your name…", self.type_name)):
            self.addAction(text, slot).setEnabled(not full)
        if full:
            self.addAction(f"{signature.MAX_SAVED} saved is the most: delete one to add another").setEnabled(False)
        self.addAction("Manage signatures…", self.manage)

    def add_from_picture(self):
        path = QFileDialog.getOpenFileName(self.parentWidget(), "Choose a picture of your signature", "",
                                           "Pictures (*.png *.jpg *.jpeg *.bmp)")[0]
        if not path:
            return
        try:
            png = signature.clean(path)
        except signature.SignatureError as e:
            QMessageBox.warning(self.parentWidget(), "Add a signature", str(e))
            return
        dialog = NameDialog(self.parentWidget(), png)
        if dialog.exec():
            self._keep(dialog.name_box.text(), png)

    def draw(self):
        dialog = DrawDialog(self.parentWidget())
        if not dialog.exec():
            return
        try:
            png = dialog.png()
        except signature.SignatureError:
            QMessageBox.warning(self.parentWidget(), "Draw a signature", "The drawing is too small to use. Draw it larger and try again.")
            return
        self._keep(dialog.name_box.text(), png)

    def type_name(self):
        dialog = TypeDialog(self.parentWidget())
        if not dialog.exec():
            return
        try:
            png = dialog.png()
        except signature.SignatureError:
            QMessageBox.warning(self.parentWidget(), "Type a signature", "That is too short to use. Type more of your name.")
            return
        self._keep(dialog.name_box.text(), png)

    def _keep(self, name, png):
        try:
            sig = self.store.add(name, png)
        except signature.SignatureError as e:
            QMessageBox.warning(self.parentWidget(), "Signature", str(e))
            return
        self.on_pick(sig.path)  # ready to place

    def manage(self):
        ManageDialog(self.parentWidget(), self.store).exec()
        self.on_change()
