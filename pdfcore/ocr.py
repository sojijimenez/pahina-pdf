"""OCR: adds an invisible text layer to scanned pages and leaves the picture untouched."""
import os
import sys

import numpy as np
import pymupdf

from pdfcore.marks import to_unrotated

_HELV = pymupdf.Font("helv")


def tessdata_dir():
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "resources", "tessdata")


def _long_runs(dark, length):
    """Pixels that belong to a dark run of at least `length` pixels along each row."""
    h, w = dark.shape
    if length >= w:
        return np.zeros_like(dark)
    c = np.zeros((h, w + 1), np.int32)
    np.cumsum(dark, axis=1, out=c[:, 1:])
    full = (c[:, length:] - c[:, :-length]) == length  # a run of `length` starts here
    f = np.zeros((h, full.shape[1] + 1), np.int32)
    np.cumsum(full, axis=1, out=f[:, 1:])
    idx = np.arange(w)
    hi = np.minimum(idx, full.shape[1] - 1) + 1
    lo = np.maximum(idx - length + 1, 0)
    return (f[:, hi] - f[:, lo]) > 0


def _remove_ruled_lines(pix, dpi):
    """Whiten the ruled lines of tables and forms. Tesseract reads cell borders as "|" or "I" and loses table rows."""
    a = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, :pix.width].copy()
    dark = a < 170
    # A scanned line is slightly tilted: it steps up or down a pixel every so often. Thickening the dark pixels by
    # one pixel across the line keeps it one unbroken run.
    tall = dark.copy()
    tall[1:] |= dark[:-1]
    tall[:-1] |= dark[1:]
    wide = dark.copy()
    wide[:, 1:] |= dark[:, :-1]
    wide[:, :-1] |= dark[:, 1:]
    across = _long_runs(tall, max(20, round(dpi * 0.4)))  # horizontal: 0.4 inch, longer than any word's stroke
    down = _long_runs(wide.T.copy(), max(20, round(dpi * 0.3))).T  # vertical: 0.3 inch, taller than any letter
    # A line is also thin: at most 0.03 inch (about 2 pt) across, measured with the crossing lines taken out. The
    # stems of big heading letters (30 pt and up) are taller than 0.3 inch but thicker than that, so they stay.
    thick = max(3, round(dpi * 0.03)) + 1
    ruled = across & ~_long_runs((dark & ~down).T.copy(), thick).T
    ruled |= down & ~_long_runs(dark & ~across, thick)
    if not ruled.any():
        return pix
    grow = ruled.copy()  # take the line's grey edges too
    grow[1:] |= ruled[:-1]
    grow[:-1] |= ruled[1:]
    grow[:, 1:] |= ruled[:, :-1]
    grow[:, :-1] |= ruled[:, 1:]
    a[grow & (a < 230)] = 255
    return pymupdf.Pixmap(pymupdf.csGRAY, pix.width, pix.height, a.tobytes(), 0)


def _read_words(page, dpi):
    """OCR the page as displayed (rotation applied) on a scratch page: OCR of a /Rotate page itself drops words."""
    # The cleaning happens only on this scratch copy; the page picture itself is never changed.
    pix = _remove_ruled_lines(page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, annots=False), dpi)
    scratch = pymupdf.open().new_page(width=page.rect.width, height=page.rect.height)
    scratch.insert_image(scratch.rect, pixmap=pix)
    tp = scratch.get_textpage_ocr(dpi=dpi, full=True, language="eng", tessdata=tessdata_dir())
    return scratch.get_text("words", textpage=tp)  # displayed coordinates


def _stretch(page, sx):
    """Scale along the text direction by sx. Text runs along displayed x, which is not unrotated x on /Rotate pages."""
    lin = lambda m: pymupdf.Matrix(m.a, m.b, m.c, m.d, 0, 0)
    return lin(page.rotation_matrix) * pymupdf.Matrix(sx, 0, 0, 1, 0, 0) * lin(page.derotation_matrix)


def ocr_document(doc, pages=None, dpi=300, skip_text_pages=True, progress=None, cancel=None):
    todo = list(range(doc.page_count) if pages is None else pages)
    if skip_text_pages:
        todo = [i for i in todo if not doc[i].get_text().strip()]
    asc, desc = _HELV.ascender, -_HELV.descender
    done = 0
    for i in todo:
        if cancel and cancel():
            break
        page = doc[i]
        page.wrap_contents()  # a stray transform left open by the page content would move the text
        for x0, y0, x1, y1, word, *_ in _read_words(page, dpi):
            natural = pymupdf.get_text_length(word, fontname="helv", fontsize=1)
            if natural and y1 > y0:
                # Size the text to the word's height and stretch it to its width, so search hits and
                # selections cover just the word on the scan.
                size = (y1 - y0) / (asc + desc)
                start = to_unrotated(page, (x0, y0 + asc * size))
                page.insert_text(start, word, fontname="helv", fontsize=size, render_mode=3, rotate=page.rotation,
                                 morph=(start, _stretch(page, (x1 - x0) / (natural * size))))
        done += 1
        if progress:
            progress(done, len(todo))
    return done
