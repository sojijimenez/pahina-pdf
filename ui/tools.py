"""Page tools. Each gets press/move/release(page, displayed point) from PageView and makes ONE undo step per finished mark."""
import pymupdf
from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor

from pdfcore.edits import mark_redaction
from pdfcore.marks import (
    _plain, is_typewriter, layout_of,
    add_box, add_callout, add_check, add_cross, add_date, add_shape, add_stamp, add_text, delete_mark,
    click_origin, edit_frame, mark_at, mark_box, move_mark, set_mark_style, set_mark_text, set_text_style, text_style, to_displayed,
)
from pdfcore.search import is_scan
from ui.markbar import MarkStyle
from ui.textselect import TextSelectTool

MIN_DRAG = 3  # points: a shorter drag is a click
SCAN_HINT = "This page is a scan, so it has no text to select. Click Tools, then OCR (make searchable), then try again."
CHECK_SIZE = 20
HANDLES = ("tl", "t", "tr", "r", "br", "b", "bl", "l")
MIN_SIZE = 6


class Tool:
    kind = ""
    cursor = Qt.CursorShape.CrossCursor
    returns_to_select = True  # after placing a mark the Select tool takes over with the new mark selected (as Foxit does)

    def __init__(self, tab):
        self.tab = tab

    @property
    def view(self):
        return self.tab.view

    def style(self) -> MarkStyle:
        bar = getattr(self.tab, "mark_bar", None)
        return bar.style if bar else MarkStyle()

    def commit(self, page, make):
        """One undo step: snapshot, change the page, redraw it. `make` returns the new mark."""
        self.tab.pdf.checkpoint()
        mark = make(self.tab.pdf.doc[page])
        self.tab.refresh([page])
        if self.returns_to_select and mark is not None:
            self.tab.select_mark(page, mark.xref)

    def press(self, page, pt):
        pass

    def move(self, page, pt):
        pass

    def release(self, page, pt):
        pass

    def key(self, event) -> bool:
        return False

    def cancel(self):
        self.view.set_preview(None)


class HandTool(Tool):
    """Drag to scroll (PageView does the scrolling)."""
    kind = "hand"
    is_hand = True
    cursor = Qt.CursorShape.OpenHandCursor


class _DragTool(Tool):
    """Press, drag, release: a rubber band shows while dragging."""
    preview_kind = "rect"

    def __init__(self, tab):
        super().__init__(tab)
        self.start = None

    def press(self, page, pt):
        self.start = pymupdf.Point(pt)

    def move(self, page, pt):
        if self.start is not None:
            self.view.set_preview((page, self.preview_kind, self.start, pymupdf.Point(pt)))

    def release(self, page, pt):
        start, self.start = self.start, None
        self.view.set_preview(None)
        if start is not None:
            self.dragged(page, start, pymupdf.Point(pt))

    def cancel(self):
        self.start = None
        super().cancel()

    def dragged(self, page, a, b):
        raise NotImplementedError


def _rect(a, b) -> pymupdf.Rect:
    return pymupdf.Rect(min(a.x, b.x), min(a.y, b.y), max(a.x, b.x), max(a.y, b.y))


def _look_args(look: dict) -> dict:
    """The style of a text being committed, as the keyword arguments the add_* functions take (the size, colour and line come separately)."""
    return {k: look[k] for k in ("font", "fill", "align", "bold", "italic", "underline")}


def is_typing(event) -> bool:
    """A key that types a character (not a shortcut)."""
    return bool(event.text()) and event.text().isprintable() and not event.modifiers() & (
        Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier)


class TypewriterTool(Tool):
    kind = "typewriter"
    cursor = Qt.CursorShape.IBeamCursor
    returns_to_select = False  # stays on, so the next click starts the next text

    def key(self, event) -> bool:
        if is_typing(event):  # no text is open: say so, rather than swallow what was typed
            self.tab.window().statusBar().showMessage("Click on the page where the text should go, then type.", 6000)
            return True
        return False

    def press(self, page, pt):
        if self.tab.select_tool.edit_at(page, pt, select_it=False):  # a click on a text edits it, with the cursor at the clicked letter
            return
        s, color = self.style(), self.style().color_for("text")
        pt = click_origin(pt, s.fontsize, s.font, s.bold, s.italic)  # the click is the middle of the first line
        box = pymupdf.Rect(pt[0], pt[1], pt[0] + 160, pt[1] + s.fontsize * 1.6)
        st = dict(font=s.font, fill=s.fill, align=s.align, bold=s.bold, italic=s.italic, underline=s.underline, width=0)  # the bar and Ctrl+B/I/U change it
        self.view.edit_text(page, box, "", s.fontsize, color,
                            lambda text, look: text.strip() and self.commit(page, lambda p: add_text(p, pt, text, look["fontsize"], look["color"], 0,
                                                                                                  **_look_args(look))),
                            style=st, escape_keeps=True, wrap=False)


class BoxTool(_DragTool):
    returns_to_select = False  # stays on for the next box
    kind = "box"

    def dragged(self, page, a, b):
        r = _rect(a, b)
        if r.width < MIN_DRAG and r.height < MIN_DRAG:
            r = pymupdf.Rect(a.x, a.y, a.x + 160, a.y + 50)  # a click makes a default-sized box
        s, color = self.style(), self.style().color_for("shape")
        st = dict(font=s.font, fill=s.fill, align=s.align, bold=s.bold, italic=s.italic, underline=s.underline, width=s.width)
        self.view.edit_text(page, r, "", s.fontsize, color,
                            lambda text, look: text.strip() and self.commit(page, lambda p: add_box(p, r, text, look["fontsize"], look["color"], look["width"],
                                                                                                  **_look_args(look))),
                            style=st, escape_keeps=True)


class CalloutTool(_DragTool):
    """Drag the box, then click the spot the arrow points at, then type."""
    kind = "callout"

    def __init__(self, tab):
        super().__init__(tab)
        self.box = None
        self.page = None

    def dragged(self, page, a, b):
        r = _rect(a, b)
        if r.width < MIN_DRAG and r.height < MIN_DRAG:
            r = pymupdf.Rect(a.x, a.y, a.x + 160, a.y + 50)
        self.box, self.page = r, page
        self.view.set_preview((page, "rect", pymupdf.Point(r.x0, r.y0), pymupdf.Point(r.x1, r.y1)))

    def press(self, page, pt):
        if self.box is None:
            return super().press(page, pt)
        box, anchor, box_page, self.box = self.box, pymupdf.Point(pt), self.page, None
        self.view.set_preview(None)
        if page != box_page:
            return
        s, color = self.style(), self.style().color_for("shape")
        st = dict(font=s.font, fill=s.fill, align=s.align, bold=s.bold, italic=s.italic, underline=s.underline, width=s.width)
        self.view.edit_text(page, box, "", s.fontsize, color,
                            lambda text, look: text.strip() and self.commit(page, lambda p: add_callout(p, box, text, anchor, look["fontsize"], look["color"],
                                                                                                       look["width"], **_look_args(look))),
                            style=st, escape_keeps=True)

    def release(self, page, pt):
        if self.start is None:  # the click that set the anchor
            return
        super().release(page, pt)

    def key(self, event):
        if event.key() == Qt.Key.Key_Escape and self.box is not None:
            self.cancel()
            return True
        return False

    def cancel(self):
        self.box = None
        super().cancel()


class ShapeTool(_DragTool):
    kind = "shape"

    def __init__(self, tab, shape="rect"):
        super().__init__(tab)
        self.shape = shape
        self.preview_kind = {"line": "line", "arrow": "line", "ellipse": "ellipse"}.get(shape, "rect")

    def dragged(self, page, a, b):
        if a.distance_to(b) < MIN_DRAG:
            return
        s = self.style()
        self.commit(page, lambda p: add_shape(p, self.shape, a, b, s.color_for("shape"), s.width))


class StampTool(Tool):
    kind = "stamp"

    def __init__(self, tab, stamp):
        super().__init__(tab)
        self.stamp = stamp  # a built-in index or a picture path
        self.start = None

    def press(self, page, pt):
        self.start = pymupdf.Point(pt)

    def move(self, page, pt):
        if self.start is not None:
            self.view.set_preview((page, "rect", self.start, pymupdf.Point(pt)))

    def default_rect(self, pt) -> pymupdf.Rect:
        w, h = 160, 60
        if isinstance(self.stamp, str):  # a picture keeps its shape
            pix = pymupdf.Pixmap(self.stamp)
            w, h = 150, 150 * pix.height / pix.width
        return pymupdf.Rect(pt.x - w / 2, pt.y - h / 2, pt.x + w / 2, pt.y + h / 2)

    def release(self, page, pt):
        start, self.start = self.start, None
        self.view.set_preview(None)
        if start is None:
            return
        end = pymupdf.Point(pt)
        r = self.default_rect(start) if start.distance_to(end) < MIN_DRAG * 2 else _rect(start, end)
        self.commit(page, lambda p: add_stamp(p, r, self.stamp))

    def cancel(self):
        self.start = None
        super().cancel()


class _ClickTool(Tool):
    def press(self, page, pt):
        self.place(page, pymupdf.Point(pt))

    def place(self, page, pt):
        raise NotImplementedError


class CheckTool(_ClickTool):
    kind = "check"

    def place(self, page, pt):
        r = pymupdf.Rect(pt.x - CHECK_SIZE / 2, pt.y - CHECK_SIZE / 2, pt.x + CHECK_SIZE / 2, pt.y + CHECK_SIZE / 2)
        self.commit(page, lambda p: add_check(p, r))


class CrossTool(CheckTool):
    kind = "cross"

    def place(self, page, pt):
        r = pymupdf.Rect(pt.x - CHECK_SIZE / 2, pt.y - CHECK_SIZE / 2, pt.x + CHECK_SIZE / 2, pt.y + CHECK_SIZE / 2)
        self.commit(page, lambda p: add_cross(p, r))


class DateTool(_ClickTool):
    kind = "date"
    cursor = Qt.CursorShape.IBeamCursor

    def place(self, page, pt):
        s = self.style()
        pt = click_origin(pt, s.fontsize, s.font, s.bold, s.italic)
        self.commit(page, lambda p: add_date(p, pt, s.fontsize, color=s.color_for("text"), font=s.font, bold=s.bold, italic=s.italic,
                                             underline=s.underline))


class RedactTool(_DragTool):
    """Drag a box over what to hide. A drag along a line of text marks the words it crosses."""
    kind = "redact"
    returns_to_select = False

    def dragged(self, page, a, b):
        r = _rect(a, b)
        if r.height < 6 or r.width < 6:  # a line drag: snap to the words under it
            hit = r + (-2, -2, 2, 2)
            words = [w[0] for w in TextSelectTool._read(self.tab.pdf.doc[page]) if w[0].intersects(hit)]
            if not words:
                return
            r = pymupdf.Rect(words[0])
            for w in words[1:]:
                r |= w
        self.commit(page, lambda p: mark_redaction(p, r))


class SelectTool(Tool):
    """The one pointer tool. Press on a mark selects it (drag to move, drag a handle to resize, Delete removes,
    double-click edits text); press anywhere else and drag selects text (Ctrl+C copies); a click on empty page clears both."""
    kind = "select"
    cursor = Qt.CursorShape.ArrowCursor
    returns_to_select = False
    SIZE_CURSORS = {"tl": Qt.CursorShape.SizeFDiagCursor, "br": Qt.CursorShape.SizeFDiagCursor,
                    "tr": Qt.CursorShape.SizeBDiagCursor, "bl": Qt.CursorShape.SizeBDiagCursor,
                    "t": Qt.CursorShape.SizeVerCursor, "b": Qt.CursorShape.SizeVerCursor,
                    "l": Qt.CursorShape.SizeHorCursor, "r": Qt.CursorShape.SizeHorCursor}

    def __init__(self, tab):
        super().__init__(tab)
        self.page = self.xref = None
        self.text = tab.text_tool  # the tab's own text selection: Copy and Mark for redaction read it there
        self._text_start = None  # (page, point) of a press that may turn into a text drag
        self._dragging_text = False
        self._words = {}  # page -> word rects, for the I-beam cursor; dropped when the document changes
        self._drag = None  # (mode, start point, original rect)
        self._keep = None  # PyMuPDF frees an annotation's page when the page object goes: always hold it while using the annotation
        tab.changed.connect(self._draw)
        tab.changed.connect(self._words.clear)

    @property
    def crosses_pages(self) -> bool:
        """A text drag follows the pointer onto other pages and scrolls past the edge; dragging a mark stays on its page."""
        return self._text_start is not None

    def _pg(self, page):
        self._keep = self.tab.pdf.doc[page]
        return self._keep

    # ---- the selected mark ----------------------------------------------------------------------

    def _annot(self):
        if self.xref is None:
            return None
        try:
            return self._pg(self.page).load_annot(self.xref)
        except Exception:  # the page or the mark is gone (undo, page delete)
            return None

    def _rect(self) -> pymupdf.Rect | None:
        a = self._annot()
        return None if a is None else mark_box(self._keep, a)

    def _draw(self, rect=None):
        rect = rect or self._rect()
        if rect is None:
            self.page = self.xref = None
        self.view.set_frame(self.page, rect)
        self.tab.selectionChanged.emit()  # the mark may have changed (undo) or gone: the bar shows what is there now

    def select(self, page, annot):
        self.page, self.xref = page, annot.xref if annot else None
        self.text.clear()  # one selection at a time
        self._draw()

    def deselect(self):
        self.page = self.xref = self._drag = None
        self.view.set_frame(None, None)
        self.tab.selectionChanged.emit()

    def selected_style(self) -> dict | None:
        """What the mark bar shows for the selected mark: its text style, or colour and width for a shape. None if nothing is selected."""
        a = self._annot()
        if a is None:
            return None
        style = text_style(a)
        if style is not None:
            return style
        stroke = a.colors["stroke"]
        return dict(color=tuple(stroke) if stroke else (1.0, 0.0, 0.0), width=a.border["width"])

    def selected(self):
        return self._annot()

    def apply_style(self, **changed):
        """A value changed in the mark bar: give it to the selected mark, as one undo step (color, width, fontsize, font, fill, align)."""
        if self._annot() is None:
            return
        self.tab.pdf.checkpoint()
        set_mark_style(self._annot(), **changed)
        self.tab.refresh([self.page])

    # ---- mouse and keys -------------------------------------------------------------------------

    def _handle_at(self, rect, pt):
        tol = 7 / self.view.zoom
        xs, ys = (rect.x0, (rect.x0 + rect.x1) / 2, rect.x1), (rect.y0, (rect.y0 + rect.y1) / 2, rect.y1)
        pos = {"tl": (xs[0], ys[0]), "t": (xs[1], ys[0]), "tr": (xs[2], ys[0]), "r": (xs[2], ys[1]),
               "br": (xs[2], ys[2]), "b": (xs[1], ys[2]), "bl": (xs[0], ys[2]), "l": (xs[0], ys[1])}
        return next((h for h in HANDLES if abs(pt[0] - pos[h][0]) <= tol and abs(pt[1] - pos[h][1]) <= tol), None)

    def press(self, page, pt):
        pt = pymupdf.Point(pt)
        self._text_start, self._dragging_text = None, False
        rect = self._rect()
        if rect is not None and page == self.page:
            handle = self._handle_at(rect, pt)
            if handle:
                self._drag = (handle, pt, rect)
                return
        hit = mark_at(self._pg(page), pt)
        if hit is None:
            self.deselect()
            self._text_start = (page, pt)  # a click clears the text selection, a drag makes a new one
            return
        self.select(page, hit)
        self._drag = ("move", pt, self._rect())

    def _new_rect(self, pt) -> pymupdf.Rect:
        mode, start, r = self._drag
        dx, dy = pt.x - start.x, pt.y - start.y
        if mode == "move":
            return r + (dx, dy, dx, dy)
        x0, y0, x1, y1 = r
        if "l" in mode:
            x0 = min(x0 + dx, x1 - MIN_SIZE)
        if "r" in mode:
            x1 = max(x1 + dx, x0 + MIN_SIZE)
        if "t" in mode:
            y0 = min(y0 + dy, y1 - MIN_SIZE)
        if "b" in mode:
            y1 = max(y1 + dy, y0 + MIN_SIZE)
        return pymupdf.Rect(x0, y0, x1, y1)

    def move(self, page, pt):
        if self._text_start is not None:
            start_page, start = self._text_start
            if not self._dragging_text and (page != start_page or pymupdf.Point(pt).distance_to(start) >= MIN_DRAG):
                self.text.press(start_page, start)
                self._dragging_text = True
            if self._dragging_text:
                self.text.move(page, pt)
        elif self._drag:
            self.view.set_frame(self.page, self._new_rect(pymupdf.Point(pt)))

    def release(self, page, pt):
        if self._text_start is not None:
            dragged, self._text_start, self._dragging_text = self._dragging_text, None, False
            if dragged:
                self.text.release(page, pt)
                if not self.text.text() and is_scan(self.tab.pdf.doc[page]):
                    self.tab.window().statusBar().showMessage(SCAN_HINT, 8000)  # nothing to select, and the reason is not visible
            else:
                self.text.clear()
            return
        if not self._drag:
            return
        new, old = self._new_rect(pymupdf.Point(pt)), self._drag[2]
        self._drag = None
        if max(abs(new.x0 - old.x0), abs(new.y0 - old.y0), abs(new.x1 - old.x1), abs(new.y1 - old.y1)) < 0.5:
            self._draw()
            return
        self.tab.pdf.checkpoint()
        annot = self._annot()
        move_mark(self._keep, annot, new)
        self.tab.refresh([self.page])

    def double_click(self, page, pt):
        self.edit_at(page, pt)

    def edit_at(self, page, pt, select_it=True) -> bool:
        """Edit the text mark under the point (None of ours, or not a text: False), with the cursor at the clicked letter."""
        hit = mark_at(self._pg(page), pymupdf.Point(pt))
        if hit is None or hit.type[1] != "FreeText":
            return False
        self._edit(page, hit, select_it, pt)
        return True

    def _edit(self, page, hit, select_it=True, cursor_at=None):
        xref, old, st, typewriter = hit.xref, _plain(hit.info["content"]), text_style(hit), is_typewriter(hit)
        base, pitch = layout_of(hit)
        where, frame = mark_box(self._keep, hit), edit_frame(self._keep, hit)  # (before select: it looks the page up again, and `hit` goes with the old one)
        if select_it:
            self.select(page, hit)
        if self.tab.mark_bar is not None:
            self.tab.mark_bar.show_style(st)  # the bar shows this text, and what is changed there is for it (not for new texts)
        edit = dict(font=st["font"], fill=st["fill"], align=st["align"], width=st["width"], baseline=base, pitch=pitch,
                    **{k: st[k] for k in ("bold", "italic", "underline")})  # the bar and Ctrl+B/I/U change it while typing

        def done():
            self.tab.selectionChanged.emit()  # the bar goes back to showing the selection, or what new texts will get

        def commit(text, look):
            changed = {k: look[k] for k in ("font", "fontsize", "color", "fill", "align", "width", "bold", "italic", "underline") if look[k] != st[k]}
            if text.strip() and (text != old or changed):
                self._set_text(page, xref, text, changed)
            done()
        self.view.edit_text(page, where, old, st["fontsize"], st["color"], commit, on_cancel=done, style=edit,
                            frame=frame, cover=True, cursor_at=cursor_at, wrap=not typewriter)

    def _set_text(self, page, xref, text, changed=None):
        """Text and style together, one undo step."""
        self.tab.pdf.checkpoint()
        pg = self._pg(page)
        annot = pg.load_annot(xref)
        if changed:
            set_text_style(annot, **changed)
        set_mark_text(annot, text)
        self.tab.refresh([page])

    def key(self, event) -> bool:
        k = event.key()
        letter = {Qt.Key.Key_B: "bold", Qt.Key.Key_I: "italic", Qt.Key.Key_U: "underline"}.get(k)
        if letter and event.modifiers() == Qt.KeyboardModifier.ControlModifier and self.tab.mark_bar is not None:
            a = self._annot()
            if a is not None and a.type[1] == "FreeText":
                self.tab.mark_bar.toggle(letter)
                return True
        if k in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self._annot() is not None:
            page, xref = self.page, self.xref
            self.tab.pdf.checkpoint()
            pg = self._pg(page)
            delete_mark(pg, pg.load_annot(xref))
            self.page = self.xref = None
            self.tab.refresh([page])
            return True
        if k == Qt.Key.Key_Escape and self.xref is not None:
            self.deselect()
            return True
        a = self._annot()
        if a is not None and a.type[1] == "FreeText" and k == Qt.Key.Key_F2:  # F2 edits the selected text, cursor at the end
            self._edit(self.page, a)
            self.view.editor.moveCursor(QTextCursor.MoveOperation.End)
            return True
        if a is not None and a.type[1] == "FreeText" and is_typing(event):  # typing on a selected text edits it, as in Foxit
            self._edit(self.page, a)
            self.view.editor.insertPlainText(event.text())
            return True
        return self.text.key(event)  # Esc clears a text selection

    def hover(self, page, pt):
        """The cursor for a press at this point: size arrows on a handle, move arrows on a mark, I-beam on text."""
        pt = pymupdf.Point(pt)
        rect = self._rect()
        if rect is not None and page == self.page:
            handle = self._handle_at(rect, pt)
            if handle:
                return self.SIZE_CURSORS[handle]
        if mark_at(self._pg(page), pt) is not None:
            return Qt.CursorShape.SizeAllCursor
        if page not in self._words:
            self._words[page] = [w[0] for w in self.text._read(self.tab.pdf.doc[page])]
        if any(r.contains(pt) for r in self._words[page]):
            return Qt.CursorShape.IBeamCursor
        return Qt.CursorShape.ArrowCursor

    def cancel(self):
        self.deselect()
        self._text_start, self._dragging_text = None, False
        self.text.cancel()

