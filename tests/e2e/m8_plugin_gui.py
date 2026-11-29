"""M8: the compiled plug-in loaded by Rhino itself, docked, with its RQ commands.

THIS REGISTERS THE PLUG-IN IN THE USER'S RHINO. Run only with permission.
It loads the build in <repository>/dotnet/bin, a stable location.
RQLink and RQDiagnostics open file dialogs and are not run.

Run through spikes/m1_run_cycles.py with suite m8plugin and a NEW profile folder.
"""
import json
import os
import sys
import time
import traceback

from qgis.core import QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QTimer
from qgis.utils import iface
import qgis.utils

NAME = "rhino_inside_qgis"
OUT = os.environ["RQ_CYCLE_OUT"]
ZIP = os.environ["RQ_ZIP"]
RHP = os.path.join(os.environ["RQ_REPO"], "dotnet", "bin", "RhinoQgis.Rhino.rhp")
PLUGIN_ID = "d2c4b7a1-5e90-4c3e-8f21-9a6b1d7e40c8"
PANEL_ID = "6b1f0a6e-2b3d-4d0e-9a6c-0f7a4c9b51d2"
WORK = os.path.dirname(OUT)
report = {"load_passed": False, "quit_signal": False, "core_disposed": None, "steps": []}



if os.path.isfile(os.path.join(os.environ.get("APPDATA", ""), "McNeel", "Rhinoceros", "packages", "8.0",
                               "rhino-inside-qgis", "manifest.txt")):
    raise SystemExit("Not run: setup has installed the Rhino package. This suite would register a second copy "
                     "of the plug-in in your Rhino, and Rhino would then fail to load it.")

def save():
    with open(OUT, "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, default=str, ensure_ascii=False)


def expect(condition, message="expectation failed"):
    if not condition:
        raise AssertionError(message)


def plugin():
    return qgis.utils.plugins[NAME]


def control():
    return plugin().controller


def link():
    return control().link


def doc():
    import Rhino

    return Rhino.RhinoDoc.ActiveDoc


def objects():
    import Rhino

    return list(doc().Objects.GetObjectList(Rhino.DocObjects.ObjectEnumeratorSettings()))


def wait(seconds):
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        QgsApplication.processEvents()
        time.sleep(0.01)


def feature(name):
    return next(f for f in link().qgis.layers["trees"].getFeatures() if f["name"] == name)


def commit_all():
    for item in link().qgis.layers.values():
        if item.isEditable():
            expect(item.commitChanges())


def registration():
    """(registered, file path recorded by Rhino)."""
    import Rhino
    from System import Guid

    identity = Guid(PLUGIN_ID)
    registered = Rhino.PlugIns.PlugIn.GetInstalledPlugIns().ContainsKey(identity)
    path = Rhino.PlugIns.PlugIn.PathFromId(identity) if registered else ""
    return bool(registered), str(path or "")


def command(name):
    import Rhino

    ran = Rhino.RhinoApp.RunScript(f"_{name}", False)
    wait(0.5)
    expect(ran, f"{name} did not run: {Rhino.RhinoApp.CommandHistoryWindowText[-500:]}")


def command_line_tail():
    import Rhino

    return Rhino.RhinoApp.CommandHistoryWindowText[-600:]


def panel_instance():
    import clr
    from System import Guid
    import Rhino

    found = list(Rhino.UI.Panels.GetPanels(Guid(PANEL_ID), doc()))
    expect(found, "no panel instance")
    return getattr(found[0], "__implementation__", found[0])


def member(panel, name):
    from System.Reflection import BindingFlags

    value = panel.GetType().GetField(name, BindingFlags.NonPublic | BindingFlags.Instance).GetValue(panel)
    return getattr(value, "__implementation__", value)


# ---- steps ------------------------------------------------------------------

def install_and_start():
    from pyplugin_installer import instance

    expect(os.path.isfile(RHP), "build the plug-in first")
    instance().installFromZipFile(ZIP)
    # use the stable repository build instead of the copy inside the temporary test profile
    sys.modules[f"{NAME}.plugin"].plugin_file = lambda _folder: RHP
    QgsProject.instance().setCrs(QgsCoordinateReferenceSystem("EPSG:32635"))
    expect(control().start_rhino(), str(control().state))
    registered, path = registration()
    return {"registered_before_this_run": registered, "recorded_path": path}


def command_loads_the_plugin_on_demand():
    """On a later run Rhino already knows the plug-in and loads it on demand."""
    registered, _ = registration()
    if not registered:
        return "skipped: not registered yet (first run)"
    from System import Guid
    import Rhino

    # QGIS publishes the bridge as soon as Rhino starts, so the panel loaded on demand is connected.
    # RQPush would now answer "No link is open" in a dialog, so only dialog-free commands run here.
    command("RQPanel")
    wait(2.0)
    expect(Rhino.UI.Panels.IsPanelVisible(Guid(PANEL_ID)), command_line_tail())
    panel = panel_instance()
    expect(member(panel, "_rhino").Text.startswith("Rhino: Running"), member(panel, "_rhino").Text)
    expect("No link" in member(panel, "_link").Text, member(panel, "_link").Text)
    Rhino.UI.Panels.ClosePanel(Guid(PANEL_ID))
    return "loaded on demand by a command, connected, no link"


def switch_it_on_in_settings():
    settings = plugin().dock.settings_tab
    expect(not settings.rhino_panel.isChecked())
    settings.rhino_panel.setChecked(True)
    wait(1.0)
    problems = [i.message for i in control().state.issues if i.code == "W_RHINO_PLUGIN"]
    expect(not problems, str(problems))
    registered, path = registration()
    expect(registered, "Rhino did not register the plug-in")
    expect(os.path.normcase(path) == os.path.normcase(RHP), f"registered from an unexpected path: {path}")
    return {"recorded_path_is_repository_build": True}


def open_and_dock_the_panel():
    import Rhino
    from System import Guid

    plugin().show_rhino_panel()
    wait(2.0)
    expect(Rhino.UI.Panels.IsPanelVisible(Guid(PANEL_ID)), "panel not visible")
    expect(plugin().rhino_panel is None, "the fallback window opened as well")
    panel = panel_instance()
    expect(member(panel, "_rhino").Text.startswith("Rhino: Running"), member(panel, "_rhino").Text)
    bar = Rhino.UI.Panels.PanelDockBar(Guid(PANEL_ID))
    return {"dock_bar": str(bar)}


def commands_with_a_link():
    import Rhino

    source = QgsVectorLayer("Point?crs=EPSG:32635&field=name:string", "trees", "memory")
    rows = []
    for index in range(4):
        new = QgsFeature(source.fields())
        new.setGeometry(QgsGeometry.fromWkt(f"Point ({500000 + index} 4500000)"))
        new.setAttributes([f"t{index}"])
        rows.append(new)
    source.dataProvider().addFeatures(rows)
    QgsProject.instance().addMapLayer(source)
    path = os.path.join(WORK, f"commands-{int(time.time())}.gpkg")
    expect(control().create_link(path, QgsCoordinateReferenceSystem("EPSG:32635"), (500000.0, 4500000.0, 0.0),
                                 [source], [], new_keys="add"), str(control().state.issues[-3:]))
    command("RQPanel")
    command("RQPush")
    expect(len(objects()) == 4, f"RQPush created {len(objects())}: {command_line_tail()}")
    commit_all()
    target = objects()[0]
    name = target.Attributes.GetUserString("name")
    attributes = target.Attributes.Duplicate()
    attributes.SetUserString("name", name + " edited")
    doc().Objects.ModifyAttributes(target, attributes, True)
    command("RQPull")
    expect(feature(name + " edited"), "RQPull did not bring the change")
    commit_all()
    doc().Objects.UnselectAll()
    objects()[0].Select(True)
    chosen = objects()[0].Attributes.GetUserString("name")
    link().qgis.layers["trees"].removeSelection()
    # RQ commands must not clear the selection they act on
    Rhino.RhinoApp.RunScript("_RQSelectInQgis", False)
    wait(0.5)
    expect([f["name"] for f in link().qgis.layers["trees"].selectedFeatures()] == [chosen],
           f"RQSelectInQgis: {command_line_tail()}")
    command("RQZoomQgis")
    expect(control().preview().is_empty)
    command("RQPause")
    wait(1.0)
    expect(control().state.link.value == "live", control().state.link.value)
    command("RQPause")
    wait(1.0)
    expect(control().state.link.value == "paused", control().state.link.value)
    command("RQUnlink")
    expect(control().link is None and len(objects()) == 4, "RQUnlink must keep the data")


def docked_panel_follows_and_reopens():
    import Rhino
    from System import Guid

    wait(1.5)
    panel = panel_instance()
    expect("No link" in member(panel, "_link").Text, member(panel, "_link").Text)
    Rhino.UI.Panels.ClosePanel(Guid(PANEL_ID))
    wait(0.8)
    expect(not Rhino.UI.Panels.IsPanelVisible(Guid(PANEL_ID)))
    command("RQPanel")
    wait(1.5)
    expect(Rhino.UI.Panels.IsPanelVisible(Guid(PANEL_ID)), "did not reopen")


def mark_saved():
    doc().Modified = False
    plugin().dock.settings_tab.rhino_panel.setChecked(False)


STEPS = [install_and_start, command_loads_the_plugin_on_demand, switch_it_on_in_settings, open_and_dock_the_panel,
         commands_with_a_link, docked_panel_follows_and_reopens, mark_saved]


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
        if NAME in qgis.utils.plugins and control().state.issues:
            entry["error"] += "\nissues: " + "; ".join(i.message for i in control().state.issues[-4:])
    entry["state"] = "done"
    save()
    QTimer.singleShot(500, lambda: run_step(index + 1 if entry["ok"] else len(STEPS)))


def finish():
    try:
        if "Rhino" in sys.modules:
            doc().Modified = False
        if NAME in qgis.utils.plugins:
            control().close_link()
        for item in QgsProject.instance().mapLayers().values():
            if isinstance(item, QgsVectorLayer) and item.isEditable():
                item.rollBack()
        QgsProject.instance().removeAllMapLayers()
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
