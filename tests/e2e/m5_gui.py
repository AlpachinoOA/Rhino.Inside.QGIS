"""M5 end-to-end: geometry fidelity Rhino -> GeoPackage -> empty Rhino, proxies and limits.

Run through spikes/m1_run_cycles.py with suite m5 and a NEW profile folder.
"""
import json
import os
import sqlite3
import sys
import time
import traceback
from contextlib import closing

from qgis.core import QgsApplication, QgsCoordinateReferenceSystem, QgsGeometry, QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QTimer
from qgis.utils import iface
import qgis.utils

NAME = "rhino_inside_qgis"
OUT = os.environ["RQ_CYCLE_OUT"]
ZIP = os.environ["RQ_ZIP"]
WORK = os.path.dirname(OUT)
ORIGIN = (500000.0, 4500000.0, 0.0)
report = {"load_passed": False, "quit_signal": False, "core_disposed": None, "steps": []}
ctx = {}
LAYER_OF = {"point": "points", "line": "lines", "polygon": "polygons"}
# name -> proxy family
EXPECTED = {
    "point": "point", "pointcloud": "point", "textdot": "point", "text": "point",
    "line": "line", "arc": "line", "circle": "line", "ellipse": "line", "nurbs": "line", "polycurve": "line",
    "surface_brep": "polygon", "sphere_brep": "polygon", "capped_cylinder": "polygon", "trimmed_brep": "polygon",
    "extrusion": "polygon", "mesh_box": "polygon", "mesh_quad_tri": "polygon", "subd": "polygon",
    "subd_creased": "polygon", "hatch": "polygon",
}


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


def by_name(name):
    found = [o for o in objects() if o.Attributes.GetUserString("fixture") == name]
    expect(len(found) == 1, f"{name}: {len(found)} Rhino objects")
    return found[0]


def clear_rhino():
    import Rhino

    for obj in list(doc().Objects.GetObjectList(Rhino.DocObjects.ObjectEnumeratorSettings())):
        doc().Objects.Delete(obj, True)


def features():
    found = {}
    for table, layer in link().qgis.layers.items():
        for item in layer.getFeatures():
            if "fixture" in layer.fields().names():
                found.setdefault(str(item["fixture"]), []).append((layer, item))
    return found


def one_feature(name):
    found = features().get(name, [])
    expect(len(found) == 1, f"{name}: {len(found)} features")
    return found[0]


def commit_all():
    for table, layer in link().qgis.layers.items():
        if layer.isEditable():
            expect(layer.commitChanges(), f"{table}: {layer.commitErrors()}")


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
           f"{[(c.kind, c.key) for c in plan.conflicts] if plan else ''}")


def facts(g):
    import Rhino.Geometry as rg

    box = g.GetBoundingBox(True)
    out = {"type": g.GetType().Name, "valid": bool(g.IsValid),
           "bbox": [round(v, 3) for p in (box.Min, box.Max) for v in (p.X, p.Y, p.Z)]}
    if isinstance(g, rg.Brep):
        out.update(faces=g.Faces.Count, edges=g.Edges.Count, vertices=g.Vertices.Count, solid=bool(g.IsSolid))
    if isinstance(g, rg.Mesh):
        out.update(faces=g.Faces.Count, vertices=g.Vertices.Count, quads=g.Faces.QuadCount)
    if isinstance(g, rg.SubD):
        out.update(faces=g.Faces.Count, edges=g.Edges.Count, vertices=g.Vertices.Count,
                   creases=sum(1 for e in g.Edges if str(e.Tag).startswith("Crease")))
    if isinstance(g, rg.Curve):
        out.update(length=round(g.GetLength(), 4), degree=g.Degree)
    if isinstance(g, rg.PointCloud):
        out.update(count=g.Count)
    return out


def load_fixtures():
    """The geometry set proven in tests/e2e/m5_fixtures.py, defined once there."""
    import Rhino.Geometry as rg
    from System.Collections.Generic import List

    source = open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "m5_fixtures.py"), encoding="utf-8").read()
    body = source[source.index("def points("):source.index("def facts(")]
    scope = {"rg": rg, "List": List}
    exec(body, scope)
    return scope["fixtures"]()


def rhino_layer(path):
    import Rhino

    index = doc().Layers.FindByFullPath(path, -1)
    if index >= 0:
        return index
    parent = doc().Layers.FindByFullPath("QGIS", -1)
    if parent < 0:
        root = Rhino.DocObjects.Layer()
        root.Name = "QGIS"
        parent = doc().Layers.Add(root)
    layer = Rhino.DocObjects.Layer()
    layer.Name = path.split("::")[1]
    layer.ParentLayerId = doc().Layers[parent].Id
    return doc().Layers.Add(layer)


def add_object(name, geometry, family, offset=0.0):
    import Rhino
    import Rhino.Geometry as rg

    attributes = Rhino.DocObjects.ObjectAttributes()
    attributes.LayerIndex = rhino_layer(f"QGIS::rhino_{LAYER_OF[family]}")
    attributes.SetUserString("fixture", name)
    copy = geometry.Duplicate()
    copy.Translate(rg.Vector3d(offset, 0, 0))
    object_id = doc().Objects.Add(copy, attributes)
    expect(str(object_id) != "00000000-0000-0000-0000-000000000000", f"could not add {name}")
    return object_id


def new_link(label, **display):
    control().close_link()
    clear_rhino()
    QgsProject.instance().removeAllMapLayers()
    path = os.path.join(WORK, f"{label}-{int(time.time())}.gpkg")
    expect(control().create_link(path, QgsCoordinateReferenceSystem("EPSG:32635"), ORIGIN, [],
                                 ["point", "line", "polygon"], new_keys="add", **display),
           str(control().state.issues[-3:]))
    return path


# ---- steps ------------------------------------------------------------------

def install_and_start():
    from pyplugin_installer import instance

    instance().installFromZipFile(ZIP)
    QgsProject.instance().setCrs(QgsCoordinateReferenceSystem("EPSG:32635"))
    expect(control().start_rhino(), str(control().state))
    import Rhino

    doc().ModelUnitSystem = Rhino.UnitSystem.Meters


def pull_every_type():
    ctx["path"] = new_link("fidelity")
    shapes = load_fixtures()
    expect(set(shapes) == set(EXPECTED), f"fixture list changed: {set(shapes) ^ set(EXPECTED)}")
    for index, (name, geometry) in enumerate(shapes.items()):
        if name == "subd" or name == "nurbs":
            geometry.SetUserString("geometry_key", "on geometry İ")
        # every second object sits 5 km from the link origin
        add_object(name, geometry, EXPECTED[name], offset=index * 100.0 + (5000.0 if index % 2 else 0.0))
    ctx["originals"] = {n: facts(by_name(n).Geometry) for n in EXPECTED}
    from rhino_inside_qgis.rhino_adapter.native import change_hash

    ctx["hashes"] = {n: change_hash(by_name(n).Geometry, doc().ModelAbsoluteTolerance) for n in EXPECTED}
    result = transfer("pull")
    expect(result.applied == len(EXPECTED) and not problems(result), f"{result.applied} {problems(result)[:5]}")
    commit_all()
    settled("after pulling every type")
    found = features()
    wrong = {}
    for name, family in EXPECTED.items():
        layer, item = one_feature(name)
        if layer.name() != f"rhino_{LAYER_OF[family]}" or item.geometry().isEmpty():
            wrong[name] = layer.name()
    expect(not wrong, f"wrong layers or empty proxies: {wrong}")
    stored = sum(1 for name in found if not one_feature(name)[1]["rq_payload"] in (None,)
                 and bytes(one_feature(name)[1]["rq_payload"] or b""))
    return {"features": len(found), "with_native_payload": stored, "gpkg_kb": os.path.getsize(ctx["path"]) // 1024}


def untouched_after_redraw_and_reopen():
    import Rhino

    doc().Views.Redraw()
    for obj in objects():
        obj.CreateMeshes(Rhino.Geometry.MeshType.Render, Rhino.Geometry.MeshingParameters.Default, True)
    settled("after meshing")
    control().close_link()
    expect(control().open_link(ctx["path"]), str(control().state.issues[-3:]))
    settled("after reopening")


def qgis_attribute_edit_keeps_payload():
    layer, item = one_feature("trimmed_brep")
    before = bytes(item["rq_payload"])
    layer.startEditing()
    layer.changeAttributeValue(item.id(), layer.fields().indexOf("fixture"), "trimmed_brep")
    from qgis.core import QgsField
    from qgis.PyQt.QtCore import QVariant

    layer.addAttribute(QgsField("owner", QVariant.String))
    item = one_feature("trimmed_brep")[1]
    layer.changeAttributeValue(item.id(), layer.fields().indexOf("owner"), "studio")
    result = transfer("push")
    expect(not problems(result), str(problems(result)))
    commit_all()
    expect(bytes(one_feature("trimmed_brep")[1]["rq_payload"]) == before, "payload changed")
    expect(by_name("trimmed_brep").Attributes.GetUserString("owner") == "studio")
    expect(facts(by_name("trimmed_brep").Geometry) == ctx["originals"]["trimmed_brep"])
    settled("after attribute edit")


def rebuild_into_an_empty_rhino_model():
    """Remove the sync history, so the GeoPackage is the only source."""
    control().close_link()
    clear_rhino()
    with closing(sqlite3.connect(ctx["path"])) as db, db:
        db.execute("delete from rq_baseline")
    expect(control().open_link(ctx["path"]), str(control().state.issues[-3:]))
    result = transfer("push")
    expect(result.applied == len(EXPECTED) and not problems(result), f"{result.applied} {problems(result)[:5]}")
    commit_all()
    from rhino_inside_qgis.rhino_adapter.native import change_hash

    wrong = {}
    for name in EXPECTED:
        geometry = by_name(name).Geometry
        got = facts(geometry)
        same_hash = change_hash(geometry, doc().ModelAbsoluteTolerance) == ctx["hashes"][name]
        # editable (class A) shapes are rebuilt from the QGIS geometry; points and lines must still match
        if got != ctx["originals"][name] or not same_hash:
            wrong[name] = {"before": ctx["originals"][name], "after": got, "same_hash": same_hash}
    expect(not wrong, f"fidelity failures: {json.dumps(wrong)[:1500]}")
    import Rhino

    for name in ("sphere_brep", "capped_cylinder", "trimmed_brep"):
        rebuilt = by_name(name)
        rebuilt.CreateMeshes(Rhino.Geometry.MeshType.Render, Rhino.Geometry.MeshingParameters.Default, False)
        vertices = sum(m.Vertices.Count for m in rebuilt.GetMeshes(Rhino.Geometry.MeshType.Render))
        expect(vertices > 0, f"{name} has no display mesh after rebuilding")
    for name in ("subd", "nurbs"):
        expect(by_name(name).Geometry.GetUserString("geometry_key") == "on geometry İ", f"{name}: geometry user text")
    settled("after rebuild")
    return {"rebuilt_identically": len(EXPECTED)}


def edit_native_shapes_in_rhino():
    import Rhino.Geometry as rg

    moved = ["subd_creased", "trimmed_brep", "mesh_quad_tri", "nurbs", "extrusion", "pointcloud"]
    before = {n: one_feature(n)[1].geometry().boundingBox().xMinimum() for n in moved}
    payloads = {n: bytes(one_feature(n)[1]["rq_payload"]) for n in moved}
    for name in moved:
        obj = by_name(name)
        original_id = obj.Id
        doc().Objects.Transform(obj, rg.Transform.Translation(2.0, 0, 0), True)
        expect(by_name(name).Id == original_id)
    result = transfer("pull")
    expect(result.applied == len(moved) and not problems(result), f"{result.applied} {problems(result)}")
    commit_all()
    for name in moved:
        shift = one_feature(name)[1].geometry().boundingBox().xMinimum() - before[name]
        expect(abs(shift - 2.0) < 0.05, f"{name}: proxy moved {shift}")
        expect(bytes(one_feature(name)[1]["rq_payload"]) != payloads[name], f"{name}: payload not updated")
    settled("after native edits")


def qgis_shape_edit_of_a_solid_is_refused_and_restored():
    layer, item = one_feature("sphere_brep")
    proxy_before = item.geometry().asWkt(6)
    native_before = facts(by_name("sphere_brep").Geometry)
    layer.startEditing()
    shifted = QgsGeometry(item.geometry())
    shifted.translate(25, 25)
    layer.changeGeometry(item.id(), shifted)
    plan = control().preview()
    expect(not plan.actions, f"a QGIS proxy edit must not be sent: {plan.counts()}")
    result = transfer("push")
    codes = {i.code for i in result.issues}
    expect("I_PROXY_RESTORED" in codes, str(codes))
    expect(facts(by_name("sphere_brep").Geometry) == native_before, "Rhino solid changed")
    expect(one_feature("sphere_brep")[1].geometry().asWkt(6) == proxy_before, "proxy not restored")
    commit_all()
    settled("after refusing the proxy edit")


def copies_of_native_objects():
    import Rhino

    doc().Objects.UnselectAll()
    for name in ("subd", "capped_cylinder"):
        by_name(name).Select(True)
    expect(Rhino.RhinoApp.RunScript("_-Copy 0,0,0 0,500,0 _Enter", False))
    doc().Objects.UnselectAll()
    result = transfer("pull")
    expect(result.applied == 2 and not problems(result), str(result))
    commit_all()
    for name in ("subd", "capped_cylinder"):
        found = features()[name]
        expect(len(found) == 2 and len({str(f["rq_uuid"]) for _, f in found}) == 2, name)
    settled("after native copies")


def unsupported_types_are_reported_not_dropped():
    import Rhino.Geometry as rg

    attributes = attributes_for("QGIS::rhino_points")
    added = doc().Objects.AddClippingPlane(rg.Plane.WorldXY, 5, 5, __import__("System").Array[__import__("System").Guid]([doc().Views.ActiveView.ActiveViewportID]),
                                           attributes)
    count = len(objects())
    total = sum(l.featureCount() for l in link().qgis.layers.values())
    result = transfer("pull")
    messages = [i.message for i in result.issues if i.code == "W_RHINO_GEOMETRY"]
    expect(any("clipping planes" in m for m in messages), str(messages))
    expect(len(objects()) == count, "an unsupported object was removed")
    expect(sum(l.featureCount() for l in link().qgis.layers.values()) == total, "placeholder features created")
    commit_all()
    doc().Objects.Delete(added, True)
    return {"reported": sorted(set(messages))}


def attributes_for(path):
    import Rhino

    result = Rhino.DocObjects.ObjectAttributes()
    result.LayerIndex = rhino_layer(path)
    return result


def footprint_mode():
    import Rhino.Geometry as rg

    new_link("footprint", proxy_mode="footprint", quality="draft")
    box = rg.Box(rg.BoundingBox(rg.Point3d(0, 0, 3), rg.Point3d(10, 20, 33))).ToBrep()
    add_object("tower", box, "polygon")
    result = transfer("pull")
    expect(not problems(result), str(problems(result)))
    shape = one_feature("tower")[1].geometry()
    expect(abs(shape.area() - 200) < 0.5, f"footprint area {shape.area()}")
    expect(all(abs(v.z() - 3) < 1e-6 for v in shape.vertices()), "footprint must lie at the lowest height")
    commit_all()
    settled("footprint")


def heavy_geometry():
    import Rhino.Geometry as rg

    path = new_link("heavy")
    timing = {}
    heavy = rg.Mesh.CreateFromSphere(rg.Sphere(rg.Point3d(0, 0, 0), 50), 500, 400)
    add_object("heavy_mesh", heavy, "polygon")
    start = time.perf_counter()
    result = transfer("pull")
    timing["pull_heavy_mesh_s"] = round(time.perf_counter() - start, 1)
    expect(result.applied == 1 and not problems(result), str(result))
    expect(any(i.code == "I_PROXY_REDUCED" for i in result.issues), "the reduction was not reported")
    commit_all()
    item = one_feature("heavy_mesh")[1]
    timing["mesh_faces"] = heavy.Faces.Count
    timing["payload_kb"] = len(bytes(item["rq_payload"])) // 1024
    expect(len(list(item.geometry().constParts())) == 1, "proxy was not reduced")
    settled("heavy mesh")

    solid = rg.Cylinder(rg.Circle(rg.Plane.WorldXY, 2), 5).ToBrep(True, True)
    for index in range(500):
        add_object(f"solid{index}", solid, "polygon", offset=200 + index * 6.0)
    for label, action in (("pull_500_solids_s", lambda: transfer("pull")), ("commit_s", commit_all),
                          ("preview_unchanged_s", lambda: settled("500 solids"))):
        start = time.perf_counter()
        action()
        timing[label] = round(time.perf_counter() - start, 1)
    timing["gpkg_kb"] = os.path.getsize(path) // 1024
    stored = [f for f in link().qgis.layers["rhino_polygons"].getFeatures()
              if str(f["fixture"]).startswith("solid")]
    timing["solid_payload_kb_total"] = sum(len(bytes(f["rq_payload"])) for f in stored) // 1024
    timing["solid_proxy_kb_total"] = sum(len(bytes(f.geometry().asWkb())) for f in stored) // 1024
    return timing


STEPS = [install_and_start, pull_every_type, untouched_after_redraw_and_reopen, qgis_attribute_edit_keeps_payload,
         rebuild_into_an_empty_rhino_model, edit_native_shapes_in_rhino,
         qgis_shape_edit_of_a_solid_is_refused_and_restored, copies_of_native_objects,
         unsupported_types_are_reported_not_dropped, footprint_mode, heavy_geometry]


def run_step(index):
    if index >= len(STEPS):
        report["load_passed"] = len(report["steps"]) == len(STEPS) and all(s["ok"] for s in report["steps"])
        finish()
        return
    func = STEPS[index]
    entry = {"name": func.__name__.replace("_", " "), "ok": False, "state": "running"}
    report["steps"].append(entry)
    save()
    start = time.perf_counter()
    try:
        entry["detail"] = func()
        entry["ok"] = True
    except BaseException:
        entry["error"] = traceback.format_exc()
    entry["seconds"] = round(time.perf_counter() - start, 1)
    entry["state"] = "done"
    save()
    QTimer.singleShot(700, lambda: run_step(index + 1 if entry["ok"] else len(STEPS)))


def finish():
    try:
        if "Rhino" in sys.modules:
            doc().Modified = False
        for layer in QgsProject.instance().mapLayers().values():
            if isinstance(layer, QgsVectorLayer) and layer.isEditable():
                layer.rollBack()
        if NAME in qgis.utils.plugins:
            control().close_link()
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
