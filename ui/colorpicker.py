"""ColorMenu: the drop-down colour picker of the mark bar, laid out like the one in MS Office."""
from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QColorDialog, QGridLayout, QHBoxLayout, QLabel, QMenu, QSpinBox, QToolButton, QVBoxLayout, QWidget, QWidgetAction

from ui import theme

COLUMNS = 10
TINTS = (("", 0.0), (", lighter 80%", 0.8), (", lighter 60%", 0.6), (", lighter 40%", 0.4), (", darker 25%", -0.25), (", darker 50%", -0.5))


def swatch(color: str | None, size=16) -> QIcon:
    """A square of the colour; with None, a white square struck through (nothing is painted)."""
    pix = QPixmap(size, size)
    pix.fill(QColor(color) if color else QColor(theme.WHITE))
    p = QPainter(pix)
    p.setPen(QPen(QColor(theme.BORDER), 1))
    p.drawRect(0, 0, size - 1, size - 1)
    if not color:
        p.setPen(QPen(QColor(theme.RED), 2))
        p.drawLine(1, size - 2, size - 2, 1)
    p.end()
    return QIcon(pix)


def tint(hex_: str, amount: float) -> str:
    """Mixed with white (amount above 0) or black (below 0)."""
    c = QColor(hex_)
    to = 255 if amount > 0 else 0
    return QColor(*(round(v + (to - v) * abs(amount)) for v in (c.red(), c.green(), c.blue()))).name().upper()


class ColorMenu(QMenu):
    """`options()` says what to offer each time the menu opens: highlighter (bool), recent (hex list), none (label or None),
    see_through (percent, or None for no box), current (hex or None, where "More colours…" starts)."""
    picked = Signal(object)  # "#RRGGBB", or None for no fill / no line
    see_through = Signal(int)

    def __init__(self, options, parent=None):
        super().__init__(parent)
        self.options = options
        self._buttons: list[tuple[str, QToolButton]] = []
        self.more_button = self.see_through_box = None
        self.aboutToShow.connect(self.build)
        self.build()

    def buttons(self, section: str | None = None) -> list[QToolButton]:
        return [b for s, b in self._buttons if section in (None, s)]

    def build(self):
        o = self.options()
        self.clear()
        self._buttons = []
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(4)
        if o.get("highlighter"):
            self._row(lay, "Highlighter colours", "highlighter", theme.HIGHLIGHTER_COLORS.items())
        self._row(lay, "Colours", "theme", [(name + suffix, tint(hex_, amount))
                                            for suffix, amount in TINTS for name, hex_ in theme.THEME_COLORS.items()])
        self._row(lay, "Standard colours", "standard", theme.STANDARD_COLORS.items())
        if o.get("recent"):
            self._row(lay, "Recent colours", "recent", [(h, h) for h in o["recent"]])
        if o.get("none"):
            button = self._button("none", o["none"], None)
            button.setText(o["none"])
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            lay.addWidget(button)
        self.more_button = QToolButton()
        self.more_button.setText("More colours… (any colour)")
        self.more_button.setAutoRaise(True)
        self.more_button.clicked.connect(lambda: self._more(o.get("current")))
        lay.addWidget(self.more_button)
        self.see_through_box = None
        if o.get("see_through") is not None:
            line = QHBoxLayout()
            line.addWidget(QLabel("See-through:"))
            box = self.see_through_box = QSpinBox()
            box.setRange(0, 90)
            box.setSingleStep(10)
            box.setSuffix("%")
            box.setKeyboardTracking(False)
            box.setValue(o["see_through"])
            box.valueChanged.connect(self.see_through.emit)
            line.addWidget(box)
            line.addStretch()
            lay.addLayout(line)
        action = QWidgetAction(self)
        action.setDefaultWidget(body)
        self.addAction(action)

    def _button(self, section, name, hex_) -> QToolButton:
        button = QToolButton()
        button.setToolTip(name)
        button.setIcon(swatch(hex_))
        button.setIconSize(QSize(16, 16))
        button.setAutoRaise(True)
        button.clicked.connect(lambda _=False: self._pick(hex_))
        self._buttons.append((section, button))
        return button

    def _row(self, lay, title, section, colours):
        lay.addWidget(QLabel(title))
        grid = QGridLayout()
        grid.setSpacing(1)
        for i, (name, hex_) in enumerate(colours):
            grid.addWidget(self._button(section, name, hex_), i // COLUMNS, i % COLUMNS)
        grid.setColumnStretch(COLUMNS, 1)
        lay.addLayout(grid)

    def _pick(self, hex_):
        self.close()
        self.picked.emit(hex_)

    def _more(self, current):
        self.close()
        c = QColorDialog.getColor(QColor(current or theme.WHITE), self.parentWidget(), "Choose a colour")
        if c.isValid():
            self.picked.emit(c.name().upper())
