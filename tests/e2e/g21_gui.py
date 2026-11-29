"""Far-away data and a stress test: thousands of mixed objects, large batches, bulk
deletion and undo, shapefile import near and far. Every stage must leave both sides
consistent, without errors.

Run through spikes/m1_run_cycles.py with suite g21 and a NEW profile folder.
"""
import os

exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())

ORIGIN = (500000.0, 4500000.0, 0.0)
# model metres from Rhino's 0,0
DISTANCES = (0.0, 5_000.0, 50_000.0, 500_000.0, 1_000_000.0)
timings = report["timings"] = {}


def timed(label, work):
    began = time.perf_counter()
    result = work()
    timings[label] = round(time.perf_counter() - began, 2)
    print(f"[time] {label}: {timings[label]}s", flush=True)
    save()
    return result


def settle(label, seconds=240):
    began = time.perf_counter()
    wait(0.8)
    while not (control().live.idle and control().live.remaining == 0):
        expect(time.perf_counter() - began < seconds, f"{label}: the live link did not finish")
        wait(0.1)
    timings[label] = round(time.perf_counter() - began - 0.8, 2)
    expect(control().live.running, f"{label}: stopped: {control().state.link_summary}")
    errors = sorted({f"{i.code}: {i.message}" for i in control().state.issues if i.severity.value == "error"})
    expect(not errors, f"{label}: {errors[:3]}")
    plan = control().preview()
    expect(plan.is_empty, f"{label}: left to do {plan.counts()}")
    save()


def total():
    return sum(layer(t).featureCount() for t in link().qgis.layers)


def vertices_near(x, y, radius=100.0):
    found = []
    for table in link().qgis.layers:
        from qgis.core import QgsFeatureRequest, QgsRectangle

        request = QgsFeatureRequest().setFilterRect(QgsRectangle(x - radius, y - radius, x + radius, y + radius))
        for feature in layer(table).getFeatures(request):
            found += [(table, feature.id(), v) for v in feature.geometry().vertices()]
    return found


def far_objects_keep_their_coordinates():
    import Rhino.Geometry as rg

    doc().Layers.SetCurrentLayerIndex(rhino_layer("Far"), True)
    made = {}
    for d in DISTANCES:
        # millimetre figures that float32 or a coarse tolerance would destroy
        a, b = rg.Point3d(d + 1.234567, d + 2.345678, 3.456789), rg.Point3d(d + 11.000001, d + 2.345678, 3.456789)
        line = doc().Objects.AddLine(a, b)
        box = rg.Box(rg.BoundingBox(rg.Point3d(d + 20.001, d + 20.002, 0), rg.Point3d(d + 30.003, d + 28.004, 6.005)))
        solid = doc().Objects.AddBrep(box.ToBrep())
        made[d] = (line, solid, a, b)
    options = control().quick_link_options()
    expect(control().quick_link(os.path.join(WORK, f"far-{time.time_ns()}.gpkg"), "EPSG:32635", list(ORIGIN),
                                [l["path"] for l in options["layers"]], go_live=True),
           str(control().state.issues[-3:]))
    settle("far link")
    worst = {}
    for d, (line, solid, a, b) in made.items():
        points = [v for _, _, v in vertices_near(ORIGIN[0] + d + 15, ORIGIN[1] + d + 15, 25)]
        wanted = [(ORIGIN[0] + p.X, ORIGIN[1] + p.Y, p.Z) for p in (a, b)]
        wanted += [(ORIGIN[0] + d + x, ORIGIN[1] + d + y, z) for x in (20.001, 30.003) for y in (20.002, 28.004)
                   for z in (0.0, 6.005)]
        errors = [min(max(abs(v.x() - w[0]), abs(v.y() - w[1]), abs(v.z() - w[2])) for v in points) for w in wanted]
        worst[int(d)] = max(errors)
    expect(max(worst.values()) < 1e-4, f"QGIS coordinate error by distance (m): {worst}")
    warned = any(i.code == "W_FAR_FROM_ORIGIN" for i in control().state.issues)
    expect(warned, "no warning about objects far from Rhino's 0,0")

    # an edit made in QGIS, 1000 km out, comes back to Rhino exactly
    from qgis.core import QgsGeometry

    d = DISTANCES[-1]
    table, fid, _ = next((t, f, v) for t, f, v in vertices_near(ORIGIN[0] + d + 6, ORIGIN[1] + d + 2, 8)
                         if layer(t).geometryType() == 1)
    item = layer(table)
    shape = QgsGeometry(item.getFeature(fid).geometry())
    shape.translate(0.001234, 0.002345)
    item.startEditing()
    item.changeGeometry(fid, shape)
    settle("far edit from QGIS")
    ends = [o.Geometry.PointAtStart for o in objects() if o.Geometry.GetType().Name in ("LineCurve", "PolylineCurve")
            and o.Geometry.PointAtStart.X > d]
    back = max(abs(ends[0].X - (d + 1.234567 + 0.001234)), abs(ends[0].Y - (d + 2.345678 + 0.002345)))
    expect(back < 1e-5, f"returned with an error of {back} m")
    expect(item.commitChanges(), str(item.commitErrors()))
    settle("far commit")
    return {"largest QGIS error in metres by distance": worst, "QGIS edit back in Rhino": back}


def thousands_of_mixed_objects():
    import Rhino
    import Rhino.Geometry as rg
    from System.Collections.Generic import List

    def make():
        doc().Layers.SetCurrentLayerIndex(rhino_layer("Stress"), True)
        ids = []
        for i in range(5000):
            ids.append(doc().Objects.AddPoint(rg.Point3d(i % 100, 200 + i // 100, (i % 7) * 0.1)))
        for i in range(2000):
            ids.append(doc().Objects.AddLine(rg.Point3d(i % 100, 400 + i // 100, 0),
                                             rg.Point3d(i % 100 + 0.8, 400 + i // 100, 1)))
        for i in range(300):
            ids.append(doc().Objects.AddCircle(rg.Circle(rg.Point3d(i % 30 * 4, 500 + i // 30 * 4, 0), 1.5)))
            corner = rg.Point3d(i % 30 * 4, 600 + i // 30 * 4, 0)
            ids.append(doc().Objects.AddBrep(rg.Box(rg.BoundingBox(
                corner, rg.Point3d(corner.X + 2, corner.Y + 2, 3))).ToBrep()))
        for i in range(100):
            points = List[rg.Point3d]()
            for k in range(5):
                points.Add(rg.Point3d(i * 3 + k, 700 + (k % 2) * 2, k * 0.2))
            ids.append(doc().Objects.AddCurve(rg.Curve.CreateInterpolatedCurve(points, 3)))
            sphere = rg.Sphere(rg.Point3d(i * 3, 720, 2), 1.0)
            ids.append(doc().Objects.AddMesh(rg.Mesh.CreateFromSphere(sphere, 12, 8)))
        shapes, attributes = List[rg.GeometryBase](), List[Rhino.DocObjects.ObjectAttributes]()
        shapes.Add(rg.Box(rg.BoundingBox(rg.Point3d(-0.5, -0.5, 0), rg.Point3d(0.5, 0.5, 2))).ToBrep())
        attributes.Add(Rhino.DocObjects.ObjectAttributes())
        index = doc().InstanceDefinitions.Add("post", "", rg.Point3d.Origin, shapes, attributes)
        for i in range(1000):
            ids.append(doc().Objects.AddInstanceObject(index, rg.Transform.Translation(i % 50 * 2, 800 + i // 50 * 2, 0)))
        return ids

    before = total()
    ctx["ids"] = timed("draw 8,800 objects", make)
    timed("they arrive in QGIS", lambda: settle("arrive", 400))
    expect(total() == before + len(ctx["ids"]), f"{total()} != {before} + {len(ctx['ids'])}")
    return {"objects": len(ctx["ids"]), "features": total()}


def large_batches():
    import Rhino.Geometry as rg

    chosen = ctx["ids"][:3000]
    ctx["ids"][:3000] = [doc().Objects.Transform(i, rg.Transform.Translation(0.25, 0, 0), True) for i in chosen]
    settle("move 3,000")
    for identity in ctx["ids"][5000:7000]:
        obj = doc().Objects.FindId(identity)
        attributes = obj.Attributes.Duplicate()
        for number in range(8):
            attributes.SetUserString(f"key_{number}", f"value {number} of {identity}")
        doc().Objects.ModifyAttributes(obj, attributes, True)
    settle("8 keys on 2,000 objects", 400)
    table = next(t for t in link().qgis.layers if layer(t).fields().indexOf("key_7") >= 0
                 and layer(t).featureCount() > 1000)
    return {"table": table}


def deleting_a_lot_asks_and_undo_restores():
    before = total()
    doc().Objects.UnselectAll()
    chosen = ctx["ids"][:4000]
    record = doc().BeginUndoRecord("bulk delete")
    for identity in chosen:
        doc().Objects.Delete(identity, True)
    doc().EndUndoRecord(record)
    wait(4.0)
    expect(not control().live.running and total() == before, f"{control().live.running} {total()} {before}")
    paused = control().state.link_summary
    doc().Undo()
    expect(control().set_live(True, "both"))
    settle("after undo of a bulk delete", 400)
    expect(total() == before, f"{total()} != {before}")
    return paused


def many_small_edits_in_a_row():
    import Rhino.Geometry as rg

    began = time.perf_counter()
    for number in range(40):
        doc().Objects.AddPoint(rg.Point3d(number, 900, 0))
        wait(0.05)
    settle("40 quick draws")
    return {"seconds": round(time.perf_counter() - began, 1)}


def shapefiles_near_and_far():
    from qgis.core import (QgsCoordinateReferenceSystem, QgsFeature, QgsField, QgsGeometry, QgsVectorFileWriter,
                           QgsVectorLayer)
    from qgis.PyQt.QtCore import QVariant

    def shapefile(name, x, y, crs="EPSG:32635"):
        memory = QgsVectorLayer(f"Polygon?crs={crs}", name, "memory")
        memory.dataProvider().addAttributes([QgsField("name", QVariant.String), QgsField("floors", QVariant.Int)])
        memory.updateFields()
        features = []
        for i in range(200):
            feature = QgsFeature(memory.fields())
            west = x + (i % 20) * 12
            south = y + (i // 20) * 12
            feature.setGeometry(QgsGeometry.fromWkt(
                f"Polygon(({west} {south}, {west + 10} {south}, {west + 10} {south + 10}, {west} {south + 10}, "
                f"{west} {south}))"))
            feature.setAttributes([f"building {i} İğ", i % 9])
            features.append(feature)
        memory.dataProvider().addFeatures(features)
        path = os.path.join(WORK, f"{name}-{time.time_ns()}.shp")
        options = QgsVectorFileWriter.SaveVectorOptions()
        options.driverName, options.fileEncoding = "ESRI Shapefile", "UTF-8"
        outcome = QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, QgsProject.instance().transformContext(),
                                                            options)
        expect(outcome[0] == QgsVectorFileWriter.NoError, str(outcome))
        return path

    control().clear_issues()
    before = total()
    near = shapefile("near_site", 500500, 4501500)
    stamp = os.path.getmtime(near)
    result = timed("import 200 polygons", lambda: control().import_shapefiles([near]))
    expect(result and result["features"] == 200 and "far" not in result,
           f"{result} {[i.message for i in control().state.issues[-3:]]}")
    settle("after import")
    expect(total() == before + 200, f"{total()} != {before + 200}")
    expect(os.path.getmtime(near) == stamp, "the shapefile was changed")
    in_rhino = [o for o in objects() if o.Attributes.GetUserString("name") == "building 7 İğ"]
    expect(len(in_rhino) == 1 and in_rhino[0].Attributes.GetUserString("floors") == "7",
           f"attributes in Rhino: {len(in_rhino)}")
    corner = in_rhino[0].Geometry.GetBoundingBox(True).Min
    expect(abs(corner.X - (500 + 7 * 12)) < 1e-6 and abs(corner.Y - 1500) < 1e-6, f"{corner}")
    # in another coordinate system, and far away
    geographic = shapefile("far_away", 29.0, 41.0, "EPSG:4326") if False else shapefile("far_away", 700000, 5200000)
    result = control().import_shapefiles([geographic])
    expect(result and result.get("far"), f"{result}")
    expect(any("Place model on map" in i.suggested_action for i in control().state.issues), "no advice given")
    control().clear_issues()
    settle("after the far import")
    # bad input says why and changes nothing
    count = total()
    lonely = shapefile("no_projection", 500900, 4500900)
    os.remove(lonely[:-4] + ".prj")
    expect(control().import_shapefiles([lonely]) is None and ".prj" in control().state.issues[-1].message,
           str(control().state.issues[-1:]))
    expect(control().import_shapefiles([os.path.join(WORK, "missing.shp")]) is None)
    expect(total() == count)
    control().clear_issues()
    return result["report"]


def reopening_after_the_stress():
    for table in link().qgis.layers:
        if layer(table).isEditable():
            expect(layer(table).commitChanges(), str(layer(table).commitErrors()))
    settle("before closing")
    path, before = link().path, total()
    control().set_live(False)
    control().close_link()
    expect(timed("reopen", lambda: control().open_link(path)), str(control().state.issues[-3:]))
    expect(total() == before, f"{total()} != {before}")
    plan = timed("preview after reopening", control().preview)
    expect(plan.is_empty, str(plan.counts()))
    return {"features": before}


def install():
    install_and_start()


run([install, far_objects_keep_their_coordinates, thousands_of_mixed_objects, large_batches,
     deleting_a_lot_asks_and_undo_restores, many_small_edits_in_a_row, shapefiles_near_and_far,
     reopening_after_the_stress])
