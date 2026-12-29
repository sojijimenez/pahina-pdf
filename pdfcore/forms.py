"""Fillable form fields: what is on a page, and putting a value in one."""
import re
from dataclasses import dataclass

import pymupdf

KINDS = {pymupdf.PDF_WIDGET_TYPE_TEXT: "text", pymupdf.PDF_WIDGET_TYPE_CHECKBOX: "check",
         pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON: "radio", pymupdf.PDF_WIDGET_TYPE_COMBOBOX: "choice",
         pymupdf.PDF_WIDGET_TYPE_LISTBOX: "choice"}
READ_ONLY = 1
MULTILINE = 4096


@dataclass
class Field:
    xref: int
    rect: pymupdf.Rect  # as displayed
    kind: str  # text, check, radio or choice
    name: str
    value: object  # str, or True/False for a box or button
    options: list  # (value, label) for a choice
    on: str  # the name a box or button takes when on
    multiline: bool
    maxlen: int
    size: float  # font size; 0 means fit


def _on_name(doc, xref) -> str:
    """The "on" state of a box or button, as written in the file."""
    names = re.findall(r"/([^\s/<>\[\]()]+)", doc.xref_get_key(xref, "AP/N")[1])
    return next((n for n in names if n != "Off"), "Yes")


def fields(page) -> list[Field]:
    """The fields that can be filled, in the file's own order (the order Tab follows)."""
    doc, found = page.parent, []
    if not doc.is_form_pdf:
        return found
    for w in page.widgets():
        kind = KINDS.get(w.field_type)
        if kind is None or w.field_flags & READ_ONLY:
            continue
        on, value, options = "", w.field_value or "", []
        if kind in ("check", "radio"):
            on = _on_name(doc, w.xref)
            value = doc.xref_get_key(w.xref, "AS")[1] not in ("/Off", "null")
        elif kind == "choice":
            options = [(o[0], o[1]) if isinstance(o, (list, tuple)) else (o, o) for o in w.choice_values or []]
        found.append(Field(w.xref, w.rect * page.rotation_matrix, kind, w.field_name or "", value, options, on,
                           kind == "text" and bool(w.field_flags & MULTILINE), w.text_maxlen or 0, w.text_fontsize or 0))
    return found


def _ref(doc, xref, key) -> int:
    kind, value = doc.xref_get_key(xref, key)
    return int(value.split()[0]) if kind == "xref" else 0


def set_value(doc, page_no: int, xref: int, value):
    page = doc[page_no]
    widget = page.load_widget(xref)
    kind = KINDS[widget.field_type]
    owner = _ref(doc, xref, "Parent")
    holder = owner if owner and doc.xref_get_key(xref, "T")[0] == "null" else xref  # where the value is kept
    if kind in ("check", "radio"):
        on = _on_name(doc, xref)
        kids = [int(n) for n in re.findall(r"(\d+) 0 R", doc.xref_get_key(holder, "Kids")[1])] or [xref]
        for kid in kids:
            mine = value and (kid == xref or (kind == "check" and _on_name(doc, kid) == on))
            doc.xref_set_key(kid, "AS", "/" + _on_name(doc, kid) if mine else "/Off")
        doc.xref_set_key(holder, "V", "/" + on if value else "/Off")
        return
    if value:
        widget.field_value = value
        widget.update()
    else:  # update() keeps the old value when the new one is empty, so the file is changed directly
        doc.xref_set_key(holder, "V", "()")
        page.load_widget(xref).update()
