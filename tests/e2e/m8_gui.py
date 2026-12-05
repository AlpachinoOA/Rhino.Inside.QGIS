"""M8 end-to-end: QGIS tabs, progress and cancel, diagnostics, and the compiled Rhino panel.

The panel class is loaded from the built assembly and shown in a plain window, so
nothing is registered in the user's Rhino. Docking and the RQ commands need the
plug-in to be loaded by Rhino and are not covered here.

Run through spikes/m1_run_cycles.py with suite m8 and a NEW profile folder.
"""
import json
import os
import sys
import time
import traceback
import zipfile

from qgis.core import QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QTimer
from qgis.PyQt.QtWidgets import QApplication, QProgressDialog
from qgis.utils import iface
import qgis.utils

NAME = "rhino_inside_qgis"
OUT = os.environ["RQ_CYCLE_OUT"]
ZIP = os.environ["RQ_ZIP"]
WORK = os.path.dirname(OUT)
ORIGIN = (500000.0, 4500000.0, 0.0)
report = {"load_passed": False, "quit_signal": False, "core_disposed": None, "steps": []}
ctx = {}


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


def dock():
    return plugin().dock


def doc():
    import Rhino

    return Rhino.RhinoDoc.ActiveDoc


def objects():
    import Rhino

    return list(doc().Objects.GetObjectList(Rhino.DocObjects.ObjectEnumeratorSettings()))


def feature(name):
    return next(f for f in link().qgis.layers["trees"].getFeatures() if f["name"] == name)


def obj(name):
    uuid = str(feature(name)["rq_uuid"])
    return next(o for o in objects() if o.Attributes.GetUserString("rq_uuid") == uuid)


def commit_all():
    for item in link().qgis.layers.values():
        if item.isEditable():
            expect(item.commitChanges())


def wait(seconds):
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        QgsApplication.processEvents()
        time.sleep(0.01)


def memory(count):
    source = QgsVectorLayer("Point?crs=EPSG:32635&field=name:string&field=height:integer", "trees", "memory")
    rows = []
    for index in range(count):
        new = QgsFeature(source.fields())
        new.setGeometry(QgsGeometry.fromWkt(f"Point ({500000 + index % 50} {4500000 + index // 50})"))
        new.setAttributes([f"t{index}", index])
        rows.append(new)
    source.dataProvider().addFeatures(rows)
    QgsProject.instance().addMapLayer(source)
    return source


def new_link(label, count):
    control().close_link()
    for item in objects():
        doc().Objects.Delete(item, True)
    for item in list(QgsProject.instance().mapLayers().values()):
        if item.isEditable():
            item.rollBack()
    QgsProject.instance().removeAllMapLayers()
    path = os.path.join(WORK, f"{label}-{int(time.time())}.gpkg")
    expect(control().create_link(path, QgsCoordinateReferenceSystem("EPSG:32635"), ORIGIN, [memory(count)], [],
                                 new_keys="add"), str(control().state.issues[-3:]))
    return path


def call(command, **args):
    return json.loads(plugin().panel_host.bridge.handle(command, json.dumps(args) if args else ""))


def ok(command, **args):
    reply = call(command, **args)
    expect(reply["ok"], f"{command}: {reply}")
    return reply


# ---- steps ------------------------------------------------------------------

def install_start_and_check_tabs():
    from pyplugin_installer import instance

    instance().installFromZipFile(ZIP)
    QgsProject.instance().setCrs(QgsCoordinateReferenceSystem("EPSG:32635"))
    titles = [dock().tabs.tabText(i) for i in range(dock().tabs.count())]
    expect(titles == ["Session", "Link", "Keys", "Layers", "Problems", "Settings"], str(titles))
    expect(control().start_rhino(), str(control().state))
    folder = os.path.dirname(sys.modules[NAME].__file__)
    ctx["rhp"] = os.path.join(folder, "rhino", "RhinoQgis.Rhino.rhp")
    expect(os.path.isfile(ctx["rhp"]), "the ZIP does not carry the built Rhino plug-in")
    shipped = os.listdir(os.path.join(folder, "rhino"))
    expect(not [f for f in shipped if f.lower().startswith(("rhinocommon", "eto", "rhino.ui"))], str(shipped))
    return {"tabs": titles}


def layers_settings_and_layer_actions():
    new_link("ui", 5)
    expect(control().push() is not None)
    commit_all()
    tab = dock().layers_tab
    tab.refresh()
    expect(tab.table.rowCount() == 1 and tab.table.item(0, 3).text() == "5", "layers table")
    expect("EPSG:32635" in tab.info.text())
    settings = dock().settings_tab
    settings.settle.setValue(1.2)
    expect(control().live.settle_seconds == 1.2)
    settings.settle.setValue(0.3)
    settings.level.setCurrentText("DEBUG")
    settings.level.setCurrentText("INFO")
    layer = link().qgis.layers["trees"]
    iface.setActiveLayer(layer)
    layer.selectByIds([feature("t2").id()])
    doc().Objects.UnselectAll()
    expect(len(plugin()._layer_actions) == 3)  # select, zoom, send raster
    plugin()._layer_actions[0].trigger()
    chosen = [o.Attributes.GetUserString("name") for o in doc().Objects.GetSelectedObjects(False, False)]
    expect(chosen == ["t2"], str(chosen))


def issues_and_diagnostics():
    from rhino_inside_qgis.core.model import Issue, Severity

    control().clear_issues()
    uuid = str(feature("t3")["rq_uuid"])
    control().report(Issue(Severity.WARNING, "W_TEST", "value 'TOPSECRET' looks odd", "check it", uuid))
    tab = dock().issues_tab
    expect(tab.table.rowCount() == 1 and "(1)" in dock().tabs.tabText(4))
    tab.table.setCurrentCell(0, 0)
    doc().Objects.UnselectAll()
    tab.show_selected("rhino")
    expect([o.Attributes.GetUserString("name") for o in doc().Objects.GetSelectedObjects(False, False)] == ["t3"])
    tab.show_selected("qgis")
    expect([f["name"] for f in link().qgis.layers["trees"].selectedFeatures()] == ["t3"])
    tab.copy()
    expect("W_TEST" in QApplication.clipboard().text())
    # Solve: one window with buttons for what can be mended; a dismissable note can be removed from there
    control().report(Issue(Severity.WARNING, "W_FAR_FROM_ORIGIN", "an object is 500 km from 0,0", "use Place model on map"))
    tab.solve()
    window = tab.solve_dialog
    from qgis.PyQt.QtWidgets import QPushButton
    names = sorted(b.objectName() for b in window.findChildren(QPushButton))
    expect("solve_place_model" in names and "solve_dismiss" in names, str(names))
    window.findChild(QPushButton, "solve_dismiss").click()
    expect(not [i for i in control().state.issues if i.code == "W_FAR_FROM_ORIGIN"], "the dismissed problem is still listed")
    window.close()
    path = os.path.join(WORK, "diagnostics.zip")
    plugin().export_diagnostics(path)
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        text = " ".join(archive.read(n).decode("utf-8", "replace") for n in names)
    expect(set(names) == {"summary.json", "plugin.log"}, str(names))
    expect("TOPSECRET" not in text and "t3" not in json.loads(
        zipfile.ZipFile(path).read("summary.json")).get("values", []))
    expect(os.path.expanduser("~") not in text, "home folder leaked")
    tab.buttons["clearIssues"].click()
    expect(tab.table.rowCount() == 0)


def progress_and_cancel():
    new_link("progress", 700)
    progress = control().progress
    from rhino_inside_qgis.core.session import CHUNK
    import ctypes
    from ctypes import wintypes
    from Rhino import RhinoApp

    user32 = ctypes.windll.user32
    user32.IsWindowEnabled.argtypes = [wintypes.HWND]
    window = RhinoApp.MainWindowHandle().ToInt64()
    from qgis.PyQt.QtWidgets import QPushButton

    seen = []

    def press_cancel_on_second(done, total):
        keep = progress(done, total)
        dialog = next(w for w in QApplication.topLevelWidgets() if isinstance(w, QProgressDialog) and w.isVisible())
        seen.append((done, total, bool(user32.IsWindowEnabled(window))))
        control().tick()
        if len(seen) == 2:
            next(b for b in dialog.findChildren(QPushButton) if b.isVisible()).click()
            return progress(done, total)
        return keep

    press_cancel_on_second.finish = progress.finish
    control().progress = press_cancel_on_second
    try:
        result = control().push()
    finally:
        control().progress = progress
    expect(result is not None and result.cancelled, str(control().state.issues[-3:]))
    expect(result.applied == CHUNK and len(objects()) == CHUNK, f"{result.applied} {len(objects())}")
    expect([s[2] for s in seen] == [False, False], f"Rhino must be disabled during a transfer: {seen}")
    expect(user32.IsWindowEnabled(window), "Rhino window left disabled")
    expect("cancelled" in control().state.link_summary)
    result = control().push()
    expect(result.applied == 700 - CHUNK and len(objects()) == 700, str(result.applied))
    commit_all()
    expect(link().preview().is_empty, "not consistent after cancel and resume")
    expect(user32.IsWindowEnabled(window))
    wait(0.3)
    expect(not [w for w in QApplication.topLevelWidgets() if isinstance(w, QProgressDialog) and w.isVisible()])
    return {"progress_calls": seen}


def bridge_with_real_applications():
    new_link("bridge", 6)
    expect(ok("preview")["empty"] is False)
    ok("push")
    commit_all()
    state = ok("state")["state"]
    expect(state["linked"] and state["status"] == "manual", str(state))
    layers = ok("layers")
    expect(layers["layers"][0]["table"] == "trees" and layers["crs"] == "EPSG:32635")
    doc().Objects.UnselectAll()
    obj("t1").Select(True)
    selection = ok("selection")
    expect(selection["count"] == 1 and "in sync" in selection["info"] and "editable" in selection["info"],
           str(selection))
    ok("set_selection_text", key="from bridge", value="İ")
    expect(obj("t1").Attributes.GetUserString("from bridge") == "İ")
    obj("t1").Select(True)
    expect("pending" in ok("selection")["info"])
    ok("pull")
    commit_all()
    ok("select_in_qgis", zoom=True)
    expect([f["name"] for f in link().qgis.layers["trees"].selectedFeatures()] == ["t1"])
    rows = {r["key"]: r for r in ok("attributes")["rows"]}
    expect(rows["from bridge"]["status"] == "active")
    preview = ok("attribute_preview", action="rename",
                 args={"attr_id": rows["from bridge"]["attr_id"], "new_key": "renamed"})
    expect(not preview["blocked"] and "Rename" in preview["text"])
    ok("attribute_apply", action="rename", args={"attr_id": rows["from bridge"]["attr_id"], "new_key": "renamed"})
    expect(obj("t1").Attributes.GetUserString("renamed") == "İ")
    path = os.path.join(WORK, "bridge.csv")
    ok("export", path=path, values=True)
    expect("renamed" in open(path, encoding="utf-8-sig").read())
    ok("live", on=True)
    expect(ok("state")["state"]["status"] == "live")
    ok("live", on=False)


def compiled_panel_against_the_bridge():
    """Loads the assembly only: Rhino's plug-in registration is not touched."""
    import clr
    import System
    from System.Reflection import Assembly, BindingFlags

    clr.AddReference("Eto")
    import Eto.Forms as forms
    from Rhino.UI import RhinoEtoApp

    plugin().panel_host.connect()
    from System.IO import File

    # from bytes: loading a file could make Rhino record it beside an installed copy
    assembly = Assembly.Load(File.ReadAllBytes(ctx["rhp"]))
    kind = assembly.GetType("RhinoQgis.RqPanel")
    expect(kind is not None, "panel type missing")
    expect(str(kind.GUID).lower() == __import__("rhino_inside_qgis.rhino_panel_host", fromlist=["x"]).PANEL_GUID)
    commands = sorted(t.Name for t in assembly.GetTypes()
                      if t.Name.startswith("RQ") and not t.IsAbstract)
    expected = ["RQDiagnostics", "RQImportShp", "RQLink", "RQPanel", "RQPause", "RQPull", "RQPush", "RQSelectInQgis",
                "RQUnlink", "RQZoomQgis"]
    expect(commands == expected, str(commands))
    arguments = System.Array[System.Object]([System.UInt32(doc().RuntimeSerialNumber)])
    panel = System.Activator.CreateInstance(kind, arguments)
    panel = getattr(panel, "__implementation__", panel)
    form = forms.Form()
    form.Content = panel
    form.Owner = RhinoEtoApp.MainWindow
    form.Show()
    flags = BindingFlags.NonPublic | BindingFlags.Instance

    def member(name):
        value = kind.GetField(name, flags).GetValue(panel)
        return getattr(value, "__implementation__", value)

    def invoke(name, *values):
        method = kind.GetMethod(name, flags)
        method.Invoke(panel, System.Array[System.Object](list(values)))

    wait(2.0)
    expect(member("_rhino").Text.startswith("Rhino: Running"), member("_rhino").Text)
    expect("bridge" in member("_link").Text, member("_link").Text)
    doc().Objects.UnselectAll()
    obj("t2").Select(True)
    ctx["shots"] = shoot(panel, form, kind)
    invoke("RefreshSelection")
    expect("1 object(s) selected" in member("_objectInfo").Text and "in sync" in member("_objectInfo").Text,
           member("_objectInfo").Text)
    shown = [str(item) for item in member("_values").Items]
    expect("name	t2" in shown, str(shown))
    member("_key").Text = "from panel"
    invoke("SetValue", "docked")
    expect(obj("t2").Attributes.GetUserString("from panel") == "docked")
    invoke("RefreshAttributes")
    listed = [str(item) for item in member("_attributes").Items]
    expect(any(t.startswith("renamed") for t in listed), str(listed))
    invoke("RefreshLayers")
    expect(any("QGIS::trees" in str(i) for i in member("_layerList").Items) and "EPSG:32635" in member("_layers").Text)

    # a conflict appears in the panel and can be resolved from it
    expect(control().pull() is not None)
    commit_all()
    item = link().qgis.layers["trees"]
    item.startEditing()
    item.changeAttributeValue(feature("t4").id(), item.fields().indexOf("height"), 111)
    commit_all()
    target = obj("t4")
    attributes = target.Attributes.Duplicate()
    attributes.SetUserString("height", "222")
    doc().Objects.ModifyAttributes(target, attributes, True)
    control().refresh_conflicts()
    wait(1.5)
    conflicts = [str(i) for i in member("_conflicts").Items]
    expect(len(conflicts) == 1 and "111" in conflicts[0] and "222" in conflicts[0], str(conflicts))
    member("_conflicts").SelectRow(0)
    invoke("Resolve", "rhino")
    wait(1.5)
    commit_all()
    expect(feature("t4")["height"] == 222 and member("_conflicts").Items.Count == 0)

    plugin().panel_host.disconnect()
    wait(1.5)
    expect("not started from QGIS" in member("_rhino").Text, member("_rhino").Text)
    plugin().panel_host.connect()
    wait(1.5)
    expect(member("_rhino").Text.startswith("Rhino: Running"))
    form.Close()
    return {"commands_in_assembly": commands}


def shoot(panel, form, kind):
    """A picture of every tab, to check the layout, and the buttons each offers."""
    import clr

    import System

    clr.AddReference("PresentationCore")
    clr.AddReference("PresentationFramework")
    clr.AddReference("WindowsBase")
    from System.IO import FileMode, FileStream
    from System.Windows.Media import PixelFormats
    from System.Windows.Media.Imaging import BitmapFrame, PngBitmapEncoder, RenderTargetBitmap
    import Eto.Drawing as drawing

    form.ClientSize = drawing.Size(380, 900)
    folder = os.path.join(os.environ["RQ_REPO"], "spikes", "results", "panel")
    os.makedirs(folder, exist_ok=True)
    names = ("link", "map", "objects", "layers", "problems")
    for number, name in enumerate(names):
        kind.GetMethod("ProbeTab").Invoke(panel, System.Array[System.Object]([System.Int32(number)]))
        wait(1.0)
        root = getattr(form.ControlObject, "__implementation__", form.ControlObject).Content
        root = getattr(root, "__implementation__", root)
        width, height = int(root.ActualWidth), int(root.ActualHeight)
        bitmap = RenderTargetBitmap(width, height, 96.0, 96.0, PixelFormats.Pbgra32)
        bitmap.Render(root)
        encoder = PngBitmapEncoder()
        encoder.Frames.Add(BitmapFrame.Create(bitmap))
        stream = FileStream(os.path.join(folder, f"panel_{name}.png"), FileMode.Create)
        encoder.Save(stream)
        stream.Close()
    buttons = [str(b) for b in kind.GetMethod("ProbeButtons").Invoke(panel, None)]
    for wanted in ("Go live", "Preview and place…", "Arcify selected polylines…", "Select in QGIS",
                   "Approve all", "Merge into…", "Move to this path", "Use QGIS", "Sync history"):
        expect(wanted in buttons, f"the panel lacks '{wanted}': {buttons}")
    kind.GetMethod("ProbeTab").Invoke(panel, System.Array[System.Object]([System.Int32(0)]))
    wait(0.5)
    return len(buttons)


STEPS = [install_start_and_check_tabs, layers_settings_and_layer_actions, issues_and_diagnostics,
         progress_and_cancel, bridge_with_real_applications, compiled_panel_against_the_bridge]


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
