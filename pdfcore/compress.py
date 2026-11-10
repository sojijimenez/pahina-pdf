"""Compress a PDF into new bytes; the document passed in is never changed."""
import pymupdf

LEVELS = {"basic": None, "high": (200, 80), "medium": (150, 65), "low": (100, 50)}  # (dpi target, JPEG quality)


def compress(doc, level, password=None):
    """A password-protected file stays protected with the same password, so it must be given."""
    if level not in LEVELS:
        raise ValueError(f"Unknown compression level '{level}'. Choose one of: {', '.join(LEVELS)}.")
    if doc.is_encrypted and password is None:
        raise ValueError("Give the password so the compressed copy stays protected.")
    copy = pymupdf.open("pdf", doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_KEEP))
    if copy.needs_pass and not copy.authenticate(password):
        raise ValueError("That password is not correct. Try again.")
    if LEVELS[level]:
        dpi, quality = LEVELS[level]
        copy.rewrite_images(dpi_threshold=dpi + 10, dpi_target=dpi, quality=quality)
    copy.subset_fonts()
    return copy.tobytes(garbage=4, deflate=True, clean=True, use_objstms=1, encryption=pymupdf.PDF_ENCRYPT_KEEP)
