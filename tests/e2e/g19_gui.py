"""Rasters both ways, and the link file opened without the plugin's help.

Run through spikes/m1_run_cycles.py with suite g19 and a NEW profile folder.
"""
import os

exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())

COLOURS = {(0, 0): (200, 30, 30), (1, 0): (30, 200, 30), (0, 1): (30, 30, 200), (1, 1): (220, 220, 40)}


def start():
    import Rhino.Geometry as rg

    doc().Layers.SetCurrentLayerIndex(rhino_layer("Work"), True)
    doc().Objects.AddBrep(rg.Box(rg.BoundingBox(rg.Point3d(0, 0, 0), rg.Point3d(10, 8, 6))).ToBrep())
    doc().Objects.AddLine(rg.Point3d(0, 20, 0), rg.Point3d(10, 20, 0))
    options = control().quick_link_options()
    ctx["path"] = os.path.join(WORK, f"raster-{time.time_ns()}.gpkg")
    expect(control().quick_link(ctx["path"], "EPSG:32635", [500000, 4500000, 0],
                                [l["path"] for l in options["layers"]], go_live=True),
           str(control().state.issues[-3:]))
    wait(1.5)


def make_source():
    """40 x 20 pixels of 2 m: four coloured quarters, its top left at (500100, 4500140)."""
    from osgeo import gdal, osr
    from qgis.core import QgsRasterLayer

    path = os.path.join(WORK, f"quarters-{time.time_ns()}.tif")
    dataset = gdal.GetDriverByName("GTiff").Create(path, 40, 20, 3, gdal.GDT_Byte)
    dataset.SetGeoTransform((500100, 2, 0, 4500140, 0, -2))
    crs = osr.SpatialReference()
    crs.ImportFromEPSG(32635)
    dataset.SetProjection(crs.ExportToWkt())
    for (column, row), colour in COLOURS.items():
        for band, value in enumerate(colour):
            dataset.GetRasterBand(band + 1).WriteRaster(column * 20, row * 10, 20, 10, bytes([value]) * 200)
    dataset = None
    layer = QgsRasterLayer(path, "quarters", "gdal")
    expect(layer.isValid())
    QgsProject.instance().addMapLayer(layer)


def colour_at(raster, x, y):
    from qgis.core import QgsPointXY

    found = []
    for band in (1, 2, 3):
        value, ok = raster.dataProvider().sample(QgsPointXY(x, y), band)
        expect(ok, f"no value at {x}, {y}")
        found.append(value)
    return found


def a_qgis_raster_reaches_rhino():
    make_source()
    features = sum(layer(t).featureCount() for t in link().qgis.layers)
    result = control().raster("to_rhino", name="quarters")
    expect(result, str(control().state.issues[-3:]))
    picture = next(o for o in objects() if o.IsPictureFrame)
    box = picture.Geometry.GetBoundingBox(True)
    got = (box.Min.X, box.Min.Y, box.Max.X, box.Max.Y)
    wanted = (100, 100, 180, 140)
    expect(max(abs(a - b) for a, b in zip(got, wanted)) < 2.01, f"picture at {got}")
    wait(2.0)
    expect(control().live.running, control().state.link_summary)
    expect(sum(layer(t).featureCount() for t in link().qgis.layers) == features,
           "the picture was mirrored as an object")
    # sending again replaces the picture
    expect(control().raster("to_rhino", name="quarters"))
    expect(sum(1 for o in objects() if o.IsPictureFrame) == 1, "the old picture stayed")
    return {"extent": result["extent"], "model box": got}


def a_rhino_picture_reaches_qgis():
    from qgis.core import QgsProject

    picture = next(o for o in objects() if o.IsPictureFrame)
    doc().Objects.UnselectAll()
    picture.Select(True)
    result = control().raster("pictures_to_qgis")
    expect(result and result["layers"] and not result["problems"],
           f"{result} {[i.message for i in control().state.issues[-3:]]}")
    made = next(l for l in QgsProject.instance().mapLayers().values() if l.name() == result["layers"][0])
    expect(made.crs().authid() == "EPSG:32635", made.crs().authid())
    source = next(l for l in QgsProject.instance().mapLayers().values() if l.name() == "quarters")
    checked = {}
    # the middle of every quarter, so that the picture is neither moved, mirrored nor upside down
    for column, row in COLOURS:
        x, y = 500100 + 20 + column * 40, 4500140 - 10 - row * 20
        expected, found = colour_at(source, x, y), colour_at(made, x, y)
        checked[f"{column}{row}"] = (expected, found)
        shown = colour_at(made, x, y)
        order = sorted(range(3), key=lambda b: expected[b])
        expect(shown[order[2]] > shown[order[0]] + 60, f"quarter {column},{row}: {expected} became {found}")
    extent = made.extent()
    expect(abs(extent.xMinimum() - 500100) < 2.01 and abs(extent.yMaximum() - 4500140) < 2.01, extent.toString())
    return checked


def rhino_surfaces_become_heights():
    from qgis.core import QgsPointXY, QgsProject

    solid = next(o for o in objects() if o.Geometry.GetType().Name == "Brep" and not o.IsPictureFrame)
    doc().Objects.UnselectAll()
    solid.Select(True)
    result = control().raster("heights_to_qgis", spacing=1.0)
    expect(result, str(control().state.issues[-3:]))
    expect((result["columns"], result["rows"], result["filled"]) == (10, 8, 80), str(result))
    made = next(l for l in QgsProject.instance().mapLayers().values() if l.name() == result["layers"][0])
    value, ok = made.dataProvider().sample(QgsPointXY(500005.5, 4500004.5), 1)
    expect(ok and abs(value - 6) < 1e-4, f"{value} {ok}")
    too_fine = control().raster("heights_to_qgis", spacing=0.001)
    expect(too_fine is None and "at least" in control().state.issues[-1].message, str(too_fine))
    doc().Objects.UnselectAll()
    expect(control().raster("heights_to_qgis", spacing=1.0) is None)
    control().clear_issues()
    return result["report"]


def through_the_grasshopper_calls():
    import base64
    import json

    from rhino_inside_qgis.app.bridge import Bridge

    solid = next(o for o in objects() if o.Geometry.GetType().Name == "Brep" and not o.IsPictureFrame)
    blob = base64.b64encode(link().rhino.encode(solid.Geometry)).decode("ascii")
    bridge = Bridge(control(), None)
    for call, args in (("raster_to_rhino", {"name": "quarters"}),
                       ("raster_from_geometry", {"geometry": [blob], "spacing": 2.0, "name": "from_gh"})):
        reply = json.loads(bridge.handle("gh", json.dumps({"call": call, "args": args})))
        expect(reply["ok"], f"{call}: {reply}")


def the_file_alone_shows_the_same():
    from qgis.core import QgsProviderRegistry, QgsVectorLayer

    for table in link().qgis.layers:
        if layer(table).isEditable():
            expect(layer(table).commitChanges(), str(layer(table).commitErrors()))
    path = ctx["path"]
    control().set_live(False)
    control().close_link()
    QgsProject.instance().removeAllMapLayers()
    offered = [d.name() for d in QgsProviderRegistry.instance().querySublayers(path)]
    expect(offered and not [n for n in offered if n.startswith("rq_") or n == "layer_styles"], str(offered))
    shown = {}
    for name in offered:
        item = QgsVectorLayer(f"{path}|layername={name}", name, "ogr")
        expect(item.isValid(), name)
        if item.isSpatial():
            expect(item.renderer3D() is not None, f"{name} has no 3D view when opened by itself")
            index = item.fields().indexOf("rq_meta")
            expect(index < 0 or item.editorWidgetSetup(index).type() == "Hidden", f"{name} shows system fields")
            shown[name] = item.featureCount()
    expect(sum(shown.values()) == 2, str(shown))
    expect(control().open_link(path), str(control().state.issues[-3:]))
    expect(control().preview().is_empty, "reopening left something to do")
    return {"offered": offered}


def closing_after_a_layer_was_removed():
    """QGIS removes its layers before it unloads plugins; closing the link must cope."""
    table = next(t for t in link().qgis.layers if layer(t).featureCount())
    QgsProject.instance().removeMapLayer(layer(table).id())
    wait(1.0)
    errors = len([i for i in control().state.issues if "E_UNEXPECTED" in i.code])
    plugin().unload()
    plugin().initGui()
    return {"removed": table, "errors before": errors}


def install():
    install_and_start()


run([install, start, a_qgis_raster_reaches_rhino, a_rhino_picture_reaches_qgis, rhino_surfaces_become_heights,
     through_the_grasshopper_calls, the_file_alone_shows_the_same, closing_after_a_layer_was_removed])
