"""PDF to Word, Excel, pictures and text; pictures and Word to PDF."""
import logging
import os
import re
import shutil
import subprocess
import tempfile

import openpyxl
import pymupdf

from pdfcore.document import PdfError
from pdfcore.pageops import unique_path

_PAGE_LOG = re.compile(r"^\((\d+)/(\d+)\) Page")


class ConvertError(PdfError):
    pass


class _Progress(logging.Handler):
    """pdf2docx reports "(i/n) Page i" twice (reading, then writing), so report 2n steps."""

    def __init__(self, progress):
        super().__init__(logging.INFO)
        self.progress, self.done = progress, 0

    def emit(self, record):
        m = _PAGE_LOG.match(record.getMessage())
        if m:
            self.done += 1
            self.progress(self.done, 2 * int(m.group(2)))


def to_word(src_path, out_path, progress=None):
    from pdf2docx import Converter  # slow import (loads OpenCV)
    root, level, handler = logging.getLogger(), logging.getLogger().level, _Progress(progress) if progress else None
    if handler:
        root.addHandler(handler)
        root.setLevel(min(level, logging.INFO) or logging.INFO)
    try:
        cv = Converter(src_path)
        try:
            cv.convert(out_path)
        finally:
            cv.close()
    finally:
        if handler:
            root.removeHandler(handler)
            root.setLevel(level)


def to_excel(doc, out_path):
    wb, count = openpyxl.Workbook(), 0
    wb.remove(wb.active)
    for page in doc:
        tables = page.find_tables().tables
        if not tables:
            continue
        ws = wb.create_sheet(f"Page {page.number + 1}")
        for t in tables:
            for row in t.extract():
                ws.append(row)
            ws.append([])  # blank row between tables on one page
            count += 1
    if not count:
        raise ValueError("No tables were found in this PDF.")
    wb.save(out_path)
    return count


def to_images(doc, pages, folder, fmt, dpi, stem=None):
    """Files are named <stem>_p001.png; the stem is the file's name unless given (a document opened from memory has none)."""
    stem = stem or os.path.splitext(os.path.basename(doc.name or ""))[0] or "page"
    os.makedirs(folder, exist_ok=True)
    files = []
    for p in pages:
        path = unique_path(os.path.join(folder, f"{stem}_p{p + 1:03d}.{fmt}"))
        doc[p].get_pixmap(dpi=dpi).save(path)
        files.append(path)
    return files


def to_text(doc, out_path):
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\f".join(page.get_text() for page in doc))


def images_to_pdf(paths):
    doc = pymupdf.open()
    for path in paths:
        pix = pymupdf.Pixmap(path)
        # Page size is the picture's size at its own dpi; pictures with no dpi count as 96.
        xdpi, ydpi = pix.xres or 96, pix.yres or 96
        page = doc.new_page(width=pix.width * 72 / xdpi, height=pix.height * 72 / ydpi)
        page.insert_image(page.rect, filename=path)
    return doc


def _word(src, out):
    import pythoncom  # COM must be started on the calling thread (the UI runs this off the main thread)
    import win32com.client
    pythoncom.CoInitialize()
    try:
        word = win32com.client.DispatchEx("Word.Application")
        try:
            word.Visible = False
            d = word.Documents.Open(src, ReadOnly=True, AddToRecentFiles=False)
            try:
                d.ExportAsFixedFormat(out, 17)  # 17 = wdExportFormatPDF
            finally:
                d.Close(False)
        finally:
            word.Quit()
    finally:
        pythoncom.CoUninitialize()


def _libreoffice(src, out):
    exe = shutil.which("soffice") or next(
        (p for p in (r"C:\Program Files\LibreOffice\program\soffice.exe",
                     r"C:\Program Files (x86)\LibreOffice\program\soffice.exe") if os.path.exists(p)), None)
    if not exe:
        raise FileNotFoundError("soffice")
    folder = os.path.dirname(out)
    subprocess.run([exe, "--headless", "--convert-to", "pdf", "--outdir", folder, src],
                   check=True, capture_output=True, timeout=180)
    os.replace(os.path.join(folder, os.path.splitext(os.path.basename(src))[0] + ".pdf"), out)  # named after the source


def word_to_pdf(docx_path, out_path):
    """Returns "word" or "libreoffice", whichever made the file."""
    src, out = os.path.abspath(docx_path), os.path.abspath(out_path)
    for how, run in (("word", _word), ("libreoffice", _libreoffice)):
        with tempfile.TemporaryDirectory(dir=os.path.dirname(out)) as tmp:  # never leave half a file at out
            made = os.path.join(tmp, "made.pdf")
            try:
                run(src, made)
                os.replace(made, out)
                return how
            except Exception:  # tool missing or it failed: try the next one
                continue
    raise ConvertError("Word to PDF needs Microsoft Word or LibreOffice on this computer. "
                       "If you have one of them, check that this file opens there.")
