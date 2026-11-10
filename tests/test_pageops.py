import os

import pymupdf
import pytest
from helpers import labels, open_

from pdfcore.pageops import (
    delete_pages, extract_pages, insert_blank, insert_pdf_pages, merge,
    move_pages, replace_pages, rotate_pages, split_by_bookmarks, split_every,
    unique_path,
)


def test_rotate(text_pdf):
    d = open_(text_pdf); rotate_pages(d, [0, 2], 90); rotate_pages(d, [0], 90)
    assert [d[i].rotation for i in (0, 1, 2)] == [180, 0, 90]


def test_rotate_left_wraps(text_pdf):
    d = open_(text_pdf); rotate_pages(d, [0], -90)
    assert d[0].rotation == 270


def test_delete(text_pdf):
    d = open_(text_pdf); delete_pages(d, [0, 9])
    assert d.page_count == 8 and labels(d)[0] == "2"


def test_delete_all_refused(text_pdf):
    d = open_(text_pdf)
    with pytest.raises(ValueError):
        delete_pages(d, list(range(10)))


def test_insert_from_file(text_pdf, bookmarks_pdf):
    d = open_(text_pdf); insert_pdf_pages(d, bookmarks_pdf, [0, 1], at=1)
    assert d.page_count == 12 and labels(d)[0] == "1" and labels(d)[3] == "2"


def test_insert_blank(text_pdf):
    d = open_(text_pdf); insert_blank(d, 0, like_page=0)
    assert d[0].get_text() == "" and d[0].rect == d[1].rect


def test_replace(text_pdf, bookmarks_pdf):
    d = open_(text_pdf); replace_pages(d, [4], bookmarks_pdf, [0])
    assert d.page_count == 10 and labels(d)[4] != "5"


def test_replace_unequal_counts(text_pdf, bookmarks_pdf):
    with pytest.raises(ValueError):
        replace_pages(open_(text_pdf), [4], bookmarks_pdf, [0, 1])


def test_move(text_pdf):
    d = open_(text_pdf); move_pages(d, [9] + list(range(9)))
    assert labels(d)[:2] == ["10", "1"]


def test_move_not_a_permutation(text_pdf):
    with pytest.raises(ValueError):
        move_pages(open_(text_pdf), [0, 0, 1])


def test_extract(text_pdf):
    d = open_(text_pdf); out = extract_pages(d, [3, 4])
    assert labels(out) == ["4", "5"] and d.page_count == 10


def test_merge_selected_pages(text_pdf, bookmarks_pdf):
    m = merge([(text_pdf, [0, 1, 2]), (bookmarks_pdf, [4]), (text_pdf, None)])
    assert m.page_count == 3 + 1 + 10 and labels(m)[:3] == ["1", "2", "3"]


def test_merge_keeps_bookmarks_of_whole_files(bookmarks_pdf):
    m = merge([(bookmarks_pdf, None)])
    assert [t[1] for t in m.get_toc()] == ["Part A", "Part B", "Part C"]


def test_split_every(text_pdf):
    assert [p.page_count for p in split_every(open_(text_pdf), 4)] == [4, 4, 2]


def test_split_by_bookmarks(bookmarks_pdf):
    parts = split_by_bookmarks(open_(bookmarks_pdf))
    assert [p.page_count for _, p in parts] == [2, 2, 2]
    assert [t for t, _ in parts] == ["Part A", "Part B", "Part C"]


def test_split_by_bookmarks_pages_before_first_go_in_first(text_pdf):
    d = open_(text_pdf); d.set_toc([[1, "Late", 3], [1, "Later", 6]])
    assert [p.page_count for _, p in split_by_bookmarks(d)] == [5, 5]


def test_split_by_bookmarks_none(text_pdf):
    with pytest.raises(ValueError) as e:
        split_by_bookmarks(open_(text_pdf))
    assert "bookmark" in str(e.value).lower()


def test_unique_path(tmp_path):
    (tmp_path / "a.pdf").write_bytes(b"")
    assert unique_path(str(tmp_path / "a.pdf")).endswith("a (2).pdf")
    (tmp_path / "a (2).pdf").write_bytes(b"")
    assert unique_path(str(tmp_path / "a.pdf")).endswith("a (3).pdf")
    assert unique_path(str(tmp_path / "new.pdf")) == str(tmp_path / "new.pdf")


@pytest.fixture
def logo_pdf(tmp_path):
    """25 pages that all show the same noisy image (a letterhead)."""
    doc = pymupdf.open()
    pix = pymupdf.Pixmap(pymupdf.csRGB, 200, 200, os.urandom(200 * 200 * 3), False)
    xref = 0
    for _ in range(25):
        xref = doc[doc.new_page().number].insert_image((50, 50, 250, 250), pixmap=None if xref else pix, xref=xref)
    path = tmp_path / "logo.pdf"; doc.save(path, garbage=1, deflate=True)
    return str(path)


def _size(doc):
    return len(doc.tobytes(garbage=1, deflate=True))


def test_shared_image_not_copied_per_page(logo_pdf):
    src = open_(logo_pdf); base = _size(src)
    assert _size(extract_pages(src, list(range(25)))) < base * 2
    assert _size(merge([(logo_pdf, list(range(25)))])) < base * 2
    assert _size(split_every(src, 25)[0]) < base * 2
    d = open_(logo_pdf); replace_pages(d, list(range(25)), logo_pdf, list(range(25)))
    assert _size(d) < base * 2


def test_typed_order_and_duplicates_kept(text_pdf):
    out = extract_pages(open_(text_pdf), [2, 0, 1, 2])
    assert labels(out) == ["3", "1", "2", "3"]


def test_replace_noncontiguous(text_pdf, bookmarks_pdf):
    d = open_(text_pdf); replace_pages(d, [7, 1], bookmarks_pdf, [0, 5])
    assert d.page_count == 10 and labels(d)[1] != "2" and labels(d)[7] != "8" and labels(d)[0] == "1" and labels(d)[2] == "3"


def test_write_pdf_writes_and_leaves_no_tmp(text_pdf, tmp_path):
    from pdfcore.pageops import write_pdf
    out = tmp_path / "o.pdf"; write_pdf(extract_pages(open_(text_pdf), [0, 1]), str(out))
    assert open_(out).page_count == 2 and not list(tmp_path.glob("*.tmp"))
    write_pdf(extract_pages(open_(text_pdf), [0]), str(out)); assert open_(out).page_count == 1  # replaced whole


def test_write_pdf_failure_is_plain_english_and_keeps_the_old_file(text_pdf, tmp_path):
    import os
    import stat

    from pdfcore.document import SaveError
    from pdfcore.pageops import write_pdf
    out = tmp_path / "o.pdf"; write_pdf(extract_pages(open_(text_pdf), [0, 1]), str(out)); os.chmod(out, stat.S_IREAD)
    with pytest.raises(SaveError) as e:
        write_pdf(extract_pages(open_(text_pdf), [0]), str(out))
    assert "could not be saved" in str(e.value) and open_(out).page_count == 2 and not list(tmp_path.glob("*.tmp"))


def test_write_bytes_replaces_whole_and_cleans_up(tmp_path):
    from pdfcore.pageops import write_bytes
    out = tmp_path / "o.bin"; write_bytes(b"one", str(out)); write_bytes(b"two!", str(out))
    assert out.read_bytes() == b"two!" and not list(tmp_path.glob("*.tmp"))
    with pytest.raises(Exception, match="could not be saved"):
        write_bytes(b"x", str(tmp_path / "nodir" / "o.bin"))
