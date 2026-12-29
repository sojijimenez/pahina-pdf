"""Checks the files the trial app wrote, with a second program on the laptop.

Run with Apps\\PDF Reader\\.venv\\Scripts\\python.exe; argument = folder pulled from the phone.
"""
import sys
from pathlib import Path

import docx
import fitz
import openpyxl

out = Path(sys.argv[1])
results = []


def check(name, ok, detail):
    results.append(ok)
    print("PASS" if ok else "FAIL", name, "-", detail)


if (out / "form-copy.pdf").exists():
    page = fitz.open(out / "form-copy.pdf")[0]
    kinds = sorted(a.type[1] for a in page.annots())
    values = {w.field_name: w.field_value for w in page.widgets()}
    ok = kinds == ["FreeText", "Highlight", "Ink"] and values["name"] == "Juan Dela Cruz" and values["agree"] != "Off"
    check("1 marks and form", ok, f"{kinds} {values}")
    page.get_pixmap(dpi=80).save(out / "form-copy.png")

if (out / "letter.pdf").exists():
    pdf = fitz.open(out / "letter.pdf")
    text = "".join(p.get_text() for p in pdf)
    missing = [t for t in ("Test Header", "Trial letter", "Peña", "Niño", "₱", "Row 4 Col 3") if t not in text]
    check("2 Word to PDF", pdf.page_count == 2 and not missing, f"{pdf.page_count} pages, missing {missing}")
    for n, p in enumerate(pdf, 1):
        p.get_pixmap(dpi=80).save(out / f"letter-p{n}.png")

if (out / "table.docx").exists():
    d = docx.Document(out / "table.docx")
    text = "\n".join(p.text for p in d.paragraphs)
    shapes = [(len(t.rows), len(t.columns)) for t in d.tables]
    ok = "conversion to Word and Excel" in text and (4, 3) in shapes
    check("3 PDF to Word", ok, f"{len(d.paragraphs)} paragraphs, tables {shapes}")

if (out / "table.xlsx").exists():
    sheet = openpyxl.load_workbook(out / "table.xlsx").active
    rows = [[c.value for c in r] for r in sheet.iter_rows()]
    amounts = [r[2] for r in rows[1:] if len(r) == 3]
    ok = len(rows) == 4 and all(len(r) == 3 for r in rows) and amounts == [2500, 1280.5, 640.25]
    check("4 PDF to Excel", ok, f"{rows}")

print(f"{sum(results)}/{len(results)} passed")
