"""A picture as PDF pages: turned the way the camera says, and fitted to paper or kept at its own size."""
import struct

import cv2
import numpy as np
import pymupdf

from pdfcore.document import PdfError

EXTENSIONS = (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".gif")
PAPERS = {"A4": (595, 842), "Letter": (612, 792), "Long": (612, 936)}  # points, upright
MAX_PAGE = 14400  # points: the biggest page a PDF allows
TURNS = {3: 180, 6: 270, 8: 90}  # the camera's note -> how far insert_image turns it (anticlockwise)
MIRRORED = (2, 4, 5, 7)
DAMAGED = "This file cannot be read as a picture. It may be damaged, or not really a picture."


class PictureError(PdfError):
    pass


def is_picture(path: str) -> bool:
    return str(path).lower().endswith(EXTENSIONS)


def _orientation(data: bytes) -> int:
    """The camera's "which way up" number (EXIF tag 274) of a JPEG or TIFF; 1 (as stored) if it says nothing."""
    # shortcut: the same note in a PNG or GIF is ignored (phones save photos as JPEG)
    try:
        if data[:2] == b"\xff\xd8":
            at = 2
            while data[at] == 0xFF and data[at + 1] != 0xDA:  # the header blocks, up to the picture itself
                length = struct.unpack_from(">H", data, at + 2)[0]
                if data[at + 1] == 0xE1 and data[at + 4:at + 10] == b"Exif\x00\x00":
                    data = data[at + 10:at + 2 + length]
                    break
                at += 2 + length
            else:
                return 1
        order = {b"II": "<", b"MM": ">"}[data[:2]]
        start = struct.unpack_from(order + "I", data, 4)[0]
        for i in range(struct.unpack_from(order + "H", data, start)[0]):
            entry = start + 2 + 12 * i
            if struct.unpack_from(order + "H", data, entry)[0] == 0x0112:
                return struct.unpack_from(order + "H", data, entry + 8)[0]
    except (IndexError, KeyError, struct.error):
        pass
    return 1


def _frames(path: str) -> list[tuple[bytes, int]]:
    """[(picture bytes, orientation)], one per page: a TIFF can hold several. A JPEG stays as it is (no quality lost)."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        raise PictureError("This file cannot be read. Check that it still exists and is not locked by another program.") from None
    try:
        turn = _orientation(data)
        if data[:4] in (b"II*\x00", b"MM\x00*"):
            ok, images = cv2.imdecodemulti(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
            if ok and len(images) > 1:
                return [(cv2.imencode(".png", img)[1].tobytes(), 1) for img in images]
        if turn in MIRRORED:  # rare: write it again the right way round (imdecode applies the camera's note)
            img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
            data, turn = cv2.imencode(".png", img)[1].tobytes(), 1
        pymupdf.Pixmap(data)  # raises if it is not a picture
    except Exception:  # MuPDF and OpenCV raise several error types for bad data
        raise PictureError(DAMAGED) from None
    return [(data, turn)]


def page_count(path: str) -> int:
    """Pages the picture will make. Raises PictureError if it cannot be used."""
    return len(_frames(path))


def to_doc(path: str, paper: str | None = "A4") -> pymupdf.Document:
    """A new document with the picture on it, upright. `paper` is a key of PAPERS (the page lies the way the picture
    does, the picture as big as fits, centred) or None: the page is the picture's own size at its own dots per inch."""
    doc = pymupdf.open()
    for data, turn in _frames(path):
        try:
            pix = pymupdf.Pixmap(data)
            # a picture that does not say its dots per inch counts as 96
            w, h = pix.width * 72 / (pix.xres or 96), pix.height * 72 / (pix.yres or 96)
            if turn in (6, 8):
                w, h = h, w
            if paper:
                short, long = PAPERS[paper]
                pw, ph = (long, short) if w > h else (short, long)
                scale = min(pw / w, ph / h)
            else:
                scale = min(1, MAX_PAGE / max(w, h))
                pw, ph = w * scale, h * scale
            w, h = w * scale, h * scale
            page = doc.new_page(width=pw, height=ph)
            x, y = (pw - w) / 2, (ph - h) / 2
            page.insert_image(pymupdf.Rect(x, y, x + w, y + h), stream=data, rotate=TURNS.get(turn, 0))
        except Exception:
            raise PictureError(DAMAGED) from None
    return doc
