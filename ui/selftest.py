"""PahinaPDF.exe --selftest: does everything the app needs from its bundled parts, without showing a window.
A step that cannot work in the installed program (a missing Qt plugin, the OCR data, pdf2docx) fails here, not for a user."""
import os
import tempfile

import pymupdf


class SelftestError(Exception):
    def __init__(self, step: str, error: Exception):
        super().__init__(f"{step}: {error}")
        self.step = step


def _scan_pdf(folder: str) -> str:
    """A one-page PDF that is only a picture of the word "Selftest" (so OCR has real work to do)."""
    src = pymupdf.open().new_page(width=300, height=120)
    src.insert_text((20, 70), "Selftest", fontsize=40)
    doc = pymupdf.open()
    page = doc.new_page(width=300, height=120)
    page.insert_image(page.rect, pixmap=src.get_pixmap(dpi=300, colorspace=pymupdf.csGRAY))
    path = os.path.join(folder, "scan.pdf")
    doc.save(path)
    doc.close()
    return path


def run() -> list[tuple[str, str]]:
    """Run every step. Returns [(step, detail)], or raises SelftestError naming the step that failed."""
    done = []

    def step(name, fn):
        try:
            done.append((name, fn()))
        except Exception as e:
            raise SelftestError(name, e) from e

    with tempfile.TemporaryDirectory() as tmp:
        text_path = os.path.join(tmp, "text.pdf")
        doc = pymupdf.open()
        doc.new_page().insert_text((72, 72), "Hello from Pahina PDF", fontsize=18)
        doc.save(text_path)
        doc.close()  # an open file cannot be deleted on Windows, even when a step fails

        def render():
            with pymupdf.open(text_path) as d:
                pix = d[0].get_pixmap(dpi=72)
            if pix.width < 1 or pix.height < 1 or len(set(pix.samples[::997])) < 2:
                raise ValueError("the page rendered blank")
            return f"{pix.width}x{pix.height} px"

        def ocr():
            from pdfcore.ocr import ocr_document
            with pymupdf.open(_scan_pdf(tmp)) as scan:
                if ocr_document(scan) != 1 or not scan[0].search_for("Selftest"):
                    raise ValueError("the scanned word was not found")
            return "read a scanned word"

        def word():
            from pdfcore.convert import to_word  # loads pdf2docx and OpenCV
            out = os.path.join(tmp, "out.docx")
            to_word(text_path, out)
            if os.path.getsize(out) < 1000:
                raise ValueError("the Word file is empty")
            return f"{os.path.getsize(out)} bytes"

        def compress():
            from pdfcore.compress import compress as run_compress
            with pymupdf.open(text_path) as d:
                data = run_compress(d, "medium")
            if not data.startswith(b"%PDF"):
                raise ValueError("the compressed file is not a PDF")
            return f"{len(data)} bytes"

        def window():
            os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # nothing is shown
            from PySide6.QtWidgets import QApplication

            from pdfcore.document import PdfDoc
            from ui import theme
            from ui.app import DocTab, MainWindow
            app = QApplication.instance() or QApplication([])
            theme.apply(app)
            win = MainWindow()
            tab = DocTab(PdfDoc.open(text_path))  # not open_file: that would add the file to the user's recent list
            win.tabs.addTab(tab, "selftest")
            app.processEvents()
            n = tab.view.rendered_count()
            win.deleteLater()  # not close(): closing a tab writes its last page into the user's settings
            if n < 1:
                raise ValueError("no page was drawn")
            return f"{n} page drawn"

        def single_window():
            from ui.single import FileServer, send_files  # QtNetwork and the named mutex: the one-window hand-over
            name = f"PahinaPDF-selftest-{os.getpid()}"  # never the real name: the program may be open
            first, second = FileServer(name), FileServer(name)
            try:
                if not first.start() or second.start():
                    raise ValueError("the first process did not take the window, or a second one did too")
                if not send_files([], name=name, wait=2):
                    raise ValueError("a second launch could not reach the first")
            finally:
                first.close()
                second.close()
            return "second launch reaches the first"

        def fonts():
            from pdfcore import textfont
            from pdfcore.marks import add_box, text_style
            families = [f for f in ("Arial", "Times New Roman", "Courier New") if textfont.available(f)]
            if not families:
                return "no Arial, Times New Roman or Courier New on this PC: text marks fall back to MuPDF's own fonts"
            text = "\u20b11,250,000.00 Se\u00f1or"
            doc = pymupdf.open()
            page = doc.new_page()
            page.set_rotation(90)  # the turned page is where a hand-written appearance goes wrong
            for i, family in enumerate(families):
                add_box(page, (60, 100 + 70 * i, 330, 160 + 70 * i), text, 14, (0, 0, 0), 1, family, (1, 1, 0.8), bold=True, italic=True, underline=True)
            data = doc.tobytes(garbage=1, deflate=True)
            doc.close()
            with pymupdf.open("pdf", data) as saved:  # saved and reopened, as a user's file would be
                page2 = saved[0]  # the page owns the marks: keep it
                marks = list(page2.annots())
                for family, mark in zip(families, marks):
                    st = text_style(mark)
                    if mark.info["content"] != text or st["font"] != family or not (st["bold"] and st["italic"] and st["underline"]):
                        raise ValueError(f"the {family} mark lost its text or its style")
                base = [saved.xref_get_key(x, "BaseFont")[1] for x in range(1, saved.xref_length()) if saved.xref_get_key(x, "BaseFont")[0] != "null"]
                if len({b for b in base if "+" in b}) < len(families):
                    raise ValueError("a font was not embedded")
            return f"{len(families)} fonts, bold italic underline, {len(data)} bytes, subsets embedded"

        def signature():
            from pdfcore.signature import clean  # OpenCV and numpy inside the installed program
            sheet = pymupdf.open().new_page(width=300, height=120)
            sheet.draw_bezier((30, 90), (90, 10), (180, 110), (270, 30), color=(0, 0, 0.5), width=3)
            path = os.path.join(tmp, "signed.png")
            sheet.get_pixmap(dpi=150).save(path)
            return f"paper removed, {len(clean(path))} bytes"

        for name, fn in (("render", render), ("ocr", ocr), ("word", word), ("compress", compress), ("window", window),
                         ("single_window", single_window), ("fonts", fonts), ("signature", signature)):
            step(name, fn)
    return done
