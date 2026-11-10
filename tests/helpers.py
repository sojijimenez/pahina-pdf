"""Small test helpers shared by all pdfcore and UI tests."""
import pymupdf


def open_(path):
    return pymupdf.open(str(path))


def open_bytes(b):
    return pymupdf.open("pdf", b)


def labels(doc):
    """The N of "Page N" on every page."""
    return [doc[i].get_text().split()[1] for i in range(doc.page_count)]


def render(page):
    return page.get_pixmap(dpi=72).tobytes("png")


def render_clip(page, rect):
    """PNG of a displayed-coordinates area (as the page looks, after /Rotate)."""
    return page.get_pixmap(dpi=72, clip=pymupdf.Rect(rect)).tobytes("png")


def baked_text(doc, i):
    """Text of page i with annotations burned in, as another reader would show it."""
    copy = open_bytes(doc.tobytes())
    copy.bake()
    return copy[i].get_text()


def make_png(path, w, h):
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, w, h), False)
    pix.set_rect(pix.irect, (40, 90, 200))
    pix.save(str(path))
    return str(path)


def make_red_png(path):
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 100, 50), False)
    pix.set_rect(pix.irect, (255, 0, 0))
    pix.save(str(path))


def red_ratio(png_bytes, rect):
    """Share of red pixels inside rect of a 72-dpi render (points = pixels)."""
    pix = pymupdf.Pixmap(png_bytes)
    r = pymupdf.IRect(pymupdf.Rect(rect)) & pix.irect
    n = red = 0
    for y in range(r.y0, r.y1):
        for x in range(r.x0, r.x1):
            p = pix.pixel(x, y)
            n += 1
            red += p[0] > 200 and p[1] < 80 and p[2] < 80
    return red / n if n else 0.0


def _displayed(page, rect):
    return rect * page.rotation_matrix


def baked_lines(d, page_no):
    """The text lines of a page as drawn with its marks burned in (what any other viewer shows), as (text, rect)."""
    copy = open_bytes(d.tobytes()); copy.bake(); page = copy[page_no]  # bbox are in unrotated space: turn them to what is displayed
    return [(" ".join("".join(s["text"] for s in l["spans"]).split()), _displayed(page, pymupdf.Rect(l["bbox"])).normalize())
            for b in page.get_text("dict")["blocks"] if b["type"] == 0 for l in b["lines"]]


def foxit_mark(page, rect, text="Time In 8:00 AM", size=9.5, bold=True, italic=False, color="#FF0000", family="Courier New"):
    """A text mark as Foxit writes a typewriter mark: /IT /FreeTextTypewriter, /DS and /RC (XHTML) holding the look, a /DA with only a
    font and size (no colour), no border, no fill. Built from the keys REVIEW read in a real Foxit file, none of its data. Its
    appearance is whatever MuPDF drew when it was made; nothing here redraws it."""
    doc = page.parent
    a = page.add_freetext_annot(rect, text, fontsize=size, fontname="cour", text_color=(1, 0, 0))
    x = a.xref
    weight, style = "bold" if bold else "normal", "italic" if italic else "normal"
    doc.xref_set_key(x, "IT", "/FreeTextTypewriter")
    doc.xref_set_key(x, "Subj", "(Typewriter)")
    doc.xref_set_key(x, "DS", f"(font: '{family}' ,sans-serif {size:.2f}pt;color:{color})")
    doc.xref_set_key(x, "RC", '(<?xml version="1.0"?><body xmlns="http://www.w3.org/1999/xhtml" xmlns:xfa="http://www.xfa.org/schema/xfa-data/1.0/" '
                              'xfa:APIVersion="Acrobat:11.0.0" xfa:spec="2.0.2"><p dir="ltr"><span style="font-size:' + f"{size}pt;font-style:{style};"
                              f'font-weight:{weight};color:{color};text-align:left">{text}</span></p></body>)')
    doc.xref_set_key(x, "DA", "( /" + family.replace(" ", "#20") + f" {size} Tf)")
    doc.xref_set_key(x, "BS", "<</W 0>>")
    doc.xref_set_key(x, "Q", "0")
    doc.xref_set_key(x, "C", "null")
    doc.xref_set_key(x, "CL", "null")
    return a


def ap_bytes(doc, xref):
    """The mark's normal appearance stream, byte for byte."""
    ap = doc.xref_get_key(xref, "AP/N")[1]
    return doc.xref_stream(int(ap.split()[0]))
