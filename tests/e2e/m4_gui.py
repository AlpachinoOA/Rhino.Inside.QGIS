"""M4 end-to-end test in QGIS desktop with real layers, GeoPackage and Rhino objects.

Run through spikes/m1_run_cycles.py with suite m4 and a NEW profile folder.
"""
import json
import os
import sys
import time
import traceback

from qgis.core import QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsProject, QgsVectorLayer, NULL
from qgis.core import QgsApplication
from qgis.PyQt.QtCore import QTimer
from qgis.utils import iface
import qgis.utils

NAME = "rhino_inside_qgis"
OUT = os.environ["RQ_CYCLE_OUT"]
ZIP = os.environ["RQ_ZIP"]
WORK = os.path.dirname(OUT)
report = {"load_passed": False, "quit_signal": False, "core_disposed": None, "steps": []}
ctx = {}
ORIGIN = (500000.0, 4500000.0, 0.0)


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


def layer(table):
    return link().qgis.layers[table]


def features(table):
    return {f["rq_uuid"] if f["rq_uuid"] != NULL else f"fid{f.id()}": f for f in layer(table).getFeatures()}


def feature(table, name):
    found = [f for f in layer(table).getFeatures() if f["name"] == name]
    expect(len(found) == 1, f"{table}/{name}: {len(found)} features")
    return found[0]


def objects(uuid=None, rhino_layer=None):
    import Rhino

    settings = Rhino.DocObjects.ObjectEnumeratorSettings()
    result = []
    for obj in doc().Objects.GetObjectList(settings):
        if uuid is not None and obj.Attributes.GetUserString("rq_uuid") != uuid:
            continue
        if rhino_layer and doc().Layers[obj.Attributes.LayerIndex].FullPath != rhino_layer:
            continue
        result.append(obj)
    return result


def commit_all():
    for table, item in link().qgis.layers.items():
        if item.isEditable():
            expect(item.commitChanges(), f"{table}: {item.commitErrors()}")


def settled(note=""):
    plan = control().preview()
    expect(plan is not None and plan.is_empty,
           f"{note} not settled: {plan.counts() if plan else control().state.issues} "
           f"{[(c.kind, c.key) for c in plan.conflicts] if plan else ''}")


def transfer(method, confirmed=False):
    result = getattr(control(), method)(confirmed)
    expect(result is not None, f"{method} failed: {control().state.issues[-3:]}")
    return result


def memory(name, kind, rows):
    item = QgsVectorLayer(f"{kind}?crs=EPSG:32635&field=name:string&field=height:double&field=count:integer"
                          "&field=note:string", name, "memory")
    added = []
    for wkt, values in rows:
        new = QgsFeature(item.fields())
        new.setGeometry(QgsGeometry.fromWkt(wkt))
        new.setAttributes(values)
        added.append(new)
    expect(item.dataProvider().addFeatures(added)[0], name)
    item.updateExtents()
    QgsProject.instance().addMapLayer(item)
    return item


def P(x, y, z=None):
    base = f"{500000 + x} {4500000 + y}"
    return base if z is None else f"{base} {z}"


def ring(*points):
    return "(" + ", ".join(P(*p) for p in points + points[:1]) + ")"


# ---- steps ------------------------------------------------------------------

def install_and_start():
    from pyplugin_installer import instance

    instance().installFromZipFile(ZIP)
    expect(NAME in qgis.utils.plugins, "not installed")
    QgsProject.instance().setCrs(QgsCoordinateReferenceSystem("EPSG:32635"))
    expect(control().start_rhino(), str(control().state))
    plugin().show_rhino_panel()


def create_the_link():
    import Rhino

    doc().ModelUnitSystem = Rhino.UnitSystem.Millimeters  # map is in metres: tests unit scaling
    outer = ring((0, 0), (40, 0), (40, 30), (0, 30))
    hole = ring((10, 10), (20, 10), (20, 20), (10, 20))
    ctx["sources"] = [
        memory("parcels", "Polygon", [
            (f"Polygon ({outer}, {hole})", ["Şişli İ Parcel", 12.5, 3, ""]),
            (f"Polygon ({ring((50, 0), (60, 0), (60, 10))})", ["triangle", NULL, NULL, NULL])]),
        memory("blocks", "MultiPolygon", [
            (f"MultiPolygon (({ring((0, 50), (10, 50), (10, 60))}), ({ring((20, 50), (30, 50), (30, 60))}))",
             ["pair", 1.0, 2, "two parts"])]),
        memory("roofs", "PolygonZ", [
            (f"PolygonZ ({ring((0, 80, 0), (10, 80, 0), (10, 90, 5), (0, 90, 0))})", ["warped", 5.0, 1, "x"])]),
        memory("roads", "LineStringZ", [
            (f"LineStringZ ({P(0, 100, 1)}, {P(25, 110, 2)}, {P(50, 100, 3)})", ["road", 0.1, 7, "n"])]),
        memory("loops", "MultiLineString", [
            (f"MultiLineString ({ring((0, 130), (5, 130), (5, 135))}, ({P(8, 130)}, {P(9, 131)}))",
             ["closed multiline", 1.0, 1, "n"])]),
        memory("trees", "Point", [(f"Point ({P(10, 20)})", ["oak", 8.0, 1, "a"]),
                                  (f"Point ({P(11, 21)})", ["pine", 9.0, 2, "b"])]),
    ]
    ctx["source_wkt"] = [sorted(f.geometry().asWkt(3) for f in s.getFeatures()) for s in ctx["sources"]]
    path = os.path.join(WORK, f"link-{int(time.time())}.gpkg")
    ctx["path"] = path
    ok = control().create_link(path, QgsCoordinateReferenceSystem("EPSG:32635"), ORIGIN, ctx["sources"],
                               ["line", "polygon"], new_keys="add")
    expect(ok, str(control().state.issues))
    expect(link().settings.unit_scale == 1000.0, str(link().settings))
    expect(len(objects()) == 0, "creating a link must not touch Rhino")
    after = [sorted(f.geometry().asWkt(3) for f in s.getFeatures()) for s in ctx["sources"]]
    expect(after == ctx["source_wkt"], "source layers changed")
    return {"tables": sorted(link().qgis.layers)}


def push_everything():
    result = transfer("push")
    expect(result.applied == 8 and not result.issues, f"{result}")
    commit_all()
    settled("after first push")
    kinds = {}
    for obj in objects():
        key = f"{doc().Layers[obj.Attributes.LayerIndex].Name}:{obj.Geometry.GetType().Name}"
        kinds[key] = kinds.get(key, 0) + 1
    expect(kinds == {"parcels:Brep": 2, "blocks:Brep": 2, "roofs:PolylineCurve": 1, "roads:PolylineCurve": 1,
                     "loops:PolylineCurve": 1, "loops:LineCurve": 1, "trees:Point": 2}, str(kinds))
    return kinds


def push_twice_changes_nothing():
    ids = sorted(str(o.Id) for o in objects())
    result = transfer("push")
    expect(result.applied == 0, str(result))
    expect(ids == sorted(str(o.Id) for o in objects()), "objects were recreated")


def coordinates_units_and_attributes():
    oak = str(feature("trees", "oak")["rq_uuid"])
    location = objects(oak)[0].Geometry.Location
    expect(abs(location.X - 10000) < 1e-6 and abs(location.Y - 20000) < 1e-6 and abs(location.Z) < 1e-6,
           f"{location}")
    parcel = objects(str(feature("parcels", "Şişli İ Parcel")["rq_uuid"]))[0]
    face = parcel.Geometry.Faces[0]
    expect(parcel.Geometry.Faces.Count == 1 and face.Loops.Count == 2, "hole lost")
    import Rhino

    area = Rhino.Geometry.AreaMassProperties.Compute(parcel.Geometry).Area
    expect(abs(area - 1100e6) < 1, f"area {area}")
    text = parcel.Attributes
    values = {k: text.GetUserString(k) for k in ("name", "height", "count", "note")}
    expect(values["name"] == "Şişli İ Parcel" and values["height"] == "12.5" and values["count"] == "3", str(values))
    triangle = objects(str(feature("parcels", "triangle")["rq_uuid"]))[0].Attributes
    expect(not triangle.GetUserString("height"), "NULL must be absent")
    road = objects(str(feature("roads", "road")["rq_uuid"]))[0].Geometry
    expect(abs(road.PointAtEnd.Z - 3000) < 1e-6, "Z lost")
    return {"empty_string_in_rhino": repr(values["note"])}


def move_in_rhino_then_pull():
    import Rhino

    oak = str(feature("trees", "oak")["rq_uuid"])
    obj = objects(oak)[0]
    original_id = obj.Id
    doc().Objects.Transform(obj, Rhino.Geometry.Transform.Translation(5000, 0, 0), True)
    expect(objects(oak)[0].Id == original_id, "id changed")
    from rhino_inside_qgis.core import linkstore

    before = linkstore.load(ctx["path"])[2].baselines[oak].qgis.geom_hash
    result = transfer("pull")
    expect(result.applied == 1 and not result.issues, str(result))
    expect(layer("trees").isModified(), "pull must stay in the edit buffer")
    expect(abs(feature("trees", "oak").geometry().vertexAt(0).x() - 500015) < 1e-6, "not moved")
    expect(linkstore.load(ctx["path"])[2].baselines[oak].qgis.geom_hash == before, "baseline saved before commit")
    commit_all()
    expect(linkstore.load(ctx["path"])[2].baselines[oak].qgis.geom_hash != before, "baseline not saved on commit")
    settled("after move")


def set_rhino_text(uuid, **values):
    for obj in objects(uuid):
        attributes = obj.Attributes.Duplicate()
        for key, value in values.items():
            attributes.SetUserString(key, value)
        expect(doc().Objects.ModifyAttributes(obj, attributes, True))


def attributes_from_rhino():
    uuid = str(feature("parcels", "Şişli İ Parcel")["rq_uuid"])
    set_rhino_text(uuid, height="20", usage="konut")
    result = transfer("pull")
    expect(not result.issues, str(result.issues))
    commit_all()
    updated = feature("parcels", "Şişli İ Parcel")
    expect(updated["height"] == 20.0 and updated["usage"] == "konut", f"{updated.attributes()}")
    settled("after attribute pull")
    set_rhino_text(uuid, height="tall")
    result = transfer("pull")
    expect(any(i.code == "W_INVALID_VALUE" for i in result.issues), str(result))
    expect(feature("parcels", "Şişli İ Parcel")["height"] == NULL, "invalid text must show as NULL")
    expect(objects(uuid)[0].Attributes.GetUserString("height") == "tall", "Rhino value lost")
    commit_all()
    settled("invalid value is kept without bouncing")
    set_rhino_text(uuid, height="20")
    transfer("pull")
    commit_all()
    settled("after fixing the value")


def edit_in_qgis_then_push():
    item = layer("roads")
    road = feature("roads", "road")
    item.startEditing()
    item.changeGeometry(road.id(), QgsGeometry.fromWkt(f"MultiLineStringZ (({P(0, 100, 1)}, {P(70, 100, 4)}))"))
    item.changeAttributeValue(road.id(), item.fields().indexOf("name"), "main road")
    result = transfer("push")
    expect(not result.issues, str(result.issues))
    commit_all()
    obj = objects(str(feature("roads", "main road")["rq_uuid"]))[0]
    end, name = obj.Geometry.PointAtEnd, obj.Attributes.GetUserString("name")
    expect(abs(end.X - 70000) < 1e-6 and name == "main road",
           f"end={end} name={name!r} result={result} objects={len(objects(str(feature('roads', 'main road')['rq_uuid'])))}")
    settled("after QGIS edit")


def copy_with_rhino_command(chosen, dx):
    import Rhino

    doc().Objects.UnselectAll()
    for obj in doc().Objects:
        if str(obj.Id) in chosen:
            obj.Select(True)
    expect(Rhino.RhinoApp.RunScript(f"_-Copy 0,0,0 {dx},0,0 _Enter", False), "copy command failed")
    doc().Objects.UnselectAll()


def copies_in_rhino_become_new_features():
    oak = str(feature("trees", "oak")["rq_uuid"])
    pair = str(feature("blocks", "pair")["rq_uuid"])
    ctx["oak"] = oak
    oak_ids = {str(o.Id) for o in objects(oak)}
    pair_ids = {str(o.Id) for o in objects(pair)}
    copy_with_rhino_command(oak_ids | pair_ids, 100000)
    copy_with_rhino_command(oak_ids, 200000)
    expect(len(objects(oak)) == 3 and len(objects(pair)) == 4,
           f"copy command: oak={len(objects(oak))} pair={len(objects(pair))}")
    # copying the pair a second time: two copied sets must stay two objects
    copy_with_rhino_command(pair_ids, 200000)
    original_ids = oak_ids | pair_ids
    result = transfer("pull")
    expect(result.applied == 4 and not result.issues, f"{result}")
    commit_all()
    expect(layer("trees").featureCount() == 4, f"trees {layer('trees').featureCount()}")
    blocks = list(layer("blocks").getFeatures())
    expect(len(blocks) == 3, f"blocks {len(blocks)}")
    parts = [len(list(f.geometry().constParts())) for f in blocks]
    expect(parts == [2, 2, 2], f"parts {parts}")
    expect(len({f["rq_uuid"] for f in blocks}) == 3, "identities not distinct")
    expect({str(o.Id) for o in objects(oak)} <= original_ids, "the original lost its identity")
    expect(len(objects(oak)) == 1 and len(objects(pair)) == 2, "copies were not retagged")
    settled("after copies")


def delete_in_rhino():
    from rhino_inside_qgis.core.session import ConfirmationRequired

    uuid = str(feature("trees", "pine")["rq_uuid"])
    for obj in objects(uuid):
        doc().Objects.Delete(obj, True)
    count = layer("trees").featureCount()
    try:
        control().pull()
        asked = False
    except ConfirmationRequired:
        asked = True
        expect(layer("trees").featureCount() == count, "deleted before confirming")
        transfer("pull", confirmed=True)
    commit_all()
    expect(layer("trees").featureCount() == count - 1)
    settled("after delete")
    return {"asked_for_confirmation": asked}


def drawn_in_rhino():
    import Rhino
    import Rhino.Geometry as rg

    def add(path, geometry):
        attributes = Rhino.DocObjects.ObjectAttributes()
        index = doc().Layers.FindByFullPath(path, -1)
        if index < 0:
            parent = doc().Layers.FindByFullPath("QGIS", -1)
            new = Rhino.DocObjects.Layer()
            new.Name = path.split("::")[1]
            new.ParentLayerId = doc().Layers[parent].Id
            index = doc().Layers.Add(new)
        attributes.LayerIndex = index
        attributes.SetUserString("designer", "Alp")
        return doc().Objects.Add(geometry, attributes)

    add("QGIS::rhino_lines", rg.LineCurve(rg.Point3d(0, 200000, 0), rg.Point3d(10000, 200000, 0)))
    square = [rg.Point3d(x, y, 0) for x, y in ((0, 220000), (5000, 220000), (5000, 225000), (0, 225000),
                                               (0, 220000))]
    from System.Collections.Generic import List

    points = List[rg.Point3d]()
    for point in square:
        points.Add(point)
    add("QGIS::rhino_polygons", rg.PolylineCurve(points))
    preview = control().preview()
    expect(preview.counts() == {"create in qgis": 2}, str(preview.counts()))
    expect(all(not o.Attributes.GetUserString("rq_uuid") for o in objects(rhino_layer="QGIS::rhino_lines")),
           "preview modified Rhino")
    result = transfer("pull")
    expect(result.applied == 2 and not result.issues, str(result))
    commit_all()
    expect(layer("rhino_lines").featureCount() == 1 and layer("rhino_polygons").featureCount() == 1)
    expect(next(layer("rhino_lines").getFeatures())["designer"] == "Alp")
    expect(all(o.Attributes.GetUserString("rq_uuid") for o in objects(rhino_layer="QGIS::rhino_lines")), "untagged")
    settled("after drawing in Rhino")


def unsupported_shape_is_never_lost():
    import Rhino.Geometry as rg

    road = feature("roads", "main road")
    uuid = str(road["rq_uuid"])
    before = road.geometry().asWkt(3)
    # a clipping plane cannot be linked at all
    old = objects(uuid)[0]
    attributes = old.Attributes.Duplicate()
    doc().Objects.Delete(old, True)
    attributes.ObjectId = __import__("System").Guid.Empty
    doc().Objects.AddClippingPlane(rg.Plane.WorldXY, 5000, 5000, __import__("System").Array[__import__("System").Guid]([doc().Views.ActiveView.ActiveViewportID]),
                                   attributes)
    result = transfer("pull")
    expect(any(i.code in ("E_GEOMETRY_KIND", "W_RHINO_GEOMETRY") for i in result.issues), str(result))
    expect(feature("roads", "main road").geometry().asWkt(3) == before, "QGIS geometry changed or lost")
    result = transfer("push")
    expect(objects(uuid)[0].Geometry.GetType().Name == "ClippingPlaneSurface", "Rhino object was overwritten")
    commit_all()
    line = rg.LineCurve(rg.Point3d(0, 100000, 1000), rg.Point3d(70000, 100000, 4000))
    old = objects(uuid)[0]
    attributes = old.Attributes.Duplicate()
    doc().Objects.Delete(old, True)
    attributes.ObjectId = __import__("System").Guid.Empty
    doc().Objects.AddCurve(line, attributes)
    transfer("pull")
    commit_all()
    settled("after restoring the line")


def by_uuid(table, uuid):
    found = [f for f in layer(table).getFeatures() if str(f["rq_uuid"]) == uuid]
    expect(len(found) == 1, f"{table}: {len(found)} features with {uuid}")
    return found[0]


def rollback_keeps_rhino_ahead():
    import Rhino

    uuid = ctx["oak"]
    doc().Objects.Transform(objects(uuid)[0], Rhino.Geometry.Transform.Translation(0, 1000, 0), True)
    transfer("pull")
    expect(layer("trees").rollBack(), "rollback")
    plan = control().preview()
    expect(plan.counts() == {"update_geometry in qgis": 1}, str(plan.counts()))
    transfer("pull")
    commit_all()
    settled("after rollback and pull")


def new_and_duplicated_qgis_features():
    item = layer("trees")
    item.startEditing()
    new = QgsFeature(item.fields())
    new.setGeometry(QgsGeometry.fromWkt(f"MultiPointZ (({P(60, 20, 0)}))"))
    new["name"] = "new tree"
    expect(item.addFeature(new))
    oak = by_uuid("trees", ctx["oak"])
    copy = QgsFeature(item.fields())
    copy.setGeometry(QgsGeometry.fromWkt(f"MultiPointZ (({P(61, 20, 0)}))"))
    copy.setAttributes(oak.attributes())
    copy["fid"] = NULL
    copy["name"] = "oak duplicate"
    expect(item.addFeature(copy))
    result = transfer("push")
    expect(result.applied == 2 and not result.issues, str(result))
    commit_all()
    ids = [str(f["rq_uuid"]) for f in item.getFeatures()]
    expect(len(ids) == len(set(ids)) and "NULL" not in ids and "" not in ids, str(ids))
    expect(by_uuid("trees", ctx["oak"]).id() == oak.id(), "original lost identity")
    settled("after new QGIS features")


def mass_delete_is_guarded_and_link_reopens():
    from rhino_inside_qgis.core.session import ConfirmationRequired

    total = sum(item.featureCount() for item in link().qgis.layers.values())
    control().close_link()
    expect(control().state.link_name == "")
    expect(control().open_link(ctx["path"]), str(control().state.issues))
    settled("after reopening")
    doc().Objects.UnselectAll()
    removed = objects()
    for obj in removed:
        doc().Objects.Delete(obj, True)
    try:
        control().pull()
        raise AssertionError("an empty Rhino document deleted features without asking")
    except ConfirmationRequired as request:
        reasons = request.reasons
    expect(sum(item.featureCount() for item in link().qgis.layers.values()) == total)
    result = transfer("push")  # push cannot restore deletions silently either
    expect(sum(item.featureCount() for item in link().qgis.layers.values()) == total, str(result))
    return {"reasons": reasons}


def unit_change_pauses():
    import Rhino

    doc().ModelUnitSystem = Rhino.UnitSystem.Meters
    try:
        expect(control().preview() is None, "preview must refuse changed units")
        expect("units" in control().state.issues[-1].message, str(control().state.issues[-1]))
    finally:
        doc().ModelUnitSystem = Rhino.UnitSystem.Millimeters


def interfaces():
    from rhino_inside_qgis.ui_qgis.link_tab import NewLinkDialog

    tab = plugin().dock.link_tab
    expect(all(button.isEnabled() for button in tab.buttons.values()), "link buttons")
    tab.buttons["preview"].click()
    expect(tab.summary.toPlainText(), "empty summary")
    dialog = NewLinkDialog(iface.mainWindow())
    expect(dialog.layer_list.count() >= len(ctx["sources"]))
    from qgis.PyQt.QtCore import Qt

    for index in range(dialog.layer_list.count()):
        if dialog.layer_list.item(index).text() == "trees":
            dialog.layer_list.item(index).setCheckState(Qt.Checked)
            break
    dialog.suggest_origin()
    origin = dialog.values()["origin"]
    expect(abs(origin[0] - 500000) <= 200 and abs(origin[1] - 4500000) <= 200, str(origin))
    panel = plugin().rhino_panel
    expect(panel.is_open)
    return {"summary": tab.summary.toPlainText()[:120]}


def foot_based_map_into_millimetre_model():
    """EPSG:2229 is in US survey feet; the Rhino document is in millimetres."""
    control().close_link()
    for obj in objects():
        doc().Objects.Delete(obj, True)
    survey_foot = 1200 / 3937
    source = QgsVectorLayer("Point?crs=EPSG:2229&field=name:string", "feet", "memory")
    new = QgsFeature(source.fields())
    new.setGeometry(QgsGeometry.fromWkt("Point (6500100 1850200)"))
    new.setAttributes(["feet"])
    source.dataProvider().addFeatures([new])
    QgsProject.instance().addMapLayer(source)
    path = os.path.join(WORK, f"feet-{int(time.time())}.gpkg")
    expect(control().create_link(path, QgsCoordinateReferenceSystem("EPSG:2229"), (6500000.0, 1850000.0, 0.0),
                                 [source], []), str(control().state.issues))
    transfer("push")
    commit_all()
    location = objects()[0].Geometry.Location
    expect(abs(location.X - 100 * survey_foot * 1000) < 0.01 and abs(location.Y - 200 * survey_foot * 1000) < 0.01,
           f"{location}")
    settled("feet")
    return {"unit_scale": link().settings.unit_scale, "x_mm": location.X}


def ten_thousand_features():
    control().close_link()
    doc().Objects.UnselectAll()
    for obj in objects():
        doc().Objects.Delete(obj, True)
    QgsProject.instance().removeAllMapLayers()
    rows = [(f"Point ({P(i % 100, i // 100)})", [f"p{i}", float(i), i, "bulk"]) for i in range(10000)]
    bulk = memory("bulk", "Point", rows)
    timing = {}

    def timed(label, function):
        start = time.perf_counter()
        value = function()
        timing[label] = round(time.perf_counter() - start, 1)
        return value

    path = os.path.join(WORK, f"bulk-{int(time.time())}.gpkg")
    expect(timed("create_link_s", lambda: control().create_link(
        path, QgsCoordinateReferenceSystem("EPSG:32635"), ORIGIN, [bulk], [])), str(control().state.issues))
    result = timed("push_s", lambda: transfer("push"))
    expect(result.applied == 10000 and not result.issues, str(result)[:500])
    timed("commit_s", commit_all)
    timed("preview_nothing_changed_s", lambda: settled("bulk"))
    expect(len(objects()) == 10000)

    # the other direction: 10,000 objects drawn in Rhino arrive as new features
    import Rhino
    import Rhino.Geometry as rg

    control().close_link()
    for obj in objects():
        doc().Objects.Delete(obj, True)
    QgsProject.instance().removeAllMapLayers()
    path = os.path.join(WORK, f"pull-{int(time.time())}.gpkg")
    expect(control().create_link(path, QgsCoordinateReferenceSystem("EPSG:32635"), ORIGIN, [], ["point"],
                                 new_keys="add"),
           str(control().state.issues))
    index = doc().Layers.FindByFullPath("QGIS::rhino_points", -1)
    if index < 0:
        new = Rhino.DocObjects.Layer()
        new.Name = "rhino_points"
        new.ParentLayerId = doc().Layers[doc().Layers.FindByFullPath("QGIS", -1)].Id
        index = doc().Layers.Add(new)
    attributes = Rhino.DocObjects.ObjectAttributes()
    attributes.LayerIndex = index
    attributes.SetUserString("kind", "survey")
    for i in range(10000):
        doc().Objects.AddPoint(rg.Point3d(i % 100 * 1000, i // 100 * 1000, 0), attributes)
    result = timed("pull_10000_new_s", lambda: transfer("pull"))
    expect(result.applied == 10000 and not result.issues, str(result)[:500])
    timed("commit_pulled_s", commit_all)
    timed("preview_after_pull_s", lambda: settled("bulk pull"))

    control().close_link()
    for obj in objects():
        doc().Objects.Delete(obj, True)
    QgsProject.instance().removeAllMapLayers()
    squares = memory("squares", "Polygon", [
        (f"Polygon ({ring((i % 50 * 20, i // 50 * 20), (i % 50 * 20 + 10, i // 50 * 20), (i % 50 * 20 + 10, i // 50 * 20 + 10))})",
         [f"s{i}", 1.0, i, "bulk"]) for i in range(2000)])
    path = os.path.join(WORK, f"poly-{int(time.time())}.gpkg")
    expect(control().create_link(path, QgsCoordinateReferenceSystem("EPSG:32635"), ORIGIN, [squares], []))
    result = timed("push_2000_polygons_s", lambda: transfer("push"))
    expect(result.applied == 2000 and not result.issues, str(result)[:500])
    commit_all()
    settled("polygons")
    for label in ("push_s", "pull_10000_new_s"):
        expect(timing[label] < 60, f"R-61 missed: {timing}")
    return timing


def finish_documents():
    doc().Modified = False


STEPS = [install_and_start, create_the_link, push_everything, push_twice_changes_nothing,
         coordinates_units_and_attributes, move_in_rhino_then_pull, attributes_from_rhino, edit_in_qgis_then_push,
         copies_in_rhino_become_new_features, delete_in_rhino, drawn_in_rhino, unsupported_shape_is_never_lost,
         rollback_keeps_rhino_ahead, new_and_duplicated_qgis_features, mass_delete_is_guarded_and_link_reopens,
         unit_change_pauses, interfaces, foot_based_map_into_millimetre_model, ten_thousand_features,
         finish_documents]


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
        for item in QgsProject.instance().mapLayers().values():
            if isinstance(item, QgsVectorLayer) and item.isEditable():
                item.rollBack()
        if NAME in qgis.utils.plugins:
            control().close_link()
        # memory layers would make QGIS ask for confirmation and block the quit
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
