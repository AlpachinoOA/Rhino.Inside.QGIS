"""Compact mode: many Rhino layers in at most three QGIS layers, kept in step both ways.

Run through spikes/m1_run_cycles.py with suite g26 and a NEW profile folder.
"""
import os

exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())

from qgis.core import QgsCategorizedSymbolRenderer, QgsFeature, QgsGeometry  # noqa: E402


def settle(label, seconds=40):
    began = time.perf_counter()
    wait(0.8)
    while not (control().live.idle and control().live.remaining == 0):
        expect(time.perf_counter() - began < seconds, f"{label}: the live link did not finish")
        wait(0.1)
    wait(0.5)
    expect(control().live.running, f"{label}: stopped: {control().state.link_summary}")
    errors = [i.message for i in control().state.issues if i.severity.value == "error"]
    expect(not errors, f"{label}: {errors[:3]}")
    plan = control().preview()
    expect(plan.is_empty, f"{label}: left to do {plan.counts()}")


def tables():
    return {info.family: t for t, info in link().qgis.info.items()}


def rows(family):
    """[(Rhino layer, name)] on one compact layer."""
    return sorted((str(f["rq_layer"]), str(f["name"])) for f in layer(tables()[family]).getFeatures())


def named(name):
    return next(o for o in objects() if o.Attributes.GetUserString("name") == name)


def draw(path, name, make):
    doc().Layers.SetCurrentLayerIndex(rhino_layer(path), True)
    identity = make()
    obj = doc().Objects.FindId(identity)
    attributes = obj.Attributes.Duplicate()
    attributes.SetUserString("name", name)
    doc().Objects.ModifyAttributes(obj, attributes, True)
    return identity


def box(x, y):
    import Rhino.Geometry as rg

    return doc().Objects.AddBrep(rg.Box(rg.BoundingBox(rg.Point3d(x, y, 0), rg.Point3d(x + 5, y + 5, 3))).ToBrep())


def new_compact_link(skip=()):
    import json

    from rhino_inside_qgis.app.bridge import Bridge

    options = control().quick_link_options()
    chosen = [l["path"] for l in options["layers"] if l["path"] not in skip]
    # exactly what the Rhino window sends with the toggle on
    request = {"path": os.path.join(WORK, f"compact-{time.time_ns()}.gpkg"), "crs": "EPSG:32635",
               "origin": [500000, 4500000, 0], "layers": chosen, "compact": True, "drawing_layers": False,
               "go_live": True, "auto_save": True}
    reply = json.loads(Bridge(control(), None).handle("quick_link", json.dumps({"request": request})))
    expect(reply["ok"], str(reply))


def start():
    import Rhino.Geometry as rg
    from System.Drawing import Color

    for number in range(70):
        draw(f"Site::Block {number}", f"box {number}", lambda: box(number * 8, 0))
    draw("Roads", "road", lambda: doc().Objects.AddLine(rg.Point3d(0, 20, 0), rg.Point3d(40, 20, 0)))
    draw("Trees", "tree", lambda: doc().Objects.AddPoint(rg.Point3d(3, 30, 0)))
    draw("Parcels", "parcel", lambda: box(0, 60))
    index = doc().Layers.FindByFullPath("Roads", -1)
    doc().Layers[index].Color = Color.FromArgb(200, 30, 30)
    began = time.perf_counter()
    new_compact_link(skip=("Parcels",))
    seconds = round(time.perf_counter() - began, 1)
    settle("new compact link")
    return {"seconds for 72 Rhino layers": seconds}


def three_layers_hold_everything():
    expect(len(link().qgis.layers) == 3, str(list(link().qgis.layers)))
    expect(len(rows("polygon")) == 70 and rows("line") == [("Roads", "road")] and rows("point") == [("Trees", "tree")],
           f"{len(rows('polygon'))} {rows('line')} {rows('point')}")
    expect(("Site::Block 7", "box 7") in rows("polygon") and not any(n == "parcel" for _, n in rows("polygon")),
           "the left-out layer came, or a name is wrong")
    renderer = layer(tables()["polygon"]).renderer()
    expect(isinstance(renderer, QgsCategorizedSymbolRenderer) and renderer.classAttribute() == "rq_layer"
           and len(renderer.categories()) == 70, "no legend entry per Rhino layer")
    road = layer(tables()["line"]).renderer().categories()[0].symbol().color()
    expect((road.red(), road.green(), road.blue()) == (200, 30, 30), road.name())
    item = layer(tables()["polygon"])
    index = item.fields().indexOf("rq_layer")
    expect(item.attributeDisplayName(index) == "Rhino layer" and item.editFormConfig().readOnly(index))


def edits_travel_both_ways():
    import Rhino.Geometry as rg

    obj = named("box 3")
    attributes = obj.Attributes.Duplicate()
    attributes.SetUserString("use", "school")
    doc().Objects.ModifyAttributes(obj, attributes, True)
    settle("a key from Rhino")
    item = layer(tables()["polygon"])
    feature = next(f for f in item.getFeatures() if f["name"] == "box 5")
    item.startEditing()
    item.changeAttributeValue(feature.id(), item.fields().indexOf("use"), "shop")
    settle("a value from QGIS")
    expect(named("box 5").Attributes.GetUserString("use") == "shop")
    expect(str(doc().Layers[named("box 5").Attributes.LayerIndex].FullPath) == "Site::Block 5",
           "the object changed Rhino layer")
    # moved to another linked Rhino layer: the name follows
    obj = named("box 9")
    attributes = obj.Attributes.Duplicate()
    attributes.LayerIndex = doc().Layers.FindByFullPath("Site::Block 1", -1)
    doc().Objects.ModifyAttributes(obj, attributes, True)
    settle("a move in Rhino")
    expect(("Site::Block 1", "box 9") in rows("polygon"), str([r for r in rows("polygon") if r[1] == "box 9"]))
    before = len(rows("polygon"))
    doc().Objects.Delete(named("box 11").Id, True)
    settle("a delete in Rhino")
    expect(len(rows("polygon")) == before - 1)
    # drawn on a layer that was left out: stays out; on a chosen layer: arrives
    draw("Parcels", "parcel 2", lambda: box(20, 60))
    draw("Roads", "road 2", lambda: doc().Objects.AddLine(rg.Point3d(0, 25, 0), rg.Point3d(40, 25, 0)))
    settle("drawing")
    expect(("Roads", "road 2") in rows("line") and not any(n == "parcel 2" for _, n in rows("polygon")))


def a_feature_made_in_qgis_reaches_rhino():
    item = layer(tables()["point"])
    made = QgsFeature(item.fields())
    made.setGeometry(QgsGeometry.fromWkt("MultiPoint Z ((500050 4500050 1))"))
    made["name"] = "from qgis"
    item.startEditing()
    item.addFeature(made)
    settle("a QGIS feature")
    obj = named("from qgis")
    where = str(doc().Layers[obj.Attributes.LayerIndex].FullPath)
    expect(where == "QGIS::added", where)
    return where


def compact_rows_and_unlinking():
    import json

    from rhino_inside_qgis.app.bridge import Bridge

    bridge = Bridge(control(), None)
    reply = json.loads(bridge.handle("layers", "{}"))
    shown = {row["rhinoPath"] for row in reply["layers"]}
    expect(reply["ok"] and "*" not in shown and any("compact" in s for s in shown), str(shown))
    for path in shown:
        control().clear_issues()
        expect(not control().unlink_rhino_layer(path), "a compact layer was unlinked")
        expect("cannot be unlinked" in control().state.issues[-1].message, control().state.issues[-1].message)
    control().clear_issues()
    expect(len(link().layers) == 3 and control().preview().is_empty)


def reopening_and_a_model_with_everything_chosen():
    commit_all()
    path, count = link().path, sum(layer(t).featureCount() for t in link().qgis.layers)
    control().set_live(False)
    control().close_link()
    expect(control().open_link(path), str(control().state.issues[-3:]))
    expect(sum(layer(t).featureCount() for t in link().qgis.layers) == count)
    expect(control().preview().is_empty, f"after reopening: {control().preview().counts()}")
    control().close_link()
    clear_rhino()
    for item in list(QgsProject.instance().mapLayers().values()):
        QgsProject.instance().removeMapLayer(item.id())
    draw("A", "first", lambda: box(0, 0))
    new_compact_link()
    settle("second link")
    draw("A brand new layer", "second", lambda: box(10, 0))
    settle("a new Rhino layer")
    expect(len(link().qgis.layers) == 3 and ("A brand new layer", "second") in rows("polygon"), str(rows("polygon")))
    values = {str(c.value()) for c in layer(tables()["polygon"]).renderer().categories()}
    expect("A brand new layer" in values, str(values))
    # switching "every layer" off keeps what is there and leaves later layers out
    expect(control().set_all_layers(False))
    draw("A", "third", lambda: box(20, 0))
    draw("Later layer", "fourth", lambda: box(30, 0))
    settle("after switching every layer off")
    names = {n for _, n in rows("polygon")}
    expect("third" in names and "fourth" not in names, str(names))
    # a coordinate change keeps every feature's Rhino layer
    before = rows("polygon")
    commit_all()
    control().set_live(False)
    expect(control().move_anchor(model_point=(0.0, 0.0, 0.0), map_point=(500100.0, 4500050.0, 0.0), keep="model"),
           str([i.message for i in control().state.issues[-3:]]))
    expect(rows("polygon") == before, f"{before} became {rows('polygon')}")
    commit_all()
    expect(control().preview().is_empty)


def faster_faces_are_identical():
    """Compares with the plain way: ask Rhino for every corner and for the plane."""
    import Rhino.Geometry as rg

    from rhino_inside_qgis.rhino_adapter.proxy import _faces

    def plain(mesh, frame, offset):
        parts = []
        for face in mesh.Faces:
            indices = (face.A, face.B, face.C, face.D) if face.IsQuad else (face.A, face.B, face.C)
            corners = [mesh.Vertices.Point3dAt(i) for i in indices]
            rings = [corners]
            if face.IsQuad:
                plane = rg.Plane(corners[0], corners[1], corners[2])
                size = corners[0].DistanceTo(corners[2]) or 1.0
                if not plane.IsValid or abs(plane.DistanceTo(corners[3])) > size * 1e-5:
                    rings = [corners[:3], [corners[0], corners[2], corners[3]]]
            for ring in rings:
                points = tuple(frame.to_map((p.X + offset[0], p.Y + offset[1], p.Z + offset[2])) for p in ring)
                parts.append((points + (points[0],),))
        return parts

    meshes = [rg.Mesh.CreateFromSphere(rg.Sphere(rg.Point3d(3.123456789, 7, 2), 5.5), 24, 16),
              rg.Mesh.CreateFromBox(rg.BoundingBox(rg.Point3d(0, 0, 0), rg.Point3d(4, 5, 6)), 3, 3, 3)]
    warped = rg.Mesh()
    for point in ((0, 0, 0), (10, 0, 0), (10, 10, 3), (0, 10, 0), (20, 0, 0)):
        warped.Vertices.Add(rg.Point3d(*point))
    warped.Faces.AddFace(0, 1, 2, 3)
    warped.Faces.AddFace(1, 4, 2)
    meshes.append(warped)
    frame, offset = link().settings.frame, (1234.5678, -0.25, 3.0)
    total = 0
    for mesh in meshes:
        expected, found = plain(mesh, frame, offset), _faces(mesh, frame, offset)
        expect(found == expected, f"{len(found)} against {len(expected)}: {found[:1]} {expected[:1]}")
        total += len(found)
    return {"faces compared": total}


def change_detection_is_unchanged():
    """Existing links store these hashes: the faster code must produce exactly the same ones.
    The reference below is a frozen copy of the original, slow way of writing them."""
    import hashlib

    import Rhino.Geometry as rg

    from rhino_inside_qgis.rhino_adapter import canonical

    def reference_point(out, t, p):
        out.append(f"{round(p.X / t)}|{round(p.Y / t)}|{round(p.Z / t)};")

    def reference_ratios(out, values):
        out.append("|".join(str(round(v, 6)) for v in values) + ";")

    def reference_curve(out, t, curve):
        if isinstance(curve, rg.PolyCurve):
            out.append(f"poly|{curve.SegmentCount};")
            for index in range(curve.SegmentCount):
                reference_curve(out, t, curve.SegmentCurve(index))
            return
        out.append(curve.GetType().Name + ";")
        nurbs = curve.ToNurbsCurve()
        out.append(f"{nurbs.Degree}|{nurbs.IsRational}|{nurbs.Points.Count};")
        start = nurbs.Knots[0]
        span = (nurbs.Knots[nurbs.Knots.Count - 1] - start) or 1.0
        reference_ratios(out, [(k - start) / span for k in nurbs.Knots])
        for control in nurbs.Points:
            reference_point(out, t, control.Location)
            reference_ratios(out, [control.Weight])

    def reference_brep(brep, t):
        out = [f"brep|{brep.Faces.Count}|{brep.Edges.Count}|{brep.Vertices.Count};"]
        for face in brep.Faces:
            out.append(f"face|{face.OrientationIsReversed}|{face.Loops.Count};")
            nurbs = face.UnderlyingSurface().ToNurbsSurface()
            out.append(f"surface|{nurbs.Degree(0)}|{nurbs.Degree(1)}|{nurbs.Points.CountU}|{nurbs.Points.CountV};")
            for knots in (nurbs.KnotsU, nurbs.KnotsV):
                start = knots[0]
                span = (knots[knots.Count - 1] - start) or 1.0
                reference_ratios(out, [(k - start) / span for k in knots])
            for u in range(nurbs.Points.CountU):
                for v in range(nurbs.Points.CountV):
                    control = nurbs.Points.GetControlPoint(u, v)
                    reference_point(out, t, control.Location)
                    reference_ratios(out, [control.Weight])
            for loop in face.Loops:
                out.append(f"loop|{loop.LoopType}|{loop.Trims.Count};")
                for trim in loop.Trims:
                    if trim.Edge is None:
                        out.append("singular;")
                    else:
                        reference_curve(out, t, trim.Edge.DuplicateCurve())
        return hashlib.sha256("".join(out).encode("utf-8")).hexdigest()

    box_ = rg.Box(rg.BoundingBox(rg.Point3d(0.1234567, 0, 0), rg.Point3d(5, 6, 7))).ToBrep()
    cylinder = rg.Cylinder(rg.Circle(rg.Point3d(1, 2, 3), 2.5), 4).ToBrep(True, True)
    sphere = rg.Sphere(rg.Point3d(-3, 8, 1), 3.3).ToBrep()
    torus = rg.Torus(rg.Plane.WorldXY, 6, 1.5).ToRevSurface().ToBrep()
    cone = rg.Cone(rg.Plane(rg.Point3d(9, 9, 0), rg.Vector3d(0.3, 0.2, 1)), 5, 2).ToBrep(True)
    for brep in (box_, cylinder, sphere, torus, cone):
        for tolerance in (1e-6, 1e-3):
            expect(canonical.native_hash(brep, tolerance) == reference_brep(brep, tolerance), "the hash changed")
    return {"shapes compared": 5}


def install():
    install_and_start()


run([install, start, three_layers_hold_everything, edits_travel_both_ways, a_feature_made_in_qgis_reaches_rhino, compact_rows_and_unlinking,
     reopening_and_a_model_with_everything_chosen, faster_faces_are_identical, change_detection_is_unchanged])
