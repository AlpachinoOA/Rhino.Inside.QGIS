"""Opening link files made by other sessions: old or odd coordinate systems, other units, copies. (Run with suite g37.)"""
import os
import shutil

exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())

SHOWCASE = os.path.join(os.path.expanduser("~"), "Downloads", "showcase")


def opening(name, units=None):
    import Rhino

    control().close_link()
    clear_rhino()
    doc().ModelUnitSystem = units or Rhino.UnitSystem.Meters
    source = os.path.join(SHOWCASE, name)
    copy = os.path.join(WORK, f"{time.time_ns()}-{name}")
    shutil.copy(source, copy)
    before = len(control().state.issues)
    ok = control().open_link(copy)
    return ok, [(i.code, i.message) for i in control().state.issues[before:]]


def tidy(copy, change=None):
    """A copy of the showcase file whose link settings were changed by ``change(settings dict)``."""
    import json
    import sqlite3

    connection = sqlite3.connect(copy)
    row = connection.execute("select id, value from rq_link").fetchone() if False else None
    if change is not None:
        found = connection.execute("select * from rq_link").fetchall()
        columns = [c[1] for c in connection.execute("pragma table_info(rq_link)")]
        text_column = columns[-1]
        key_column = columns[0]
        for key, text in [(r[0], r[-1]) for r in found]:
            try:
                data = json.loads(text)
            except ValueError:
                continue
            change(data)
            connection.execute(f"update rq_link set {text_column}=? where {key_column}=?", (json.dumps(data), key))
        connection.commit()
    connection.close()


def try_open(label, change=None, source="testduel.gpkg", units=None, raw=None):
    import Rhino

    control().close_link()
    clear_rhino()
    doc().ModelUnitSystem = units or Rhino.UnitSystem.Meters
    copy = os.path.join(WORK, f"{label}-{time.time_ns()}.gpkg")
    if raw is not None:
        open(copy, "wb").write(raw)
    else:
        shutil.copy(os.path.join(SHOWCASE, source), copy)
        tidy(copy, change)
    before = len(control().state.issues)
    ok = control().open_link(copy)
    return {"ok": bool(ok), "issues": [(i.code, i.message[:110]) for i in control().state.issues[before:]], "path": copy}


def the_showcase_files_open():
    seen = {name: try_open(name[:-5], source=name) for name in ("testdel.gpkg", "testduel.gpkg")}
    expect(all(v["ok"] for v in seen.values()), str(seen))
    return seen


def old_and_odd_coordinate_systems_in_a_link_file_still_open():
    seen = {text: try_open("crs", lambda d, t=text: d.update(crs=t)) for text in ("EPSG:900913", "epsg:32730", "32730", "urn:ogc:def:crs:EPSG::32730")}
    expect(all(v["ok"] for v in seen.values()), str({k: v["issues"] for k, v in seen.items()}))


def odd_files_get_words_and_not_a_crash():
    from osgeo import ogr
    import Rhino

    plain = os.path.join(WORK, f"plain-{time.time_ns()}.gpkg")
    source = ogr.GetDriverByName("GPKG").CreateDataSource(plain)
    source.CreateLayer("roads", geom_type=ogr.wkbLineString)
    source = None
    missing = os.path.join(WORK, "does-not-exist.gpkg")
    if os.path.exists(missing):
        os.remove(missing)
    cases = {"empty": try_open("empty", raw=b""), "text": try_open("text", raw=b"hello not a database" * 50),
             "no origin": try_open("noorigin", lambda d: d.pop("origin")), "bad value": try_open("badjson", lambda d: d.update(origin="x"))}
    control().close_link()
    cases["missing"] = {"ok": control().open_link(missing), "issues": [(i.code, i.message) for i in control().state.issues[-1:]]}
    cases["plain"] = {"ok": control().open_link(plain), "issues": [(i.code, i.message) for i in control().state.issues[-1:]]}
    for name, found in cases.items():
        expect(not found["ok"] and found["issues"], f"{name}: {found}")
    expect("not found" in cases["missing"]["issues"][0][1], str(cases["missing"]))
    expect("not a GeoPackage" in cases["empty"]["issues"][0][1] and "not a GeoPackage" in cases["text"]["issues"][0][1], str(cases))
    expect("not a link" in cases["plain"]["issues"][0][1] and "Import map file" in cases["plain"]["issues"][0][1], str(cases["plain"]))
    return {k: v["issues"] for k, v in cases.items()}


def a_model_in_other_units_is_offered_a_switch():
    import Rhino

    found = try_open("units", source="testdel.gpkg", units=Rhino.UnitSystem.Millimeters)
    expect(not found["ok"] and found["issues"][0][0] == "E_LINK_UNITS", str(found))
    offer = control().link_offer()
    expect(offer and offer[1] == "match_units" and "Meters" in offer[0], str(offer))
    expect(control().match_units_and_open(), str(control().state.issues[-2:]))
    expect(str(doc().ModelUnitSystem) == "Meters" and control().state.link.value != "none", "the model was not switched and opened")


def a_link_opened_in_a_model_without_its_objects_does_not_delete_qgis():
    found = try_open("mismatch", source="testduel.gpkg")
    expect(found["ok"] and [c for c, _ in found["issues"]] == ["W_MODEL_MISMATCH"], str(found))
    offer = control().link_offer()
    expect(offer and offer[1] == "adopt_qgis", str(offer))
    control().preview()
    expect("delete" in control().state.link_summary, "the preview should show the danger first: " + control().state.link_summary)
    expect(control().start_over_from_qgis(), str(control().state.issues[-2:]))
    control().preview()
    summary = control().state.link_summary
    expect("create in rhino" in summary and "delete" not in summary, summary)
    return {"summary": summary}


def the_close_button_saves_and_closes_the_link():
    from qgis.core import QgsFeature, QgsGeometry, QgsPointXY, QgsVectorLayer

    found = try_open("close", source="testdel.gpkg")
    expect(found["ok"], str(found))
    layer = link().qgis.layers["rhino_points"]
    before = layer.featureCount()
    layer.startEditing()
    feature = QgsFeature(layer.fields())
    feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(500010, 4500010)))
    layer.addFeature(feature)
    expect(layer.isModified(), "the test edit was not made")
    expect(control().end_link(), str(control().state.issues[-2:]))
    expect(control().state.link.value == "none" and not control().state.link_name, str(control().state))
    again = QgsVectorLayer(found["path"] + "|layername=rhino_points", "check", "ogr")
    expect(again.featureCount() == before + 1, f"{again.featureCount()} features saved, expected {before + 1}")
    expect(not control().end_link(), "closing with no link must do nothing")
    # a link can be opened again at once, and twice over does not double the layers
    expect(control().open_link(found["path"]) and control().open_link(found["path"]), str(control().state.issues[-2:]))
    expect(len(link().qgis.layers) == 3, str(list(link().qgis.layers)))
    control().close_link()


def rhino_can_show_the_same_numbers_as_the_map():
    import Rhino.Geometry as rg

    control().close_link()
    clear_rhino()
    made = doc().Objects.AddPoint(rg.Point3d(10, 20, 0))
    options = control().quick_link_options()
    expect(control().quick_link(os.path.join(WORK, f"same-{time.time_ns()}.gpkg"), "EPSG:32635", [500000, 4500000, 0],
                                [l["path"] for l in options["layers"]]), str(control().state.issues[-3:]))
    expect(any(link().state.object_ids.values()), "the point was not linked")
    old = link().settings.origin
    request = {"model_point": (0, 0, 0), "map_point": (0, 0, 0), "rotation": 0.0, "keep": "map"}
    plan = control().preview_anchor(**request)
    expect(plan is not None, str(control().state.issues[-2:]))
    expect(control().move_anchor(**request), str(control().state.issues[-2:]))
    expect(tuple(link().settings.origin) == (0.0, 0.0, 0.0), f"origin is {link().settings.origin}")
    where = doc().Objects.FindId(made).Geometry.Location
    expect(abs(where.X - (old[0] + 10)) < 1e-6 and abs(where.Y - (old[1] + 20)) < 1e-6,
           f"Rhino shows {where.X}, {where.Y}: not the map's numbers {old[0] + 10}, {old[1] + 20}")
    return {"point in Rhino": (where.X, where.Y)}


def qgis_shows_the_numbers_rhino_shows():
    from qgis.core import Qgis, QgsCoordinateReferenceSystem, QgsProject

    control().close_link()
    QgsProject.instance().setCrs(QgsCoordinateReferenceSystem("EPSG:4326"))     # a map in degrees, as in the screenshot
    display = QgsProject.instance().displaySettings()
    before = (display.coordinateType(), display.coordinateCrs().authid())
    found = try_open("coords", source="testduel.gpkg")
    expect(found["ok"], str(found))
    display = QgsProject.instance().displaySettings()
    expect(display.coordinateType() == Qgis.CoordinateDisplayType.CustomCrs and display.coordinateCrs().authid() == "EPSG:32730",
           f"the status bar would show {display.coordinateType()} {display.coordinateCrs().authid()}")
    control().close_link()
    display = QgsProject.instance().displaySettings()
    expect((display.coordinateType(), display.coordinateCrs().authid()) == before, "the coordinate display was not put back")


run([install_and_start, the_showcase_files_open, old_and_odd_coordinate_systems_in_a_link_file_still_open, odd_files_get_words_and_not_a_crash,
     a_model_in_other_units_is_offered_a_switch, a_link_opened_in_a_model_without_its_objects_does_not_delete_qgis,
     the_close_button_saves_and_closes_the_link,
     rhino_can_show_the_same_numbers_as_the_map,
     qgis_shows_the_numbers_rhino_shows])
