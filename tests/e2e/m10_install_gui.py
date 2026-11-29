"""M10: upgrade and uninstall while Rhino and Grasshopper are running (R-65).

Run through spikes/m1_run_cycles.py with suite m10install and a NEW profile folder.
"""
import json
import os
import sys
import time
import traceback

from qgis.core import QgsApplication, QgsProject
from qgis.PyQt.QtCore import QTimer
from qgis.PyQt.QtWidgets import QMessageBox
from qgis.utils import iface
import qgis.utils

NAME = "rhino_inside_qgis"
OUT = os.environ["RQ_CYCLE_OUT"]
ZIP = os.environ["RQ_ZIP"]
report = {"load_passed": False, "quit_signal": False, "core_disposed": None, "steps": []}
ctx = {}


def save():
    with open(OUT, "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, default=str, ensure_ascii=False)


def expect(condition, message="expectation failed"):
    if not condition:
        raise AssertionError(message)


def wait(seconds):
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        QgsApplication.processEvents()
        time.sleep(0.01)


def folder():
    return os.path.join(QgsApplication.qgisSettingsDirPath(), "python", "plugins", NAME)


def files():
    found = []
    for root, _, names in os.walk(folder()):
        found += [os.path.relpath(os.path.join(root, n), folder()) for n in names]
    return found


def locked_files():
    """Loaded binaries that Windows will not let anyone replace or delete."""
    locked = []
    for relative in files():
        path = os.path.join(folder(), relative)
        if not relative.lower().endswith((".dll", ".pyd", ".gha", ".rhp", ".exe")):
            continue
        try:
            os.rename(path, path + ".probe")
            os.rename(path + ".probe", path)
            with open(path, "ab"):
                pass
        except OSError:
            locked.append(relative)
    return locked


def quietly(work):
    """Answers any installer question with Yes."""
    question, warning = QMessageBox.question, QMessageBox.warning
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
    QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.Yes)
    try:
        return work()
    finally:
        QMessageBox.question, QMessageBox.warning = question, warning


def installer():
    from pyplugin_installer import instance

    return instance()


def plugin():
    return qgis.utils.plugins[NAME]


def install_and_run_everything():
    quietly(lambda: installer().installFromZipFile(ZIP))
    expect(plugin().controller.start_rhino(), str(plugin().controller.state))
    expect(plugin().controller.open_grasshopper(), str(plugin().controller.state.issues))
    wait(3.0)
    ctx["files"] = sorted(files())
    return {"files": len(ctx["files"])}


def nothing_in_the_plugin_folder_is_locked():
    locked = locked_files()
    expect(not locked, f"locked while Rhino runs: {locked}")
    return {"locked": locked}


def upgrade_while_running():
    old = plugin()
    quietly(lambda: installer().installFromZipFile(ZIP))
    wait(2.0)
    expect(NAME in qgis.utils.plugins, "plugin gone after upgrade")
    expect(plugin() is not old, "plugin was not reloaded")
    missing = sorted(set(ctx["files"]) - set(files()))
    expect(not [m for m in missing if not m.endswith(".pyc")], f"files lost in the upgrade: {missing[:8]}")
    current = plugin().controller
    expect(current.state.is_running, str(current.state))
    expect(current.open_grasshopper(), str(current.state.issues[-2:]))


def uninstall_while_running():
    quietly(lambda: installer().uninstallPlugin(NAME, quiet=True))
    wait(2.0)
    left = files() if os.path.isdir(folder()) else []
    expect(NAME not in qgis.utils.plugins, "still loaded")
    expect(not left, f"left behind: {left[:10]}")


def reinstall_in_the_same_session():
    quietly(lambda: installer().installFromZipFile(ZIP))
    wait(2.0)
    expect(NAME in qgis.utils.plugins and plugin().controller.state.is_running,
           "a reinstall must adopt the running Rhino")


def mark_saved():
    import Grasshopper
    import Rhino

    for document in Grasshopper.Instances.DocumentServer:
        document.IsModified = False
    Rhino.RhinoDoc.ActiveDoc.Modified = False


STEPS = [install_and_run_everything, nothing_in_the_plugin_folder_is_locked, upgrade_while_running,
         uninstall_while_running, reinstall_in_the_same_session, mark_saved]


def run_step(index):
    if index >= len(STEPS):
        report["load_passed"] = len(report["steps"]) == len(STEPS) and all(s["ok"] for s in report["steps"])
        finish()
        return
    func = STEPS[index]
    entry = {"name": func.__name__.replace("_", " "), "ok": False, "state": "running"}
    report["steps"].append(entry)
    save()
    try:
        entry["detail"] = func()
        entry["ok"] = True
    except BaseException:
        entry["error"] = traceback.format_exc()
    entry["state"] = "done"
    save()
    QTimer.singleShot(500, lambda: run_step(index + 1 if entry["ok"] else len(STEPS)))


def finish():
    try:
        if "Rhino" in sys.modules:
            mark_saved()
        QgsProject.instance().setDirty(False)
    except Exception:
        report["cleanup_error"] = traceback.format_exc()

    def on_quit():
        report["quit_signal"] = True
        runtime = getattr(sys, "_rhino_inside_qgis_runtime", None)
        report["core_disposed"] = runtime is None or runtime.get("core") is None
        save()

    QgsApplication.instance().aboutToQuit.connect(on_quit)
    save()
    QTimer.singleShot(1500, iface.actionExit().trigger)


QTimer.singleShot(3000, lambda: run_step(0))
