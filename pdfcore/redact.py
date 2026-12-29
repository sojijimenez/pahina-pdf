"""Redaction beyond the page: take notes, fields and links under the boxes, then look everywhere else in the file
for the words that were under them."""
import io
import re
import zipfile
from typing import NamedTuple

import pymupdf

from pdfcore.edits import apply_redactions

STOP = frozenset("the and for with from that this was are not but his her its our per".split())
INFO_KEYS = {"title": "Title", "author": "Author", "subject": "Subject", "keywords": "Keywords",
             "creator": "Made with", "producer": "Saved by"}


class Report(NamedTuple):
    pages: int  # pages changed
    terms: list  # words that were under the boxes
    picture: bool  # a box covered a picture or scan, which has no text to search


class Finding(NamedTuple):
    kind: str
    where: str  # plain words for the screen
    count: int
    ref: object = None
    removable: bool = True


def _overlaps(a, b) -> bool:
    r = pymupdf.Rect(a) & pymupdf.Rect(b)
    return not r.is_empty and r.width > 0.5 and r.height > 0.5


def _field_text(w) -> str:
    v = w.field_value
    return v if isinstance(v, str) and v != "Off" else ""


def _add_terms(terms: list, text: str) -> None:
    words = [w for w in (re.sub(r"^\W+|\W+$", "", w) for w in text.split()) if w]
    phrase = " ".join(words)
    wanted = [phrase] if len(phrase) > 1 and phrase.lower() not in STOP else []
    wanted += [w for w in words if len(w) > 2 and w.lower() not in STOP]
    seen = {t.lower() for t in terms}
    for t in wanted:
        if t.lower() not in seen:
            seen.add(t.lower())
            terms.append(t)


# a PDF string: (literal, one level of brackets) or <hex>
PDF_STRING = re.compile(rb"\((?:\\.|[^\\()]|\((?:\\.|[^\\()])*\))*\)|<[0-9A-Fa-f\s]*>", re.DOTALL)
INLINE = re.compile(rb"/(?:ActualText|Alt|E)\s*(" + PDF_STRING.pattern + rb")", re.DOTALL)
ESCAPES = {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f"}


def _decode(token: bytes) -> str:
    if token[:1] == b"<":
        digits = re.sub(rb"\s", b"", token[1:-1])
        raw = bytes.fromhex((digits + b"0" * (len(digits) % 2)).decode())
    else:
        def unescape(m):
            e = m.group(1)
            if e[:1].isdigit():
                return bytes([int(e, 8) & 255])
            return b"" if e in (b"\n", b"\r", b"\r\n") else ESCAPES.get(e, e)
        raw = re.sub(rb"\\([0-7]{1,3}|\r\n|.)", unescape, token[1:-1], flags=re.DOTALL)
    if raw[:2] in (b"\xfe\xff", b"\xff\xfe"):
        return raw.decode("utf-16", "ignore")
    return raw.decode("latin-1")


def _page_streams(doc) -> dict:
    """Content streams of pages and of the forms they draw: {xref: page number}."""
    out = {}
    for page in doc:
        for x in [*page.get_contents(), *(f[0] for f in page.get_xobjects())]:
            out.setdefault(x, page.number)
    return out


def _drop_copies(doc) -> None:
    """XFA form data and page thumbnails repeat what the pages showed, so they go."""
    cat = doc.pdf_catalog()
    kind, value = doc.xref_get_key(cat, "AcroForm")
    if kind == "xref":
        doc.xref_set_key(int(value.split()[0]), "XFA", "null")
    elif kind == "dict":
        doc.xref_set_key(cat, "AcroForm/XFA", "null")
    for page in doc:
        doc.xref_set_key(page.xref, "Thumb", "null")


def apply_all(doc) -> Report:
    """Apply the redaction marks, also removing every note, mark, form field and link a box touches."""
    terms, picture = [], False
    for page in doc:
        boxes = [a.rect for a in page.annots(types=[pymupdf.PDF_ANNOT_REDACT])]
        if not boxes:
            continue
        words = page.get_text("words")
        images = [i["bbox"] for i in page.get_image_info()]
        for box in boxes:
            under = [w for w in words if abs(pymupdf.Rect(w[:4]) & box) > 0.3 * abs(pymupdf.Rect(w[:4]))]
            _add_terms(terms, " ".join(w[4] for w in under))
            picture = picture or any(_overlaps(box, i) for i in images)
        for annot in list(page.annots()):
            if annot.type[0] != pymupdf.PDF_ANNOT_REDACT and any(_overlaps(annot.rect, b) for b in boxes):
                _add_terms(terms, annot.info.get("content", ""))
                page.delete_annot(annot)
        for widget in list(page.widgets()):
            if any(_overlaps(widget.rect, b) for b in boxes):
                _add_terms(terms, _field_text(widget))
                widget.field_value = ""  # a field shared with another page must not keep the value there
                widget.update()
                page.delete_widget(widget)
        for link in page.get_links():
            if any(_overlaps(link["from"], b) for b in boxes):
                page.delete_link(link)
    pages = apply_redactions(doc)
    if pages:
        _drop_copies(doc)
    return Report(pages, terms, picture)


def _pattern(terms):
    """Any of the terms, whole words only, whatever punctuation or spacing sits between the words."""
    parts = [r"[\W_]*".join(map(re.escape, t.split())) for t in sorted(terms, key=len, reverse=True)]
    return re.compile(r"(?<![^\W_])(?:" + "|".join(parts) + r")(?![^\W_])", re.IGNORECASE)


def _strip(rx, text: str) -> str:
    return " ".join(rx.sub("", text).split())


def _file_text(data: bytes) -> str:
    """Readable text of an attached file: plain text, another PDF, or an Office file (a zip)."""
    try:
        if data[:5] == b"%PDF-":
            with pymupdf.open("pdf", data) as d:
                return " ".join([*(p.get_text() for p in d), *map(str, d.metadata.values())])
        if data[:2] == b"PK":
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                return " ".join(re.sub(r"<[^>]+>", "", z.read(n).decode("utf-8", "ignore")) for n in z.namelist())
    except Exception:  # a broken attachment is still searched as plain bytes
        pass
    return "\n".join([data.decode("utf-8", "ignore"), data.decode("utf-16", "ignore"), data.decode("latin-1")])


def find_hidden(doc, terms) -> list[Finding]:
    """Every place outside the boxes where one of the terms is still in the file."""
    if not terms:
        return []
    rx, out = _pattern(terms), []

    def add(kind, where, texts, ref=None, removable=True):
        n = max((len(rx.findall(t)) for t in texts if t), default=0) if kind == "attachment" else \
            sum(len(rx.findall(t)) for t in texts if t)
        if n:
            out.append(Finding(kind, where, n, ref, removable))

    meta = doc.metadata or {}
    for key, label in INFO_KEYS.items():
        add("title", f"File details: {label}", [meta.get(key)], key)
    add("xmp", "File details kept a second time (XMP)", [doc.get_xml_metadata()])
    for i, item in enumerate(doc.get_toc(simple=True)):
        add("bookmark", f"Bookmark to page {item[2]}", [item[1]], i)
    for page in doc:
        n = page.number + 1
        add("page", f"Page {n} text, outside the boxes", [pymupdf.TextPage(page.get_displaylist(annots=False).get_textpage()).extractText()], page.number, removable=False)
        for a in page.annots():
            if a.type[0] == pymupdf.PDF_ANNOT_REDACT:
                continue
            info = a.info
            add("note", f"Note or mark on page {n}", [info.get("content"), info.get("title"), info.get("subject")], (page.number, a.xref))
            if a.type[0] == pymupdf.PDF_ANNOT_FILE_ATTACHMENT:
                add("attachment", f"File pinned on page {n}", [a.file_info.get("filename"), _file_text(a.get_file())], (page.number, a.xref))
        for w in page.widgets():
            add("field", f"Form field on page {n}",
                [_field_text(w), w.field_name, w.field_label, " ".join(map(str, w.choice_values or []))], (page.number, w.xref))
        for i, link in enumerate(page.get_links()):
            add("link", f"Link on page {n}", [link.get("uri"), link.get("file")], (page.number, i))
    for name in doc.embfile_names():
        info = doc.embfile_info(name)
        add("attachment", f"Attached file {info.get('filename') or name}",
            [name, info.get("filename"), info.get("description"), _file_text(doc.embfile_get(name))], name)
    hidden, places = [], []
    for x in range(1, doc.xref_length()):
        for key in ("ActualText", "Alt", "E"):
            kind, value = doc.xref_get_key(x, key)
            if kind == "string" and rx.search(value):
                hidden.append(value)
                places.append(x)
    for x in _page_streams(doc):
        inline = [t for t in map(_decode, INLINE.findall(doc.xref_stream(x) or b"")) if rx.search(t)]
        if inline:
            hidden += inline
            places.append(x)
    add("reader", "Text kept for screen readers", hidden, tuple(places))
    n = _sweep(doc, rx, _listed(doc, out))
    if n:
        out.append(Finding("other", "Hidden data elsewhere in the file", n, None, removable=False))
    return out


def _listed(doc, findings) -> set:
    """The objects whose words are already in the list, so the sweep does not count them twice."""
    done, streams = set(), _page_streams(doc)
    pages = {f.ref for f in findings if f.kind == "page"}
    done.update(x for x, number in streams.items() if number in pages)
    outline = doc.get_toc(simple=False)
    for f in findings:
        if f.kind == "title":
            kind, value = doc.xref_get_key(-1, "Info")
            if kind == "xref":
                done.add(int(value.split()[0]))
        elif f.kind == "xmp":
            done.add(doc.xref_xml_metadata())
        elif f.kind == "bookmark":
            done.add(outline[f.ref][3].get("xref"))
        elif f.kind == "reader":
            done.update(f.ref)
        elif f.kind in ("note", "field"):
            xref = f.ref[1]
            parent = doc.xref_get_key(xref, "Parent")
            done.add(xref)
            done.update(_reachable(doc, doc.xref_get_key(xref, "AP")[1]))  # how it is drawn repeats its words
            if f.kind == "field" and parent[0] == "xref":
                done.add(int(parent[1].split()[0]))
        elif f.kind == "link":
            done.add(doc[f.ref[0]].get_links()[f.ref[1]].get("xref"))
    files = []
    for f in findings:
        if f.kind == "attachment":
            if isinstance(f.ref, tuple):
                annot = next((a for a in doc[f.ref[0]].annots() if a.xref == f.ref[1]), None)
                if annot is not None:
                    done.add(annot.xref)
                    files.append(annot.get_file())
            else:
                files.append(doc.embfile_get(f.ref))
    if files:  # the attached file's own contents are already counted under its name
        done.update(x for x in _reachable(doc) if doc.xref_is_stream(x) and doc.xref_stream(x) in files)
    return done


def _reachable(doc, start=None) -> set:
    """The objects `start` leads to; from the trailer, that is everything a saved copy keeps."""
    seen, todo = set(), [doc.pdf_trailer() if start is None else start]
    while todo:
        for x in map(int, re.findall(r"\b(\d+) \d+ R\b", todo.pop())):
            if x not in seen and 0 < x < doc.xref_length():
                seen.add(x)
                try:
                    todo.append(doc.xref_object(x, compressed=True))
                except Exception:  # a broken object leads nowhere
                    continue
    return seen


def _sweep(doc, rx, skip) -> int:
    """Look in every object and stream, so the result never says clean while a word is still in the file."""
    total = 0
    for x in sorted(_reachable(doc) - skip):
        try:
            source = doc.xref_object(x, compressed=True).encode("latin-1", "replace")
            texts = [_decode(t) for t in PDF_STRING.findall(source)]
            is_picture_or_font = doc.xref_get_key(x, "Subtype")[1] in ("/Image", "/Type1C", "/CIDFontType0C", "/OpenType") \
                or doc.xref_get_key(x, "Length1")[0] != "null"
            stream = None if is_picture_or_font or not doc.xref_is_stream(x) else doc.xref_stream(x)
        except Exception:  # a broken object cannot be read here or by anyone else
            continue
        found = len(rx.findall("\n".join(texts)))
        if stream:
            strings = "\n".join(map(_decode, PDF_STRING.findall(stream)))
            plain = stream.decode("utf-16", "ignore") if stream[:2] in (b"\xfe\xff", b"\xff\xfe") else stream.decode("latin-1")
            found += max(len(rx.findall(plain)), len(rx.findall(strings)))
        total += found
    return total


def remove_hidden(doc, findings, terms) -> None:
    """Take the terms out of the given places. Links, attachments and typed text marks are removed whole."""
    if not findings:
        return
    rx = _pattern(terms)
    links, meta = [], dict(doc.metadata or {})
    for f in findings:
        if f.kind == "title":
            meta[f.ref] = _strip(rx, meta.get(f.ref) or "")
            doc.set_metadata(meta)
        elif f.kind == "xmp":
            doc.del_xml_metadata()
        elif f.kind == "bookmark":
            title = doc.get_toc(simple=True)[f.ref][1]
            doc.set_toc_item(f.ref, title=_strip(rx, title) or "(removed)")
        elif f.kind == "note" or (f.kind == "attachment" and isinstance(f.ref, tuple)):
            page = doc[f.ref[0]]
            annot = next((a for a in page.annots() if a.xref == f.ref[1]), None)
            if annot is None:
                continue
            if f.kind == "attachment" or annot.type[0] == pymupdf.PDF_ANNOT_FREE_TEXT:
                page.delete_annot(annot)
                continue
            info = annot.info
            left = {key: _strip(rx, info.get(name, "")) for name, key in (("content", "Contents"), ("title", "T"), ("subject", "Subj"))}
            if annot.type[0] == pymupdf.PDF_ANNOT_TEXT and not left["Contents"]:
                page.delete_annot(annot)  # a sticky note with nothing left to say
                continue
            for key, text in left.items():  # set_info leaves the old value when the new one is empty
                doc.xref_set_key(annot.xref, key, pymupdf.get_pdf_str(text) if text else "null")
            doc.xref_set_key(annot.xref, "RC", "null")
        elif f.kind == "attachment":
            doc.embfile_del(f.ref)
        elif f.kind == "field":
            page = doc[f.ref[0]]
            widget = next((w for w in page.widgets() if w.xref == f.ref[1]), None)
            if widget is None:
                continue
            xref = widget.xref
            # widget.update() keeps the old value when the new one is empty, so the file is changed directly
            parent = doc.xref_get_key(xref, "Parent")
            for x in [xref, *([int(parent[1].split()[0])] if parent[0] == "xref" else [])]:
                doc.xref_set_key(x, "V", "()")
                doc.xref_set_key(x, "DV", "null")
            page.load_widget(xref).update()
            widget = page.load_widget(xref)
            if rx.search(" ".join([widget.field_name or "", widget.field_label or "", " ".join(map(str, widget.choice_values or []))])):
                page.delete_widget(widget)
        elif f.kind == "link":
            links.append(f.ref)
        elif f.kind == "reader":
            streams = _page_streams(doc)
            for x in f.ref:
                if x in streams:  # written inside the page itself: take out just that entry
                    doc.update_stream(x, INLINE.sub(lambda m: b"" if rx.search(_decode(m.group(1))) else m.group(0), doc.xref_stream(x)))
            doc.xref_set_key(doc.pdf_catalog(), "StructTreeRoot", "null")
            doc.xref_set_key(doc.pdf_catalog(), "MarkInfo", "null")
    for number, index in sorted(links, reverse=True):
        page = doc[number]
        page.delete_link(page.get_links()[index])
