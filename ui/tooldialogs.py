"""Tool dialogs: watermark, mark text for redaction, compress, convert, OCR.

Slow work (compress, convert, OCR) runs on a COPY of the document in a worker thread (ui/worker.py), so the screen
never touches a document a thread is writing. Each dialog has a run_sync() that does the same work on this thread."""
import os
import tempfile

import pymupdf
from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QColor, QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMenu, QMessageBox, QPushButton, QRadioButton, QSpinBox, QToolButton, QVBoxLayout,
)

from pdfcore.compress import LEVELS, compress
from pdfcore.convert import Cancelled, to_excel, to_images, to_text, to_word
from pdfcore.document import PdfDoc, PdfError
from pdfcore.edits import add_page_numbers, add_watermark, mark_text_matches
from pdfcore.ocr import ocr_document
from pdfcore.pageops import extract_pages, unique_path
from pdfcore.pagerange import parse_ranges
from ui import theme
from ui.markbar import COLOR_NAMES, swatch, to_rgb
from ui.worker import run_in_thread

APP = "Pahina PDF"


def fmt_size(n: int) -> str:
    return f"{n / 1_000_000:.1f} MB" if n >= 1_000_000 else f"{max(n / 1000, 0.1):.0f} KB"


def offer_open(parent, path: str, window=None):
    """After a tool made a file: offer to open it (in this app if it is a PDF) or its folder."""
    box = QMessageBox(parent)
    box.setWindowTitle(APP)
    box.setText(f"Made {os.path.basename(path)}\n{os.path.dirname(path)}")
    open_file = box.addButton("Open file", QMessageBox.ButtonRole.AcceptRole)
    open_dir = box.addButton("Open folder", QMessageBox.ButtonRole.ActionRole)
    box.addButton("Close", QMessageBox.ButtonRole.RejectRole)
    box.exec()
    if box.clickedButton() is open_file:
        if window is not None and path.lower().endswith(".pdf"):
            window.open_file(path)
        else:
            os.startfile(path)
    elif box.clickedButton() is open_dir:
        QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(path)))


def _primary(text: str) -> QPushButton:
    b = QPushButton(text)
    b.setProperty("primary", True)
    b.setDefault(True)
    return b


def _red(label: QLabel, text: str):
    label.setText(text)
    label.setStyleSheet(f"color: {theme.RED};")


def _window(tab):
    return tab.window() if tab is not None else None


class ColorButton(QToolButton):
    """A colour drop-down with the palette (theme.MARK_COLORS)."""

    def __init__(self, hex_: str = theme.RED, parent=None):
        super().__init__(parent)
        self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.color = to_rgb(hex_)
        self.on_change = None
        menu = QMenu(self)
        for name, h in zip(COLOR_NAMES, theme.MARK_COLORS):
            a = QAction(swatch(h), name, menu)
            a.triggered.connect(lambda _=False, h=h: self.set_color(to_rgb(h)))
            menu.addAction(a)
        self.setMenu(menu)
        self.setIcon(swatch(hex_))

    def set_color(self, rgb):
        self.color = tuple(rgb)
        self.setIcon(swatch(QColor.fromRgbF(*rgb).name()))
        if self.on_change:
            self.on_change()


class _Dialog(QDialog):
    def __init__(self, tab, title, parent=None):
        super().__init__(parent or _window(tab))
        self.setMinimumWidth(460)
        self.tab = tab
        self.setWindowTitle(title)
        self.message = QLabel("")
        self.message.setWordWrap(True)
        self.form = QFormLayout()
        self.go = _primary("OK")
        self.close_button = QPushButton("Cancel")
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(self.go)
        buttons.addWidget(self.close_button)
        self.lay = QVBoxLayout(self)
        self.lay.addLayout(self.form)
        self.lay.addWidget(self.message)
        self.buttons = buttons
        self.close_button.clicked.connect(self.reject)

    def finish_layout(self):
        self.lay.addLayout(self.buttons)

    def source_stem(self) -> str:
        return os.path.splitext(self.tab.pdf.path or os.path.join(os.getcwd(), "document.pdf"))[0]


# ---- watermark -----------------------------------------------------------------------------------------

class WatermarkDialog(_Dialog):
    def __init__(self, tab):
        super().__init__(tab, "Watermark")
        self.setMinimumWidth(420)
        self.text = QLineEdit("CONFIDENTIAL")
        self.size_box = QSpinBox()
        self.size_box.setRange(10, 300)
        self.size_box.setValue(60)
        self.angle_box = QSpinBox()
        self.angle_box.setRange(-180, 180)
        self.angle_box.setValue(45)
        self.opacity_box = QSpinBox()
        self.opacity_box.setRange(5, 100)
        self.opacity_box.setValue(30)
        self.opacity_box.setSuffix(" %")
        self.color_button = ColorButton(theme.RED)
        self.pages = QLineEdit(placeholderText="blank = all pages, or like 1-3, 7")
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumSize(250, 330)
        for label, w in (("Text:", self.text), ("Size:", self.size_box), ("Colour:", self.color_button),
                         ("Angle (degrees):", self.angle_box), ("See-through (opacity):", self.opacity_box), ("Pages:", self.pages)):
            self.form.addRow(label, w)
        self.lay.insertWidget(1, self.preview)
        self.go.setText("Apply")
        self.finish_layout()
        self._timer = QTimer(self, singleShot=True, interval=200)  # the preview follows the settings, but not every key
        self._timer.timeout.connect(self.update_preview)
        for w in (self.text, self.pages):
            w.textChanged.connect(lambda _: self._timer.start())
        for w in (self.size_box, self.angle_box, self.opacity_box):
            w.valueChanged.connect(lambda _: self._timer.start())
        self.color_button.on_change = self._timer.start
        self.go.clicked.connect(self.accept_and_apply)
        self.update_preview()

    def values(self) -> dict:
        return dict(text=self.text.text(), fontsize=self.size_box.value(), color=self.color_button.color,
                    angle=self.angle_box.value(), opacity=self.opacity_box.value() / 100)

    def update_preview(self):
        """The current page with the watermark, drawn on a one-page copy."""
        one = extract_pages(self.tab.pdf.doc, [self.tab.view.current_page()])
        if self.text.text().strip():
            add_watermark(one, [0], **self.values())
        pix = one[0].get_pixmap(matrix=pymupdf.Matrix(250 / one[0].rect.width, 250 / one[0].rect.width), alpha=False)
        from ui.pageview import to_qpixmap
        self.preview.setPixmap(to_qpixmap(pix))

    def accept_and_apply(self) -> bool:
        if not self.text.text().strip():
            _red(self.message, "Type the text of the watermark.")
            return False
        try:
            pages = parse_ranges(self.pages.text(), self.tab.pdf.page_count)
        except ValueError as e:
            _red(self.message, str(e))
            return False
        self.tab.pdf.checkpoint()
        add_watermark(self.tab.pdf.doc, pages, **self.values())
        self.tab.refresh(pages)
        self.accept()
        return True


# ---- page numbers ---------------------------------------------------------------------------------------

class PageNumbersDialog(_Dialog):
    def __init__(self, tab):
        super().__init__(tab, "Page numbers")
        self.setMinimumWidth(420)
        self.position = QComboBox()
        self.position.addItems(["Bottom", "Top"])
        self.align = QComboBox()
        self.align.addItems(["Centre", "Left", "Right"])
        self.start_box = QSpinBox()
        self.start_box.setRange(0, 999999)
        self.start_box.setValue(1)
        self.size_box = QSpinBox()
        self.size_box.setRange(6, 72)
        self.size_box.setValue(11)
        self.pages = QLineEdit(placeholderText="blank = all pages, or like 2-9")
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumSize(250, 330)
        for label, w in (("Where:", self.position), ("Side:", self.align), ("First number:", self.start_box),
                         ("Size:", self.size_box), ("Pages:", self.pages)):
            self.form.addRow(label, w)
        self.lay.insertWidget(1, self.preview)
        self.go.setText("Apply")
        self.finish_layout()
        for signal in (self.position.currentIndexChanged, self.align.currentIndexChanged, self.start_box.valueChanged,
                       self.size_box.valueChanged):
            signal.connect(lambda _: self.update_preview())
        self.go.clicked.connect(self.accept_and_apply)
        self.update_preview()

    def values(self) -> dict:
        return dict(start=self.start_box.value(), top=self.position.currentText() == "Top",
                    align=("center", "left", "right")[self.align.currentIndex()], fontsize=self.size_box.value())

    def update_preview(self):
        """The current page with its number, drawn on a one-page copy."""
        one = extract_pages(self.tab.pdf.doc, [self.tab.view.current_page()])
        add_page_numbers(one, [0], **self.values())
        pix = one[0].get_pixmap(matrix=pymupdf.Matrix(250 / one[0].rect.width, 250 / one[0].rect.width), alpha=False)
        from ui.pageview import to_qpixmap
        self.preview.setPixmap(to_qpixmap(pix))

    def accept_and_apply(self) -> bool:
        try:
            pages = parse_ranges(self.pages.text(), self.tab.pdf.page_count)
        except ValueError as e:
            _red(self.message, str(e))
            return False
        self.tab.pdf.checkpoint()
        add_page_numbers(self.tab.pdf.doc, pages, **self.values())
        self.tab.refresh(pages)
        self.accept()
        return True


# ---- mark text for redaction ------------------------------------------------------------------------

class RedactTextDialog(_Dialog):
    """Mark every place a word or phrase appears. Nothing is removed until Apply redactions."""

    def __init__(self, tab):
        super().__init__(tab, "Mark text for redaction")
        self.term = QLineEdit(placeholderText="Word or phrase to hide")
        self.case = QCheckBox("Match case")
        self.form.addRow("Find:", self.term)
        self.form.addRow("", self.case)
        self.go.setText("Mark")
        self.finish_layout()
        self.go.clicked.connect(self.apply)

    def apply(self) -> int:
        if not self.term.text().strip():
            _red(self.message, "Type the word or phrase to mark.")
            return 0
        pdf = self.tab.pdf
        pdf.checkpoint()
        n = mark_text_matches(pdf.doc, self.term.text(), self.case.isChecked())
        if n == 0:
            pdf.drop_checkpoint()
            _red(self.message, "That text was not found in this file.")
            return 0
        self.tab.refresh()
        QMessageBox.information(self, APP, f"Marked {n} place{'s' if n != 1 else ''}. Nothing is removed until you choose Apply redactions.")
        self.accept()
        return n


# ---- compress -------------------------------------------------------------------------------------------

class CompressDialog(_Dialog):
    LABELS = {"basic": "Basic: remove unused data, no loss of quality", "high": "High quality: pictures at 200 dpi",
              "medium": "Medium: pictures at 150 dpi", "low": "Low: pictures at 100 dpi (smallest)"}

    def __init__(self, tab):
        super().__init__(tab, "Compress")
        self.radios = {name: QRadioButton(text) for name, text in self.LABELS.items()}
        for r in self.radios.values():
            self.lay.insertWidget(self.lay.count() - 1, r)
        self.radios["medium"].setChecked(True)
        self.result_path = None
        self.go.setText("Compress")
        self.lay.insertWidget(0, QLabel("A smaller copy opens as a new tab. Your original is not changed."))
        self.finish_layout()
        self.go.clicked.connect(self.run)

    def level(self, name=None) -> str:
        if name:
            self.radios[name].setChecked(True)
        return next(n for n, r in self.radios.items() if r.isChecked())

    def _original_size(self) -> int:
        pdf = self.tab.pdf
        if pdf.path and os.path.exists(pdf.path) and not pdf.modified:
            return os.path.getsize(pdf.path)
        return len(pdf.doc.tobytes(garbage=1, deflate=True, encryption=pymupdf.PDF_ENCRYPT_KEEP))

    def _finish(self, data: bytes | None) -> str | None:
        if data is None:
            return None
        before, after = self._original_size(), len(data)
        if after >= before:
            _red(self.message, f"This level would not make the file smaller ({fmt_size(before)} → {fmt_size(after)}), "
                               "so no file was made. Try a stronger level.")
            return None
        pdf = self.tab.pdf
        name = os.path.splitext(self.tab.title)[0] + "_compressed.pdf"
        window = _window(self.tab)
        try:
            smaller = PdfDoc._parse(data, pdf.password)
        except PdfError as e:
            _red(self.message, f"The compressed copy could not be opened, so no tab was made. {e}")
            return None
        if window is not None:  # the smaller copy is a new unsaved tab; a protected file keeps its password in what is saved from it
            window.open_new(smaller, name, pdf.folder or os.path.dirname(pdf.path or ""), pdf.password)
        self.result_path = name
        self.message.setStyleSheet(f"color: {theme.GREEN};")
        self.message.setText(f"{fmt_size(before)} → {fmt_size(after)} ({round((1 - after / before) * 100)}% smaller). "
                             f"Opened as a new tab, {name}. Save it to keep it.")
        return name

    def run_sync(self) -> str | None:
        pdf = self.tab.pdf
        return self._finish(compress(pdf.copy_doc(), self.level(), pdf.password))

    def run(self):
        pdf = self.tab.pdf
        data = run_in_thread(self, "Compressing…", compress, pdf.copy_doc(), self.level(), pdf.password)
        if self._finish(data):
            self.accept()


# ---- convert --------------------------------------------------------------------------------------------

KINDS = {"word": ("PDF to Word", ".docx"), "excel": ("PDF to Excel", ".xlsx"), "text": ("PDF to text", ".txt"),
         "images": ("PDF to pictures", "")}


def _convert(work, kind, target, pages, fmt, dpi, stem, progress=None, cancel=None):
    """The conversion itself. `work` is a copy of the document that only this thread uses. None when cancelled. One-file results are
    made beside the target and moved onto it when whole, so Cancel or a failure leaves no half file and keeps what was there."""
    try:
        if kind == "images":
            return to_images(work, pages, target, fmt, dpi, stem=stem, cancel=cancel)
        folder = os.path.dirname(os.path.abspath(target))
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            made = os.path.join(tmp, "made" + KINDS[kind][1])
            if kind == "word":
                src = os.path.join(tmp, "source.pdf")  # pdf2docx reads a file; an unprotected one, so it can be read
                with open(src, "wb") as f:
                    f.write(work.tobytes(encryption=pymupdf.PDF_ENCRYPT_NONE))
                to_word(src, made, progress=progress, cancel=cancel)
            elif kind == "excel":
                to_excel(work, made, cancel=cancel)
            else:
                to_text(work, made, cancel=cancel)
            if cancel and cancel():
                return None
            os.replace(made, target)
        return target
    except Cancelled:
        return None


class ConvertDialog(_Dialog):
    def __init__(self, tab, kind: str):
        super().__init__(tab, KINDS[kind][0])
        self.kind = kind
        stem = os.path.basename(self.source_stem())
        self.out_edit = QLineEdit()
        self.fmt = QComboBox()
        self.dpi = QSpinBox()
        self.pages = QLineEdit(placeholderText="blank = all pages, or like 1-3, 7")
        browse = QPushButton("Browse…")
        row = QHBoxLayout()
        row.addWidget(self.out_edit)
        row.addWidget(browse)
        if kind == "images":
            self.out_edit.setText(os.path.dirname(self.source_stem()))
            self.form.addRow("Save pictures in folder:", row)
            self.fmt.addItems(["png", "jpg"])
            self.dpi.setRange(72, 600)
            self.dpi.setValue(150)
            self.dpi.setSuffix(" dpi")
            self.form.addRow("Picture type:", self.fmt)
            self.form.addRow("Sharpness:", self.dpi)
            self.form.addRow("Pages:", self.pages)
        else:
            self.out_edit.setText(unique_path(self.source_stem() + KINDS[kind][1]))
            self.form.addRow("Save as:", row)
        self.stem = stem
        self.result = None
        self.go.setText("Convert")
        self.finish_layout()
        browse.clicked.connect(self._browse)
        self.go.clicked.connect(self.run)

    def _browse(self):
        if self.kind == "images":
            d = QFileDialog.getExistingDirectory(self, "Save the pictures in", self.out_edit.text())
        else:
            ext = KINDS[self.kind][1]
            d, _ = QFileDialog.getSaveFileName(self, "Save as", self.out_edit.text(), f"*{ext}")
            d = d if not d or d.lower().endswith(ext) else d + ext
        if d:
            self.out_edit.setText(d)

    def _args(self):
        target = self.out_edit.text().strip()
        if not target:
            raise ValueError("Choose where to save the result.")
        pages = parse_ranges(self.pages.text(), self.tab.pdf.page_count) if self.kind == "images" else None
        return target, pages

    def run_sync(self):
        """Convert on this thread. Returns the file made (a list of files for pictures)."""
        target, pages = self._args()
        return _convert(self.tab.pdf.copy_doc(), self.kind, target, pages, self.fmt.currentText(), self.dpi.value(), self.stem)

    def run(self):
        try:
            target, pages = self._args()
        except ValueError as e:
            _red(self.message, str(e))
            return
        if self.kind != "images" and os.path.exists(target) and QMessageBox.question(
                self, APP, f"{os.path.basename(target)} already exists. Replace it?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        result = run_in_thread(self, "Converting…", _convert, self.tab.pdf.copy_doc(), self.kind, target, pages,
                               self.fmt.currentText(), self.dpi.value(), self.stem)
        if result is None:
            return
        self.result = result
        offer_open(self, result[0] if isinstance(result, list) else result, _window(self.tab))
        self.accept()


# ---- OCR ------------------------------------------------------------------------------------------------

class OcrDialog(_Dialog):
    def __init__(self, tab):
        super().__init__(tab, "OCR: make scanned pages searchable")
        self.pages = QLineEdit(placeholderText="blank = all pages, or like 1-3, 7")
        self.skip = QCheckBox("Skip pages that already have text")
        self.skip.setChecked(True)
        self.form.addRow("Pages:", self.pages)
        self.form.addRow("", self.skip)
        self.lay.insertWidget(0, QLabel("Adds an invisible text layer in English. The page pictures are not changed."))
        self.go.setText("Start")
        self.finish_layout()
        self.go.clicked.connect(self.run)

    def _pages(self):
        return parse_ranges(self.pages.text(), self.tab.pdf.page_count)

    def _adopt(self, work, done: int) -> int:
        """Keep the result if any page was read: one undo step. A cancelled or empty run leaves the document alone."""
        if done > 0:
            self.tab.pdf.replace_doc(work)
            self.tab.refresh()
        return done

    def run_sync(self, cancel_after: int | None = None) -> int:
        """OCR on this thread. `cancel_after=N` stops once N pages are done (for tests). Returns pages read."""
        work, seen = self.tab.pdf.copy_doc(), []
        cancel = None if cancel_after is None else (lambda: len(seen) >= cancel_after)
        done = ocr_document(work, self._pages(), skip_text_pages=self.skip.isChecked(),
                            progress=lambda d, t: seen.append(d), cancel=cancel)
        return self._adopt(work, done)

    def run(self):
        try:
            pages = self._pages()
        except ValueError as e:
            _red(self.message, str(e))
            return
        work = self.tab.pdf.copy_doc()
        done = run_in_thread(self, "Reading the pages…", ocr_document, work, pages, skip_text_pages=self.skip.isChecked())
        if done is None:
            return
        if self._adopt(work, done):
            QMessageBox.information(self, APP, f"{done} page{'s' if done != 1 else ''} can now be searched and copied.")
            self.accept()
        else:
            _red(self.message, "No page was read: every chosen page already has text, or you pressed Cancel.")


# ---- pictures to PDF -----------------------------------------------------------------------------------
