"""Anchor: a model drawn near Rhino's 0,0,0 is placed on the map, moved and turned.

Expected positions are computed here with plain trigonometry, and QGIS results are
read from the GeoPackage with OGR.

Run through spikes/m1_run_cycles.py with suite g5 and a NEW profile folder.
"""
import math
import os

exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())

from osgeo import ogr  # noqa: E402
from qgis.core import QgsCoordinateTransform, QgsPointXY  # noqa: E402

POINTS, LINES, POLYGONS = "QGIS::rhino_points", "QGIS::rhino_lines", "QGIS::rhino_polygons"
# the building as drawn, metres, near Rhino's origin
CORNER = (2.0, 3.0, 0.0)
FAR_CORNER = (22.0, 3.0, 0.0)
POINT = (7.1234567, 11.7654321, 3.5000009)
LINE = [(2.0, 3.0, 0.0), (22.0, 3.0, 0.0)]
BOX = ((2.0, 3.0, 0.0), (22.0, 15.0, 9.25))
SITE = (500123.4567891, 4500678.9876543, 87.654321)


def placed(point, site, corner, degrees):
    """Where a drawn point belongs on the map."""
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    x, y, z = (point[i] - corner[i] for i in range(3))
    return (site[0] + c * x - s * y, site[1] + s * x + c * y, site[2] + z)


def vertices(geometry):
    if geometry.GetGeometryCount():
        return [v for i in range(geometry.GetGeometryCount()) for v in vertices(geometry.GetGeometryRef(i))]
    return [geometry.GetPoint(i) for i in range(geometry.GetPointCount())]


def stored():
    """name -> vertices, straight from the file."""
    source = ogr.Open(ctx["path"])
    found = {}
    for index in range(source.GetLayerCount()):
        table = source.GetLayerByIndex(index)
        if table.GetLayerDefn().GetFieldIndex("name") < 0:
            continue
        table.ResetReading()
        for item in table:
            found[item.GetField("name")] = vertices(item.GetGeometryRef())
    return found


def check(label, site=SITE, corner=CORNER, degrees=30.0, names=("point", "line", "box")):
    found = stored()
    worst = 0.0
    corners = [(x, y, z) for x in (BOX[0][0], BOX[1][0]) for y in (BOX[0][1], BOX[1][1]) for z in (0.0, 9.25)]
    for name, points, limit in (("point", [POINT], 1e-6), ("line", LINE, 1e-6), ("box", corners, 1e-5)):
        if name not in names:
            continue
        for point in points:
            target = placed(point, site, corner, degrees)
            off = min(math.dist(v, target) for v in found[name])
            expect(off < limit, f"{label} {name} {point}: {off:.3e} m off; {found[name][:3]} wanted {target}")
            worst = max(worst, off)
    return float(f"{worst:.2e}")


def draw():
    import Rhino.Geometry as rg

    doc().Objects.Add(rg.Point(rg.Point3d(*POINT)), attributes_on(POINTS, name="point"))
    doc().Objects.Add(rg.LineCurve(rg.Point3d(*LINE[0]), rg.Point3d(*LINE[1])), attributes_on(LINES, name="line"))
    box = rg.Box(rg.BoundingBox(rg.Point3d(*BOX[0]), rg.Point3d(*BOX[1]))).ToBrep()
    doc().Objects.Add(box, attributes_on(POLYGONS, name="box"))


def pull():
    result = transfer("pull", True)
    commit_all()
    return result


def move(**request):
    request.setdefault("keep", "model")
    plan = control().preview_anchor(**request)
    expect(plan is not None, str(control().state.issues[-3:]))
    expect(control().move_anchor(**request), str(control().state.issues[-3:]))
    return plan


def model_points():
    return {"point": tuple(one(name="point").Geometry.Location),
            "box": tuple(one(name="box").Geometry.GetBoundingBox(True).Min),
            "line": tuple(one(name="line").Geometry.PointAtEnd)}


def coordinates(value):
    return (value.X, value.Y, value.Z)


def snapshot_model():
    return {"point": coordinates(one(name="point").Geometry.Location),
            "box": coordinates(one(name="box").Geometry.GetBoundingBox(True).Min),
            "line": coordinates(one(name="line").Geometry.PointAtEnd)}


def a_model_drawn_at_zero_is_anchored_before_the_first_sync():
    new_link("anchor")
    draw()
    plan = move(model_point=CORNER, map_point=SITE, rotation=30.0)
    expect(plan.linked == 0, plan.text())
    expect(link().settings.rotation == 30.0)
    drawn = snapshot_model()
    pull()
    worst = check("first sync")
    expect(snapshot_model() == drawn, "anchoring must not move the model")
    settled("anchored")
    return {"worst_metres": worst, "plan": plan.text()}


def moving_the_project_on_the_map_keeps_the_model():
    site = (SITE[0] + 250.5, SITE[1] - 75.25, SITE[2] + 4.125)
    drawn = snapshot_model()
    plan = move(model_point=CORNER, map_point=site, rotation=-107.25)
    expect(plan.linked == 3 and plan.similarity is None, plan.text())
    expect(snapshot_model() == drawn, "the Rhino model moved")
    worst = check("moved on map", site=site, degrees=-107.25)
    settled("moved project")
    ctx["site"] = site
    return {"worst_metres": worst, "plan": plan.text()}


def keeping_the_map_moves_the_rhino_model():
    import Rhino.Geometry as rg

    site = ctx["site"]
    before = stored()
    # the same map position is now to be the model's 0,0,0, with the model turned back to 0
    plan = move(model_point=(0.0, 0.0, 0.0), map_point=site, rotation=0.0, keep="map")
    expect(plan.similarity is not None, plan.text())
    after = stored()
    for name in before:
        worst = max(min(math.dist(a, b) for b in after[name]) for a in before[name])
        expect(worst < 1e-5, f"{name} moved on the map by {worst}")
    angle = math.radians(-107.25)
    x, y, z = (POINT[i] - CORNER[i] for i in range(3))
    wanted = (math.cos(angle) * x - math.sin(angle) * y, math.sin(angle) * x + math.cos(angle) * y, z)
    found = coordinates(one(name="point").Geometry.Location)
    expect(math.dist(found, wanted) < 1e-6, f"Rhino point at {found}, wanted {wanted}")
    expect(one(name="box").Geometry.GetType().Name == "Brep", "the solid changed type")
    volume = rg.VolumeMassProperties.Compute(one(name="box").Geometry).Volume
    expect(abs(abs(volume) - 20 * 12 * 9.25) < 1e-6, f"volume {volume}")
    settled("kept map")


def drawing_in_qgis_after_a_turn_lands_in_the_right_place():
    site = ctx["site"]
    move(model_point=(0.0, 0.0, 0.0), map_point=site, rotation=33.3, keep="model")
    target = layer("rhino_points")
    target.startEditing()
    new = QgsFeature(target.fields())
    wanted = (41.5, -12.25, 2.75)
    new.setGeometry(QgsGeometry.fromWkt("PointZ(%.12f %.12f %.12f)" % placed(wanted, site, (0, 0, 0), 33.3)))
    if target.wkbType() in (1004, 1005, 1006):
        shape = new.geometry()
        shape.convertToMultiType()
        new.setGeometry(shape)
    new["name"] = "from_qgis"
    new["fid"] = NULL
    expect(target.addFeature(new))
    commit_all()
    transfer("push", True)
    commit_all()
    found = coordinates(one(name="from_qgis").Geometry.Location)
    expect(math.dist(found, wanted) < 1e-6, f"{found}")
    settled("qgis after turn")


def two_points_give_the_turn_and_report_the_mismatch():
    angle = math.radians(58.0)
    length = math.dist(CORNER, FAR_CORNER) + 0.012  # surveyed 12 mm longer than drawn
    second = (SITE[0] + length * math.cos(angle), SITE[1] + length * math.sin(angle))
    new_link("two-points")
    draw()
    plan = move(model_point=CORNER, map_point=SITE, second_model=FAR_CORNER, second_map=second)
    expect(abs(link().settings.rotation - 58.0) < 1e-9, str(link().settings.rotation))
    expect("+12.0 mm" in plan.text(), plan.text())
    pull()
    return {"worst_metres": check("two points", degrees=58.0)}


def unsynced_changes_block_the_move():
    set_text(one(name="point"), colour="red")
    expect(control().preview_anchor(model_point=CORNER, map_point=SITE, keep="model") is not None)
    expect(not control().move_anchor(model_point=CORNER, map_point=SITE, rotation=0.0, keep="model"),
           "moved with pending changes")
    expect("match" in control().state.issues[-1].message, control().state.issues[-1].message)
    pull()
    expect(control().preview_anchor(model_point=CORNER, map_point=SITE, second_model=CORNER,
                                    second_map=(SITE[0], SITE[1])) is None, "identical points accepted")


def rhinos_own_earth_anchor_can_be_used():
    import Rhino
    import Rhino.Geometry as rg

    new_link("earth")
    expect(control().rhino_earth_anchor() is None, "an empty file has no Earth anchor")
    anchor = doc().EarthAnchorPoint
    anchor.EarthBasepointLatitude, anchor.EarthBasepointLongitude = 40.65, 29.0
    anchor.EarthBasepointElevation = 52.5
    anchor.ModelBasePoint = rg.Point3d(10, 20, 0)
    # in this model true north points 15 degrees east of +Y
    turned = math.radians(-15)
    anchor.ModelNorth = rg.Vector3d(-math.sin(turned), math.cos(turned), 0)
    anchor.ModelEast = rg.Vector3d(math.cos(turned), math.sin(turned), 0)
    doc().EarthAnchorPoint = anchor
    found = control().rhino_earth_anchor()
    expect(found is not None, str(control().state.issues[-2:]))
    move(model_point=found["model_point"], map_point=found["map_point"], rotation=found["rotation"])
    change = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4326"),
                                    QgsCoordinateReferenceSystem("EPSG:32635"), QgsProject.instance())
    here = change.transform(QgsPointXY(29.0, 40.65))
    north = change.transform(QgsPointXY(29.0, 40.651))
    frame = link().settings.frame
    base = frame.to_map((10.0, 20.0, 0.0))
    expect(math.dist(base[:2], (here.x(), here.y())) < 1e-6 and abs(base[2] - 52.5) < 1e-9, str(base))
    # 100 m towards true north in the model must head towards true north on the map
    ahead = frame.to_map((10.0 - 100 * math.sin(turned), 20.0 + 100 * math.cos(turned), 0.0))
    error = math.degrees(math.atan2(ahead[1] - base[1], ahead[0] - base[0])
                         - math.atan2(north.y() - here.y(), north.x() - here.x()))
    expect(abs(error) < 1e-3, f"north is off by {error} degrees")
    expect(abs(found["rotation"] - 15.0) > 0.5, f"grid convergence not applied: {found}")
    return {"rotation": found["rotation"]}


def the_dialog_offers_the_choices():
    from qgis.PyQt.QtWidgets import QPushButton
    from rhino_inside_qgis.ui_qgis.anchor_dialog import AnchorDialog

    expect(iface.mainWindow().findChild(QPushButton, "anchorModel") is not None, "no button")
    dialog = AnchorDialog(control(), iface)
    dialog.model_point.set((1, 2, 3))
    dialog.map_point.set((500000, 4500000, 10))
    dialog.rotation.setValue(12.5)
    request = dialog.request()
    expect(request["model_point"] == (1.0, 2.0, 3.0) and request["rotation"] == 12.5
           and request["second_model"] is None and request["keep"] == "model", str(request))
    expect(dialog.apply(confirmed=True), str(control().state.issues[-2:]))
    expect(link().settings.rotation == 12.5)
    dialog.pick_map(dialog.map_point)
    expect(iface.mapCanvas().mapTool() is not None and not dialog.isVisible())
    iface.mapCanvas().unsetMapTool(iface.mapCanvas().mapTool())
    dialog.close()


def install():
    install_and_start()


run([install, a_model_drawn_at_zero_is_anchored_before_the_first_sync,
     moving_the_project_on_the_map_keeps_the_model, keeping_the_map_moves_the_rhino_model,
     drawing_in_qgis_after_a_turn_lands_in_the_right_place, two_points_give_the_turn_and_report_the_mismatch,
     unsynced_changes_block_the_move, rhinos_own_earth_anchor_can_be_used, the_dialog_offers_the_choices])
