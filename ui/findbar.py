"""FindBar (Ctrl+F) and FolderSearchDialog (find a word in every PDF in a folder)."""
import os

from PySide6.QtCore import QEvent, QThread, QTimer, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from pdfcore.pagerange import format_ranges
from pdfcore.search import find_in_doc, scanned_pages, search_folder
from ui import theme


class FindBar(QWidget):
    def __init__(self, window):
        super().__init__(window)
        self.setObjectName("findbar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)  # so the stylesheet can draw its gold line
        self.window_ = window
        self._hits: list[tuple[int, int]] = []  # (page, index within that page's hits), in reading order
        self._rects: dict[int, list] = {}
        self._now = -1
        self._tab = None
        self.edit = QLineEdit(placeholderText="Find in this PDF")
        self.case = QCheckBox("Match case")
        self.label = QLabel("")
        self.label.setMinimumWidth(80)
        self.ocr_button = QPushButton("Make searchable")
        self.ocr_button.setToolTip("Read the scanned pages with OCR so their words can be found")
        self.ocr_button.hide()
        self._scans: list[int] = []
        prev, nxt, close = QPushButton(), QPushButton(), QPushButton()
        for b, tip, kind in ((prev, "Previous match (Shift+Enter)", "left"), (nxt, "Next match (Enter)", "right"), (close, "Close (Esc)", "x")):
            b.setToolTip(tip)
            b.setIcon(theme.line_icon(kind))
            b.setFixedWidth(32)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 3, 6, 3)
        for w in (self.edit, prev, nxt, self.label, self.ocr_button, self.case):
            lay.addWidget(w)
        lay.addWidget(close)
        self._timer = QTimer(self, singleShot=True, interval=250)  # search while typing, but not on every key
        self._timer.timeout.connect(lambda: self.search(self.edit.text()))
        self.edit.textChanged.connect(lambda _: self._timer.start())
        self.edit.returnPressed.connect(self._enter)
        self.edit.installEventFilter(self)  # Shift+Enter is not told apart by returnPressed
        self.case.toggled.connect(lambda _: self.search(self.edit.text()))
        prev.clicked.connect(self.prev)
        nxt.clicked.connect(self.next)
        close.clicked.connect(self.close_bar)
        self.ocr_button.clicked.connect(self.make_searchable)
        self.hide()

    # ---- showing and hiding ---------------------------------------------------------------------

    def open_bar(self):
        if not self.isVisible():
            QApplication.instance().installEventFilter(self)  # Esc closes the bar wherever the cursor is, while it is open
        self.show()
        self.edit.setFocus()
        self.edit.selectAll()

    def close_bar(self):
        QApplication.instance().removeEventFilter(self)
        self._timer.stop()
        self.clear()
        self.hide()
        tab = self.window_.current_tab()
        if tab:
            tab.view.setFocus()

    def _esc_closes(self, obj) -> bool:
        """Esc anywhere in the window closes the open bar, unless a text is being typed on the page or a dialog is up."""
        tab = self.window_.current_tab()
        return (self.isVisible() and tab is not None and tab.view.editor is None and QApplication.activeModalWidget() is None
                and isinstance(obj, QWidget) and obj.window() is self.window_)

    def eventFilter(self, obj, e):
        if e.type() == QEvent.Type.KeyPress and e.key() == Qt.Key.Key_Escape and obj is not self.edit and self._esc_closes(obj):
            self.close_bar()
            return True
        if obj is self.edit and e.type() == QEvent.Type.KeyPress:
            if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self.prev()
                return True
            if e.key() == Qt.Key.Key_Escape:
                self.close_bar()
                return True
        return super().eventFilter(obj, e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.close_bar()
        else:
            super().keyPressEvent(e)

    def _enter(self):
        if self._timer.isActive():  # typed and pressed Enter at once: search first
            self._timer.stop()
            self.search(self.edit.text())
        else:
            self.next()

    # ---- searching ------------------------------------------------------------------------------

    def clear(self):
        """Forget the matches (a different tab, or the document changed) and remove the highlights."""
        if self._tab is not None:
            self._tab.view.set_highlights({})
        self._hits, self._rects, self._now, self._tab, self._scans = [], {}, -1, None, []
        self.label.setText("")
        self.ocr_button.hide()

    def search(self, term: str):
        if self.edit.text() != term:  # called from code: show what is being searched
            self.edit.blockSignals(True)
            self.edit.setText(term)
            self.edit.blockSignals(False)
        self.clear()
        tab = self.window_.current_tab()
        if tab is None or not term.strip():
            return
        self._tab = tab
        found = find_in_doc(tab.pdf.doc, term, self.case.isChecked())
        self._rects = {page: rects for page, rects in found}
        self._hits = [(page, k) for page, rects in found for k in range(len(rects))]
        self._scans = scanned_pages(tab.pdf.doc)  # a scan is a picture: nothing in it can match until OCR has read it
        self.ocr_button.setVisible(bool(self._scans))
        if not self._hits:
            n = len(self._scans)
            self.label.setText(f"No matches. {n} page{' is a scan' if n == 1 else 's are scans'} with no text. Make {'it' if n == 1 else 'them'} searchable first."
                               if n else "No results")
            return
        self._now = 0
        self._show_current()

    def make_searchable(self):
        """Open the OCR window for the scanned pages; when it closes, search again (the words may be there now)."""
        from ui.tooldialogs import OcrDialog
        tab = self._tab
        if tab is None or not self._scans:
            return
        term = self.edit.text()
        dialog = OcrDialog(tab)
        dialog.pages.setText(format_ranges(self._scans))
        dialog.exec()
        self.search(term)

    def _show_current(self):
        page, k = self._hits[self._now]
        left_out = f" ({len(self._scans)} scanned page{'s were' if len(self._scans) != 1 else ' was'} not searched)" if self._scans else ""
        self.label.setText(f"{self._now + 1} of {len(self._hits)}{left_out}")
        self._tab.view.set_highlights(self._rects, current=(page, k))
        self._tab.view.goto(page)
        self._tab.view.ensureVisible(self._tab.view.page_to_scene(page, self._rects[page][k]), 40, 80)

    def next(self):
        if self._hits:
            self._now = (self._now + 1) % len(self._hits)
            self._show_current()

    def prev(self):
        if self._hits:
            self._now = (self._now - 1) % len(self._hits)
            self._show_current()


class _SearchThread(QThread):
    hit = Signal(object)

    def __init__(self, folder, term, recursive, match_case):
        super().__init__()
        self.args = (folder, term, recursive, match_case)

    def run(self):
        folder, term, recursive, match_case = self.args
        for h in search_folder(folder, term, recursive, match_case, cancel=self.isInterruptionRequested):
            self.hit.emit(h)


class FolderSearchDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.window_ = window
        self.setWindowTitle("Find in a folder")
        self.resize(760, 460)
        # Shadows QDialog.finished (a signal nobody here connects to): True once a search has ended.
        self.finished = False
        self._thread = None
        self.folder = QLineEdit(placeholderText="Folder to search")
        browse = QPushButton("Browse…")
        self.term = QLineEdit(placeholderText="Word or phrase")
        self.sub = QCheckBox("Include subfolders")
        self.sub.setChecked(True)
        self.case = QCheckBox("Match case")
        self.go, self.stop = QPushButton("Search"), QPushButton("Stop")
        self.go.setProperty("primary", True)
        self.stop.setEnabled(False)
        self.status = QLabel("")
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["File", "Page", "Text"])
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0, 240)
        self.table.setColumnWidth(1, 50)
        top, mid = QHBoxLayout(), QHBoxLayout()
        top.addWidget(self.folder)
        top.addWidget(browse)
        for w in (self.term, self.sub, self.case, self.go, self.stop):
            mid.addWidget(w)
        lay = QVBoxLayout(self)
        for part in (top, mid):
            lay.addLayout(part)
        lay.addWidget(self.table)
        lay.addWidget(self.status)
        browse.clicked.connect(self._browse)
        self.go.clicked.connect(lambda: self.run(self.folder.text(), self.term.text()))
        self.term.returnPressed.connect(self.go.click)
        self.stop.clicked.connect(self._stop)
        self.table.cellDoubleClicked.connect(self._open)

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Choose a folder", self.folder.text())
        if d:
            self.folder.setText(d)

    def run(self, folder, term):
        self._stop()
        self.folder.setText(folder)
        self.term.setText(term)
        self.table.setRowCount(0)
        self.finished = False
        if not os.path.isdir(folder) or not term.strip():
            self.status.setText("Choose a folder that exists and type a word to find.")
            self.finished = True
            return
        self.status.setText("Searching…")
        self.go.setEnabled(False)
        self.stop.setEnabled(True)
        self._thread = _SearchThread(folder, term, self.sub.isChecked(), self.case.isChecked())
        self._thread.hit.connect(self._add)
        self._thread.finished.connect(self._ended)
        self._thread.start()

    def _add(self, h):
        r = self.table.rowCount()
        self.table.insertRow(r)
        name = os.path.relpath(h.path, self.folder.text())
        items = [QTableWidgetItem(name), QTableWidgetItem("-" if h.page < 0 else str(h.page + 1)),
                 QTableWidgetItem(h.error or h.snippet)]
        for col, it in enumerate(items):
            it.setData(Qt.ItemDataRole.UserRole, (h.path, h.page))
            if h.error:
                it.setForeground(QColor(theme.RED))
            self.table.setItem(r, col, it)

    def _ended(self):
        n = sum(1 for r in range(self.table.rowCount()) if self.table.item(r, 1).text() != "-")
        self.status.setText(f"{n} place(s) found." if n else "Nothing found.")
        self.go.setEnabled(True)
        self.stop.setEnabled(False)
        self.finished = True

    def _stop(self):
        if self._thread is not None and self._thread.isRunning():
            self._thread.requestInterruption()
            self._thread.wait()

    def _open(self, row, _col):
        path, page = self.table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        if page >= 0:
            self.window_.open_file(path, page)

    def done(self, result):
        self._stop()
        super().done(result)
