"""TextSelectTool: drag over words, on one page or across several; the words between the first and last, in reading order, are selected."""
import pymupdf
from PySide6.QtCore import Qt

from pdfcore.marks import to_displayed


def _distance(rect: pymupdf.Rect, pt: pymupdf.Point) -> float:
    dx = max(rect.x0 - pt.x, 0, pt.x - rect.x1)
    dy = max(rect.y0 - pt.y, 0, pt.y - rect.y1)
    return (dx * dx + dy * dy) ** 0.5


class TextSelectTool:
    kind = "text"
    cursor = Qt.CursorShape.IBeamCursor
    crosses_pages = True  # a drag follows the pointer onto other pages

    def __init__(self, tab):
        self.tab = tab
        self.page = None  # the page the drag started on
        self.pages: dict[int, list[tuple]] = {}  # page -> its words: (displayed rect, text, (block, line)) in reading order
        self.first = self.last = None  # (page, index into that page's words)
        self._dragging = False

    @property
    def words(self) -> list[tuple]:
        return self.pages.get(self.page, [])

    def _words(self, page) -> list[tuple]:
        if page not in self.pages:
            self.pages[page] = self._read(self.tab.pdf.doc[page])
        return self.pages[page]

    # ---- the tool interface used by PageView ----------------------------------------------------

    def press(self, page, pt):
        self.pages = {}
        self.page = page
        self.first = self.last = self._nearest(page, pt)
        self._dragging = True
        self._show()

    def move(self, page, pt):
        if self._dragging:
            near = self._nearest(page, pt)
            if near is not None:  # a page with no text keeps the selection as it was
                if self.first is None:  # the press landed on a page with no text
                    self.first = near
                self.last = near
                self._show()

    def release(self, page, pt):
        self.move(page, pt)
        self._dragging = False

    def key(self, event) -> bool:
        if event.key() == Qt.Key.Key_Escape and self.first is not None:
            self.clear()
            return True
        return False

    def cancel(self):
        self._dragging = False

    @staticmethod
    def _read(page) -> list[tuple]:
        """The page's words as (displayed rect, text, line id), in reading order as the page is displayed.
        get_text sorts in unrotated space, which scrambles /Rotate pages, so lines are ordered here instead.
        Words keep MuPDF's order inside a line. Works on OCR text layers too."""
        lines: dict[tuple, list] = {}
        for x0, y0, x1, y1, text, block, line, no in page.get_text("words"):
            lines.setdefault((block, line), []).append((no, to_displayed(page, pymupdf.Rect(x0, y0, x1, y1)), text))
        # shortcut: lines whose tops are within about 3 pt count as one row and go left to right; upgrade for tight columns
        ordered = sorted(lines.items(), key=lambda kv: (round(min(r.y0 for _, r, _ in kv[1]) / 3), min(r.x0 for _, r, _ in kv[1])))
        return [(rect, text, key) for key, ws in ordered for _, rect, text in sorted(ws, key=lambda w: w[0])]

    # ---- the selection --------------------------------------------------------------------------

    def _nearest(self, page, pt):
        words = self._words(page)
        if not words:
            return None
        return page, min(range(len(words)), key=lambda i: _distance(words[i][0], pt))

    def _chosen(self) -> dict[int, list[tuple]]:
        """page -> the words between the first and last, in reading order, over every page in between."""
        if self.first is None or self.last is None:
            return {}
        (pa, ia), (pb, ib) = sorted((self.first, self.last))
        out = {}
        for page in range(pa, pb + 1):
            words = self._words(page)
            lo, hi = (ia if page == pa else 0), (ib + 1 if page == pb else len(words))
            if words[lo:hi]:
                out[page] = words[lo:hi]
        return out

    def _show(self):
        self.tab.view.set_selection(self.rects())

    def clear(self):
        self.pages, self.first, self.last, self.page = {}, None, None, None
        self.tab.view.set_selection({})

    def rects(self) -> dict[int, list[pymupdf.Rect]]:
        return {page: [w[0] for w in words] for page, words in self._chosen().items()}

    def text(self) -> str:
        out, prev = [], None
        for page, words in self._chosen().items():
            for _, word, line in words:
                key = (page, line)
                out.append(("\n" if prev is not None and key != prev else " " if prev is not None else "") + word)
                prev = key
        return "".join(out)
