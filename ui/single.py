"""One window: a second launch hands its files to the running window and exits.
The first process to create the named mutex is the window; Explorer starts one process per file almost at once,
so the claim must be atomic, not "look for a window, then make one". (Two QLocalServers can listen on one
Windows pipe name, so the pipe cannot be the claim; it only carries the file names.)"""
import ctypes
import getpass
import os
import time

from PySide6.QtCore import QObject
from PySide6.QtNetwork import QLocalServer, QLocalSocket


def server_name() -> str:
    # the environment override keeps tests (and a second copy of the program) off the real name
    return os.environ.get("PAHINAPDF_PIPE") or f"PahinaPDF-{getpass.getuser()}"


_k32 = ctypes.WinDLL("kernel32", use_last_error=True)  # use_last_error: the error is read from this thread's own copy, not left over from other calls
_k32.CreateMutexW.restype, _k32.CreateMutexW.argtypes = ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
_k32.CloseHandle.argtypes = [ctypes.c_void_p]
ERROR_ALREADY_EXISTS = 183


def _claim(name: str):
    """A handle if this process is the first to ask for `name`, else None."""
    ctypes.set_last_error(0)
    handle = _k32.CreateMutexW(None, False, "Local\\" + name)
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:  # another process is the window
        _release(handle)
        return None
    return handle


def _release(handle):
    if handle:
        _k32.CloseHandle(handle)


PIPE_DIR = "\\\\.\\pipe\\"  # \\.\pipe\  where Windows keeps a QLocalServer's pipe


def send_files(paths, name: str | None = None, wait: float = 3.0) -> bool:
    """Give the paths (may be none: just bring the window forward) to the running window. True once they are written
    to its pipe; False only if no window answers within `wait` seconds."""
    name = name or server_name()
    data = "\n".join(os.path.abspath(p) for p in paths).encode("utf-8")
    deadline = time.monotonic() + wait
    try:
        ctypes.windll.user32.AllowSetForegroundWindow(-1)  # ASFW_ANY: this process was just started by the user, the window may take focus
    except (AttributeError, OSError):
        pass
    while True:
        try:
            # a plain synchronous write needs no event loop; QLocalSocket.waitForBytesWritten sometimes stalls 3 s and says
            # False on Windows pipes even though the bytes arrive
            with open(PIPE_DIR + name, "wb", buffering=0) as pipe:
                view = memoryview(data)
                while view:
                    view = view[pipe.write(view):]
            return True
        except OSError:  # no pipe yet (the first process is still starting), or every pipe instance is busy
            if time.monotonic() > deadline:
                return False
            time.sleep(0.1)



class FileServer(QObject):
    """Listens for send_files. `window` gets open_file(path) for each path, then comes to the front."""

    def __init__(self, name: str | None = None, parent=None):
        super().__init__(parent)
        self.name = name or server_name()
        self.window = None
        self._mutex = None
        self._server = QLocalServer(self)
        self._server.newConnection.connect(self._connected)

    def start(self) -> bool:
        """True if this process is now the window. False if another one already is (or the pipe cannot be made)."""
        self._mutex = _claim(self.name)
        if self._mutex is None:
            return False
        QLocalServer.removeServer(self.name)  # a name left by a crash (no effect on Windows pipes; kept for other systems)
        if self._server.listen(self.name):
            return True
        self.close()  # could not listen: give the claim back so the next start can try
        return False

    def attach(self, window):
        self.window = window
        self._connected()  # files that arrived while the window was being made

    def _connected(self):
        while self.window is not None and self._server.hasPendingConnections():
            sock = self._server.nextPendingConnection()
            sock.setParent(self)
            buf = bytearray()
            sock.readyRead.connect(lambda s=sock, b=buf: b.extend(s.readAll().data()))
            sock.disconnected.connect(lambda s=sock, b=buf: self._finished(s, b))
            if sock.state() != QLocalSocket.LocalSocketState.ConnectedState:  # it already hung up
                self._finished(sock, buf)

    def _finished(self, sock, buf):
        if sock.property("done"):
            return
        sock.setProperty("done", True)
        buf.extend(sock.readAll().data())
        sock.deleteLater()
        for path in buf.decode("utf-8", "replace").splitlines():
            if path.strip():
                self.window.open_file(path.strip())
        bring_to_front(self.window)

    def close(self):
        self._server.close()
        _release(self._mutex)
        self._mutex = None


def bring_to_front(window):
    if window.isMinimized():
        window.showNormal()
    window.show()
    window.raise_()
    window.activateWindow()
