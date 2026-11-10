"""ThumbPanel: a column of page pictures, drawn only when they scroll into view."""
import pymupdf
from PySide6.QtCore import QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QAbstractItemView, QListView, QListWidget, QListWidgetItem, QMenu, QStyle, QStyledItemDelegate

from ui import theme
from ui.pageview import to_qpixmap

RENDER_BATCH = 4  # pictures drawn per pass
THUMB = QSize(110, 150)
CELL = QSize(THUMB.width() + 24, THUMB.height() + 32)
# (action name, menu text) for the right-click menu; None is a separator
MENU = [("rotate_left", "Rotate left"), ("rotate_right", "Rotate right"), ("rotate_180", "Rotate 180°"), None,
        ("delete", "Delete"), ("extract", "Extract to a new file…"), None,
        ("insert_file", "Insert pages from a file…"), ("insert_blank_before", "Insert a blank page before"),
        ("insert_blank_after", "Insert a blank page after"), ("replace_file", "Replace with pages from a file…")]


class ThumbDelegate(QStyledItemDelegate):
    """A page picture, a navy frame when selected, and the page number (on a gold badge when selected)."""

    def sizeHint(self, option, index):
        return CELL

    def paint(self, painter, option, index):
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        painter.save()
        icon = index.data(Qt.ItemDataRole.DecorationRole)
        pic = QRect(0, 0, THUMB.width(), THUMB.height())
        pic.moveCenter(option.rect.center())
        pic.moveTop(option.rect.top() + 6)
        if icon is not None:
            icon.paint(painter, pic)
        if selected:
            pen = QPen(QColor(theme.NAVY))
            pen.setWidth(3)
            painter.setPen(pen)
            painter.drawRect(pic.adjusted(-2, -2, 2, 2))
        label = QRect(0, 0, 34, 18)
        label.moveCenter(option.rect.center())
        label.moveBottom(option.rect.bottom() - 4)
        if selected:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.GOLD))
            painter.drawRoundedRect(label, 4, 4)
        painter.setPen(QColor(theme.NAVY if selected else theme.SLATE))
        font = QFont(painter.font())
        font.setBold(selected)
        painter.setFont(font)
        painter.drawText(label, Qt.AlignmentFlag.AlignCenter, str(index.data(Qt.ItemDataRole.DisplayRole)))
        painter.restore()


class ThumbPanel(QListWidget):
    pageClicked = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setFlow(QListView.Flow.TopToBottom)
        self.setWrapping(False)
        self.setMovement(QListView.Movement.Free)  # Free lets a drag start; dropEvent turns it into a page move
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDropIndicatorShown(True)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setIconSize(THUMB)
        self.setGridSize(CELL)
        self.setItemDelegate(ThumbDelegate(self))
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setFixedWidth(THUMB.width() + 24 + 22)
        self.tab = None  # the DocTab, set by it: page actions are done there
        self._doc = None
        self._done: set[int] = set()
        self._drop_to = None  # while dragging: the page the dragged pages would come before
        blank = QPixmap(THUMB)
        blank.fill(QColor(theme.WHITE))
        self._blank = QIcon(blank)
        self._timer = QTimer(self, singleShot=True, interval=10)
        self._timer.timeout.connect(self._render_visible)
        self.verticalScrollBar().valueChanged.connect(self._scrolled)
        self.verticalScrollBar().setSingleStep(10)  # a wheel click scrolls 3 steps: 30 px, not Qt's 60
        self.itemClicked.connect(lambda item: self.pageClicked.emit(self.row(item)))

    def set_document(self, doc, pages=None):
        """New or changed document. With `pages` (and the same page count) only those pictures are redrawn."""
        same = self._doc is not None and doc.page_count == self.count()
        self._doc = doc
        if pages is not None and same:
            self._done -= set(pages)
        else:
            self.clear()
            self._done.clear()
            for i in range(doc.page_count):
                self.addItem(QListWidgetItem(self._blank, str(i + 1)))
        self._render_visible()

    def _render_visible(self):
        if self._doc is None:
            return
        height = self.viewport().height()
        first = max(0, self.verticalScrollBar().value() // CELL.height() - 2)  # rows above the window are skipped
        wanted = []
        for row in range(first, self.count()):
            rect = self.visualItemRect(self.item(row))
            if rect.bottom() < -THUMB.height():
                continue
            if rect.top() > height + THUMB.height():  # one screenful ahead is drawn too
                break
            if row not in self._done and row < self._doc.page_count:
                on_screen = rect.bottom() >= 0 and rect.top() <= height
                wanted.append((not on_screen, row))
        wanted.sort()  # pages you can see first
        for _, row in wanted[:RENDER_BATCH]:
            page = self._doc[row]
            z = min(THUMB.width() / page.rect.width, THUMB.height() / page.rect.height)
            pic = to_qpixmap(page.get_pixmap(matrix=pymupdf.Matrix(z, z), alpha=False))
            p = QPainter(pic)  # a thin edge, so a white page shows against the white panel
            p.setPen(QColor(theme.BORDER))
            p.drawRect(pic.rect().adjusted(0, 0, -1, -1))
            p.end()
            self.item(row).setIcon(QIcon(pic))
            self._done.add(row)
        if len(wanted) > RENDER_BATCH:  # a few at a time, so the list keeps scrolling; the rest follow at once
            self._timer.start(0)

    def _scrolled(self):
        if not self._timer.isActive():  # draw while scrolling, not only after it stops
            self._timer.start()

    # ---- page actions: right-click menu, drag to reorder ------------------------------------------

    def action(self, name: str):
        """Do a page action (a name from MENU) on the selected pages."""
        self.tab.page_action(name, self.selected())

    def context_menu(self) -> QMenu:
        menu = QMenu(self)
        for entry in MENU:
            if entry is None:
                menu.addSeparator()
            else:
                name, text = entry
                menu.addAction(text, lambda n=name: self.action(n))
        return menu

    def contextMenuEvent(self, e):
        item = self.itemAt(e.pos())
        if item is not None and not item.isSelected():
            self.clearSelection()
            item.setSelected(True)
        if self.selectedItems():
            self.context_menu().exec(e.globalPos())

    def simulate_move(self, pages: list[int], to: int):
        """Move pages so they come before original page `to` (`to` = page count puts them last)."""
        n = self.count()
        moved = sorted(set(pages))
        rest = [i for i in range(n) if i not in moved]
        pos = sum(1 for i in rest if i < to)
        order = rest[:pos] + moved + rest[pos:]
        if order != list(range(n)):
            self.tab.move_pages_to(order, [order.index(p) for p in moved])

    # A real drag asks "may I drop here?" (enter, then move) before it ever sends the drop. Qt's own answer is no for
    # this list (icon mode, free movement), which showed the no-entry cursor; so the panel answers itself, and
    # draws the line where the pages will land.
    def _own_drag(self, e) -> bool:
        return e.mimeData().hasFormat(self.mimeTypes()[0]) and self._doc is not None

    def _drop_row(self, pos) -> int:
        """The page the dragged pages would come before (the page count = at the end)."""
        idx = self.indexAt(pos)
        if idx.isValid():
            return idx.row() + (1 if pos.y() > self.visualRect(idx).center().y() else 0)
        return self.count() if pos.y() > 0 else 0

    def drop_line_y(self):
        """Where the drop line is drawn (a viewport y), or None when nothing is being dragged over the panel."""
        if self._drop_to is None:
            return None
        if self._drop_to >= self.count():
            return self.visualItemRect(self.item(self.count() - 1)).bottom()
        return self.visualItemRect(self.item(self._drop_to)).top()

    def _drag_over(self, e):
        if not self._own_drag(e):
            e.ignore()
            return
        self._drop_to = self._drop_row(e.position().toPoint())
        e.setDropAction(Qt.DropAction.MoveAction)
        e.accept()
        self.startAutoScroll()  # a long list scrolls when the pointer is at its edge
        self.viewport().update()

    def dragEnterEvent(self, e):
        self._drag_over(e)

    def dragMoveEvent(self, e):
        self._drag_over(e)

    def dragLeaveEvent(self, e):
        self._drop_to = None
        self.stopAutoScroll()
        self.viewport().update()

    def paintEvent(self, e):
        super().paintEvent(e)
        y = self.drop_line_y()
        if y is not None:
            p = QPainter(self.viewport())
            pen = QPen(QColor(theme.GOLD))
            pen.setWidth(4)
            p.setPen(pen)
            y = min(max(y, 2), self.viewport().height() - 2)  # a line on the very edge would be half cut off
            p.drawLine(4, y, self.viewport().width() - 4, y)
            p.end()

    def dropEvent(self, e):
        """Qt would move the list items itself; the document is moved instead and the list rebuilt from it."""
        to = self._drop_row(e.position().toPoint())
        self._drop_to = None
        self.stopAutoScroll()
        e.setDropAction(Qt.DropAction.IgnoreAction)
        e.accept()
        self.simulate_move(self.selected(), to)

    def rendered_count(self) -> int:
        return len(self._done)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._timer.start()

    def select(self, pages: list[int]):
        self.clearSelection()
        for p in pages:
            self.item(p).setSelected(True)
        if pages:
            self.scrollToItem(self.item(pages[0]))

    def selected(self) -> list[int]:
        return sorted(self.row(i) for i in self.selectedItems())

    def set_current(self, page: int):
        """Follow the main view: select the page unless the user has picked several."""
        if self.count() == 0:
            return
        if len(self.selectedItems()) <= 1:
            self.blockSignals(True)
            self.clearSelection()
            self.item(page).setSelected(True)
            self.blockSignals(False)
        self.scrollToItem(self.item(page), QAbstractItemView.ScrollHint.EnsureVisible)
