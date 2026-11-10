"""Task 39: a redrawn text keeps its glyphs where they were (first baseline, line pitch); typewriter text widens instead of wrapping."""
import pymupdf
import pytest
from helpers import baked_lines, foxit_mark
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from uihelpers import click, double_click, shown, type_and_commit

from pdfcore import marks, textfont
from pdfcore.marks import add_box, add_text, set_mark_text
from ui.app import MainWindow
from ui.tools import TypewriterTool

SCALE = 8  # render at 8x: a quarter of a point is two pixels


def foxit_with_own_appearance(page, rect, text, baselines, size=9.5):
    """A Foxit-style mark whose appearance puts its text where `baselines` says (distances below the top of the box, one per line),
    whatever the app would choose. The lines of `text` are capital H and E, which sit exactly on the baseline."""
    a = foxit_mark(page, rect, text, size)
    doc, r = page.parent, pymupdf.Rect(rect)
    ap = int(doc.xref_get_key(a.xref, "AP/N")[1].split()[0])
    doc.xref_set_key(ap, "BBox", f"[0 0 {r.width:g} {r.height:g}]")
    doc.xref_set_key(ap, "Matrix", "[1 0 0 1 0 0]")
    ops = ["q 1 0 0 rg BT /Cour %g Tf" % size]
    for line, base in zip(text.replace("\r\n", "\n").split("\n"), baselines):
        ops.append(f"1 0 0 1 2 {r.height - base:g} Tm ({line}) Tj")
    ops.append("ET Q")
    doc.update_stream(ap, "\n".join(ops).encode("ascii"))
    return a


def ink_rows(page, rect, scale=SCALE):
    """Runs of rows with ink in the area, as (top, bottom) in points from the top of the area: one run per text line."""
    clip = pymupdf.Rect(rect)
    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=clip, alpha=False)
    rows = [y for y in range(pix.height) if any(sum(pix.pixel(x, y)) < 600 for x in range(0, pix.width, 2))]
    runs = []
    for y in rows:
        if runs and y - runs[-1][1] <= 1:
            runs[-1][1] = y
        else:
            runs.append([y, y])
    return [(a / scale, (b + 1) / scale) for a, b in runs]


@pytest.fixture
def page():
    doc = pymupdf.open()
    return doc, doc.new_page(width=609, height=1001)


# ---- the glyphs stay where they were ----------------------------------------------------------------------

@pytest.mark.parametrize("baseline", [5.5, 7.5, 11.0])
def test_a_no_change_edit_keeps_the_first_baseline_within_half_a_point(page, baseline):
    doc, pg = page
    a = foxit_with_own_appearance(pg, (100, 300, 300, 320), "HEHEHE", [baseline])
    clip = (100, 296, 300, 324)
    before = ink_rows(pg, clip)
    set_mark_text(a, "HEHEHE")  # redrawn by the app
    after = ink_rows(pg, clip)
    assert len(before) == len(after) == 1
    assert after[0][1] == pytest.approx(before[0][1], abs=0.5)  # the baseline (the bottom of the capitals)
    assert after[0][0] == pytest.approx(before[0][0], abs=0.6)  # and so, within the two fonts' capital heights, the top


def test_the_line_pitch_is_kept_too(page):
    doc, pg = page
    a = foxit_with_own_appearance(pg, (100, 300, 300, 335), "HEHE\nHEHE", [7.5, 7.5 + 10.0])  # 10 pt between lines (the app's own is 11.4)
    clip = (100, 296, 300, 340)
    before = ink_rows(pg, clip)
    set_mark_text(a, "HEHE\nHEHE")
    after = ink_rows(pg, clip)
    assert len(before) == len(after) == 2
    for b, f in zip(before, after):
        assert f[1] == pytest.approx(b[1], abs=0.5)
    assert after[1][1] - after[0][1] == pytest.approx(10.0, abs=0.5)


def test_a_change_keeps_the_baseline_and_a_new_line_follows_at_the_same_pitch(page):
    doc, pg = page
    a = foxit_with_own_appearance(pg, (100, 300, 300, 335), "HEHE\nHEHE", [6.0, 6.0 + 10.0])
    set_mark_text(a, "HEHE\nHEHE\nHEHE")
    rows = ink_rows(pg, (100, 296, 300, 350))
    assert len(rows) == 3
    assert rows[0][1] - 4 == pytest.approx(6.0, abs=0.5)  # (the rows are counted from the top of the area, 4 pt above the box)
    assert rows[1][1] - rows[0][1] == pytest.approx(10.0, abs=0.5) and rows[2][1] - rows[1][1] == pytest.approx(10.0, abs=0.5)


def test_moving_and_restyling_keep_it_too(page):
    doc, pg = page
    a = foxit_with_own_appearance(pg, (100, 300, 300, 320), "HEHEHE", [6.5])
    marks.move_mark(pg, a, pymupdf.Rect(120, 400, 320, 420))
    rows = ink_rows(pg, (120, 396, 320, 424))
    assert rows[0][1] - 4 == pytest.approx(6.5, abs=0.5)
    marks.set_text_style(a, bold=False)
    assert ink_rows(pg, (120, 396, 320, 424))[0][1] - 4 == pytest.approx(6.5, abs=0.5)


def test_an_unreadable_appearance_falls_back_to_the_apps_own_layout(page):
    doc, pg = page
    a = foxit_mark(pg, (100, 300, 300, 320), "HEHEHE", 9.5)
    ap = int(doc.xref_get_key(a.xref, "AP/N")[1].split()[0])
    doc.update_stream(ap, b"q Q")  # no text in it
    set_mark_text(a, "HEHEHE")
    rows = ink_rows(pg, (100, 296, 300, 324))
    assert rows and rows[0][1] - 4 == pytest.approx(textfont.pad(0) + 0.95 * 9.5, abs=0.6)


def test_the_apps_own_typewriter_text_and_a_foxit_one_line_up_on_the_same_baseline(page):
    doc, pg = page
    foxit = foxit_with_own_appearance(pg, (100, 300, 300, 312), "HEHEHE", [textfont.pad(0) + 0.95 * 9.5])
    mine = add_text(pg, (100, 400), "HEHEHE", 9.5, (1, 0, 0), 0, "Courier New", bold=True)
    set_mark_text(foxit, "HEHEHE")
    a = ink_rows(pg, (100, 296, 300, 324))[0][1] - 4
    b = ink_rows(pg, (100, 396, 300, 424))[0][1] - 4
    assert a == pytest.approx(b, abs=0.5)


# ---- the editor shows the same place ----------------------------------------------------------------------

def test_the_editor_shows_the_text_where_the_finished_mark_puts_it(qapp, tmp_path):
    doc = pymupdf.open()
    pg = doc.new_page(width=609, height=1001)
    foxit_with_own_appearance(pg, (100, 300, 300, 320), "HEHEHE", [6.0])
    path = tmp_path / "f.pdf"
    doc.save(path)
    w = MainWindow()
    t = shown(w, str(path))
    w.show()
    t.view.set_zoom(4.0)
    double_click(t, 0, (150, 308))
    ed = t.view.editor
    ed.setTextInteractionFlags(Qt.NoTextInteraction)
    QApplication.processEvents()

    def rows_in_view():
        r = t.view.mapFromScene(t.view.page_to_scene(0, pymupdf.Rect(100, 296, 300, 324))).boundingRect()
        img = t.view.viewport().grab(r).toImage()
        z = t.view.zoom
        hit = [y for y in range(img.height()) if any(img.pixelColor(x, y).red() > 170 and img.pixelColor(x, y).green() < 90 and img.pixelColor(x, y).blue() < 90
                                                     for x in range(8, img.width() - 8))]
        return hit[0] / z, (hit[-1] + 1) / z
    editing = rows_in_view()
    ed.setTextInteractionFlags(Qt.TextEditorInteraction)
    ed.moveCursor(ed.textCursor().MoveOperation.End)
    ed.insertPlainText("H")
    QTest.keyClick(ed, Qt.Key_Return, Qt.ControlModifier)
    t.view.tool.deselect()
    QApplication.processEvents()
    finished = rows_in_view()
    assert editing[1] == pytest.approx(finished[1], abs=0.6) and editing[0] == pytest.approx(finished[0], abs=0.8), (editing, finished)


# ---- typewriter text widens instead of wrapping --------------------------------------------------------------

LONG_LINE = "A long line of typed text that is certainly wider than the first hundred and sixty points of a new typewriter text"


def test_a_typewriter_text_is_marked_as_one_the_way_foxit_does(page):
    doc, pg = page
    a = add_text(pg, (100, 300), "typed", 12)
    assert doc.xref_get_key(a.xref, "IT")[1] == "/FreeTextTypewriter"
    b = add_box(pg, (100, 400, 300, 450), "boxed", 12)
    assert doc.xref_get_key(b.xref, "IT")[1] != "/FreeTextTypewriter"


def test_typing_a_long_line_widens_the_editor_and_the_mark_and_never_wraps(qapp, tmp_path):
    doc = pymupdf.open()
    doc.new_page(width=609, height=1001)
    path = tmp_path / "blank.pdf"
    doc.save(path)
    w = MainWindow()
    t = shown(w, str(path))
    w.show()
    w.mark_bar.set_font("Arial")
    w.mark_bar.set_fontsize(12)
    t.view.set_tool(TypewriterTool(t))
    click(t, 0, (60, 300))
    ed = t.view.editor
    w0 = ed.width()
    ed.insertPlainText("Short")
    QApplication.processEvents()
    h1 = ed.height()
    ed.insertPlainText(LONG_LINE[5:])
    QApplication.processEvents()
    assert ed.width() > w0 + 100 and ed.height() == h1  # wider, not taller: one line
    assert "\n" not in ed.toPlainText() and ed.document().blockCount() == 1 and ed.document().lineCount() == 1
    QTest.keyClick(ed, Qt.Key_Return, Qt.ControlModifier)
    pg = t.pdf.doc[0]
    a = list(pg.annots())[0]
    need = textfont.metrics(textfont.path("Arial")).width("Short" + LONG_LINE[5:], 12)
    assert a.rect.width >= need and len(baked_lines(t.pdf.doc, 0)) == 1


def test_a_foxit_typewriter_text_also_widens_when_you_add_to_it(page):
    doc, pg = page
    a = foxit_with_own_appearance(pg, (100, 300, 200, 312), "HEHE", [8.0])
    set_mark_text(a, "HEHE " + LONG_LINE)
    assert a.rect.width > 300  # wider than the 100 pt it had
    assert len(ink_rows(pg, (100, 296, 560, 324))) == 1  # one line of ink


def test_a_dragged_text_box_still_wraps(page):
    doc, pg = page
    b = add_box(pg, (100, 300, 200, 330), LONG_LINE, 12, (0, 0, 0), 1)
    assert b.rect.width == pytest.approx(100, abs=1) and b.rect.height > 40  # as before: the width stays, the box grows taller


def test_dragging_a_typewriter_texts_handle_makes_its_width_a_chosen_one_that_wraps(page):
    doc, pg = page
    a = add_text(pg, (100, 300), LONG_LINE, 12)
    wide = a.rect.width
    marks.move_mark(pg, a, pymupdf.Rect(100, 300, 100 + wide / 3, 330))
    assert doc.xref_get_key(a.xref, "IT")[1] != "/FreeTextTypewriter"  # now a text box in all but name
    assert a.rect.width == pytest.approx(wide / 3, abs=1) and a.rect.height > 30  # it wrapped to the width chosen
    set_mark_text(a, LONG_LINE + " and more")
    assert a.rect.width == pytest.approx(wide / 3, abs=1)  # and a later edit keeps that width


def test_moving_a_typewriter_text_without_resizing_keeps_it_a_typewriter_text(page):
    doc, pg = page
    a = add_text(pg, (100, 300), "typed", 12)
    marks.move_mark(pg, a, a.rect + (50, 50, 50, 50))
    assert doc.xref_get_key(a.xref, "IT")[1] == "/FreeTextTypewriter"
