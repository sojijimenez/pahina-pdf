"""Watermark and redaction. Points and rects in are displayed coordinates; search_for and the
redaction annotations work in unrotated page space, so each side is converted explicitly."""
import pymupdf

from pdfcore.marks import to_unrotated


def add_watermark(doc, pages, text, fontsize=60, color=(0.8, 0, 0), angle=45, opacity=0.3):
    for i in pages:
        page = doc[i]
        page.wrap_contents()  # a stray transform left open by the page content would move the watermark
        c = (page.rect.tl + page.rect.br) / 2  # displayed centre (this PyMuPDF has no Rect.center)
        w = pymupdf.get_text_length(text, fontname="helv", fontsize=fontsize)
        # Start point is worked out as displayed, then converted; rotate= makes the text read upright on /Rotate pages.
        # morph turns the text about the centre (turning commutes with the page's quarter turns).
        page.insert_text(to_unrotated(page, (c.x - w / 2, c.y + fontsize * 0.35)), text, fontname="helv",
                         fontsize=fontsize, color=color, fill_opacity=opacity, render_mode=0, rotate=page.rotation,
                         morph=(to_unrotated(page, c), pymupdf.Matrix(angle)))


def mark_redaction(page, rect):
    return page.add_redact_annot(to_unrotated(page, rect), fill=(0, 0, 0))


def mark_text_matches(doc, term, match_case=False):
    n = 0
    for page in doc:
        for hit in page.search_for(term):
            if match_case and term not in page.get_textbox(hit):  # search_for ignores case
                continue
            page.add_redact_annot(hit, fill=(0, 0, 0))
            n += 1
    return n


def apply_redactions(doc):
    """Pages changed. Removes text, picture pixels and line art under the marks, and fills them black."""
    return sum(bool(page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_PIXELS,
                                          graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED))
               for page in doc)
