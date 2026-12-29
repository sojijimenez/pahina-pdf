"""Every way a PDF can write "go to this page" lands on that page, for links and bookmarks."""
import pymupdf
import pytest

from pdfcore import links

VIEWS = ["/Fit", "/FitH 700", "/FitB", "/FitR 0 0 100 100", "/XYZ 0 700 0", "/FitV 3", "/FitBH 5", "/FitBV 5"]


def build(bodies, extra=None):
    """Five pages; one link annotation on page 1 for each body, outline entries from `extra(refs)`."""
    d = pymupdf.open()
    for _ in range(5):
        d.new_page()
    refs = [d.page_xref(i) for i in range(5)]
    d.xref_set_key(d.pdf_catalog(), "Names",
                   f"<</Dests<</Names[(n1)[{refs[3]} 0 R /Fit](n2)[{refs[3]} 0 R /XYZ 0 0 0]]>>>>")
    annots = []
    for k, body in enumerate(bodies):
        x = d.get_new_xref()
        y = 10 + 20 * k
        d.update_object(x, f"<</Type/Annot/Subtype/Link/Rect[10 {y} 60 {y + 15}]{body.format(p=f'{refs[2]} 0 R')}>>")
        annots.append(f"{x} 0 R")
    d.xref_set_key(refs[0], "Annots", "[" + " ".join(annots) + "]")
    if extra:
        extra(d, f"{refs[2]} 0 R")
    return pymupdf.open("pdf", d.tobytes())


@pytest.mark.parametrize("view", VIEWS)
@pytest.mark.parametrize("form", ["/Dest[{p} VIEW]", "/A<</S/GoTo/D[{p} VIEW]>>"])
def test_a_page_link_goes_to_its_page(view, form):
    doc = build([form.replace("VIEW", view)])
    assert [(k, t) for _, k, t in links.links(doc[0])] == [("page", 2)]


@pytest.mark.parametrize("body", ["/Dest(n1)", "/A<</S/GoTo/D(n2)>>"])
def test_a_named_link_goes_to_its_page(body):
    assert [(k, t) for _, k, t in links.links(build([body])[0])] == [("page", 3)]


def test_a_broken_web_address_does_not_stop_the_other_links():
    doc = build(["/A<</S/URI/URI(http://[bad)>>", "/A<</S/URI/URI(https://example.org/)>>"])
    assert [(k, t) for _, k, t in links.links(doc[0])] == [("other", None), ("web", "https://example.org/")]


@pytest.mark.parametrize("view", VIEWS)
def test_a_bookmark_goes_to_its_page(view):
    def outline(d, page):
        root, item = d.get_new_xref(), d.get_new_xref()
        d.update_object(root, f"<</Type/Outlines/First {item} 0 R/Last {item} 0 R/Count 1>>")
        d.update_object(item, f"<</Title(Mark)/Parent {root} 0 R/Dest[{page} {view}]>>")
        d.xref_set_key(d.pdf_catalog(), "Outlines", f"{root} 0 R")

    assert links.bookmarks(build([], outline)) == [(1, "Mark", 2)]
