"""Signatures: a picture of a signature with the white paper taken away, and the short list the app keeps.
It is a picture, not a certificate: it does not prove who signed."""
import json
import os
import uuid
from dataclasses import dataclass

import cv2
import numpy as np

MAX_SAVED = 5
MAX_SIDE = 1600  # pixels: sharp on paper at any signature size, and a phone photo does not bloat the file
FAINT, SOLID = 0.12, 0.35  # how much darker than the paper a pixel is: below the first it is paper, above the second it is ink
SPECK = 6  # pixels: smaller blobs are dirt on the paper (the dot of an i is far bigger)
NOT_FOUND = ("No signature was found in this picture. Sign in dark ink on plain white paper, "
             "take the picture close up in good light, and try again.")


class SignatureError(Exception):
    """Message is plain English and says what to do."""


def _read(path: str) -> np.ndarray:
    """The picture as BGR (turned the way the camera says), with any see-through parts shown as white paper."""
    try:
        data = np.fromfile(path, np.uint8)  # (cv2.imread cannot open names with letters outside the Windows code page)
        raw = cv2.imdecode(data, cv2.IMREAD_UNCHANGED)
        if raw is not None and raw.ndim == 3 and raw.shape[2] == 4:
            alpha = raw[:, :, 3:] / np.iinfo(raw.dtype).max
            colour = raw[:, :, :3] / np.iinfo(raw.dtype).max
            return np.round((colour * alpha + (1 - alpha)) * 255).astype(np.uint8)
        img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    except (OSError, cv2.error):
        img = None
    if img is None:
        raise SignatureError("This file could not be read as a picture. Choose a PNG, JPG or BMP picture.")
    return img


def clean(path: str) -> bytes:
    """The signature in the picture as a PNG with a clear background, cropped to the ink. Colours are kept."""
    img = _read(path)
    scale = MAX_SIDE / max(img.shape[:2])
    if scale < 1:
        img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    # the paper without the ink, even when a shadow lies across it: on a small copy, spread the light over the strokes
    small = cv2.resize(gray, None, fx=min(1, 400 / max(gray.shape)), fy=min(1, 400 / max(gray.shape)), interpolation=cv2.INTER_AREA)
    background = cv2.medianBlur(cv2.dilate(small, np.ones((15, 15), np.uint8)), 21)
    background = cv2.resize(background, (gray.shape[1], gray.shape[0]), interpolation=cv2.INTER_LINEAR).astype(np.float32)
    # shortcut: a stroke thicker than about 1/27 of the picture reads as paper in its middle, and ruled lines on the
    # paper stay in; upgrade: let the user crop or rub out before saving
    darkness = (background - gray) / np.maximum(background, 1)
    alpha = np.clip((darkness - FAINT) / (SOLID - FAINT), 0, 1)
    ink = (alpha > 0).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    keep = stats[:, cv2.CC_STAT_AREA] >= SPECK
    keep[0] = False
    alpha[~keep[labels]] = 0
    solid = alpha > 0.5
    if background.mean() < 90 or solid.sum() < 30 or solid.mean() > 0.5:  # a dark or blank picture
        raise SignatureError(NOT_FOUND)
    ys, xs = np.nonzero(solid)
    pad = 4
    y0, y1 = max(ys.min() - pad, 0), min(ys.max() + pad + 1, alpha.shape[0])
    x0, x1 = max(xs.min() - pad, 0), min(xs.max() + pad + 1, alpha.shape[1])
    out = np.dstack([img, np.round(alpha * 255).astype(np.uint8)])[y0:y1, x0:x1]
    out[out[:, :, 3] == 0] = 0
    return cv2.imencode(".png", out)[1].tobytes()


@dataclass(frozen=True)
class Signature:
    name: str
    path: str


class SignatureStore:
    """Up to MAX_SAVED signatures in a folder on this computer: the app's own copies, and index.json with their names."""

    def __init__(self, folder):
        self.folder = os.path.normpath(str(folder))

    def _index(self) -> str:
        return os.path.join(self.folder, "index.json")

    def list(self) -> list[Signature]:
        try:
            with open(self._index(), encoding="utf-8") as f:
                items = [Signature(str(i["name"]), os.path.join(self.folder, os.path.basename(i["file"]))) for i in json.load(f)]
        except (OSError, ValueError, KeyError, TypeError):
            return []
        return [s for s in items if os.path.isfile(s.path)]

    def _write(self, items):
        tmp = self._index() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump([{"name": s.name, "file": os.path.basename(s.path)} for s in items], f, ensure_ascii=False)
        os.replace(tmp, self._index())

    @property
    def full(self) -> bool:
        return len(self.list()) >= MAX_SAVED

    def add(self, name: str, png: bytes) -> Signature:
        items = self.list()
        if len(items) >= MAX_SAVED:
            raise SignatureError(f"You already have {MAX_SAVED} signatures. Delete one first (Signature, then Manage signatures).")
        name = name.strip() or next(f"Signature {n}" for n in range(1, MAX_SAVED + 1) if all(s.name != f"Signature {n}" for s in items))
        try:
            os.makedirs(self.folder, exist_ok=True)
            sig = Signature(name, os.path.join(self.folder, f"{uuid.uuid4().hex}.png"))
            with open(sig.path, "wb") as f:
                f.write(png)
            self._write([*items, sig])
        except OSError:
            raise SignatureError("The signature could not be saved on this computer. Check that the disk is not full.") from None
        return sig

    def delete(self, sig: Signature):
        try:
            self._write([s for s in self.list() if s.path != sig.path])
            os.remove(sig.path)
        except FileNotFoundError:
            pass
        except OSError:
            raise SignatureError("The signature could not be deleted. Close other programs that may be using it and try again.") from None
