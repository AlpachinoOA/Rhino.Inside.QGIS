"""Shared helpers for the later end-to-end suites. Suites run this file with exec():

    exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())
    ...
    run(STEPS)
"""
import json
import os
import sys
import time
import traceback

from qgis.core import (NULL, QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsProject,
                       QgsVectorLayer)
from qgis.PyQt.QtCore import QTimer
from qgis.utils import iface
import qgis.utils

NAME = "rhino_inside_qgis"
OUT = os.environ["RQ_CYCLE_OUT"]
ZIP = os.environ["RQ_ZIP"]
REPO = os.environ["RQ_REPO"]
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


def doc():
    import Rhino

    return Rhino.RhinoDoc.ActiveDoc


def objects(**user_text):
    import Rhino

    found = list(doc().Objects.GetObjectList(Rhino.DocObjects.ObjectEnumeratorSettings()))
    return [o for o in found if all(o.Attributes.GetUserString(k) == v for k, v in user_text.items())]


def one(**user_text):
    found = objects(**user_text)
    expect(len(found) == 1, f"{user_text}: {len(found)} Rhino objects")
    return found[0]


def layer(table):
    return link().qgis.layers[table]


def features(table=None):
    tables = [table] if table else list(link().qgis.layers)
    return [(t, f) for t in tables for f in link().qgis.layers[t].getFeatures()]


def feature_by(field, value):
    found = [(t, f) for t, f in features()
             if link().qgis.layers[t].fields().indexOf(field) >= 0 and f[field] == value]
    expect(len(found) == 1, f"{field}={value}: {len(found)} features in {[t for t, _ in found]}")
    return found[0]


def set_text(obj, **values):
    attributes = obj.Attributes.Duplicate()
    for key, value in values.items():
        if value is None:
            attributes.DeleteUserString(key)
        else:
            attributes.SetUserString(key, value)
    expect(doc().Objects.ModifyAttributes(obj, attributes, True), "modify failed")


def wait(seconds):
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        QgsApplication.processEvents()
        time.sleep(0.01)


def commit_all():
    for item in link().qgis.all_layers():
        table = item.name()
        if item.isEditable():
            expect(item.commitChanges(), f"{table}: {item.commitErrors()}")


def transfer(method, confirmed=False):
    result = getattr(control(), method)(confirmed)
    expect(result is not None, f"{method} failed: {control().state.issues[-3:]}")
    return result


def problems(result):
    return [i for i in result.issues if i.severity.value != "info"]


def settled(note=""):
    plan = control().preview()
    expect(plan is not None and plan.is_empty,
           f"{note} not settled: {plan.counts() if plan else control().state.issues[-3:]} "
           f"{[(c.kind, c.key) for c in plan.conflicts] if plan else ''} "
           f"{[(a.operation.uuid[:8], dict(a.operation.attribute_changes)) for a in plan.actions][:6] if plan else ''}")


def memory_layer(name, definition, rows):
    """``rows``: (wkt in map coordinates relative to the origin already applied, attributes)."""
    source = QgsVectorLayer(definition, name, "memory")
    added = []
    for wkt, values in rows:
        new = QgsFeature(source.fields())
        new.setGeometry(QgsGeometry.fromWkt(wkt))
        new.setAttributes(values)
        added.append(new)
    expect(source.dataProvider().addFeatures(added)[0], name)
    QgsProject.instance().addMapLayer(source)
    return source


def clear_rhino():
    doc().Objects.UnselectAll()
    for obj in objects():
        doc().Objects.Delete(obj, True)


def new_link(label, sources=(), rhino_layers=("point", "line", "polygon"), **options):
    control().close_link()
    clear_rhino()
    keep = {s.id() for s in sources}
    for item in list(QgsProject.instance().mapLayers().values()):
        if item.isEditable():
            item.rollBack()
        if item.id() not in keep:
            QgsProject.instance().removeMapLayer(item.id())
    path = os.path.join(WORK, f"{label}-{time.time_ns()}.gpkg")
    options.setdefault("new_keys", "add")
    expect(control().create_link(path, QgsCoordinateReferenceSystem("EPSG:32635"), ORIGIN, list(sources),
                                 list(rhino_layers), **options), str(control().state.issues[-3:]))
    ctx["path"] = path
    return path


def rhino_layer(path):
    import Rhino

    index = doc().Layers.FindByFullPath(path, -1)
    if index >= 0:
        return index
    parent, current = None, ""
    for name in path.split("::"):
        current = f"{current}::{name}" if current else name
        index = doc().Layers.FindByFullPath(current, -1)
        if index < 0:
            new = Rhino.DocObjects.Layer()
            new.Name = name
            if parent is not None:
                new.ParentLayerId = parent
            index = doc().Layers.Add(new)
        parent = doc().Layers[index].Id
    return index


def attributes_on(path, **text):
    import Rhino

    result = Rhino.DocObjects.ObjectAttributes()
    result.LayerIndex = rhino_layer(path)
    for key, value in text.items():
        result.SetUserString(key, value)
    return result


def install_and_start():
    from pyplugin_installer import instance

    instance().installFromZipFile(ZIP)
    QgsProject.instance().setCrs(QgsCoordinateReferenceSystem("EPSG:32635"))
    expect(control().start_rhino(), str(control().state))
    import Rhino

    doc().ModelUnitSystem = Rhino.UnitSystem.Meters


def run(steps):
    def run_step(index):
        if index >= len(steps):
            report["load_passed"] = len(report["steps"]) == len(steps) and all(s["ok"] for s in report["steps"])
            finish()
            return
        func = steps[index]
        entry = {"name": func.__name__.replace("_", " "), "ok": False, "state": "running"}
        report["steps"].append(entry)
        save()
        began = time.perf_counter()
        try:
            entry["detail"] = func()
            entry["ok"] = True
        except BaseException:
            entry["error"] = traceback.format_exc()
            if NAME in qgis.utils.plugins and control().state.issues:
                entry["error"] += "\nissues: " + "; ".join(i.message for i in control().state.issues[-4:])
        entry["state"] = "done"
        entry["seconds"] = round(time.perf_counter() - began, 1)
        print(f"[step] {entry['name']}: {entry['seconds']}s", flush=True)
        save()
        QTimer.singleShot(500, lambda: run_step(index + 1 if entry["ok"] else len(steps)))

    def finish():
        import faulthandler

        # if QGIS does not finish quitting, this says where it is stuck
        hang = open(os.path.join(REPO, "spikes", "hang.txt"), "w")
        faulthandler.dump_traceback_later(30, repeat=True, file=hang)
        began = time.perf_counter()

        def mark(label):
            report.setdefault("closing", {})[label] = round(time.perf_counter() - began, 1)
            save()

        try:
            if "Grasshopper" in sys.modules:
                import Grasshopper

                for document in Grasshopper.Instances.DocumentServer:
                    document.IsModified = False
            if "Rhino" in sys.modules:
                doc().Modified = False
            if NAME in qgis.utils.plugins:
                control().close_link()
            mark("link closed")
            for item in QgsProject.instance().mapLayers().values():
                if isinstance(item, QgsVectorLayer) and item.isEditable():
                    item.rollBack()
            QgsProject.instance().removeAllMapLayers()
            QgsProject.instance().setDirty(False)
            mark("layers removed")
        except Exception:
            report["cleanup_error"] = traceback.format_exc()

        def on_quit():
            report["quit_signal"] = True
            mark("quit signal")
            runtime = getattr(sys, "_rhino_inside_qgis_runtime", None)
            report["core_disposed"] = runtime is None or runtime.get("core") is None
            save()

        QgsApplication.instance().aboutToQuit.connect(on_quit)
        save()
        QTimer.singleShot(1500, iface.actionExit().trigger)

    QTimer.singleShot(3000, lambda: run_step(0))
