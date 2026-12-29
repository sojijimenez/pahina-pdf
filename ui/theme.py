"""The USAD look: navy is the main colour, gold the accent, red a warning, green "ready". Light theme, Segoe UI.
Every colour in ui/ comes from here (tokens: _working/design/palette.json; where each goes: THEME.md)."""
import sys
from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPalette, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QApplication

NAVY, GOLD, RED, GREEN = "#002060", "#FFC000", "#C00000", "#1B7F3B"
WHITE, BLACK, TEXT, SLATE, BORDER, SURFACE = "#FFFFFF", "#000000", "#161616", "#4B5766", "#CCD5DF", "#F0F4FA"
ORANGE = "#ED8800"  # middle of the accent gradient
FIELD_NAVY, AMBER_TEXT = "#1F497D", "#B27A00"
FONT = "Segoe UI"
# the colour picker starts with these, in this order
MARK_COLORS = [NAVY, GOLD, RED, GREEN, BLACK, SLATE, WHITE]

# Colours offered for marks on the page (data, not the app's look): the picker's rows, as in MS Office.
STANDARD_COLORS = {"Dark red": "#C00000", "Red": "#FF0000", "Orange": "#FFC000", "Yellow": "#FFFF00", "Light green": "#92D050",
                   "Green": "#00B050", "Light blue": "#00B0F0", "Blue": "#0070C0", "Dark blue": "#002060", "Purple": "#7030A0"}
HIGHLIGHTER_COLORS = {"Yellow": "#FFFF00", "Bright green": "#00FF00", "Turquoise": "#00FFFF", "Pink": "#FF00FF",
                      "Light blue": "#00B0F0", "Red": "#FF0000", "Grey": "#C0C0C0"}
THEME_COLORS = {"White": WHITE, "Black": BLACK, "Surface": SURFACE, "Navy": NAVY, "Field navy": FIELD_NAVY,
                "Red": RED, "Orange": ORANGE, "Gold": GOLD, "Green": GREEN, "Slate": SLATE}


def rgba(color: str, percent: int) -> QColor:
    """A token colour at `percent` opacity."""
    c = QColor(color)
    c.setAlpha(round(255 * percent / 100))
    return c


HIGHLIGHT = rgba(GOLD, 45)  # find matches
HIGHLIGHT_NOW = rgba(ORANGE, 55)  # the current match
SELECTION = rgba(NAVY, 30)  # selected text
FIELD_TINT = rgba(NAVY, 18)  # a form field that can be filled
REDACT_FILL = rgba(RED, 20)  # a redaction mark before Apply

QSS = """
QMainWindow, QDialog, QWidget { background: @SURFACE@; color: @TEXT@; }
QDialog { background: @WHITE@; border-top: 3px solid @GOLD@; }
QLabel, QRadioButton, QCheckBox { background: transparent; }
QCheckBox::indicator, QAbstractItemView::indicator, QRadioButton::indicator { width: 13px; height: 13px; border: 2px solid @NAVY@; background: @WHITE@; }
QCheckBox::indicator, QAbstractItemView::indicator { border-radius: 3px; }
QRadioButton::indicator { border-radius: 8px; }
QCheckBox::indicator:checked, QAbstractItemView::indicator:checked { background: @NAVY@; image: url(@TICK@); }
QRadioButton::indicator:checked { background: qradialgradient(cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5, stop:0 @NAVY@, stop:0.55 @NAVY@, stop:0.65 @WHITE@, stop:1 @WHITE@); }
QCheckBox::indicator:disabled, QRadioButton::indicator:disabled { border-color: @BORDER@; }
/* spin boxes are left to the Fusion style: a stylesheet on them removes their arrows */
QToolTip { background: @WHITE@; color: @NAVY@; border: 1px solid @BORDER@; }

QMenuBar { background: @SURFACE@; border-bottom: 1px solid @BORDER@; }
QMenuBar::item { padding: 4px 10px; background: transparent; }
QMenuBar::item:selected { background: @WHITE@; border: 1px solid @BORDER@; }
QMenu { background: @WHITE@; border: 1px solid @BORDER@; }
QMenu::item { padding: 5px 24px; }
QMenu::item:selected { background: @NAVY@; color: @WHITE@; }
QMenu::item:disabled { color: @SLATE@; }
QMenu::separator { height: 1px; background: @BORDER@; margin: 3px 6px; }

QToolBar { background: @SURFACE@; border: none; spacing: 3px; padding: 2px; }
QToolBar::separator { background: @BORDER@; width: 1px; margin: 4px 4px; }
QToolButton { background: transparent; border: 1px solid transparent; border-radius: 6px; padding: 3px; }
QToolButton:hover { background: @WHITE@; border: 1px solid @BORDER@; }
QToolButton:pressed, QToolButton:checked { background: @NAVY@; color: @WHITE@; border: 1px solid @NAVY@; }
QToolButton:disabled { color: @BORDER@; }
QToolButton#qt_toolbar_ext_button { min-width: 18px; color: @NAVY@; font-size: 14pt; font-weight: bold; }
QToolBar#markBar { padding: 0; spacing: 2px; }
QToolBar#markBar QComboBox, QToolBar#markBar QLineEdit { padding: 0 4px; }
QToolBar#markBar QAbstractSpinBox, QToolBar#markBar QToolButton { padding-top: 0; padding-bottom: 0; }
QTabWidget#ribbon QTabBar::tab { min-height: 22px; }
QToolBar#ribbonHolder { padding: 0; spacing: 0; border-bottom: 2px solid @GOLD@; }  /* the one gold line */
QTabWidget#ribbon QToolBar { border: none; }

QTabWidget::pane { border: none; border-top: 1px solid @BORDER@; }
QTabBar::tab { background: @WHITE@; color: @NAVY@; border: 1px solid @BORDER@; border-bottom: none; padding: 5px 12px; margin-right: 2px; }
QTabBar::tab:selected { background: @NAVY@; color: @WHITE@; }
QTabBar::close-button:hover { background: @FIELD_NAVY@; }

QStatusBar { background: @SURFACE@; border-top: 1px solid @BORDER@; }
QStatusBar QLabel { color: @SLATE@; }

QPushButton { background: @WHITE@; color: @NAVY@; border: 1px solid @BORDER@; border-radius: 6px; padding: 4px 14px; }
QPushButton:hover { background: @FIELD_NAVY@; color: @WHITE@; border-color: @FIELD_NAVY@; }
QPushButton:disabled { color: @SLATE@; background: @SURFACE@; }
QPushButton[primary="true"], QMessageBox QPushButton:default { background: @GOLD@; color: @NAVY@; border-color: @GOLD@; font-weight: bold; }
QPushButton[primary="true"]:hover, QMessageBox QPushButton:default:hover { background: @ORANGE@; color: @NAVY@; border-color: @ORANGE@; }
QPushButton[primary="true"]:disabled { background: @SURFACE@; color: @SLATE@; border-color: @BORDER@; }

QLineEdit, QComboBox, QPlainTextEdit { background: @WHITE@; color: @TEXT@; border: 1px solid @BORDER@; border-radius: 3px; padding: 2px 4px; selection-background-color: @NAVY@; selection-color: @WHITE@; }
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus { border: 1px solid @NAVY@; }
QComboBox QAbstractItemView { background: @WHITE@; selection-background-color: @NAVY@; selection-color: @WHITE@; border: 1px solid @BORDER@; }

QTableWidget, QTableView { background: @WHITE@; gridline-color: @BORDER@; border: 1px solid @BORDER@; selection-background-color: @NAVY@; selection-color: @WHITE@; }
QHeaderView::section { background: @SURFACE@; color: @NAVY@; border: none; border-right: 1px solid @BORDER@; border-bottom: 1px solid @BORDER@; padding: 4px; }

QProgressBar { background: @SURFACE@; border: 1px solid @BORDER@; border-radius: 3px; text-align: center; color: @TEXT@; }
QProgressBar::chunk { background: @NAVY@; }

QSplitter::handle { background: @BORDER@; }
QScrollBar:vertical { background: @SURFACE@; width: 12px; margin: 0; }
QScrollBar:horizontal { background: @SURFACE@; height: 12px; margin: 0; }
QScrollBar::handle:vertical { background: @BORDER@; min-height: 28px; border-radius: 4px; margin: 2px; }
QScrollBar::handle:horizontal { background: @BORDER@; min-width: 28px; border-radius: 4px; margin: 2px; }
QScrollBar::handle:hover { background: @SLATE@; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

QListWidget { background: @SURFACE@; border: none; border-right: 1px solid @BORDER@; }
#findbar { background: @SURFACE@; border-top: 1px solid @BORDER@; }
"""


def line_icon(kind: str, color: str = NAVY, size: int = 16) -> QIcon:
    """A drawn "x", "left" or "right" icon: font symbols (✕ ◀ ▶) come out as tiny dots in some fonts. White when the button is hovered or checked."""
    def paint(c: str) -> QPixmap:
        scale = 4
        pix = QPixmap(size * scale, size * scale)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(c), 1.8 * scale, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        m, e, mid = 0.3 * size * scale, 0.7 * size * scale, 0.5 * size * scale
        if kind == "x":
            p.drawLine(QPointF(m, m), QPointF(e, e))
            p.drawLine(QPointF(m, e), QPointF(e, m))
        else:
            a, b = (e - 0.1 * size * scale, m + 0.1 * size * scale) if kind == "left" else (m + 0.1 * size * scale, e - 0.1 * size * scale)
            p.drawPolyline(QPolygonF([QPointF(a, m), QPointF(b, mid), QPointF(a, e)]))
        p.end()
        return pix
    icon = QIcon()
    icon.addPixmap(paint(color), QIcon.Mode.Normal)
    icon.addPixmap(paint(WHITE), QIcon.Mode.Active)
    return icon


def stylesheet() -> str:
    bundle = Path(getattr(sys, "_MEIPASS", None) or Path(__file__).resolve().parent.parent)
    out = QSS.replace("@TICK@", f'"{(bundle / "resources" / "tick.png").as_posix()}"')
    for name, value in globals().items():
        if name.isupper() and isinstance(value, str) and value.startswith("#"):
            out = out.replace(f"@{name}@", value)
    return out


def apply(app: QApplication) -> None:
    """Fusion style (so the palette is honoured the same on every Windows), the USAD palette, then the stylesheet."""
    app.setStyle("Fusion")
    app.setFont(QFont(FONT, 9))
    p = QPalette()
    for role, color in ((QPalette.ColorRole.Window, SURFACE), (QPalette.ColorRole.WindowText, TEXT),
                        (QPalette.ColorRole.Base, WHITE), (QPalette.ColorRole.AlternateBase, SURFACE),
                        (QPalette.ColorRole.Text, TEXT), (QPalette.ColorRole.Button, WHITE),
                        (QPalette.ColorRole.ButtonText, NAVY), (QPalette.ColorRole.Highlight, NAVY),
                        (QPalette.ColorRole.HighlightedText, WHITE), (QPalette.ColorRole.ToolTipBase, WHITE),
                        (QPalette.ColorRole.ToolTipText, NAVY), (QPalette.ColorRole.PlaceholderText, SLATE),
                        (QPalette.ColorRole.Link, FIELD_NAVY)):
        p.setColor(role, QColor(color))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText, QPalette.ColorRole.WindowText):
        p.setColor(QPalette.ColorGroup.Disabled, role, rgba(SLATE, 50))
    app.setPalette(p)
    app.setStyleSheet(stylesheet())
