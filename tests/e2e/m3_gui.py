"""M3 end-to-end test inside QGIS desktop: install the ZIP, then drive the plugin's own UI.

Run through spikes/m1_run_cycles.py with suite m3 and a NEW profile folder.
"""
import json
import os
import sys
import time
import traceback

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import QTimer
from qgis.PyQt.QtWidgets import QDockWidget, QMessageBox
from qgis.utils import iface
import qgis.utils

NAME = "rhino_inside_qgis"
OUT = os.environ["RQ_CYCLE_OUT"]
ZIP = os.environ["RQ_ZIP"]
report = {"load_passed": False, "quit_signal": False, "core_disposed": None, "steps": []}
memo = {}


def save():
    with open(OUT, "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, default=str)


def plugin():
    return qgis.utils.plugins[NAME]


def runtime():
    return getattr(sys, "_rhino_inside_qgis_runtime", None)


def expect(condition, message):
    if not condition:
        raise AssertionError(message)


def install():
    from pyplugin_installer import instance

    instance().installFromZipFile(ZIP)
    expect(NAME in qgis.utils.plugins, "plugin did not load after ZIP install")
    folder = os.path.dirname(os.path.abspath(sys.modules[NAME].__file__))
    expect(os.path.normcase(folder).startswith(os.path.normcase(os.path.abspath(QgsApplication.qgisSettingsDirPath()))),
           f"imported from outside the test profile: {folder}")
    return {"installed_in_profile": True}


def loads_without_rhino():
    state = plugin().controller.state
    expect("clr" not in sys.modules and runtime() is None, "plugin load touched .NET or Rhino")
    expect(plugin().dock.start_button.isEnabled(), "Start must be enabled")
    expect(not plugin().dock.grasshopper_button.isEnabled(), "Grasshopper must be disabled")
    return {"rhino": state.rhino_text}


def start_with_wrong_path():
    plugin().dock.path_edit.setText(r"C:\not-rhino")
    plugin().dock.start_button.click()


def wrong_path_reported():
    dock, state = plugin().dock, plugin().controller.state
    expect(state.error_code == "E_RHINO_PATH", f"state {state}")
    expect(dock.start_button.isEnabled(), "retry must be possible")
    expect("clr" not in sys.modules, "failure must happen before .NET loads")
    problems = [dock.check_list.item(i).text() for i in range(dock.check_list.count())]
    expect(any(p.startswith("Problem: Rhino 8") for p in problems), str(problems))
    return {"label": dock.rhino_label.text()}


def start_correctly():
    plugin().dock.path_edit.setText("")
    plugin().dock.start_button.click()


def both_interfaces_agree():
    current = plugin()
    state = current.controller.state
    expect(state.is_running, f"state {state}")
    panel = current.rhino_panel
    expect(panel is not None and panel.is_open, "Rhino panel did not open")
    expect(state.rhino_text in current.dock.rhino_label.text(), current.dock.rhino_label.text())
    expect(state.rhino_text in panel.status_text, panel.status_text)
    # the ZIP's packages are loaded from a staged copy in this test profile, not from the repository
    staged = os.path.normcase(os.path.join(os.path.abspath(QgsApplication.qgisSettingsDirPath()),
                                           NAME, "runtime", "vendor"))
    expect(any(os.path.normcase(os.path.abspath(p)).startswith(staged) for p in sys.path),
           "the ZIP's own packages are not used")
    return {"qgis": current.dock.rhino_label.text(), "rhino": panel.status_text}


def open_grasshopper():
    plugin().dock.grasshopper_button.click()


def grasshopper_visible():
    import clr

    clr.AddReference("Grasshopper")
    import Grasshopper

    editor = Grasshopper.Instances.DocumentEditor
    expect(editor is not None and editor.Visible, "Grasshopper editor not visible")
    return {"visible": True}


def cpu_mark():
    memo["cpu"] = (time.process_time(), time.perf_counter())


def cpu_percent():
    cpu, wall = memo["cpu"]
    return round(100 * (time.process_time() - cpu) / (time.perf_counter() - wall), 1)


def cpu_with_pump():
    memo["with"] = cpu_percent()
    runtime()["pump"].stop()
    cpu_mark()
    return {"percent_of_one_core": memo["with"]}


def cpu_without_pump():
    result = {"percent_of_one_core": cpu_percent(), "with_pump": memo["with"]}
    runtime()["pump"].start()
    return result


def reload_plugin():
    memo["core"] = runtime()["core"]
    memo["plugin"] = plugin()
    qgis.utils.reloadPlugin(NAME)


def reload_adopts_core():
    current = plugin()
    expect(current is not memo["plugin"], "plugin was not recreated")
    expect(current.controller.state.is_running, str(current.controller.state))
    expect(runtime()["core"] is memo["core"] and runtime()["pump"].isActive(), "core or pump lost")
    docks = iface.mainWindow().findChildren(QDockWidget, "RhinoInsideQgisDock")
    expect(len(docks) == 1, f"{len(docks)} docks")
    current.dock.show_button.click()
    expect("Running" in current.rhino_panel.status_text, current.rhino_panel.status_text)
    return {"docks": len(docks)}


def close_is_blocked():
    import Rhino

    asked, original = [], QMessageBox.warning
    QMessageBox.warning = staticmethod(lambda *a, **k: asked.append(a[2]) or QMessageBox.Cancel)
    Rhino.RhinoDoc.ActiveDoc.Modified = True
    try:
        closed = iface.mainWindow().close()
    finally:
        QMessageBox.warning = original
        Rhino.RhinoDoc.ActiveDoc.Modified = False
    expect(not closed and len(asked) == 1, f"closed={closed} prompts={len(asked)}")
    return {"prompt_mentions_document": "Rhino document" in asked[0]}


def guard_survives_unload():
    controller = plugin().controller
    qgis.utils.unloadPlugin(NAME)
    result = close_is_blocked()
    expect(runtime()["core"] is memo["core"], "unload must keep the core")
    expect(controller is not None, "")
    expect(qgis.utils.loadPlugin(NAME) and qgis.utils.startPlugin(NAME), "could not load again")
    expect(plugin().controller.state.is_running, "core not adopted after unload and load")
    return result


def log_written():
    path = os.path.join(QgsApplication.qgisSettingsDirPath(), NAME, "logs", "plugin.log")
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    expect("is running" in text and "E_RHINO_PATH" in text, "expected entries missing")
    return {"lines": len(text.splitlines())}


def clean_documents():
    import Grasshopper
    import Rhino

    Rhino.RhinoDoc.ActiveDoc.Modified = False
    for document in Grasshopper.Instances.DocumentServer:
        document.IsModified = False


# (name, function, delay in ms before it runs)
STEPS = [
    ("install from ZIP on a new profile", install, 3000),
    ("loads without Rhino or .NET", loads_without_rhino, 1000),
    ("click Start with a wrong Rhino path", start_with_wrong_path, 500),
    ("wrong path reported, retry possible", wrong_path_reported, 1500),
    ("click Start", start_correctly, 500),
    ("QGIS and Rhino interfaces agree", both_interfaces_agree, 8000),
    ("click Grasshopper", open_grasshopper, 1000),
    ("Grasshopper is visible", grasshopper_visible, 10000),
    ("idle CPU: mark", cpu_mark, 5000),
    ("idle CPU with pump", cpu_with_pump, 10000),
    ("idle CPU without pump", cpu_without_pump, 10000),
    ("reload the plugin", reload_plugin, 1000),
    ("reload adopts the running core", reload_adopts_core, 3000),
    ("unsaved work blocks QGIS close", close_is_blocked, 1000),
    ("guard survives plugin unload", guard_survives_unload, 2000),
    ("log file written", log_written, 1000),
    ("mark test documents saved", clean_documents, 1000),
]


def run_step(index):
    if index >= len(STEPS):
        report["load_passed"] = len(report["steps"]) == len(STEPS) and all(s["ok"] for s in report["steps"])
        finish()
        return
    name, func, _ = STEPS[index]
    entry = {"name": name, "ok": False, "state": "running"}
    report["steps"].append(entry)
    save()
    try:
        entry["detail"] = func()
        entry["ok"] = True
    except BaseException:
        entry["error"] = traceback.format_exc()
    entry["state"] = "done"
    save()
    schedule(index + 1 if entry["ok"] else len(STEPS))


def schedule(index):
    delay = STEPS[index][2] if index < len(STEPS) else 500
    QTimer.singleShot(delay, lambda: run_step(index))


def finish():
    def on_quit():
        report["quit_signal"] = True
        # connected after the plugin's dispose, so this observes its result
        report["core_disposed"] = runtime() is None or runtime().get("core") is None
        save()

    QgsApplication.instance().aboutToQuit.connect(on_quit)
    save()
    QTimer.singleShot(1500, iface.actionExit().trigger)


schedule(0)
