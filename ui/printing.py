"""Printing in one window, like Foxit's: printer, copies, pages, paper, orientation, two-sided, scale, pages per sheet,
booklet, and a preview that follows every choice. Progress shows inside the same window.

The sheets are made by pdfcore.imposition.impose at the chosen paper size; print_sheets paints each one on the printer.
Windows' own print window is not used; the only other window is the one a printer driver opens itself (for example
"Save Print Output As" for Microsoft Print to PDF)."""
import math

import pymupdf
from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QImage, QPageLayout, QPageSize, QPainter, QTransform
from PySide6.QtPrintSupport import QPrinter, QPrinterInfo
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
    QLineEdit, QProgressBar, QPushButton, QRadioButton, QSpinBox, QVBoxLayout,
)

from pdfcore.imposition import booklet_order, impose
from pdfcore.pagerange import parse_ranges
from ui import driver, theme
from ui.pageview import to_qpixmap

APP = "Pahina PDF"
PER_SHEET = ["1", "2", "4", "6", "9", "16"]
PREVIEW_WIDTH = 300
# shown when a printer reports no paper sizes of its own
FALLBACK_PAPER = [QPageSize.PageSizeId.A4, QPageSize.PageSizeId.Letter, QPageSize.PageSizeId.Legal, QPageSize.PageSizeId.A3]
DUPLEX = [("Off", QPrinter.DuplexMode.DuplexNone), ("Flip on long edge", QPrinter.DuplexMode.DuplexLongSide),
          ("Flip on short edge", QPrinter.DuplexMode.DuplexShortSide)]
ALIGN_V = [("Top", "top"), ("Middle", "middle"), ("Bottom", "bottom")]
ALIGN_H = [("Left", "left"), ("Center", "center"), ("Right", "right")]
STATES = {QPrinter.PrinterState.Idle: "Ready", QPrinter.PrinterState.Active: "Busy", QPrinter.PrinterState.Aborted: "Not working",
          QPrinter.PrinterState.Error: "Not working"}


def print_sheets(printer: QPrinter, sheets: pymupdf.Document, dpi_cap=300, progress=None, follow_sheets=False) -> int:
    """Paint each side of `sheets` on the printer, one printed page each. Returns the number of sides printed.
    Pictures are drawn at the printer's resolution, but never above `dpi_cap` (a 1200 dpi page would be gigabytes).
    `progress(done, total)` is called before each side; if it returns True the job is cancelled."""
    dpi = min(printer.resolution(), dpi_cap)
    printer.setFullPage(True)  # the sheet is as big as the paper: start at its corner, not inside the printer's margins (that shifts and cuts it)
    painter = QPainter()
    turn_to = lambda page: (QPageLayout.Orientation.Landscape if page.rect.width > page.rect.height else QPageLayout.Orientation.Portrait)
    if follow_sheets and sheets.page_count:  # Auto orientation: the paper turns with each sheet; otherwise it stays as chosen
        printer.setPageOrientation(turn_to(sheets[0]))
    if not painter.begin(printer):
        raise ValueError("The printer could not be started. Check that it is on and not busy, then try again.")
    printed = 0
    try:
        for i, page in enumerate(sheets):
            if progress and progress(i, sheets.page_count):
                printer.abort()
                break
            if i:
                want = turn_to(page)  # each sheet prints in its own orientation, so a landscape page is not squeezed onto portrait paper
                if follow_sheets and want != printer.pageLayout().orientation():
                    printer.setPageOrientation(want)
                if not printer.newPage():
                    raise ValueError(f"The printer stopped after page {printed} of {sheets.page_count}. Check its paper and that it is on, "
                                     "then print the remaining pages.")
            pix = page.get_pixmap(dpi=dpi, alpha=False)
            image = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888).copy()
            target = printer.pageLayout().fullRectPixels(printer.resolution())
            if (image.width() > image.height()) != (target.width() > target.height()):
                image = image.transformed(QTransform().rotate(90))  # a landscape sheet (booklet) on portrait paper: turn it
            painter.drawImage(target, image)
            printed += 1
    finally:
        painter.end()
    return printed


def _printer_memory() -> QSettings:
    return QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, "PahinaPDF", "PahinaPDF")


def _is_fax(name: str) -> bool:
    return "fax" in name.lower()


def remember_printer(name: str):
    """Offered first next time, also after a restart. A fax is not kept: it is never picked without being asked for."""
    if name and not _is_fax(name):
        PrintDialog._last_printer = name
        _printer_memory().setValue("last_printer", name)


def printer_order() -> list[str]:
    """The printer used last, then the default one, then the others; faxes after every real printer."""
    last = PrintDialog._last_printer or _printer_memory().value("last_printer")
    default = QPrinterInfo.defaultPrinterName()
    return sorted((i.printerName() for i in QPrinterInfo.availablePrinters()),
                  key=lambda n: (_is_fax(n), n != last, n != default, n.lower()))


class PrintDialog(QDialog):
    _kept = {}  # printer name -> (the settings chosen in its own window, our orientation choice then); lives until the program closes, so every PDF prints the same
    _last_printer = None

    def __init__(self, tab):
        super().__init__(tab.window())
        self.tab = tab
        self.setWindowTitle("Print")
        self.printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        self._printing = self._cancelled = False
        self._cache = None  # the booklet sheets, kept while the settings stay the same
        self.sheet_no = 0
        self.devmode = None  # what the printer's own settings window returned (see Printer settings…); None until it was used

        # printer ----------------------------------------------------------------------------------
        self.printer_box = QComboBox()
        self.printer_status = QLabel("")
        self.copies = QSpinBox()
        self.copies.setRange(1, 999)
        self.collate = QCheckBox("Collate")
        self.collate.setChecked(True)
        printer_group = QGroupBox("Printer")
        g = QGridLayout(printer_group)
        g.addWidget(QLabel("Name:"), 0, 0)
        g.addWidget(self.printer_box, 0, 1, 1, 2)
        self.printer_settings = QPushButton("Printer settings…")
        self.printer_settings.setToolTip("The printer's own window: tray, quality, colour, paper type and the rest of what this printer offers.")
        g.addWidget(self.printer_settings, 0, 3)
        g.addWidget(QLabel("Status:"), 1, 0)
        g.addWidget(self.printer_status, 1, 1, 1, 3)
        g.addWidget(QLabel("Copies:"), 2, 0)
        g.addWidget(self.copies, 2, 1)
        g.addWidget(self.collate, 2, 2, 1, 2)

        # pages ------------------------------------------------------------------------------------
        self.pages_all = QRadioButton("All")
        self.pages_current = QRadioButton("Current page")
        self.pages_range = QRadioButton("Pages")
        self.pages_edit = QLineEdit(placeholderText="like 1-3, 7")
        self.pages_error = QLabel("")
        self.pages_error.setStyleSheet(f"color: {theme.RED};")
        self.pages_all.setChecked(True)
        pages_group = QGroupBox("Pages to print")
        g = QGridLayout(pages_group)
        g.addWidget(self.pages_all, 0, 0)
        g.addWidget(self.pages_current, 0, 1)
        g.addWidget(self.pages_range, 1, 0)
        g.addWidget(self.pages_edit, 1, 1)
        g.addWidget(self.pages_error, 2, 0, 1, 2)

        # paper ------------------------------------------------------------------------------------
        self.paper_box = QComboBox()
        self.orientation_box = QComboBox()
        self.orientation_box.addItems(["Auto", "Portrait", "Landscape"])
        self.duplex_box = QComboBox()
        for text, mode in DUPLEX:
            self.duplex_box.addItem(text, mode)
        paper_group = QGroupBox("Paper")
        g = QGridLayout(paper_group)
        for row, (text, w) in enumerate((("Size:", self.paper_box), ("Orientation:", self.orientation_box), ("Two-sided:", self.duplex_box))):
            g.addWidget(QLabel(text), row, 0)
            g.addWidget(w, row, 1)

        # layout -----------------------------------------------------------------------------------
        self.fit = QRadioButton("Fit to paper")
        self.actual = QRadioButton("Actual size")
        self.custom = QRadioButton("Custom")
        self.percent = QDoubleSpinBox()
        self.percent.setRange(10, 400)
        self.percent.setValue(100)
        self.percent.setSuffix(" %")
        self.fit.setChecked(True)
        self.per_sheet = QComboBox()
        self.per_sheet.addItems(PER_SHEET)
        self.valign_box, self.halign_box = QComboBox(), QComboBox()
        for text, value in ALIGN_V:
            self.valign_box.addItem(text, value)
        for text, value in ALIGN_H:
            self.halign_box.addItem(text, value)
        self.halign_box.setCurrentIndex(1)  # Top and Center
        self.booklet = QCheckBox("Booklet (2 pages on each side, to fold)")
        layout_group = QGroupBox("Scale and layout")
        g = QGridLayout(layout_group)
        g.addWidget(self.fit, 0, 0)
        g.addWidget(self.actual, 0, 1)
        g.addWidget(self.custom, 1, 0)
        g.addWidget(self.percent, 1, 1)
        g.addWidget(QLabel("Vertical:"), 2, 0)
        g.addWidget(self.valign_box, 2, 1)
        g.addWidget(QLabel("Horizontal:"), 3, 0)
        g.addWidget(self.halign_box, 3, 1)
        g.addWidget(QLabel("Pages per sheet:"), 4, 0)
        g.addWidget(self.per_sheet, 4, 1)
        g.addWidget(self.booklet, 5, 0, 1, 2)

        # preview ----------------------------------------------------------------------------------
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumSize(PREVIEW_WIDTH + 20, 430)
        self.preview.setStyleSheet(f"background: {theme.SLATE};")  # a white sheet shows against it
        self.sheet_label = QLabel("")
        self.prev_button, self.next_button = QPushButton(), QPushButton()
        self.prev_button.setIcon(theme.line_icon("left"))
        self.next_button.setIcon(theme.line_icon("right"))
        nav = QHBoxLayout()
        nav.addStretch()
        for w in (self.prev_button, self.sheet_label, self.next_button):
            nav.addWidget(w)
        nav.addStretch()

        # buttons and progress ---------------------------------------------------------------------
        self.print_button = QPushButton("Print")
        self.print_button.setProperty("primary", True)
        self.print_button.setDefault(True)
        self.cancel_button = QPushButton("Cancel")
        self.progress = QProgressBar()
        self.progress.hide()
        self.message = QLabel("")
        self.message.setWordWrap(True)
        buttons = QHBoxLayout()
        buttons.addWidget(self.progress, 1)
        buttons.addStretch()
        buttons.addWidget(self.print_button)
        buttons.addWidget(self.cancel_button)

        left, right = QVBoxLayout(), QVBoxLayout()
        for group in (printer_group, pages_group, paper_group, layout_group):
            left.addWidget(group)
        left.addStretch()
        right.addWidget(self.preview)
        right.addLayout(nav)
        body = QHBoxLayout()
        body.addLayout(left)
        body.addLayout(right)
        lay = QVBoxLayout(self)
        lay.addLayout(body)
        lay.addWidget(self.message)
        lay.addLayout(buttons)

        self._fill_printers()
        for w in (self.fit, self.actual, self.custom, self.pages_all, self.pages_current, self.pages_range):
            w.toggled.connect(self._settings_changed)
        for w in (self.per_sheet, self.paper_box, self.orientation_box, self.valign_box, self.halign_box):
            w.currentIndexChanged.connect(self._settings_changed)
        self.printer_settings.clicked.connect(self.open_printer_settings)
        self.percent.valueChanged.connect(self._settings_changed)
        self.pages_edit.textChanged.connect(lambda _: self.pages_range.setChecked(True))
        self.pages_edit.textChanged.connect(self._settings_changed)
        self.booklet.toggled.connect(self._booklet_toggled)
        self.printer_box.currentTextChanged.connect(self._printer_chosen)
        self.prev_button.clicked.connect(lambda: self.show_sheet(self.sheet_no - 1))
        self.next_button.clicked.connect(lambda: self.show_sheet(self.sheet_no + 1))
        self.print_button.clicked.connect(self.print_now)
        self.cancel_button.clicked.connect(self._cancel)
        self._settings_changed()

    # ---- printers, paper -----------------------------------------------------------------------------

    def _fill_printers(self):
        names = printer_order()
        self.printer_box.blockSignals(True)
        self.printer_box.clear()
        self.printer_box.addItems(names)
        self.printer_box.blockSignals(False)
        if names:
            self._printer_chosen(names[0])
        else:
            self.printer_status.setText("No printer is installed.")
            self.message.setText("No printer is installed. Add one in Windows: Settings, then Bluetooth & devices, then Printers & scanners.")
            self.print_button.setEnabled(False)
            self.printer_settings.setEnabled(False)
            self._fill_paper(None)

    def _printer_chosen(self, name: str):
        info = QPrinterInfo.printerInfo(name)
        if info.isNull():
            return
        self.printer = QPrinter(info, QPrinter.PrinterMode.HighResolution)
        self.devmode, orientation = PrintDialog._kept.get(name, (None, ""))  # this printer's own-window settings from earlier in this session
        self.printer_settings.setEnabled(True)
        self.printer_status.setText("Offline (set in Windows)" if driver.is_offline(name) else
                                    STATES.get(info.state(), "Ready") + (" (network)" if info.isRemote() else ""))
        self._fill_paper(info)
        modes = info.supportedDuplexModes()
        for i, (_, mode) in enumerate(DUPLEX):
            self.duplex_box.model().item(i).setEnabled(i == 0 or mode in modes)
        can = len(modes) > 1
        self.duplex_box.setEnabled(can)
        self.duplex_box.setToolTip("" if can else "This printer cannot print on both sides.")
        if not can:
            self.duplex_box.setCurrentIndex(0)
        if self.devmode is not None:
            self._read_devmode(self.devmode, orientation)
        self._settings_changed()

    def _fill_paper(self, info):
        sizes = list(info.supportedPageSizes()) if info is not None else []
        if not sizes:
            sizes = [QPageSize(i) for i in FALLBACK_PAPER]
        default = info.defaultPageSize() if info is not None else QPageSize(QPageSize.PageSizeId.A4)
        self.paper_box.blockSignals(True)
        self.paper_box.clear()
        for s in sizes:
            self.paper_box.addItem(s.name(), s)
        self.paper_box.blockSignals(False)
        same = [i for i, s in enumerate(sizes) if s.id() == default.id()]
        self.paper_box.setCurrentIndex(same[0] if same else 0)

    def _booklet_toggled(self, on: bool):
        """A booklet is 2 pages a side and printed on both sides, flipping on the short edge."""
        self.per_sheet.setEnabled(not on)
        if on:
            self.per_sheet.blockSignals(True)
            self.per_sheet.setCurrentText("2")
            self.per_sheet.blockSignals(False)
            if self.duplex_box.isEnabled():
                self.duplex_box.setCurrentIndex(2)
        self._settings_changed()

    # ---- what the sheets are -------------------------------------------------------------------------

    def settings(self) -> dict:
        return dict(per_sheet=int(self.per_sheet.currentText()), booklet=self.booklet.isChecked(),
                    scale="actual" if self.actual.isChecked() else "custom" if self.custom.isChecked() else "fit",
                    percent=self.percent.value(), valign=self.valign_box.currentData(), halign=self.halign_box.currentData())

    def chosen_pages(self) -> list[int] | None:
        """The pages to print, or None when the Pages box holds something that is not a page range (the reason is shown under it)."""
        n = self.tab.pdf.page_count
        self.pages_error.setText("")
        if self.pages_current.isChecked():
            return [min(self.tab.view.current_page(), n - 1)]
        if self.pages_range.isChecked():
            try:
                pages = parse_ranges(self.pages_edit.text(), n)
            except ValueError as e:
                self.pages_error.setText(str(e))
                return None
            if not self.pages_edit.text().strip():
                self.pages_error.setText("Type the pages to print, like 1-3, 7.")
                return None
            return pages
        return list(range(n))

    def orientation(self) -> QPageLayout.Orientation:
        choice = self.orientation_box.currentText()
        if choice != "Auto":
            return QPageLayout.Orientation.Landscape if choice == "Landscape" else QPageLayout.Orientation.Portrait
        pages = self.chosen_pages_or_all()
        first = self.tab.pdf.doc[pages[0]].rect if pages else None
        landscape = self.booklet.isChecked() or (first is not None and first.width > first.height)
        return QPageLayout.Orientation.Landscape if landscape else QPageLayout.Orientation.Portrait

    def chosen_pages_or_all(self) -> list[int]:
        return self.chosen_pages() or list(range(self.tab.pdf.page_count))

    def paper(self) -> QPageSize:
        return self.paper_box.currentData() or QPageSize(QPageSize.PageSizeId.A4)

    def sheet_size(self) -> tuple[float, float]:
        """Paper size in points as it will be fed (orientation included)."""
        size = self.paper().size(QPageSize.Unit.Point)
        w, h = min(size.width(), size.height()), max(size.width(), size.height())
        return (h, w) if self.orientation() == QPageLayout.Orientation.Landscape else (w, h)

    def sheet_count(self, pages: list[int]) -> int:
        s = self.settings()
        return len(booklet_order(len(pages))) if s["booklet"] else math.ceil(len(pages) / s["per_sheet"])

    def make_sheets(self, pages: list[int]) -> pymupdf.Document:
        follow = self.orientation_box.currentText() == "Auto"
        doc = self.tab.pdf.doc
        if doc.metadata.get("encryption"):
            # impose copies the document with tobytes(), which spoils a protected one: its next save came out blank
            # shortcut: a whole copy for every sheet shown, keep one while the window is open if that is slow
            doc = self.tab.pdf.copy_doc()
        return impose(doc, pages, self.sheet_size(), follow_page=follow, **self.settings())

    def apply_to_printer(self, printer: QPrinter) -> QPrinter:
        """Give the printer what the window says: paper, orientation, two-sided, copies when it can make them itself."""
        printer.setPageSize(self.paper())
        printer.setPageOrientation(self.orientation())
        printer.setDuplex(self.duplex_box.currentData() if self.duplex_box.isEnabled() else QPrinter.DuplexMode.DuplexNone)
        printer.setDocName(self.tab.title)
        if printer.supportsMultipleCopies():
            printer.setCopyCount(self.copies.value())
            printer.setCollateCopies(self.collate.isChecked())
        return printer

    # ---- the printer's own settings window ---------------------------------------------------------------

    def _fill_devmode(self, dm):
        """What this window shows (paper, orientation, two-sided, copies), put into the printer's settings block."""
        mode = self.duplex_box.currentData() if self.duplex_box.isEnabled() else QPrinter.DuplexMode.DuplexNone
        key = {QPrinter.DuplexMode.DuplexLongSide: "long", QPrinter.DuplexMode.DuplexShortSide: "short"}.get(mode, "off")
        return driver.fill(dm, paper_id=self.paper().windowsId() or None, landscape=self.orientation() == QPageLayout.Orientation.Landscape,
                           duplex=key, copies=self.copies.value())

    def _read_devmode(self, dm, orientation: str):
        """What was chosen in the printer's own window, shown in this one: paper, two-sided, copies, and `orientation` (our box's words)."""
        for i in range(self.paper_box.count()):
            if self.paper_box.itemData(i).windowsId() == dm.PaperSize:
                self.paper_box.setCurrentIndex(i)
                break
        self.orientation_box.setCurrentText(orientation)
        slot = {1: 0, 2: 1, 3: 2}.get(dm.Duplex)
        if slot is not None and self.duplex_box.isEnabled() and self.duplex_box.model().item(slot).isEnabled():
            self.duplex_box.setCurrentIndex(slot)
        self.copies.setValue(max(dm.Copies, 1))

    def open_printer_settings(self) -> bool:
        """Open the chosen printer's own settings window. Its paper, orientation, two-sided and copies show here afterwards; the rest
        (tray, quality, colour, paper type, ...) is kept for this print. Returns False if it was cancelled or could not open."""
        name = self.printer.printerName() or self.printer_box.currentText()
        try:
            dm = self.devmode or driver.current_devmode(name)
            if dm is None:
                raise OSError("this printer gave no settings")
            self._fill_devmode(dm)
            sent = dm.Orientation
            if not driver.edit(int(self.winId()), name, dm):
                return False
        except Exception as e:  # pywin32 and the driver raise several kinds of error
            self.message.setStyleSheet(f"color: {theme.RED};")
            self.message.setText(f"The printer's own settings window could not be opened ({e}). This print uses its usual settings.")
            return False
        # the printer knows only portrait and landscape: Auto stays Auto unless the orientation was changed in its window
        orientation = self.orientation_box.currentText() if dm.Orientation == sent else "Landscape" if dm.Orientation == 2 else "Portrait"
        self.devmode = dm
        PrintDialog._kept[name] = (dm, orientation)
        remember_printer(name)
        self.message.setText("")
        self._read_devmode(dm, orientation)
        return True

    # ---- the preview ----------------------------------------------------------------------------------

    def _settings_changed(self, *_):
        self.percent.setEnabled(self.custom.isChecked())
        for box in (self.valign_box, self.halign_box):  # fit to paper stays centred
            box.setEnabled(not self.fit.isChecked())
        self._cache = None
        self.show_sheet(0)

    def show_sheet(self, n: int):
        pages = self.chosen_pages()
        if not pages:
            self.preview.clear()
            self.sheet_label.setText("")
            self.prev_button.setEnabled(False)
            self.next_button.setEnabled(False)
            return
        total = self.sheet_count(pages)
        self.sheet_no = min(max(n, 0), total - 1)
        s = self.settings()
        if s["booklet"]:
            self._cache = self._cache or self.make_sheets(pages)
            sheet = self._cache[self.sheet_no]
        else:
            per = s["per_sheet"]
            sheet = self.make_sheets(pages[self.sheet_no * per:(self.sheet_no + 1) * per])[0]
        k = PREVIEW_WIDTH / sheet.rect.width
        pic = to_qpixmap(sheet.get_pixmap(matrix=pymupdf.Matrix(k, k), alpha=False))
        self.preview.setPixmap(pic)
        self.sheet_label.setText(f"Sheet {self.sheet_no + 1} of {total}")
        self.prev_button.setEnabled(self.sheet_no > 0)
        self.next_button.setEnabled(self.sheet_no < total - 1)

    # ---- printing -------------------------------------------------------------------------------------

    def _job_devmode(self):
        """The printer's own settings for this job, with this window's paper, orientation, two-sided and copies on top; None if unused."""
        return self._fill_devmode(self.devmode) if self.devmode is not None else None

    def print_now(self):
        self.print_chosen()

    def _cancel(self):
        if self._printing:
            self._cancelled = True
        else:
            self.reject()

    def _step(self, done: int, total: int) -> bool:
        self.progress.setMaximum(total)
        self.progress.setValue(done)
        QApplication.processEvents()
        return self._cancelled

    def print_chosen(self) -> int:
        """Print with the choices in the window. Returns the sides printed; the window closes when the job is done."""
        pages = self.chosen_pages()
        if not pages:
            return 0
        self.apply_to_printer(self.printer)
        copies = 1 if self.printer.supportsMultipleCopies() else self.copies.value()
        sheets = self.make_sheets(pages)
        if copies > 1:  # a printer that cannot make copies gets them in one job, collated or not
            every = pymupdf.open()
            if self.collate.isChecked():
                for _ in range(copies):
                    every.insert_pdf(sheets)
            else:
                for i in range(sheets.page_count):
                    for _ in range(copies):
                        every.insert_pdf(sheets, from_page=i, to_page=i)
            sheets = every
        self._printing, self._cancelled = True, False
        self.print_button.setEnabled(False)
        self.message.setStyleSheet("")
        self.progress.setValue(0)
        self.progress.show()
        self.message.setText("Printing…")
        try:
            with driver.chosen_settings(self.printer.printerName(), self._job_devmode()):
                if self.devmode is not None and not self.printer.outputFileName():
                    self.printer = self.apply_to_printer(QPrinter(QPrinterInfo.printerInfo(self.printer.printerName()), QPrinter.PrinterMode.HighResolution))
                printed = print_sheets(self.printer, sheets, progress=self._step, follow_sheets=self.orientation_box.currentText() == "Auto")
        except (ValueError, OSError) as e:
            self.message.setText(str(e))
            self.message.setStyleSheet(f"color: {theme.RED};")
            return 0
        finally:
            self._printing = False
            self.progress.hide()
            self.print_button.setEnabled(True)
        if not self.printer.outputFileName():
            remember_printer(self.printer.printerName())
        self.accept()
        return printed
