"""Fill forms made by three different programs, then read every value back with a second engine (pypdf)."""
import json
import os
import shutil
import subprocess

import pymupdf
import pytest

from pdfcore import forms

DATA = os.path.join(os.path.dirname(__file__), "data")
READ = ("import json,sys,pypdf; f=getattr(pypdf,'Pdf'+'Reader')(sys.argv[1]).get_fields(); "
        "print(json.dumps({k: str(v.get('/V', '')) for k, v in f.items()}))")


def mupdf_form(path):
    d = pymupdf.open()
    p = d.new_page()
    for name, kind, rect, extra in (
            ("name", pymupdf.PDF_WIDGET_TYPE_TEXT, (60, 80, 280, 100), {}),
            ("remarks", pymupdf.PDF_WIDGET_TYPE_TEXT, (60, 130, 360, 200), {"field_flags": 4096}),
            ("agree", pymupdf.PDF_WIDGET_TYPE_CHECKBOX, (60, 226, 76, 242), {}),
            ("city", pymupdf.PDF_WIDGET_TYPE_COMBOBOX, (60, 310, 220, 330), {"choice_values": ["Manila", "Cebu", "Davao"]})):
        w = pymupdf.Widget()
        w.field_name, w.field_type, w.rect = name, kind, pymupdf.Rect(rect)
        for k, v in extra.items():
            setattr(w, k, v)
        p.add_widget(w)
    d.save(path)


@pytest.fixture(params=["pymupdf", "reportlab", "libreoffice"])
def form(request, tmp_path):
    path = str(tmp_path / "form.pdf")
    if request.param == "pymupdf":
        mupdf_form(path)
    else:
        shutil.copy(os.path.join(DATA, f"form_{request.param}.pdf"), path)
    return path


def second_engine(path) -> dict:
    """Field values as pypdf reads them (it lives in the system Python, not in the app)."""
    py = shutil.which("py")
    if not py or subprocess.run([py, "-3", "-c", "import pypdf"], capture_output=True).returncode:
        pytest.skip("pypdf is not installed")
    out = subprocess.run([py, "-3", "-c", READ, path], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def fill(doc):
    """Give every field a value; returns name -> what a second reader should find."""
    want = {}
    for f in forms.fields(doc[0]):
        if f.kind == "text":
            value = "Peña, José (made up)\nSecond line" if f.multiline else "Juan Made-Up"
            forms.set_value(doc, 0, f.xref, value)
            want[f.name] = value
        elif f.kind == "check":
            forms.set_value(doc, 0, f.xref, True)
            want[f.name] = "/" + f.on
        elif f.kind == "radio" and f.on == "large":
            forms.set_value(doc, 0, f.xref, True)
            want[f.name] = "/large"
        elif f.kind == "choice":
            forms.set_value(doc, 0, f.xref, "Cebu")
            want[f.name] = "Cebu"
    return want


def test_every_value_is_read_back_by_a_second_engine(form, tmp_path):
    doc = pymupdf.open(form)
    want = fill(doc)
    assert {"name", "remarks", "agree", "city"} <= set(want)
    out = str(tmp_path / "filled.pdf")
    doc.save(out, garbage=3, deflate=True)
    got = second_engine(out)
    got = {k: v.replace("\r\n", "\n").replace("\r", "\n") for k, v in got.items()}
    assert {k: got.get(k) for k in want} == want


def test_filled_values_show_on_the_page(form, tmp_path):
    doc = pymupdf.open(form)
    before = {f.name + f.on: doc[0].get_pixmap(clip=f.rect).samples for f in forms.fields(doc[0])}
    fill(doc)
    out = str(tmp_path / "filled.pdf")
    doc.save(out)
    page = pymupdf.open(out)[0]
    changed = {f.name for f in forms.fields(page) if page.get_pixmap(clip=f.rect).samples != before[f.name + f.on]}
    assert {"name", "remarks", "agree", "city"} <= changed


def test_a_value_can_be_cleared_and_a_box_unticked(form, tmp_path):
    doc = pymupdf.open(form)
    fill(doc)
    for f in forms.fields(doc[0]):
        if f.kind in ("text", "check"):
            forms.set_value(doc, 0, f.xref, "" if f.kind == "text" else False)
    got = {f.name: f.value for f in forms.fields(doc[0]) if f.kind in ("text", "check")}
    assert got == {"name": "", "remarks": "", "agree": False}
    out = str(tmp_path / "cleared.pdf")
    doc.save(out)
    read = second_engine(out)
    assert (read["name"], read["remarks"], read["agree"]) == ("", "", "/Off")


def test_picking_one_radio_button_drops_the_other():
    doc = pymupdf.open(os.path.join(DATA, "form_reportlab.pdf"))
    radios = {f.on: f.xref for f in forms.fields(doc[0]) if f.kind == "radio"}
    forms.set_value(doc, 0, radios["small"], True)
    forms.set_value(doc, 0, radios["large"], True)
    assert {f.on: f.value for f in forms.fields(doc[0]) if f.kind == "radio"} == {"small": False, "large": True}
