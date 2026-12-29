"""Makes the made-up files for the Android first trial.

Run with Apps\\PDF Reader\\.venv\\Scripts\\python.exe; argument = output folder.
"""
import random
import sys
from pathlib import Path

import fitz
from docx import Document
from docx.shared import Pt

ROWS = [
    ("Item", "Unit", "Qty", "Amount"),
    ("Bond paper", "ream", "10", "2500.00"),
    ("Ink bottle", "piece", "4", "1280.50"),
    ("Folder", "box", "2", "640.25"),
]
PARAGRAPHS = [
    "This made-up letter tests whether a converter keeps plain paragraphs as editable text.",
    "Señor Peña of Barangay Niño paid ₱4,420.75 for the supplies listed below.",
]
WORDS = (
    "office report paper budget record month supply total review letter staff "
    "public project market school water road bridge value amount date signed "
    "annual quarter local village clerk asset stock order issue receipt"
).split()


def letter_docx(path):
    doc = Document()
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(11)
    doc.sections[0].header.paragraphs[0].text = "MADE-UP MUNICIPALITY OF SAMPLE - Test Header"
    title = doc.add_paragraph()
    title.add_run("Bold Subject: Trial letter").bold = True
    for text in PARAGRAPHS:
        doc.add_paragraph(text)
    table = doc.add_table(rows=4, cols=3, style="Table Grid")
    for r, row in enumerate(table.rows):
        for c, cell in enumerate(row.cells):
            cell.text = f"Row {r + 1} Col {c + 1}"
    doc.add_page_break()
    doc.add_paragraph("Second page of the made-up letter. Ñ ñ ₱ 100.00")
    doc.add_paragraph("Very truly yours,")
    doc.save(path)


def table_pdf(path):
    """Two paragraphs and a ruled 4-row, 3-column table (12 cells)."""
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    font = fitz.Font(fontfile="C:/Windows/Fonts/arial.ttf")
    writer = fitz.TextWriter(page.rect)
    writer.append((72, 90), "This made-up page tests conversion to Word and Excel.", font, 11)
    writer.append((72, 112), "The table below has four rows and three columns.", font, 11)
    rows = [(r[0], r[2], r[3]) for r in ROWS]
    xs, top, height = [72, 252, 342, 452], 150, 22
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            writer.append((xs[c] + 5, top + r * height + 15), value, font, 11)
    writer.write_text(page)
    for r in range(len(rows) + 1):
        page.draw_line((xs[0], top + r * height), (xs[-1], top + r * height))
    for x in xs:
        page.draw_line((x, top), (x, top + len(rows) * height))
    doc.save(path)


def form_pdf(path):
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 80), "Made-up form. Highlight this sentence please.", fontsize=12)
    page.insert_text((72, 130), "Name:", fontsize=12)
    page.insert_text((72, 170), "Agree:", fontsize=12)
    name = fitz.Widget()
    name.field_name, name.field_type = "name", fitz.PDF_WIDGET_TYPE_TEXT
    name.rect = fitz.Rect(130, 115, 380, 137)
    page.add_widget(name)
    agree = fitz.Widget()
    agree.field_name, agree.field_type = "agree", fitz.PDF_WIDGET_TYPE_CHECKBOX
    agree.rect = fitz.Rect(130, 156, 148, 174)
    page.add_widget(agree)
    doc.save(path)


def scan_pdf(path, truth):
    """100 words drawn, then flattened to a picture, like a clean scan."""
    rng = random.Random(7)
    words = [rng.choice(WORDS) for _ in range(100)]
    source = fitz.open()
    page = source.new_page(width=595, height=842)
    for i in range(20):
        page.insert_text((60, 80 + i * 28), " ".join(words[i * 5:i * 5 + 5]), fontsize=14)
    pix = page.get_pixmap(dpi=200, colorspace=fitz.csGRAY)
    scan = fitz.open()
    scan.new_page(width=595, height=842).insert_image(fitz.Rect(0, 0, 595, 842), pixmap=pix)
    scan.save(path, deflate=True)
    truth.write_text(" ".join(words), encoding="utf-8")


def large_pdf(path):
    doc = fitz.open()
    for n in range(1, 501):
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 80), f"Made-up large file, page {n} of 500", fontsize=14)
        for i in range(30):
            page.insert_text((72, 120 + i * 20), " ".join(WORDS[(n + i) % 20:][:8]), fontsize=11)
    doc.save(path, deflate=True, garbage=3)


def main():
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    letter_docx(out / "letter.docx")
    table_pdf(out / "table.pdf")
    form_pdf(out / "form.pdf")
    scan_pdf(out / "scan.pdf", out / "scan_words.txt")
    large_pdf(out / "large.pdf")
    assert fitz.open(out / "large.pdf").page_count == 500
    print("made:", ", ".join(sorted(p.name for p in out.iterdir())))


if __name__ == "__main__":
    main()
