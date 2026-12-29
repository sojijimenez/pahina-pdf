"""PageView: the page canvas. Pages are placed from their sizes only; pixmaps are made for the pages on screen."""
import math
from collections import OrderedDict

import pymupdf
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QCursor, QFont, QImage, QKeyEvent, QPainter, QPainterPath, QPen, QPixmap, QTextBlockFormat, QTextCursor, QTextOption
from PySide6.QtWidgets import QGraphicsPixmapItem, QGraphicsRectItem, QGraphicsScene, QGraphicsView, QLabel, QPlainTextEdit, QTextEdit

from ui import theme

GAP = 12  # scene units around and between pages
PAD = 4  # scene units of background left and right of the pages; fitting leaves room for it
MAX_PIXELS = 24_000_000  # one page's pixmap is never bigger than this
LRU = 30
MIN_PCT, MAX_PCT = 10, 800
STEP = 1.25
WHEEL_PX = 50  # screen pixels scrolled per mouse-wheel click


class _Editor(QTextEdit):  # not QPlainTextEdit: that one ignores fixed line height
    """Typing in the mark itself, on the page. It is drawn the way the finished mark is drawn: the mark's own font, style, size,
    colour, fill, border, alignment, wrap width, line spacing and margins; no frame, no scroll bar, no white box, only a caret
    and a thin dashed outline. Enter is a new line; Ctrl+Enter or clicking away commits; Esc cancels; Tab goes to the next stop."""
    committed = Signal(str)
    cancelled = Signal()

    def __init__(self, text, fontsize, color, style, size, wrap=True):
        super().__init__()
        self.wrap = wrap  # a typewriter text grows wider instead of wrapping
        self.setAcceptRichText(False)
        self.setPlainText(text)
        self._done = False
        self.escape_keeps = False
        self.style = style if style is not None else {}  # shared with the tool: Ctrl+B, Ctrl+I and Ctrl+U change it while typing
        self.fontsize, self.color = fontsize, color
        self.width0, self.height0 = size  # the box as it was: it only grows while typing
        self.resize(int(math.ceil(size[0])), int(math.ceil(size[1])))
        self.setFrameShape(QTextEdit.Shape.NoFrame)
        self.setMinimumSize(1, 1)  # a text edit's own minimum (68 pt tall) would stretch a one-line text
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setStyleSheet("QTextEdit { background: transparent; border: none; padding: 0; }")
        self.viewport().setAutoFillBackground(False)
        self.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth if wrap else QTextEdit.LineWrapMode.NoWrap)
        self._formatting = False
        self._apply_font()
        self.document().clearUndoRedoStacks()  # Undo in the editor goes back through typing only, never through this set-up
        self.textChanged.connect(self._grow)

    def border(self) -> float:
        return float(self.style.get("width") or 0)

    def look(self) -> dict:
        """How the text being typed looks now (the mark bar may have changed it): what the mark gets when this is committed."""
        s = self.style
        return dict(font=s.get("font") or "Arial", fontsize=self.fontsize, color=tuple(self.color), fill=s.get("fill"), align=s.get("align") or 0,
                    width=self.border(), border_color=s.get("border_color"), bold=bool(s.get("bold")), italic=bool(s.get("italic")), underline=bool(s.get("underline")))

    def restyle(self, **changed):
        """A change from the mark bar while typing (font, size, colour, fill, alignment, line, bold, italic, underline): it shows here at
        once and goes into the mark with the text, as one step, when this is committed."""
        for key, value in changed.items():
            if key == "fontsize":
                self.fontsize = float(value)
            elif key == "color":
                self.color = tuple(value)
            else:
                self.style[key] = value
        self._apply_font()
        self.viewport().update()

    def _apply_font(self):
        """Font, margins, alignment, line spacing and tab stops, the way pdfcore.textfont lays the finished mark out."""
        from pdfcore import textfont
        s = self.style
        font = QFont(textfont_family(s.get("font")))
        font.setPixelSize(max(int(round(self.fontsize)), 1))  # scene units are points, so this is the size on the page
        font.setBold(bool(s.get("bold")))
        font.setItalic(bool(s.get("italic")))
        font.setUnderline(bool(s.get("underline")))
        font.setKerning(False)  # the finished mark places each letter by its advance alone
        font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)  # whole-pixel letter widths would make the lines shorter than the mark's
        self.setFont(font)
        doc = self.document()
        doc.setDocumentMargin(textfont.pad(self.border()))
        if s.get("baseline") is not None:  # a text from another program: its first line where it had it (Qt puts what a line has beyond 1.2 em above it)
            fmt = doc.rootFrame().frameFormat()
            fmt.setTopMargin(s["baseline"] - 0.95 * self.fontsize - (self._pitch() - textfont.LINE * self.fontsize))
            doc.rootFrame().setFrameFormat(fmt)
        option = doc.defaultTextOption()
        option.setAlignment((Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignHCenter, Qt.AlignmentFlag.AlignRight)[s.get("align") or 0])
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere if self.wrap else QTextOption.WrapMode.NoWrap)
        option.setTabStopDistance(textfont.TAB)
        doc.setDefaultTextOption(option)
        self._format_lines()
        self.setStyleSheet(f"QTextEdit {{ background: transparent; border: none; padding: 0; color: {QColor.fromRgbF(*self.color).name()}; }}")
        self._grow()

    def _pitch(self) -> float:
        from pdfcore import textfont
        return self.style.get("pitch") or textfont.LINE * self.fontsize

    def _format_lines(self):
        """Every line the same distance (normally 1.2 em) from the one above, as the finished mark has it."""
        from pdfcore import textfont
        if self._formatting:
            return
        self._formatting = True
        try:
            want, block = self._pitch(), self.document().begin()
            while block.isValid() and abs(block.blockFormat().lineHeight() - want) < 1e-6:
                block = block.next()
            if block.isValid():  # a block without it (the first time): typing in a block, or Enter, keeps what the block already has
                cursor = QTextCursor(self.document())
                cursor.select(QTextCursor.SelectionType.Document)
                fmt = QTextBlockFormat()
                fmt.setLineHeight(want, QTextBlockFormat.LineHeightTypes.FixedHeight.value)
                cursor.mergeBlockFormat(fmt)
        finally:
            self._formatting = False

    def _grow(self):
        """The box grows as you type (never smaller than it was), to hold the wrapped text, as it will when it is committed."""
        if self._formatting:
            return
        from pdfcore.marks import _fit, needed_size
        self._format_lines()
        s = self.style
        if self.wrap:
            w, h = needed_size(self.toPlainText(), self.fontsize, s.get("font") or "Arial", self.width(), self.border(), bool(s.get("bold")),
                               bool(s.get("italic")))
        else:
            w, h = _fit(self.toPlainText(), self.fontsize, s.get("font") or "Arial", bool(s.get("bold")), bool(s.get("italic")), self.border())
        w, h = max(w, self.width0), max(h, self.height0)
        if abs(w - self.width()) > 0.5 or abs(h - self.height()) > 0.5:
            self.resize(int(math.ceil(w)), int(math.ceil(h)))
            proxy = self.graphicsProxyWidget()
            if proxy is not None:
                proxy.resize(w, h)

    def paintEvent(self, e):
        p = QPainter(self.viewport())
        fill = self.style.get("fill")
        if fill:
            p.fillRect(self.viewport().rect(), QColor.fromRgbF(*fill))
        if self.border() > 0:
            pen = QPen(QColor.fromRgbF(*(self.style.get("border_color") or self.color)))
            pen.setWidthF(self.border())
            p.setPen(pen)
            half = self.border() / 2
            p.drawRect(QRectF(half, half, self.viewport().width() - self.border(), self.viewport().height() - self.border()))
        p.end()
        super().paintEvent(e)
        q = QPainter(self.viewport())  # the thin dashed outline of the box, on top
        pen = QPen(QColor(theme.NAVY))
        pen.setStyle(Qt.PenStyle.DashLine)
        pen.setCosmetic(True)
        q.setPen(pen)
        q.drawRect(QRectF(0.5, 0.5, self.viewport().width() - 1, self.viewport().height() - 1))
        q.end()

    def finish(self):
        if not self._done:
            self._done = True
            self.committed.emit(self.toPlainText())

    def keyPressEvent(self, e):
        letter = {Qt.Key.Key_B: "bold", Qt.Key.Key_I: "italic", Qt.Key.Key_U: "underline"}.get(e.key())
        if letter and e.modifiers() == Qt.KeyboardModifier.ControlModifier:
            self.style[letter] = not self.style.get(letter)
            self._apply_font()
            return
        if e.key() == Qt.Key.Key_Escape:
            if self.escape_keeps:  # new text: what was typed is never thrown away
                self.finish()
            elif not self._done:
                self._done = True
                self.cancelled.emit()
        elif e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.finish()
        else:
            super().keyPressEvent(e)

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        self.finish()


def textfont_family(name) -> str:
    """The Windows font family a mark's font name stands for (the names are the same; an old name maps to its new one)."""
    from pdfcore import textfont
    return textfont.canonical(name or "Arial")


def to_qpixmap(pix: pymupdf.Pixmap) -> QPixmap:
    img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888)
    return QPixmap.fromImage(img.copy())  # copy: pix.samples goes away with pix


class _FieldEditor(QPlainTextEdit):
    """Typing in a form field. Enter keeps it (a new line in a box of several lines, where Ctrl+Enter keeps it);
    clicking away keeps it, Esc does not, Tab goes to the next field. Same outside shape as _Editor."""
    committed = Signal(str)
    cancelled = Signal()
    moved = Signal(int)

    def __init__(self, text, multiline):
        super().__init__(text)
        self.multiline, self._done = multiline, False
        self.setFrameShape(QPlainTextEdit.Shape.NoFrame)
        self.setMinimumSize(1, 1)
        self.document().setDocumentMargin(1)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth if multiline else QPlainTextEdit.LineWrapMode.NoWrap)
        self.setStyleSheet(f"QPlainTextEdit {{ background: {theme.WHITE}; color: {theme.BLACK}; border: 1px solid {theme.NAVY}; padding: 0; }}")

    def restyle(self, **changed):
        pass  # a field has its own look

    def finish(self):
        if not self._done:
            self._done = True
            self.committed.emit(self.toPlainText())

    def event(self, e):
        if e.type() == QEvent.Type.KeyPress and e.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            step = -1 if e.key() == Qt.Key.Key_Backtab else 1
            self.finish()
            self.moved.emit(step)
            return True
        return super().event(e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self._done = True
            self.cancelled.emit()
        elif e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and (not self.multiline or e.modifiers() & Qt.KeyboardModifier.ControlModifier):
            self.finish()
        else:
            super().keyPressEvent(e)

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        if e.reason() != Qt.FocusReason.PopupFocusReason:  # its own right-click menu
            self.finish()


class PageView(QGraphicsView):
    pageChanged = Signal(int)
    zoomChanged = Signal(float)
    clicked = Signal(int, object)  # the hand tool clicked without dragging: (page, displayed point)
    link_at = None  # set by the tab: (page, point) -> a link there, or None
    _hand_press = None

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.setBackgroundBrush(QColor(theme.SLATE))
        self.setRenderHints(QPainter.RenderHint.SmoothPixmapTransform | QPainter.RenderHint.Antialiasing)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.viewport().setMouseTracking(True)  # hover moves reach the tool, so its cursor can show what a press would do
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)  # keeps the fit width stable
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self._doc = None
        self._layout = "continuous"
        self._zoom = self._actual()
        self._mode = "width"  # "page" | "width" | None (a typed or stepped zoom)
        self._vrot = 0
        self._psize: list[tuple[float, float]] = []  # displayed page size (after /Rotate)
        self._rects: list[QRectF] = []  # scene rect of each page (after the view rotation)
        self._bg: list[QGraphicsRectItem] = []
        self._pix: OrderedDict[int, tuple[QGraphicsPixmapItem, tuple]] = OrderedDict()
        self._current = 0
        self._navigating = False
        self._highlights: dict[int, list[pymupdf.Rect]] = {}
        self._hl_now = None
        self._hl_items: list[QGraphicsRectItem] = []
        self._field_rects, self._field_items = {}, []
        self.field_key = None
        self._selection: dict[int, list[pymupdf.Rect]] = {}
        self._sel_items: list[QGraphicsRectItem] = []
        self._tool = None
        self._hand = False
        self._press_page = None
        self._frame = (None, None)
        self._frame_items: list = []
        self._preview_items: list = []
        self.hint = QLabel(self)  # over the page, so showing it moves nothing; a child of the view, not the viewport, so it never scrolls
        self.hint.setStyleSheet(f"background: {theme.NAVY}; color: {theme.WHITE}; padding: 4px 10px; border-radius: 4px;")
        self.hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hint.hide()
        self._editor = None
        self._editor_proxy = None
        self._timer = QTimer(self, singleShot=True, interval=80)
        self._timer.timeout.connect(self._render_visible)
        self._scroll_timer = QTimer(self, interval=30)
        self._scroll_timer.timeout.connect(self._autoscroll)
        self._near_timer = QTimer(self, singleShot=True, interval=250)
        self._near_timer.timeout.connect(lambda: self._render_visible(near=True))
        self.verticalScrollBar().valueChanged.connect(self._scrolled)
        self.horizontalScrollBar().valueChanged.connect(self._scrolled)

    # ---- geometry -------------------------------------------------------------------------------

    # files dragged onto the page go to the window; a graphics view would otherwise keep them and do nothing
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            self.window().dragEnterEvent(e)
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            super().dragMoveEvent(e)

    def dropEvent(self, e):
        if e.mimeData().hasUrls():
            self.window().dropEvent(e)
        else:
            super().dropEvent(e)

    def _actual(self) -> float:
        """Scene pixels per point at 'actual size' (100%)."""
        return self.logicalDpiX() / 72

    def _local(self, i, x, y):
        w, h = self._psize[i]
        return {0: (x, y), 90: (h - y, x), 180: (w - x, h - y), 270: (y, w - x)}[self._vrot]

    def _unlocal(self, i, u, v):
        w, h = self._psize[i]
        return {0: (u, v), 90: (v, h - u), 180: (w - u, h - v), 270: (w - v, u)}[self._vrot]

    def page_to_scene(self, page, rect) -> QRectF:
        """A displayed-page rect (pymupdf.Rect or 4-tuple) as a scene rect, whatever the layout and view rotation."""
        r = pymupdf.Rect(rect)
        (u0, v0), (u1, v1) = self._local(page, r.x0, r.y0), self._local(page, r.x1, r.y1)
        o = self._rects[page].topLeft()
        return QRectF(QPointF(o.x() + min(u0, u1), o.y() + min(v0, v1)), QPointF(o.x() + max(u0, u1), o.y() + max(v0, v1)))

    def _page_at(self, scene: QPointF):
        for i, r in enumerate(self._rects):
            if r.contains(scene):
                return i
        return None

    def _nearest_page(self, scene: QPointF) -> int | None:
        """The page under the point, or the closest one (the point may be in a gap, or beyond the first/last page)."""
        if not self._rects:
            return None
        i = self._page_at(scene)
        if i is not None:
            return i
        return min(range(len(self._rects)), key=lambda k: (max(self._rects[k].top() - scene.y(), 0, scene.y() - self._rects[k].bottom()),
                                                           max(self._rects[k].left() - scene.x(), 0, scene.x() - self._rects[k].right())))

    def scene_to_page_pt(self, page, scene: QPointF) -> pymupdf.Point:
        o = self._rects[page].topLeft()
        return pymupdf.Point(*self._unlocal(page, scene.x() - o.x(), scene.y() - o.y()))

    def scene_to_page(self, scene: QPointF):
        """(page, displayed point), or None when the point is not on a page."""
        i = self._page_at(scene)
        return None if i is None else (i, self.scene_to_page_pt(i, scene))

    def _relayout(self):
        n = len(self._psize)
        sizes = [(h, w) if self._vrot in (90, 270) else (w, h) for w, h in self._psize]
        maxw = max((w for w, _ in sizes), default=0)
        per_row = 2 if self._layout == "two" else 1
        self._rects, y = [], GAP
        for row in range(0, n, per_row):
            items = sizes[row:row + per_row]
            for k, (w, h) in enumerate(items):
                if per_row == 2:  # the left page sits against the middle, the right page starts after it
                    x = GAP + (maxw - w) if k == 0 else GAP + maxw + GAP
                else:
                    x = GAP + (maxw - w) / 2
                self._rects.append(QRectF(x, y, w, h))
            y += max(h for _, h in items) + GAP
        for item in self._bg:
            self.scene().removeItem(item)
        self._bg = []
        for r in self._rects:
            edge = QPen(QColor(theme.NAVY))
            edge.setCosmetic(True)  # 1 screen pixel at any zoom
            bg = self.scene().addRect(r, edge, QBrush(QColor(theme.WHITE)))
            bg.setZValue(0)
            self._bg.append(bg)
        self._set_scene_rect()

    def _set_scene_rect(self):
        if self._layout == "single" and self._rects:
            self.setSceneRect(self._rects[self._current].adjusted(-PAD, -GAP, PAD, GAP))
        else:
            self.setSceneRect(self.scene().itemsBoundingRect().adjusted(-PAD, -GAP, PAD, GAP) if self._rects else QRectF())

    # ---- document -------------------------------------------------------------------------------

    def set_document(self, doc, pages=None):
        """New or changed document. With `pages` (and the same page count) only those pages are redrawn."""
        same = self._doc is not None and doc.page_count == len(self._psize)
        self._doc = doc
        if pages is not None and same:
            self.invalidate(pages)
            return
        keep_page = min(self._current, max(doc.page_count - 1, 0)) if self._psize else 0
        self._clear_pixmaps()
        self._psize = [(doc[i].rect.width, doc[i].rect.height) for i in range(doc.page_count)]
        self._current = keep_page
        self._relayout()
        self._apply_mode()
        self.goto(keep_page, emit=False)
        self._draw_highlights()
        self._render_visible()

    def _clear_pixmaps(self):
        for item, _ in self._pix.values():
            self.scene().removeItem(item)
        self._pix.clear()

    def invalidate(self, pages=None):
        for i in list(self._pix) if pages is None else [p for p in pages if p in self._pix]:
            self.scene().removeItem(self._pix.pop(i)[0])
        self._render_visible()

    @property
    def page_count(self) -> int:
        return len(self._psize)

    # ---- rendering ------------------------------------------------------------------------------

    def _visible_pages(self):
        if not self._rects:
            return []
        view = self.mapToScene(self.viewport().rect()).boundingRect()
        return [i for i, r in enumerate(self._rects) if r.intersects(view)]

    def _render_visible(self, near=False):
        if self._doc is None:
            return
        vis = self._visible_pages()
        want = sorted({j for i in vis for j in (i - 1, i, i + 1) if 0 <= j < len(self._rects)} if near else vis)
        if self._layout == "single":
            want = [i for i in want if i == self._current]
        elif not near:
            self._near_timer.start()  # the pages next to the visible ones follow a moment later, so a zoom step is not slowed by them
        key = (round(self._zoom, 4), self._vrot, self.devicePixelRatioF())
        for i in want:
            have = self._pix.get(i)
            if have and have[1] == key:
                self._pix.move_to_end(i)
                continue
            if have:
                self.scene().removeItem(have[0])
            self._pix[i] = (self._make_item(i), key)
        while len(self._pix) > LRU:
            self.scene().removeItem(self._pix.popitem(last=False)[1][0])

    def _make_item(self, i) -> QGraphicsPixmapItem:
        w, h = self._rects[i].width(), self._rects[i].height()
        scale = self._zoom * self.devicePixelRatioF()
        if w * h * scale * scale > MAX_PIXELS:  # shortcut: very high zoom renders a little soft; upgrade to clip-only rendering if needed
            scale = math.sqrt(MAX_PIXELS / (w * h))
        pix = self._doc[i].get_pixmap(matrix=pymupdf.Matrix(scale, scale).prerotate(self._vrot), alpha=False)
        item = QGraphicsPixmapItem(to_qpixmap(pix))
        item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        item.setScale(w / pix.width)
        item.setPos(self._rects[i].topLeft())
        item.setZValue(1)
        self.scene().addItem(item)
        return item

    def rendered_count(self) -> int:
        return len(self._pix)

    # ---- zoom -----------------------------------------------------------------------------------

    @property
    def mode(self):
        """"page", "width", or None for a typed or stepped zoom."""
        return self._mode

    @property
    def zoom(self) -> float:
        return self._zoom

    def zoom_percent(self) -> int:
        return round(self._zoom / self._actual() * 100)

    def set_zoom(self, z: float, _keep_mode=False):
        z = min(max(z, MIN_PCT / 100 * self._actual()), MAX_PCT / 100 * self._actual())
        if not _keep_mode:
            self._mode = None
        self._zoom = z
        self.resetTransform()
        self.scale(z, z)
        self.zoomChanged.emit(z)
        self._draw_frame()
        self._timer.start()

    def zoom_by(self, factor: float):
        self.set_zoom(self._zoom * factor)

    def zoom_mode(self, mode: str):
        """"page" fits the whole page, "width" fits its width, "actual" is 100%."""
        self._mode = mode if mode in ("page", "width") else None
        self._apply_mode(mode)
        self.goto(self._current, emit=False)

    def _apply_mode(self, mode=None):
        mode = mode or self._mode
        if mode == "actual":
            self.set_zoom(self._actual())
        elif mode in ("page", "width") and self._rects:
            vp = self.viewport()
            per_row = 2 if self._layout == "two" else 1
            row = self._rects[(self._current // per_row) * per_row:][:per_row]
            z = (vp.width() - 2) / (max(r.right() for r in row) - min(r.left() for r in row) + 2 * PAD)
            if mode == "page":
                z = min(z, (vp.height() - 2) / (max(r.height() for r in row) + 2 * GAP))
            self.set_zoom(z, _keep_mode=True)

    def wheelEvent(self, e):
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            # Qt's own "anchor under the mouse" reads the last mouse-move position and throws the view to page 1: keep the spot under the cursor by hand
            pos = e.position().toPoint()
            spot = self.mapToScene(pos)
            self.setTransformationAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
            self.zoom_by(STEP ** (e.angleDelta().y() / 120) if e.angleDelta().y() else 1)
            now = self.mapFromScene(spot)
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() + now.x() - pos.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() + now.y() - pos.y())
            self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
            e.accept()
            return
        bar = self.verticalScrollBar()
        before = bar.value()
        if e.angleDelta().y():  # our own step: Qt's is a fifth of the window per click, too fast
            bar.setValue(before - round(e.angleDelta().y() * WHEEL_PX / 120))
            e.accept()
        else:
            super().wheelEvent(e)
        if self._layout == "single" and bar.value() == before:  # at the edge of the page: go to the next one
            step = -1 if e.angleDelta().y() > 0 else 1
            if 0 <= self._current + step < len(self._rects):
                self.goto(self._current + step)
                if step < 0:
                    bar.setValue(bar.maximum())

    def set_hint(self, text):
        """A short line at the top of the page view saying what to do next, or None."""
        self.hint.setVisible(bool(text))
        if text:
            self.hint.setText(text)
            self.hint.adjustSize()
            self._place_hint()

    def _place_hint(self):
        area = self.viewport().geometry()
        self.hint.move(area.x() + max((area.width() - self.hint.width()) // 2, 0), area.y() + 8)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_hint()
        if self._mode:
            self._apply_mode()
            self.goto(self._current, emit=False)
        self._timer.start()

    # ---- layout, rotation, navigation -----------------------------------------------------------

    def set_layout(self, layout: str):
        """"single", "continuous" or "two"."""
        if layout == self._layout:
            return
        self._layout = layout
        self._clear_pixmaps()
        self._relayout()
        self._draw_highlights()
        self._apply_mode()
        self.goto(self._current, emit=False)
        self._render_visible()

    @property
    def layout_name(self) -> str:
        return self._layout

    def rotate_view(self, deg: int):
        """Turns the display only; nothing is written to the file."""
        self.close_editor()  # what is being typed goes in first: the box was laid on the old turn
        self._vrot = (self._vrot + deg) % 360
        self._clear_pixmaps()
        self._relayout()
        self._draw_highlights()
        self._apply_mode()
        self.goto(self._current, emit=False)
        self._render_visible()

    def goto(self, page: int, emit=True):
        if not self._rects:
            return
        page = min(max(page, 0), len(self._rects) - 1)
        changed = page != self._current
        self._current = page
        self._navigating = True
        try:
            if self._layout == "single":
                self._set_scene_rect()
            r = self._rects[page]
            self.centerOn(QPointF(r.center().x(), r.top() + self.viewport().height() / 2 / self._zoom - 4 / self._zoom))
        finally:
            self._navigating = False
        self._render_visible()
        if changed and emit:
            self.pageChanged.emit(page)

    def current_page(self) -> int:
        return self._current

    def _scrolled(self):
        if self._navigating or not self._rects:
            return
        top = self.mapToScene(0, 8).y()
        page = next((i for i, r in enumerate(self._rects) if r.bottom() > top), len(self._rects) - 1)
        if self._layout == "single":
            page = self._current
        if page != self._current:
            self._current = page
            self.pageChanged.emit(page)
        self._timer.start()

    # ---- highlights -----------------------------------------------------------------------------

    def set_highlights(self, hits: dict[int, list], current=None):
        """hits: page -> displayed rects. current: (page, index) drawn in a stronger colour."""
        self._highlights, self._hl_now = hits, current
        self._draw_highlights()

    def set_selection(self, rects: dict[int, list]):
        """The selected text, drawn in blue. Same shape as the highlights: page -> displayed rects."""
        self._selection = rects
        self._draw_highlights()

    def _draw_highlights(self):
        for item in self._hl_items + self._sel_items:
            self.scene().removeItem(item)
        self._hl_items, self._sel_items = [], []
        for layer, items in ((self._highlights, self._hl_items), (self._selection, self._sel_items)):
            for page, rects in layer.items():
                if page >= len(self._rects):
                    continue
                for k, r in enumerate(rects):
                    now = layer is self._highlights and (page, k) == self._hl_now
                    color = theme.HIGHLIGHT_NOW if now else theme.HIGHLIGHT if layer is self._highlights else theme.SELECTION
                    item = self.scene().addRect(self.page_to_scene(page, r), brush=QBrush(color))
                    item.setPen(Qt.PenStyle.NoPen)
                    item.setZValue(2)
                    items.append(item)
        for item in self._field_items:
            self.scene().removeItem(item)
        self._field_items = []
        for page, rects in self._field_rects.items():
            if page >= len(self._rects):
                continue
            for r in rects:
                item = self.scene().addRect(self.page_to_scene(page, r), brush=QBrush(theme.FIELD_TINT))
                item.setPen(Qt.PenStyle.NoPen)
                item.setZValue(1)
                self._field_items.append(item)
        self._draw_frame()

    # ---- form fields ----------------------------------------------------------------------------

    def set_fields(self, rects: dict[int, list]):
        """The fields that can be filled: page -> displayed rects, shown with a light tint."""
        self._field_rects = rects
        self._draw_highlights()

    def field_items(self) -> list:
        return list(self._field_items)

    def show_rect(self, page, rect):
        self.ensureVisible(self.page_to_scene(page, rect), 40, 40)

    def edit_field(self, page, field, on_commit, on_step):
        """Type in a form field, over its box."""
        self.close_editor()
        w, h = field.rect.width, field.rect.height
        ed = _FieldEditor(field.value, field.multiline)
        font = QFont("Arial")
        font.setPixelSize(max(int(round(field.size or (11 if field.multiline else min(12, h * 0.65)))), 4))
        ed.setFont(font)
        proxy = self.scene().addWidget(ed)
        proxy.resize(w, h)
        proxy.setTransformOriginPoint(0, 0)
        proxy.setRotation(self._vrot % 360)
        tl = field.rect.tl
        proxy.setPos(self.page_to_scene(page, pymupdf.Rect(tl.x, tl.y, tl.x, tl.y)).topLeft())
        proxy.setZValue(6)
        self._editor, self._editor_proxy = ed, proxy

        def done(callback=None, *args):
            if self._editor is ed:
                self._editor, self._editor_proxy = None, None
            QTimer.singleShot(0, lambda: proxy.scene() and (self.scene().removeItem(proxy), proxy.deleteLater()))
            if callback:
                callback(*args)

        ed.committed.connect(lambda t: done(on_commit, t))
        ed.cancelled.connect(lambda: (done(), self.setFocus()))
        ed.moved.connect(on_step)
        ed.setFocus()
        ed.selectAll()

    def event(self, e):
        if (e.type() == QEvent.Type.KeyPress and e.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab)
                and self._editor is None and self.field_key and self.field_key(e)):
            return True
        return super().event(e)

    # ---- tools ----------------------------------------------------------------------------------

    def set_tool(self, tool):
        """None (or a tool with is_hand) is the hand: drag to scroll. Any other tool gets press/move/release
        (page, displayed point), key(event) and cancel(); double_click(page, point) if it has it."""
        self.close_editor()
        if self._tool is not None and self._tool is not tool:
            self._tool.cancel()
        self._tool, self._press_page = tool, None
        self._hand = tool is None or getattr(tool, "is_hand", False)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag if self._hand else QGraphicsView.DragMode.NoDrag)
        self.viewport().setCursor(Qt.CursorShape.OpenHandCursor if self._hand else getattr(tool, "cursor", Qt.CursorShape.CrossCursor))

    @property
    def tool(self):
        return self._tool

    def _tool_gets_events(self) -> bool:
        return self._tool is not None and not self._hand

    def _on_editor(self, e) -> bool:
        return self._editor_proxy is not None and self.itemAt(e.position().toPoint()) is self._editor_proxy

    def mousePressEvent(self, e):
        if self._tool_gets_events() and e.button() == Qt.MouseButton.LeftButton and not self._on_editor(e):
            self.close_editor()  # a click elsewhere commits what is being typed
            hit = self.scene_to_page(self.mapToScene(e.position().toPoint()))
            if hit:
                self._press_page = hit[0]
                self._tool.press(*hit)
                if getattr(self._tool, "crosses_pages", False):
                    self._scroll_timer.start()
            e.accept()
            return
        self._hand_press = e.position().toPoint() if self._hand and e.button() == Qt.MouseButton.LeftButton else None
        super().mousePressEvent(e)

    def _drag_tool(self, pos):
        """Send the tool the page under the viewport point `pos` (a tool with `crosses_pages` follows the pointer onto other pages)."""
        scene = self.mapToScene(pos)
        page = self._press_page
        if getattr(self._tool, "crosses_pages", False):
            page = self._nearest_page(scene)
        self._tool.move(page, self.scene_to_page_pt(page, scene))

    def _pointer(self):
        return self.viewport().mapFromGlobal(QCursor.pos())

    def _autoscroll(self):
        """While a text drag is held past the top or bottom edge (or the sides), keep scrolling that way and extending the selection."""
        if self._press_page is None or not getattr(self._tool, "crosses_pages", False):
            self._scroll_timer.stop()
            return
        pos = self._pointer()
        h, w = self.viewport().height(), self.viewport().width()
        dy = pos.y() if pos.y() < 0 else pos.y() - h if pos.y() > h else 0
        dx = pos.x() if pos.x() < 0 else pos.x() - w if pos.x() > w else 0
        if not dx and not dy:
            return
        bar_v, bar_h = self.verticalScrollBar(), self.horizontalScrollBar()
        bar_v.setValue(bar_v.value() + max(-60, min(60, dy // 2 + (1 if dy > 0 else -1 if dy < 0 else 0))))
        bar_h.setValue(bar_h.value() + max(-60, min(60, dx // 2 + (1 if dx > 0 else -1 if dx < 0 else 0))))
        self._drag_tool(pos)

    def mouseMoveEvent(self, e):
        if self._tool_gets_events() and self._press_page is not None:
            self._drag_tool(e.position().toPoint())
            e.accept()
            return
        if self._tool_gets_events() and hasattr(self._tool, "hover"):  # no button down: the cursor shows what a press would do
            hit = self.scene_to_page(self.mapToScene(e.position().toPoint()))
            self.viewport().setCursor(self._tool.hover(*hit) if hit else Qt.CursorShape.ArrowCursor)
            e.accept()  # the base class would put the cursor back
            return
        super().mouseMoveEvent(e)
        if self._hand and not e.buttons() and self.link_at:
            hit = self.scene_to_page(self.mapToScene(e.position().toPoint()))
            over = hit and self.link_at(*hit)
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if over else Qt.CursorShape.OpenHandCursor)

    def mouseReleaseEvent(self, e):
        if self._tool_gets_events() and self._press_page is not None and e.button() == Qt.MouseButton.LeftButton:
            page, self._press_page = self._press_page, None
            self._scroll_timer.stop()
            scene = self.mapToScene(e.position().toPoint())
            if getattr(self._tool, "crosses_pages", False):
                page = self._nearest_page(scene)
            self._tool.release(page, self.scene_to_page_pt(page, scene))
            e.accept()
            return
        super().mouseReleaseEvent(e)
        press, self._hand_press = self._hand_press, None
        if press is not None and not self._on_editor(e) and (e.position().toPoint() - press).manhattanLength() < 4:
            hit = self.scene_to_page(self.mapToScene(press))
            if hit:
                self.clicked.emit(*hit)

    def mouseDoubleClickEvent(self, e):
        if self._tool_gets_events() and hasattr(self._tool, "double_click") and not self._on_editor(e):
            hit = self.scene_to_page(self.mapToScene(e.position().toPoint()))
            if hit:
                self._tool.double_click(*hit)
            e.accept()
            return
        super().mouseDoubleClickEvent(e)

    def keyPressEvent(self, e: QKeyEvent):
        if self._editor is not None:  # a text is being typed in: every key is for it (the tool's Delete would remove the whole mark)
            super().keyPressEvent(e)
            return
        if self._tool_gets_events() and self._tool.key(e):
            return
        if self.field_key and self.field_key(e):
            return
        if e.key() == Qt.Key.Key_Space and e.modifiers() in (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ShiftModifier):
            self.scroll_screen(-1 if e.modifiers() else 1)
            return
        keys = {Qt.Key.Key_PageDown: self._current + 1, Qt.Key.Key_PageUp: self._current - 1,
                Qt.Key.Key_Home: 0, Qt.Key.Key_End: len(self._rects) - 1}
        if e.key() in keys and not e.modifiers():
            self.goto(keys[e.key()])
        else:
            super().keyPressEvent(e)

    def scroll_screen(self, step: int):
        """One screenful down (1) or up (-1); at the edge of a page in single-page view, on to the next."""
        bar = self.verticalScrollBar()
        before = bar.value()
        bar.setValue(before + step * max(bar.pageStep() - 40, 40))
        if self._layout == "single" and bar.value() == before and 0 <= self._current + step < len(self._rects):
            self.goto(self._current + step)
            if step < 0:
                bar.setValue(bar.maximum())

    # ---- selection frame, rubber band, in-place editor ------------------------------------------

    def _outline(self) -> QPen:
        pen = QPen(QColor(theme.NAVY))
        pen.setStyle(Qt.PenStyle.DashLine)
        pen.setCosmetic(True)
        return pen

    def set_frame(self, page, rect):
        """A dashed frame with 8 handles round a selected mark (displayed rect), or None to remove it."""
        self._frame = (page, rect)
        self._draw_frame()

    def _draw_frame(self):
        for item in self._frame_items:
            self.scene().removeItem(item)
        self._frame_items = []
        page, rect = self._frame
        if rect is None or page is None or page >= len(self._rects):
            return
        r = self.page_to_scene(page, rect)
        box = self.scene().addRect(r, self._outline())
        box.setZValue(4)
        self._frame_items.append(box)
        s = 7 / self._zoom  # handles stay the same size on screen
        solid = QPen(QColor(theme.NAVY))
        solid.setCosmetic(True)
        for x in (r.left(), r.center().x(), r.right()):
            for y in (r.top(), r.center().y(), r.bottom()):
                if (x, y) != (r.center().x(), r.center().y()):
                    h = self.scene().addRect(QRectF(x - s / 2, y - s / 2, s, s), solid, QBrush(QColor(theme.WHITE)))
                    h.setZValue(4)
                    self._frame_items.append(h)

    def set_preview(self, shape):
        """The rubber band while dragging: (page, "rect" | "ellipse" | "line", displayed point a, point b),
        (page, "path", displayed points, None) for the pen, (page, "callout", displayed box, pointer) for a callout's box
        and arrow, or None."""
        for item in self._preview_items:
            self.scene().removeItem(item)
        self._preview_items = []
        if shape is None:
            return
        page, kind, a, b = shape
        if kind == "path":
            path = QPainterPath()
            for i, p in enumerate(a):
                at = self.page_to_scene(page, pymupdf.Rect(p.x, p.y, p.x, p.y)).topLeft()
                path.lineTo(at) if i else path.moveTo(at)
            item = self.scene().addPath(path, self._outline())
            item.setZValue(4)
            self._preview_items.append(item)
            return
        if kind == "callout":
            self._preview_callout(page, a, b)
            return
        ra = self.page_to_scene(page, pymupdf.Rect(a.x, a.y, a.x, a.y)).topLeft()
        rb = self.page_to_scene(page, pymupdf.Rect(b.x, b.y, b.x, b.y)).topLeft()
        if kind == "line":
            item = self.scene().addLine(ra.x(), ra.y(), rb.x(), rb.y(), self._outline())
        else:
            rect = QRectF(ra, rb).normalized()
            item = self.scene().addEllipse(rect, self._outline()) if kind == "ellipse" else self.scene().addRect(rect, self._outline())
        item.setZValue(4)
        self._preview_items.append(item)

    def _preview_callout(self, page, box, tip):
        """The box, and an open arrow to `tip` from the middle of the side nearest it (where add_callout joins it)."""
        at = lambda x, y: self.page_to_scene(page, pymupdf.Rect(x, y, x, y)).topLeft()
        mx, my = (box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2
        start = min([(box.x0, my), (box.x1, my), (mx, box.y0), (mx, box.y1)], key=lambda s: math.dist(s, (tip.x, tip.y)))
        a, b = at(*start), at(tip.x, tip.y)
        pen = self._outline()
        items = [self.scene().addRect(QRectF(at(box.x0, box.y0), at(box.x1, box.y1)), pen),
                 self.scene().addLine(a.x(), a.y(), b.x(), b.y(), pen)]
        angle, size = math.atan2(a.y() - b.y(), a.x() - b.x()), 10 / self.transform().m11()
        for turn in (-0.45, 0.45):
            items.append(self.scene().addLine(b.x(), b.y(), b.x() + size * math.cos(angle + turn), b.y() + size * math.sin(angle + turn), pen))
        for item in items:
            item.setZValue(4)
        self._preview_items.extend(items)

    @property
    def editor(self):
        """The text box being typed in, or None."""
        return self._editor

    def edit_text(self, page, rect, text, fontsize, color, on_commit, on_cancel=None, style=None, frame=None, cover=False, escape_keeps=False,
                  cursor_at=None, wrap=True):
        """Type in the mark itself, over a displayed rect (or, for a mark turned by a later page turn, over `frame`: (origin as displayed,
        degrees clockwise, (width, height) in the mark's own frame)). on_commit(text, look) runs on Ctrl+Enter or a click elsewhere,
        on_cancel() on Esc. `style` (font, bold, italic, underline, align, fill, width) makes the editor look as the mark will;
        with `cover` the page behind the old mark is shown instead of it while it is edited. With `escape_keeps` (new text) Esc commits what
        was typed instead of cancelling. `cursor_at` (a displayed point) puts the cursor at the letter there; without it the cursor
        starts at the end of the last line that has text (a text from another program may end with empty lines)."""
        self.close_editor()
        if frame is None:
            origin, angle, (w, h) = rect.tl, 0, (rect.width, rect.height)
            shown = rect
        else:
            origin, angle, (w, h) = frame
            shown = pymupdf.Rect(rect)
        w, h = max(w, 24), max(h, fontsize * 1.2 + 4)
        ed = _Editor(text, fontsize, color, style, (w, h), wrap)
        ed.resize(int(math.ceil(w)), int(math.ceil(h)))
        proxy = self.scene().addWidget(ed)
        proxy.resize(w, h)
        proxy.setTransformOriginPoint(0, 0)
        proxy.setRotation((angle + self._vrot) % 360)
        proxy.setPos(self.page_to_scene(page, pymupdf.Rect(origin.x, origin.y, origin.x, origin.y)).topLeft())
        proxy.setZValue(6)
        covers = []
        if cover and self._doc is not None:  # the old mark must not show through: the page as it is under it (other marks there are hidden too)
            scale = self._zoom * self.devicePixelRatioF()
            pix = to_qpixmap(self._doc[page].get_pixmap(matrix=pymupdf.Matrix(scale, scale).prerotate(self._vrot), clip=shown, annots=False, alpha=False))
            item = QGraphicsPixmapItem(pix)
            item.setScale(1 / scale)
            item.setPos(self.page_to_scene(page, shown).topLeft())
            item.setZValue(5)
            self.scene().addItem(item)
            covers.append(item)
        ed.escape_keeps = escape_keeps
        self._editor, self._editor_proxy = ed, proxy

        def done(callback, *args):
            if self._editor is ed:
                self._editor = None
            QTimer.singleShot(0, lambda: [self.scene().removeItem(i) for i in (proxy, *covers) if i.scene()] and proxy.deleteLater())
            self._editor_proxy = None if self._editor_proxy is proxy else self._editor_proxy
            if callback:
                callback(*args)

        ed.committed.connect(lambda t: done(on_commit, t, ed.look()))
        ed.cancelled.connect(lambda: done(on_cancel))
        ed.setFocus()
        cursor = ed.textCursor()
        if cursor_at is not None:
            local = proxy.mapFromScene(self.page_to_scene(page, pymupdf.Rect(cursor_at[0], cursor_at[1], cursor_at[0], cursor_at[1])).topLeft())
            cursor = ed.cursorForPosition(local.toPoint())
        else:
            cursor.setPosition(len(ed.toPlainText().rstrip("\n")))
        ed.setTextCursor(cursor)

    def close_editor(self, commit=True):
        ed = self._editor
        if ed is not None:
            ed.finish() if commit else ed.cancelled.emit()
