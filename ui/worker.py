"""run_in_thread: slow work off the screen thread, with a progress box and (when the work can stop) a Cancel button."""
import inspect

from PySide6.QtCore import QEventLoop, QThread, Qt, Signal
from PySide6.QtWidgets import QMessageBox, QProgressDialog

from pdfcore.document import PdfError

APP = "Pahina PDF"


class _Worker(QThread):
    progressed = Signal(int, int)

    def __init__(self, fn, args, kwargs):
        super().__init__()
        self.fn, self.args, self.kwargs = fn, args, kwargs
        self.result, self.error = None, None

    def run(self):
        try:
            self.result = self.fn(*self.args, **self.kwargs)
        except Exception as e:  # shown to the user in the GUI thread
            self.error = e


def _message(e: Exception) -> str:
    # Our own errors already say what to do. Anything else is shown with its text, not a stack trace.
    return str(e) if isinstance(e, (PdfError, ValueError, OSError)) else f"Something went wrong: {e}"


def run_in_thread(parent, title, fn, *args, **kwargs):
    """Run fn(*args) in a thread and wait for it while the window stays alive. If fn takes `progress` (called with
    (done, total)) or `cancel` (returns True once the user pressed Cancel), they are supplied. Returns fn's result;
    an error becomes a plain message box and the result is None."""
    params = inspect.signature(fn).parameters
    worker = _Worker(fn, args, kwargs)
    if "progress" in params:
        kwargs["progress"] = lambda done, total: worker.progressed.emit(done, total)
    if "cancel" in params:
        kwargs["cancel"] = worker.isInterruptionRequested
    box = QProgressDialog(title, "Cancel" if "cancel" in params else None, 0, 0, parent)
    box.setWindowTitle(APP)
    box.setWindowModality(Qt.WindowModality.WindowModal)
    box.setMinimumDuration(0)
    box.setAutoClose(False)
    box.setAutoReset(False)
    if "cancel" in params:
        box.canceled.connect(worker.requestInterruption)
    worker.progressed.connect(lambda done, total: (box.setMaximum(total), box.setValue(done)))
    loop = QEventLoop()
    worker.finished.connect(loop.quit)
    worker.start()
    box.show()
    if not worker.isFinished():
        loop.exec()
    worker.wait()
    box.close()
    box.deleteLater()
    if worker.error is not None:
        QMessageBox.warning(parent, APP, _message(worker.error))
        return None
    return worker.result
