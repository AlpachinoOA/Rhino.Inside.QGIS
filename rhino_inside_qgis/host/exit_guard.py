"""Stops QGIS from closing while Rhino or Grasshopper has unsaved work (R-05).

The filter stays installed even if the plugin is unloaded, because Rhino keeps
running in the process.
"""
import logging
import sys
from typing import Callable, List

from qgis.PyQt.QtCore import QEvent, QObject
from qgis.PyQt.QtWidgets import QMessageBox

log = logging.getLogger(__name__)
GUARD_ATTRIBUTE = "_rhino_inside_qgis_exit_guard"


class ExitGuard(QObject):
    def __init__(self):
        super().__init__()
        self.unsaved_work: Callable[[], List[str]] = lambda: []

    def eventFilter(self, watched, event):
        if event.type() != QEvent.Close:
            return False
        try:
            items = self.unsaved_work()
            if not items:
                return False
            answer = QMessageBox.warning(
                watched, "Unsaved Rhino work",
                "These have unsaved changes and will be lost:\n\n• " + "\n• ".join(items)
                + "\n\nDiscard them and close QGIS?",
                QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Cancel)
            if answer != QMessageBox.Discard:
                event.ignore()
                return True
        except Exception:
            log.exception("Unsaved-work check failed")
        return False


def install(main_window, unsaved_work: Callable[[], List[str]]) -> ExitGuard:
    guard = getattr(sys, GUARD_ATTRIBUTE, None)
    if guard is None:
        guard = ExitGuard()
        main_window.installEventFilter(guard)
        setattr(sys, GUARD_ATTRIBUTE, guard)
    guard.unsaved_work = unsaved_work  # a reloaded plugin supplies its new controller
    return guard
