"""The left panel: page pictures and, when the file has them, bookmarks."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QStackedWidget, QTabBar, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget


class SidePanel(QWidget):
    picked = Signal(int)  # a bookmark: the page it leads to

    def __init__(self, thumbs, parent=None):
        super().__init__(parent)
        self.tab_bar = QTabBar()
        self.tab_bar.setExpanding(True)
        self.tab_bar.setDrawBase(False)
        for name in ("Pages", "Bookmarks"):
            self.tab_bar.addTab(name)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(12)
        self.stack = QStackedWidget()
        self.stack.addWidget(thumbs)
        self.stack.addWidget(self.tree)
        self.tab_bar.currentChanged.connect(self.stack.setCurrentIndex)
        self.tree.itemClicked.connect(self._pick)
        self.tree.itemActivated.connect(self._pick)  # Enter
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.tab_bar)
        lay.addWidget(self.stack)
        self.setFixedWidth(thumbs.width())
        self._shown = None

    def set_bookmarks(self, entries):
        if entries == self._shown:
            return  # keep what is opened and where it is scrolled to
        self._shown = entries
        self.tree.clear()
        parents = []  # (level, item)
        for level, title, page in entries:
            item = QTreeWidgetItem([title])
            item.setToolTip(0, title)
            item.setData(0, Qt.ItemDataRole.UserRole, page)
            while parents and parents[-1][0] >= level:
                parents.pop()
            parents[-1][1].addChild(item) if parents else self.tree.addTopLevelItem(item)
            parents.append((level, item))
        self.tree.expandAll()
        self.tab_bar.setVisible(bool(entries))
        if not entries:
            self.tab_bar.setCurrentIndex(0)

    def _pick(self, item, _column=0):
        self.picked.emit(item.data(0, Qt.ItemDataRole.UserRole))
