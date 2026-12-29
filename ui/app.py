"""MainWindow and DocTab: tabs, menus, toolbar, status bar, recent files."""
import hashlib
import os
import re
import sys
import tempfile
from pathlib import Path

import pymupdf
from datetime import datetime, timezone

from PySide6.QtCore import QEvent, QSettings, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QAction, QActionGroup, QColor, QFont, QGuiApplication, QFontDatabase, QIcon, QKeySequence, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractSpinBox, QApplication, QComboBox, QFileDialog, QInputDialog, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox,
    QPushButton, QSizePolicy, QSpinBox,
    QHBoxLayout, QSplitter, QTabBar, QTabWidget, QToolBar, QToolButton, QVBoxLayout, QWidget,
)

from pdfcore import links
from pdfcore.edits import mark_redaction
from pdfcore.redact import apply_all, find_hidden
from pdfcore.pageops import (
    delete_pages, extract_pages, insert_blank, insert_pdf_pages, move_pages, replace_pages, rotate_pages, unique_path,
)
from pdfcore.convert import ConvertError, word_to_pdf
from pdfcore.pagerange import parse_ranges
from pdfcore.pictures import is_picture
from pdfcore.locked import save_locked_copy
from pdfcore.document import NeedsPassword, OpenError, PdfDoc, PdfError, SaveError, WrongPassword
from ui import recovery, theme, updatecheck
from ui.findbar import FindBar, FolderSearchDialog
from ui.formfill import FormFill
from pdfcore.marks import set_mark_text, add_legend, is_markup, mark_at, ticks_used
from ui.markbar import MarkBar, MarkStyle, StampMenu
from ui.printing import PrintDialog
from ui.redactdialog import PICTURE, HiddenWordsDialog
from ui.signatures import SignatureMenu, SignatureTool
from ui.pagedialogs import (
    PICK_COMBINE, CombineDialog, InsertDialog, ReplaceDialog, SplitDialog, dropped_files,
)
from ui.pageview import PageView
from ui.sidepanel import SidePanel
from ui.textselect import TextSelectTool
from ui.thumbs import ThumbPanel
from ui.tooldialogs import (
    CompressDialog, ConvertDialog, OcrDialog, RedactTextDialog, WatermarkDialog, PageNumbersDialog,
)
from ui.worker import run_in_thread
from ui.tools import (NoteTool, 
    BoxTool, CalloutTool, CheckTool, CrossTool, DateTool, HandTool, MarkupTool, PenTool, RedactTool, SelectTool, ShapeTool, StampTool,
    TypewriterTool, add_text_markup,
)

APP = "Pahina PDF"
BRAND = f"{APP} by sojicreates"
VERSION = "1.3.0"
WEBSITE = "https://sojijimenez-creates.pages.dev"
RECENT_MAX = 15
START_RECENT = 6
PASSWORD_TRIES = 3
ZOOMS = ["Fit page", "Fit width", "Actual size"] + [f"{p}%" for p in (10, 25, 50, 75, 100, 125, 150, 200, 300, 400, 800)]


def resource_dir() -> str:
    """The bundled resources folder: inside the exe's bundle when installed, next to the source otherwise."""
    return os.path.join(getattr(sys, "_MEIPASS", None) or str(Path(__file__).resolve().parent.parent), "resources")


def app_icon() -> QIcon:
    return QIcon(os.path.join(resource_dir(), "app.ico"))


def source_folder() -> str:
    """Where the AGPL source lives: next to the exe when installed, the project folder when run from source."""
    return os.path.join(os.path.dirname(sys.executable), "source") if getattr(sys, "frozen", False) \
        else str(Path(__file__).resolve().parent.parent)


def glyph_icon(code: str, size=20) -> QIcon:
    """An icon from Windows' icon font (Segoe Fluent Icons, else Segoe MDL2 Assets); empty if neither is installed."""
    families = QFontDatabase.families()
    family = next((f for f in ("Segoe Fluent Icons", "Segoe MDL2 Assets") if f in families), None)
    if family is None:
        return QIcon()
    scale = 2
    font = QFont(family)
    font.setPixelSize(int(size * scale * 0.8))

    def paint(color: str) -> QPixmap:
        pix = QPixmap(size * scale, size * scale)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        p.setPen(QColor(color))
        p.setFont(font)
        p.drawText(pix.rect(), Qt.AlignmentFlag.AlignCenter, code)
        p.end()
        return pix

    icon = QIcon()  # navy; pale when disabled; white on the navy block of a pressed or checked button
    icon.addPixmap(paint(theme.NAVY), QIcon.Mode.Normal, QIcon.State.Off)
    icon.addPixmap(paint(theme.BORDER), QIcon.Mode.Disabled, QIcon.State.Off)
    for mode in (QIcon.Mode.Normal, QIcon.Mode.Active):
        icon.addPixmap(paint(theme.WHITE), mode, QIcon.State.On)
    return icon


def _marked(n: int) -> str:
    return ("1 place is" if n == 1 else f"{n} places are") + " marked but the text is still there."


def _page_marks(doc) -> list:
    """What each page is made of, to tell which pages an undo changed. Object numbers are left out: a restored file renumbers them."""
    # ceiling: reads every page; compare inside the snapshot store instead if undo gets slow on very long files
    out = []
    for page in doc:
        notes = [re.sub(r"\d+ 0 R", "", doc.xref_object(x[0], compressed=True)) for x in page.annot_xrefs()]
        out.append((tuple(page.rect), page.rotation, page.read_contents(), notes))
    return out


class DocTab(QWidget):
    changed = Signal()
    selectionChanged = Signal()  # a mark was selected, changed or let go: the mark bar shows it
    toolChanged = Signal()  # the tab switched tools by itself (a placed mark is now selected)
    historyChanged = Signal()  # somewhere to go Back to, or no longer

    def __init__(self, pdf: PdfDoc, parent=None):
        super().__init__(parent)
        self.pdf = pdf
        self.recovery_id, self.kept_rev = recovery.new_id(), None  # its recovery copy, and the revision in it
        self.view = PageView()
        self.thumbs = ThumbPanel()
        self.side = SidePanel(self.thumbs)
        self.side_tabs, self.bookmarks = self.side.tab_bar, self.side.tree
        self.history: list[tuple[int, int, float]] = []  # (page, scroll, zoom) before each jump
        self._links: dict[int, list] = {}
        split = QSplitter(self)
        split.addWidget(self.side)
        split.addWidget(self.view)
        split.setStretchFactor(1, 1)
        split.setCollapsible(1, False)
        split.setSizes([self.side.maximumWidth(), 10000])  # else the fixed-width panel is given room it cannot use
        self.damage_line = QLabel("This file is damaged. Some pages may be missing.")
        self.damage_line.setStyleSheet(f"color: {theme.RED}; padding: 4px 8px;")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.damage_line)
        self.scan_line = QWidget()
        self.scan_text = QLabel()
        self.scan_button = QPushButton("Make searchable (OCR)")
        self.scan_button.clicked.connect(lambda: self.window().tool_menu_actions["ocr"].trigger())
        row = QHBoxLayout(self.scan_line)
        row.setContentsMargins(8, 4, 8, 4)
        row.addWidget(self.scan_text)
        row.addWidget(self.scan_button)
        row.addStretch()
        self.scan_line.hide()
        lay.addWidget(self.scan_line)
        lay.addWidget(split, 1)
        self.view.pageChanged.connect(self.thumbs.set_current)
        self.thumbs.pageClicked.connect(self.view.goto)
        self.side.picked.connect(self.jump)
        self.view.clicked.connect(self.click_link)
        self.form = FormFill(self)
        self.view.field_key = self.form.key
        self.view.link_at = self.link_at
        self.changed.connect(self._links.clear)
        self.thumbs.tab = self
        self.mark_bar = None  # the window gives each tab its MarkBar
        self.tools: dict = {}  # tools kept between uses, by kind
        self.text_tool = TextSelectTool(self)  # the text selection; the Select tool drives it
        self.select_tool = self.tools["select"] = SelectTool(self)  # the default tool
        self.view.set_tool(self.select_tool)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.view.customContextMenuRequested.connect(lambda pos: self.context_menu(pos).exec(self.view.mapToGlobal(pos)))
        self.refresh()

    @property
    def title(self) -> str:
        return os.path.basename(self.pdf.path or "") or self.pdf.name or "Untitled"

    def select_mark(self, page, xref):
        """Back to the Select tool with this mark selected."""
        self.view.set_tool(self.select_tool)
        self.select_tool.select(page, self.pdf.doc[page].load_annot(xref))
        self.toolChanged.emit()

    def refresh(self, pages=None):
        """Call after any document change: re-reads `.pdf.doc`. `pages` limits the redraw when only those pages changed."""
        self.text_tool.clear()  # the words may have moved or gone
        self.view.set_document(self.pdf.doc, pages)
        self.thumbs.set_document(self.pdf.doc, pages)
        self.thumbs.set_current(self.view.current_page())
        self.side.set_bookmarks(links.bookmarks(self.pdf.doc))
        self.form.reload(pages)
        self.damage_line.setVisible(self.pdf.damaged)
        self.scan_line.hide()
        self.changed.emit()

    def link_at(self, page, pt):
        """(kind, target) of the field or link at this displayed point, or None."""
        field = self.form.at(page, pymupdf.Point(pt))
        if field:
            return "field", field.xref
        if page not in self._links:
            self._links[page] = links.links(self.pdf.doc[page])
        return next(((kind, target) for rect, kind, target in self._links[page] if rect.contains(pymupdf.Point(pt))), None)

    def click_link(self, page, pt):
        link = self.link_at(page, pt)
        if link is None or link[0] != "field":
            self.form.current = None
        if link is None:
            return
        kind, target = link
        if kind == "field":
            self.form.click(page, target)
            return
        if kind == "page" and 0 <= target < self.view.page_count:
            self.jump(target)
        elif kind == "page":
            self._say("This link does not lead to a page in this file.")
        elif kind == "web":
            if self._ask_web(target):
                QDesktopServices.openUrl(QUrl(target))
        else:
            self._say("This link would open another file or start a program. Pahina does not follow it.")

    def _ask_web(self, url) -> bool:
        box = QMessageBox(QMessageBox.Icon.Question, APP, "Open this address in your browser?",
                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, self)
        box.setTextFormat(Qt.TextFormat.PlainText)  # the address exactly as it is, all of it
        box.setInformativeText("\n".join(url[i:i + 40] for i in range(0, len(url), 40)))
        box.setDefaultButton(QMessageBox.StandardButton.No)
        return box.exec() == QMessageBox.StandardButton.Yes

    def _ask_note(self, old) -> str | None:
        """What a sticky note says, or None to leave things as they are."""
        text, ok = QInputDialog.getMultiLineText(self, "Sticky note", "Note:", old)
        return text if ok and text.strip() else None

    def edit_note(self, page, xref):
        old = self.pdf.doc[page].load_annot(xref).info["content"].replace("\r\n", "\n").replace("\r", "\n")
        text = self._ask_note(old)
        if text is None or text == old:
            return
        self.pdf.checkpoint()
        pg = self.pdf.doc[page]
        set_mark_text(pg.load_annot(xref), text)
        self.refresh([page])

    def _say(self, text):
        self.show_scan_hint(text, ocr=False)

    @property
    def field_menu(self):
        return self.form.menu

    def jump(self, page):
        if not 0 <= page < self.view.page_count or page == self.view.current_page():
            return
        self.history.append((self.view.current_page(), self.view.verticalScrollBar().value(), self.view.zoom))
        self.view.goto(page)
        self.historyChanged.emit()

    def back(self):
        if not self.history:
            return
        page, scroll, zoom = self.history.pop()
        self.view.goto(page)
        if zoom == self.view.zoom:
            self.view.verticalScrollBar().setValue(scroll)
        self.historyChanged.emit()

    def show_scan_hint(self, text, ocr=True):
        self.scan_button.setVisible(ocr)
        self.scan_text.setText(text)
        self.scan_line.show()

    def selection_rects(self) -> dict:
        """Displayed rects of the selected words, page -> [Rect]."""
        return self.text_tool.rects()

    def copy_selection(self):
        text = self.text_tool.text()
        if text:
            QApplication.clipboard().setText(text)
        elif self.view.tool is self.select_tool:
            self.select_tool.copy_mark()

    def redact_selection(self) -> int:
        """Mark the selected text for redaction (nothing is removed until Apply). Returns the number of marks made:
        one per line of selected words."""
        marks = []
        for page, rects in self.selection_rects().items():
            line = None
            for r in sorted(rects, key=lambda r: (round(r.y0 / 3), r.x0)):
                if line is not None and abs(r.y0 - line.y0) < 3:
                    line |= r
                else:
                    if line is not None:
                        marks.append((page, line))
                    line = pymupdf.Rect(r)
            if line is not None:
                marks.append((page, line))
        if not marks:
            return 0
        self.pdf.checkpoint()
        for page, r in marks:
            mark_redaction(self.pdf.doc[page], r)
        self.refresh(sorted({p for p, _ in marks}))
        return len(marks)

    def redaction_marks(self) -> int:
        return sum(1 for page in self.pdf.doc for _ in page.annots(types=[pymupdf.PDF_ANNOT_REDACT]))

    def has_redaction_marks(self) -> bool:
        return self.redaction_marks() > 0

    def apply_redactions(self):
        """Remove for good what the redaction marks cover, with no undo left. Returns what was taken out, or None."""
        if not self.has_redaction_marks():
            return None
        recovery.drop(self.recovery_id)  # a copy made before Apply still holds the hidden text
        recovery.drop_for(self.pdf.path)
        self.kept_rev = None
        self.pdf.checkpoint()  # only so a failure part way can be put back; seal() forgets it
        try:
            report = apply_all(self.pdf.doc)
        except Exception:
            self.pdf.undo()
            self.refresh()
            raise
        self.pdf.seal()
        self.refresh()
        return report

    def mark_up(self, kind) -> bool:
        """Highlight, underline or strike out the text already selected, as one undo step. False if none is."""
        chosen = self.text_tool._chosen()
        if not chosen:
            return False
        s = self.mark_bar.style if self.mark_bar else MarkStyle()
        add_text_markup(self, kind, chosen, s)
        return True

    def context_menu(self, pos=None) -> QMenu:
        """The right-click menu at viewport position `pos`: for the mark there, or for the selected text."""
        menu = QMenu(self)
        hit = pos is not None and self.view.tool is self.select_tool and self.view.scene_to_page(self.view.mapToScene(pos))
        mark = None
        if hit:
            page = self.pdf.doc[hit[0]]
            mark = mark_at(page, hit[1])
        if mark is not None and not (is_markup(mark) and self.text_tool.text()):
            self.select_tool.select(hit[0], mark)
            s = self.select_tool
            if s.movable():
                menu.addAction("Copy", s.copy_mark)
            menu.addAction("Delete", s.delete_selected)
            if s.movable() and s.off_page():
                menu.addAction("Bring to page", s.bring_to_page)
        elif self.text_tool.text():
            menu.addAction("Copy", self.copy_selection)
            for kind, label in (("highlight", "Highlight"), ("underline", "Underline"), ("strikeout", "Strikeout")):
                menu.addAction(label, lambda k=kind: self.mark_up(k))
            menu.addAction("Mark for redaction", self.redact_selection)
        return menu

    # ---- page tools (Pages menu and the thumbnail menu) ---------------------------------------------

    def _warn(self, text):
        QMessageBox.warning(self.window(), APP, text)

    def _changed_pages(self, pages=None, goto=None):
        """Redraw everything after a page change, then select `pages` in the thumbnails."""
        self.refresh()
        if goto is not None:
            self.view.goto(goto)
        if pages:
            self.thumbs.select(pages)

    def page_action(self, name: str, pages=None):
        """Do a page action on `pages` (default: the current page). Names are the ones in ui.thumbs.MENU, plus
        rotate_all_*, delete_by_number."""
        count = self.pdf.page_count
        pages = sorted(set(pages)) if pages else [self.view.current_page()]
        if name.startswith("rotate_all_"):
            name, pages = "rotate_" + name[len("rotate_all_"):], list(range(count))
        deg = {"rotate_left": -90, "rotate_right": 90, "rotate_180": 180}
        if name in deg:
            self.pdf.checkpoint()
            rotate_pages(self.pdf.doc, pages, deg[name])
            self._changed_pages(pages)
        elif name == "delete":
            self.delete_pages_now(pages)
        elif name == "delete_by_number":
            text, ok = QInputDialog.getText(self.window(), APP, "Pages to delete (for example 3, 5-8):",
                                            text=", ".join(str(p + 1) for p in pages))
            if ok:
                try:
                    self.delete_pages_now(parse_ranges(text, count))
                except ValueError as e:
                    self._warn(str(e))
        elif name == "extract":
            self.extract(pages)
        elif name in ("insert_blank_before", "insert_blank_after"):
            self.insert_blank_at(pages[0] if name.endswith("before") else pages[-1], name.endswith("after"))
        elif name == "insert_file":
            d = InsertDialog(self.window(), count, pages[0], self.window().other_tabs(self))
            if d.exec():
                self.insert_from(*d.values())
        elif name == "replace_file":
            d = ReplaceDialog(self.window(), pages, self.window().other_tabs(self))
            if d.exec():
                path, src_pages = d.source()
                self.replace_from(pages, path, src_pages)

    def delete_pages_now(self, pages):
        if len(set(pages)) >= self.pdf.page_count:
            self._warn("A PDF needs at least one page, so not every page can be deleted.")
            return
        self.pdf.checkpoint()
        delete_pages(self.pdf.doc, pages)
        self._changed_pages(goto=min(min(pages), self.pdf.page_count - 1))

    def extract(self, pages):
        """The chosen pages as a new, unsaved tab; this document is not changed."""
        self.window().open_new(extract_pages(self.pdf.doc, pages), self.new_name("_part01"), self.pdf.folder or os.path.dirname(self.pdf.path or ""),
                               self.pdf.password)

    def new_name(self, suffix: str) -> str:
        """Name for a document made from this one, like text_merged.pdf (the stem of this one's name plus the suffix)."""
        return os.path.splitext(self.title)[0] + suffix + ".pdf"

    def insert_from(self, src: str, src_pages: list, at: int):
        self.pdf.checkpoint()
        insert_pdf_pages(self.pdf.doc, src, src_pages, at)
        self._changed_pages(list(range(at, at + len(src_pages))), goto=at)

    def insert_blank_at(self, page: int, after: bool):
        at = page + 1 if after else page
        self.pdf.checkpoint()
        insert_blank(self.pdf.doc, at, like_page=page)
        self._changed_pages([at], goto=at)

    def replace_from(self, pages: list, src: str, src_pages: list):
        self.pdf.checkpoint()
        replace_pages(self.pdf.doc, pages, src, src_pages)
        self._changed_pages(pages)

    def move_pages_to(self, order: list, selected: list):
        """Reorder the pages (a permutation, as for move_pages) and select the moved ones."""
        self.pdf.checkpoint()
        move_pages(self.pdf.doc, order)
        self._changed_pages(selected, goto=selected[0])

    def undo(self):
        if self.view.editor is not None:  # typing in a mark: Undo undoes the typing, not an earlier step of the document
            self.view.editor.undo()
        else:
            self._step(self.pdf.undo)

    def redo(self):
        if self.view.editor is not None:
            self.view.editor.redo()
        else:
            self._step(self.pdf.redo)

    def _step(self, step):
        """Undo or redo without losing the place; if what changed is out of sight, go to it."""
        before = _page_marks(self.pdf.doc)
        bars = self.view.horizontalScrollBar(), self.view.verticalScrollBar()
        at = [b.value() for b in bars]
        if not step():
            return
        after = _page_marks(self.pdf.doc)
        self.refresh()
        for bar, value in zip(bars, at):
            bar.setValue(value)
        changed = [i for i in range(max(len(before), len(after))) if before[i:i + 1] != after[i:i + 1]]
        if changed and after and not set(changed) & set(self.view._visible_pages()):
            self.view.goto(min(changed[0], len(after) - 1))


class StartScreen(QWidget):
    """What shows with no file open: the three ways in, and the files opened lately."""

    def __init__(self, window):
        super().__init__()
        self.window_ = window
        column = QVBoxLayout(self)
        column.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        column.addStretch(1)

        def label(text, style=""):
            w = QLabel(text)
            w.setAlignment(Qt.AlignmentFlag.AlignCenter)
            w.setStyleSheet(style)
            column.addWidget(w)
            return w

        self.logo = QLabel()
        self.logo.setPixmap(app_icon().pixmap(72, 72))
        column.addWidget(self.logo, 0, Qt.AlignmentFlag.AlignHCenter)
        label(BRAND, f"font-size: 22pt; font-weight: bold; color: {theme.NAVY};")
        column.addSpacing(16)
        main = QPushButton("Open a PDF…")
        main.setProperty("primary", True)
        main.setMinimumSize(260, 52)
        main.clicked.connect(lambda _=False: window.open_dialog())
        column.addWidget(main, 0, Qt.AlignmentFlag.AlignHCenter)
        label("or drop a file here", f"color: {theme.SLATE};")
        column.addSpacing(8)
        other = QPushButton("Combine files and pictures…")
        other.setMinimumWidth(260)
        other.clicked.connect(lambda _=False: window.combine())
        column.addWidget(other, 0, Qt.AlignmentFlag.AlignHCenter)
        column.addSpacing(16)
        self.recent_title = label("Recent files", f"font-weight: bold; color: {theme.NAVY};")
        self.recent_box = QVBoxLayout()
        column.addLayout(self.recent_box)
        column.addStretch(2)

    def show_recent(self, files):
        while self.recent_box.count():
            old = self.recent_box.takeAt(0).widget()
            old.hide()
            old.deleteLater()
        self.recent_title.setVisible(bool(files))
        for path in files[:START_RECENT]:
            b = QToolButton()
            b.setText(os.path.basename(path).replace("&", "&&"))
            b.setToolTip(path)
            b.clicked.connect(lambda _=False, f=path: self.window_.open_file(f))
            self.recent_box.addWidget(b, 0, Qt.AlignmentFlag.AlignHCenter)

    def texts(self) -> list[str]:
        return [w.text() for w in self.findChildren(QLabel)]


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(BRAND)
        self.setAcceptDrops(True)
        # Ini format on purpose: tests redirect it to a temp folder, and it never touches the registry.
        self._settings = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, "PahinaPDF", "PahinaPDF")
        self.find_bar = FindBar(self)
        self.combine_window = None  # the Combine files window while it is up
        self._arriving: list[str] = []  # pictures handed over one by one, waiting to go in it together
        self.folder_search = None
        self.tabs = QTabWidget()
        self.tabs.setMovable(True)
        self.tabs.setDocumentMode(True)
        self.tabs.currentChanged.connect(lambda _: (self._drop_half_callouts(), self.find_bar.clear(), self._color_close_buttons(), self._sync()))
        central = QWidget()
        column = QVBoxLayout(central)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        self.update_line = QWidget()  # a newer version: one thin line, never a box in the way
        row = QHBoxLayout(self.update_line)
        row.setContentsMargins(8, 3, 8, 3)
        self.update_text, self.update_download, self.update_later = QLabel(), QPushButton("Download"), QPushButton("Later")
        self.update_download.setProperty("primary", True)
        self.update_download.setToolTip("Opens the page with the new setup file. Run it over this copy; your settings stay.")
        self.update_download.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(updatecheck.DOWNLOAD_URL)))
        self.update_later.clicked.connect(self._later)
        for w in (self.update_text, self.update_download, self.update_later):
            row.addWidget(w)
        row.insertStretch(1)
        self.update_line.hide()
        column.addWidget(self.update_line)
        self.start = StartScreen(self)
        column.addWidget(self.start)
        column.addWidget(self.tabs)
        column.addWidget(self.find_bar)
        self.setCentralWidget(central)
        self._keeper = QTimer(self)  # recovery copies of unsaved work, a few seconds after a change
        self._keeper.timeout.connect(self._keep_copies)
        self._keeper.start(4000)
        self._build_menus_and_toolbar()
        self._sync()
        avail = QGuiApplication.primaryScreen().availableGeometry()  # never bigger than a small screen
        self.resize(min(1200, int(avail.width() * .9)), min(800, int(avail.height() * .9)))

    # ---- building -------------------------------------------------------------------------------

    def _act(self, text, slot, shortcut=None, glyph=None, checkable=False, menu=None) -> QAction:
        a = QAction(text, self)
        if glyph:
            a.setIcon(glyph_icon(glyph))
        if shortcut:
            a.setShortcut(shortcut)
        a.setCheckable(checkable)
        a.triggered.connect(slot)
        menu.addAction(a)
        return a

    def _on_tab(self, fn):
        """A slot that runs fn(current tab) if there is one."""
        def run(*_):
            tab = self.current_tab()
            if tab:
                fn(tab)
        return run

    def _build_menus_and_toolbar(self):
        """Five groups, shown once, as the ribbon tabs; what is about the view is on the bottom bar.
        The menu bar is hidden: it only keeps the commands of each group in one list."""
        mb = self.menuBar()
        self.menu_home, self.menu_markup, self.menu_pages, self.menu_convert, self.menu_redact = (
            mb.addMenu(name) for name in ("&Home", "&Mark up and sign", "&Pages", "&Convert", "&Redact"))
        S, K = QKeySequence.StandardKey, QKeySequence
        self._build_tool_actions()

        home = self.menu_home
        self.act_open = self._act("&Open…", self.open_dialog, S.Open, "\uE838", menu=home)
        self.menu_recent = home.addMenu("Open &Recent")
        self.menu_recent.aboutToShow.connect(self._fill_recent)
        self.act_save = self._act("&Save", self._on_tab(self.save), S.Save, "\uE74E", menu=home)
        self.act_save_as = self._act("Save &As…", self._on_tab(self.save_as), S.SaveAs, menu=home)
        self.act_locked = self._act("Save a &locked copy…", self._on_tab(self.save_locked), menu=home)
        self.act_print = self._act("&Print…", self._on_tab(self.print_tab), S.Print, "\uE749", menu=home)
        self.act_close = self._act("&Close", lambda: self.close_tab(self.tabs.currentIndex()), S.Close, menu=home)
        home.addSeparator()
        self.act_undo = self._act("&Undo", self._on_tab(lambda t: t.undo()), S.Undo, "\uE7A7", menu=home)
        self.act_redo = self._act("&Redo", self._on_tab(lambda t: t.redo()), K("Ctrl+Y"), "\uE7A6", menu=home)
        home.addSeparator()
        home.addAction(self.tool_actions["select"])
        home.addAction(self.tool_actions["hand"])
        home.addSeparator()
        self.act_copy = self._act("&Copy text", self._on_tab(lambda t: t.copy_selection()), S.Copy, menu=home)
        self.act_find = self._act("&Find…", self.find_bar.open_bar, S.Find, "\uE721", menu=home)
        self.act_find_next = self._act("Find &next", self.find_bar.next, S.FindNext, menu=home)
        self.act_find_prev = self._act("Find pre&vious", self.find_bar.prev, S.FindPrevious, menu=home)
        self.act_find_folder = self._act("Find in a f&older…", self.open_folder_search, K("Ctrl+Shift+F"), "\uE8B7", menu=home)
        home.addSeparator()
        help_menu = home.addMenu("He&lp")
        self._act("Check for &updates...", lambda: self._check_updates(manual=True), menu=help_menu)
        self.act_auto_update = self._act("Check for updates when the program &starts", self._set_auto_update,
                                         checkable=True, menu=help_menu)
        self.act_auto_update.setChecked(self._settings.value("check_for_updates", True, type=bool))
        self._act("&About Pahina PDF", self.about, menu=help_menu)
        self.act_exit = self._act("E&xit", self.close, K("Ctrl+Q"), menu=home)

        mark = self.menu_markup
        t = self.tool_actions
        for group in (("highlight", "underline", "strikeout", "pen"), ("typewriter", "box", "callout")):
            for kind in group:
                mark.addAction(t[kind])
            mark.addSeparator()
        for a in (self.act_shapes, t["check"], t["cross"], self.act_legend, t["date"], t["note"], self.act_stamps, self.act_signature):
            mark.addAction(a)

        self.page_actions, self.tool_menu_actions = {}, {}
        self._page_menus = []

        def tool_dialog(menu, name, text, glyph, cls, *args):
            a = self.tool_menu_actions[name] = self._act(text, self._on_tab(lambda t: cls(t, *args).exec()), glyph=glyph, menu=menu)
            return a

        def page_action(menu, name, text, glyph=None):
            self.page_actions[name] = self._act(text, self._on_tab(lambda t, n=name: t.page_action(n, t.thumbs.selected())),
                                                glyph=glyph, menu=menu)

        def submenu(menu, text, short, glyph):
            sub = menu.addMenu(text)
            sub.menuAction().setIcon(glyph_icon(glyph))
            sub.menuAction().setIconText(short)
            self._page_menus.append(sub.menuAction())
            return sub

        pm = self.menu_pages
        self.act_merge = self._act("&Combine files…", lambda: self.combine(), glyph="\uE8F4", menu=pm)
        self.act_split = self._act("&Split this file…", self._on_tab(self.split_tab), glyph="\uE8C6", menu=pm)
        insert = submenu(pm, "&Insert", "Insert", "\uE710")
        page_action(insert, "insert_file", "&Insert pages from a file…")
        page_action(insert, "insert_blank_before", "Insert a blank page &before")
        page_action(insert, "insert_blank_after", "Insert a blank page &after")
        page_action(pm, "replace_file", "&Replace pages with pages from a file…", "\uE8AB")
        page_action(pm, "extract", "&Extract selected pages to a new file…", "\uE8A7")
        delete = submenu(pm, "&Delete", "Delete", "\uE74D")
        page_action(delete, "delete", "&Delete selected pages")
        page_action(delete, "delete_by_number", "Delete pages by &number…")
        rotate = submenu(pm, "R&otate pages", "Rotate pages", "\uE7AD")
        for label, prefix in (("Rotate &selected pages", "rotate_"), ("Rotate &all pages", "rotate_all_")):
            sub = rotate.addMenu(label)
            for name, text in (("left", "Left"), ("right", "Right"), ("180", "180°")):
                page_action(sub, prefix + name, text)
        tool_dialog(pm, "watermark", "&Watermark…", "\uE790", WatermarkDialog)
        tool_dialog(pm, "page_numbers", "Page &numbers…", "\uE8EF", PageNumbersDialog)

        cm = self.menu_convert
        self.tool_menu_actions["pictures"] = self._act("&Pictures to PDF…", lambda: self.combine(), glyph="\uE8B9", menu=cm)
        self.tool_menu_actions["from_word"] = self._act("W&ord to PDF…", lambda: self.make_pdf_from_word(), glyph="\uE8A5", menu=cm)
        cm.addSeparator()
        for kind, text, glyph in (("word", "PDF to &Word", "\uE8E5"), ("excel", "PDF to &Excel", "\uE80A"),
                                  ("images", "PDF to P&ictures", "\uEB9F"), ("text", "PDF to &Text", "\uE8C4")):
            tool_dialog(cm, "convert_" + kind, text + "…", glyph, ConvertDialog, kind)
        cm.addSeparator()
        tool_dialog(cm, "ocr", "Make &searchable (OCR)…", "\uE8FE", OcrDialog)
        tool_dialog(cm, "compress", "&Compress…", "\uE73F", CompressDialog)

        rm = self.menu_redact
        rm.addAction(t["redact"])
        tool_dialog(rm, "mark_text", "&Mark text…", "\uE8C1", RedactTextDialog)
        self.act_redact_sel = self._act("&Redact selected text", self._on_tab(lambda t: t.redact_selection()), glyph="\uE75C", menu=rm)
        rm.addSeparator()
        rm.addAction(self.act_apply_redactions)

        for action, short in ((self.act_open, "Open"), (self.act_print, "Print"), (self.act_find, "Find"),
                              (self.act_find_folder, "Find in a folder"), (self.act_merge, "Combine files"), (self.act_split, "Split"),
                              (self.page_actions["replace_file"], "Replace"), (self.page_actions["extract"], "Extract"),
                              (self.tool_menu_actions["mark_text"], "Mark text"), (self.act_redact_sel, "Redact selected text"),
                              (self.tool_menu_actions["ocr"], "Make searchable (OCR)")):
            action.setIconText(short)

        self._build_ribbon()
        self._build_bottom_bar()
        self.mark_bar = MarkBar(settings=self._settings)
        self.mark_bar.setObjectName("markBar")
        self.mark_bar.changed.connect(self._mark_style_changed)
        self.mark_bar.tick_picked.connect(self._tick_picked)
        self.mark_bar.setParent(self)  # laid over the ribbon (or the top of the page): no row of its own, so the page never jumps
        self.ribbon.currentChanged.connect(lambda _: self._place_mark_bar())
        self.ribbon.installEventFilter(self)
        self.mark_bar.installEventFilter(self)
        self.tabs.installEventFilter(self)  # the update line pushes the file names down
        for bar in [self.mark_bar] + [self.ribbon.widget(i) for i in range(self.ribbon.count())]:
            arrow = bar.findChild(QToolButton, "qt_toolbar_ext_button")  # Qt's own is a speck under this style
            arrow.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
            arrow.setText("»")

    def _place_mark_bar(self):
        """Colour, size and line choices: right of the current tab's buttons when they all fit there, else in the
        empty row right of the tab names (without their captions if need be), else, in a narrow window, as a one-row
        strip over the top of the page, under the file names. Never a row of their own, so the page never jumps."""
        bar, page, width = self.mark_bar, self.ribbon.currentWidget(), self.ribbon.width()
        captions = [(label, label.property("caption") or label.text()) for label in bar.findChildren(QLabel)]
        room_taken = bar.sizeHint().width() + sum(
            label.fontMetrics().horizontalAdvance(text) for label, text in captions if not label.text())
        bare = room_taken - sum(label.fontMetrics().horizontalAdvance(text) for label, text in captions)
        x, tabs = page.sizeHint().width(), self.ribbon.tabBar().sizeHint().width()
        corner = self.ribbon.mapTo(self, self.ribbon.rect().topLeft())
        if room_taken <= width - x:
            y = page.mapTo(self.ribbon, page.rect().topLeft()).y()
            short, area = False, (corner.x() + x, corner.y() + y, width - x, page.height())
        elif bare <= width - tabs:
            short, area = room_taken > width - tabs, (corner.x() + tabs, corner.y(), width - tabs, self.ribbon.tabBar().height())
        else:
            short = room_taken > self.width()
            files = self.tabs.tabBar()  # its bottom edge is below the ribbon and, when shown, the update line
            area = (0, files.mapTo(self, files.rect().topLeft()).y() + files.height(), self.width(), bar.sizeHint().height())
        bar.setAutoFillBackground(True)  # it may lie over the page
        for label, text in captions:
            label.setProperty("caption", text)
            label.setText("" if short else text)
        bar.setFixedHeight(area[3])  # the bar's own layout would keep it taller than the tab row
        bar.setGeometry(*area)
        bar.raise_()

    def eventFilter(self, watched, event):
        if watched in (getattr(self, "ribbon", None), getattr(self, "mark_bar", None), getattr(self, "tabs", None)) and event.type() in (QEvent.Type.Resize, QEvent.Type.Move, QEvent.Type.Show, QEvent.Type.LayoutRequest):
            QTimer.singleShot(0, self._place_mark_bar)  # after the buttons have their own places
        return super().eventFilter(watched, event)

    def _build_tool_actions(self):
        self.tool_group, self.tool_actions = QActionGroup(self), {}

        def tool(kind, text, tip, glyph, make, keep=True):
            a = QAction(glyph_icon(glyph), text, self)
            a.setToolTip(tip)
            a.setCheckable(True)
            a.triggered.connect(lambda _=False: self.use_tool(kind, make, keep))
            self.tool_group.addAction(a)
            self.tool_actions[kind] = a

        tool("select", "Select", "Select: click a mark to move, resize or edit it; drag over text, then Ctrl+C to copy", "\uE8B0", SelectTool)
        tool("hand", "Hand", "Hand: drag to scroll", "\uE7C9", HandTool)
        for kind, text, tip, glyph in (("highlight", "Highlight", "Highlight: drag over text (on a scan, drag a box). Esc stops", "\uE7E6"),
                                       ("underline", "Underline", "Underline: drag over text. Esc stops", "\uE8DC"),
                                       ("strikeout", "Strikeout", "Strikeout: drag over text. Esc stops", "\uEDE0")):
            tool(kind, text, tip, glyph, lambda tab, k=kind: MarkupTool(tab, k))
        tool("pen", "Pen", "Pen: draw freely. Esc stops", "\uED63", PenTool)
        tool("typewriter", "Type text", "Type text: click and type", "\uE8D2", TypewriterTool)
        tool("box", "Text box", "Text box: drag a box, then type", "\uE8A1", BoxTool)
        tool("callout", "Callout", "Callout: drag a box, click what it points at, then type", "\uE8BD", CalloutTool)
        tool("check", "Tick mark", "Tick mark: click to place one; pick which, its size and meaning above. Esc stops", "\uE73E", CheckTool)
        tool("cross", "Cross", "Cross: click to place one. Esc stops", "\uE711", CrossTool)
        tool("date", "Date", "Today's date", "\uE787", DateTool)
        tool("note", "Sticky note", "Sticky note: click, then type what it says", "\uE70B", NoteTool)
        tool("redact", "Mark an area", "Redact: drag over what to hide (nothing is removed until you apply)", "\uE8A8", RedactTool)

        self.shape_menu = QMenu(self)
        for name, label in (("rect", "Rectangle"), ("ellipse", "Circle"), ("line", "Line"), ("arrow", "Arrow"), ("cloud", "Cloud")):
            self.shape_menu.addAction(label, lambda n=name: self.use_tool("shape", lambda tab: ShapeTool(tab, n), keep=False))
        self.act_shapes = self._menu_button("Shapes", "Shapes: rectangle, circle, line, arrow, cloud", "\uE739", self.shape_menu)
        self.stamp_menu = StampMenu(self._settings, lambda s: self.use_tool("stamp", lambda tab: StampTool(tab, s), keep=False), self)
        self.act_stamps = self._menu_button("Stamps", "Stamps", "\uE7C1", self.stamp_menu)
        self.signature_menu = SignatureMenu(self._settings, lambda path: self.use_tool("signature", lambda tab: SignatureTool(tab, path), keep=False),
                                            self._signatures_changed, self)
        self.act_signature = self._menu_button("Signature", "Signature: from a picture, drawn or typed", "\uEE56", self.signature_menu)
        self.act_legend = QAction(glyph_icon("\uE8FD"), "Tick mark legend", self)
        self.act_legend.setToolTip("Legend: list the tick marks used in this file, with their meanings, on this page")
        self.act_legend.triggered.connect(self.place_legend)
        self.act_apply_redactions = QAction(glyph_icon("\uE73D"), "Apply redactions", self)
        self.act_apply_redactions.setToolTip("Apply redactions: remove what the redaction marks cover, for good")
        self.act_apply_redactions.triggered.connect(self.apply_redactions)

    def _menu_button(self, text, tip, glyph, menu) -> QAction:
        a = QAction(glyph_icon(glyph), text, self)
        a.setToolTip(tip)
        a.setCheckable(True)
        a.setMenu(menu)
        return a

    def _build_ribbon(self):
        self.ribbon = QTabWidget()
        self.ribbon.setObjectName("ribbon")
        self.ribbon.setDocumentMode(True)
        self.ribbon.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        home = [self.act_open, self.act_save, self.act_print, None, self.act_undo, self.act_redo, None, self.tool_actions["select"],
                self.tool_actions["hand"], None, self.act_find, self.act_find_folder]
        more = QMenu(self)  # the Home commands without a button of their own
        more.addActions([a for a in self.menu_home.actions() if a.isSeparator() or a not in home])
        home += [None, self._menu_button("More", "More: recent files, save as, locked copy, close, help, exit", "\uE712", more)]
        home[-1].setCheckable(False)
        for menu in (self.menu_home, self.menu_markup, self.menu_pages, self.menu_convert, self.menu_redact):
            page = QToolBar()
            page.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            for a in home if menu is self.menu_home else menu.actions():
                if a is None or a.isSeparator():
                    page.addSeparator()
                    continue
                page.addAction(a)
                if a.menu() is not None:
                    page.widgetForAction(a).setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            self.ribbon.addTab(page, menu.title())  # the & gives Alt+letter
        holder = QToolBar("Ribbon")
        holder.setObjectName("ribbonHolder")
        holder.setMovable(False)
        holder.toggleViewAction().setEnabled(False)  # right-click must not be able to hide the commands
        holder.addWidget(self.ribbon)
        self.addToolBar(holder)
        self.menuBar().hide()
        # a hidden menu bar and a tab that is not in front fire no shortcuts: the window holds them itself
        todo = [a for m in self.menuBar().actions() for a in m.menu().actions()]
        while todo:
            a = todo.pop()
            if a.menu() is not None:
                todo += a.menu().actions()
            elif not a.shortcut().isEmpty():
                self.addAction(a)

    def _build_bottom_bar(self):
        """Page, zoom and view: always there, once."""
        def view(text, slot, shortcut=None, glyph=None, checkable=False):
            a = QAction(text, self)
            if glyph:
                a.setIcon(glyph_icon(glyph))
            if shortcut:
                a.setShortcut(shortcut)
            a.setCheckable(checkable)
            a.triggered.connect(slot)
            self.addAction(a)  # so the shortcut works from anywhere in the window
            self.bottom_actions.append(a)
            return a

        S, K = QKeySequence.StandardKey, QKeySequence
        self.bottom_actions = []
        self.act_thumbs = view("&Thumbnails", self._toggle_thumbs, K("F4"), "\uE8A9", checkable=True)
        self.act_thumbs.setChecked(True)
        self.act_first = view("&First page", self._on_tab(lambda t: t.view.goto(0)), K("Home"))
        self.act_prev = view("&Previous page", self._on_tab(lambda t: t.view.goto(t.view.current_page() - 1)), K("PgUp"), "\uE76B")
        self.act_next = view("&Next page", self._on_tab(lambda t: t.view.goto(t.view.current_page() + 1)), K("PgDown"), "\uE76C")
        self.act_last = view("&Last page", self._on_tab(lambda t: t.view.goto(t.view.page_count - 1)), K("End"))
        self.act_zoom_out = view("Zoom &out", self._on_tab(lambda t: t.view.zoom_by(0.8)), S.ZoomOut, "\uE71F")
        self.act_zoom_in = view("Zoom &in", self._on_tab(lambda t: t.view.zoom_by(1.25)), S.ZoomIn, "\uE8A3")
        self.fit_actions = [view(text, self._on_tab(lambda t, m=mode: t.view.zoom_mode(m)), K(key))
                            for text, mode, key in (("Fit page", "page", "Ctrl+0"), ("Fit width", "width", "Ctrl+2"),
                                                    ("&Actual size", "actual", "Ctrl+1"))]
        group = QActionGroup(self)
        self.layout_actions = {}
        for name, text in (("single", "&Single page"), ("continuous", "&Continuous"), ("two", "&Two pages")):
            a = self.layout_actions[name] = view(text, self._on_tab(lambda t, n=name: t.view.set_layout(n)), checkable=True)
            group.addAction(a)
        self.layout_actions["continuous"].setChecked(True)
        left = view("Turn view left", self._on_tab(lambda t: t.view.rotate_view(-90)), K("Ctrl+Shift+-"))
        left.setIconText("⟲")
        self.act_rotate_view = view("Turn view right", self._on_tab(lambda t: t.view.rotate_view(90)), K("Ctrl+Shift++"))
        self.act_rotate_view.setIconText("⟳")

        bar = self.statusBar()
        self.page_controls = []  # hidden while no file is open

        def add(widget):
            self.page_controls.append(widget)
            bar.addPermanentWidget(widget)

        def button(action):
            b = QToolButton()
            b.setDefaultAction(action)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            add(b)

        self.act_back = QAction("Back", self)
        self.act_back.setShortcut(QKeySequence("Alt+Left"))
        self.act_back.setToolTip("Back to where you were before the link or bookmark (Alt+Left)")
        self.act_back.triggered.connect(self._on_tab(lambda t: t.back()))
        self.addAction(self.act_back)
        self.back_button = QToolButton()
        self.back_button.setDefaultAction(self.act_back)
        self.back_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        bar.addPermanentWidget(self.back_button)
        self.back_button.hide()
        button(self.act_thumbs)
        button(self.act_prev)
        self.page_box = QSpinBox()  # type a page number and press Enter to go there
        self.page_box.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)  # the arrows are beside it
        self.page_box.setFixedWidth(56)
        self.page_box.setMinimum(1)
        self.page_box.setKeyboardTracking(False)
        self.page_box.setToolTip("Page number")
        self.page_box.valueChanged.connect(lambda n: self._on_tab(lambda t: t.view.goto(n - 1))())
        add(self.page_box)
        self.page_total = QLabel(" / 0 ")
        add(self.page_total)
        button(self.act_next)
        button(self.act_zoom_out)
        self.zoom_box = QComboBox()
        self.zoom_box.setEditable(True)
        self.zoom_box.addItems(ZOOMS)
        self.zoom_box.setMinimumWidth(96)
        self.zoom_box.lineEdit().editingFinished.connect(self._zoom_typed)
        self.zoom_box.activated.connect(lambda _: self._zoom_typed())
        add(self.zoom_box)
        button(self.act_zoom_in)
        button(self.fit_actions[0])
        more = QMenu(self)
        for a in (*self.layout_actions.values(), None, self.fit_actions[2], None, self.act_first, self.act_last):
            more.addSeparator() if a is None else more.addAction(a)
        layout = self.layout_button = QToolButton()
        layout.setText("Layout ▾")
        layout.setToolTip("Page layout, actual size, first and last page")
        layout.setMenu(more)
        layout.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        layout.setStyleSheet("QToolButton::menu-indicator { image: none; }")
        layout.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        add(layout)
        button(left)
        button(self.act_rotate_view)
        self.footer = QLabel(f" {BRAND} ")
        bar.addPermanentWidget(self.footer)

    def use_tool(self, kind, make, keep=True):
        """Switch the current tab to a tool. Tools with no settings are made once per tab and kept."""
        tab = self.current_tab()
        if tab is None:
            return
        if kind in ("highlight", "underline", "strikeout") and tab.mark_up(kind):  # text was selected first: mark it, keep the pointer
            self._sync_tool()
            return
        if keep:
            tool = tab.tools.get(kind) or tab.tools.setdefault(kind, make(tab))
        else:
            tool = make(tab)
        tab.view.set_tool(tool)
        tab.view.setFocus()  # so Esc (and Delete) go to the page, not the button just clicked
        self._sync_tool()

    def _drop_half_callouts(self):
        """A callout waiting for its click is forgotten when another file's tab is shown."""
        for i in range(self.tabs.count()):
            tab = self.tabs.widget(i)
            if tab is not self.current_tab() and isinstance(tab, DocTab) and isinstance(tab.view.tool, CalloutTool):
                tab.view.tool.cancel()

    def _sync_tool(self):
        self._sync_mark_bar()
        tab = self.current_tab()
        kind = getattr(tab.view.tool, "kind", "hand") if tab else None
        for k, a in self.tool_actions.items():
            a.setChecked(k == kind)
            a.setEnabled(tab is not None)
        self.act_shapes.setChecked(kind == "shape")
        self.act_stamps.setChecked(kind == "stamp")
        self.act_signature.setChecked(kind == "signature")
        for a in (self.act_shapes, self.act_stamps, self.act_signature, self.act_apply_redactions, self.act_legend):
            a.setEnabled(tab is not None)

    def _signatures_changed(self):
        """A signature that was deleted must not stay ready to be placed."""
        for i in range(self.tabs.count()):
            tab = self.tabs.widget(i)
            if getattr(tab.view.tool, "kind", None) == "signature" and not os.path.exists(tab.view.tool.stamp):
                tab.view.set_tool(tab.select_tool)
        self._sync_tool()

    def _sync_mark_bar(self):
        """Show the selected mark in the bar (or, with none selected, what new marks will get)."""
        tab = self.current_tab()
        tool = tab.view.tool if tab else None
        kind = getattr(tool, "kind", None)
        context = {"typewriter": "text", "date": "text", "box": "box", "callout": "box", "pen": "pen", "check": "tick", "cross": "tick",
                   "highlight": "highlight", "underline": "underline", "strikeout": "strikeout"}.get(kind)
        if kind == "shape":
            context = "line" if tool.shape in ("line", "arrow") else "shape"
        self.mark_bar.set_context(context)
        if context == "tick":
            self.mark_bar.show_tick(tool.symbol)
        self.mark_bar.show_style(tool.selected_style() if isinstance(tool, SelectTool) else None)

    def _mark_style_changed(self, changed: dict):
        tab = self.current_tab()
        tool = tab.view.tool if tab else None
        if tab is not None and tab.view.editor is not None:  # a text is being typed: the change is for it, and goes into the mark with the text
            tab.view.editor.restyle(**{k: v for k, v in changed.items() if k != "see_through"})
        elif hasattr(tool, "apply_style"):
            tool.apply_style(**changed)

    def _tick_picked(self, symbol: str):
        """Another tick was chosen in the bar: the cross has its own button, the rest belong to the check button."""
        tab = self.current_tab()
        if tab is None:
            return
        if symbol == "✗":
            self.use_tool("cross", CrossTool)
        else:
            tab.tools.setdefault("check", CheckTool(tab)).symbol = symbol
            self.use_tool("check", CheckTool)

    def place_legend(self):
        tab = self.current_tab()
        if tab is None:
            return
        entries = [(symbol, color, self.mark_bar.meaning_for(symbol) or meaning) for symbol, color, meaning in ticks_used(tab.pdf.doc)]
        if not entries:
            QMessageBox.information(self, APP, "No tick marks in this file yet. Place some with the Tick mark button, then the legend can list them.")
            return
        page = tab.view.current_page()
        tab.pdf.checkpoint()
        xref = add_legend(tab.pdf.doc, page, (36, 36), entries).xref
        tab.refresh()
        tab.select_mark(page, xref)

    def apply_redactions(self):
        tab = self.current_tab()
        if tab is None:
            return
        if not tab.has_redaction_marks():
            QMessageBox.information(self, APP, "There are no redaction marks to apply. Use Redact to mark what to hide.")
            return
        if QMessageBox.question(self, APP, "Apply the redactions? The marked text and pictures are removed for good. This cannot be undone.",
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self._apply_now(tab)

    def _apply_now(self, tab):
        """Apply, then look for the words that were under the boxes everywhere else in the file."""
        report = tab.apply_redactions()
        self._sync()
        if report is None:
            return
        findings = find_hidden(tab.pdf.doc, report.terms)
        if findings:
            HiddenWordsDialog(self, tab, report, findings).exec()
            self._sync()
        elif report.picture:
            self._say(PICTURE)
        else:
            self.statusBar().showMessage("Redactions applied." + (" The words were not found anywhere else in the file." if report.terms else ""), 10000)

    # ---- tabs and files -------------------------------------------------------------------------

    def current_tab(self) -> DocTab | None:
        return self.tabs.currentWidget()

    def open_dialog(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Open", "", PICK_COMBINE + ";;All files (*)")
        self.open_paths(files)

    def open_paths(self, paths):
        """Files chosen or dropped together. PDFs open as tabs; if there is a picture among them, all go in one Combine list."""
        if any(is_picture(p) for p in paths):
            self.combine(paths)
        else:
            for p in paths:
                self.open_file(p)

    def combine(self, paths=()):
        """The Combine files window with these files in it (added to the one already up, if there is one)."""
        if self.combine_window is not None:
            self.combine_window.add_files(paths)
            return
        d = self.combine_window = CombineDialog(self, self.other_tabs(None))
        try:
            d.add_files(paths)
            if d.exec() and d.merged is not None:
                self.open_new(d.merged, d.merged_name, d.merged_folder)
        finally:
            self.combine_window = None
            d.deleteLater()

    def _combine_arriving(self):
        paths, self._arriving = self._arriving, []
        self.combine(paths)

    def open_file(self, path, page: int | None = None) -> DocTab | None:
        path = str(Path(path))
        if is_picture(path):  # not a tab: several may be handed over one after another, so wait for them all
            if not self._arriving:
                QTimer.singleShot(0, self._combine_arriving)
            self._arriving.append(path)
            return None
        for i in range(self.tabs.count()):
            if os.path.normcase(self.tabs.widget(i).pdf.path or "") == os.path.normcase(path):
                self.tabs.setCurrentIndex(i)
                if page is not None:
                    self.tabs.widget(i).view.goto(page)
                return self.tabs.widget(i)
        pdf = self._open_pdf(path)
        if pdf is None:
            return None
        tab = self._add_tab(pdf)
        self.tabs.setTabToolTip(self.tabs.currentIndex(), path)
        self._add_recent(path)
        self._restore_zoom(tab, path)
        tab.view.goto(page if page is not None else self._settings.value(self._page_key(path), 0, type=int), emit=False)
        self._sync()
        return tab

    def _add_tab(self, pdf: PdfDoc) -> DocTab:
        tab = DocTab(pdf)
        tab.mark_bar = self.mark_bar
        tab.changed.connect(self._sync)
        tab.toolChanged.connect(self._sync_tool)
        tab.selectionChanged.connect(self._sync_mark_bar)
        tab.historyChanged.connect(self._sync_back)
        tab.changed.connect(self.find_bar.clear)  # the matches may no longer be where they were
        tab.view.pageChanged.connect(lambda _: self._sync_page())
        tab.view.zoomChanged.connect(lambda _: self._sync_zoom())
        tab.side.setVisible(self.act_thumbs.isChecked())
        index = self.tabs.addTab(tab, tab.title)
        self._add_close_button(tab)
        self.tabs.setCurrentIndex(index)
        return tab

    def open_new(self, doc: pymupdf.Document, name: str, folder: str | None = None, password: str | None = None) -> DocTab:
        """A document a tool made, as a new unsaved tab with no file: Save asks where, closing asks whether."""
        tab = self._add_tab(PdfDoc.new(doc, name, folder, password))
        self._sync()
        return tab

    def other_tabs(self, tab) -> list:
        """The open tabs but `tab`, for tools that take pages from an open file."""
        return [self.tabs.widget(i) for i in range(self.tabs.count()) if self.tabs.widget(i) is not tab]

    def split_tab(self, tab):
        d = SplitDialog(self, tab.pdf)
        if d.exec():
            for name, doc in d.parts:
                self.open_new(doc, name, tab.pdf.folder or os.path.dirname(tab.pdf.path or ""), tab.pdf.password)

    def _open_pdf(self, path) -> PdfDoc | None:
        password, tries = None, 0
        while True:
            try:
                return PdfDoc.open(path, password)
            except (NeedsPassword, WrongPassword) as e:
                if tries == PASSWORD_TRIES:
                    QMessageBox.warning(self, APP, "That password was not accepted. The file was not opened.")
                    return None
                tries += 1
                password, ok = QInputDialog.getText(self, APP, str(e), QLineEdit.EchoMode.Password)
                if not ok:
                    return None
            except PdfError as e:
                QMessageBox.warning(self, APP, str(e))
                return None

    def _add_close_button(self, tab):
        """A close button per tab: the built-in one cannot be coloured to show on both the navy and the white tabs."""
        btn = QToolButton()
        btn.setAutoRaise(True)
        btn.setToolTip("Close")
        btn.clicked.connect(lambda: self.close_tab(self.tabs.indexOf(tab)))
        self.tabs.tabBar().setTabButton(self.tabs.indexOf(tab), QTabBar.ButtonPosition.RightSide, btn)
        self._color_close_buttons()

    def _color_close_buttons(self):
        for i in range(self.tabs.count()):
            btn = self.tabs.tabBar().tabButton(i, QTabBar.ButtonPosition.RightSide)
            if btn:
                btn.setIcon(theme.line_icon("x", theme.WHITE if i == self.tabs.currentIndex() else theme.NAVY))
                btn.setStyleSheet(f"QToolButton {{ border: none; background: transparent; "
                                  f"color: {theme.WHITE if i == self.tabs.currentIndex() else theme.NAVY}; }}"
                                  f"QToolButton:hover {{ background: {theme.RED}; color: {theme.WHITE}; }}")

    def _ask_close(self, tab):
        """Save, Discard or Cancel for a changed file."""
        n = tab.redaction_marks()
        return QMessageBox.question(
            self, APP, f"Save changes to {tab.title} before closing?" + (f"\n\n{_marked(n)}" if n else ""),
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel)

    def _forget_copy(self, tab):
        recovery.drop(tab.recovery_id)
        tab.kept_rev = None

    def _keep_copies(self):
        """Every few seconds: a recovery copy of each changed file. Not while a question is open: after Apply
        redactions the words found elsewhere are still in the document until that window is answered."""
        if QApplication.activeModalWidget() is not None:
            return
        for i in range(self.tabs.count()):
            tab = self.tabs.widget(i)
            if not tab.pdf.modified:
                if tab.kept_rev is not None:
                    self._forget_copy(tab)
            elif tab.pdf._rev != tab.kept_rev:
                try:
                    recovery.write(tab.recovery_id, tab.pdf)
                    tab.kept_rev = tab.pdf._rev
                except Exception:  # a full disk or a damaged file must not stop the work; tried again next time
                    pass

    def offer_recovery(self):
        """At start: work that was not saved when the app or the computer stopped."""
        found = recovery.left_over()
        if not found:
            return
        names = "\n".join(recovery.title(meta) for _, meta in found)
        answer = self._ask("Pahina closed before these were saved.", names, ["Open them", "Delete them"])
        for key, meta in found:
            if answer == "Delete them":
                recovery.drop(key)
            elif answer == "Open them":
                pdf = self._open_pdf(str(recovery.folder() / (key + ".pdf")))
                if pdf is not None:
                    tab = self._add_tab(recovery.restore(pdf, meta))
                    tab.recovery_id, tab.kept_rev = key, tab.pdf._rev
        self._sync()

    def _remove_tab(self, tab):
        self._forget_copy(tab)
        if tab.pdf.path:
            self._settings.setValue(self._page_key(tab.pdf.path), tab.view.current_page())
            self._settings.setValue(self._zoom_key(tab.pdf.path), f"{tab.view.mode or ''}|{tab.view.zoom}")
            self._settings.sync()
        self.tabs.removeTab(self.tabs.indexOf(tab))
        tab.deleteLater()
        self._sync()

    def close_tab(self, index: int) -> bool:
        tab = self.tabs.widget(index)
        if tab is None:
            return True
        tab.view.close_editor()  # what is being typed becomes part of the document first, so it is asked about and saved
        if tab.pdf.modified:
            answer = self._ask_close(tab)
            if answer == QMessageBox.StandardButton.Cancel or (
                    answer == QMessageBox.StandardButton.Save and not self.save(tab)):
                return False
        elif not self._close_unchanged(tab):
            return False
        self._remove_tab(tab)
        return True

    def closeEvent(self, e):
        """Ask about every changed file first: Cancel on any of them leaves all of them open."""
        tabs = [self.tabs.widget(i) for i in reversed(range(self.tabs.count()))]
        to_save = []
        for tab in tabs:
            tab.view.close_editor()
            if not tab.pdf.modified:
                if tab.has_redaction_marks():
                    self.tabs.setCurrentWidget(tab)
                    if not self._close_unchanged(tab):
                        e.ignore()
                        return
                continue
            self.tabs.setCurrentWidget(tab)
            answer = self._ask_close(tab)
            if answer == QMessageBox.StandardButton.Cancel:
                e.ignore()
                return
            if answer == QMessageBox.StandardButton.Save:
                to_save.append(tab)
        for tab in to_save:
            if not self.save(tab):
                e.ignore()
                return
        current = self.current_tab()  # what was open comes back next time
        self._settings.setValue("session", [t.pdf.path for t in reversed(tabs) if t.pdf.path])
        self._settings.setValue("session_current", current.pdf.path if current and current.pdf.path else "")
        for tab in tabs:
            self._remove_tab(tab)
        e.accept()

    def _ask(self, text, detail, buttons):
        """A question with its own button names; the first is the main one. Returns the name pressed, or "Cancel"."""
        box = QMessageBox(QMessageBox.Icon.Warning, APP, text, parent=self)
        box.setInformativeText(detail)
        made = [box.addButton(name, QMessageBox.ButtonRole.AcceptRole) for name in buttons]
        box.setEscapeButton(box.addButton(QMessageBox.StandardButton.Cancel))
        box.setDefaultButton(made[0])
        box.exec()
        return box.clickedButton().text() if box.clickedButton() in made else "Cancel"

    def _marks_choice(self, tab, verb="save"):
        """Before the file leaves the screen: boxes that are not applied hide nothing.
        Returns "none" (no boxes), "applied", "keep" (go on with the text in it) or "cancel"."""
        n = tab.redaction_marks()
        if not n:
            return "none"
        answer = self._ask(_marked(n), "Applying removes it for good and cannot be undone.",
                           [f"Apply and {verb}", "Continue without applying"])
        if answer == "Cancel":
            return "cancel"
        if answer == "Continue without applying":
            return "keep"
        self._apply_now(tab)
        return "applied"

    def _close_unchanged(self, tab) -> bool:
        """Closing a file that has nothing new to save but still has boxes on it."""
        choice = self._marks_choice(tab)
        return self.save(tab) if choice == "applied" else choice != "cancel"

    def print_tab(self, tab):
        tab.view.close_editor()
        if self._marks_choice(tab, "print") != "cancel":
            PrintDialog(tab).exec()

    def save(self, tab=None) -> bool:
        tab = tab or self.current_tab()
        if tab is None:
            return False
        tab.view.close_editor()  # what is being typed is saved too
        return self._marks_choice(tab) != "cancel" and self._save(tab)

    def save_as(self, tab=None) -> bool:
        tab = tab or self.current_tab()
        if tab is None:
            return False
        tab.view.close_editor()
        return self._marks_choice(tab) != "cancel" and self._save_as(tab)

    def _changed_choice(self, tab):
        return self._ask(f"{tab.title} was changed by something else since you opened or saved it.",
                         "Replacing it loses those other changes.", ["Save as a new file", "Replace it anyway"])

    def _save(self, tab) -> bool:
        if not tab.pdf.path or tab.pdf.redacted or tab.pdf.damaged:  # no file yet, or the original must stay as it was
            return self._save_as(tab)
        if tab.pdf.changed_on_disk():
            answer = self._changed_choice(tab)
            if answer != "Replace it anyway":
                return answer == "Save as a new file" and self._save_as(tab, copy=True)
        try:
            tab.pdf.save()
        except SaveError as e:
            QMessageBox.warning(self, APP, str(e))
            return False
        self._forget_copy(tab)
        self._sync()
        return True

    def _save_as(self, tab, copy=False) -> bool:
        suggest = tab.pdf.path or (unique_path(os.path.join(tab.pdf.folder or "", tab.pdf.name or "")) if tab.pdf.name else "")
        tag = "redacted" if tab.pdf.redacted else "repaired" if tab.pdf.damaged else "copy" if copy else None
        if suggest and tag:
            suggest = unique_path(f"{os.path.splitext(suggest)[0]} ({tag}).pdf")
        path, _ = QFileDialog.getSaveFileName(self, "Save As", suggest, "PDF files (*.pdf)")
        if not path:
            return False
        path = path if path.lower().endswith(".pdf") else path + ".pdf"
        same = tab.pdf.path and os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(tab.pdf.path))
        if same and tab.pdf.changed_on_disk():
            answer = self._changed_choice(tab)
            if answer != "Replace it anyway":
                return answer == "Save as a new file" and self._save_as(tab, copy=True)
        try:
            tab.pdf.save(path)
        except SaveError as e:
            QMessageBox.warning(self, APP, str(e))
            return False
        self._forget_copy(tab)
        tab.damage_line.setVisible(tab.pdf.damaged)
        self.tabs.setTabToolTip(self.tabs.indexOf(tab), path)
        self._add_recent(path)
        self._sync()
        return True

    def save_locked(self, tab=None):
        """A separate new file with the marks made part of the page. The open file is not touched."""
        tab = tab or self.current_tab()
        if tab is None:
            return
        tab.view.close_editor()
        choice = self._marks_choice(tab)
        if choice == "cancel":
            return
        name = tab.pdf.path or os.path.join(tab.pdf.folder or "", tab.pdf.name or "document.pdf")
        suggest = unique_path(os.path.splitext(name)[0] + " (locked).pdf")
        path, _ = QFileDialog.getSaveFileName(self, "Save a locked copy", suggest, "PDF files (*.pdf)")
        if not path:
            return
        path = path if path.lower().endswith(".pdf") else path + ".pdf"
        try:
            save_locked_copy(tab.pdf, path, drop_marks=choice == "keep")
        except SaveError as e:
            QMessageBox.warning(self, APP, str(e))
            return
        self._say(f"Locked copy saved: {os.path.basename(path)}\n\nMarks, signatures and form fields are now part of the page. "
                  "This stops casual changes; it does not prove who signed. Your open file was not changed.")

    def make_pdf_from_word(self, path: str | None = None):
        """Word file to PDF with Word (or LibreOffice), saved next to it."""
        if path is None:
            path = QFileDialog.getOpenFileName(self, "Choose a Word file", "", "Word files (*.docx *.doc);;All files (*)")[0]
        if not path:
            return None
        with tempfile.TemporaryDirectory() as tmp:  # Word writes a file; it is read back and the file goes, so nothing is left on disk
            out = os.path.join(tmp, "made.pdf")
            try:
                how = run_in_thread(self, "Making the PDF…", word_to_pdf, path, out)
            except ConvertError as e:  # not reached: run_in_thread shows errors itself
                QMessageBox.warning(self, APP, str(e))
                return None
            if not how:
                return None
            doc = pymupdf.open(stream=Path(out).read_bytes(), filetype="pdf")
        return self.open_new(doc, os.path.splitext(os.path.basename(path))[0] + ".pdf", os.path.dirname(path))

    def open_folder_search(self):
        if self.folder_search is None:
            self.folder_search = FolderSearchDialog(self)
        tab = self.current_tab()
        if tab and tab.pdf.path and not self.folder_search.folder.text():
            self.folder_search.folder.setText(os.path.dirname(tab.pdf.path))
        self.folder_search.show()
        self.folder_search.raise_()
        self.folder_search.term.setFocus()

    # ---- recent files and last page -------------------------------------------------------------

    @staticmethod
    def _page_key(path) -> str:
        return "lastpage/" + hashlib.sha1(os.path.normcase(str(path)).encode()).hexdigest()[:16]

    def _restore_zoom(self, tab, path):
        mode, _, zoom = str(self._settings.value(self._zoom_key(path), "")).partition("|")
        if mode:
            tab.view.zoom_mode(mode)
        elif zoom:
            tab.view.set_zoom(float(zoom))

    def restore_session(self):
        """Open the files that were open when the app was last closed. Ones that are gone are left out."""
        current = self._settings.value("session_current", "")
        for path in self._settings.value("session", [], type=list):
            if path and os.path.exists(path):
                self.open_file(path)
        for i in range(self.tabs.count()):
            if current and os.path.normcase(self.tabs.widget(i).pdf.path or "") == os.path.normcase(current):
                self.tabs.setCurrentIndex(i)

    def _zoom_key(self, path) -> str:
        return self._page_key(path).replace("lastpage/", "zoom/")

    def recent_files(self) -> list[str]:
        return [p for p in self._settings.value("recent", [], type=list) if p]

    def _add_recent(self, path):
        recent = [p for p in self.recent_files() if os.path.normcase(p) != os.path.normcase(path)]
        self._settings.setValue("recent", ([path] + recent)[:RECENT_MAX])
        self._settings.sync()

    def _fill_recent(self):
        self.menu_recent.clear()
        files = self.recent_files()
        for f in files:
            self.menu_recent.addAction(f, lambda f=f: self.open_file(f))
        if not files:
            self.menu_recent.addAction("(none)").setEnabled(False)

    # ---- keeping the screen in step -------------------------------------------------------------

    def _toggle_thumbs(self, shown):
        for i in range(self.tabs.count()):
            self.tabs.widget(i).side.setVisible(shown)

    def _zoom_typed(self):
        tab, text = self.current_tab(), self.zoom_box.currentText().strip().rstrip("%").strip()
        if not tab:
            return
        names = {"fit page": "page", "fit width": "width", "actual size": "actual"}
        if self.zoom_box.currentText().strip().lower() in names:
            tab.view.zoom_mode(names[self.zoom_box.currentText().strip().lower()])
        else:
            try:
                tab.view.set_zoom(float(text) / 100 * tab.view._actual())
            except ValueError:
                self._sync_zoom()
        tab.view.setFocus()

    def _sync(self):
        tab = self.current_tab()
        for i in range(self.tabs.count()):
            t = self.tabs.widget(i)
            self.tabs.setTabText(i, t.title + (" *" if t.pdf.modified else ""))
        self.setWindowTitle(f"{tab.title}{' *' if tab.pdf.modified else ''} - {BRAND}" if tab else BRAND)
        self.start.setVisible(tab is None)
        self.tabs.setVisible(tab is not None)
        self.mark_bar.setVisible(tab is not None)
        for widget in self.page_controls:
            widget.setVisible(tab is not None)
        if tab is None:
            self.start.show_recent(self.recent_files())
        for a in (self.act_save, self.act_save_as, self.act_locked, self.act_close, self.act_print, self.act_zoom_in, self.act_zoom_out, self.act_first,
                  self.act_prev, self.act_next, self.act_last, self.page_box, self.zoom_box, self.act_copy, self.act_find, self.act_find_next,
                  self.act_find_prev, self.act_redact_sel, *self.fit_actions, *self.bottom_actions[-2:], *self._page_menus):
            a.setEnabled(tab is not None)
        self.act_undo.setEnabled(bool(tab and tab.pdf.can_undo))
        self.act_redo.setEnabled(bool(tab and tab.pdf.can_redo))
        if tab:
            self.layout_actions[tab.view.layout_name].setChecked(True)
        self._sync_page()
        self._sync_zoom()
        self._sync_tool()
        self._sync_back()
        for a in list(self.page_actions.values()) + [self.act_split] + [
                a for k, a in self.tool_menu_actions.items() if k not in ("pictures", "from_word")]:
            a.setEnabled(tab is not None)

    def _sync_back(self):
        tab = self.current_tab()
        self.back_button.setVisible(bool(tab and tab.history))

    def _sync_page(self):
        tab = self.current_tab()
        n, cur = (tab.view.page_count, tab.view.current_page() + 1) if tab else (0, 0)
        self.page_total.setText(f" / {n} ")
        self.page_box.blockSignals(True)
        self.page_box.setMaximum(max(n, 1))
        self.page_box.setValue(max(cur, 1))
        self.page_box.blockSignals(False)

    def _sync_zoom(self):
        tab = self.current_tab()
        pct = f"{tab.view.zoom_percent()}%" if tab else ""
        mode = {"page": "Fit page", "width": "Fit width"}.get(tab.view.mode if tab else None)
        self.zoom_box.setCurrentText(mode or pct)

    # ---- drag and drop, about -------------------------------------------------------------------

    def dragEnterEvent(self, e):
        if dropped_files(e.mimeData()):
            e.acceptProposedAction()

    def dropEvent(self, e):
        files = dropped_files(e.mimeData())
        e.acceptProposedAction()
        if any(map(is_picture, files)):  # after the drop is over: a window opened inside it would leave Explorer waiting
            QTimer.singleShot(0, lambda: self.combine(files))
        else:
            self.open_paths(files)

    # ---- update notice ----------------------------------------------------------------------------

    def _set_auto_update(self, on):
        self._settings.setValue("check_for_updates", bool(on))
        self._settings.sync()

    def _check_updates(self, manual=False, now=None):
        """At start: once every 12 hours (the saved answer is used in between), only if the switch is on. A manual check always asks."""
        s, now = self._settings, now or datetime.now(timezone.utc)
        if not manual:
            if not s.value("check_for_updates", True, type=bool):
                return
            if not updatecheck.due(s.value("update_last_check"), now):
                return self._update_result(s.value("update_latest"), manual=False, save=False)
        self._update_fetch = updatecheck.Fetch(self)
        self._update_fetch.done.connect(lambda v: self._update_result(v or None, manual))
        QApplication.instance().aboutToQuit.connect(self._update_fetch.wait)  # never destroy a running thread
        self._update_fetch.start()

    def _update_result(self, latest, manual, save=True):
        s = self._settings
        if latest and save:
            s.setValue("update_last_check", datetime.now(timezone.utc).strftime(updatecheck.STAMP))
            s.setValue("update_latest", latest)
        if not latest:
            if manual:
                self._say("Could not reach the update page. Check your internet connection and try again.")
        elif not updatecheck.is_newer(latest, VERSION):
            if manual:
                self._say(f"You have the newest version ({VERSION}).")
        elif manual or latest != s.value("update_dismissed"):
            self._latest = latest
            self._show_update(latest)
        s.sync()

    def _show_update(self, latest):
        self.update_text.setText(f"{APP} {latest} is available. You have {VERSION}.")
        self.update_line.show()

    def _later(self):
        self._settings.setValue("update_dismissed", self._latest)
        self.update_line.hide()

    def _say(self, text):
        QMessageBox.information(self, APP, text)

    def about(self):
        src = source_folder()
        box = QMessageBox(self)
        box.setWindowTitle(f"About {APP}")
        box.setTextFormat(Qt.TextFormat.RichText)
        box.setText(
            f"<b>{BRAND}</b><br>Version {VERSION}. A free program to read and edit PDF files.<br><br>"
            "This program is free software under the GNU Affero General Public License v3 (AGPL-3.0). "
            "You may copy it, change it and give it to others. Anyone you give it to must be able to get the "
            f"source code.<br><br>Source code: <a href=\"{Path(src).as_uri()}\">{src}</a><br><br>"
            f"<a href=\"{WEBSITE}\">More apps by sojicreates</a>")
        box.exec()

