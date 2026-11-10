"""MainWindow and DocTab: tabs, menus, toolbar, status bar, recent files."""
import hashlib
import os
import sys
import tempfile
from pathlib import Path

import pymupdf
from datetime import datetime, timezone

from PySide6.QtCore import QSettings, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QAction, QActionGroup, QColor, QFont, QGuiApplication, QFontDatabase, QIcon, QKeySequence, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractSpinBox, QApplication, QComboBox, QFileDialog, QInputDialog, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox,
    QSpinBox,
    QHBoxLayout, QSplitter, QTabBar, QTabWidget, QToolBar, QToolButton, QVBoxLayout, QWidget,
)

from pdfcore.edits import apply_redactions, mark_redaction
from pdfcore.pageops import (
    delete_pages, extract_pages, insert_blank, insert_pdf_pages, move_pages, replace_pages, rotate_pages, unique_path,
)
from pdfcore.convert import ConvertError, word_to_pdf
from pdfcore.pagerange import parse_ranges
from pdfcore.document import NeedsPassword, OpenError, PdfDoc, PdfError, SaveError, WrongPassword
from ui import theme, updatecheck
from ui.findbar import FindBar, FolderSearchDialog
from ui.markbar import MarkBar, StampMenu
from ui.printing import PrintDialog
from ui.pagedialogs import InsertDialog, MergeDialog, ReplaceDialog, SplitDialog
from ui.pageview import PageView
from ui.textselect import TextSelectTool
from ui.thumbs import ThumbPanel
from ui.tooldialogs import (
    CompressDialog, ConvertDialog, OcrDialog, PicturesDialog, RedactTextDialog, WatermarkDialog,
)
from ui.worker import run_in_thread
from ui.tools import (
    BoxTool, CalloutTool, CheckTool, CrossTool, DateTool, HandTool, RedactTool, SelectTool, ShapeTool, StampTool,
    TypewriterTool,
)

APP = "Pahina PDF"
VERSION = "1.1.0"
RECENT_MAX = 15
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


class DocTab(QWidget):
    changed = Signal()
    selectionChanged = Signal()  # a mark was selected, changed or let go: the mark bar shows it
    toolChanged = Signal()  # the tab switched tools by itself (a placed mark is now selected)

    def __init__(self, pdf: PdfDoc, parent=None):
        super().__init__(parent)
        self.pdf = pdf
        self.view = PageView()
        self.thumbs = ThumbPanel()
        split = QSplitter(self)
        split.addWidget(self.thumbs)
        split.addWidget(self.view)
        split.setStretchFactor(1, 1)
        split.setCollapsible(1, False)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(split)
        self.view.pageChanged.connect(self.thumbs.set_current)
        self.thumbs.pageClicked.connect(self.view.goto)
        self.thumbs.tab = self
        self.mark_bar = None  # the window gives each tab its MarkBar
        self.tools: dict = {}  # tools kept between uses, by kind
        self.text_tool = TextSelectTool(self)  # the text selection; the Select tool drives it
        self.select_tool = self.tools["select"] = SelectTool(self)  # the default tool
        self.view.set_tool(self.select_tool)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.view.customContextMenuRequested.connect(lambda pos: self.context_menu().exec(self.view.mapToGlobal(pos)))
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
        self.changed.emit()

    def selection_rects(self) -> dict:
        """Displayed rects of the selected words, page -> [Rect]."""
        return self.text_tool.rects()

    def copy_selection(self):
        text = self.text_tool.text()
        if text:
            QApplication.clipboard().setText(text)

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

    def has_redaction_marks(self) -> bool:
        return any(True for page in self.pdf.doc for _ in page.annots(types=[pymupdf.PDF_ANNOT_REDACT]))

    def apply_redactions(self) -> int:
        """Remove for good what the redaction marks cover. Returns the number of pages changed."""
        if not self.has_redaction_marks():
            return 0
        self.pdf.checkpoint()
        n = apply_redactions(self.pdf.doc)
        self.refresh()
        return n

    def context_menu(self) -> QMenu:
        menu = QMenu(self)
        if self.text_tool.text():
            menu.addAction("Copy", self.copy_selection)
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
        elif self.pdf.undo():
            self.refresh()

    def redo(self):
        if self.view.editor is not None:
            self.view.editor.redo()
        elif self.pdf.redo():
            self.refresh()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP)
        self.setAcceptDrops(True)
        # Ini format on purpose: tests redirect it to a temp folder, and it never touches the registry.
        self._settings = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, "PahinaPDF", "PahinaPDF")
        self.find_bar = FindBar(self)
        self.folder_search = None
        self.tabs = QTabWidget()
        self.tabs.setMovable(True)
        self.tabs.setDocumentMode(True)
        self.tabs.currentChanged.connect(lambda _: (self.find_bar.clear(), self._color_close_buttons(), self._sync()))
        central = QWidget()
        column = QVBoxLayout(central)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(self.tabs)
        column.addWidget(self.find_bar)
        self.setCentralWidget(central)
        self.page_label, self.zoom_label = QLabel(), QLabel()
        self.page_edit = QLineEdit()  # type a page number and press Enter to go there
        self.page_edit.setFixedWidth(48)
        self.page_edit.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.page_edit.returnPressed.connect(self._page_typed)
        self.statusBar().addPermanentWidget(self.page_edit)
        self.statusBar().addPermanentWidget(self.page_label)
        self.statusBar().addPermanentWidget(self.zoom_label)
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
        (menu or self.menu_file).addAction(a)
        return a

    def _on_tab(self, fn):
        """A slot that runs fn(current tab) if there is one."""
        def run(*_):
            tab = self.current_tab()
            if tab:
                fn(tab)
        return run

    def _build_menus_and_toolbar(self):
        mb = self.menuBar()
        self.menu_file, self.menu_edit, self.menu_view = mb.addMenu("&File"), mb.addMenu("&Edit"), mb.addMenu("&View")
        self.menu_pages, self.menu_tools, self.menu_help = mb.addMenu("&Pages"), mb.addMenu("&Tools"), mb.addMenu("&Help")
        S, K = QKeySequence.StandardKey, QKeySequence

        self.act_open = self._act("&Open…", self.open_dialog, S.Open, "")
        self.menu_recent = self.menu_file.addMenu("Open &Recent")
        self.menu_recent.aboutToShow.connect(self._fill_recent)
        self.menu_file.addSeparator()
        self.act_save = self._act("&Save", self._on_tab(self.save), S.Save, "")
        self.act_save_as = self._act("Save &As…", self._on_tab(self.save_as), S.SaveAs)
        self.act_close = self._act("&Close", lambda: self.close_tab(self.tabs.currentIndex()), S.Close)
        self.menu_file.addSeparator()
        self.act_print = self._act("&Print…", self._on_tab(lambda t: PrintDialog(t).exec()), S.Print, "\uE749")
        self.menu_file.addSeparator()
        self.act_exit = self._act("E&xit", self.close, K("Ctrl+Q"))

        self.act_undo = self._act("&Undo", self._on_tab(lambda t: t.undo()), S.Undo, "", menu=self.menu_edit)
        self.act_redo = self._act("&Redo", self._on_tab(lambda t: t.redo()), K("Ctrl+Y"), "", menu=self.menu_edit)

        self.menu_edit.addSeparator()
        self.act_copy = self._act("&Copy text", self._on_tab(lambda t: t.copy_selection()), S.Copy, menu=self.menu_edit)
        self.act_find = self._act("&Find…", self.find_bar.open_bar, S.Find, menu=self.menu_edit)
        self.act_find_next = self._act("Find &next", self.find_bar.next, S.FindNext, menu=self.menu_edit)
        self.act_find_prev = self._act("Find pre&vious", self.find_bar.prev, S.FindPrevious, menu=self.menu_edit)
        self.act_redact_sel = self._act("&Redact selected text", self._on_tab(lambda t: t.redact_selection()), menu=self.menu_edit)
        self.act_find_folder = self._act("Find in a f&older…", self.open_folder_search, K("Ctrl+Shift+F"), menu=self.menu_edit)

        v = self.menu_view
        self.act_zoom_in = self._act("Zoom &in", self._on_tab(lambda t: t.view.zoom_by(1.25)), S.ZoomIn, "", menu=v)
        self.act_zoom_out = self._act("Zoom &out", self._on_tab(lambda t: t.view.zoom_by(0.8)), S.ZoomOut, "", menu=v)
        self._act("Fit &page", self._on_tab(lambda t: t.view.zoom_mode("page")), K("Ctrl+0"), menu=v)
        self._act("Fit &width", self._on_tab(lambda t: t.view.zoom_mode("width")), K("Ctrl+2"), menu=v)
        self._act("&Actual size", self._on_tab(lambda t: t.view.zoom_mode("actual")), K("Ctrl+1"), menu=v)
        v.addSeparator()
        group = QActionGroup(self)
        self.layout_actions = {}
        for name, text in (("single", "&Single page"), ("continuous", "&Continuous"), ("two", "&Two pages")):
            a = self._act(text, self._on_tab(lambda t, n=name: t.view.set_layout(n)), checkable=True, menu=v)
            group.addAction(a)
            self.layout_actions[name] = a
        self.layout_actions["continuous"].setChecked(True)
        v.addSeparator()
        self._act("Rotate view &left", self._on_tab(lambda t: t.view.rotate_view(-90)), K("Ctrl+Shift+-"), menu=v)
        self.act_rotate_view = self._act("Rotate view &right", self._on_tab(lambda t: t.view.rotate_view(90)),
                                         K("Ctrl+Shift++"), "", menu=v)
        self.act_thumbs = self._act("&Thumbnails", self._toggle_thumbs, K("F4"), checkable=True, menu=v)
        self.act_thumbs.setChecked(True)
        v.addSeparator()
        self.act_first = self._act("&First page", self._on_tab(lambda t: t.view.goto(0)), K("Home"), menu=v)
        self.act_prev = self._act("&Previous page", self._on_tab(lambda t: t.view.goto(t.view.current_page() - 1)),
                                  K("PgUp"), "", menu=v)
        self.act_next = self._act("&Next page", self._on_tab(lambda t: t.view.goto(t.view.current_page() + 1)),
                                  K("PgDown"), "", menu=v)
        self.act_last = self._act("&Last page", self._on_tab(lambda t: t.view.goto(t.view.page_count - 1)), K("End"), menu=v)

        self._act("Check for &updates...", lambda: self._check_updates(manual=True), menu=self.menu_help)
        self.act_auto_update = self._act("Check for updates when the program &starts", self._set_auto_update,
                                         checkable=True, menu=self.menu_help)
        self.act_auto_update.setChecked(self._settings.value("check_for_updates", True, type=bool))
        self._act("&About Pahina PDF", self.about, menu=self.menu_help)

        tm = self.menu_tools
        self.tool_menu_actions = {}

        def tool_dialog(name, text, cls, *args, menu=tm):
            a = menu.addAction(text, self._on_tab(lambda t: cls(t, *args).exec()))
            self.tool_menu_actions[name] = a
            return a

        tool_dialog("watermark", "&Watermark…", WatermarkDialog)
        tool_dialog("mark_text", "&Mark text for redaction…", RedactTextDialog)
        redaction_end = tm.addSeparator()  # "Apply redactions" is made with the toolbar and put before this
        tool_dialog("compress", "&Compress…", CompressDialog)
        convert = tm.addMenu("Convert PDF &to")
        for kind, text in (("word", "&Word"), ("excel", "&Excel"), ("images", "&Pictures"), ("text", "&Text")):
            tool_dialog("convert_" + kind, text + "…", ConvertDialog, kind, menu=convert)
        tm.addSeparator()
        self.tool_menu_actions["pictures"] = tm.addAction("Make PDF from &pictures…", lambda: PicturesDialog(self).exec())
        self.tool_menu_actions["from_word"] = tm.addAction("Make PDF from a W&ord file…", self.make_pdf_from_word)
        tm.addSeparator()
        tool_dialog("ocr", "&OCR (make searchable)…", OcrDialog)

        pm = self.menu_pages
        self.page_actions = {}
        for label, prefix in (("Rotate &selected pages", "rotate_"), ("Rotate &all pages", "rotate_all_")):
            sub = pm.addMenu(label)
            for name, text in (("left", "Left"), ("right", "Right"), ("180", "180°")):
                self.page_actions[prefix + name] = sub.addAction(
                    text, self._on_tab(lambda t, n=prefix + name: t.page_action(n, t.thumbs.selected())))
        pm.addSeparator()
        for entry in (("delete", "&Delete selected pages"), ("delete_by_number", "Delete pages by &number…"),
                      ("extract", "&Extract selected pages to a new file…"), None,
                      ("insert_file", "&Insert pages from a file…"), ("insert_blank_before", "Insert a blank page &before"),
                      ("insert_blank_after", "Insert a blank page &after"), ("replace_file", "&Replace pages with pages from a file…")):
            if entry is None:
                pm.addSeparator()
            else:
                name, text = entry
                self.page_actions[name] = pm.addAction(text, self._on_tab(lambda t, n=name: t.page_action(n, t.thumbs.selected())))
        pm.addSeparator()
        self.act_merge = self._act("&Merge files…", self.open_merge, menu=pm)
        self.act_split = self._act("&Split this file…", self._on_tab(self.split_tab), menu=pm)

        tb = self.toolbar = QToolBar("Main")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.addToolBar(tb)
        for a in (self.act_open, self.act_save, self.act_print, None, self.act_undo, self.act_redo, None, self.act_prev):
            tb.addSeparator() if a is None else tb.addAction(a)
        self.page_box = QSpinBox()
        self.page_box.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)  # the arrows are beside it
        self.page_box.setFixedWidth(56)
        self.page_box.setMinimum(1)
        self.page_box.setKeyboardTracking(False)
        self.page_box.valueChanged.connect(lambda n: self._on_tab(lambda t: t.view.goto(n - 1))())
        tb.addWidget(self.page_box)
        self.page_total = QLabel(" / 0 ")
        tb.addWidget(self.page_total)
        for a in (self.act_next, None, self.act_zoom_out):
            tb.addSeparator() if a is None else tb.addAction(a)
        self.zoom_box = QComboBox()
        self.zoom_box.setEditable(True)
        self.zoom_box.addItems(ZOOMS)
        self.zoom_box.setMinimumWidth(110)
        self.zoom_box.lineEdit().editingFinished.connect(self._zoom_typed)
        self.zoom_box.activated.connect(lambda _: self._zoom_typed())
        tb.addWidget(self.zoom_box)
        tb.addAction(self.act_zoom_in)
        tb.addSeparator()
        tb.addAction(self.act_rotate_view)
        self._build_tool_bar()
        self.menu_tools.insertAction(redaction_end, self.act_apply_redactions)

    def _build_tool_bar(self):
        """Second row: Select, Hand | Typewriter, Text box, Callout | shapes | stamps | Check, Cross, Date | Redact."""
        self.addToolBarBreak()
        tb = self.tool_bar = QToolBar("Tools")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.addToolBar(tb)
        self.tool_group, self.tool_actions = QActionGroup(self), {}

        def tool(kind, text, glyph, make, keep=True):
            a = QAction(glyph_icon(glyph), text, self)
            a.setToolTip(text)
            a.setCheckable(True)
            a.triggered.connect(lambda _=False: self.use_tool(kind, make, keep))
            self.tool_group.addAction(a)
            self.tool_actions[kind] = a
            tb.addAction(a)

        tool("select", "Select: click a mark to move, resize or edit it; drag over text, then Ctrl+C to copy", "\uE8B0", SelectTool)
        tool("hand", "Hand: drag to scroll", "\uE7C9", HandTool)
        tb.addSeparator()
        tool("typewriter", "Typewriter: click and type", "\uE8D2", TypewriterTool)
        tool("box", "Text box: drag a box, then type", "\uE8A1", BoxTool)
        tool("callout", "Callout: drag a box, click what it points at, then type", "\uE8BD", CalloutTool)
        tb.addSeparator()
        self.shape_menu = QMenu(self)
        for name, label in (("rect", "Rectangle"), ("ellipse", "Circle"), ("line", "Line"), ("arrow", "Arrow"), ("cloud", "Cloud")):
            self.shape_menu.addAction(label, lambda n=name: self.use_tool("shape", lambda tab: ShapeTool(tab, n), keep=False))
        self.act_shapes = self._menu_button("Shapes: rectangle, circle, line, arrow, cloud", "\uE739", self.shape_menu)
        self.stamp_menu = StampMenu(self._settings, lambda s: self.use_tool("stamp", lambda tab: StampTool(tab, s), keep=False), self)
        self.act_stamps = self._menu_button("Stamps", "\uE7C1", self.stamp_menu)
        tb.addSeparator()
        tool("check", "Check mark", "\uE73E", CheckTool)
        tool("cross", "Cross", "\uE711", CrossTool)
        tool("date", "Today's date", "\uE787", DateTool)
        tb.addSeparator()
        tool("redact", "Redact: drag over what to hide (nothing is removed until you apply)", "\uE8A8", RedactTool)
        self.act_apply_redactions = QAction(glyph_icon("\uE73D"), "Apply redactions", self)
        self.act_apply_redactions.setToolTip("Apply redactions: remove what the redaction marks cover, for good")
        self.act_apply_redactions.triggered.connect(self.apply_redactions)
        tb.addAction(self.act_apply_redactions)
        self.mark_bar = MarkBar()
        self.mark_bar.changed.connect(self._mark_style_changed)
        self.addToolBar(self.mark_bar)

    def _menu_button(self, tip, glyph, menu) -> QAction:
        a = QAction(glyph_icon(glyph), tip, self)
        a.setToolTip(tip)
        a.setCheckable(True)
        a.setMenu(menu)
        self.tool_bar.addAction(a)
        self.tool_bar.widgetForAction(a).setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        return a

    def use_tool(self, kind, make, keep=True):
        """Switch the current tab to a tool. Tools with no settings are made once per tab and kept."""
        tab = self.current_tab()
        if tab is None:
            return
        if keep:
            tool = tab.tools.get(kind) or tab.tools.setdefault(kind, make(tab))
        else:
            tool = make(tab)
        tab.view.set_tool(tool)
        self._sync_tool()

    def _sync_tool(self):
        self._sync_mark_bar()
        tab = self.current_tab()
        kind = getattr(tab.view.tool, "kind", "hand") if tab else None
        for k, a in self.tool_actions.items():
            a.setChecked(k == kind)
            a.setEnabled(tab is not None)
        self.act_shapes.setChecked(kind == "shape")
        self.act_stamps.setChecked(kind == "stamp")
        for a in (self.act_shapes, self.act_stamps, self.act_apply_redactions):
            a.setEnabled(tab is not None)

    def _sync_mark_bar(self):
        """Show the selected mark in the bar (or, with none selected, what new marks will get)."""
        tab = self.current_tab()
        tool = tab.view.tool if tab else None
        self.mark_bar.show_style(tool.selected_style() if isinstance(tool, SelectTool) else None)

    def _mark_style_changed(self, changed: dict):
        tab = self.current_tab()
        tool = tab.view.tool if tab else None
        if tab is not None and tab.view.editor is not None:  # a text is being typed: the change is for it, and goes into the mark with the text
            tab.view.editor.restyle(**changed)
        elif hasattr(tool, "apply_style"):
            tool.apply_style(**changed)

    def apply_redactions(self):
        tab = self.current_tab()
        if tab is None:
            return
        if not tab.has_redaction_marks():
            QMessageBox.information(self, APP, "There are no redaction marks to apply. Use Redact to mark what to hide.")
            return
        if QMessageBox.question(self, APP, "This removes the marked text and pictures for good when you save. Continue?",
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            tab.apply_redactions()

    # ---- tabs and files -------------------------------------------------------------------------

    def current_tab(self) -> DocTab | None:
        return self.tabs.currentWidget()

    def open_dialog(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Open PDF", "", "PDF files (*.pdf);;All files (*)")
        for f in files:
            self.open_file(f)

    def open_file(self, path, page: int | None = None) -> DocTab | None:
        path = str(Path(path))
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
        tab.view.goto(page if page is not None else self._settings.value(self._page_key(path), 0, type=int), emit=False)
        self._sync()
        return tab

    def _add_tab(self, pdf: PdfDoc) -> DocTab:
        tab = DocTab(pdf)
        tab.mark_bar = self.mark_bar
        tab.changed.connect(self._sync)
        tab.toolChanged.connect(self._sync_tool)
        tab.selectionChanged.connect(self._sync_mark_bar)
        tab.changed.connect(self.find_bar.clear)  # the matches may no longer be where they were
        tab.view.pageChanged.connect(lambda _: self._sync_page())
        tab.view.zoomChanged.connect(lambda _: self._sync_zoom())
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

    def close_tab(self, index: int) -> bool:
        tab = self.tabs.widget(index)
        if tab is None:
            return True
        tab.view.close_editor()  # what is being typed becomes part of the document first, so it is asked about and saved
        if tab.pdf.modified:
            answer = QMessageBox.question(
                self, APP, f"Save changes to {tab.title} before closing?",
                QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel)
            if answer == QMessageBox.StandardButton.Cancel or (
                    answer == QMessageBox.StandardButton.Save and not self.save(tab)):
                return False
        if tab.pdf.path:
            self._settings.setValue(self._page_key(tab.pdf.path), tab.view.current_page())
            self._settings.sync()
        self.tabs.removeTab(index)
        tab.deleteLater()
        return True

    def closeEvent(self, e):
        for i in reversed(range(self.tabs.count())):
            if not self.close_tab(i):
                e.ignore()
                return
        e.accept()

    def save(self, tab=None) -> bool:
        tab = tab or self.current_tab()
        if tab is None:
            return False
        tab.view.close_editor()  # what is being typed is saved too
        if not tab.pdf.path:  # a new document no file holds yet
            return self.save_as(tab)
        try:
            tab.pdf.save()
        except SaveError as e:
            QMessageBox.warning(self, APP, str(e))
            return False
        self._sync()
        return True

    def save_as(self, tab=None) -> bool:
        tab = tab or self.current_tab()
        if tab is None:
            return False
        tab.view.close_editor()
        suggest = tab.pdf.path or (unique_path(os.path.join(tab.pdf.folder or "", tab.pdf.name or "")) if tab.pdf.name else "")
        path, _ = QFileDialog.getSaveFileName(self, "Save As", suggest, "PDF files (*.pdf)")
        if not path:
            return False
        path = path if path.lower().endswith(".pdf") else path + ".pdf"
        try:
            tab.pdf.save(path)
        except SaveError as e:
            QMessageBox.warning(self, APP, str(e))
            return False
        self.tabs.setTabToolTip(self.tabs.indexOf(tab), path)
        self._add_recent(path)
        self._sync()
        return True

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

    def open_merge(self):
        d = MergeDialog(self, self.other_tabs(None))
        if d.exec() and d.merged is not None:
            self.open_new(d.merged, d.merged_name, d.merged_folder)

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
            self.tabs.widget(i).thumbs.setVisible(shown)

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
        self.setWindowTitle(f"{tab.title}{' *' if tab.pdf.modified else ''} - {APP}" if tab else APP)
        for a in (self.act_save, self.act_save_as, self.act_close, self.act_print, self.act_zoom_in, self.act_zoom_out, self.act_first,
                  self.act_prev, self.act_next, self.act_last, self.act_rotate_view, self.page_box, self.zoom_box):
            a.setEnabled(tab is not None)
        self.act_undo.setEnabled(bool(tab and tab.pdf.can_undo))
        self.act_redo.setEnabled(bool(tab and tab.pdf.can_redo))
        if tab:
            self.layout_actions[tab.view.layout_name].setChecked(True)
        self._sync_page()
        self._sync_zoom()
        self._sync_tool()
        for a in list(self.page_actions.values()) + [self.act_split] + [
                a for k, a in self.tool_menu_actions.items() if k not in ("pictures", "from_word")]:
            a.setEnabled(tab is not None)

    def _sync_page(self):
        tab = self.current_tab()
        n, cur = (tab.view.page_count, tab.view.current_page() + 1) if tab else (0, 0)
        self.page_label.setText(f"/ {n}" if tab else "")
        self.page_edit.setEnabled(bool(tab))
        self.page_edit.setText(str(cur) if tab else "")
        self.page_total.setText(f" / {n} ")
        self.page_box.blockSignals(True)
        self.page_box.setMaximum(max(n, 1))
        self.page_box.setValue(max(cur, 1))
        self.page_box.blockSignals(False)

    def _page_typed(self):
        tab = self.current_tab()
        if tab:
            try:
                n = int(self.page_edit.text())
            except ValueError:
                n = tab.view.current_page() + 1
            tab.view.goto(min(max(n, 1), tab.view.page_count) - 1)
            tab.view.setFocus()
        self._sync_page()

    def _sync_zoom(self):
        tab = self.current_tab()
        pct = f"{tab.view.zoom_percent()}%" if tab else ""
        self.zoom_label.setText(f"  {pct}  ")
        mode = {"page": "Fit page", "width": "Fit width"}.get(tab.view.mode if tab else None)
        self.zoom_box.setCurrentText(mode or pct)

    # ---- drag and drop, about -------------------------------------------------------------------

    def dragEnterEvent(self, e):
        if any(u.toLocalFile().lower().endswith(".pdf") for u in e.mimeData().urls()):
            e.acceptProposedAction()

    def dropEvent(self, e):
        for u in e.mimeData().urls():
            if u.toLocalFile().lower().endswith(".pdf"):
                self.open_file(u.toLocalFile())
        e.acceptProposedAction()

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
            if self._ask_update(latest):
                QDesktopServices.openUrl(QUrl(updatecheck.DOWNLOAD_URL))
            else:
                s.setValue("update_dismissed", latest)
        s.sync()

    def _ask_update(self, latest) -> bool:
        box = QMessageBox(QMessageBox.Icon.Information, APP, f"{APP} {latest} is available. You have {VERSION}.", parent=self)
        box.setInformativeText("Download opens the page where you get the new setup file. Run it over your current copy; your settings stay.")
        download = box.addButton("Download", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Later", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return box.clickedButton() is download

    def _say(self, text):
        QMessageBox.information(self, APP, text)

    def about(self):
        src = source_folder()
        box = QMessageBox(self)
        box.setWindowTitle(f"About {APP}")
        box.setTextFormat(Qt.TextFormat.RichText)
        box.setText(
            f"<b>{APP} {VERSION}</b><br>A free program to read and edit PDF files.<br><br>"
            "This program is free software under the GNU Affero General Public License v3 (AGPL-3.0). "
            "You may copy it, change it and give it to others. Anyone you give it to must be able to get the "
            f"source code.<br><br>Source code: <a href=\"{Path(src).as_uri()}\">{src}</a>")
        box.exec()

