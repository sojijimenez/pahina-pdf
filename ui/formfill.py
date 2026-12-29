"""Filling a form on the page. A click on a field fills it; Tab and Shift+Tab move between fields, Space ticks."""
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QMenu

from pdfcore import forms


class FormFill:
    def __init__(self, tab):
        self.tab, self.current = tab, None  # (page, xref)
        self._fields: dict[int, list] = {}
        self.menu = None

    def reload(self, pages=None):
        """After a change to the document: read the fields again and tint them."""
        doc = self.tab.pdf.doc
        if pages is None:
            self._fields, pages = {}, range(doc.page_count) if doc.is_form_pdf else ()
        for n in pages:
            self._fields[n] = forms.fields(doc[n])
        self.tab.view.set_fields({n: [f.rect for f in found] for n, found in self._fields.items() if found})

    def at(self, page, pt):
        return next((f for f in self._fields.get(page, ()) if f.rect.contains(pt)), None)

    def _field(self, page, xref):
        return next((f for f in self._fields.get(page, ()) if f.xref == xref), None)

    def activate(self, page, xref):
        """Click or Tab arrived on a field: type in it, show its list, or tick it."""
        field = self._field(page, xref)
        if field is None:
            return
        self.current = (page, xref)
        view = self.tab.view
        if field.kind == "text":
            view.edit_field(page, field, lambda text: self._set(page, xref, text), self.step)
        elif field.kind == "choice":
            self._choose(page, field)
        else:
            view.setFocus()

    def click(self, page, xref):
        field = self._field(page, xref)
        self.activate(page, xref)
        if field and field.kind in ("check", "radio"):
            self.toggle()

    def toggle(self):
        field = self._field(*self.current) if self.current else None
        if field is None or field.kind not in ("check", "radio"):
            return False
        self._set(self.current[0], field.xref, field.kind == "radio" or not field.value)
        return True

    def _set(self, page, xref, value):
        field = self._field(page, xref)
        if field is None:
            return
        if field.kind == "text":
            value = value[:field.maxlen] if field.maxlen else value
        if value == field.value:
            return  # nothing changed: no undo step
        self.tab.pdf.checkpoint()
        forms.set_value(self.tab.pdf.doc, page, xref, value)
        self.tab.refresh([page])

    def _choose(self, page, field):
        view = self.tab.view
        self.menu = QMenu(view)
        for value, label in field.options:
            action = self.menu.addAction(label.replace("&", "&&"))
            action.setCheckable(True)
            action.setChecked(value == field.value)
            action.triggered.connect(lambda _=False, v=value: self._set(page, field.xref, v))
        where = view.mapFromScene(view.page_to_scene(page, field.rect).bottomLeft())
        self.menu.popup(view.viewport().mapToGlobal(QPoint(where)))

    def step(self, by: int):
        """To the next field (1) or the one before (-1), over the pages, and round again."""
        order = [(n, f.xref) for n in sorted(self._fields) for f in self._fields[n]]
        if not order:
            return False
        here = order.index(self.current) if self.current in order else (-1 if by > 0 else 0)
        page, xref = order[(here + by) % len(order)]
        if page != self.tab.view.current_page():
            self.tab.view.goto(page)
        self.tab.view.show_rect(page, self._field(page, xref).rect)
        self.activate(page, xref)
        return True

    def key(self, event) -> bool:
        if self.current is None:
            return False
        if event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            return self.step(-1 if event.key() == Qt.Key.Key_Backtab else 1)
        if event.key() == Qt.Key.Key_Space:
            return self.toggle()
        return False
