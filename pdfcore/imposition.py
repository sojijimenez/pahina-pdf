"""Print layout: scale, pages per sheet, booklet. Builds a new document; the source is not changed."""
import math

import pymupdf

MARGIN = 18
_GRID = {1: (1, 1), 2: (1, 2), 4: (2, 2), 6: (2, 3), 9: (3, 3), 16: (4, 4)}  # (short side, long side) cell counts


def booklet_order(n):
    """Pairs of page numbers per printed side, in print order; -1 is a blank. n is padded to a multiple of 4."""
    m = math.ceil(n / 4) * 4
    fix = lambda p: p if p < n else -1
    sides = []
    for k in range(m // 4):
        sides += [(fix(m - 1 - 2 * k), fix(2 * k)), (fix(2 * k + 1), fix(m - 2 - 2 * k))]
    return sides


def impose(doc, pages, sheet, per_sheet=1, scale="fit", percent=100, booklet=False, valign="top", halign="center", follow_page=False):
    """valign (top, middle, bottom) and halign (left, center, right) place a page inside its cell at actual size or a custom percent;
    fit to paper is always centred. follow_page: each sheet is turned portrait or landscape to match its first page
    (not for booklets), so a mixed document keeps its landscape pages landscape."""
    if per_sheet not in _GRID:
        raise ValueError("Pages per sheet must be 1, 2, 4, 6, 9 or 16.")
    if valign not in ("top", "middle", "bottom") or halign not in ("left", "center", "right"):
        raise ValueError("Alignment must be top, middle or bottom and left, center or right.")
    w, h = sheet
    if booklet:
        per_sheet, (w, h) = 2, (max(w, h), min(w, h))  # two pages side by side on a sheet turned landscape
        sides = [[pages[p] if p >= 0 else -1 for p in pair] for pair in booklet_order(len(pages))]
    else:
        sides = [list(pages[i:i + per_sheet]) for i in range(0, len(pages), per_sheet)]
    short, long_ = _GRID[per_sheet]
    paper = (min(w, h), max(w, h))
    # show_pdf_page ignores a source page's /Rotate and crops wrongly on rotated pages (PyMuPDF 1.28), so
    # draw from a copy with /Rotate cleared and turn each page upright with rotate= instead.
    wanted = sorted({p for p in pages if p >= 0})
    if doc.get_ocgs() or doc.is_form_pdf:  # layer settings and the form belong to the whole document
        src, at = pymupdf.open("pdf", doc.tobytes()), {p: p for p in wanted}
    else:  # only the pages needed: copying a big document for one sheet is slow
        # shortcut: document-wide colour settings (output intent) are not carried over, copy them if colours ever print differently
        src, at = pymupdf.open(), {p: i for i, p in enumerate(wanted)}
        for p, i in at.items():
            src.insert_pdf(doc, from_page=p, to_page=p, links=False, final=i == len(wanted) - 1)
    turn = {}
    for page in src:  # show_pdf_page copies page content only: burn the marks in, but not redactions still waiting
        for a in list(page.annots(types=[pymupdf.PDF_ANNOT_REDACT])):
            page.delete_annot(a)
    src.bake()
    for p in wanted:
        turn[p] = (360 - src[at[p]].rotation) % 360
        src[at[p]].set_rotation(0)
    out = pymupdf.open()
    for side in sides:
        if follow_page and not booklet:
            first = doc[side[0]].rect
            w, h = (paper[1], paper[0]) if first.width > first.height else paper
        cols, rows = (long_, short) if w >= h else (short, long_)
        cw, ch = w / cols, h / rows
        sheet_page = out.new_page(width=w, height=h)
        for slot, page_no in enumerate(side):
            if page_no < 0:
                continue  # blank pad in a booklet
            r, c = divmod(slot, cols)
            pw, ph = doc[page_no].rect.width, doc[page_no].rect.height  # as displayed, after /Rotate
            if scale == "fit":
                s = min((cw - 2 * MARGIN) / pw, (ch - 2 * MARGIN) / ph)
                s = min(s, 1) if per_sheet > 1 else s
            else:
                s = 1 if scale == "actual" else percent / 100
            ax, ay = (halign, valign) if scale != "fit" else ("center", "middle")
            x0 = c * cw + {"left": 0, "center": (cw - pw * s) / 2, "right": cw - pw * s}[ax]
            y0 = r * ch + {"top": 0, "middle": (ch - ph * s) / 2, "bottom": ch - ph * s}[ay]
            # shortcut: at actual size or a custom percent a page bigger than its cell overlaps its neighbours; clip when needed
            sheet_page.show_pdf_page(pymupdf.Rect(x0, y0, x0 + pw * s, y0 + ph * s), src, at[page_no], rotate=turn[page_no])
    return out
