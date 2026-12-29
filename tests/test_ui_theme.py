"""The USAD look is pinned: token values match palette.json, and no screen invents its own colour."""
import json
import re
from pathlib import Path

from PySide6.QtGui import QPalette

from ui import theme

ROOT = Path(__file__).resolve().parent.parent
PALETTE = json.loads((ROOT / "_working" / "design" / "palette.json").read_text("utf-8"))


def _hexes(node):
    if isinstance(node, str):
        return {node.upper()} if re.fullmatch(r"#[0-9A-Fa-f]{6}", node) else set()
    if isinstance(node, dict):
        return set().union(*(_hexes(v) for v in node.values()))
    if isinstance(node, list):
        return set().union(*(_hexes(v) for v in node))
    return set()


def test_tokens_match_palette_json():
    b, n, x = PALETTE["brand"], PALETTE["neutrals"], PALETTE["extra"]
    assert (theme.NAVY, theme.GOLD, theme.RED, theme.GREEN) == (b["navy"], b["gold"], b["red"], b["ready_green"])
    assert (theme.WHITE, theme.BLACK, theme.TEXT, theme.SLATE, theme.BORDER, theme.SURFACE) == (
        n["white"], n["black"], n["text"], n["slate"], n["border"], n["surface"])
    assert (theme.FIELD_NAVY, theme.AMBER_TEXT, theme.ORANGE) == (x["field_navy"], x["amber_text"], PALETTE["accent_gradient"][1])
    assert theme.FONT == PALETTE["font"]


def test_literal_values_pinned():
    assert (theme.NAVY, theme.GOLD, theme.RED, theme.GREEN) == ("#002060", "#FFC000", "#C00000", "#1B7F3B")
    assert (theme.SLATE, theme.BORDER, theme.SURFACE, theme.TEXT) == ("#4B5766", "#CCD5DF", "#F0F4FA", "#161616")


def test_every_colour_in_ui_comes_from_the_palette():
    allowed = _hexes(PALETTE)
    for f in sorted((ROOT / "ui").glob("*.py")):
        src = f.read_text("utf-8")
        for h in re.findall(r"#[0-9A-Fa-f]{6}\b", src):
            assert h.upper() in allowed, f"{f.name}: {h} is not in palette.json"
        if f.name != "theme.py":
            assert not re.search(r"QColor\(\s*\d", src), f"{f.name}: QColor with numbers; use a theme token"
            assert not re.search(r"GlobalColor\.(?!transparent)", src), f"{f.name}: a named Qt colour; use a theme token"
            assert not re.search(r'QColor\(\s*"[a-z]+"', src), f"{f.name}: a named colour; use a theme token"


def test_stylesheet_is_complete_and_uses_only_palette_colours():
    css = theme.stylesheet()
    assert not re.search(r"@[A-Z_]+@", css)  # every colour name filled in (the program's own folder may hold an "@")
    assert set(h.upper() for h in re.findall(r"#[0-9A-Fa-f]{6}", css)) <= _hexes(PALETTE)
    assert "2px solid #FFC000" in css  # the gold line under the toolbar


def test_apply_sets_palette_and_font(qapp):
    theme.apply(qapp)
    p = qapp.palette()
    assert p.color(QPalette.ColorRole.Window).name().upper() == theme.SURFACE
    assert p.color(QPalette.ColorRole.Highlight).name().upper() == theme.NAVY
    assert p.color(QPalette.ColorRole.ButtonText).name().upper() == theme.NAVY
    assert qapp.styleSheet() == theme.stylesheet() and qapp.font().family() == theme.FONT


def test_opacities():
    assert (theme.HIGHLIGHT.alpha(), theme.HIGHLIGHT_NOW.alpha(), theme.SELECTION.alpha(), theme.REDACT_FILL.alpha()) == (115, 140, 76, 51)
    assert theme.HIGHLIGHT.name().upper() == theme.GOLD and theme.HIGHLIGHT_NOW.name().upper() == theme.ORANGE
    assert theme.SELECTION.name().upper() == theme.NAVY


def test_viewer_uses_theme_colours(qapp, text_pdf):
    from uihelpers import shown

    from ui.app import MainWindow
    t = shown(MainWindow(), text_pdf)
    assert t.view.backgroundBrush().color().name().upper() == theme.SLATE
    edge = t.view._bg[0].pen()
    assert edge.color().name().upper() == theme.NAVY and edge.isCosmetic()
    assert t.view._bg[0].brush().color().name().upper() == theme.WHITE


def test_toolbar_icons_have_navy_normal_and_white_checked_states(qapp):
    from PySide6.QtGui import QIcon

    from ui.app import glyph_icon
    icon = glyph_icon("")
    if icon.isNull():  # no Windows icon font on this machine (offscreen CI): nothing to check
        return
    normal = icon.pixmap(20, QIcon.Mode.Normal, QIcon.State.Off).toImage()
    checked = icon.pixmap(20, QIcon.Mode.Normal, QIcon.State.On).toImage()
    colours = lambda img: {img.pixelColor(x, y).name().upper() for x in range(img.width()) for y in range(img.height()) if img.pixelColor(x, y).alpha() > 200}
    assert theme.NAVY in colours(normal) and theme.WHITE in colours(checked)
