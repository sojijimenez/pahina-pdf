"""After Apply redactions: the other places in the file that still hold the words, and one button to take them out."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from pdfcore.redact import find_hidden, remove_hidden
from ui import theme

PICTURE = "A box covered a picture or scan. It has no text to search, so other places in the file were not checked for what it showed."


def _times(n: int) -> str:
    return "once" if n == 1 else f"{n} times"


def _wrapped(text: str) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    return label


class HiddenWordsDialog(QDialog):
    def __init__(self, parent, tab, report, findings):
        super().__init__(parent)
        self.tab, self.terms = tab, report.terms
        self.setWindowTitle("The words are still in the file")
        self.setMinimumSize(520, 420)
        lay = QVBoxLayout(self)
        self.intro = _wrapped("The words under your boxes are also in these places. Remove the ticked ones.")
        lay.addWidget(self.intro)
        if report.picture:
            lay.addWidget(_wrapped(PICTURE))
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        lay.addWidget(self.scroll, 1)
        self.warning = _wrapped("")
        lay.addWidget(self.warning)
        self.remove_button = QPushButton("Remove the ticked ones")
        self.remove_button.setProperty("primary", True)
        self.close_button = QPushButton("Leave them")
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(self.remove_button)
        buttons.addWidget(self.close_button)
        lay.addLayout(buttons)
        self.remove_button.clicked.connect(self.remove)
        self.close_button.clicked.connect(self.reject)
        self._list(findings)

    def _list(self, findings):
        body = QWidget()
        rows = QVBoxLayout(body)
        self.checks = []  # (tick box, finding) for what can be removed
        for f in findings:
            if f.removable:
                box = QCheckBox(f"{f.where}: found {_times(f.count)}".replace("&", "&&"))
                box.setChecked(True)
                box.toggled.connect(self._warn)
                rows.addWidget(box)
                self.checks.append((box, f))
        for f in findings:
            if not f.removable:
                advice = "This stays unless you hide it with Mark text…." if f.kind == "page" else "This program cannot remove it, so the word stays there."
                label = _wrapped(f"{f.where}: found {_times(f.count)}. {advice}")
                label.setTextFormat(Qt.TextFormat.PlainText)
                rows.addWidget(label)
        rows.addStretch()
        self.scroll.setWidget(body)
        self.remove_button.setVisible(bool(self.checks))
        self._warn()

    def _warn(self):
        kept = [f.where for box, f in self.checks if not box.isChecked()]
        self.warning.setText(f"The word stays in: {'; '.join(kept)}." if kept else "")
        self.warning.setStyleSheet(f"color: {theme.RED};")
        self.remove_button.setEnabled(any(box.isChecked() for box, _ in self.checks))

    def remove(self):
        ticked = [f for box, f in self.checks if box.isChecked()]
        remove_hidden(self.tab.pdf.doc, ticked, self.terms)
        self.tab.pdf.seal()  # rewrites the file, so what was just taken out is not left behind
        self.tab.refresh()
        left = find_hidden(self.tab.pdf.doc, self.terms)
        self._list(left)
        self.intro.setText("Searched the file again. The words are still in these places." if left else
                           "Searched the file again. The words were not found anywhere else.")
        self.close_button.setText("Leave them" if self.checks else "Close")
