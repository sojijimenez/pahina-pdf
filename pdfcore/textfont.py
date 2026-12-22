"""Text marks drawn by the app, from Windows' own fonts: Arial, Times New Roman and Courier New, each regular, bold, italic and
bold italic, with underline.

MuPDF only draws a text mark with its own look-alike fonts, so this module writes the mark's appearance stream itself: fill,
border, the text wrapped and aligned inside the box (with tab stops), underline, and a callout's arrow. The letters come from
the .ttf files in Windows' Fonts folder, read at run time, embedded as a subset (only the characters used) and never copied
into the program. marks.py calls `redraw` after every change that rebuilds a text mark; MuPDF's own /BBox and /Matrix are kept,
so /Rotate pages need nothing special. The mark keeps a base-14 /DA (/Helv, /TiRo or /Cour), so a viewer that redraws the mark
itself shows the closest look-alike."""
import hashlib
import io
import logging
import math
import os

import pymupdf

FONTS_DIR = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
# family -> files for regular, bold, italic, bold italic; and the base-14 name other viewers get in /DA
FAMILIES = {
    "Arial": ("arial.ttf", "arialbd.ttf", "ariali.ttf", "arialbi.ttf"),
    "Times New Roman": ("times.ttf", "timesbd.ttf", "timesi.ttf", "timesbi.ttf"),
    "Courier New": ("cour.ttf", "courbd.ttf", "couri.ttf", "courbi.ttf"),
}
DA_NAMES = {"Arial": "helv", "Times New Roman": "tiro", "Courier New": "cour"}
LEGACY = {"Helvetica": "Arial", "Times": "Times New Roman", "Courier": "Courier New"}  # what marks of earlier builds were called
LINE = 1.2  # line pitch, in ems (what MuPDF uses)
TAB = 36.0  # tab stops every half inch from the box's left text edge
TAG = "PAHINA"  # the six capital letters a PDF puts in front of a subset font's name
MARKER, OBJECTS, CHARS = "PahinaFont", "PahinaFontObjs", "PahinaFontChars"  # annotation keys: "this mark is drawn by the app (family)", and its five font objects
FLAGS = {"bold": "PahinaBold", "italic": "PahinaItalic", "underline": "PahinaUnderline"}
_bytes: dict[str, bytes] = {}
_metrics: dict[str, "Metrics"] = {}
_subsets: dict = {}
logging.getLogger("fontTools").setLevel(logging.WARNING)  # it reports every table it prunes


def canonical(font: str) -> str:
    return LEGACY.get(font, font)


def path(family: str, bold=False, italic=False) -> str:
    return os.path.join(FONTS_DIR, FAMILIES[canonical(family)][(1 if bold else 0) + (2 if italic else 0)])


def available(family="Courier New", bold=False, italic=False) -> bool:
    return os.path.isfile(path(family, bold, italic))


def family_of(annot) -> str | None:
    """The family a mark was last drawn in by the app (None if the app never drew it)."""
    value = annot.parent.parent.xref_get_key(annot.xref, MARKER)[1]
    return next((f for f in FAMILIES if f.replace(" ", "") == value.lstrip("/")), None)


def flag(annot, name: str) -> bool:
    return annot.parent.parent.xref_get_key(annot.xref, FLAGS[name])[1] == "true"


def set_flags(annot, bold=None, italic=None, underline=None):
    doc = annot.parent.parent
    for name, value in (("bold", bold), ("italic", italic), ("underline", underline)):
        if value is not None:
            doc.xref_set_key(annot.xref, FLAGS[name], "true" if value else "null")


class Metrics:
    """What the layout needs to know about one font file."""

    def __init__(self, file: str):
        from fontTools.ttLib import TTFont
        with open(file, "rb") as f:
            self.data = f.read()
        self.font = pymupdf.Font(fontbuffer=self.data)
        tt = TTFont(io.BytesIO(self.data), lazy=True)
        upem = tt["head"].unitsPerEm
        self.underline_at = -tt["post"].underlinePosition / upem  # below the baseline, in ems
        self.underline_thickness = tt["post"].underlineThickness / upem
        self.cap = getattr(tt["OS/2"], "sCapHeight", 0) / upem or 0.7  # height of the capitals, in ems
        self.cache: dict[str, float] = {}

    def width(self, text: str, size: float) -> float:
        total = 0.0
        for ch in text:
            if ch not in self.cache:
                self.cache[ch] = self.font.glyph_advance(ord(ch))
            total += self.cache[ch]
        return total * size


def metrics(file: str) -> Metrics:
    if file not in _metrics:
        _metrics[file] = Metrics(file)
    return _metrics[file]


def pad(border: float) -> float:
    """Space between the box edge and the text: 1.5 x the border (as MuPDF) plus 1 pt."""
    return 1.5 * border + 1


def _advance_to_stop(x: float) -> float:
    """The next tab stop after x (stops every TAB points from the left text edge)."""
    return (math.floor(x / TAB + 1e-9) + 1) * TAB


def line_width(m: Metrics, line: str, size: float) -> float:
    """Width of a line, with tabs jumping to the next stop. (A tab is never drawn: it is only room.)"""
    x = 0.0
    for part_no, part in enumerate(line.split("\t")):
        if part_no:
            x = _advance_to_stop(x)
        x += m.width(part, size)
    return x


def wrap(text: str, m: Metrics, size: float, max_width: float) -> list[str]:
    """Break the text at spaces so that no line is wider than max_width. A word wider than the line is cut, never dropped (the box is
    normally widened to its longest word first)."""
    lines = []
    for paragraph in text.split("\n"):
        cur = ""
        for word in paragraph.split(" "):
            while line_width(m, word, size) > max_width and len(word) > 1:
                if cur:
                    lines.append(cur)
                    cur = ""
                cut = 1
                while cut < len(word) and line_width(m, word[:cut + 1], size) <= max_width:
                    cut += 1
                lines.append(word[:cut])
                word = word[cut:]
            if not cur:
                cur = word
            elif line_width(m, cur + " " + word, size) <= max_width:
                cur += " " + word
            else:
                lines.append(cur)
                cur = word
        lines.append(cur)
    return lines


def needed_size(text, fontsize, family, bold, italic, box_width, border=0) -> tuple[float, float]:
    """(width, height) the mark needs for its text, exactly: the widest word fits, and every wrapped line has its room."""
    m = metrics(path(family, bold, italic))
    longest = max((line_width(m, w, fontsize) for w in text.replace("\n", " ").split(" ")), default=0)
    width = max(box_width, longest + 2 * pad(border) + 0.5)
    lines = len(wrap(text, m, fontsize, width - 2 * pad(border)))
    return width, lines * LINE * fontsize + 2 * pad(border) + 1


def _subset(file: str, chars: frozenset[str]):
    """(TrueType bytes with only these characters, {character: glyph number}, widths {glyph: 1/1000 em}, font info)."""
    key = (file, chars)
    if key not in _subsets:
        _subsets[key] = _make_subset(file, chars)  # the same letters come round on every restyle and resize: do it once
    return _subsets[key]


def _make_subset(file: str, chars: frozenset[str]):
    from fontTools import subset
    from fontTools.ttLib import TTFont
    options = subset.Options()
    options.layout_features, options.hinting, options.name_IDs, options.notdef_outline = [], False, [1, 2, 6], True
    options.drop_tables = options.drop_tables + ["meta"]  # not a table the font needs here, and fontTools cannot subset it
    font = TTFont(io.BytesIO(metrics(file).data))
    subsetter = subset.Subsetter(options)
    subsetter.populate(text="".join(chars))
    subsetter.subset(font)
    out = io.BytesIO()
    font.save(out)
    small = TTFont(io.BytesIO(out.getvalue()))
    order, cmap, upem = small.getGlyphOrder(), small.getBestCmap(), small["head"].unitsPerEm
    gids = {chr(cp): order.index(name) for cp, name in cmap.items() if chr(cp) in chars}
    widths = {order.index(name): round(small["hmtx"][name][0] * 1000 / upem) for name in order}
    head, hhea, post = small["head"], small["hhea"], small["post"]
    os2 = small["OS/2"] if "OS/2" in small else None
    info = dict(name=small["name"].getDebugName(6) or "Font", ascent=round(hhea.ascent * 1000 / upem), descent=round(hhea.descent * 1000 / upem),
                bbox=[round(v * 1000 / upem) for v in (head.xMin, head.yMin, head.xMax, head.yMax)], fixed=bool(post.isFixedPitch),
                cap=round(getattr(os2, "sCapHeight", 0) * 1000 / upem) or 700, angle=post.italicAngle)
    return out.getvalue(), gids, widths, info


def _write_font(doc, annot, file: str, chars: set[str], family: str, bold: bool, italic: bool):
    """The five objects of an embedded subset font (reused when the mark already has them). Returns (font xref, {character: gid})."""
    data, gids, widths, info = _subset(file, frozenset(chars))
    old = doc.xref_get_key(annot.xref, OBJECTS)[1]
    refs = [int(v) for v in old.replace("[", " ").replace("]", " ").replace(" 0 R", " ").split()] if old != "null" else []
    sig = "/" + hashlib.sha1("".join(sorted(chars)).encode("utf-8")).hexdigest()[:16]
    if len(refs) != 5 or doc.xref_get_key(annot.xref, CHARS)[1] != sig:
        # MuPDF keeps a font it has drawn, by object number: a different set of letters means different glyph numbers, so new objects
        refs = [doc.get_new_xref() for _ in range(5)]
    file_, descriptor, cid, tounicode, type0 = refs
    name = f"{TAG}+{info['name']}"
    flags = 32 | (1 if info["fixed"] else 0) | (2 if family == "Times New Roman" else 0) | (64 if italic else 0) | (262144 if bold else 0)
    doc.update_object(file_, f"<</Length1 {len(data)}>>")
    doc.update_stream(file_, data, new=True)
    doc.update_object(descriptor, f"<</Type/FontDescriptor/FontName/{name}/Flags {flags}/FontBBox[{' '.join(map(str, info['bbox']))}]"
                                  f"/ItalicAngle {info['angle']:g}/Ascent {info['ascent']}/Descent {info['descent']}/CapHeight {info['cap']}"
                                  f"/StemV {120 if bold else 80}/FontFile2 {file_} 0 R>>")
    w = " ".join(f"{g}[{widths[g]}]" for g in sorted(set(gids.values())))
    doc.update_object(cid, f"<</Type/Font/Subtype/CIDFontType2/BaseFont/{name}/CIDSystemInfo<</Registry(Adobe)/Ordering(Identity)/Supplement 0>>"
                           f"/FontDescriptor {descriptor} 0 R/DW 600/W[{w}]/CIDToGIDMap/Identity>>")
    bf = "".join(f"<{g:04X}><{''.join(f'{u:04X}' for u in _utf16(ch))}>\n" for ch, g in gids.items())
    cmap = ("/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /Adobe-Identity-UCS def /CMapType 2 def "
            "1 begincodespacerange <0000><FFFF> endcodespacerange\n" f"{len(gids)} beginbfchar\n{bf}endbfchar\nendcmap CMapName currentdict /CMap defineresource pop end end")
    doc.update_object(tounicode, "<<>>")
    doc.update_stream(tounicode, cmap.encode("ascii"), new=True)
    doc.update_object(type0, f"<</Type/Font/Subtype/Type0/BaseFont/{name}/Encoding/Identity-H/DescendantFonts[{cid} 0 R]/ToUnicode {tounicode} 0 R>>")
    doc.xref_set_key(annot.xref, OBJECTS, "[" + " ".join(f"{r} 0 R" for r in refs) + "]")
    doc.xref_set_key(annot.xref, MARKER, "/" + family.replace(" ", ""))
    doc.xref_set_key(annot.xref, CHARS, sig)
    return type0, gids


def _utf16(ch: str) -> list[int]:
    b = ch.encode("utf-16-be")
    return [int.from_bytes(b[i:i + 2], "big") for i in range(0, len(b), 2)]


def forget(annot):
    """The app no longer draws this mark (its font file is missing): drop the marker."""
    doc = annot.parent.parent
    for key in (MARKER, OBJECTS):
        doc.xref_set_key(annot.xref, key, "null")


def _num(*values) -> str:
    return " ".join(f"{v:.4f}".rstrip("0").rstrip(".") for v in values)


def redraw(page, annot, text, fontsize, color, fill, align, border, frame, size, callout=None, family="Courier New", bold=False,
           italic=False, underline=False, first_baseline=None, pitch=None, border_color=None) -> bool:
    """Replace the mark's appearance stream. `frame` is the matrix from the text box's own frame (origin at its top left, x along the
    text, y down, in points) to PDF page space, which carries every rotation; `size` is the box's width and height in that frame
    (a callout's box, not its arrow); `callout` is (tip, start) in PDF page space or None. `first_baseline` (below the top of the box)
    and `pitch` (between lines) keep the lines where another program had them; the app's own layout when None. Returns False, changing
    nothing, when the font file is missing."""
    if not available(family, bold, italic):
        return False
    file, family = path(family, bold, italic), canonical(family)
    m = metrics(file)
    doc = page.parent
    ap = int(doc.xref_get_key(annot.xref, "AP/N")[1].split()[0])
    box_w, box_h = size
    font, gids = _write_font(doc, annot, file, set(text.replace("\n", "").replace("\t", "")) | {" "}, family, bold, italic)
    p = pad(border)
    lines = wrap(text, m, fontsize, box_w - 2 * p)
    out = []
    # shortcut: a reader that rebuilds the look itself draws the line in the text colour
    edge = color if border_color is None else border_color
    if callout:  # the line and its open arrow head, in page space, in the line colour
        (tx, ty), (sx, sy) = callout
        length = math.hypot(sx - tx, sy - ty) or 1
        ux, uy = (sx - tx) / length, (sy - ty) / length
        cos, sin = 0.88, 0.475  # the two arms leave the line at about 28 degrees, 10 pt long (as MuPDF draws it)
        a1 = (tx + 10 * (ux * cos - uy * sin), ty + 10 * (uy * cos + ux * sin))
        a2 = (tx + 10 * (ux * cos + uy * sin), ty + 10 * (uy * cos - ux * sin))
        out.append(f"q {_num(*edge)} RG {_num(max(border, 1))} w {_num(tx, ty)} m {_num(sx, sy)} l S "
                   f"{_num(*a1)} m {_num(tx, ty)} l {_num(*a2)} l S Q")
    out.append(f"q {_num(*frame)} cm")
    if fill:
        out.append(f"{_num(*fill)} rg 0 0 {_num(box_w, box_h)} re f")
    if border > 0:
        out.append(f"{_num(*edge)} RG {_num(border)} w {_num(border / 2, border / 2, box_w - border, box_h - border)} re S")
    out.append(f"{_num(border, border, box_w - 2 * border, box_h - 2 * border)} re W n")  # the text stays inside the border
    out.append(f"{_num(*color)} rg")
    rules = []
    out.append(f"BT /CNew {_num(fontsize)} Tf")
    for i, line in enumerate(lines):
        width = line_width(m, line.rstrip(), fontsize)
        x0 = p if align == 0 else (box_w - width) / 2 if align == 1 else box_w - p - width
        y = (p + 0.95 * fontsize if first_baseline is None else first_baseline) + i * (LINE * fontsize if pitch is None else pitch)
        x = x0
        for part_no, part in enumerate(line.split("\t")):
            if part_no:
                x = x0 + _advance_to_stop(x - x0)  # shortcut: stops are counted from where the line starts, also when it is centred or right-aligned
            if part:
                out.append(f"1 0 0 -1 {_num(x, y)} Tm <{''.join(f'{gids.get(c, 0):04X}' for c in part)}> Tj")
            x += m.width(part, fontsize)
        if underline and line.strip():
            thick = max(m.underline_thickness * fontsize, 0.3)
            rules.append(f"{_num(x0, y + m.underline_at * fontsize - thick / 2, width, thick)} re f")
    out.append("ET")
    out.extend(rules)
    out.append("Q")
    doc.update_stream(ap, "\n".join(out).encode("ascii"))
    doc.xref_set_key(ap, "Resources", f"<</Font<</CNew {font} 0 R>>>>")
    return True
