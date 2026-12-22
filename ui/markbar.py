"""MarkBar: colour, fill, font, size, alignment and line/border width for new marks and for the selected mark.
StampMenu: the stamp choices."""
import os
from dataclasses import dataclass, field

from PySide6.QtCore import QSettings, Signal
from PySide6.QtGui import QAction, QColor
from PySide6.QtWidgets import QComboBox, QDoubleSpinBox, QFileDialog, QInputDialog, QLabel, QLineEdit, QMenu, QSpinBox, QToolBar, QToolButton

from pdfcore import textfont
from pdfcore.marks import FONTS, MIN_WIDTH, STAMPS, TICK_SIZE, TICK_STROKES
from ui import theme
from ui.colorpicker import ColorMenu, swatch

COLOR_NAMES = ["Navy", "Gold", "Red", "Green", "Black", "Slate", "White"]  # same order as theme.MARK_COLORS
DEFAULT_WIDTH, DEFAULT_FONTSIZE = 1.5, 12
SIZE_RANGE = (6, 72)
ALIGN_NAMES = ["Left", "Centre", "Right"]  # same order as pdfcore.marks.ALIGNS
OWN_LETTERS = "Own letters…"
RECENT = 10
# Each of these remembers its own colour. What it starts as, until one is picked:
DEFAULT_COLORS = {"text": theme.BLACK, "box": theme.RED, "shape": theme.RED, "pen": theme.RED, "tick": theme.BLACK,
                  "highlight": theme.HIGHLIGHTER_COLORS["Yellow"], "underline": theme.RED, "strikeout": theme.RED}
NO_PICK = ("text", "box", "shape")  # with no tool chosen (context None) a pick is for the typed marks and shapes
TEXT_CONTEXTS = (None, "text", "box")
SEE_THROUGH = ("highlight", "shape", "line", "pen")  # shortcut: no see-through for typed marks, ticks or underline/strikeout lines


def to_rgb(color: str | QColor) -> tuple[float, float, float]:
    c = QColor(color)
    return (round(c.redF(), 4), round(c.greenF(), 4), round(c.blueF(), 4))


@dataclass
class MarkStyle:
    colors: dict = field(default_factory=dict)  # what has been picked, by the names in DEFAULT_COLORS; "shape": None is no line
    width: float = DEFAULT_WIDTH
    fontsize: int = DEFAULT_FONTSIZE
    font: str = "Courier New"  # what new text marks start as
    bold: bool = False
    italic: bool = False
    underline: bool = False
    fill: tuple[float, float, float] | None = None  # text marks; None = no background
    shape_fill: tuple[float, float, float] | None = None
    border_color: tuple[float, float, float] | None = None  # text boxes; None = the text's colour
    align: int = 0  # 0 left, 1 centre, 2 right
    see: dict = field(default_factory=dict)  # see-through percent, by the same names as `colors`
    tick_size: int = TICK_SIZE

    def color_for(self, kind: str) -> tuple[float, float, float] | None:
        return self.colors[kind] if kind in self.colors else to_rgb(DEFAULT_COLORS[kind])


def _hex(rgb) -> str | None:
    return None if rgb is None else QColor.fromRgbF(*rgb).name().upper()


class MarkBar(QToolBar):
    changed = Signal(dict)  # only what changed: color, fill, see_through, width, fontsize, font, align
    tick_picked = Signal(str)  # another tick mark was chosen

    def __init__(self, parent=None, settings: QSettings | None = None):
        super().__init__("Mark style", parent)
        self.setMovable(False)
        self.settings = settings
        self.style = MarkStyle()  # what NEW marks get
        self.recent: list[str] = []
        self._meanings: dict[str, str] = {}
        self._load()
        self.context = None  # which tool new marks come from: a name in DEFAULT_COLORS, "line", or None
        self._selected = None  # a selected mark's style: the widgets show it, and changes go to it, not to the defaults
        self.color_button, self.color_menu = self._color_button("Colour of new marks and of the selected mark",
                                                                self._color_options, self.set_color)
        self.fill_button, self.fill_menu = self._color_button("Fill of the selected shape or text mark, or of new ones",
                                                              self._fill_options, self.set_fill)
        self.border_button, self.border_menu = self._color_button("Border colour of a text box", self._border_options,
                                                                  self.set_border_color)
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
        self.width_box.setToolTip("Line width of shapes and the pen, border of text boxes (0 = no line: only for text and filled shapes)")
        self.tick_box = QComboBox()
        self.tick_box.addItems([*TICK_STROKES, OWN_LETTERS])
        self.tick_box.setToolTip("Which tick mark")
        self.tick_size_box = QSpinBox()
        self.tick_size_box.setRange(8, 72)
        self.tick_size_box.setValue(self.style.tick_size)
        self.tick_size_box.setToolTip("Size of the tick mark")
        self.meaning_edit = QLineEdit()
        self.meaning_edit.setPlaceholderText("Meaning (for the legend)")
        self.meaning_edit.setFixedWidth(200)
        self._font_widgets = (self.font_box, self.size_box, self.align_box, *self.style_buttons.values())
        self._widgets = (self.color_button, self.fill_button, self.border_button, self.width_box, *self._font_widgets)
        self._control_actions = {}  # by name: the label and the widget, hidden when the tool does not use them
        for name, label, widget in (("color", " Colour ", self.color_button), ("fill", " Fill ", self.fill_button),
                                    ("line", " Line ", self.width_box), ("border", " Border ", self.border_button)):
            self._control_actions[name] = (self.addWidget(QLabel(label)), self.addWidget(widget))
        self._tick_actions = []
        for label, widget in ((" Tick ", self.tick_box), (" Size ", self.tick_size_box), (" ", self.meaning_edit)):
            self._tick_actions += [self.addWidget(QLabel(label)), self.addWidget(widget)]
        self._font_actions = [self.addWidget(QLabel(" Font ")), self.addWidget(self.font_box)]
        self._font_actions += [self.addWidget(b) for b in self.style_buttons.values()]
        for label, widget in ((" Size ", self.size_box), (" ", self.align_box)):
            self._font_actions += [self.addWidget(QLabel(label)), self.addWidget(widget)]
        self.width_box.valueChanged.connect(lambda v: self.set_width(v))
        self.size_box.valueChanged.connect(lambda v: self.set_fontsize(v))
        self.font_box.currentTextChanged.connect(lambda v: self.set_font(v))
        self.align_box.currentIndexChanged.connect(lambda v: self.set_align(v))
        self.tick_box.activated.connect(self._tick_chosen)
        self.tick_box.currentTextChanged.connect(self._tick_text)
        self.tick_size_box.valueChanged.connect(self._tick_size)
        self.meaning_edit.textEdited.connect(self._meaning_typed)
        self.show_tick("✓")
        self.setFixedHeight(self.sizeHint().height())  # the page below does not move when controls come and go
        self.show_style(None)

    def _color_button(self, tip, options, apply):
        button = QToolButton()
        button.setToolTip(tip)
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = ColorMenu(options, button)
        menu.picked.connect(lambda hex_: apply(None if hex_ is None else to_rgb(hex_)))
        menu.see_through.connect(self.set_see_through)
        button.setMenu(menu)
        return button, menu

    # ---- remembering ------------------------------------------------------------------------------

    def _load(self):
        s = self.settings
        if s is None:
            return
        read = lambda key: None if s.value(key) == "none" else to_rgb(s.value(key))
        for kind in DEFAULT_COLORS:
            if s.contains("colour/" + kind):
                self.style.colors[kind] = read("colour/" + kind)
            self.style.see[kind] = s.value("see/" + kind, 0, type=int)
        for name in ("fill", "shape_fill", "border_color"):
            if s.contains("colour/" + name):
                setattr(self.style, name, read("colour/" + name))
        self.recent = [h for h in s.value("colour/recent", [], type=list) if h]
        self.style.tick_size = s.value("tick_size", TICK_SIZE, type=int)

    def _save(self, key, value):
        if self.settings is not None:
            self.settings.setValue(key, value)
            self.settings.sync()

    def _remember_colour(self, key, rgb):
        self._save("colour/" + key, "none" if rgb is None else _hex(rgb))

    def _recent(self, rgb):
        if rgb is not None:
            hex_ = _hex(rgb)
            self.recent = [hex_, *(h for h in self.recent if h != hex_)][:RECENT]
            self._save("colour/recent", self.recent)

    # ---- what is shown ---------------------------------------------------------------------------

    def _context(self):
        return self.context if self._selected is None else self._selected.get("context", "text" if "font" in self._selected else "shape")

    def _color(self):
        if self._selected is not None:
            return self._selected.get("color")
        context = self.context or "text"
        if context == "line":  # a line always has a colour
            return self.style.color_for("shape") or to_rgb(theme.RED)
        return self.style.color_for(context)

    def _fill(self):
        if self._selected is not None:
            return self._selected.get("fill")
        return self.style.shape_fill if self.context == "shape" else self.style.fill

    def _color_options(self) -> dict:
        context = self._context()
        see = None
        if context in SEE_THROUGH:
            key = "shape" if context == "line" else context
            see = self._selected.get("see_through", 0) if self._selected is not None else self.style.see.get(key, 0)
        return dict(highlighter=context == "highlight", recent=self.recent, see_through=see, current=_hex(self._color()),
                    none="No line" if context == "shape" and self._fill() is not None else None)

    def _fill_options(self) -> dict:
        options = self._color_options()
        return dict(options, highlighter=False, none="No fill", current=_hex(self._fill()))

    def _show_colors(self):
        self.color_button.setIcon(swatch(_hex(self._color())))
        self.fill_button.setIcon(swatch(_hex(self._fill())))
        self.border_button.setIcon(swatch(_hex(self._border())))

    def _border(self):
        picked = self.style.border_color if self._selected is None else self._selected.get("border_color")
        return picked or self._color()

    def _border_options(self) -> dict:
        return dict(self._color_options(), highlighter=False, see_through=None, none="Same as text", current=_hex(self._border()))

    def _min_width(self) -> float:
        """0 means no line, which only a text mark or a filled shape can do without."""
        context = self._context()
        return 0.0 if context in TEXT_CONTEXTS or (context == "shape" and self._fill() is not None) else MIN_WIDTH

    def show_style(self, style: dict | None):
        """Show the selected mark (font, fontsize, color, fill, align, width; only color, fill and width for marks without text),
        or, with None, what new marks of the current tool will get. Nothing is sent: only the widgets change."""
        self._selected = style
        text = style is None or "font" in style
        shown = self.style if style is None else MarkStyle(
            width=style["width"], fontsize=style.get("fontsize", self.style.fontsize), font=style.get("font", self.style.font),
            align=style.get("align", 0), bold=style.get("bold", False), italic=style.get("italic", False),
            underline=style.get("underline", False))
        context = self._context()
        for w in self._widgets:
            w.blockSignals(True)
        self._show_colors()
        self.font_box.setCurrentText(shown.font)
        self.size_box.setValue(int(round(shown.fontsize)))
        self.align_box.setCurrentIndex(shown.align)
        self.width_box.setMinimum(self._min_width())
        self.width_box.setValue(shown.width)
        for name, button in self.style_buttons.items():
            button.setChecked(getattr(shown, name))
        for w in self._widgets:
            w.blockSignals(False)
        for w in self._font_widgets:  # a shape or a check has no font, size or alignment
            w.setEnabled(text and context in TEXT_CONTEXTS)
        self.fill_button.setEnabled(context in (*TEXT_CONTEXTS, "shape"))
        self.width_box.setEnabled(context in (*TEXT_CONTEXTS, "shape", "line", "pen"))
        selected_text = style is not None and "font" in style
        used = dict(color=context not in (None, "stamp"), fill=context in ("text", "box", "shape"),
                    line=context in ("box", "shape", "line", "pen") or selected_text, border=context == "box" or selected_text)
        for name, actions in self._control_actions.items():
            for action in actions:
                action.setVisible(used[name])
        for action in self._font_actions:
            action.setVisible(context in ("text", "box"))
        for action in self._tick_actions:
            action.setVisible(context == "tick" and style is None)

    def set_context(self, context):
        self.context = context

    # ---- tick marks ------------------------------------------------------------------------------

    def show_tick(self, symbol: str):
        self.tick_box.blockSignals(True)
        if self.tick_box.findText(symbol) < 0:
            self.tick_box.insertItem(self.tick_box.count() - 1, symbol)
        self.tick_box.setCurrentText(symbol)
        self.tick_box.blockSignals(False)
        self._symbol = symbol
        self.meaning_edit.setText(self.meaning_for(symbol))

    def meaning_for(self, symbol: str) -> str:
        if symbol not in self._meanings and self.settings is not None:
            return self.settings.value("tick_meaning/" + symbol, "", type=str)
        return self._meanings.get(symbol, "")

    def _meaning_typed(self, text):
        self._meanings[self._symbol] = text
        self._save("tick_meaning/" + self._symbol, text)

    def _tick_text(self, symbol):
        if symbol != OWN_LETTERS:
            self.tick_picked.emit(symbol)

    def _tick_chosen(self, index):
        if self.tick_box.itemText(index) != OWN_LETTERS:
            return
        text, ok = QInputDialog.getText(self, "Own tick mark", "Type 1 to 3 letters:")
        text = text.strip()[:3]
        if ok and text:
            self.show_tick(text)
            self.tick_picked.emit(text)
        else:
            self.show_tick(self._symbol)

    def _tick_size(self, size):
        self.style.tick_size = size
        self._save("tick_size", size)

    # ---- changing --------------------------------------------------------------------------------

    def set_color(self, rgb):
        rgb = tuple(rgb) if rgb is not None else None
        self._recent(rgb)
        if self._selected is None:
            for kind in ([("shape" if self.context == "line" else self.context)] if self.context else NO_PICK):
                self.style.colors[kind] = rgb
                self._remember_colour(kind, rgb)
        self.color_button.setIcon(swatch(_hex(rgb)))
        self.changed.emit(dict(color=rgb))

    def set_border_color(self, rgb):
        rgb = tuple(rgb) if rgb else None
        self._recent(rgb)
        if self._selected is None:
            self.style.border_color = rgb
            self._remember_colour("border_color", rgb)
        self.border_button.setIcon(swatch(_hex(rgb or self._color())))
        self.changed.emit(dict(border_color=rgb))

    def set_fill(self, rgb):
        rgb = tuple(rgb) if rgb else None
        self._recent(rgb)
        if self._selected is None:
            names = {"shape": ["shape_fill"], None: ["fill", "shape_fill"]}.get(self.context, ["fill"])
            for name in names:
                setattr(self.style, name, rgb)
                self._remember_colour(name, rgb)
            if rgb is None and "shape_fill" in names and self.style.colors.get("shape", ()) is None:  # no line and no fill: nothing to see
                del self.style.colors["shape"]
                self._remember_colour("shape", self.style.color_for("shape"))
                self.color_button.setIcon(swatch(_hex(self._color())))
        self.fill_button.setIcon(swatch(_hex(rgb)))
        self.width_box.blockSignals(True)
        self.width_box.setMinimum(self._min_width())
        self.width_box.blockSignals(False)
        self.changed.emit(dict(fill=rgb))

    def set_see_through(self, percent: int):
        if self._selected is None and self.context:
            kind = "shape" if self.context == "line" else self.context
            self.style.see[kind] = percent
            self._save("see/" + kind, percent)
        self.changed.emit(dict(see_through=percent))

    def _changed(self, **what):
        """A new value from the person: it becomes the default for new marks, unless a mark is selected (then it is that mark's)."""
        if self._selected is None:
            for key, value in what.items():
                setattr(self.style, key, value)
        self.changed.emit(what)

    def set_width(self, width: float):
        width = max(width, self.width_box.minimum())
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
