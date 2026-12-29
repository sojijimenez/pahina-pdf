"""Marks (annotations) on pages. Points and rects in and out are DISPLAYED coordinates
(as the page looks, after /Rotate); this module converts to PDF page space itself."""
import datetime
import functools
import html
import math
import os
import re
import tempfile

import cv2
import numpy as np
import pymupdf

from pdfcore import textfont

# In MuPDF index order (pymupdf.STAMP_Approved == 0 ... STAMP_Draft == 13).
STAMPS = ["Approved", "As Is", "Confidential", "Departmental", "Experimental", "Expired", "Final",
          "For Comment", "For Public Release", "Not Approved", "Not For Public Release", "Sold",
          "Top Secret", "Draft"]
# The fonts a text mark can have: menu name -> PDF base-14 name (what the mark's /DA says). Every text mark is drawn by textfont.py:
# after every change that rebuilds a text mark, _finish replaces MuPDF's appearance with one written from Windows' own font files
# (Arial, Times New Roman, Courier New; regular, bold, italic, bold italic; embedded as subsets, read at run time, never shipped).
# shortcut: bold, italic and underline apply to the whole mark (one word only would need rich text inside a mark);
# a viewer that redraws a FreeText mark itself (instead of using its appearance) shows the base-14 look-alike, regular and without
# underline; and a mark whose font file is missing keeps MuPDF's own drawing. Upgrade: none cheap, the viewer decides.
FONTS = dict(textfont.DA_NAMES)
ALIGNS = ["left", "center", "right"]  # the /Q values 0, 1, 2
_METRICS = {name: pymupdf.Font(code) for name, code in FONTS.items()}  # for the fallback when a font file is missing
KEEP = object()  # "leave this value as it is" (None already means "no fill")
HIT = 4  # a mark is hit up to this many points outside its box, so small texts are easy to click
MARKUPS = {"highlight": "Highlight", "underline": "Underline", "strikeout": "StrikeOut"}
_MARKUP_TYPES = {*MARKUPS.values(), "Squiggly"}  # highlights made by other programs can be selected and deleted too
_CLOSED = {"Square", "Circle"}  # the shapes that can be filled, and can do without a line
RED, MIN_WIDTH = (1, 0, 0), 0.5
_OURS = {*_MARKUP_TYPES, "FreeText", "Square", "Circle", "Line", "Stamp", "Ink", "Redact", "Text"}  # Redact: so a wrong mark can be selected and removed


def _plain(text: str) -> str:
    """Text with \n between lines (other programs write \r\n, and a bare \r)."""
    return re.sub(r"\r\n?", "\n", text)


BASELINE, PITCH = "PahinaBaseline", "PahinaPitch"  # where a text from another program had its lines, kept so a redraw leaves them there
TYPEWRITER = "/FreeTextTypewriter"  # a text that widens as you type instead of wrapping (Foxit's typewriter marks)
_TOKENS = re.compile(rb"\((?:\\.|[^\\)])*\)|<[0-9A-Fa-f\s]*>|\[|\]|/[^\s/\[\]()<>]*|[-+]?(?:\d+\.?\d*|\.\d+)|[A-Za-z'\"*]+")


def is_typewriter(annot) -> bool:
    return annot.parent.parent.xref_get_key(annot.xref, "IT")[1] == TYPEWRITER


def _old_layout(page, annot):
    """Where the mark's CURRENT appearance has its text: (first baseline, line pitch), in points below the top of the box in the mark's own
    frame; None for what cannot be read (no text, a callout, an odd stream). Reads the text operators of the appearance stream and carries
    each text position through the stream's own matrices, /BBox and /Matrix to the page, like a viewer does."""
    if _is_callout(annot):
        return None, None
    doc = page.parent
    try:
        ap = int(doc.xref_get_key(annot.xref, "AP/N")[1].split()[0])
        stream = doc.xref_stream(ap) or b""
        bbox = [float(v) for v in doc.xref_get_key(ap, "BBox")[1].strip("[]").split()]
        mx = doc.xref_get_key(ap, "Matrix")[1]
        matrix = pymupdf.Matrix(*[float(v) for v in mx.strip("[]").split()]) if mx not in ("null", "") else pymupdf.Identity
        rect = [float(v) for v in doc.xref_get_key(annot.xref, "Rect")[1].strip("[]").split()]
        tb = pymupdf.Rect(*bbox) * matrix  # the form's box, as the matrix puts it
        sx, sy = (rect[2] - rect[0]) / (tb.x1 - tb.x0), (rect[3] - rect[1]) / (tb.y1 - tb.y0)
        to_rect = pymupdf.Matrix(sx, 0, 0, sy, rect[0] - tb.x0 * sx, rect[1] - tb.y0 * sy)
    except (ValueError, TypeError, ZeroDivisionError, IndexError):
        return None, None
    ctm, stack, tm, tlm, leading, ops, shown = pymupdf.Identity, [], pymupdf.Identity, pymupdf.Identity, 0.0, [], []

    def num(i):
        return float(ops[i]) if isinstance(ops[i], (int, float)) else 0.0
    for tok in _TOKENS.findall(stream):
        if re.fullmatch(rb"[-+]?(?:\d+\.?\d*|\.\d+)", tok):
            ops.append(float(tok))
            continue
        if tok[:1] in b"(<[/" or tok == b"]":
            ops.append(tok)
            continue
        op, n = tok.decode("latin-1"), len(ops)
        if op == "q":
            stack.append(ctm)
        elif op == "Q" and stack:
            ctm = stack.pop()
        elif op == "cm" and n >= 6:
            ctm = pymupdf.Matrix(*[num(i) for i in range(n - 6, n)]) * ctm
        elif op == "BT":
            tm = tlm = pymupdf.Identity
        elif op == "Tm" and n >= 6:
            tm = tlm = pymupdf.Matrix(*[num(i) for i in range(n - 6, n)])
        elif op in ("Td", "TD") and n >= 2:
            if op == "TD":
                leading = -num(n - 1)
            tm = tlm = pymupdf.Matrix(1, 0, 0, 1, num(n - 2), num(n - 1)) * tlm
        elif op == "TL" and n >= 1:
            leading = num(n - 1)
        elif op in ("T*", "'", '"'):
            tm = tlm = pymupdf.Matrix(1, 0, 0, 1, 0, -leading) * tlm
        if op in ("Tj", "TJ", "'", '"'):
            shown.append(pymupdf.Point(0, 0) * tm * ctm * matrix * to_rect)
        ops = []
    if not shown:
        return None, None
    turn = mark_turn(annot)
    top = to_displayed(page, _unrotated_box(page, annot), turn).normalize().y0
    ys = [to_displayed(page, pymupdf.Point(p) * page.transformation_matrix, turn).y - top for p in shown]
    lines = [ys[0]]
    for y in ys[1:]:
        if abs(y - lines[-1]) > 0.3:  # another piece of the same line (a tab) is not another line
            lines.append(y)
    first = lines[0]
    pitch = lines[1] - lines[0] if len(lines) > 1 else None
    return (first if first > 0 else None), (pitch if pitch and pitch > 0 else None)


def _stored_layout(annot):
    """(first baseline, line pitch) the mark was adopted with, or (None, None): the app's own layout."""
    doc = annot.parent.parent

    def key(name):
        value = doc.xref_get_key(annot.xref, name)[1]
        try:
            return float(value)
        except ValueError:
            return None
    return key(BASELINE), key(PITCH)


def layout_of(annot):
    """(first baseline, line pitch) of a mark's lines, for the editor to show them where the finished mark will have them. A mark the app
    has not drawn yet has them in its appearance; once it has, they are what it was adopted with."""
    return _old_layout(annot.parent, annot) if textfont.family_of(annot) is None else _stored_layout(annot)


def _shape(x):
    return pymupdf.Rect(x) if len(x) == 4 else pymupdf.Point(x)


def _turn(page, rot):
    """Matrix from the page unrotated to the page turned by `rot` degrees (the page's own, when rot is its rotation)."""
    if rot == page.rotation:
        return page.rotation_matrix
    w, h = page.rect.width, page.rect.height
    if page.rotation % 180:
        w, h = h, w  # page.rect is the page as displayed: unrotated it is the other way round
    m = pymupdf.Matrix(rot)
    box = pymupdf.Rect(0, 0, w, h) * m
    return m * pymupdf.Matrix(1, 0, 0, 1, -box.x0, -box.y0)


def to_unrotated(page, x, rot=None):
    """A displayed point or rect to page space. `rot` is a turn other than the page's own (see mark_turn)."""
    return _shape(x) * (page.derotation_matrix if rot is None else ~_turn(page, rot))


def to_displayed(page, x, rot=None):
    return _shape(x) * (page.rotation_matrix if rot is None else _turn(page, rot))


def mark_turn(annot) -> int:
    """The turn a text mark was made with (its /Rotate, 0 when it has none). Its text keeps running that way whatever happens to
    the page afterwards, so the mark is laid out in this turn, not in the page's."""
    value = annot.parent.parent.xref_get_key(annot.xref, "Rotate")[1]
    try:
        return int(float(value)) // 90 * 90 % 360
    except ValueError:
        return 0


def _width(line, fontsize, font="Arial", wide=0.7):
    # the base-14 fonts cover Latin-1 only; MuPDF draws the peso sign etc. from a fallback font, so count those as a wide letter
    m = _METRICS[textfont.canonical(font)]
    return sum(m.glyph_advance(ord(c)) * fontsize if ord(c) < 256 else fontsize * wide for c in line)


def _fit(text, fontsize, font="Arial", bold=False, italic=False, border=0):
    """Box size for a typewriter line(s): the text as the app draws it, or (font file missing) with slack for MuPDF."""
    lines = text.split("\n")
    if textfont.available(font, bold, italic):
        m = textfont.metrics(textfont.path(font, bold, italic))
        return (max(textfont.line_width(m, s, fontsize) for s in lines) + 2 * textfont.pad(border) + 1,
                len(lines) * textfont.LINE * fontsize + 2 * textfont.pad(border) + 1)
    return max(_width(s, fontsize, font) for s in lines) * 1.1 + 8, len(lines) * fontsize * 1.25 + 4


def _word_widths(text, fontsize, font):
    # on the safe side: the peso sign's fallback glyph measures about 1 em, and 4% more for everything else
    return [_width(word, fontsize, font, wide=1.05) * 1.04 for word in text.split()]


@functools.lru_cache(maxsize=256)
def _mupdf_lines(text, fontsize, font, width, border) -> int:
    """How many lines MuPDF itself wraps this text into at this width: it is laid out once in a scratch page, tall enough that
    nothing is cut off, and the lines are counted (guessing from font widths was a line out in tight cases)."""
    scratch = pymupdf.open()
    page = scratch.new_page(width=width + 40, height=4000)
    # MuPDF stores a mark's rectangle half a border wider on each side than the box it was asked for, and wraps the text inside the
    # box: ask for `width` less one border, so the stored rectangle is exactly as wide as the real mark's
    page.add_freetext_annot(pymupdf.Rect(20, 20, 20 + max(width - border, 1), 3900), text, fontsize=fontsize, fontname=FONTS[font],
                            text_color=(0, 0, 0), border_width=border)
    scratch.bake()
    # (the burned-in text comes out twice, MuPDF's appearance for a plain box repeats it: count the distinct line tops)
    return len({round(line["bbox"][1]) for b in page.get_text("dict")["blocks"] if b["type"] == 0 for line in b["lines"]}) or 1


def needed_size(text, fontsize, font, box_width, border=0, bold=False, italic=False) -> tuple[float, float]:
    """(width, height) a text mark needs so that none of its text is cut off. MuPDF wraps at spaces, never inside a word: a
    word wider than the box is cut off at both sides, so the box is widened to its longest word. The height is the number of
    lines MuPDF wraps the text into at that width, 1.2 em apart, plus the border's room."""
    font = textfont.canonical(font)
    if textfont.available(font, bold, italic):
        return textfont.needed_size(text, fontsize, font, bold, italic, box_width, border)  # drawn by the app: exact, no safety margins
    inset = 3 * border + 2
    width = max(box_width, max(_word_widths(text, fontsize, font), default=0) + inset + 2)
    lines = _mupdf_lines(text, fontsize, font, round(width, 1), border)
    return width, lines * 1.2 * fontsize + inset + 2


def _grow_to_fit(page, annot):
    """Make the box big enough for its wrapped text: taller (downward, in displayed coordinates) and, if one word is wider than
    the box, wider (to the right). Never smaller than it is now."""
    style = text_style(annot)
    if style is None:
        return
    box = _unrotated_box(page, annot)
    turn = mark_turn(annot)
    own = to_displayed(page, box, turn).normalize()  # the box as its own text runs: upright, top left first
    if is_typewriter(annot):  # one line grows wider, never wraps
        width, height = _fit(_plain(annot.info["content"]), style["fontsize"], style["font"], style["bold"], style["italic"], style["width"])
    else:
        width, height = needed_size(_plain(annot.info["content"]), style["fontsize"], style["font"], own.width, style["width"], style["bold"],
                                    style["italic"])
    if width > own.width + 0.01 or height > own.height + 0.01:
        grown = pymupdf.Rect(own.x0, own.y0, own.x0 + max(width, own.width), own.y0 + max(height, own.height))
        _place_unrotated(page, annot, _keep_on_page(page, to_unrotated(page, grown, turn).normalize()))


def _unrotated_box(page, annot) -> pymupdf.Rect:
    """The mark's own rectangle in page space (y down): for a callout the text box, not the arrow."""
    return _callout_parts(page, annot)[0] if annot.type[1] == "FreeText" and _is_callout(annot) else pymupdf.Rect(annot.rect)


def _keep_on_page(page, rect) -> pymupdf.Rect:
    """Slide a grown rectangle back onto the page (left and up), so growing never pushes a mark off it."""
    full = page.rect * page.derotation_matrix
    dx = min(0, full.x1 - rect.x1)
    dx = max(dx, full.x0 - rect.x0)
    dy = min(0, full.y1 - rect.y1)
    dy = max(dy, full.y0 - rect.y0)
    return rect + (dx, dy, dx, dy)


_BORDER = "PahinaBorder"  # a text mark's line colour when it is not the text's own


def _border_color(annot):
    value = annot.parent.parent.xref_get_key(annot.xref, _BORDER)[1]
    return tuple(float(v) for v in value.strip("[]").split()) if value.startswith("[") else None


def _set_border_color(annot, color):
    value = "null" if color is None else "[" + " ".join(f"{v:g}" for v in color) + "]"
    annot.parent.parent.xref_set_key(annot.xref, _BORDER, value)


def _finish(page, annot):
    """MuPDF has just (re)built a text mark's appearance: the app draws it instead, from the Windows font file. A mark whose font file
    is missing keeps MuPDF's drawing."""
    style = text_style(annot)
    if style is None:
        return
    _write_rich(annot, style)
    doc = page.parent
    if not textfont.available(style["font"], style["bold"], style["italic"]):
        if doc.xref_get_key(annot.xref, textfont.MARKER)[0] != "null":
            textfont.forget(annot)
        return
    callout = None
    if _is_callout(annot):
        cl = [float(v) for v in doc.xref_get_key(annot.xref, "CL")[1].strip("[]").split()]
        callout = ((cl[0], cl[1]), (cl[2], cl[3]))
    turn = mark_turn(annot)
    own = to_displayed(page, _unrotated_box(page, annot), turn).normalize()

    def to_pdf(x, y):  # the mark's own frame (upright, y down) to PDF page space
        return to_unrotated(page, pymupdf.Point(x, y), turn) * ~page.transformation_matrix
    o, u, v = to_pdf(own.x0, own.y0), to_pdf(own.x0 + 1, own.y0), to_pdf(own.x0, own.y0 + 1)
    frame = (u.x - o.x, u.y - o.y, v.x - o.x, v.y - o.y, o.x, o.y)
    textfont.redraw(page, annot, _plain(annot.info["content"]), style["fontsize"], style["color"], style["fill"], style["align"], style["width"],
                    frame, (own.width, own.height), callout, style["font"], style["bold"], style["italic"], style["underline"], *_stored_layout(annot),
                    border_color=style["border_color"])


def _freetext(page, rect, text, fontsize, color, width, font="Arial", fill=None, align=0, bold=False, italic=False, underline=False,
              typewriter=False, border_color=None, **kw):
    font = textfont.canonical(font)
    a = page.add_freetext_annot(to_unrotated(page, rect), text, fontsize=fontsize, text_color=color, fontname=FONTS[font],
                                fill_color=fill, align=align, border_width=width, rotate=page.rotation, **kw)
    if "callout" not in kw:
        page.parent.xref_set_key(a.xref, "CL", "null")  # MuPDF adds a stray callout line to plain boxes
    textfont.set_flags(a, bold, italic, underline)
    if border_color is not None:
        _set_border_color(a, border_color)
    if typewriter:
        page.parent.xref_set_key(a.xref, "IT", TYPEWRITER)
    _grow_to_fit(page, a)  # a box dragged too small for what was typed
    _finish(page, a)
    return a


def click_origin(click, fontsize, font="Arial", bold=False, italic=False, border=0) -> pymupdf.Point:
    """Where a text box starts (its top left) so that a click marks the MIDDLE OF THE FIRST LINE, like Foxit: the first letter's left
    edge at the click's x (less a little for the space most letters keep to the left of their ink) and the line's middle, half way
    between the top of the capitals and the baseline, at the click's y. The inner margin goes outside."""
    cap = textfont.metrics(textfont.path(font, bold, italic)).cap if textfont.available(font, bold, italic) else 0.72
    pad = textfont.pad(border)
    return pymupdf.Point(click[0] - pad - 0.05 * fontsize, click[1] - (pad + 0.95 * fontsize - cap * fontsize / 2))


def add_text(page, pt, text, fontsize=12, color=(0, 0, 0), width=0, font="Arial", fill=None, align=0, bold=False, italic=False, underline=False, border_color=None):
    w, h = _fit(text, fontsize, font, bold, italic, width)
    return _freetext(page, (pt[0], pt[1], pt[0] + w, pt[1] + h), text, fontsize, color, width, font, fill, align, bold, italic, underline,
                     typewriter=True, border_color=border_color)


def add_box(page, rect, text, fontsize=12, color=(0, 0, 0), width=1, font="Arial", fill=None, align=0, bold=False, italic=False, underline=False, border_color=None):
    # shortcut: the border is drawn in the text colour, one colour for both
    return _freetext(page, rect, text, fontsize, color, width, font, fill, align, bold, italic, underline, border_color=border_color)


def add_callout(page, rect, text, anchor, fontsize=12, color=(0, 0, 0), width=1, font="Arial", fill=None, align=0, bold=False, italic=False,
                underline=False, border_color=None):
    r = pymupdf.Rect(rect)
    sides = [pymupdf.Point(r.x0, r.y0 + r.height / 2), pymupdf.Point(r.x1, r.y0 + r.height / 2),
             pymupdf.Point(r.x0 + r.width / 2, r.y0), pymupdf.Point(r.x0 + r.width / 2, r.y1)]
    start = min(sides, key=lambda s: s.distance_to(anchor))
    return _freetext(page, rect, text, fontsize, color, width, font, fill, align, bold, italic, underline,
                     callout=(to_unrotated(page, anchor), to_unrotated(page, start)),
                     line_end=pymupdf.PDF_ANNOT_LE_OPEN_ARROW, border_color=border_color)


def _opacity(see_through) -> float:
    return 1 - min(max(see_through, 0), 90) / 100


def _paint(annot, color, fill, width):
    """Line colour, fill and width of a shape. Only a closed shape can be filled or lose its line, and never both: it would be invisible."""
    closed = annot.type[1] in _CLOSED
    fill = fill if closed else None
    if not color and not fill:
        color = RED
    if color and not fill:
        width = max(width, MIN_WIDTH)
    annot.set_colors(stroke=list(color) if color else [])
    if closed:
        annot.set_colors(fill=list(fill) if fill else [])
    annot.set_border(width=width if color else 0)


def add_shape(page, kind, a, b, color=(1, 0, 0), width=1.5, fill=None, see_through=0):
    pa, pb = to_unrotated(page, a), to_unrotated(page, b)
    r = pymupdf.Rect(pa, pb).normalize()
    if kind in ("line", "arrow"):
        s = page.add_line_annot(pa, pb)
        if kind == "arrow":
            s.set_line_ends(pymupdf.PDF_ANNOT_LE_NONE, pymupdf.PDF_ANNOT_LE_OPEN_ARROW)
    elif kind == "ellipse":
        s = page.add_circle_annot(r)
    else:
        s = page.add_rect_annot(r)
    _paint(s, color, fill, width)
    if kind == "cloud":
        s.set_border(clouds=2)
    if see_through:
        s.set_opacity(_opacity(see_through))
    s.update()
    return s


def add_markup(page, kind, rects, color, see_through=0):
    """Highlight, underline or strikeout over displayed rects (one per line of text, or one box on a scan)."""
    # shortcut: the line is put at the bottom of the rect as displayed; text that reads sideways on screen gets it along that edge
    quads = [pymupdf.Rect(r).quad * page.derotation_matrix for r in rects]
    a = getattr(page, f"add_{kind}_annot")(quads=quads)
    a.set_colors(stroke=color)
    if see_through:
        a.set_opacity(_opacity(see_through))
    a.update()
    return a


def add_pen(page, points, color=RED, width=1.5, see_through=0):
    a = page.add_ink_annot([[tuple(to_unrotated(page, p)) for p in points]])
    a.set_colors(stroke=color)
    a.set_border(width=max(width, MIN_WIDTH))
    if see_through:
        a.set_opacity(_opacity(see_through))
    a.update()
    return a


def add_stamp(page, rect, stamp):
    """A built-in stamp (its index) or a picture (its path) in a displayed rect. A picture is kept at its own
    resolution, also on a turned page; it keeps its shape inside the rect."""
    turn = page.rotation
    if not turn:
        return page.add_stamp_annot(rect, stamp=stamp)
    # A stamp cannot be turned on screen, so stamp a picture turned the opposite way: the page's /Rotate then brings it upright.
    if isinstance(stamp, str):
        img = cv2.imdecode(np.fromfile(stamp, np.uint8), cv2.IMREAD_UNCHANGED)
        if img is None:  # a kind of picture OpenCV cannot read: let MuPDF draw it
            pix = pymupdf.Pixmap(stamp)
            img = cv2.imdecode(np.frombuffer(pix.tobytes("png"), np.uint8), cv2.IMREAD_UNCHANGED)
    else:  # a built-in stamp: draw it upright and large on a scratch page first
        scratch = pymupdf.open()
        sp = scratch.new_page(width=pymupdf.Rect(rect).width, height=pymupdf.Rect(rect).height)
        sp.add_stamp_annot(sp.rect, stamp=stamp)
        pix = sp.get_pixmap(matrix=pymupdf.Matrix(4, 4), alpha=True)
        img = cv2.imdecode(np.frombuffer(pix.tobytes("png"), np.uint8), cv2.IMREAD_UNCHANGED)
    turned = cv2.imencode(".png", np.ascontiguousarray(np.rot90(img, turn // 90)))[1].tobytes()
    return page.add_stamp_annot(to_unrotated(page, rect), stamp=turned)


_SIGNATURE = "PahinaSignature"


def add_signature(page, rect, picture: str):
    """A saved signature as a picture stamp, remembered as a signature so that resizing keeps its shape."""
    a = add_stamp(page, rect, picture)
    page.parent.xref_set_key(a.xref, _SIGNATURE, "true")
    return a


def is_signature(annot) -> bool:
    return annot.parent.parent.xref_get_key(annot.xref, _SIGNATURE)[1] == "true"


def _ink(page, rect, strokes, width=2, color=(0, 0, 0)):
    r = pymupdf.Rect(rect)
    pts = [[tuple(to_unrotated(page, (r.x0 + fx * r.width, r.y0 + fy * r.height))) for fx, fy in s] for s in strokes]
    a = page.add_ink_annot(pts)
    a.set_colors(stroke=color)
    a.set_border(width=width)
    a.update()
    return a


# The drawn tick marks, as strokes in a unit square. Any other symbol is typed as letters.
_CHECK = [[(.15, .55), (.4, .85)], [(.4, .85), (.85, .15)]]
_CROSS = [[(.15, .15), (.85, .85)], [(.85, .15), (.15, .85)]]


def _triangle():
    outline = [(.5, .1), (.92, .88), (.08, .88), (.5, .1)]
    fill = [[(.5 - .42 * t, .1 + .78 * t), (.5 + .42 * t, .1 + .78 * t)] for t in (i / 16 for i in range(1, 16))]
    return [outline, *fill]


TICK_STROKES = {
    "✓": _CHECK,
    "✓✓": [[((x + dx) / 1.6, y) for x, y in s] for dx in (0, .6) for s in _CHECK],
    "✗": _CROSS,
    "○": [[(.5 + .38 * math.cos(i * math.pi / 16), .5 + .38 * math.sin(i * math.pi / 16)) for i in range(33)]],
    "▲": _triangle(),
}
TICK_SIZE = 20


def _tick_width(symbol, size) -> float:
    return size * (1.6 if symbol == "✓✓" else 1)


def add_check(page, rect):
    return _ink(page, rect, _CHECK)


def add_cross(page, rect):
    return _ink(page, rect, _CROSS)


def add_tick(page, center, symbol, color=(0, 0, 0), size=TICK_SIZE, meaning=""):
    """A tick mark centred on a displayed point. It remembers which tick it is, so a legend can list it."""
    x, y = center
    if symbol in TICK_STROKES:
        w = _tick_width(symbol, size)
        width = size / (20 if symbol == "▲" else 10)
        a = _ink(page, (x - w / 2, y - size / 2, x + w / 2, y + size / 2), TICK_STROKES[symbol], width, color)
    else:
        w, h = needed_size(symbol, size * 0.8, "Arial", 0, bold=True)
        a = add_text(page, (x - w / 2, y - h / 2), symbol, size * 0.8, color, font="Arial", bold=True)
    doc = page.parent
    doc.xref_set_key(a.xref, "PahinaTick", _pdf_string(symbol))
    doc.xref_set_key(a.xref, "PahinaMeaning", _pdf_string(meaning))
    return a


def tick_of(annot):
    """(symbol, meaning) of a tick mark, or None."""
    doc = annot.parent.parent
    kind, symbol = doc.xref_get_key(annot.xref, "PahinaTick")
    if kind != "string":
        return None
    kind, meaning = doc.xref_get_key(annot.xref, "PahinaMeaning")
    return symbol, meaning if kind == "string" else ""


def ticks_used(doc) -> list:
    """[(symbol, colour, meaning)] of the ticks in the file, each once, in the order they first appear."""
    found = {}
    for page in doc:
        for a in page.annots():
            tick = tick_of(a)
            if tick is None:
                continue
            symbol, meaning = tick
            if a.type[1] == "FreeText":
                color = tuple(text_style(a)["color"])
            else:
                color = tuple(a.colors["stroke"])
            old = found.get(symbol)
            found[symbol] = (old[0] if old else color, (old and old[1]) or meaning)
    return [(s, c, m) for s, (c, m) in found.items()]


def add_legend(doc, page_no, top_left, entries):
    """Put a legend of `entries` (from ticks_used) on a page, in place of any legend the file already has. It is a picture in a
    stamp, so it can be moved, resized and deleted like any stamp."""
    for page in doc:
        for xref in [a.xref for a in page.annots() if doc.xref_get_key(a.xref, "PahinaLegend")[0] != "null"]:
            page.delete_annot(page.load_annot(xref))
    font = textfont.path("Arial")
    metrics, size, row = textfont.metrics(font), 10, 18
    text_width = max([textfont.line_width(metrics, m or symbol, size) for symbol, _, m in entries] + [60])
    w, h = 48 + text_width + 10, row * (len(entries) + 1) + 8
    scratch = pymupdf.open()
    sp = scratch.new_page(width=w, height=h)
    sp.draw_rect(sp.rect + (.5, .5, -.5, -.5), color=(0, 0, 0), fill=(1, 1, 1), width=1)
    sp.insert_text((8, 16), "Legend", fontsize=size + 1, fontname="ar", fontfile=font)
    for i, (symbol, color, meaning) in enumerate(entries):
        top = row * (i + 1) + 6
        if symbol in TICK_STROKES:
            tw = _tick_width(symbol, 13)
            for stroke in TICK_STROKES[symbol]:
                sp.draw_polyline([(10 + fx * tw, top + fy * 13) for fx, fy in stroke], color=color, width=.6 if symbol == "▲" else 1.3)
        else:
            sp.insert_text((10, top + 11), symbol, fontsize=size, fontname="ar", fontfile=font, color=color)
        sp.insert_text((48, top + 11), meaning, fontsize=size, fontname="ar", fontfile=font)
    page = doc[page_no]
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "legend.png")
        sp.get_pixmap(matrix=pymupdf.Matrix(4, 4), alpha=False).save(path)
        a = add_stamp(page, pymupdf.Rect(top_left[0], top_left[1], top_left[0] + w, top_left[1] + h), path)
    doc.xref_set_key(a.xref, "PahinaLegend", "true")
    return a


def add_date(page, pt, fontsize=12, **style):
    return add_text(page, pt, datetime.date.today().strftime("%m/%d/%Y"), fontsize, **style)


def add_note(page, pt, text):
    """A sticky note with its small icon at the point (displayed)."""
    a = page.add_text_annot(to_unrotated(page, pt), text)
    a.update()
    return a


def is_markup(annot) -> bool:
    return annot.type[1] in _MARKUP_TYPES


def _hit(annot, p) -> bool:
    if not is_markup(annot):
        return (annot.rect + (-HIT, -HIT, HIT, HIT)).contains(p)
    v = annot.vertices or []  # four corners per line marked
    return any(pymupdf.Quad(v[i:i + 4]).rect.contains(p) for i in range(0, len(v) - 3, 4))


def mark_at(page, pt):
    """Topmost of our own annotation types under the point (annotations later in the list are on top).
    Keep `page` alive while you use the result: PyMuPDF frees an annotation with its page object."""
    p, hit = to_unrotated(page, pt), None
    for a in page.annots():
        if a.type[1] in _OURS and _hit(a, p):
            hit = a
    return hit


def _is_callout(annot) -> bool:
    return annot.parent.parent.xref_get_key(annot.xref, "IT")[1] == "/FreeTextCallout"


def _callout_parts(page, annot):
    """(box, tip) of a callout in unrotated page space, y down. The annotation's own rectangle also holds the arrow;
    the box is that rectangle less /RD."""
    doc, tm = page.parent, page.transformation_matrix
    nums = lambda key: [float(v) for v in doc.xref_get_key(annot.xref, key)[1].strip("[]").split()]
    rect, rd, cl = nums("Rect"), nums("RD"), nums("CL")
    box = pymupdf.Rect(rect[0] + rd[0], rect[1] + rd[1], rect[2] - rd[2], rect[3] - rd[3]) * tm
    return box.normalize(), pymupdf.Point(cl[0], cl[1]) * tm


def mark_box(page, annot) -> pymupdf.Rect:
    """The mark's own rectangle as displayed: for a callout the text box (not the arrow), for the rest the whole mark."""
    r = _callout_parts(page, annot)[0] if annot.type[1] == "FreeText" and _is_callout(annot) else annot.rect
    return to_displayed(page, r)


def edit_frame(page, annot):
    """Where and how a text mark is laid out, for editing it in place: (the displayed point where its own top left corner is, the turn in
    degrees clockwise from upright as it shows, (width, height) in its own frame). A mark turned by a later page turn shows turned."""
    turn = mark_turn(annot)
    own = to_displayed(page, _unrotated_box(page, annot), turn).normalize()
    corner = to_displayed(page, to_unrotated(page, pymupdf.Point(own.x0, own.y0), turn))
    return corner, (page.rotation - turn) % 360, (own.width, own.height)


def _resize_callout(page, annot, new_box):
    """New box size, same arrow tip: the line is re-attached to the side of the box nearest the tip."""
    doc, tm = page.parent, page.transformation_matrix
    inv = ~tm
    box, tip = _callout_parts(page, annot)
    sides = [pymupdf.Point(new_box.x0, new_box.y0 + new_box.height / 2), pymupdf.Point(new_box.x1, new_box.y0 + new_box.height / 2),
             pymupdf.Point(new_box.x0 + new_box.width / 2, new_box.y0), pymupdf.Point(new_box.x0 + new_box.width / 2, new_box.y1)]
    start = min(sides, key=lambda q: q.distance_to(tip))
    whole = pymupdf.Rect(new_box)
    whole.include_point(tip)
    whole.include_point(start)
    whole = whole + (-1, -1, 1, 1)  # room for the border and the arrow head, as MuPDF leaves it
    pdf_whole, pdf_box = (whole * inv).normalize(), (new_box * inv).normalize()
    doc.xref_set_key(annot.xref, "Rect", "[" + " ".join(f"{v:g}" for v in pdf_whole) + "]")
    rd = (pdf_box.x0 - pdf_whole.x0, pdf_box.y0 - pdf_whole.y0, pdf_whole.x1 - pdf_box.x1, pdf_whole.y1 - pdf_box.y1)
    doc.xref_set_key(annot.xref, "RD", "[" + " ".join(f"{v:g}" for v in rd) + "]")
    cl = [pymupdf.Point(tip) * inv, pymupdf.Point(start) * inv]
    doc.xref_set_key(annot.xref, "CL", "[" + " ".join(f"{v:g}" for q in cl for v in q) + "]")
    annot.update()


def move_mark(page, annot, new_rect):
    """Move and resize to new_rect (displayed). Lines and ink keep their shape by transform. For a callout new_rect is the
    new text box: moved (same size) the arrow goes along, resized the arrow tip stays where it was. A text mark whose size
    changed grows downward if its text would no longer fit."""
    if annot.type[1] == "FreeText":
        _adopt(annot)
    before = mark_box(page, annot)
    _place(page, annot, new_rect)
    after = mark_box(page, annot)
    if annot.type[1] == "FreeText":
        if abs(after.width - before.width) > 0.01 or abs(after.height - before.height) > 0.01:
            if is_typewriter(annot):  # a width dragged by hand is a chosen width: from now on the text wraps in it, like a text box
                page.parent.xref_set_key(annot.xref, "IT", "null")
            _grow_to_fit(page, annot)
        _finish(page, annot)


def _place(page, annot, new_rect):
    _place_unrotated(page, annot, to_unrotated(page, new_rect))


def _place_unrotated(page, annot, new):
    old, doc, kind = pymupdf.Rect(annot.rect), page.parent, annot.type[1]
    if kind in ("Line", "Ink"):
        m = pymupdf.Matrix(new.width / old.width, new.height / old.height)
        m.e, m.f = new.x0 - old.x0 * m.a, new.y0 - old.y0 * m.d
        inv = ~page.transformation_matrix
        flat = lambda pts: " ".join(f"{v:g}" for q in pts for v in pymupdf.Point(q) * m * inv)
        if kind == "Line":
            doc.xref_set_key(annot.xref, "L", f"[{flat(annot.vertices)}]")
        else:
            doc.xref_set_key(annot.xref, "InkList", "[" + "".join(f"[{flat(s)}]" for s in annot.vertices) + "]")
        annot.update()
    elif _is_callout(annot):
        box = _callout_parts(page, annot)[0]
        if abs(new.width - box.width) > 0.01 or abs(new.height - box.height) > 0.01:
            return _resize_callout(page, annot, new)
        dx, dy = new.x0 - box.x0, new.y0 - box.y0
        m, inv = pymupdf.Matrix(1, 0, 0, 1, dx, dy), ~page.transformation_matrix
        cl = doc.xref_get_key(annot.xref, "CL")[1].strip("[]").split()
        pts = [pymupdf.Point(float(x), float(y)) * page.transformation_matrix * m * inv
               for x, y in zip(cl[::2], cl[1::2])]
        doc.xref_set_key(annot.xref, "CL", "[" + " ".join(f"{v:g}" for q in pts for v in q) + "]")
        r = (old + (dx, dy, dx, dy)) * inv  # set_rect would corrupt the callout points
        doc.xref_set_key(annot.xref, "Rect", f"[{r.x0:g} {r.y0:g} {r.x1:g} {r.y1:g}]")
        annot.update()
    else:
        annot.set_rect(new)
        annot.update()
        got = annot.rect
        if kind in ("Square", "Circle") and got != new:
            # update() adds half the line width round the shape again each time, so a mark grew with every move:
            # aim that much inside the target
            annot.set_rect(pymupdf.Rect(new.x0 - (got.x0 - new.x0), new.y0 - (got.y0 - new.y0),
                                        new.x1 - (got.x1 - new.x1), new.y1 - (got.y1 - new.y1)))
            annot.update()


def set_mark_text(annot, text):
    _adopt(annot)
    if "\r\n" in annot.info["content"] and "\r" not in text:
        text = text.replace("\n", "\r\n")  # a text from another program keeps its kind of line ending
    annot.set_info(content=text)
    annot.update()
    if annot.type[1] == "FreeText":
        _grow_to_fit(annot.parent, annot)
        _finish(annot.parent, annot)


_FAMILIES = (("couriernew", "Courier New"), ("courier", "Courier New"), ("cour", "Courier New"), ("timesnewroman", "Times New Roman"),
             ("times", "Times New Roman"), ("tiro", "Times New Roman"), ("arial", "Arial"), ("helvetica", "Arial"), ("helv", "Arial"))


def family_from_name(name: str) -> tuple[str, bool, bool]:
    """(family, bold, italic) for a font name as programs write it: Courier New, CourierNewPSMT, Courier#20New, Arial-BoldMT, Times-Bold,
    Helv, TiRo ... A font we do not draw gets the closest of the three, Arial."""
    key = re.sub(r"#([0-9A-Fa-f]{2})", lambda m: chr(int(m.group(1), 16)), name).lower()
    key = re.sub(r"[^a-z]", "", re.sub(r"^[a-z]{6}\+", "", key))  # no subset tag, no spaces, dashes or commas
    return next((family for prefix, family in _FAMILIES if key.startswith(prefix)), "Arial"), "bold" in key, "italic" in key or "oblique" in key


def _css(text: str) -> dict:
    return {k.strip().lower(): v.strip() for k, _, v in (part.partition(":") for part in text.split(";")) if k.strip()}


def _css_look(css: dict) -> dict:
    """What CSS (a span's style, or a /DS) says about a text mark; only what it says."""
    look = {}
    if "font" in css:  # the shorthand: [italic] [bold] 'Family' ,sans-serif 9.50pt
        m = re.search(r"(\d+(?:\.\d+)?)\s*(?:pt|px)", css["font"])
        if m:
            look["fontsize"] = float(m.group(1))
        words = re.findall(r"[A-Za-z]+", css["font"][:m.start()] if m else css["font"])
        look["bold"], look["italic"] = "bold" in words, "italic" in words or "oblique" in words
        family = re.sub(r"\b(bold|italic|oblique|normal)\b", "", css["font"][:m.start() if m else None], flags=re.I).split(",")[0].strip(" '\"")
        if family:
            look["font"] = family_from_name(family)[0]
    if "font-family" in css:
        look["font"] = family_from_name(css["font-family"].split(",")[0].strip(" '\""))[0]
    if "font-size" in css and re.match(r"[\d.]+", css["font-size"]):
        look["fontsize"] = float(re.match(r"[\d.]+", css["font-size"]).group())
    if "font-weight" in css:
        look["bold"] = css["font-weight"].lower() == "bold" or (css["font-weight"].isdigit() and int(css["font-weight"]) >= 600)
    if "font-style" in css:
        look["italic"] = css["font-style"].lower() in ("italic", "oblique")
    if "text-decoration" in css:
        look["underline"] = "underline" in css["text-decoration"].lower()
    if "text-align" in css:
        look["align"] = {"center": 1, "right": 2}.get(css["text-align"].lower(), 0)
    color = css.get("color", "")
    if re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        look["color"] = tuple(int(color[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return look


def _da_look(da: str) -> dict:
    """Font, size and colour from a default-appearance string; a colour that is not there means black."""
    look = {"color": (0.0, 0.0, 0.0)}
    m = re.search(r"/(\S+)\s+([\d.]+)\s+Tf", da)
    if m:
        look["font"], look["bold"], look["italic"] = family_from_name(m.group(1))
        look["fontsize"] = float(m.group(2))
    num = r"([\d.]+)"
    if m := re.search(f"{num}\\s+{num}\\s+{num}\\s+{num}\\s+k\\b", da):
        c, mg, y, k = (float(v) for v in m.groups())
        look["color"] = ((1 - c) * (1 - k), (1 - mg) * (1 - k), (1 - y) * (1 - k))
    elif m := re.search(f"{num}\\s+{num}\\s+{num}\\s+rg\\b", da):
        look["color"] = tuple(float(v) for v in m.groups())
    elif m := re.search(f"{num}\\s+g\\b", da):
        look["color"] = (float(m.group(1)),) * 3
    return look


def _foreign_look(doc, xref) -> dict:
    """The look of a text mark nobody at Pahina drew: /DA, then /DS over it, then the first span of /RC over both (shortcut: a mark with
    several spans, one bold word, takes the first span's look for the whole mark; upgrade only if rich text inside a mark is wanted)."""
    look = _da_look(doc.xref_get_key(xref, "DA")[1])
    ds = doc.xref_get_key(xref, "DS")[1]
    if ds not in ("null", ""):
        look.update(_css_look(_css(ds)))
    rc = doc.xref_get_key(xref, "RC")[1]
    m = re.search(r"<span\b[^>]*?\bstyle=([\"'])(.*?)\1", rc, re.S)
    if m:
        look.update(_css_look(_css(m.group(2))))
    return look


def text_style(annot) -> dict | None:
    """What a text mark looks like: font, bold, italic, underline, fontsize, color, fill (None = no fill), align (0 left, 1 centre,
    2 right), width (border, 0 = none). None for marks that hold no text. A mark the app drew is read from its own keys and /DA; any
    other (Foxit, Acrobat) from its /RC, /DS and /DA, in that order of say."""
    if annot.type[1] != "FreeText":
        return None
    doc = annot.parent.parent
    own = textfont.family_of(annot)
    q = doc.xref_get_key(annot.xref, "Q")[1]
    look = _foreign_look(doc, annot.xref)
    if own is None:
        look.setdefault("font", "Arial")
        flags = {k: look.get(k, False) or textfont.flag(annot, k) for k in ("bold", "italic", "underline")}
        align = look.get("align", int(q) if q.isdigit() else 0)
    else:  # the app's own keys hold the family and styles; size and colour are in /DA, which every change rewrites
        flags = {k: textfont.flag(annot, k) for k in ("bold", "italic", "underline")}
        da = _da_look(doc.xref_get_key(annot.xref, "DA")[1])
        look.update(fontsize=da.get("fontsize", look.get("fontsize", 12)), color=da["color"])
        look["font"], align = own, int(q) if q.isdigit() else 0
    fill = annot.colors["stroke"]  # a FreeText mark's background is its /C entry, which PyMuPDF reports as "stroke"
    return dict(font=look["font"], **flags, fontsize=look.get("fontsize", 12), color=tuple(look.get("color", (0.0, 0.0, 0.0))),
                fill=tuple(fill) if fill else None, align=align, width=annot.border["width"], border_color=_border_color(annot))


def _adopt(annot):
    """Before the first change to a text mark the app did not draw: take its look (from /RC, /DS, /DA) as the app's own keys, so that
    what is read afterwards is the same look and a changed style (bold off, another font) can be told from one never given."""
    if annot.type[1] != "FreeText" or textfont.family_of(annot) is not None:
        return
    doc, st = annot.parent.parent, text_style(annot)
    base, pitch = _old_layout(annot.parent, annot)
    for key, value in ((BASELINE, base), (PITCH, pitch)):
        if value is not None:
            doc.xref_set_key(annot.xref, key, f"{value:g}")
    textfont.set_flags(annot, st["bold"], st["italic"], st["underline"])
    doc.xref_set_key(annot.xref, textfont.MARKER, "/" + st["font"].replace(" ", ""))
    doc.xref_set_key(annot.xref, "Q", str(st["align"]))
    annot.update(fontname=FONTS[st["font"]], fontsize=st["fontsize"], text_color=st["color"], fill_color=st["fill"])  # a /DA with the colour in it


def _hex(color) -> str:
    return "#" + "".join(f"{round(v * 255):02X}" for v in color)


def _pdf_string(text: str) -> str:
    return "<FEFF" + text.encode("utf-16-be").hex().upper() + ">"


def _write_rich(annot, style):
    """/RC (the text and its look as XHTML) and /DS (the look as CSS), kept in step with the mark: Foxit and Acrobat draw a text mark from
    them, so without this they would go on showing the old text."""
    doc = annot.parent.parent
    family, size, bold, italic = style["font"], style["fontsize"], style["bold"], style["italic"]
    span = (f"font-size:{size:g}pt;font-style:{'italic' if italic else 'normal'};font-weight:{'bold' if bold else 'normal'};"
            f"color:{_hex(style['color'])};text-align:{ALIGNS[style['align']]};"
            + ("text-decoration:underline;" if style["underline"] else "") + f"font-family:{family}")
    paragraphs = "".join(f'<p dir="ltr"><span style="{span}">{html.escape(line, quote=False)}</span></p>' for line in _plain(annot.info["content"]).split("\n"))
    doc.xref_set_key(annot.xref, "RC", _pdf_string(
        '<?xml version="1.0"?><body xmlns="http://www.w3.org/1999/xhtml" xmlns:xfa="http://www.xfa.org/schema/xfa-data/1.0/" '
        f'xfa:APIVersion="Acrobat:11.0.0" xfa:spec="2.0.2">{paragraphs}</body>'))
    shorthand = ("italic " if italic else "") + ("bold " if bold else "")
    doc.xref_set_key(annot.xref, "DS", _pdf_string(f"font: {shorthand}'{family}' ,sans-serif {size:.2f}pt;color:{_hex(style['color'])}"))


def set_text_style(annot, font=None, fontsize=None, color=None, fill=KEEP, align=None, width=None, bold=None, italic=None, underline=None,
                   border_color=KEEP):
    """Change a text mark. Only what is given changes; fill=None removes the background. The text re-wraps in its box."""
    _adopt(annot)
    doc = annot.parent.parent
    font = textfont.canonical(font) if font else None
    textfont.set_flags(annot, bold, italic, underline)
    if border_color is not KEEP:
        _set_border_color(annot, border_color)
    if font:  # the family the app draws it in; a mark the app has not drawn yet gets it from its /DA below
        doc.xref_set_key(annot.xref, textfont.MARKER, "/" + font.replace(" ", ""))
    if fill is None:
        doc.xref_set_key(annot.xref, "C", "null")
    keep = annot.colors["stroke"] if fill is KEEP else fill  # update() sets the background (/C) every time, so say what it is
    if align is not None:
        doc.xref_set_key(annot.xref, "Q", str(int(align)))
    if width is not None:
        annot.set_border(width=width)
    annot.update(fontname=FONTS[font] if font else None, fontsize=fontsize or 0, text_color=color, fill_color=keep or None)
    _grow_to_fit(annot.parent, annot)  # a bigger or wider font, or a thicker border, may no longer fit
    _finish(annot.parent, annot)


def set_mark_style(annot, color=KEEP, width=None, fontsize=None, fill=KEEP, see_through=None, **text):
    """Change a mark. Only what is given changes; None for `color` or `fill` means no line or no fill."""
    kind = annot.type[1]
    if kind == "FreeText":
        set_text_style(annot, color=None if color is KEEP else color, width=width, fontsize=fontsize, fill=fill, **text)
        return
    if kind in ("Stamp", "Redact"):
        return
    if see_through is not None:
        annot.set_opacity(_opacity(see_through))
    if kind in _CLOSED or kind == "Line":
        now = annot.colors
        _paint(annot, tuple(now["stroke"] or ()) if color is KEEP else color,
               tuple(now["fill"] or ()) if fill is KEEP else fill, annot.border["width"] if width is None else width)
    else:
        if color is not KEEP and color:
            annot.set_colors(stroke=color)
        if width is not None and not is_markup(annot):
            annot.set_border(width=max(width, MIN_WIDTH))
    annot.update()


def mark_to_bytes(page, annot) -> bytes:
    """One blank page holding a copy of this mark only, for the clipboard. None of the page's own content goes along."""
    with pymupdf.open() as one:
        one.insert_pdf(page.parent, from_page=page.number, to_page=page.number)
        copy = one[0]
        # annots() skips links and form fields, so the position is counted the same way on both pages
        keep = next(i for i, a in enumerate(page.annots()) if a.xref == annot.xref)
        kept = [a.xref for a in copy.annots()][keep]
        one.xref_set_key(copy.xref, "Annots", f"[{kept} 0 R]")  # nothing else: no links, no fields
        one.xref_set_key(one.pdf_catalog(), "AcroForm", "null")
        one.xref_set_key(copy.xref, "Contents", "null")
        one.xref_set_key(copy.xref, "Resources", "<<>>")
        return one.tobytes(garbage=4, deflate=True)


def paste_mark(doc, number: int, data: bytes) -> int:
    """Add the mark from mark_to_bytes() to page `number`; returns its xref there."""
    with pymupdf.open("pdf", data) as one:
        doc.insert_pdf(one)
    temp = doc.page_count - 1
    xref = next(iter(doc[temp].annots())).xref
    page = doc[number]
    have = [f"{x[0]} 0 R" for x in page.annot_xrefs()]
    doc.xref_set_key(page.xref, "Annots", "[" + " ".join([*have, f"{xref} 0 R"]) + "]")
    doc.xref_set_key(xref, "P", f"{page.xref} 0 R")
    doc.xref_set_key(doc[temp].xref, "Annots", "null")
    doc.delete_page(temp)
    return xref


def delete_mark(page, annot):
    page.delete_annot(annot)
