"""MarkBar: colour, fill, font, size, alignment and line/border width for new marks and for the selected mark.
StampMenu: the stamp choices."""
import os
from dataclasses import dataclass

from PySide6.QtCore import QSettings, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QColorDialog, QComboBox, QDoubleSpinBox, QFileDialog, QLabel, QMenu, QSpinBox, QToolBar, QToolButton,
)

from pdfcore import textfont
from pdfcore.marks import FONTS, STAMPS
from ui import theme

COLOR_NAMES = ["Navy", "Gold", "Red", "Green", "Black", "Slate", "White"]  # same order as theme.MARK_COLORS
DEFAULT_WIDTH, DEFAULT_FONTSIZE = 1.5, 12
SIZE_RANGE = (6, 72)
ALIGN_NAMES = ["Left", "Centre", "Right"]  # same order as pdfcore.marks.ALIGNS


def to_rgb(color: str | QColor) -> tuple[float, float, float]:
    c = QColor(color)
    return (round(c.redF(), 4), round(c.greenF(), 4), round(c.blueF(), 4))


@dataclass
class MarkStyle:
    color: tuple[float, float, float] | None = None  # None until the user picks one
    width: float = DEFAULT_WIDTH
    fontsize: int = DEFAULT_FONTSIZE
    font: str = "Courier New"  # what new text marks start as
    bold: bool = False
    italic: bool = False
    underline: bool = False
    fill: tuple[float, float, float] | None = None  # None = no background
    align: int = 0  # 0 left, 1 centre, 2 right

    def color_for(self, kind: str) -> tuple[float, float, float]:
        """Typed text is black and shapes and boxes red (what an auditor expects) until a colour is picked."""
        return self.color or to_rgb(theme.BLACK if kind == "text" else theme.RED)


def swatch(color: str | None, size=16) -> QIcon:
    pix = QPixmap(size, size)
    pix.fill(QColor(color) if color else QColor(theme.WHITE))
    return QIcon(pix)


class MarkBar(QToolBar):
    changed = Signal(dict)  # only what changed: color, fill, width, fontsize, font, align

    def __init__(self, parent=None):
        super().__init__("Mark style", parent)
        self.setMovable(False)
        self.style = MarkStyle()  # what NEW marks get
        self._selected = False  # a mark is selected: the widgets show it, and changes go to it, not to the defaults
        self.color_button = self._color_button("Colour of new marks and of the selected mark (a text box's border too)", self._pick_color,
                                               self.set_color)
        self.fill_button = self._color_button("Background of the selected text mark, or of new text marks", self._pick_fill, self.set_fill,
                                              none_label="No fill")
        self.font_box = QComboBox()
        self.font_box.addItems(list(FONTS))
        self.font_box.setToolTip("Font of the selected text mark, or of new text marks")
        for i, family in enumerate(FONTS):  # the fonts are Windows' own files: without one the choice would not be that font
            if not textfont.available(family):
                item = self.font_box.model().item(i)
                item.setEnabled(False)
                item.setToolTip(f"{family} is not installed on this PC")
        self.font_box.setCurrentText(self.style.font)
        self.style_buttons = {}
        for name, letter, tip in (("bold", "B", "Bold (Ctrl+B)"), ("italic", "I", "Italic (Ctrl+I)"), ("underline", "U", "Underline (Ctrl+U)")):
            button = QToolButton()
            button.setText(letter)
            button.setCheckable(True)
            button.setToolTip(tip)
            f = button.font()
            f.setBold(name == "bold")
            f.setItalic(name == "italic")
            f.setUnderline(name == "underline")
            button.setFont(f)
            button.toggled.connect(lambda on, n=name: self.set_style_flag(n, on))
            self.style_buttons[name] = button
        self.size_box = QSpinBox()
        self.size_box.setRange(*SIZE_RANGE)
        self.size_box.setValue(DEFAULT_FONTSIZE)
        self.size_box.setKeyboardTracking(False)  # one change when the number is settled, not one per digit typed
        self.size_box.setToolTip("Text size")
        self.align_box = QComboBox()
        self.align_box.addItems(ALIGN_NAMES)
        self.align_box.setToolTip("Alignment of the text inside its box")
        self.width_box = QDoubleSpinBox()
        self.width_box.setRange(0, 6)
        self.width_box.setSingleStep(0.5)
        self.width_box.setDecimals(1)
        self.width_box.setValue(DEFAULT_WIDTH)
        self.width_box.setKeyboardTracking(False)
        self.width_box.setToolTip("Line width of shapes, border of text boxes (0 = no border)")
        self._text_widgets = (self.fill_button, self.font_box, self.size_box, self.align_box, *self.style_buttons.values())
        for label, widget in ((" Mark: ", self.color_button), (" Fill ", self.fill_button), (" Font ", self.font_box)):
            self.addWidget(QLabel(label))
            self.addWidget(widget)
        for button in self.style_buttons.values():
            self.addWidget(button)
        for label, widget in ((" Size ", self.size_box), (" ", self.align_box), (" Line ", self.width_box)):
            self.addWidget(QLabel(label))
            self.addWidget(widget)
        self.width_box.valueChanged.connect(lambda v: self.set_width(v))
        self.size_box.valueChanged.connect(lambda v: self.set_fontsize(v))
        self.font_box.currentTextChanged.connect(lambda v: self.set_font(v))
        self.align_box.currentIndexChanged.connect(lambda v: self.set_align(v))
        self._show_colors()

    def _color_button(self, tip, pick, apply, none_label=None) -> QToolButton:
        button = QToolButton()
        button.setToolTip(tip)
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(button)
        if none_label:
            menu.addAction(swatch(None), none_label, lambda: apply(None))
        for name, hex_ in zip(COLOR_NAMES, theme.MARK_COLORS):
            a = QAction(swatch(hex_), name, menu)
            a.triggered.connect(lambda _=False, h=hex_: apply(to_rgb(h)))
            menu.addAction(a)
        menu.addSeparator()
        menu.addAction("More colours…", pick)
        button.setMenu(menu)
        return button

    # ---- showing ---------------------------------------------------------------------------------

    def _show_colors(self):
        self.color_button.setIcon(swatch(QColor.fromRgbF(*self.style.color_for("shape")).name()))
        self.fill_button.setIcon(swatch(QColor.fromRgbF(*self.style.fill).name() if self.style.fill else None))

    def show_style(self, style: dict | None):
        """Show the selected mark (font, fontsize, color, fill, align, width; only color and width for marks without text), or,
        with None, what new marks will get. Nothing is sent: only the widgets change."""
        self._selected = style is not None
        if style is None:
            shown, text = self.style, True
        else:
            text = "font" in style
            shown = MarkStyle(color=style["color"], width=style["width"], fontsize=style.get("fontsize", self.style.fontsize),
                              font=style.get("font", self.style.font), fill=style.get("fill"), align=style.get("align", 0),
                              bold=style.get("bold", False), italic=style.get("italic", False), underline=style.get("underline", False))
        for w in (self.color_button, self.fill_button, self.font_box, self.size_box, self.align_box, self.width_box, *self.style_buttons.values()):
            w.blockSignals(True)
        self.color_button.setIcon(swatch(QColor.fromRgbF(*shown.color_for("text" if text else "shape")).name()))
        self.fill_button.setIcon(swatch(QColor.fromRgbF(*shown.fill).name() if shown.fill else None))
        self.font_box.setCurrentText(shown.font)
        self.size_box.setValue(int(round(shown.fontsize)))
        self.align_box.setCurrentIndex(shown.align)
        self.width_box.setValue(shown.width)
        for name, button in self.style_buttons.items():
            button.setChecked(getattr(shown, name))
        for w in (self.color_button, self.fill_button, self.font_box, self.size_box, self.align_box, self.width_box, *self.style_buttons.values()):
            w.blockSignals(False)
        for w in self._text_widgets:  # a shape or a check has no font, size, fill or alignment
            w.setEnabled(text)

    # ---- changing --------------------------------------------------------------------------------

    def _pick_color(self):
        c = QColorDialog.getColor(QColor.fromRgbF(*self.style.color_for("shape")), self, "Choose a colour")
        if c.isValid():
            self.set_color(to_rgb(c))

    def _pick_fill(self):
        c = QColorDialog.getColor(QColor.fromRgbF(*(self.style.fill or (1, 1, 1))), self, "Choose a fill colour")
        if c.isValid():
            self.set_fill(to_rgb(c))

    def _changed(self, **what):
        """A new value from the person: it becomes the default for new marks, unless a mark is selected (then it is that mark's)."""
        if not self._selected:
            for key, value in what.items():
                setattr(self.style, key, value)
        self.changed.emit(what)

    def set_color(self, rgb):
        rgb = tuple(rgb)
        self.color_button.setIcon(swatch(QColor.fromRgbF(*rgb).name()))
        self._changed(color=rgb)

    def set_fill(self, rgb):
        rgb = tuple(rgb) if rgb else None
        self.fill_button.setIcon(swatch(QColor.fromRgbF(*rgb).name() if rgb else None))
        self._changed(fill=rgb)

    def set_width(self, width: float):
        if self.width_box.value() != width:
            self.width_box.blockSignals(True)
            self.width_box.setValue(width)
            self.width_box.blockSignals(False)
        self._changed(width=float(width))

    def set_fontsize(self, size: int):
        if self.size_box.value() != size:
            self.size_box.blockSignals(True)
            self.size_box.setValue(size)
            self.size_box.blockSignals(False)
        self._changed(fontsize=int(size))

    def set_style_flag(self, name: str, on: bool):
        button = self.style_buttons[name]
        if button.isChecked() != on:
            button.blockSignals(True)
            button.setChecked(on)
            button.blockSignals(False)
        self._changed(**{name: bool(on)})

    def toggle(self, name: str):
        """Ctrl+B, Ctrl+I, Ctrl+U: flip the button, which sends the change like a click."""
        button = self.style_buttons[name]
        if button.isEnabled():
            button.setChecked(not button.isChecked())

    def set_font(self, font: str):
        if self.font_box.currentText() != font:
            self.font_box.blockSignals(True)
            self.font_box.setCurrentText(font)
            self.font_box.blockSignals(False)
        self._changed(font=font)

    def set_align(self, align: int):
        if self.align_box.currentIndex() != align:
            self.align_box.blockSignals(True)
            self.align_box.setCurrentIndex(align)
            self.align_box.blockSignals(False)
        self._changed(align=int(align))


class StampMenu(QMenu):
    """The 14 built-in stamps, the picture stamps saved in the settings, and "Add picture stamp…"."""

    def __init__(self, settings: QSettings, on_pick, parent=None):
        super().__init__(parent)
        self.settings, self.on_pick = settings, on_pick
        self.aboutToShow.connect(self.fill)

    def pictures(self) -> list[str]:
        return [p for p in self.settings.value("stamps", [], type=list) if p and os.path.exists(p)]

    def fill(self):
        self.clear()
        for i, name in enumerate(STAMPS):
            self.addAction(name, lambda i=i: self.on_pick(i))
        pics = self.pictures()
        if pics:
            self.addSeparator()
        for path in pics:
            self.addAction(os.path.splitext(os.path.basename(path))[0], lambda p=path: self.on_pick(p))
        self.addSeparator()
        self.addAction("Add picture stamp…", self.add_picture)

    def add_picture(self, path: str | None = None):
        path = path or QFileDialog.getOpenFileName(self, "Choose a picture for the stamp", "", "Pictures (*.png *.jpg *.jpeg *.bmp)")[0]
        if not path:
            return
        pics = [p for p in self.pictures() if os.path.normcase(p) != os.path.normcase(path)]
        self.settings.setValue("stamps", pics + [path])
        self.settings.sync()
        self.on_pick(path)
