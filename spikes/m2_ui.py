"""M2 spike: Rhino window and Grasshopper inside QGIS desktop. Throwaway code.

Manual use, in a fresh QGIS session (Python console):
    import runpy; _ = runpy.run_path(r"<repo>\\spikes\\m2_ui.py", run_name="__main__")

Automated use: m1_run_cycles.py --suite m2 (sets RQ_M2_AUTO and RQ_CYCLE_OUT).
Checks run one per Qt timer tick, so Qt's event loop runs between them.
"""
import ctypes
import importlib.util
import json
import os
import sys
import threading
import time
import traceback
from ctypes import wintypes

from qgis.core import QgsFeature, QgsGeometry, QgsPointXY, QgsVectorLayer
from qgis.PyQt.QtCore import QEvent, QObject, QTimer
from qgis.PyQt.QtWidgets import QMessageBox
from qgis.utils import iface

# QGIS runs --code scripts without __file__; the runner provides RQ_SPIKE (m1_load.py, same folder).
HERE = os.path.dirname(os.path.abspath(globals().get("__file__") or os.environ["RQ_SPIKE"]))
user32 = ctypes.windll.user32
for name in ("IsWindow", "IsWindowVisible", "IsHungAppWindow", "IsWindowEnabled", "IsIconic"):
    getattr(user32, name).argtypes = [wintypes.HWND]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetWindow.restype = wintypes.HWND
WM_CLOSE, SW_SHOW, GW_OWNER = 0x0010, 5, 4
PUMP_MS = 50


def load_m1():
    spec = importlib.util.spec_from_file_location("rq_m1", os.path.join(HERE, "m1_load.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class State:
    """Everything that must stay alive while Rhino runs."""

    def __init__(self):
        self.m1 = load_m1()
        self.main_ident = threading.main_thread().ident
        self.idle_count = 0
        self.handlers = []
        self.rhino_events = []
        self.form = None
        self.guard = None
        self.layer = None
        self.gh_document = None
        self.pump = None


def hwnd_info(handle):
    return {"exists": bool(user32.IsWindow(handle)), "visible": bool(user32.IsWindowVisible(handle)),
            "hung": bool(user32.IsHungAppWindow(handle)), "enabled": bool(user32.IsWindowEnabled(handle))}


def rhino_hwnd():
    from Rhino import RhinoApp

    return RhinoApp.MainWindowHandle().ToInt64()


def start_rhino(state):
    m1 = state.m1
    m1.preflight()
    m1.load_runtime()
    m1.load_rhinocommon()
    from Rhino.Runtime.InProcess import RhinoCore, WindowStyle
    from System import Array, IntPtr, String

    qgis_hwnd = int(iface.mainWindow().winId())
    sys._rq_core = RhinoCore(Array[String](["/nosplash"]), WindowStyle.Normal, IntPtr(qgis_hwnd))
    import Rhino

    def on_idle(sender, args):
        state.idle_count += 1

    def on_add(sender, args):
        state.rhino_events.append({"event": "AddRhinoObject",
                                   "on_main_thread": threading.get_ident() == state.main_ident})

    Rhino.RhinoApp.Idle += on_idle
    Rhino.RhinoDoc.AddRhinoObject += on_add
    state.handlers = [(on_idle, on_add)]
    state.guard = CloseGuard()
    iface.mainWindow().installEventFilter(state.guard)
    return {"rhino": str(Rhino.RhinoApp.Version), "qgis_hwnd": qgis_hwnd}


def unsaved_rhino_work():
    import Rhino

    doc = Rhino.RhinoDoc.ActiveDoc
    return doc is not None and doc.Modified


class CloseGuard(QObject):
    """Stop QGIS from closing while the Rhino document has unsaved changes (R-05)."""

    def eventFilter(self, watched, event):
        if event.type() != QEvent.Close or getattr(sys, "_rq_core", None) is None:
            return False
        try:
            if unsaved_rhino_work():
                answer = QMessageBox.warning(
                    watched, "Unsaved Rhino work",
                    "The Rhino document has unsaved changes.\nDiscard them and close QGIS?",
                    QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Cancel)
                if answer != QMessageBox.Discard:
                    event.ignore()
                    return True
        except Exception:
            traceback.print_exc()
        return False


def shutdown(state):
    core = getattr(sys, "_rq_core", None)
    if core is None:
        return
    import Rhino

    try:
        if state.pump is not None:
            state.pump.stop()
        if state.form is not None:
            state.form.Close()
        if state.handlers:
            on_idle, on_add = state.handlers.pop()
            Rhino.RhinoApp.Idle -= on_idle
            Rhino.RhinoDoc.AddRhinoObject -= on_add
    finally:
        state.m1.dispose()


# ---- checks -----------------------------------------------------------------

def check_window(state):
    handle = rhino_hwnd()
    info = hwnd_info(handle)
    info["owner_is_qgis"] = user32.GetWindow(handle, GW_OWNER) == int(iface.mainWindow().winId())
    info["qgis_enabled"] = bool(user32.IsWindowEnabled(int(iface.mainWindow().winId())))
    if not (info["visible"] and not info["hung"] and info["qgis_enabled"]):
        raise RuntimeError(f"E_WINDOW: {info}")
    state.idle_mark = state.idle_count
    return info


def check_idle_qt_only(state):
    """Runs after a delay with no DoEvents/DoIdle calls: is Qt's loop enough?"""
    info = hwnd_info(rhino_hwnd())
    info["idle_events_during_wait"] = state.idle_count - state.idle_mark
    if info["hung"]:
        raise RuntimeError(f"E_HUNG: {info}")
    return info


def start_pump(state):
    """Drive Rhino's idle processing from a Qt timer (never RhinoCore.Run)."""

    def tick():
        core = getattr(sys, "_rq_core", None)
        if core is not None:
            try:
                core.DoIdle()
            except Exception:
                state.pump.stop()
                traceback.print_exc()

    state.pump = QTimer()
    state.pump.timeout.connect(tick)
    state.pump.start(PUMP_MS)


def check_start_pump(state):
    start_pump(state)
    state.idle_mark = state.idle_count
    return {"interval_ms": PUMP_MS}


def check_idle_with_pump(state):
    info = hwnd_info(rhino_hwnd())
    info["idle_events_during_wait"] = state.idle_count - state.idle_mark
    if info["hung"] or info["idle_events_during_wait"] == 0:
        raise RuntimeError(f"E_IDLE: {info}")
    return info


def check_command(state):
    import Rhino

    doc = Rhino.RhinoDoc.ActiveDoc
    before = doc.Objects.Count
    state.rhino_events.clear()
    ran = Rhino.RhinoApp.RunScript("_-Line 0,0,0 10,0,0", False)
    added = doc.Objects.Count - before
    if not ran or added != 1:
        raise RuntimeError(f"E_COMMAND: ran={ran} added={added}")
    if not state.rhino_events or not all(e["on_main_thread"] for e in state.rhino_events):
        raise RuntimeError(f"E_EVENT: {state.rhino_events}")
    return {"objects_added": added, "events": state.rhino_events[:3]}


def check_both_directions(state):
    """QGIS signal creates a Rhino point; Rhino event creates a QGIS feature."""
    import Rhino
    import Rhino.Geometry as rg

    doc = Rhino.RhinoDoc.ActiveDoc
    layer = QgsVectorLayer("Point?crs=EPSG:32635", "rq_m2", "memory")
    state.layer = layer
    seen = {"qgis_to_rhino": 0, "rhino_to_qgis": 0, "main_thread": True}
    pending = []

    def on_feature(fid):
        seen["main_thread"] &= threading.get_ident() == state.main_ident
        point = layer.getFeature(fid).geometry().asPoint()
        doc.Objects.AddPoint(rg.Point3d(point.x(), point.y(), 0))
        seen["qgis_to_rhino"] += 1

    def on_object(sender, args):
        seen["main_thread"] &= threading.get_ident() == state.main_ident
        pending.append(args.TheObject.Geometry.GetType().Name)  # only record inside the callback

    layer.startEditing()
    layer.featureAdded.connect(on_feature)
    Rhino.RhinoDoc.AddRhinoObject += on_object
    try:
        feature = QgsFeature(layer.fields())
        feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(5, 5)))
        layer.addFeature(feature)
    finally:
        layer.featureAdded.disconnect(on_feature)
        Rhino.RhinoDoc.AddRhinoObject -= on_object
    for _ in pending:
        mirror = QgsFeature(layer.fields())
        mirror.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(6, 6)))
        layer.addFeature(mirror)
        seen["rhino_to_qgis"] += 1
    layer.rollBack()
    if seen != {"qgis_to_rhino": 1, "rhino_to_qgis": 1, "main_thread": True}:
        raise RuntimeError(f"E_DIRECTIONS: {seen}")
    return seen


def check_grasshopper_open(state):
    import Rhino

    ran = Rhino.RhinoApp.RunScript("_Grasshopper", False)
    return {"command_ran": bool(ran)}


def check_grasshopper_solve(state):
    """Build slider(2, 3) -> Addition in code and solve it."""
    import clr

    folder = os.path.join(os.path.dirname(state.m1.RHINO_SYSTEM), "Plug-ins", "Grasshopper")
    clr.AddReference(os.path.join(folder, "Grasshopper.dll"))
    import Grasshopper
    from Grasshopper.Kernel import GH_Document
    from Grasshopper.Kernel.Special import GH_NumberSlider
    from System import Decimal

    server = Grasshopper.Instances.ComponentServer
    definition = GH_Document()
    state.gh_document = definition
    created = server.FindObjectByName("Addition", True, True).CreateInstance()
    # pythonnet 3 wraps interface return values; unwrap to the concrete component
    addition = getattr(created, "__implementation__", created)
    sliders = []
    for value in (2, 3):
        slider = GH_NumberSlider()
        slider.CreateAttributes()
        slider.Slider.Maximum = Decimal(10)
        slider.SetSliderValue(Decimal(value))
        definition.AddObject(slider, False)
        sliders.append(slider)
    definition.AddObject(addition, False)
    for index, slider in enumerate(sliders):
        addition.Params.Input[index].AddSource(slider)
    definition.Enabled = True
    definition.NewSolution(True)
    values = [str(item) for item in addition.Params.Output[0].VolatileData.AllData(True)]
    Grasshopper.Instances.DocumentServer.AddDocument(definition)
    canvas = Grasshopper.Instances.ActiveCanvas
    if canvas is not None:
        canvas.Document = definition
    definition.IsModified = False
    if values not in (["5"], ["5.0"]):
        raise RuntimeError(f"E_SOLVE: {values}")
    editor = Grasshopper.Instances.DocumentEditor
    return {"result": values, "editor_visible": bool(editor is not None and editor.Visible),
            "libraries": server.Libraries.Count}


def check_eto_form(state):
    import clr

    clr.AddReference("Eto")
    import Eto.Drawing as drawing
    import Eto.Forms as forms
    from Rhino.UI import RhinoEtoApp

    form = forms.Form()
    form.Title = "Rhino.Inside.QGIS (M2 test)"
    label = forms.Label()
    label.Text = "Eto form created from QGIS Python"
    form.Content = label
    form.Padding = drawing.Padding(16)
    form.Owner = RhinoEtoApp.MainWindow
    form.Show()
    state.form = form
    return {"visible": bool(form.Visible)}


def check_responsive_after_all(state):
    info = hwnd_info(rhino_hwnd())
    info["idle_events_total"] = state.idle_count
    if info["hung"]:
        raise RuntimeError(f"E_HUNG: {info}")
    return info


def check_close_and_reshow(state):
    """Close the Rhino window; does the core survive and can the window return? (V-07)"""
    import Rhino

    Rhino.RhinoDoc.ActiveDoc.Modified = False  # test data only; avoids a save prompt
    state.close_handle = rhino_hwnd()
    user32.PostMessageW(state.close_handle, WM_CLOSE, 0, 0)
    return {"posted": True}


def check_after_close(state):
    import Rhino

    before = hwnd_info(state.close_handle)
    result = {"after_close": before}
    if before["exists"]:
        user32.ShowWindow(state.close_handle, SW_SHOW)
        result["after_reshow"] = hwnd_info(state.close_handle)
    doc = Rhino.RhinoDoc.ActiveDoc
    result["core_alive"] = doc is not None and doc.Objects.AddPoint(Rhino.Geometry.Point3d(1, 1, 1)) is not None
    if doc is not None:
        doc.Modified = False
    return result


def check_close_guard(state):
    """With unsaved work and 'Cancel' chosen, QGIS must stay open."""
    import Rhino

    Rhino.RhinoDoc.ActiveDoc.Modified = True
    original = QMessageBox.warning
    asked = []
    QMessageBox.warning = staticmethod(lambda *a, **k: asked.append(True) or QMessageBox.Cancel)
    try:
        closed = iface.mainWindow().close()
    finally:
        QMessageBox.warning = original
        Rhino.RhinoDoc.ActiveDoc.Modified = False
    if closed or not asked:
        raise RuntimeError(f"E_GUARD: closed={closed} asked={bool(asked)}")
    return {"close_blocked": True}


# (name, function, delay in ms before it runs, required)
CHECKS = [
    ("start Rhino with window", start_rhino, 3000, True),
    ("Rhino window state", check_window, 3000, True),
    ("window responsive on Qt loop only", check_idle_qt_only, 8000, True),
    ("start idle pump", check_start_pump, 500, True),
    ("Idle events with pump", check_idle_with_pump, 5000, True),
    ("Rhino command and events", check_command, 1000, True),
    ("events in both directions", check_both_directions, 1000, True),
    ("open Grasshopper", check_grasshopper_open, 1000, True),
    ("solve a Grasshopper definition", check_grasshopper_solve, 8000, True),
    ("Eto form", check_eto_form, 2000, False),
    ("still responsive", check_responsive_after_all, 8000, True),
    ("unsaved-work guard", check_close_guard, 2000, True),
    ("close Rhino window", check_close_and_reshow, 1000, False),
    ("core after window close", check_after_close, 5000, False),
]


class AutoRun:
    def __init__(self, out):
        self.out = out
        self.state = State()
        self.index = 0
        self.report = {"load_passed": False, "quit_signal": False, "core_disposed": None, "steps": []}

    def save(self):
        with open(self.out, "w", encoding="utf-8") as handle:
            json.dump(self.report, handle, indent=2, default=str)

    def schedule(self):
        if self.index >= len(CHECKS):
            self.finish()
            return
        QTimer.singleShot(CHECKS[self.index][2], self.run_next)

    def run_next(self):
        name, func, _, required = CHECKS[self.index]
        self.index += 1
        entry = {"name": name, "ok": False, "required": required, "state": "running"}
        self.report["steps"].append(entry)
        self.save()  # written before running, so a hang or crash shows where
        start = time.perf_counter()
        try:
            entry["detail"] = func(self.state)
            entry["ok"] = True
        except BaseException:
            entry["error"] = traceback.format_exc()
        entry["state"] = "done"
        entry["seconds"] = round(time.perf_counter() - start, 2)
        self.save()
        if not entry["ok"] and required:
            self.index = len(CHECKS)
        self.schedule()

    def finish(self):
        steps = self.report["steps"]
        self.report["load_passed"] = len(steps) == len(CHECKS) and all(s["ok"] for s in steps if s["required"])
        from qgis.core import QgsApplication

        def on_quit():
            self.report["quit_signal"] = True
            try:
                shutdown(self.state)
                self.report["core_disposed"] = getattr(sys, "_rq_core", None) is None
            except BaseException:
                self.report["error"] = traceback.format_exc()
            self.save()

        QgsApplication.instance().aboutToQuit.connect(on_quit)
        self.save()
        QTimer.singleShot(2000, iface.actionExit().trigger)


def main():
    if getattr(sys, "_rq_core", None) is not None:
        print("[m2] Rhino is already running in this process; restart QGIS.")
        return
    if os.environ.get("RQ_M2_AUTO") == "1":
        sys._rq_m2 = AutoRun(os.environ["RQ_CYCLE_OUT"])
        sys._rq_m2.schedule()
        return
    from qgis.core import QgsApplication

    state = sys._rq_m2 = State()
    print("[m2]", start_rhino(state))
    start_pump(state)
    QgsApplication.instance().aboutToQuit.connect(lambda: shutdown(state))
    print("[m2] Rhino window started. Follow the manual checklist in docs/07-MILESTONES.md.")


if os.environ.get("RQ_M2_AUTO") == "1":
    QTimer.singleShot(2000, main)
elif __name__ == "__main__":
    main()
