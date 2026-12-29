"""Page tool dialogs: combine files, split, insert, replace."""
import os
import re

import pymupdf
from PySide6.QtCore import QSize, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu,
    QMessageBox, QPushButton, QRadioButton, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from pdfcore.document import PdfError
from pdfcore.pagerange import format_ranges, parse_ranges
from ui import theme
from pdfcore import pictures
from pdfcore.pageops import extract_pages, merge, split_by_bookmarks, split_every, unique_path, write_pdf

APP = "Pahina PDF"
PICK_PDF = "PDF files (*.pdf)"
_PATTERNS = " ".join("*" + e for e in pictures.EXTENSIONS)
PICK_COMBINE = f"PDFs and pictures (*.pdf {_PATTERNS});;PDF files (*.pdf);;Pictures ({_PATTERNS})"
PAPER_CHOICES = (("A4", "A4"), ("Letter", "Letter"), ("Long (8.5 x 13 in)", "Long"), ("Keep picture size", None))
BAD_NAME_CHARS = "[" + chr(92) * 2 + '/:*?"<>|]+'  # characters a file name cannot hold


def source_page_count(path: str) -> int:
    """Pages in a PDF chosen as a source. Raises ValueError with a plain-English message if it cannot be used."""
    try:
        with pymupdf.open(path) as doc:
            if doc.needs_pass:
                raise ValueError("This file is password protected. Open it, then save a copy without the password.")
            return doc.page_count
    except ValueError:
        raise
    except Exception:
        raise ValueError("This file is not a PDF or is damaged. Try opening it in your browser to check.") from None


def _locked(path: str) -> bool:
    try:
        with pymupdf.open(path) as doc:
            return bool(doc.needs_pass)
    except Exception:
        return False  # not readable at all: source_page_count says so


def dropped_files(mime) -> list[str]:
    """The PDFs and pictures among the files being dragged."""
    return [p for p in (u.toLocalFile() for u in mime.urls()) if p.lower().endswith(".pdf") or pictures.is_picture(p)]


def _primary(text: str) -> QPushButton:
    b = QPushButton(text)
    b.setProperty("primary", True)
    b.setDefault(True)
    return b


def open_folder(folder: str):
    QDesktopServices.openUrl(QUrl.fromLocalFile(folder))


class PagePicker(QDialog):
    """The pages of one file as thumbnails with a tick box each (all ticked at first). The ticked pages become a Pages box text."""

    # shortcut: every thumbnail is drawn at once, which is quick up to a few hundred pages; draw them as they scroll into view if bigger files are common
    def __init__(self, parent, doc: pymupdf.Document, title: str, ticked: list[int] | None = None):
        super().__init__(parent)
        from ui.pageview import to_qpixmap
        self.setWindowTitle(f"Choose pages of {title}")
        self.resize(640, 480)
        self.count = doc.page_count
        self.grid = QListWidget()
        self.grid.setViewMode(QListWidget.ViewMode.IconMode)
        self.grid.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.grid.setMovement(QListWidget.Movement.Static)
        self.grid.setIconSize(QSize(96, 128))
        self.grid.setSpacing(6)
        keep = set(range(self.count) if ticked is None else ticked)
        for i in range(self.count):
            page = doc[i]
            scale = 128 / max(page.rect.height, 1)
            item = QListWidgetItem(QIcon(to_qpixmap(page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False))), str(i + 1))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if i in keep else Qt.CheckState.Unchecked)
            self.grid.addItem(item)
        all_, none = QPushButton("Select all"), QPushButton("Select none")
        self.message = QLabel("")
        self.ok = _primary("OK")
        cancel = QPushButton("Cancel")
        row = QHBoxLayout()
        for w in (all_, none):
            row.addWidget(w)
        row.addWidget(self.message, 1)
        row.addWidget(self.ok)
        row.addWidget(cancel)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Tick the pages to include."))
        lay.addWidget(self.grid)
        lay.addLayout(row)
        all_.clicked.connect(lambda: self.tick_all(True))
        none.clicked.connect(lambda: self.tick_all(False))
        self.ok.clicked.connect(self._ok)
        cancel.clicked.connect(self.reject)

    def tick_all(self, on: bool):
        for i in range(self.count):
            self.grid.item(i).setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)

    def ticked(self) -> list[int]:
        return [i for i in range(self.count) if self.grid.item(i).checkState() == Qt.CheckState.Checked]

    def pages_text(self) -> str:
        """The Pages box text for the ticked pages: blank when every page is ticked."""
        pages = self.ticked()
        return "" if len(pages) == self.count else format_ranges(pages)

    def _ok(self):
        if not self.ticked():
            self.message.setText("Tick at least one page.")
            self.message.setStyleSheet(f"color: {theme.RED};")
        else:
            self.accept()


class _FileTable(QTableWidget):
    """The Combine files list. A row dragged to another place there is moved by us (Qt's own move would drop the data we keep on each row)."""
    rowMoved = Signal(int, int)
    filesDropped = Signal(list)

    def __init__(self, *a):
        super().__init__(*a)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDragDropMode(QTableWidget.DragDropMode.InternalMove)
        self.setDropIndicatorShown(True)

    # files dragged in from Windows: Qt's row-moving mode would refuse them
    def dragEnterEvent(self, e):
        if dropped_files(e.mimeData()):
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e):
        if dropped_files(e.mimeData()):
            e.acceptProposedAction()
        else:
            super().dragMoveEvent(e)

    def dropEvent(self, e):
        files = dropped_files(e.mimeData())
        if files:
            e.acceptProposedAction()
            self.filesDropped.emit(files)
            return
        if e.source() is not self and not e.mimeData().hasFormat("application/x-qabstractitemmodeldatalist"):  # not one of our rows
            return
        rows = {i.row() for i in self.selectedItems()}
        if len(rows) == 1:
            to = self.rowAt(int(e.position().y()))
            self.rowMoved.emit(rows.pop(), self.rowCount() - 1 if to < 0 else to)
        e.setDropAction(Qt.DropAction.IgnoreAction)  # the move is done: Qt must not also delete the dragged row
        e.accept()


class _StayOpenMenu(QMenu):
    """A menu that runs the clicked item and stays open, so several open files can be added with one click each."""

    def mouseReleaseEvent(self, e):
        action = self.actionAt(e.position().toPoint())
        if action is not None and action.isEnabled() and not action.menu():
            action.trigger()
            return
        super().mouseReleaseEvent(e)


class CombineDialog(QDialog):
    """PDFs and pictures into one PDF, shown afterwards as a new tab. Files from disk and open tabs can be mixed, reordered, and
    cut down to chosen pages (a Pages box per row, or Choose pages…). Nothing is written to disk."""

    def __init__(self, parent=None, open_tabs=None):
        super().__init__(parent)
        self.setWindowTitle("Combine files")
        self.setAcceptDrops(True)
        self.resize(760, 440)
        self.merged: pymupdf.Document | None = None
        self.merged_folder: str | None = None
        self.open_tabs = list(open_tabs or [])
        self.table = _FileTable(0, 3)
        self.table.setHorizontalHeaderLabels(["File", "Pages (blank = all)", "Page count"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setColumnWidth(1, 170)
        self.table.setColumnWidth(2, 90)
        add, self.add_open, remove, up, down = (QPushButton("Add files…"), QPushButton("Add open file"), QPushButton("Remove"),
                                                QPushButton("Move up"), QPushButton("Move down"))
        self.choose = QPushButton("Choose pages…")
        self.add_open.setEnabled(bool(self.open_tabs))
        self.open_menu = _StayOpenMenu(self.add_open)
        for tab in self.open_tabs:
            self.open_menu.addAction(tab.title, lambda tab=tab: self.add_tab(tab))
        self.add_open.setMenu(self.open_menu)
        side = QVBoxLayout()
        for b in (add, self.add_open, remove, up, down, self.choose):
            side.addWidget(b)
        side.addStretch()
        top = QHBoxLayout()
        top.addWidget(self.table)
        top.addLayout(side)
        self.paper = QComboBox()
        for label, paper in PAPER_CHOICES:
            self.paper.addItem(label, paper)
        paper_row = QHBoxLayout()
        paper_row.addWidget(QLabel("Put each picture on:"))
        paper_row.addWidget(self.paper)
        paper_row.addWidget(QLabel("PDF pages keep their own size."))
        paper_row.addStretch()
        self.message = QLabel("")
        self.message.setWordWrap(True)
        self.go = _primary("Combine")
        cancel = QPushButton("Cancel")
        buttons = QHBoxLayout()
        buttons.addWidget(self.message, 1)
        buttons.addWidget(self.go)
        buttons.addWidget(cancel)
        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addLayout(paper_row)
        lay.addWidget(QLabel("Add or drop PDFs and pictures. The result opens as a new tab. Nothing is saved until you save it."))
        lay.addLayout(buttons)
        add.clicked.connect(self._add_dialog)
        remove.clicked.connect(self.remove_selected)
        up.clicked.connect(lambda: self.move_selected(-1))
        down.clicked.connect(lambda: self.move_selected(1))
        self.choose.clicked.connect(self.choose_pages)
        self.table.rowMoved.connect(self.move_row)
        self.table.filesDropped.connect(self.add_files)
        self.go.clicked.connect(self._merge_clicked)
        cancel.clicked.connect(self.reject)

    # ---- the file list --------------------------------------------------------------------------

    def dragEnterEvent(self, e):
        if dropped_files(e.mimeData()):
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.add_files(dropped_files(e.mimeData()))
        e.acceptProposedAction()

    @property
    def merged_name(self) -> str:
        """What the result is called, from the first file added (photo.pdf when the list is only pictures)."""
        names = [self.table.item(r, 0).text() for r in range(self.table.rowCount())]
        if not names:
            return "combined.pdf"
        return os.path.splitext(self._first)[0] + (".pdf" if all(map(pictures.is_picture, names)) else "_combined.pdf")

    def _add_dialog(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Choose PDFs and pictures", "", PICK_COMBINE)
        self.add_files(files)

    def add_files(self, paths):
        for path in paths:
            source = path
            try:
                if pictures.is_picture(path):
                    count = pictures.page_count(path)
                elif _locked(path):
                    source = self._unlock(path)
                    if source is None:
                        continue
                    count = source.page_count
                else:
                    count = source_page_count(path)
            except (ValueError, PdfError) as e:
                QMessageBox.warning(self, APP, f"{os.path.basename(path)}: {e}")
                continue
            self._add_row(os.path.basename(path), source, count, path, os.path.dirname(path))

    def _unlock(self, path):
        """The opened document of a password-protected PDF, or None if the user gives up."""
        ask = f"{os.path.basename(path)} is password protected. Password:\n(The combined file will not have a password.)"
        doc = pymupdf.open(path)
        for _ in range(3):
            word, ok = QInputDialog.getText(self, APP, ask, QLineEdit.EchoMode.Password)
            if not ok:
                break
            if doc.authenticate(word):
                return doc
            ask = "That password is not right. Try again:"
        doc.close()
        return None

    def add_tab(self, tab):
        """An open tab, merged as it is now (unsaved changes and marks included)."""
        folder = os.path.dirname(tab.pdf.path) if tab.pdf.path else tab.pdf.folder
        self._add_row(tab.title, tab.pdf.copy_doc(), tab.pdf.page_count, "Open tab: " + tab.title, folder)

    def _add_row(self, name, source, count, tip, folder):
        """`source` is a path, or a copy of an open document."""
        r = self.table.rowCount()
        self.table.insertRow(r)
        item = QTableWidgetItem(name)
        item.setData(Qt.ItemDataRole.UserRole, (source, count))
        item.setToolTip(tip)
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        total = QTableWidgetItem(str(count))
        total.setFlags(total.flags() & ~Qt.ItemFlag.ItemIsEditable)
        self.table.setItem(r, 0, item)
        self.table.setItem(r, 1, QTableWidgetItem(""))
        self.table.setItem(r, 2, total)
        if r == 0:  # the first file names the result and says where to suggest saving it
            self._first = name
            self.merged_folder = folder

    def set_pages(self, row: int, text: str):
        self.table.item(row, 1).setText(text)

    def remove_selected(self):
        for r in sorted({i.row() for i in self.table.selectedItems()}, reverse=True):
            self.table.removeRow(r)

    def move_row(self, a: int, b: int):
        if a == b or not (0 <= a < self.table.rowCount() and 0 <= b < self.table.rowCount()):
            return
        step = 1 if b > a else -1
        for r in range(a, b, step):  # swap neighbours until it is there
            for col in range(3):
                x, y = self.table.takeItem(r, col), self.table.takeItem(r + step, col)
                self.table.setItem(r, col, y)
                self.table.setItem(r + step, col, x)
        self.table.selectRow(b)

    def move_selected(self, step: int):
        rows = {i.row() for i in self.table.selectedItems()}
        if len(rows) == 1:
            a = rows.pop()
            self.move_row(a, a + step)

    def choose_pages(self) -> bool:
        """Open the page picker for the selected row; its ticks fill the row's Pages box. Returns whether it was accepted."""
        rows = {i.row() for i in self.table.selectedItems()}
        if len(rows) != 1:
            self.message.setText("Click a file in the list first.")
            self.message.setStyleSheet(f"color: {theme.RED};")
            return False
        r = rows.pop()
        source, count = self.table.item(r, 0).data(Qt.ItemDataRole.UserRole)
        try:
            ticked = parse_ranges(self.table.item(r, 1).text(), count)
        except ValueError:
            ticked = None  # a typo in the box: start from all pages
        name = self.table.item(r, 0).text()
        if isinstance(source, str) and pictures.is_picture(source):
            try:
                doc = pictures.to_doc(source, self.paper.currentData())
            except PdfError as e:
                QMessageBox.warning(self, APP, f"{name}: {e}")
                return False
            picker = PagePicker(self, doc, name, ticked)
        elif isinstance(source, str):
            with pymupdf.open(source) as doc:
                picker = PagePicker(self, doc, name, ticked)
        else:
            picker = PagePicker(self, source, name, ticked)
        if not picker.exec():
            return False
        self.set_pages(r, picker.pages_text())
        return True

    # ---- combining ------------------------------------------------------------------------------

    def validate(self) -> str | None:
        """None if everything is fine, else a plain-English message that names the row."""
        if self.table.rowCount() == 0:
            return "Add at least one file to combine."
        for r in range(self.table.rowCount()):
            _, count = self.table.item(r, 0).data(Qt.ItemDataRole.UserRole)
            try:
                parse_ranges(self.table.item(r, 1).text(), count)
            except ValueError as e:
                return f"Row {r + 1} ({self.table.item(r, 0).text()}): {e}"
        return None

    def run(self) -> pymupdf.Document:
        """Combine. Returns the new document (not saved anywhere); raises ValueError (plain English) if something is wrong."""
        msg = self.validate()
        if msg:
            raise ValueError(msg)
        items = []
        for r in range(self.table.rowCount()):
            source, count = self.table.item(r, 0).data(Qt.ItemDataRole.UserRole)
            text = self.table.item(r, 1).text()
            if isinstance(source, str) and pictures.is_picture(source):
                try:  # made here so that a picture that went bad since it was added is named
                    source = pictures.to_doc(source, self.paper.currentData())
                except PdfError as e:
                    raise ValueError(f"{self.table.item(r, 0).text()}: {e}") from None
            items.append((source, parse_ranges(text, count) if text.strip() else None))
        self.merged = merge(items)
        return self.merged

    def _merge_clicked(self):
        msg = self.validate()
        if msg:
            self.message.setText(msg)
            self.message.setStyleSheet(f"color: {theme.RED};")
            return
        try:
            self.run()
        except (ValueError, PdfError) as e:
            QMessageBox.warning(self, APP, str(e))
            return
        self.accept()


MANY_PARTS = 10  # a split into more files than this asks whether to open that many tabs


class SplitDialog(QDialog):
    """One PDF into several: chosen pages, every N pages, or by bookmarks. Works on the document as it is now. Each part opens as a
    new tab; a split into more than MANY_PARTS asks first, and can save the parts in a folder instead."""

    def __init__(self, parent, pdf):
        super().__init__(parent)
        self.pdf = pdf
        self.setWindowTitle("Split")
        self.resize(520, 240)
        self.parts: list[tuple[str, pymupdf.Document]] = []  # (name, document) of the parts made
        self.made: list[str] = []  # files written, when the parts were saved in a folder
        self.mode_pages = QRadioButton("These pages go into a new file:")
        self.pages_edit = QLineEdit(placeholderText="for example 4-9")
        self.mode_every = QRadioButton("A new file every")
        self.n_spin = QSpinBox()
        self.n_spin.setRange(1, max(pdf.page_count, 1))
        self.n_spin.setValue(min(10, max(pdf.page_count, 1)))
        self.mode_bookmarks = QRadioButton("One file for each top-level bookmark")
        self.mode_bookmarks.setEnabled(any(level == 1 for level, _, _ in pdf.doc.get_toc()))
        self.mode_bookmarks.setToolTip("" if self.mode_bookmarks.isEnabled() else "This file has no bookmarks.")
        self.mode_pages.setChecked(True)
        self.result_label = QLabel("The parts open as new tabs. Nothing is saved until you save them.")
        self.go = _primary("Split")
        close = QPushButton("Close")
        r1, r2, r3, r5 = QHBoxLayout(), QHBoxLayout(), QHBoxLayout(), QHBoxLayout()
        r1.addWidget(self.mode_pages)
        r1.addWidget(self.pages_edit)
        r2.addWidget(self.mode_every)
        r2.addWidget(self.n_spin)
        r2.addWidget(QLabel("pages"))
        r2.addStretch()
        r3.addWidget(self.mode_bookmarks)
        r5.addWidget(self.result_label, 1)
        r5.addWidget(self.go)
        r5.addWidget(close)
        lay = QVBoxLayout(self)
        for row in (r1, r2, r3, r5):
            lay.addLayout(row)
        self.go.clicked.connect(self._split_clicked)
        close.clicked.connect(self.reject)

    def make_parts(self) -> list[tuple[str, pymupdf.Document]]:
        """Cut the document into parts, named like text_part01.pdf. Raises ValueError (plain English) if something is wrong."""
        doc = self.pdf.doc
        stem = os.path.splitext(os.path.basename(self.pdf.path or "") or self.pdf.name or "document")[0]
        if self.mode_every.isChecked():
            parts = [("", p) for p in split_every(doc, self.n_spin.value())]
        elif self.mode_bookmarks.isChecked():
            parts = split_by_bookmarks(doc)
        else:
            if not self.pages_edit.text().strip():
                raise ValueError("Type the pages to put in the new file, for example 4-9.")
            parts = [("", extract_pages(doc, parse_ranges(self.pages_edit.text(), doc.page_count)))]
        out = []
        for n, (title, part) in enumerate(parts, 1):
            label = re.sub(BAD_NAME_CHARS, " ", title).strip()[:40]  # a bookmark title becomes part of the name
            out.append((f"{stem}_part{n:02d}{' ' + label if label else ''}.pdf", part))
        return out

    def ask_many(self, n: int) -> str | None:
        """More than MANY_PARTS files: "tabs", "folder", or None for Cancel."""
        box = QMessageBox(self)
        box.setWindowTitle(APP)
        box.setText(f"This makes {n} files. Open them as {n} tabs, or save them to a folder?")
        tabs = box.addButton(f"Open {n} tabs", QMessageBox.ButtonRole.AcceptRole)
        folder = box.addButton("Save to a folder…", QMessageBox.ButtonRole.ActionRole)
        box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return "tabs" if box.clickedButton() is tabs else "folder" if box.clickedButton() is folder else None

    def save_parts(self, parts, folder: str) -> list[str]:
        paths = []
        for name, part in parts:
            path = unique_path(os.path.join(folder, name))
            write_pdf(part, path)
            paths.append(path)
        self.made = paths
        return paths

    def run(self) -> list[tuple[str, pymupdf.Document]]:
        """Make the parts and keep them in self.parts for the window to open. Returns them; [] if the user cancelled or chose a folder."""
        parts = self.make_parts()
        if len(parts) > MANY_PARTS:
            answer = self.ask_many(len(parts))
            if answer is None:
                return []
            if answer == "folder":
                folder = QFileDialog.getExistingDirectory(self, "Save the new files in", os.path.dirname(self.pdf.path or ""))
                if not folder:
                    return []
                self.save_parts(parts, folder)
                self.result_label.setText(f"Made {len(self.made)} files in {folder}")
                return []
        self.parts = parts
        return parts

    def _split_clicked(self):
        try:
            if self.run():
                self.accept()
        except (ValueError, PdfError) as e:
            QMessageBox.warning(self, APP, str(e))


class _SourceDialog(QDialog):
    """Pages from another PDF: which file, which of its pages."""

    def __init__(self, parent, title, open_tabs=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(520, 240)
        self.open_tabs = list(open_tabs or [])
        self.open_box = QComboBox()  # the file can be one of the open tabs, taken as it is now
        self.open_box.addItem("A file on disk")
        self.open_box.addItems([t.title for t in self.open_tabs])
        self.file_edit = QLineEdit(placeholderText="The PDF to take pages from")
        browse = QPushButton("Browse…")
        self.pages_edit = QLineEdit(placeholderText="Pages to use: blank = all, or like 1-3, 7")
        self.form = QFormLayout()
        row = QHBoxLayout()
        row.addWidget(self.file_edit)
        row.addWidget(browse)
        if self.open_tabs:
            self.form.addRow("Take them from:", self.open_box)
        self.form.addRow("From file:", row)
        self.form.addRow("Its pages:", self.pages_edit)
        self.message = QLabel("")
        self.message.setWordWrap(True)
        self.ok = _primary("OK")
        cancel = QPushButton("Cancel")
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(self.ok)
        buttons.addWidget(cancel)
        self.lay = QVBoxLayout(self)
        self.lay.addLayout(self.form)
        self.lay.addWidget(self.message)
        self.lay.addStretch()
        self.lay.addLayout(buttons)
        browse.clicked.connect(self._browse)
        self.open_box.currentIndexChanged.connect(lambda i: (self.file_edit.setEnabled(i == 0), browse.setEnabled(i == 0)))
        self.ok.clicked.connect(self._ok)
        cancel.clicked.connect(self.reject)

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose a PDF", self.file_edit.text(), PICK_PDF)
        if path:
            self.file_edit.setText(path)

    def source(self) -> tuple:
        """(a path, or a copy of the open tab chosen; its pages 0-based). Raises ValueError with a plain-English message."""
        if self.open_box.currentIndex() > 0:
            tab = self.open_tabs[self.open_box.currentIndex() - 1]
            return tab.pdf.copy_doc(), parse_ranges(self.pages_edit.text(), tab.pdf.page_count)
        path = self.file_edit.text().strip()
        if not path:
            raise ValueError("Choose the PDF to take pages from.")
        count = source_page_count(path)
        return path, parse_ranges(self.pages_edit.text(), count)

    def check(self) -> str | None:
        try:
            self.source()
        except ValueError as e:
            return str(e)
        return None

    def _ok(self):
        msg = self.check()
        if msg:
            self.message.setText(msg)
            self.message.setStyleSheet(f"color: {theme.RED};")
        else:
            self.accept()


class InsertDialog(_SourceDialog):
    """Insert pages from another PDF before or after a page of this one."""

    def __init__(self, parent, page_count: int, page: int, open_tabs=None):
        super().__init__(parent, "Insert pages from a file", open_tabs)
        self.page_count = page_count
        self.where = QComboBox()
        self.where.addItems(["Before page", "After page"])
        self.where.setCurrentIndex(1)
        self.page_spin = QSpinBox()
        self.page_spin.setRange(1, max(page_count, 1))
        self.page_spin.setValue(page + 1)
        row = QHBoxLayout()
        row.addWidget(self.where)
        row.addWidget(self.page_spin)
        row.addStretch()
        self.form.addRow("Put them:", row)

    def values(self) -> tuple[str, list[int], int]:
        """(source path, source pages, position in this document to insert at)."""
        path, pages = self.source()
        n = self.page_spin.value()
        return path, pages, n - 1 if self.where.currentIndex() == 0 else n


class ReplaceDialog(_SourceDialog):
    """Swap the selected pages for pages of another PDF. The two counts must match."""

    def __init__(self, parent, selected: list[int], open_tabs=None):
        super().__init__(parent, "Replace pages with pages from a file", open_tabs)
        self.selected = selected
        text = ", ".join(str(p + 1) for p in selected)
        self.form.addRow("Pages replaced:", QLabel(text if len(text) < 60 else text[:57] + "…"))

    def source(self):
        path, pages = super().source()
        if len(pages) != len(self.selected):
            raise ValueError(f"You chose {len(self.selected)} page(s) to replace but {len(pages)} page(s) to put in. "
                             "The two numbers must match.")
        return path, pages
