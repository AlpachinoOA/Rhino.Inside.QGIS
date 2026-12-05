"""One-click "New link" from the Rhino window, on a model drawn on its own layers.

Run through spikes/m1_run_cycles.py with suite g13 and a NEW profile folder.
"""
import json
import math
import os

exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())

from qgis.core import QgsCoordinateTransform, QgsPointXY, QgsRectangle  # noqa: E402


def call(command, **args):
    from rhino_inside_qgis.app.bridge import Bridge

    return json.loads(Bridge(control(), None).handle(command, json.dumps(args)))


def reset():
    control().close_link()
    clear_rhino()
    for item in list(QgsProject.instance().mapLayers().values()):
        if item.isEditable():
            item.rollBack()
        QgsProject.instance().removeMapLayer(item.id())


def view(crs, xmin, ymin, xmax, ymax):
    canvas = iface.mapCanvas()
    canvas.setDestinationCrs(QgsCoordinateReferenceSystem(crs))
    canvas.setExtent(QgsRectangle(xmin, ymin, xmax, ymax))


def add(path, shape, **text):
    doc().Objects.Add(shape, attributes_on(path, **text))


def model(offset=(0.0, 0.0)):
    import Rhino.Geometry as rg
    from System.Collections.Generic import List

    x, y = offset
    add("Site::Roads", rg.LineCurve(rg.Point3d(x, y, 0), rg.Point3d(x + 40, y, 0)), name="road")
    add("Buildings", rg.Box(rg.BoundingBox(rg.Point3d(x + 5, y + 5, 0), rg.Point3d(x + 15, y + 12, 9))).ToBrep(),
        name="block")
    corners = List[rg.Point3d]()
    for dx, dy in ((20, 5), (30, 5), (30, 12), (20, 12), (20, 5)):
        corners.Add(rg.Point3d(x + dx, y + dy, 0))
    add("Buildings", rg.PolylineCurve(corners), name="outline")
    add("Ağaçlar", rg.Point(rg.Point3d(x + 2.5, y + 20.25, 1.5)), name="tree")


def paths_of():
    return {o.Attributes.GetUserString("name"): str(doc().Layers[o.Attributes.LayerIndex].FullPath)
            for o in objects()}


def suggestions_when_the_project_is_in_degrees():
    reset()
    QgsProject.instance().setCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
    view("EPSG:4326", 28.99, 40.99, 29.01, 41.01)
    model()
    found = call("quick_options")
    expect(found["ok"], str(found))
    options = found["options"]
    expect(options["crs"] == "EPSG:32635" and "check" in options["crsNote"], str(options))
    here = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4326"),
                                  QgsCoordinateReferenceSystem("EPSG:32635"),
                                  QgsProject.instance()).transform(QgsPointXY(29.0, 41.0))
    expect(math.dist(options["origin"][:2], (here.x(), here.y())) < 200, str(options["origin"]))
    layers = {l["path"]: (l["count"], l["families"]) for l in options["layers"]}
    expect(layers == {"Ağaçlar": (1, ["point"]), "Buildings": (2, ["line", "polygon"]),
                      "Site::Roads": (1, ["line"])}, str(layers))
    expect(options["path"] == "", "an unsaved model has no default file")
    # a whole-world view says nothing about the place
    view("EPSG:4326", -180, -90, 180, 90)
    expect(call("quick_options")["options"]["crs"] == "", "guessed a zone from a world view")
    ctx["options"] = options
    return options


def typing_a_coordinate_system_gives_suggestions():
    view("EPSG:4326", 28.99, 40.99, 29.01, 41.01)

    def search(text):
        return call("crs_search", text=text)["results"]

    exact = search("32635")
    expect(exact[0]["code"] == "EPSG:32635" and "UTM zone 35N" in exact[0]["name"] and exact[0]["here"]
           and "Units: met" in exact[0]["details"] and "Covers the middle" in exact[0]["details"], str(exact[:2]))
    expect(search("epsg:32635")[0]["code"] == "EPSG:32635")
    partial = search("326")
    expect(len(partial) == 12 and all(r["code"].startswith("EPSG:326") for r in partial) and partial[0]["here"],
           str([r["code"] for r in partial]))
    by_name = search("turef tm30")
    expect(any(r["code"] == "EPSG:5254" for r in by_name), str([r["code"] for r in by_name]))
    nothing_typed = search("")
    expect("EPSG:32635" in [r["code"] for r in nothing_typed] and nothing_typed[0]["here"], str(nothing_typed))
    expect(search("4326") == [] or all(r["code"] != "EPSG:4326" for r in search("4326")), "degrees offered")
    expect(search("zzzz'; drop table tbl_srs; --") == [] and search("32635"), "odd text broke the search")
    began = time.perf_counter()
    search("U")
    return {"one letter takes seconds": round(time.perf_counter() - began, 2),
            "turef": [r["code"] for r in by_name][:5]}


def one_click_links_the_models_own_layers():
    view("EPSG:4326", 28.99, 40.99, 29.01, 41.01)
    options = ctx["options"]
    before = paths_of()
    path = os.path.join(WORK, f"quick-{time.time_ns()}")
    request = {"path": path, "crs": options["crs"], "origin": options["origin"],
               "layers": [l["path"] for l in options["layers"]], "drawing_layers": False, "go_live": False,
               "auto_save": True}
    done = call("quick_link", request=request)
    expect(done["ok"], str(done) + str(control().state.issues[-3:]))
    ctx["path"] = path + ".gpkg"
    tables = sorted(link().qgis.layers)
    expect(len(tables) == 4 and "Roads" in tables and "Ağaçlar" in tables
           and {"Buildings_lines", "Buildings_polygons"} <= set(tables), str(tables))
    expect(paths_of() == before, "objects were moved to other Rhino layers")
    expect(not [l for l in link().qgis.all_layers() if l.isModified()], "not saved in QGIS")
    origin = link().settings.origin
    tree = next(layer("Ağaçlar").getFeatures()).geometry().vertexAt(0)
    expect(math.dist((tree.x(), tree.y(), tree.z()), (origin[0] + 2.5, origin[1] + 20.25, 1.5)) < 1e-6,
           f"{tree.x()} {tree.y()} {tree.z()}")
    expect([layer(t).featureCount() for t in ("Roads", "Buildings_lines", "Buildings_polygons", "Ağaçlar")]
           == [1, 1, 1, 1], str({t: layer(t).featureCount() for t in tables}))
    # Rhino's Earth Anchor Point is the latitude and longitude of Rhino's 0,0,0, and the map origin it came from
    from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsPointXY, QgsProject
    from rhino_inside_qgis.rhino_adapter.side import active_document
    anchor = active_document().EarthAnchorPoint
    there = QgsCoordinateTransform(QgsCoordinateReferenceSystem(options["crs"]), QgsCoordinateReferenceSystem("EPSG:4326"),
                                   QgsProject.instance()).transform(QgsPointXY(origin[0], origin[1]))
    expect(abs(anchor.EarthBasepointLatitude - there.y()) < 1e-9 and abs(anchor.EarthBasepointLongitude - there.x()) < 1e-9,
           f"anchor {anchor.EarthBasepointLatitude} {anchor.EarthBasepointLongitude} is not {there.y()} {there.x()}")
    expect(anchor.ModelBasePoint.DistanceTo(__import__("Rhino").Geometry.Point3d(0, 0, 0)) < 1e-12, "the anchor is not at 0,0,0")
    settled("quick link")
    return {"tables": tables, "summary": control().state.link_summary}


def pictures_show_with_their_image_in_the_exact_place():
    from osgeo import gdal
    from qgis.core import QgsProject, QgsRasterLayer
    from qgis.PyQt.QtGui import QImage, qRgba
    import Rhino.Geometry as rg
    from System import Guid
    from rhino_inside_qgis import pictures
    from rhino_inside_qgis.rhino_adapter.side import active_document

    image = QImage(4, 3, QImage.Format_ARGB32)
    image.fill(qRgba(200, 50, 20, 255))
    source = os.path.join(WORK, "linked_picture.png")
    expect(image.save(source), "the test picture was not saved")
    angle = math.radians(20)
    low = (3.25, 4.5, 0.0)
    across = rg.Vector3d(math.cos(angle) * 20.0, math.sin(angle) * 20.0, 0.0)
    up = rg.Vector3d(-math.sin(angle) * 15.0, math.cos(angle) * 15.0, 0.0)
    made = active_document().Objects.AddPictureFrame(rg.Plane(rg.Point3d(*low), across, up), source, False, 20.0, 15.0, True, True)
    expect(made != Guid.Empty, "Rhino did not make the picture")
    files = pictures.refresh(link())
    expect(len(files) == 1, str(files))
    layers = [l for l in QgsProject.instance().mapLayers().values() if isinstance(l, QgsRasterLayer) and l.source().lower().endswith(".tif")]
    expect(len(layers) == 1 and layers[0].isValid(), "the picture is not in the QGIS project")
    again = pictures.refresh(link())
    expect(again == files and len([l for l in QgsProject.instance().mapLayers().values() if isinstance(l, QgsRasterLayer)]) == 1,
           "a second sync must not add the picture again")
    origin = link().settings.origin
    dataset = gdal.Open(files[0])
    # a turned picture is written on the north-up grid (every map program draws that the same way), exactly covering the picture
    corners = [(origin[0] + low[0] + dx, origin[1] + low[1] + dy) for dx, dy in (
        (0, 0), (across.X, across.Y), (up.X, up.Y), (across.X + up.X, across.Y + up.Y))]
    west, east = min(c[0] for c in corners), max(c[0] for c in corners)
    south, north = min(c[1] for c in corners), max(c[1] for c in corners)
    gt = dataset.GetGeoTransform()
    expect(gt[2] == 0 and gt[4] == 0 and gt[5] < 0 and gt[1] > 0, f"not north-up: {gt}")
    error = max(abs(gt[0] - west), abs(gt[3] - north))
    expect(error < 1e-9, f"the picture is {error} m off: {gt}")
    expect(gt[0] + gt[1] * dataset.RasterXSize >= east - 1e-9 and gt[3] + gt[5] * dataset.RasterYSize <= south + 1e-9
           and gt[1] * dataset.RasterXSize - (east - west) < 2 * gt[1], "the raster does not cover the picture exactly")
    middle = (origin[0] + low[0] + (across.X + up.X) / 2, origin[1] + low[1] + (across.Y + up.Y) / 2)
    col, row = int((middle[0] - gt[0]) / gt[1]), int((gt[3] - middle[1]) / -gt[5])
    centre = [int(dataset.GetRasterBand(k + 1).ReadAsArray(col, row, 1, 1)[0][0]) for k in range(4)]
    expect(all(abs(c - w) <= 20 for c, w in zip(centre[:3], (200, 50, 20))) and centre[3] == 255, f"the middle of the picture is {centre}")   # smoothing may shift a tiny test image a little
    corner = int(dataset.GetRasterBand(4).ReadAsArray(0, 0, 1, 1)[0][0])
    expect(corner == 0, "the empty corner of a turned picture must be transparent")
    return {"position error (m)": error}


def a_picture_that_is_moved_turned_or_scaled_follows_in_qgis_live():
    import time
    import Rhino.Geometry as rg
    from qgis.core import QgsProject, QgsRasterLayer
    from rhino_inside_qgis.rhino_adapter.side import active_document

    document = active_document()
    made = next(o for o in document.Objects if o.IsPictureFrame and not o.Attributes.GetUserString("rq_raster"))

    def shown():
        layers = [l for l in QgsProject.instance().mapLayers().values() if isinstance(l, QgsRasterLayer) and l.source().lower().endswith(".tif")]
        expect(layers, "no picture in QGIS")
        newest = max(layers, key=lambda l: os.path.getmtime(l.source()))
        shown.pixel = max(newest.rasterUnitsPerPixelX(), newest.rasterUnitsPerPixelY())
        return newest.extent()

    def wanted():
        box = document.Objects.FindId(made.Id).Geometry.GetBoundingBox(True)
        origin = link().settings.origin
        return (box.Min.X + origin[0], box.Min.Y + origin[1], box.Max.X + origin[0], box.Max.Y + origin[1])

    def follows(what):
        end = time.time() + 8
        while time.time() < end:
            wait(0.25)
            got, want = shown(), wanted()
            if max(abs(got.xMinimum() - want[0]), abs(got.yMinimum() - want[1]),
                   abs(got.xMaximum() - want[2]), abs(got.yMaximum() - want[3])) < 2 * shown.pixel:   # the picture is written on whole pixels, so at most two of them
                return
        from rhino_inside_qgis import pictures
        c = control()
        info = (getattr(c, "_pictures_at", None), c._transferring, c._link is not None, pictures.changed())
        pictures.refresh(link())
        info += (shown().toString(),)
        raise AssertionError(f"{info} {what}: QGIS shows {shown().toString()} but Rhino has {wanted()}")

    follows("start")
    centre = document.Objects.FindId(made.Id).Geometry.GetBoundingBox(True).Center
    for label, change in (("moved", rg.Transform.Translation(40, -25, 0)),
                          ("turned", rg.Transform.Rotation(0.6, rg.Vector3d.ZAxis, centre)),
                          ("scaled along one axis", rg.Transform.Scale(rg.Plane(centre, rg.Vector3d.XAxis, rg.Vector3d.YAxis), 1.8, 0.5, 1.0))):
        expect(document.Objects.Transform(made.Id, change, True) != __import__("System").Guid.Empty, label)
        follows(label)
    return {"checked": "moved, turned, scaled"}


def a_very_large_picture_is_prepared_in_the_background_and_can_be_made_smaller():
    import time
    import Rhino.Geometry as rg
    from System import Guid
    from osgeo import gdal
    from qgis.core import QgsProject, QgsRasterLayer
    from qgis.PyQt.QtGui import QImage, qRgba
    from rhino_inside_qgis import pictures
    from rhino_inside_qgis.rhino_adapter.side import active_document

    image = QImage(4300, 4000, QImage.Format_ARGB32)      # over 16 million pixels
    image.fill(qRgba(10, 120, 200, 255))
    source = os.path.join(WORK, "large_picture.png")
    expect(image.save(source), "the large test picture was not saved")
    document = active_document()
    made = document.Objects.AddPictureFrame(rg.Plane(rg.Point3d(500, 500, 0), rg.Vector3d.XAxis, rg.Vector3d.YAxis), source, False, 43.0, 40.0, True, True)
    expect(made != Guid.Empty, "Rhino did not make the large picture")

    def mine():
        tail = made.ToString("N")[:8] + ".tif"
        return [l for l in QgsProject.instance().mapLayers().values() if isinstance(l, QgsRasterLayer) and l.source().lower().endswith(tail)]

    def width_when_ready(seconds=40):
        end = time.time() + seconds
        while time.time() < end:
            wait(0.4)
            for layer in mine():
                if layer.isValid():
                    return layer.width()
        return 0

    began = time.time()
    control().set_downsample_pictures(True)      # looks at the pictures at once
    expect(time.time() - began < 4.0, f"the large picture held the app for {time.time() - began:.1f} s")
    expect(width_when_ready() == 4096, f"the picture should come in at 4096 pixels, it is {width_when_ready(1)}")
    control().set_downsample_pictures(False)
    end = time.time() + 40
    while time.time() < end and not (mine() and mine()[0].width() == 4300):
        wait(0.4)
    expect(mine() and mine()[0].width() == 4300, f"the full size picture did not come back: {[l.width() for l in mine()]}")
    for layer in mine():
        QgsProject.instance().removeMapLayer(layer.id())
    document.Objects.Delete(made, True)
    return {"checked": "background write, 4096 downsample, full size again"}


def a_qgis_raster_comes_to_rhino_and_does_not_bounce_back():
    from osgeo import gdal, osr
    from qgis.core import QgsProject, QgsRasterLayer
    from rhino_inside_qgis import pictures
    from rhino_inside_qgis.rhino_adapter.side import active_document

    origin = link().settings.origin
    crs = options_crs = link().settings.crs
    west, north = origin[0] + 100.0, origin[1] + 200.0
    path = os.path.join(WORK, "qgis_raster.tif")
    dataset = gdal.GetDriverByName("GTiff").Create(path, 4, 3, 3, gdal.GDT_Byte)
    dataset.SetGeoTransform((west, 10.0, 0.0, north, 0.0, -10.0))
    reference = osr.SpatialReference()
    reference.SetFromUserInput(crs if crs.startswith("EPSG") else "EPSG:32635")
    dataset.SetProjection(reference.ExportToWkt())
    for band in range(3):
        dataset.GetRasterBand(band + 1).WriteArray(__import__("numpy").full((3, 4), 60 + band * 50, dtype="uint8"))
    dataset = None
    layer = QgsRasterLayer(path, "testraster", "gdal")
    expect(layer.isValid(), "the test raster cannot be opened")
    QgsProject.instance().addMapLayer(layer)
    done = control().raster("to_rhino", name="testraster")
    expect(done is not None and done["extent"], str(control().state.issues[-3:]))
    document = active_document()
    found = list(document.Objects.FindByUserString("rq_raster", "testraster", False))
    expect(len(found) == 1 and found[0].IsPictureFrame, "the raster did not arrive as one picture")
    box = found[0].Geometry.GetBoundingBox(True)
    expect(abs(box.Min.X - 100.0) < 1e-6 and abs(box.Max.X - 140.0) < 1e-6 and abs(box.Max.Y - 200.0) < 1e-6
           and abs(box.Min.Y - 170.0) < 1e-6, f"the picture lies at {box.Min} to {box.Max}")
    before = len([l for l in QgsProject.instance().mapLayers().values() if isinstance(l, QgsRasterLayer)])
    pictures.refresh(link())
    after = len([l for l in QgsProject.instance().mapLayers().values() if isinstance(l, QgsRasterLayer)])
    expect(before == after, "a picture that shows a QGIS raster was sent back to QGIS")
    return {"extent": done["extent"]}


def drawing_on_your_own_layer_keeps_syncing_live():
    import Rhino.Geometry as rg

    expect(control().set_live(True, "both"), str(control().state.issues[-2:]))
    wait(1.0)
    add("Site::Roads", rg.LineCurve(rg.Point3d(0, 30, 0), rg.Point3d(25, 30, 0)), name="new road")
    for _ in range(100):
        if layer("Roads").featureCount() == 2 and not layer("Roads").isModified():
            break
        wait(0.1)
    expect(layer("Roads").featureCount() == 2, "a new object on an own layer did not arrive")
    expect(not layer("Roads").isModified(), "auto-save did not save it")
    control().set_live(False)


def a_saved_model_gets_a_file_name_and_go_live_works():
    import Rhino

    reset()
    QgsProject.instance().setCrs(QgsCoordinateReferenceSystem("EPSG:32635"))
    view("EPSG:32635", 500000, 4500000, 500400, 4500300)
    model()
    saved = os.path.join(WORK, f"tower-{time.time_ns()}.3dm")
    Rhino.RhinoApp.RunScript(doc().RuntimeSerialNumber, f'_-SaveAs "{saved}" _Enter', False)
    wait(1.0)
    for key in ("RhinoQgis.Gis.ModelCrs", "RhinoQgis.Gis.Origin"):  # a model that has no coordinate system yet
        doc().Strings.Delete(key)
    options = call("quick_options")["options"]
    expect(options["path"].lower() == (saved[:-4] + "_link.gpkg").lower(), options["path"])
    expect(options["crs"] == "EPSG:32635" and options["crsNote"] == "from the QGIS project", str(options))
    expect(options["origin"] == [500200.0, 4500200.0, 0.0] or options["origin"][:2] ==
           [500200.0, 4500100.0] or math.dist(options["origin"][:2], (500200, 4500150)) <= 71,
           str(options["origin"]))
    request = {"path": options["path"], "crs": options["crs"], "origin": options["origin"],
               "layers": ["Buildings"], "drawing_layers": True, "go_live": True, "auto_save": True}
    expect(call("quick_link", request=request)["ok"], str(control().state.issues[-3:]))
    expect(control().live.running, "not live")
    expect({"rhino_points", "rhino_lines", "rhino_polygons"} <= set(link().qgis.layers),
           str(list(link().qgis.layers)))
    expect(sum(layer(t).featureCount() for t in link().qgis.layers) == 2, "only the chosen layer is linked")
    control().set_live(False)
    again = call("quick_options")["options"]
    expect(again["path"].endswith("_link_2.gpkg"), f"would overwrite: {again['path']}")


def a_model_in_map_coordinates_stays_where_it_is():
    reset()
    model((612345.0, 4512345.0))
    for key in ("RhinoQgis.Gis.ModelCrs", "RhinoQgis.Gis.Origin"):  # a model that has no coordinate system yet
        doc().Strings.Delete(key)
    options = call("quick_options")["options"]
    expect(options["origin"] == [0.0, 0.0, 0.0] and "map coordinates" in options["originNote"], str(options))
    path = os.path.join(WORK, f"mapcoords-{time.time_ns()}.gpkg")
    request = {"path": path, "crs": "EPSG:32635", "origin": [0, 0, 0], "layers": ["Ağaçlar"],
               "drawing_layers": False, "go_live": False, "auto_save": True}
    expect(call("quick_link", request=request)["ok"], str(control().state.issues[-3:]))
    tree = next(layer("Ağaçlar").getFeatures()).geometry().vertexAt(0)
    expect((tree.x(), tree.y(), tree.z()) == (612347.5, 4512365.25, 1.5), f"{tree.x()} {tree.y()}")
    expect("W_FAR_FROM_ORIGIN" not in [i.code for i in control().state.issues], str(control().state.issues))


def mistakes_are_explained_and_change_nothing():
    reset()
    model()
    good = {"path": os.path.join(WORK, f"bad-{time.time_ns()}.gpkg"), "crs": "EPSG:32635",
            "origin": [500000, 4500000, 0], "layers": ["Buildings"], "drawing_layers": False,
            "go_live": False, "auto_save": True}
    for change, needle in (({"crs": "EPSG:4326"}, "projected"), ({"crs": "nonsense"}, "projected"),
                           ({"path": "Z:\\nowhere\\x.gpkg"}, "folder"), ({"layers": ["Gone"]}, "no longer"),
                           ({"path": ""}, "Choose where")):
        reply = call("quick_link", request=dict(good, **change))
        expect(not reply["ok"] and needle in reply["error"], f"{change}: {reply}")
        expect(link() is None and not os.path.exists(good["path"]), f"{change} left something behind")


def an_empty_model_gets_drawing_layers():
    reset()
    path = os.path.join(WORK, f"empty-{time.time_ns()}.gpkg")
    request = {"path": path, "crs": "EPSG:32635", "origin": [500000, 4500000, 0], "layers": [],
               "drawing_layers": False, "go_live": False, "auto_save": True}
    expect(call("quick_link", request=request)["ok"], str(control().state.issues[-3:]))
    expect(sorted(link().qgis.layers) == ["rhino_lines", "rhino_points", "rhino_polygons"])


def picture(window_type, options):
    """A picture of the window's content, to check the layout."""
    import clr
    import System
    import Eto.Forms as forms
    import Eto.Drawing as drawing
    from System.Text.Json import JsonDocument
    from Rhino.UI import RhinoEtoApp

    clr.AddReference("PresentationCore")
    clr.AddReference("PresentationFramework")
    clr.AddReference("WindowsBase")
    from System.IO import FileMode, FileStream
    from System.Windows.Media import PixelFormats
    from System.Windows.Media.Imaging import BitmapFrame, PngBitmapEncoder, RenderTargetBitmap

    shown = dict(options, path="C:\Projects\tower_link.gpkg", crsNote="from the QGIS project",
                 originNote="the middle of the QGIS map",
                 layers=[{"path": "Buildings", "count": 12, "families": ["polygon"]},
                         {"path": "Site::Roads", "count": 4, "families": ["line"]}])
    element = JsonDocument.Parse(json.dumps(shown)).RootElement.Clone()
    dialog = System.Activator.CreateInstance(window_type, System.Array[System.Object]([element]))
    dialog = getattr(dialog, "__implementation__", dialog)
    from System.Reflection import BindingFlags

    plugin().panel_host.connect()
    flags = BindingFlags.NonPublic | BindingFlags.Instance
    window_type.GetField("_crs", flags).GetValue(dialog).Text = "326"
    window_type.GetMethod("Search", flags).Invoke(dialog, None)
    found = window_type.GetField("_matches", flags).GetValue(dialog)
    found = getattr(found, "__implementation__", found)
    expect(found.Items.Count == 12, f"the window lists {found.Items.Count}")
    found.SelectRow(0)
    chosen = window_type.GetField("_crs", flags).GetValue(dialog)
    chosen = str(getattr(chosen, "__implementation__", chosen).Text)
    expect(chosen.startswith("EPSG:326"), f"clicking did not fill the box: {chosen}")
    content = dialog.Content
    dialog.Content = None
    form = forms.Form()
    form.BackgroundColor = dialog.BackgroundColor
    form.Content = content
    form.ClientSize = drawing.Size(480, 780)
    form.Owner = RhinoEtoApp.MainWindow
    form.Show()
    wait(1.5)
    root = getattr(form.ControlObject, "__implementation__", form.ControlObject).Content
    root = getattr(root, "__implementation__", root)
    bitmap = RenderTargetBitmap(int(root.ActualWidth), int(root.ActualHeight), 96.0, 96.0, PixelFormats.Pbgra32)
    bitmap.Render(root)
    encoder = PngBitmapEncoder()
    encoder.Frames.Add(BitmapFrame.Create(bitmap))
    stream = FileStream(os.path.join(os.environ["RQ_REPO"], "spikes", "results", "panel", "newlink.png"),
                        FileMode.Create)
    encoder.Save(stream)
    stream.Close()
    form.Close()


def the_panel_offers_it_and_the_window_returns_the_choices():
    import System
    from System.IO import File
    from System.Reflection import Assembly, BindingFlags

    # loaded from bytes: Rhino may already hold an installed copy of the same assembly
    path = os.path.join(os.environ["RQ_REPO"], "dotnet", "bin", "RhinoQgis.Rhino.rhp")
    assembly = Assembly.Load(File.ReadAllBytes(path))
    window = assembly.GetType("RhinoQgis.NewLinkWindow")
    expect(window is not None, "no NewLinkWindow")
    options = {"path": "C:\\a\\b_link.gpkg", "crs": "EPSG:32635", "crsNote": "x", "origin": [500100, 4500200, 3.5],
               "originNote": "y", "units": "Meters",
               "layers": [{"path": "Buildings", "count": 2, "families": ["line", "polygon"]}]}
    method = window.GetMethod("ProbeRequest")
    request = json.loads(str(method.Invoke(None, System.Array[System.Object]([json.dumps(options)]))))
    expect(request == {"path": "C:\\a\\b_link.gpkg", "crs": "EPSG:32635", "origin": [500100, 4500200, 3.5],
                       "layers": ["Buildings"], "compact": False, "drawing_layers": False, "go_live": True, "auto_save": True},
           str(request))
    picture(window, options)
    panel_type = assembly.GetType("RhinoQgis.RqPanel")
    panel = System.Activator.CreateInstance(
        panel_type, System.Array[System.Object]([System.UInt32(doc().RuntimeSerialNumber)]))
    panel = getattr(panel, "__implementation__", panel)
    plugin().panel_host.connect()
    control().close_link()

    def visible():
        panel_type.GetMethod("Tick", BindingFlags.NonPublic | BindingFlags.Instance).Invoke(panel, None)
        field = panel_type.GetField("_newLink", BindingFlags.NonPublic | BindingFlags.Instance).GetValue(panel)
        return bool(getattr(field, "__implementation__", field).Visible)

    expect(visible(), "the New link button is hidden without a link")
    new_link("panel")
    expect(not visible(), "the New link button stays while a link is open")


def install():
    install_and_start()


run([install, suggestions_when_the_project_is_in_degrees, typing_a_coordinate_system_gives_suggestions,
     one_click_links_the_models_own_layers, pictures_show_with_their_image_in_the_exact_place,
     a_picture_that_is_moved_turned_or_scaled_follows_in_qgis_live, a_very_large_picture_is_prepared_in_the_background_and_can_be_made_smaller, a_qgis_raster_comes_to_rhino_and_does_not_bounce_back,
     drawing_on_your_own_layer_keeps_syncing_live, a_saved_model_gets_a_file_name_and_go_live_works,
     a_model_in_map_coordinates_stays_where_it_is, mistakes_are_explained_and_change_nothing,
     an_empty_model_gets_drawing_layers, the_panel_offers_it_and_the_window_returns_the_choices])
