"""Links and bookmarks already in a file. Only two kinds of link are ever followed: to a page, or to the web."""
from urllib.parse import urlsplit

import pymupdf

WEB = ("http", "https", "mailto")


def links(page) -> list[tuple[pymupdf.Rect, str, object]]:
    """(displayed rect, kind, target): "page" with a page number, "web" with an address, "other" (never followed)."""
    found, link = [], page.first_link
    while link:
        kind, target = "other", None  # another file, a program to start, a script, an address that cannot be read
        try:
            if not link.is_external:  # MuPDF's own reading: get_links() gives some pages counted from 1
                kind, target = "page", int(page.parent.resolve_link(link.uri)[0])
            elif urlsplit(link.uri).scheme.lower() in WEB:
                kind, target = "web", link.uri
        except Exception:  # one bad link must not stop the others
            pass
        found.append((pymupdf.Rect(link.rect), kind, target))
        link = link.next
    return found


def bookmarks(doc) -> list[tuple[int, str, int]]:
    """(level, title, page counted from 0; below 0 when it leads nowhere in this file)."""
    try:
        return [(level, title, page - 1) for level, title, page in doc.get_toc()]
    except Exception:  # a damaged list of bookmarks must not stop the file from opening
        return []
