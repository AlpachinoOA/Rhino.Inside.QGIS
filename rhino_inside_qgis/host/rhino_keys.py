"""Delete and the Ctrl shortcuts in Rhino's viewports.

Rhino turns these keys into commands inside its own message loop. Hosted, QGIS owns the
loop, so the keys reach the viewport and nothing happens. This watches for them there and
runs the command Rhino would have run. Keys anywhere else (the command line, panels,
dialogs, Grasshopper, QGIS) are left alone, and so is everything while a command runs.
"""
from __future__ import annotations

import ctypes
import logging
from ctypes import wintypes

from qgis.PyQt.QtCore import QAbstractNativeEventFilter, QTimer

log = logging.getLogger(__name__)

WM_KEYDOWN = 0x0100
VK_SHIFT, VK_CONTROL, VK_MENU, VK_DELETE = 0x10, 0x11, 0x12, 0x2E

#: (Ctrl held, key) -> (command, only when something is selected)
SHORTCUTS = {
    (False, VK_DELETE): ("_Delete", True),
    (True, ord("A")): ("_SelAll", False),
    (True, ord("C")): ("_CopyToClipboard", True),
    (True, ord("X")): ("_Cut", True),
    (True, ord("V")): ("_Paste", False),
    (True, ord("Z")): ("_Undo", False),
    (True, ord("Y")): ("_Redo", False),
    (True, ord("S")): ("_Save", False),
}


def _held(key) -> bool:
    return bool(ctypes.windll.user32.GetKeyState(key) & 0x8000)


def _in_a_viewport(handle) -> bool:
    import Rhino

    document = Rhino.RhinoDoc.ActiveDoc
    if document is None:
        return False
    user32 = ctypes.windll.user32
    user32.IsChild.argtypes = [wintypes.HWND, wintypes.HWND]
    for view in document.Views:
        window = view.Handle.ToInt64()
        if window == handle or user32.IsChild(window, handle):
            return True
    return False


def _run(command, needs_selection) -> None:
    try:
        import Rhino

        if needs_selection:
            document = Rhino.RhinoDoc.ActiveDoc
            if not any(True for _ in document.Objects.GetSelectedObjects(True, True)):
                return
        Rhino.RhinoApp.RunScript(command, False)
    except Exception:
        log.exception("The Rhino shortcut %s failed", command)


class KeyFilter(QAbstractNativeEventFilter):
    def nativeEventFilter(self, kind, message):
        try:
            if bytes(kind) != b"windows_generic_MSG":
                return False, 0
            msg = wintypes.MSG.from_address(int(message))
            if msg.message != WM_KEYDOWN or not msg.hWnd:
                return False, 0
            control = _held(VK_CONTROL)
            found = SHORTCUTS.get((control, msg.wParam))
            if found is None or _held(VK_MENU) or _held(VK_SHIFT) or not _in_a_viewport(msg.hWnd):
                return False, 0
            import Rhino

            if Rhino.Commands.Command.InCommand():
                return False, 0
            # run after this message is finished with, not from inside Qt's loop
            QTimer.singleShot(0, lambda: _run(*found))
            return True, 0
        except Exception:
            log.exception("Reading a Rhino key failed")
            return False, 0
