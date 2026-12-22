"""Find text in one document (screen rectangles) or in every PDF under a folder (page and snippet)."""
import os
from typing import Iterator, NamedTuple

import pymupdf

CONTEXT = 40  # characters of snippet on each side of the match


class Hit(NamedTuple):
    path: str
    page: int  # 0-based; -1 when the file could not be read
    snippet: str
    error: str | None


def is_scan(page) -> bool:
    """A page that is only a picture: it has an image and no text. (A blank page is not a scan.)"""
    # the image check is cheap and skips the text read on ordinary pages
    return bool(page.get_images()) and not page.get_text().strip()


def scanned_pages(doc) -> list[int]:
    """0-based pages that are only a picture."""
    return [page.number for page in doc if is_scan(page)]


def find_in_doc(doc, term, match_case=False):
    """[(page, [displayed rects])] for pages with hits only."""
    if not term.strip():
        return []
    found = []
    for page in doc:
        # search_for ignores case, so for match case keep only the hits whose own text contains the term
        rects = [r for r in page.search_for(term) if not match_case or term in page.get_textbox(r)]
        if rects:
            turn = page.rotation_matrix  # once per page: working it out for every hit is slow
            rects = [r * turn for r in rects]
            found.append((page.number, rects))
    return found


def _snippet(text, term, match_case):
    text, term = " ".join(text.split()), " ".join(term.split())
    i = (text if match_case else text.lower()).find(term if match_case else term.lower())
    return None if i < 0 else text[max(0, i - CONTEXT): i + len(term) + CONTEXT]


def search_folder(folder, term, recursive=True, match_case=False, cancel=None) -> Iterator[Hit]:
    if not term.strip():
        return
    for root, dirs, files in os.walk(folder):
        if not recursive:
            dirs.clear()
        for name in sorted(files):
            if not name.lower().endswith(".pdf"):
                continue
            if cancel and cancel():
                return
            path = os.path.join(root, name)
            try:
                with pymupdf.open(path) as doc:
                    if doc.needs_pass:
                        yield Hit(path, -1, "", "This file is password protected, so it was skipped.")
                        continue
                    for page in doc:
                        if cancel and cancel():
                            return
                        snip = _snippet(page.get_text(), term, match_case)
                        if snip is not None:
                            yield Hit(path, page.number, snip, None)
            except Exception:  # MuPDF raises several error types for bad files
                yield Hit(path, -1, "", "This file is not a PDF or is damaged, so it was skipped.")
