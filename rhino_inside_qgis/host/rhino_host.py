"""Hosts Rhino inside the QGIS process (proven by spikes/m1_load.py and m2_ui.py).

One RhinoCore exists per process. It, its idle pump and the exit guards are kept
in ``sys`` so that they survive a plugin reload, which re-imports this module.
"""
import gc
import ctypes
import logging
import os
import sys
import threading
from contextlib import contextmanager
from ctypes import wintypes
from typing import Callable, List

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import QTimer

from ..app.controller import HostError
from . import grasshopper, preflight, rhino_keys, runtime_files

log = logging.getLogger(__name__)

RUNTIME_ATTRIBUTE = "_rhino_inside_qgis_runtime"
PUMP_MS = 50
SW_SHOW, SW_RESTORE = 5, 9


def _runtime():
    return getattr(sys, RUNTIME_ATTRIBUTE, None)


LONGEST_BUNDLED = 90  # the longest path below a copy's folder: <id>/pythonnet/runtime/Python.Runtime.deps.json and more
WINDOWS_PATH_LIMIT = 260


def runtime_root(*parts) -> str:
    """Where binaries are loaded from: in the QGIS profile, outside the plugin folder.
    Windows stops at 260 characters for a loaded file, so a very long profile path gets a short place instead."""
    root = os.path.join(QgsApplication.qgisSettingsDirPath(), "rhino_inside_qgis", "runtime")
    if len(os.path.join(root, *parts)) + LONGEST_BUNDLED >= WINDOWS_PATH_LIMIT:
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("TEMP") or "C:\\"
        root = os.path.join(base, "RhinoInsideQGIS", "runtime")
    return os.path.join(root, *parts)


def _load_dotnet(vendor: str, rhino_system: str) -> None:
    if vendor not in sys.path:
        sys.path.insert(0, vendor)
    try:
        import clr_loader
        import pythonnet
    except ImportError as error:
        raise HostError("E_DEPENDENCY", str(error), "Reinstall the plugin from its ZIP.")
    if pythonnet.get_runtime_info() is not None:
        raise HostError("E_CLR_LOADED", "Another component already loaded a .NET runtime.",
                        "Restart QGIS and disable the other .NET plugin.", restart_required=True)
    specs = [r for r in clr_loader.find_runtimes()
             if r.name == "Microsoft.WindowsDesktop.App" and r.version.startswith("8.")]
    if not specs:
        raise HostError("E_DOTNET", "The .NET 8 Desktop Runtime was not found.",
                        "Install the .NET 8 Desktop Runtime (x64) from Microsoft.")
    spec = max(specs, key=lambda r: tuple(int(p) for p in r.version.split("-")[0].split(".")))
    try:
        # from here on a failure leaves the process with a half-loaded runtime
        pythonnet.load(clr_loader.get_coreclr(runtime_spec=spec))
        import clr

        clr.AddReference(f"{vendor}\\rhinoinside\\{preflight.RESOLVER_NAME}")
        import RhinoInside

        RhinoInside.Resolver.Initialize(rhino_system)
        clr.AddReference("RhinoCommon")
    except Exception as error:
        raise HostError("E_DOTNET_LOAD", str(error), "Restart QGIS and see the log file.", restart_required=True)


class RhinoHost:
    def __init__(self, plugin_dir: str, parent_hwnd: Callable[[], int], rhino_path_setting: Callable[[], str]):
        self._plugin_dir = plugin_dir
        self._parent_hwnd = parent_hwnd
        self._rhino_path_setting = rhino_path_setting

    # -- queries -------------------------------------------------------------
    def preflight(self) -> List[preflight.Check]:
        checks = preflight.run_preflight(preflight.find_rhino_system(self._rhino_path_setting()),
                                         preflight.find_vendor(self._plugin_dir))
        if self.is_running():  # the loaded bridge is our own
            checks = [c._replace(ok=True, detail="loaded by this plugin") if c.code == "E_CLR_LOADED" else c
                      for c in checks]
        return checks

    def is_running(self) -> bool:
        runtime = _runtime()
        return bool(runtime and runtime.get("core") is not None)

    def version(self) -> str:
        from Rhino import RhinoApp

        return str(RhinoApp.Version)

    def unsaved_work(self) -> List[str]:
        import Rhino

        found = []
        document = Rhino.RhinoDoc.ActiveDoc
        if document is not None and document.Modified:
            found.append(f"Rhino document: {document.Name or 'untitled'}")
        if "Grasshopper" in sys.modules:
            import Grasshopper

            server = Grasshopper.Instances.DocumentServer
            found += [f"Grasshopper definition: {d.DisplayName}" for d in server if d.IsModified]
        return found

    # -- actions -------------------------------------------------------------
    def start(self) -> None:
        if self.is_running():
            return
        if _runtime() is not None:
            raise HostError("E_RESTART", "Rhino cannot be started twice in one QGIS session.",
                            "Restart QGIS.", restart_required=True)
        preflight.require(self.preflight())
        rhino_system = preflight.find_rhino_system(self._rhino_path_setting())
        try:
            vendor = runtime_files.stage(preflight.find_vendor(self._plugin_dir), runtime_root("vendor"))
        except OSError as error:
            raise HostError("E_RUNTIME_COPY", f"Could not prepare the bundled files: {error}",
                            "Check free space and permissions of the QGIS profile folder.")
        _load_dotnet(vendor, rhino_system)
        try:
            from Rhino.Runtime.InProcess import RhinoCore, WindowStyle
            from System import Array, IntPtr, String

            core = RhinoCore(Array[String](["/nosplash"]), WindowStyle.Normal, IntPtr(self._parent_hwnd()))
        except Exception as error:
            setattr(sys, RUNTIME_ATTRIBUTE, {"core": None})
            raise HostError("E_RHINO_START", str(error),
                            "Check that Rhino 8 starts by itself and has a valid license, then restart QGIS.",
                            restart_required=True)
        runtime = {"core": core, "pump": QTimer()}
        setattr(sys, RUNTIME_ATTRIBUTE, runtime)
        _start_pump(runtime)
        # kept with the runtime and never removed, like the pump: Rhino outlives a plugin reload
        runtime["keys"] = rhino_keys.KeyFilter()
        QgsApplication.instance().installNativeEventFilter(runtime["keys"])
        # connected once and never disconnected: must work even after plugin unload
        QgsApplication.instance().aboutToQuit.connect(dispose)

    def _window(self) -> int:
        from Rhino import RhinoApp

        return RhinoApp.MainWindowHandle().ToInt64()

    def show_window(self) -> None:
        user32 = ctypes.windll.user32
        user32.IsIconic.argtypes = user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        handle = self._window()
        user32.ShowWindow(handle, SW_RESTORE if user32.IsIconic(handle) else SW_SHOW)
        user32.SetForegroundWindow(handle)

    def open_grasshopper(self) -> None:
        import Rhino

        if not Rhino.RhinoApp.RunScript("_Grasshopper", False):
            raise RuntimeError("Rhino did not run the Grasshopper command")
        library = grasshopper.library_file(self._plugin_dir)
        if library is not None and not grasshopper.components_loaded():
            library = runtime_files.stage(library, runtime_root("grasshopper"))
        grasshopper.load_components(library)


def _start_pump(runtime) -> None:
    """Without this, RhinoApp.Idle never fires under Qt's event loop (V-05).
    RhinoCore.Run() must never be called."""
    failures = [0]

    def tick():
        core = runtime.get("core")
        if core is None:
            return
        try:
            core.DoIdle()
            failures[0] = 0
        except Exception:
            failures[0] += 1
            log.exception("Rhino idle processing failed")
            if failures[0] >= 5:
                runtime["pump"].stop()

    runtime["pump"].timeout.connect(tick)
    runtime["pump"].start(PUMP_MS)


def _forget_unsaved_changes() -> None:
    """QGIS is quitting: the exit guard has already asked about unsaved Rhino work. Left
    marked as unsaved, Rhino waits in its shutdown for a question nobody can answer,
    and QGIS never exits."""
    try:
        import Rhino

        for document in Rhino.RhinoDoc.OpenDocuments():
            document.Modified = False
        if "Grasshopper" in sys.modules:
            import Grasshopper

            for definition in Grasshopper.Instances.DocumentServer:
                definition.IsModified = False
    except Exception:
        log.exception("Could not mark the Rhino documents before shutting down")


def _release_objects():
    """Frees the Rhino objects Python and .NET still hold, so that Rhino does not have
    to deal with them while it shuts down."""
    try:
        import System

        gc.collect()
        System.GC.Collect()
        System.GC.WaitForPendingFinalizers()
    except Exception:
        log.exception("Could not release Rhino objects before closing")


# Rhino's own reminders that must not hold up closing. Rhino shows them again next time.
REMINDERS = ("Update Available",)


def _close_reminders() -> int:
    """Closes Rhino's reminder windows in this process: nobody sees them behind QGIS, and
    Rhino's shutdown waits for an answer. Nothing is installed or changed."""
    user32 = ctypes.windll.user32
    found = []
    kind = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def look(window, _):
        process = wintypes.DWORD()
        user32.GetWindowThreadProcessId(window, ctypes.byref(process))
        if process.value == os.getpid() and user32.IsWindowVisible(window):
            title = ctypes.create_unicode_buffer(200)
            user32.GetWindowTextW(window, title, 200)
            if title.value in REMINDERS:
                found.append(window)
        return True

    user32.EnumWindows(kind(look), 0)
    for window in found:
        user32.PostMessageW(wintypes.HWND(window), 0x0010, 0, 0)  # WM_CLOSE
    return len(found)


@contextmanager
def _without_reminders():
    """While Rhino shuts down, which can itself bring a reminder up, keep closing them.
    A second thread does it because the shutdown call does not return meanwhile."""
    finished = threading.Event()

    def watch():
        while True:
            try:
                if _close_reminders():
                    log.info("Closed a Rhino reminder window while shutting down")
            except Exception:
                log.exception("Could not close a Rhino reminder window")
                return
            if finished.wait(0.5):
                return

    threading.Thread(target=watch, daemon=True).start()
    try:
        yield
    finally:
        finished.set()


def dispose() -> None:
    runtime = _runtime()
    if not runtime or runtime.get("core") is None:
        return
    core, runtime["core"] = runtime["core"], None
    try:
        if runtime.get("pump") is not None:
            runtime["pump"].stop()
        _forget_unsaved_changes()
        _release_objects()
        with _without_reminders():
            core.Dispose()
    except Exception:
        log.exception("Error while shutting Rhino down")
