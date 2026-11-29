"""M7 end-to-end: the live link driven by real QGIS signals and real Rhino events.

Run through spikes/m1_run_cycles.py with suite m7 and a NEW profile folder.
"""
import json
import os
import random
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
WORK = os.path.dirname(OUT)
ORIGIN = (500000.0, 4500000.0, 0.0)
report = {"load_passed": False, "quit_signal": False, "core_disposed": None, "steps": []}
ctx = {"latency": []}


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


def engine():
    return control().live


def doc():
    import Rhino

    return Rhino.RhinoDoc.ActiveDoc


def layer(table="trees"):
    return link().qgis.layers[table]


def objects(uuid=None):
    import Rhino

    found = list(doc().Objects.GetObjectList(Rhino.DocObjects.ObjectEnumeratorSettings()))
    if uuid is None:
        return found
    return [o for o in found if o.Attributes.GetUserString("rq_uuid") == uuid]


def one(uuid):
    found = objects(uuid)
    expect(len(found) == 1, f"{len(found)} Rhino objects for {uuid}")
    return found[0]


def feature(name, table="trees"):
    found = [f for f in layer(table).getFeatures() if f["name"] == name]
    expect(len(found) == 1, f"{table}/{name}: {len(found)} features")
    return found[0]


def uid(name, table="trees"):
    return str(feature(name, table)["rq_uuid"])


def by_uuid(uuid, table):
    return [f for f in layer(table).getFeatures() if str(f["rq_uuid"]) == uuid]


def wait(seconds):
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        QgsApplication.processEvents()
        time.sleep(0.01)


def settle(timeout=20.0, note=""):
    """Lets timers run until the live engine has nothing left; returns the seconds taken."""
    start = time.perf_counter()
    while time.perf_counter() - start < timeout:
        QgsApplication.processEvents()
        time.sleep(0.01)
        current = engine()
        expect(current is not None and current.running,
               f"{note}: live stopped: {control().state.link_summary}")
        if current.idle:
            return time.perf_counter() - start
    raise AssertionError(f"{note}: not idle after {timeout}s")


def no_duplicates():
    for table, item in link().qgis.layers.items():
        ids = [str(f["rq_uuid"]) for f in item.getFeatures()]
        expect(len(ids) == len(set(ids)), f"duplicate identities in {table}")
        expect(all(i not in ("", "NULL") for i in ids), f"feature without identity in {table}: {ids}")


def consistent(note=""):
    plan = link().preview()
    expect(plan.is_empty, f"{note}: sides differ: {plan.counts()} {[(c.kind, c.key) for c in plan.conflicts]}")
    link().qgis.take_issues()
    link().rhino.take_issues()
    no_duplicates()
    features = sum(item.featureCount() for item in link().qgis.layers.values())
    linked = {o.Attributes.GetUserString("rq_uuid") for o in objects()}
    expect(features == len(linked), f"{note}: {features} features but {len(linked)} linked Rhino objects")


def synced(note):
    seconds = settle(note=note)
    consistent(note)
    return seconds


def commit_all():
    for table, item in link().qgis.layers.items():
        if item.isEditable():
            expect(item.commitChanges(), f"{table}: {item.commitErrors()}")


def command(text, *select):
    import Rhino

    doc().Objects.UnselectAll()
    for obj in select:
        expect(obj.Select(True), "select failed")
    expect(Rhino.RhinoApp.RunScript(text, False), f"command failed: {text}")
    doc().Objects.UnselectAll()


def editing(table="trees"):
    item = layer(table)
    if not item.isEditable():
        item.startEditing()
    return item


def edit_step(item, work):
    item.beginEditCommand("user edit")
    result = work()
    item.endEditCommand()
    return result


def add_feature(name, wkt, table="trees"):
    item = editing(table)
    new = QgsFeature(item.fields())
    new.setGeometry(QgsGeometry.fromWkt(wkt))
    new["name"] = name
    edit_step(item, lambda: item.addFeature(new))


def set_value(name, key, value, table="trees"):
    item = editing(table)
    target = feature(name, table)
    edit_step(item, lambda: item.changeAttributeValue(target.id(), item.fields().indexOf(key), value))


def point(x, y, z=0):
    return f"MultiPointZ (({500000 + x} {4500000 + y} {z}))"


def set_rhino(uuid, key, value):
    obj = one(uuid)
    attributes = obj.Attributes.Duplicate()
    attributes.SetUserString(key, value)
    expect(doc().Objects.ModifyAttributes(obj, attributes, True))


def rhino_layer(table):
    import Rhino

    path = f"QGIS::{table}"
    index = doc().Layers.FindByFullPath(path, -1)
    if index >= 0:
        return index
    parent = doc().Layers.FindByFullPath("QGIS", -1)
    new = Rhino.DocObjects.Layer()
    new.Name = table
    new.ParentLayerId = doc().Layers[parent].Id
    return doc().Layers.Add(new)


def rhino_attributes(table, **text):
    import Rhino

    attributes = Rhino.DocObjects.ObjectAttributes()
    attributes.LayerIndex = rhino_layer(table)
    for key, value in text.items():
        attributes.SetUserString(key, value)
    return attributes


def only_new(before):
    return [o for o in objects() if str(o.Id) not in before]


def ids():
    return {str(o.Id) for o in objects()}


# ---- steps ------------------------------------------------------------------

def install_start_and_link():
    from pyplugin_installer import instance

    instance().installFromZipFile(ZIP)
    QgsProject.instance().setCrs(QgsCoordinateReferenceSystem("EPSG:32635"))
    expect(control().start_rhino(), str(control().state))
    import Rhino

    plugin().show_rhino_panel()
    doc().ModelUnitSystem = Rhino.UnitSystem.Meters
    source = QgsVectorLayer("Point?crs=EPSG:32635&field=name:string&field=height:integer", "trees", "memory")
    rows = []
    for index, name in enumerate(("oak", "pine", "elm", "ash", "fir", "yew", "bay", "fig")):
        new = QgsFeature(source.fields())
        new.setGeometry(QgsGeometry.fromWkt(f"Point ({500000 + index * 10} 4500000)"))
        new.setAttributes([name, index])
        rows.append(new)
    source.dataProvider().addFeatures(rows)
    QgsProject.instance().addMapLayer(source)
    ctx["path"] = os.path.join(WORK, f"live-{int(time.time())}.gpkg")
    expect(control().create_link(ctx["path"], QgsCoordinateReferenceSystem("EPSG:32635"), ORIGIN, [source],
                                 ["line", "polygon"], new_keys="add"), str(control().state.issues))


def go_live_with_an_initial_push():
    tab = plugin().dock.link_tab
    tab.toggle_live(confirmed=True)
    expect(control().state.link.value == "live" and tab.live_button.text() == "Pause", str(control().state))
    synced("initial")
    expect(len(objects()) == 8)
    commit_all()
    synced("after commit")


def qgis_edits_arrive_in_rhino():
    add_feature("new", point(100, 5))
    ctx["latency"].append(("qgis add", synced("qgis add")))
    created = one(uid("new"))
    item = editing()
    target = feature("new")
    edit_step(item, lambda: item.changeGeometry(target.id(), QgsGeometry.fromWkt(point(120, 6, 2))))
    ctx["latency"].append(("qgis move", synced("qgis move")))
    moved = one(uid("new"))
    expect(moved.Id == created.Id and abs(moved.Geometry.Location.X - 120) < 1e-6, "move or identity")
    set_value("new", "height", 42)
    ctx["latency"].append(("qgis attribute", synced("qgis attribute")))
    expect(one(uid("new")).Attributes.GetUserString("height") == "42")
    victim = uid("fig")
    item = editing()
    edit_step(item, lambda: item.deleteFeature(feature("fig").id()))
    ctx["latency"].append(("qgis delete", synced("qgis delete")))
    expect(not objects(victim))


def commit_keeps_identity():
    before = ids()
    uuid = uid("new")
    expect(feature("new").id() < 0, "expected an uncommitted feature id")
    commit_all()
    synced("after commit")
    expect(ids() == before and uid("new") == uuid and feature("new").id() > 0, "commit changed objects")


def rhino_commands_arrive_in_qgis():
    import Rhino.Geometry as rg

    oak = uid("oak")
    command("_-Move 0,0,0 0,7,0", one(oak))
    ctx["latency"].append(("rhino move", synced("rhino move")))
    expect(abs(feature("oak").geometry().vertexAt(0).y() - 4500007) < 1e-6)
    expect(layer().isModified(), "Rhino changes must wait in the edit buffer")
    set_rhino(oak, "height", "77")
    ctx["latency"].append(("rhino attribute", synced("rhino attribute")))
    expect(feature("oak")["height"] == 77)
    from System.Collections.Generic import List

    corners = List[rg.Point3d]()
    for corner in ((0, 50, 0), (10, 50, 0), (10, 60, 0)):
        corners.Add(rg.Point3d(*corner))
    doc().Objects.AddPolyline(corners, rhino_attributes("rhino_lines", name="drawn"))
    ctx["latency"].append(("rhino add", synced("rhino add")))
    expect(layer("rhino_lines").featureCount() == 1)
    command("_Delete", one(uid("pine")))
    ctx["latency"].append(("rhino delete", synced("rhino delete")))
    expect(not [f for f in layer().getFeatures() if f["name"] == "pine"])


def drawing_elsewhere_is_ignored():
    import Rhino.Geometry as rg

    object_id = doc().Objects.AddLine(rg.Point3d(0, 0, 0), rg.Point3d(1, 1, 0))
    expect(engine().idle, "an object outside the linked layers queued work")
    doc().Objects.Delete(object_id, True)
    settle()


def undo_in_both_applications():
    elm = uid("elm")
    start = one(elm).Geometry.Location.Y
    command("_-Move 0,0,0 0,30,0", one(elm))
    synced("before undo")
    command("_Undo")
    synced("rhino undo")
    expect(abs(one(elm).Geometry.Location.Y - start) < 1e-6)
    expect(abs(feature("elm").geometry().vertexAt(0).y() - 4500000 - start) < 1e-6, "QGIS did not follow undo")
    command("_Redo")
    synced("rhino redo")
    expect(abs(one(elm).Geometry.Location.Y - start - 30) < 1e-6)
    commit_all()
    synced("commit")
    set_value("ash", "height", 500)
    synced("before qgis undo")
    layer().undoStack().undo()
    synced("qgis undo")
    expect(one(uid("ash")).Attributes.GetUserString("height") == "3", "Rhino did not follow QGIS undo")
    deleted = uid("yew")
    item = editing()
    edit_step(item, lambda: item.deleteFeature(feature("yew").id()))
    synced("delete")
    layer().undoStack().undo()
    synced("undo delete")
    expect(len(objects(deleted)) == 1)
    commit_all()
    synced("commit after undo")


def copies_in_both_applications():
    fir = uid("fir")
    original = one(fir).Id
    command("_-Copy 0,0,0 0,200,0 _Enter", one(fir))
    synced("rhino copy")
    expect(one(fir).Id == original, "the original lost its identity")
    firs = [f for f in layer().getFeatures() if f["name"] == "fir"]
    expect(len(firs) == 2 and len({str(f["rq_uuid"]) for f in firs}) == 2)
    item = editing()
    source = feature("bay")
    copy = QgsFeature(item.fields())
    copy.setGeometry(QgsGeometry.fromWkt(point(300, 0)))
    copy.setAttributes(source.attributes())
    copy["fid"] = NULL
    copy["name"] = "bay copy"
    edit_step(item, lambda: item.addFeature(copy))
    synced("qgis copy")
    expect(uid("bay copy") != uid("bay") and len(objects(uid("bay"))) == 1)
    commit_all()
    synced("commit copies")


def explode_join_and_boolean():
    import Rhino.Geometry as rg

    drawn = str(next(layer("rhino_lines").getFeatures())["rq_uuid"])
    before = ids()
    command("_Explode", one(drawn))
    synced("explode")
    expect(layer("rhino_lines").featureCount() == 2, f"explode: {layer('rhino_lines').featureCount()}")
    pieces = only_new(before)
    command("_Join", *pieces)
    synced("join")
    expect(layer("rhino_lines").featureCount() == 1, f"join: {layer('rhino_lines').featureCount()}")
    for x in (0, 5):
        box = rg.Box(rg.BoundingBox(rg.Point3d(x, 100, 0), rg.Point3d(x + 10, 110, 5))).ToBrep()
        doc().Objects.AddBrep(box, rhino_attributes("rhino_polygons", name=f"box{x}"))
    synced("two boxes")
    solids = [o for o in objects() if isinstance(o.Geometry, rg.Brep)]
    command("_BooleanUnion", *solids)
    synced("boolean union")
    expect(layer("rhino_polygons").featureCount() == 1, f"union: {layer('rhino_polygons').featureCount()}")
    commit_all()
    synced("commit")


def native_shapes_follow_and_proxy_edits_are_restored():
    import Rhino.Geometry as rg

    mesh = rg.Mesh.CreateFromBox(rg.BoundingBox(rg.Point3d(40, 100, 0), rg.Point3d(44, 104, 4)), 1, 1, 1)
    subd = rg.SubD.CreateFromMesh(mesh)
    doc().Objects.AddSubD(subd, rhino_attributes("rhino_polygons", name="blob"))
    synced("subd")
    blob = uid("blob", "rhino_polygons")
    x = feature("blob", "rhino_polygons").geometry().boundingBox().xMinimum()
    command("_-Move 0,0,0 20,0,0", one(blob))
    synced("move subd")
    expect(abs(feature("blob", "rhino_polygons").geometry().boundingBox().xMinimum() - x - 20) < 0.05)
    item = editing("rhino_polygons")
    target = feature("blob", "rhino_polygons")
    shape_before = target.geometry().asWkt(6)
    moved = QgsGeometry(target.geometry())
    moved.translate(100, 0)
    edit_step(item, lambda: item.changeGeometry(target.id(), moved))
    synced("proxy edit")
    expect(feature("blob", "rhino_polygons").geometry().asWkt(6) == shape_before, "proxy not restored")
    expect(any(i.code == "I_PROXY_RESTORED" for i in control().state.issues))
    commit_all()
    synced("commit")


def selection_follows_both_ways():
    oak, ash = uid("oak"), uid("ash")
    layer().selectByIds([feature("oak").id(), feature("ash").id()])
    settle(note="select in qgis")
    chosen = {o.Attributes.GetUserString("rq_uuid") for o in doc().Objects.GetSelectedObjects(False, False)}
    expect(chosen == {oak, ash}, str(chosen))
    doc().Objects.UnselectAll()
    one(uid("elm")).Select(True)
    doc().Views.Redraw()
    settle(note="select in rhino")
    expect([f["name"] for f in layer().selectedFeatures()] == ["elm"], str([f["name"] for f in layer().selectedFeatures()]))
    plugin().dock.link_tab.selection_box.setChecked(False)
    doc().Objects.UnselectAll()
    wait(0.6)
    expect(layer().selectedFeatureCount() == 1, "selection sync is off")
    plugin().dock.link_tab.selection_box.setChecked(True)
    layer().removeSelection()
    settle()


def pause_and_resume():
    tab = plugin().dock.link_tab
    tab.toggle_live()
    expect(control().state.link.value == "paused")
    set_value("oak", "height", 5)
    command("_-Move 0,0,0 0,1,0", one(uid("elm")))
    wait(1.0)
    expect(one(uid("oak")).Attributes.GetUserString("height") != "5", "synced while paused")
    tab.toggle_live(confirmed=True)
    synced("resume")
    expect(one(uid("oak")).Attributes.GetUserString("height") == "5")
    commit_all()
    synced("commit")


def rollback_pauses():
    oak = uid("oak")
    command("_-Move 0,0,0 0,3,0", one(oak))
    synced("move")
    y = one(oak).Geometry.Location.Y
    expect(layer().rollBack())
    wait(1.0)
    expect(control().state.link.value == "paused" and "discarded" in control().state.link_summary,
           str(control().state.link_summary))
    expect(abs(one(oak).Geometry.Location.Y - y) < 1e-6, "rollback was pushed into Rhino")
    expect(control().pull() is not None)
    control().set_live(True)
    synced("after pull")
    commit_all()
    synced("commit")


def conflicts_are_listed_and_resolved():
    tab = plugin().dock.link_tab

    def make(name, qgis_value, rhino_value):
        control().set_live(False)
        set_value(name, "height", qgis_value)
        commit_all()
        set_rhino(uid(name), "height", str(rhino_value))
        control().set_live(True)
        settle(note="conflict")
        expect(len(control().state.conflicts) == 1 and tab.conflict_list.count() == 1,
               str(control().state.conflicts))
        expect(str(qgis_value) in tab.conflict_list.item(0).text() and str(rhino_value) in tab.conflict_list.item(0).text())
        expect(feature(name)["height"] == qgis_value and one(uid(name)).Attributes.GetUserString("height")
               == str(rhino_value), "a conflicted value was changed")

    make("oak", 11, 22)
    tab.conflict_list.item(0).setSelected(True)
    tab.conflict_buttons["rhino"].click()
    commit_all()
    synced("use rhino")
    expect(feature("oak")["height"] == 22 and tab.conflict_list.count() == 0)
    make("ash", 33, 44)
    plugin().rhino_panel.conflict_page.list.SelectedIndex = 0
    plugin().rhino_panel.conflict_page.resolve("qgis")
    commit_all()
    synced("use qgis from Rhino")
    expect(one(uid("ash")).Attributes.GetUserString("height") == "33")
    make("elm", 55, 66)
    count = layer().featureCount()
    tab.conflict_list.item(0).setSelected(True)
    tab.conflict_buttons["both"].click()
    settle(note="keep both")
    commit_all()
    synced("keep both")
    values = sorted(f["height"] for f in layer().getFeatures() if f["name"] == "elm")
    expect(values == [55, 66] and layer().featureCount() == count + 1, str(values))


def one_way_mode():
    control().set_live(True, "to_rhino")
    set_value("oak", "height", 90)
    set_rhino(uid("ash"), "height", "91")
    settle(note="one way")
    expect(one(uid("oak")).Attributes.GetUserString("height") == "90" and feature("ash")["height"] != 91)
    control().set_live(True, "both")
    control().live.on_event(__import__("rhino_inside_qgis.core.model", fromlist=["x"]).ChangeEvent(
        __import__("rhino_inside_qgis.core.model", fromlist=["x"]).SideName.RHINO,
        __import__("rhino_inside_qgis.core.model", fromlist=["x"]).ChangeKind.RESCAN, "", 0))
    synced("both again")
    commit_all()
    synced("commit")


def mass_delete_pauses_the_link():
    count = sum(item.featureCount() for item in link().qgis.layers.values())
    doc().Objects.UnselectAll()
    for obj in objects():
        doc().Objects.Delete(obj, True)
    wait(1.5)
    expect(control().state.link.value == "paused" and "deleted" in control().state.link_summary,
           control().state.link_summary)
    expect(sum(item.featureCount() for item in link().qgis.layers.values()) == count, "deleted without asking")
    control().close_link()
    command("_Undo") if False else None
    import sqlite3
    from contextlib import closing

    with closing(sqlite3.connect(ctx["path"])) as db, db:
        db.execute("delete from rq_baseline")  # rebuild Rhino from the stored geometry
    expect(control().open_link(ctx["path"]), str(control().state.issues[-3:]))
    expect(control().push() is not None)
    commit_all()
    consistent("rebuilt")


def reopen_creates_nothing():
    control().close_link()
    before = ids()
    expect(control().open_link(ctx["path"]), str(control().state.issues[-3:]))
    expect(link().preview().is_empty, str(link().preview().counts()))
    control().set_live(True)
    synced("reopened")
    expect(ids() == before, "reopening changed Rhino objects")


def thousand_random_operations():
    import Rhino.Geometry as rg

    rng = random.Random(11)
    names = [f"soak{i}" for i in range(40)]
    for index, name in enumerate(names):
        add_feature(name, point(index * 3, 400))
    synced("soak setup")
    commit_all()
    synced("soak setup committed")
    alive = {name: uid(name) for name in names}
    history = {}
    earlier = [str(f["name"]) for f in layer().getFeatures() if not str(f["name"]).startswith("soak")]

    def own_names():
        names_now = [str(f["name"]) for f in layer().getFeatures()]
        for name in earlier:  # objects left by earlier steps are not part of this test
            names_now.remove(name)
        return names_now
    done, counter, batches, started = 0, 0, 0, time.perf_counter()
    while done < 1000:
        touched, deleted = set(), 0
        for _ in range(rng.randint(2, 8)):
            free = sorted(set(alive) - touched)
            side = rng.choice(("qgis", "rhino"))
            kind = rng.choice(("add", "move", "move", "value", "value", "delete"))
            if kind == "delete" and (deleted or len(alive) < 25):
                kind = "move"
            counter += 1
            if kind == "add" or not free:
                name = f"r{counter}"
                if side == "qgis":
                    add_feature(name, point(rng.randint(0, 500), 400 + rng.randint(1, 99)))
                    alive[name] = None
                else:
                    doc().Objects.AddPoint(rg.Point3d(rng.randint(0, 500), 400 + rng.randint(1, 99), 0),
                                           rhino_attributes("rhino_lines" if False else "trees", name=name))
                    alive[name] = None
            else:
                name = rng.choice(free)
                if alive[name] is None:
                    alive[name] = uid(name)
                if side == "qgis":
                    item = editing()
                    target = feature(name)
                    if kind == "move":
                        edit_step(item, lambda: item.changeGeometry(
                            target.id(), QgsGeometry.fromWkt(point(counter % 500, 500 + counter % 97))))
                    elif kind == "value":
                        set_value(name, "height", counter)
                    else:
                        edit_step(item, lambda: item.deleteFeature(target.id()))
                else:
                    obj = one(alive[name])
                    if kind == "move":
                        doc().Objects.Transform(obj, rg.Transform.Translation(0.5 + counter % 7, 0.25, 0), True)
                    elif kind == "value":
                        set_rhino(alive[name], "height", str(counter))
                    else:
                        doc().Objects.Delete(obj, True)
                if kind == "delete":
                    del alive[name]
                    deleted += 1
            history.setdefault(name, []).append((batches, side, kind))
            touched.add(name)
            done += 1
        settle(note=f"soak batch {batches}")
        shown = own_names()
        wrong = sorted(set(shown) ^ set(alive)) + sorted({n for n in shown if shown.count(n) > 1})
        expect(not wrong, f"batch {batches}: wrong={wrong} history={ {n: history.get(n) for n in wrong[:3]} }")
        batches += 1
        if rng.random() < 0.15:
            commit_all()
            settle(note="soak commit")
        if batches % 25 == 0:
            consistent(f"soak after {done}")
            report["steps"][-1]["progress"] = done
            save()
    commit_all()
    synced("soak end")
    present = own_names()
    extra = sorted(n for n in present if n not in alive)
    repeated = sorted({n for n in present if present.count(n) > 1})
    missing = sorted(set(alive) - set(present))
    expect(sorted(present) == sorted(alive),
           f"{len(present)} features, expected {len(alive)}; extra={extra} repeated={repeated} "
           f"missing={missing} history={ {n: history.get(n) for n in (extra + repeated)[:4]} }")
    return {"operations": done, "batches": batches, "seconds": round(time.perf_counter() - started),
            "objects_at_end": len(objects())}


def latency_with_ten_thousand_objects():
    import Rhino.Geometry as rg

    control().close_link()
    for obj in objects():
        doc().Objects.Delete(obj, True)
    for item in list(QgsProject.instance().mapLayers().values()):
        if item.isEditable():
            item.rollBack()
    QgsProject.instance().removeAllMapLayers()
    source = QgsVectorLayer("Point?crs=EPSG:32635&field=name:string&field=height:integer", "trees", "memory")
    rows = []
    for index in range(10000):
        new = QgsFeature(source.fields())
        new.setGeometry(QgsGeometry.fromWkt(f"Point ({500000 + index % 100} {4500000 + index // 100})"))
        new.setAttributes([f"p{index}", index])
        rows.append(new)
    source.dataProvider().addFeatures(rows)
    QgsProject.instance().addMapLayer(source)
    path = os.path.join(WORK, f"large-{int(time.time())}.gpkg")
    expect(control().create_link(path, QgsCoordinateReferenceSystem("EPSG:32635"), ORIGIN, [source], [],
                                 new_keys="add"), str(control().state.issues[-3:]))
    expect(control().push() is not None)
    commit_all()
    control().set_live(True)
    settle(timeout=60, note="large initial")
    timing = {}
    for label, side in (("qgis_scan_s", link().qgis), ("rhino_scan_s", link().rhino)):
        began = time.perf_counter()
        side.snapshot(set())
        timing[label] = round(time.perf_counter() - began, 2)
    set_value("p500", "height", 123456)
    timing["qgis_edit_s"] = round(settle(timeout=60), 2)
    uuid = uid("p500")
    expect(one(uuid).Attributes.GetUserString("height") == "123456")
    doc().Objects.Transform(one(uuid), rg.Transform.Translation(0, 0, 5), True)
    timing["rhino_edit_s"] = round(settle(timeout=60), 2)
    expect(abs(feature("p500").geometry().vertexAt(0).z() - 5) < 1e-6)
    return timing


def latency_summary():
    worst = max(seconds for _, seconds in ctx["latency"])
    expect(worst < 1.0, f"R-60 missed: {ctx['latency']}")
    return {"worst_small_link_s": round(worst, 2),
            "all": {name: round(seconds, 2) for name, seconds in ctx["latency"]}}


def unload_while_live():
    qgis.utils.unloadPlugin(NAME)
    wait(0.5)
    doc().Objects.AddPoint(__import__("Rhino").Geometry.Point3d(1, 1, 1))
    expect(qgis.utils.loadPlugin(NAME) and qgis.utils.startPlugin(NAME))
    expect(control().state.is_running and control().link is None)


STEPS = [install_start_and_link, go_live_with_an_initial_push, qgis_edits_arrive_in_rhino, commit_keeps_identity,
         rhino_commands_arrive_in_qgis, drawing_elsewhere_is_ignored, undo_in_both_applications,
         copies_in_both_applications, explode_join_and_boolean, native_shapes_follow_and_proxy_edits_are_restored,
         selection_follows_both_ways, pause_and_resume, rollback_pauses, conflicts_are_listed_and_resolved,
         one_way_mode, mass_delete_pauses_the_link, reopen_creates_nothing, thousand_random_operations,
         latency_summary, latency_with_ten_thousand_objects, unload_while_live]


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
    QTimer.singleShot(300, lambda: run_step(index + 1 if entry["ok"] else len(STEPS)))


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
