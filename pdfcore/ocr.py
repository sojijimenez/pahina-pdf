"""OCR: adds an invisible text layer to scanned pages and leaves the picture untouched."""
import os
import sys

import pymupdf

from pdfcore.marks import to_unrotated

_HELV = pymupdf.Font("helv")


def tessdata_dir():
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "resources", "tessdata")


def _read_words(page, dpi):
    """OCR the page as displayed (rotation applied) on a scratch page: OCR of a /Rotate page itself drops words."""
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, annots=False)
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
