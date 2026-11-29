"""Progress for anything that takes a while, with cancel while changes are written (R-61).

Repainting runs the event loop. QGIS is blocked by the modal dialog and the Rhino
window is disabled, so nobody can edit while a sync is half done. Nothing is shown
for work that finishes quickly.
"""
import ctypes
import logging
import time
from ctypes import wintypes

from qgis.PyQt.QtCore import QCoreApplication, Qt
from qgis.PyQt.QtWidgets import QProgressDialog, QPushButton

log = logging.getLogger(__name__)

SHOW_AFTER = 0.7  # seconds
REPAINT_EVERY = 0.25


def tr(text):
    return QCoreApplication.translate("RhinoInsideQgis", text)


class Progress:
    def __init__(self, parent, rhino_window):
        """``rhino_window()`` returns Rhino's window handle, or 0."""
        self._parent = parent
        self._rhino_window = rhino_window
        self._dialog = None
        self._cancel = None
        self._disabled = 0
        self._began = None
        self._painted = 0.0
        self._asked_to_stop = self._cancellable = False

    def __call__(self, done, total) -> bool:
        """While changes are written: False stops after the current batch."""
        self._show(tr("Writing changes"), done, total, cancellable=True, urgent=True)
        return not self._asked_to_stop

    def _stop(self):
        # Esc also "cancels" the dialog: only its button, offered while writing, stops a sync
        if self._cancellable:
            self._asked_to_stop = True

    def step(self, label, done=0, total=0):
        """Work that cannot be stopped half way. A total of 0 means unknown."""
        self._show(tr(label), done, total, cancellable=False)

    def _show(self, label, done, total, cancellable, urgent=False):
        now = time.monotonic()
        if self._began is None:
            self._began = now
        if self._dialog is None:
            if not urgent and now - self._began < SHOW_AFTER:
                return
            dialog = QProgressDialog(label, None, 0, 0, self._parent)
            dialog.setWindowTitle("Rhino.Inside.QGIS")
            self._cancel = QPushButton(tr("Cancel"))
            dialog.setCancelButton(self._cancel)
            self._cancel.clicked.connect(self._stop)
            dialog.setWindowModality(Qt.ApplicationModal)
            # work started from Rhino must not leave the bar hidden behind Rhino's window
            dialog.setWindowFlag(Qt.WindowStaysOnTopHint, True)
            dialog.setMinimumDuration(0)
            dialog.setMinimumWidth(360)
            dialog.setAutoClose(False)
            dialog.setAutoReset(False)
            dialog.show()
            self._dialog = dialog
            self._painted = 0.0
            self._enable_rhino(False)
        elif now - self._painted < REPAINT_EVERY and done not in (0, total):
            return
        self._painted = now
        if not self._dialog.isVisible() and not self._asked_to_stop:
            self._dialog.reset()
            self._dialog.show()  # closed with Esc or the window button while work goes on
        self._cancellable = cancellable
        self._cancel.setVisible(cancellable)
        self._dialog.setMaximum(total)
        self._dialog.setValue(min(done, total))
        self._dialog.setLabelText(f"{label}: {done:,} of {total:,}" if total else f"{label}\u2026")
        QCoreApplication.processEvents()

    def _enable_rhino(self, enabled):
        try:
            handle = self._rhino_window()
            if handle:
                user32 = ctypes.windll.user32
                user32.EnableWindow.argtypes = [wintypes.HWND, wintypes.BOOL]
                user32.EnableWindow(handle, enabled)
                self._disabled = 0 if enabled else handle
        except Exception:
            log.exception("Could not change the Rhino window state")

    def finish(self):
        self._began = None
        self._asked_to_stop = False
        if self._disabled:
            self._enable_rhino(True)
        if self._dialog is not None:
            self._dialog.close()
            self._dialog.deleteLater()
            self._dialog = None
