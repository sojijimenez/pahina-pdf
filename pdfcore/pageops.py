"""Page operations on pymupdf documents. Callers do PdfDoc.checkpoint() first."""
import os
from contextlib import contextmanager

import pymupdf

from pdfcore.document import SaveError


@contextmanager
def _source(src):
    """A PDF to take pages from: a path, or a document that is already open (left open)."""
    if isinstance(src, pymupdf.Document):
        yield src
    else:
        with pymupdf.open(src) as doc:
            yield doc


def _copy_pages(dst, src, pages, at):
    # One insert_pdf per run of consecutive pages: each call copies shared images and fonts again.
    i = 0
    while i < len(pages):
        j = i
        while j + 1 < len(pages) and pages[j + 1] == pages[j] + 1:
            j += 1
        dst.insert_pdf(src, from_page=pages[i], to_page=pages[j], start_at=at + i)
        i = j + 1


def rotate_pages(doc, pages, degrees):
    for p in pages:
        doc[p].set_rotation((doc[p].rotation + degrees) % 360)


def delete_pages(doc, pages):
    if set(pages) >= set(range(doc.page_count)):
        raise ValueError("A PDF needs at least one page. Keep at least one page.")
    doc.delete_pages(sorted(set(pages)))


def insert_pdf_pages(doc, src_path, src_pages, at):
    with _source(src_path) as src:
        _copy_pages(doc, src, src_pages, at)


def insert_blank(doc, at, like_page):
    size = doc[like_page].rect
    doc.new_page(pno=at, width=size.width, height=size.height)


def replace_pages(doc, pages, src_path, src_pages):
    if len(pages) != len(src_pages):
        raise ValueError(
            f"You chose {len(pages)} page(s) to replace but {len(src_pages)} page(s) to put in. "
            "The two numbers must match."
        )
    if len(set(pages)) != len(pages):
        raise ValueError("Each page to replace can be listed only once.")
    n = doc.page_count
    with _source(src_path) as src:
        _copy_pages(doc, src, src_pages, n)
    slot = {p: n + i for i, p in enumerate(pages)}
    doc.select([slot.get(p, p) for p in range(n)])


def move_pages(doc, new_order):
    if sorted(new_order) != list(range(doc.page_count)):
        raise ValueError("The new page order must list every page exactly once.")
    doc.select(new_order)


def extract_pages(doc, pages):
    out = pymupdf.open()
    _copy_pages(out, doc, pages, 0)
    return out


def merge(items):
    out = pymupdf.open()
    toc = []
    for path, pages in items:
        with _source(path) as src:
            start = out.page_count
            if pages is None:  # whole file keeps its bookmarks (insert_pdf does not copy them)
                out.insert_pdf(src)
                toc += [[lvl, t, p + start] for lvl, t, p in src.get_toc() if p > 0]
            else:
                _copy_pages(out, src, pages, start)
    if toc:
        out.set_toc(toc)
    return out


def split_every(doc, n):
    if n < 1:
        raise ValueError("Pages per part must be 1 or more.")
    return [extract_pages(doc, list(range(i, min(i + n, doc.page_count))))
            for i in range(0, doc.page_count, n)]


def split_by_bookmarks(doc):
    starts = {}
    for level, title, page in doc.get_toc():
        if level == 1 and page > 0:
            starts.setdefault(page - 1, title)  # two bookmarks on one page: first wins
    if not starts:
        raise ValueError("This file has no bookmarks to split by.")
    firsts = sorted(starts)
    firsts[0] = 0  # pages before the first bookmark go into the first part
    ends = firsts[1:] + [doc.page_count]
    titles = [starts[p] for p in sorted(starts)]
    return [(t, extract_pages(doc, list(range(a, b)))) for t, a, b in zip(titles, firsts, ends)]


def unique_path(path):
    stem, ext = os.path.splitext(path)
    out, n = path, 1
    while os.path.exists(out):
        n += 1
        out = f"{stem} ({n}){ext}"
    return out


def write_pdf(doc, path):
    write_bytes(doc.tobytes(garbage=1, deflate=True), path)


def write_bytes(data, path):
    """Save a new file the safe way: a .tmp next to it, then swapped in. A failure leaves the old file as it was."""
    tmp = path + ".tmp"
    try:
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise SaveError("The file could not be saved. Check that the folder exists and the file is not open in another program.") from None
