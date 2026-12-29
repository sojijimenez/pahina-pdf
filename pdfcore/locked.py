"""A locked copy: every mark, signature and form field becomes part of the page, in a new file.
It stops casual changes. It does not prove who signed."""
import os

import pymupdf

from pdfcore.document import PdfDoc, SaveError
from pdfcore.pageops import write_bytes


def save_locked_copy(pdf: PdfDoc, path: str, drop_marks: bool = False) -> None:
    """Write the locked copy of `pdf` as it is now to a file that does not exist yet. `pdf` is not touched.
    `drop_marks`: the person chose to continue without applying, so the boxes are left out and the text stays."""
    if os.path.exists(path):
        raise SaveError("A locked copy is always a new file, and that one already exists. Choose a new name.")
    doc = pdf.copy_doc()
    try:
        for page in doc:
            if drop_marks:
                for xref in [a.xref for a in page.annots(types=[pymupdf.PDF_ANNOT_REDACT])]:
                    page.delete_annot(page.load_annot(xref))
            elif next(page.annots(types=[pymupdf.PDF_ANNOT_REDACT]), None) is not None:
                raise SaveError("This file has redaction marks that are not applied, so what they cover would still be in the copy. "
                                "Click Apply redactions (or delete the marks), then save the locked copy.")
        try:
            doc.bake(annots=True, widgets=True)
            # garbage=3 also drops what the marks leave behind (their text, the signature as a separate object)
            write_bytes(doc.tobytes(garbage=3, deflate=True, encryption=pymupdf.PDF_ENCRYPT_KEEP), path)
        except Exception:
            raise SaveError("The locked copy could not be saved. Check that the folder still exists and can be written to, "
                            "and that the disk is not full. Your file was not changed.") from None
    finally:
        doc.close()
