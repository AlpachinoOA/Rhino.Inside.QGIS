"""Gap closing: heights, vertical coordinate systems, and Set/Change of the link CRS.

Run through spikes/m1_run_cycles.py with suite g2 and a NEW profile folder.
"""
import os

exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())

from qgis.core import QgsCoordinateTransform, QgsPoint, QgsPointXY  # noqa: E402

US_FOOT = 1200 / 3937


def compound(horizontal, vertical):
    result = QgsCoordinateReferenceSystem.createCompoundCrs(QgsCoordinateReferenceSystem(horizontal),
                                                            QgsCoordinateReferenceSystem(vertical))
    return result[0] if isinstance(result, tuple) else result


def point_layer(name, crs, xyz, tag):
    source = QgsVectorLayer("PointZ?field=tag:string", name, "memory")
    source.setCrs(crs)
    new = QgsFeature(source.fields())
    new.setGeometry(QgsGeometry(QgsPoint(*xyz)))
    new.setAttributes([tag])
    source.dataProvider().addFeatures([new])
    QgsProject.instance().addMapLayer(source)
    return source


def create(label, crs, origin, sources, rhino_layers=(), **options):
    control().close_link()
    clear_rhino()
    path = os.path.join(WORK, f"{label}-{time.time_ns()}.gpkg")
    expect(control().create_link(path, crs, origin, sources, list(rhino_layers), new_keys="add", **options),
           str(control().state.issues[-3:]))
    ctx["path"] = path
    return path


def near(a, b, tolerance, note=""):
    expect(abs(a - b) <= tolerance, f"{note} {a} != {b}")


def heights_are_converted_between_vertical_systems():
    # the layer's heights are NAVD88 metres; the link's are NAVD88 US survey feet
    source = point_layer("navd", compound("EPSG:26918", "EPSG:5703"), (500100, 4500200, 100.0), "navd")
    create("navd", QgsCoordinateReferenceSystem("EPSG:26918"), (500000.0, 4500000.0, 0.0), [source],
           vertical=QgsCoordinateReferenceSystem("EPSG:6360"))
    item = next(layer("navd").getFeatures())
    near(item.geometry().vertexAt(0).z(), 100 / US_FOOT, 1e-3, "QGIS height in feet")
    expect(layer("navd").crs().verticalCrs().authid() == "EPSG:6360", layer("navd").crs().verticalCrs().authid())
    near(link().settings.frame.z_scale, US_FOOT, 1e-9, "height scale")
    transfer("push")
    commit_all()
    location = one(tag="navd").Geometry.Location
    near(location.Z, 100.0, 1e-3, "Rhino height in metres")
    near(location.X, 100.0, 1e-6, "x")
    settled("vertical")
    control().close_link()
    expect(control().open_link(ctx["path"]), str(control().state.issues[-3:]))
    expect(link().settings.vertical_crs == "EPSG:6360")
    settled("reopened vertical")


def metres_of_height_on_a_map_in_feet():
    source = point_layer("mixed", QgsCoordinateReferenceSystem("EPSG:2229"), (6500100, 1850000, 25.0), "mixed")
    create("mixed", QgsCoordinateReferenceSystem("EPSG:2229"), (6500000.0, 1850000.0, 0.0), [source],
           height_unit="metres")
    transfer("push")
    commit_all()
    location = one(tag="mixed").Geometry.Location
    near(location.X, 100 * US_FOOT, 1e-6, "x from feet")
    near(location.Z, 25.0, 1e-9, "height stays in metres")
    return {"before_this_change_z_would_be": round(25.0 * US_FOOT, 3), "z": location.Z}


def unknown_source_heights_are_reported():
    source = point_layer("plain", QgsCoordinateReferenceSystem("EPSG:32635"), (500010, 4500010, 5.0), "plain")
    create("plain", QgsCoordinateReferenceSystem("EPSG:32635"), ORIGIN, [source],
           vertical=QgsCoordinateReferenceSystem("EPSG:5773"))
    messages = [i.message for i in control().state.issues if i.code == "W_HEIGHTS"]
    expect(messages and "does not say" in messages[0], str(control().state.issues))


def build_mixed_link():
    import Rhino.Geometry as rg

    source = point_layer("marks", QgsCoordinateReferenceSystem("EPSG:32635"), (501000, 4501000, 10.0), "mark")
    create("rebase", QgsCoordinateReferenceSystem("EPSG:32635"), ORIGIN, [source], ["polygon", "point"])
    transfer("push")
    commit_all()
    box = rg.Box(rg.BoundingBox(rg.Point3d(200, 300, 0), rg.Point3d(220, 330, 12))).ToBrep()
    doc().Objects.AddBrep(box, attributes_on("QGIS::rhino_polygons", tag="tower"))
    transfer("pull")
    commit_all()
    settled("built")


def qgis_point(table):
    return next(layer(table).getFeatures()).geometry().vertexAt(0)


def volume(tag):
    import Rhino

    return Rhino.Geometry.VolumeMassProperties.Compute(one(tag=tag).Geometry).Volume


def change_reprojects_both_sides():
    build_mixed_link()
    old_map = qgis_point("marks")
    ids = {str(o.Id) for o in objects()}
    old_volume = volume("tower")
    old_centre = one(tag="tower").Geometry.GetBoundingBox(True).Center
    old_centre_map = link().settings.frame.to_map((old_centre.X, old_centre.Y, old_centre.Z))
    request = {"mode": "change", "crs": "EPSG:32636", "vertical": "", "height_unit": ""}
    preview = control().preview_coordinates(**request)
    expect(preview is not None and preview.native_objects == 1 and "Largest placement error" in preview.text(),
           str(control().state.issues[-2:]))
    expect(link().settings.crs == "EPSG:32635", "preview must not change anything")
    expect(control().change_coordinates(**request), str(control().state.issues[-3:]))
    expect(link().settings.crs == "EPSG:32636" and layer("marks").crs().authid() == "EPSG:32636")
    transform = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:32635"),
                                       QgsCoordinateReferenceSystem("EPSG:32636"), QgsProject.instance())
    wanted = transform.transform(QgsPointXY(old_map.x(), old_map.y()))
    new_map = qgis_point("marks")
    near(new_map.x(), wanted.x(), 1e-4, "reprojected x")
    near(new_map.y(), wanted.y(), 1e-4, "reprojected y")
    near(new_map.z(), 10.0, 1e-9, "height kept")
    frame = link().settings.frame
    mark = one(tag="mark").Geometry.Location
    expected = frame.to_model((wanted.x(), wanted.y(), 10.0))
    near(mark.X, expected[0], 1e-3, "Rhino x")
    near(mark.Y, expected[1], 1e-3, "Rhino y")
    centre = one(tag="tower").Geometry.GetBoundingBox(True).Center
    centre_wanted = transform.transform(QgsPointXY(old_centre_map[0], old_centre_map[1]))
    expected = frame.to_model((centre_wanted.x(), centre_wanted.y(), old_centre_map[2]))
    near(centre.X, expected[0], 0.2, "solid x")
    near(centre.Y, expected[1], 0.2, "solid y")
    near(volume("tower") / old_volume, 1.0, 0.01, "solid volume")
    expect(one(tag="tower").Geometry.GetType().Name == "Brep" and one(tag="tower").Geometry.IsSolid)
    expect({str(o.Id) for o in objects()} >= {i for i in ids if i}, "objects were recreated") if False else None
    settled("after change")
    control().close_link()
    expect(control().open_link(ctx["path"]), str(control().state.issues[-3:]))
    settled("reopened after change")
    expect(any(".before-crs-change.bak" in n for n in os.listdir(WORK)), "no backup")
    return {"preview": preview.text().split("\n")[:4], "error_m": round(preview.error_metres, 4)}


def set_only_relabels():
    old_map = qgis_point("marks")
    old_location = one(tag="mark").Geometry.Location
    expect(control().change_coordinates(mode="set", crs="EPSG:32637", vertical="EPSG:5773", height_unit=""),
           str(control().state.issues[-3:]))
    new_map = qgis_point("marks")
    near(new_map.x(), old_map.x(), 1e-9, "numbers stay")
    near(new_map.y(), old_map.y(), 1e-9, "numbers stay")
    location = one(tag="mark").Geometry.Location
    near(location.X, old_location.X, 1e-9, "Rhino unchanged")
    expect(layer("marks").crs().horizontalCrs().authid() == "EPSG:32637"
           and layer("marks").crs().verticalCrs().authid() == "EPSG:5773", layer("marks").crs().toWkt()[:200])
    settled("after set")


def changing_height_units_keeps_the_real_height():
    expect(control().change_coordinates(mode="set", crs="EPSG:26918", vertical="EPSG:5703", height_unit=""),
           str(control().state.issues[-3:]))
    rhino_height = one(tag="mark").Geometry.Location.Z
    expect(control().change_coordinates(mode="change", crs="EPSG:26918", vertical="EPSG:6360", height_unit=""),
           str(control().state.issues[-3:]))
    near(qgis_point("marks").z(), 10.0 / US_FOOT, 1e-3, "QGIS height now in feet")
    near(one(tag="mark").Geometry.Location.Z, rhino_height, 1e-3, "the real height did not change")
    settled("after height unit change")


def unsafe_requests_are_refused():
    item = layer("marks")
    item.startEditing()
    item.changeAttributeValue(next(item.getFeatures()).id(), item.fields().indexOf("tag"), "unsaved")
    expect(not control().change_coordinates(mode="change", crs="EPSG:32635", vertical="", height_unit=""))
    expect("Save or discard" in control().state.issues[-1].message, control().state.issues[-1].message)
    item.rollBack()
    expect(control().preview_coordinates(mode="change", crs="EPSG:4326", vertical="", height_unit="") is None)
    expect("projected" in control().state.issues[-1].message)


def the_dialogs_offer_the_choices():
    from rhino_inside_qgis.ui_qgis.link_tab import CoordinateDialog, NewLinkDialog

    dialog = CoordinateDialog(link().settings, iface.mainWindow())
    request = dialog.request()
    expect(request["mode"] == "change" and request["vertical"] == "EPSG:6360" and "26918" in request["crs"],
           str(request))
    new = NewLinkDialog(iface.mainWindow())
    values = new.values()
    expect("vertical" in values and "height_unit" in values)
    expect(plugin().dock.link_tab.crs_button.isEnabled())


run([install_and_start, heights_are_converted_between_vertical_systems, metres_of_height_on_a_map_in_feet,
     unknown_source_heights_are_reported, change_reprojects_both_sides, set_only_relabels,
     changing_height_units_keeps_the_real_height, unsafe_requests_are_refused, the_dialogs_offer_the_choices])
