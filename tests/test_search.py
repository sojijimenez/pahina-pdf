import shutil
from pathlib import Path

import pytest
from helpers import open_

from pdfcore.marks import to_displayed
from pdfcore.search import find_in_doc, search_folder


def test_find_in_doc(text_pdf):
    hits = find_in_doc(open_(text_pdf), "page 5"); assert [p for p, _ in hits] == [4]


def test_find_match_case(text_pdf):
    assert find_in_doc(open_(text_pdf), "ALPHA", match_case=True) == [] and len(find_in_doc(open_(text_pdf), "ALPHA")) == 10


def test_find_returns_displayed_rects(rotated_pdf):
    d = open_(rotated_pdf); hits = dict(find_in_doc(d, "beta"))
    for i in (1, 2):
        assert hits[i][0] == to_displayed(d[i], d[i].search_for("beta")[0])
        assert hits[i][0].width > hits[i][0].height  # upright as displayed


def test_find_empty_term(text_pdf):
    assert find_in_doc(open_(text_pdf), "") == [] and find_in_doc(open_(text_pdf), "  ") == []


def test_search_folder(tmp_path, text_pdf, encrypted_pdf):
    sub = tmp_path / "f" / "sub"; sub.mkdir(parents=True)
    shutil.copy(text_pdf, tmp_path / "f" / "a.pdf"); shutil.copy(text_pdf, sub / "b.pdf"); shutil.copy(encrypted_pdf, tmp_path / "f" / "e.pdf")
    hits = list(search_folder(str(tmp_path / "f"), "Page 3"))
    assert {Path(h.path).name for h in hits if h.page == 2} == {"a.pdf", "b.pdf"} and any(h.error and h.path.endswith("e.pdf") for h in hits)
    assert {Path(h.path).name for h in search_folder(str(tmp_path / "f"), "Page 3", recursive=False) if h.page >= 0} == {"a.pdf"}
    assert "Page 3" in next(h for h in hits if h.page == 2).snippet


def test_search_folder_one_hit_per_page_with_snippet_context(tmp_path, text_pdf):
    folder = tmp_path / "f"; folder.mkdir(); shutil.copy(text_pdf, folder / "a.pdf")  # text_pdf itself sits in tmp_path
    hits = list(search_folder(str(folder), "beta"))
    assert [h.page for h in hits] == list(range(10)) and all(h.error is None for h in hits)
    assert hits[0].snippet == "Page 1 alpha beta gamma"  # whole short page: under 40 characters each side


def test_search_folder_snippet_is_trimmed(tmp_path):
    import pymupdf
    d = pymupdf.open(); p = d.new_page()
    p.insert_text((20, 50), "x" * 30 + " " + "y" * 30 + " NEEDLE " + "z" * 30 + " " + "w" * 30, fontsize=6)
    d.save(tmp_path / "long.pdf")
    h = next(search_folder(str(tmp_path), "needle"))
    assert "NEEDLE" in h.snippet and len(h.snippet) <= 40 + len("NEEDLE") + 40


def test_search_folder_reports_damaged_and_goes_on(tmp_path, text_pdf):
    (tmp_path / "bad.pdf").write_bytes(b"not a pdf"); (tmp_path / "notes.txt").write_text("Page 3")
    shutil.copy(text_pdf, tmp_path / "good.PDF")
    hits = list(search_folder(str(tmp_path), "Page 3"))
    assert any(h.page == -1 and h.error and "damaged" in h.error for h in hits)
    assert any(h.page == 2 and h.path.endswith("good.PDF") for h in hits) and not any(h.path.endswith(".txt") for h in hits)


def test_search_folder_cancel(tmp_path, text_pdf):
    for n in "abc":
        shutil.copy(text_pdf, tmp_path / f"{n}.pdf")
    seen = []
    for h in search_folder(str(tmp_path), "alpha", cancel=lambda: len(seen) >= 3):
        seen.append(h)
    assert len(seen) == 3


def test_search_folder_match_case(tmp_path, text_pdf):
    folder = tmp_path / "f"; folder.mkdir(); shutil.copy(text_pdf, folder / "a.pdf")
    assert list(search_folder(str(folder), "ALPHA", match_case=True)) == [] and len(list(search_folder(str(folder), "ALPHA"))) == 10
