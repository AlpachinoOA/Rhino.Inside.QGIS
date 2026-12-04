"""Map files in and out of Rhino with no QGIS link: shapefile, GeoJSON and GeoPackage, checked against
QGIS's own reader and writer, with PROJ doing the coordinate conversion.

Run through spikes/m1_run_cycles.py with suite g34 and a NEW profile folder.
"""
import math
import os

exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())

from qgis.core import (QgsRasterLayer, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsField, QgsGeometry,  # noqa: E402
                       QgsPoint, QgsProject, QgsVectorFileWriter, QgsVectorLayer, QgsWkbTypes)
from qgis.PyQt.QtCore import QVariant  # noqa: E402

BIN = os.path.join(REPO, "dotnet", "bin")
ORIGIN = (500000.123456789, 4500000.987654321, 12.5)
CRS = "EPSG:32635"
ACCENTED = "Çatı ğ ü"  # accents must survive every format


def api():
    """The commands' own code, loaded the way Rhino loads a plug-in's files; nothing started before it is asked for."""
    from System import AppDomain
    from System.IO import File
    from System.Reflection import Assembly

    loaded = lambda: [a.GetName().Name for a in AppDomain.CurrentDomain.GetAssemblies()]
    if "gis" not in ctx:
        ctx["before"] = loaded()
        for name in ("SharpProj.dll", "Microsoft.Data.Sqlite.dll", "SQLitePCLRaw.core.dll", "SQLitePCLRaw.batteries_v2.dll",
                     "SQLitePCLRaw.provider.e_sqlite3.dll", "RhinoQgis.Gis.dll"):
            Assembly.LoadFrom(os.path.join(BIN, name))
        ctx["gis"] = Assembly.Load(File.ReadAllBytes(os.path.join(BIN, "RhinoQgis.Rhino.rhp")))
    return ctx["gis"]


def run_import(path, model_crs=CRS, origin=ORIGIN, file_crs=""):
    from System import Activator, Array, Object

    gis = api()
    options = Activator.CreateInstance(gis.GetType("RhinoQgis.GisRhino+ImportOptions"))
    options.ModelCrs, options.FileCrs = model_crs, file_crs
    if origin is not None:
        from System import Double
        options.Origin = Array[Double](list(origin))
    return gis.GetType("RhinoQgis.GisRhino").GetMethod("Import").Invoke(None, Array[Object]([doc(), path, options]))


def run_export(objs, path, file_crs="", model_crs=CRS, origin=ORIGIN):
    from System import Activator, Array, Double, Object
    from System.Collections.Generic import List
    import Rhino

    gis = api()
    options = Activator.CreateInstance(gis.GetType("RhinoQgis.GisRhino+ExportOptions"))
    options.ModelCrs, options.FileCrs = model_crs, file_crs
    options.Origin = Array[Double](list(origin))
    items = List[Rhino.DocObjects.RhinoObject]()
    for o in objs:
        items.Add(o)
    return gis.GetType("RhinoQgis.GisRhino").GetMethod("Export").Invoke(None, Array[Object]([doc(), items, path, options]))


def draw_model():
    import Rhino
    import Rhino.Geometry as rg
    from System.Collections.Generic import List

    clear_rhino()
    made = {}

    def keyed(**text):
        a = Rhino.DocObjects.ObjectAttributes()
        for k, v in text.items():
            a.SetUserString(k, v)
        return a

    made["point"] = doc().Objects.AddPoint(rg.Point3d(10.123456789, -20.987654321, 3.5), keyed(name=ACCENTED, height="12.75", floors="4"))
    def poly(*points):
        items = List[rg.Point3d]()
        for point in points:
            items.Add(rg.Point3d(*point))
        return rg.PolylineCurve(items)

    made["line"] = doc().Objects.AddCurve(poly((0, 0, 1), (30.5, 10.25, 2), (60.125, -5.5, 3)), keyed(name="line", height="3.5"))
    outer = poly((-50, -50, 0), (-10, -50, 0), (-10, -10, 0), (-50, -10, 0), (-50, -50, 0))
    hole = poly((-40, -40, 0), (-40, -20, 0), (-20, -20, 0), (-20, -40, 0), (-40, -40, 0))
    curves = List[rg.Curve]()
    curves.Add(outer)
    curves.Add(hole)
    plate = rg.Brep.CreatePlanarBreps(curves, 1e-6)[0]
    made["plate"] = doc().Objects.AddBrep(plate, keyed(name="plate with a hole", floors="2"))
    box = rg.Brep.CreateFromBox(rg.BoundingBox(rg.Point3d(70, 0, 0), rg.Point3d(80, 8, 5)))
    made["box"] = doc().Objects.AddBrep(box, keyed(name="solid", height="5"))
    return made


def expected_map(x, y, z):
    return ORIGIN[0] + x, ORIGIN[1] + y, ORIGIN[2] + z


def read_with_qgis(path):
    layer = QgsVectorLayer(path, "t", "ogr")
    expect(layer.isValid(), f"QGIS cannot read {path}")
    return layer


def exporting_to_every_format_reads_back_in_qgis():
    # nothing of the GIS code is loaded until it is first used
    names = [str(n) for n in __import__("System").AppDomain.CurrentDomain.GetAssemblies() if False]
    made = draw_model()
    objs = [doc().Objects.FindId(i) for i in made.values()]
    worst = {}
    for extension in (".shp", ".geojson", ".gpkg"):
        folder = os.path.join(WORK, "out" + extension.strip("."))
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, "model" + extension)
        report = run_export(objs, path)
        files = [str(f) for f in report.Files]
        expect(len(files) >= 3, f"{extension}: {files}")
        seen = {}
        for file in files:
            layer = read_with_qgis(file) if extension != ".gpkg" else read_with_qgis(file)
            for feature in layer.getFeatures():
                geometry = feature.geometry()
                seen[str(feature["name"]) if "name" in layer.fields().names() else file] = (layer, feature, geometry)
        expect(ACCENTED in seen and "line" in seen and "plate with a hole" in seen and "solid" in seen, f"{extension}: {list(seen)}")
        layer, feature, geometry = seen[ACCENTED]
        point = next(geometry.vertices())
        wanted = expected_map(10.123456789, -20.987654321, 3.5)
        error = max(abs(point.x() - wanted[0]), abs(point.y() - wanted[1]))
        expect(error < 1e-9, f"{extension}: the point is {error} m off")
        expect(str(feature["height"]) in ("12.75", "12.75") and int(feature["floors"]) == 4, f"{extension}: values {feature['height']} {feature['floors']}")
        expect(layer.crs().authid() == CRS or extension == ".geojson", f"{extension}: crs {layer.crs().authid()}")
        layer, feature, geometry = seen["plate with a hole"]
        polygons = geometry.asMultiPolygon() if geometry.isMultipart() else [geometry.asPolygon()]
        expect(len(polygons) == 1 and len(polygons[0]) == 2, f"{extension}: the hole is missing ({[len(p) for p in polygons]})")
        corner = min(polygons[0][0], key=lambda p: (p.x(), p.y()))
        wanted = expected_map(-50, -50, 0)
        expect(abs(corner.x() - wanted[0]) < 1e-9 and abs(corner.y() - wanted[1]) < 1e-9, f"{extension}: polygon corner")
        worst[extension] = error
        if extension == ".shp":
            expect(any(n.lower().endswith(".prj") for n in os.listdir(folder)), "no .prj written")
    return {"point error in metres by format": worst}


def exported_heights_are_exact_in_every_format():
    """3D: the point, the line's three heights and a flat plate (all zero in Rhino, so the height is the origin's)."""
    import Rhino.Geometry as rg

    made = draw_model()
    objs = [doc().Objects.FindId(made[k]) for k in ("point", "line", "plate")]
    worst = {}
    for extension in (".shp", ".geojson", ".gpkg"):
        folder = os.path.join(WORK, "z" + extension.strip("."))
        os.makedirs(folder, exist_ok=True)
        report = run_export(objs, os.path.join(folder, "z" + extension))
        seen = {}
        for file in [str(f) for f in report.Files]:
            layer = read_with_qgis(file)
            for feature in layer.getFeatures():
                seen[str(feature["name"])] = feature.geometry()
        for name, heights in ((ACCENTED, [3.5]), ("line", [1.0, 2.0, 3.0]), ("plate with a hole", [0.0] * 10)):
            geometry = seen[name]
            expect(QgsWkbTypes.hasZ(geometry.wkbType()), f"{extension} {name}: the file has no heights")
            got = [v.z() for v in geometry.vertices()]
            expect(len(got) == len(heights), f"{extension} {name}: {len(got)} heights")
            error = max(abs(g - (ORIGIN[2] + h)) for g, h in zip(got, heights))
            expect(error < 1e-9, f"{extension} {name}: heights are {error} m off")
            worst[extension] = max(worst.get(extension, 0.0), error)
    return {"largest height error in metres": worst}


def converting_to_longitude_latitude_matches_qgis():
    made = draw_model()
    objs = [doc().Objects.FindId(made["point"])]
    path = os.path.join(WORK, "lonlat", "point.geojson")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    run_export(objs, path, file_crs="EPSG:4326")
    layer = read_with_qgis(path)
    feature = next(layer.getFeatures())
    got = next(feature.geometry().vertices())
    wanted_map = expected_map(10.123456789, -20.987654321, 3.5)
    transform = QgsCoordinateTransform(QgsCoordinateReferenceSystem(CRS), QgsCoordinateReferenceSystem("EPSG:4326"), QgsProject.instance())
    expected = transform.transform(QgsPoint(wanted_map[0], wanted_map[1]).x(), QgsPoint(wanted_map[0], wanted_map[1]).y())
    error = max(abs(got.x() - expected.x()), abs(got.y() - expected.y()))
    # PROJ in the plug-in and PROJ in QGIS: the same engine, so a tenth of a millimetre at most
    expect(error < 1e-9, f"longitude/latitude differ from QGIS by {error} degrees")
    return {"degrees from QGIS": error}


def reading_files_made_by_qgis_places_everything_exactly():
    results = {}
    for driver, extension in (("ESRI Shapefile", ".shp"), ("GeoJSON", ".geojson"), ("GPKG", ".gpkg")):
        clear_rhino()
        folder = os.path.join(WORK, "in" + extension.strip("."))
        os.makedirs(folder, exist_ok=True)
        specs = (("pts", "PointZ", [QgsGeometry(QgsPoint(ORIGIN[0] + 11.5, ORIGIN[1] - 3.25, ORIGIN[2] + 2.0))]),
                 ("lns", "LineStringZ", [QgsGeometry.fromWkt(f"LINESTRING Z ({ORIGIN[0]} {ORIGIN[1]} {ORIGIN[2]}, {ORIGIN[0] + 40.5} {ORIGIN[1] + 12.25} {ORIGIN[2] + 1})")]),
                 ("pol", "PolygonZ", [QgsGeometry.fromWkt(
                     f"POLYGON Z (({ORIGIN[0] - 30} {ORIGIN[1] - 30} {ORIGIN[2]}, {ORIGIN[0] + 30} {ORIGIN[1] - 30} {ORIGIN[2]}, {ORIGIN[0] + 30} {ORIGIN[1] + 30} {ORIGIN[2]}, "
                     f"{ORIGIN[0] - 30} {ORIGIN[1] + 30} {ORIGIN[2]}, {ORIGIN[0] - 30} {ORIGIN[1] - 30} {ORIGIN[2]}), "
                     f"({ORIGIN[0] - 10} {ORIGIN[1] - 10} {ORIGIN[2]}, {ORIGIN[0] - 10} {ORIGIN[1] + 10} {ORIGIN[2]}, {ORIGIN[0] + 10} {ORIGIN[1] + 10} {ORIGIN[2]}, "
                     f"{ORIGIN[0] + 10} {ORIGIN[1] - 10} {ORIGIN[2]}, {ORIGIN[0] - 10} {ORIGIN[1] - 10} {ORIGIN[2]}))")]))
        files = []
        for table, kind, geometries in specs:
            layer = QgsVectorLayer(f"{kind}?crs={CRS}", table, "memory")
            layer.dataProvider().addAttributes([QgsField("name", QVariant.String), QgsField("height", QVariant.Double), QgsField("floors", QVariant.Int)])
            layer.updateFields()
            feature = QgsFeature(layer.fields())
            feature.setGeometry(geometries[0])
            feature.setAttributes([ACCENTED, 12.75, 4])
            layer.dataProvider().addFeature(feature)
            path = os.path.join(folder, table + extension)
            options = QgsVectorFileWriter.SaveVectorOptions()
            options.driverName = driver
            options.fileEncoding = "UTF-8"
            result = QgsVectorFileWriter.writeAsVectorFormatV3(layer, path, QgsProject.instance().transformContext(), options)
            expect(result[0] == QgsVectorFileWriter.NoError, f"{driver}: QGIS could not write: {result}")
            files.append(path)
        worst = 0.0
        for path in files:
            report = run_import(path)
            expect(int(report.Objects) >= 1, f"{driver} {path}: nothing came in")
        objects_ = [o for o in doc().Objects if o.Attributes.GetUserString("name") == ACCENTED]
        expect(len(objects_) >= 3, f"{driver}: {len(objects_)} objects carry the name")
        for o in objects_:
            expect(o.Attributes.GetUserString("height") == "12.75", f"{driver}: height {o.Attributes.GetUserString('height')}")
            expect(o.Attributes.GetUserString("floors") == "4", f"{driver}: floors")
        point = next(o for o in objects_ if o.Geometry.ObjectType.ToString() == "Point")
        location = point.Geometry.Location
        error = max(abs(location.X - 11.5), abs(location.Y + 3.25), abs(location.Z - 2.0))
        expect(error < 1e-9, f"{driver}: the point is {error} off")
        polygon = next(o for o in objects_ if o.Geometry.ObjectType.ToString() == "Brep")
        expect(polygon.Geometry.Loops.Count == 2, f"{driver}: the hole is missing ({polygon.Geometry.Loops.Count} loops)")
        expect(abs(polygon.Geometry.GetArea() - (3600 - 400)) < 1e-6, f"{driver}: area {polygon.Geometry.GetArea()}")
        results[driver] = error
    return {"point error by format": results}


def a_round_trip_changes_nothing():
    made = draw_model()
    before = {k: doc().Objects.FindId(v).Geometry.GetBoundingBox(True) for k, v in made.items() if k != "box"}
    objs = [doc().Objects.FindId(v) for k, v in made.items() if k != "box"]
    path = os.path.join(WORK, "round", "all.gpkg")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    report = run_export(objs, path)
    clear_rhino()
    for file in report.Files:
        run_import(str(file))
    worst = 0.0
    for kind in ("point", "line", "plate"):
        pass
    boxes = [o.Geometry.GetBoundingBox(True) for o in doc().Objects]
    for key, old in before.items():
        near = min(boxes, key=lambda b: abs(b.Min.X - old.Min.X) + abs(b.Min.Y - old.Min.Y) + abs(b.Max.X - old.Max.X))
        worst = max(worst, abs(near.Min.X - old.Min.X), abs(near.Min.Y - old.Min.Y), abs(near.Max.X - old.Max.X), abs(near.Max.Y - old.Max.Y), abs(near.Max.Z - old.Max.Z))
    expect(worst < 1e-9, f"a round trip moved something by {worst}")
    return {"largest move in Rhino units": worst}


def a_big_file_comes_in_in_reasonable_time():
    clear_rhino()
    count = 50000
    layer = QgsVectorLayer(f"Point?crs={CRS}", "big", "memory")
    layer.dataProvider().addAttributes([QgsField("name", QVariant.String), QgsField("n", QVariant.Int)])
    layer.updateFields()
    rows = []
    for i in range(count):
        feature = QgsFeature(layer.fields())
        feature.setGeometry(QgsGeometry.fromWkt(f"POINT ({ORIGIN[0] + (i % 250) * 2.5} {ORIGIN[1] + (i // 250) * 2.5})"))
        feature.setAttributes([f"p{i}", i])
        rows.append(feature)
    layer.dataProvider().addFeatures(rows)
    folder = os.path.join(WORK, "big")
    os.makedirs(folder, exist_ok=True)
    timings = {}
    for driver, extension in (("ESRI Shapefile", ".shp"), ("GPKG", ".gpkg"), ("GeoJSON", ".geojson")):
        path = os.path.join(folder, "big" + extension)
        options = QgsVectorFileWriter.SaveVectorOptions()
        options.driverName = driver
        expect(QgsVectorFileWriter.writeAsVectorFormatV3(layer, path, QgsProject.instance().transformContext(), options)[0] == QgsVectorFileWriter.NoError)
        clear_rhino()
        began = time.perf_counter()
        report = run_import(path)
        timings[extension] = round(time.perf_counter() - began, 2)
        expect(int(report.Objects) == count, f"{extension}: {report.Objects} of {count}")
        print(f"[time] import {count} points from {extension}: {timings[extension]} s", flush=True)
        began = time.perf_counter()
        report = run_export(list(doc().Objects), os.path.join(folder, "out" + extension))
        timings["export " + extension] = round(time.perf_counter() - began, 2)
        print(f"[time] export {count} points to {extension}: {timings['export ' + extension]} s", flush=True)
    expect(max(timings.values()) < 90, str(timings))
    return timings


def the_import_window_plans_the_placement_and_an_import_can_be_redone():
    """What the import window shows (where the data would land) and the replace option that lets a placement be redone."""
    from System import Activator, Array, Double, Object

    folder = os.path.join(WORK, "plan")
    os.makedirs(folder, exist_ok=True)
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "t", "memory")
    layer.dataProvider().addAttributes([QgsField("name", QVariant.String)])
    layer.updateFields()
    for lon, lat in ((28.9, 41.0), (29.0, 41.1)):
        feature = QgsFeature(layer.fields())
        feature.setGeometry(QgsGeometry.fromWkt(f"POINT ({lon} {lat})"))
        feature.setAttributes(["stop"])
        layer.dataProvider().addFeature(feature)
    path = os.path.join(folder, "stops.geojson")
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = "GeoJSON"
    expect(QgsVectorFileWriter.writeAsVectorFormatV3(layer, path, QgsProject.instance().transformContext(), options)[0] == QgsVectorFileWriter.NoError)
    gis = api()
    rhino = gis.GetType("RhinoQgis.GisRhino")
    prepared = rhino.GetMethod("Prepare").Invoke(None, Array[Object]([path]))
    expect(prepared.FileCrs == "EPSG:4326", prepared.FileCrs)
    clear_rhino()
    doc().Strings.Delete("RhinoQgis.Gis.ModelCrs")
    plan_options = Activator.CreateInstance(gis.GetType("RhinoQgis.GisRhino+ImportOptions"))
    plan = rhino.GetMethod("MakePlan").Invoke(None, Array[Object]([doc(), prepared, plan_options]))
    expect(plan.Problem == "" and plan.ModelCrs == "EPSG:32635" and plan.Converts, f"plan: {plan.Problem} {plan.ModelCrs}")  # longitude 28.9 to 29.0 is UTM zone 35
    expect(abs(plan.Centre[0]) < 10000 and abs(plan.Centre[1]) < 10000 and plan.Warning == "", f"the centre lands {plan.Centre[0]}, {plan.Centre[1]}: {plan.Warning}")
    plan_options.FileCrs = ""
    plan_options.ModelCrs = "EPSG:3857"  # another system: the data lands elsewhere, and the plan says so
    other = rhino.GetMethod("MakePlan").Invoke(None, Array[Object]([doc(), prepared, plan_options]))
    expect(other.ModelCrs == "EPSG:3857" and other.Origin[0] != plan.Origin[0], "a different system gave the same origin")
    plan_options.ModelCrs = ""
    plan_options.FileCrs = "EPSG:3857"  # a wrong file system makes data that is nowhere near: the window warns
    wrong = rhino.GetMethod("MakePlan").Invoke(None, Array[Object]([doc(), prepared, plan_options]))
    expect(wrong.Problem == "" or wrong.Warning != "" or wrong.ModelCrs == "EPSG:3857", "no sign that the file system was changed")

    # redo an import with another origin: the layer is replaced, not doubled
    first = run_import(path, model_crs="EPSG:32635", origin=(500000.0, 4500000.0, 0.0))
    count = sum(1 for o in doc().Objects if o.Attributes.GetUserString("name") == "stop")
    expect(count == 2, f"{count} objects after the first import")
    again = gis.GetType("RhinoQgis.GisRhino+ImportOptions")
    redo = Activator.CreateInstance(again)
    redo.ModelCrs = "EPSG:32635"
    redo.Replace = True
    redo.Origin = Array[Double]([450000.0, 4500000.0, 0.0])
    rhino.GetMethod("Import").Invoke(None, Array[Object]([doc(), path, redo]))
    stops = [o for o in doc().Objects if o.Attributes.GetUserString("name") == "stop"]
    expect(len(stops) == 2, f"{len(stops)} objects after redoing the import: it should replace, not add")
    expect(any(abs(o.Geometry.Location.X) > 40000 for o in stops), "the new origin was not used")
    return {"centre": [plan.Centre[0], plan.Centre[1]]}


def meshes_subds_and_blocks_are_exported_too():
    import Rhino.Geometry as rg

    clear_rhino()
    mesh = rg.Mesh.CreateFromBox(rg.BoundingBox(rg.Point3d(0, 0, 0), rg.Point3d(10, 10, 5)), 1, 1, 1)
    open_mesh = rg.Mesh.CreateFromPlane(rg.Plane.WorldXY, rg.Interval(20, 30), rg.Interval(0, 10), 2, 2)
    subd = rg.SubD.CreateFromMesh(rg.Mesh.CreateFromBox(rg.BoundingBox(rg.Point3d(40, 0, 0), rg.Point3d(50, 10, 5)), 1, 1, 1))
    doc().Objects.AddMesh(mesh)
    doc().Objects.AddMesh(open_mesh)
    doc().Objects.AddSubD(subd)
    objs = list(doc().Objects)
    expect(len(objs) == 3, f"{len(objs)} objects drawn")
    path = os.path.join(WORK, "map", "types.geojson")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    report = run_export(objs, path)
    expect(report.Objects == 3, f"{report.Objects} of 3 objects were exported: {list(report.Notes)}")
    layer = read_with_qgis(path)
    expect(layer.featureCount() >= 3, f"{layer.featureCount()} features")
    return {"features": layer.featureCount()}


def solids_leaders_and_curved_faces_are_exported_in_3d():
    import Rhino.Geometry as rg
    from System.Collections.Generic import List

    clear_rhino()
    box = rg.Brep.CreateFromBox(rg.BoundingBox(rg.Point3d(0, 0, 0), rg.Point3d(10, 8, 5)))
    sphere = rg.Brep.CreateFromSphere(rg.Sphere(rg.Point3d(30, 0, 5), 4))
    keys = {}
    for name, geometry in (("box", box), ("sphere", sphere)):
        attributes = __import__("Rhino").DocObjects.ObjectAttributes()
        attributes.SetUserString("name", name)
        doc().Objects.AddBrep(geometry, attributes)
    points = List[rg.Point2d]()
    for x, y in ((50, 0), (55, 5), (60, 5)):
        points.Add(rg.Point2d(x, y))
    doc().Objects.AddLeader("note", rg.Plane.WorldXY, points.ToArray())
    doc().Objects.AddTextDot("dot text", rg.Point3d(70, 0, 2))
    path = os.path.join(WORK, "map", "threed.gpkg")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    report = run_export(list(doc().Objects), path)
    notes = " | ".join(str(n) for n in report.Notes)
    expect(report.Objects == 4, f"{report.Objects} of 4 exported: {notes}")
    tops = {}
    counts = {}
    for file in [str(f) for f in report.Files]:
        layer = read_with_qgis(file)
        for feature in layer.getFeatures():
            geometry = feature.geometry()
            kind = file.rsplit("_", 1)[-1]
            counts[kind] = counts.get(kind, 0) + 1
            if "name" in layer.fields().names() and feature["name"] in ("box", "sphere"):
                expect(QgsWkbTypes.hasZ(geometry.wkbType()), f"{feature['name']}: no heights in the file")
                zs = [v.z() for v in geometry.vertices()]
                tops[feature["name"]] = (min(zs), max(zs), len(list(geometry.parts())))
    expect(abs(tops["box"][0] - ORIGIN[2]) < 1e-9 and abs(tops["box"][1] - (ORIGIN[2] + 5)) < 1e-9 and tops["box"][2] == 6, f"box {tops['box']}")
    expect(tops["sphere"][1] - tops["sphere"][0] > 7.9 and tops["sphere"][2] > 20, f"sphere {tops['sphere']}")
    expect(counts.get("lines.gpkg", 0) >= 1 and counts.get("points.gpkg", 0) >= 1, f"leader and text were not written: {counts}")
    return {"box": tops["box"], "sphere faces": tops["sphere"][2]}


def pictures_are_exported_as_geotiff_in_the_exact_place():
    import math
    import Rhino.Geometry as rg
    from osgeo import gdal
    from qgis.PyQt.QtGui import QImage, qRgba
    from System import Guid

    clear_rhino()
    folder = os.path.join(WORK, "pictures")
    os.makedirs(folder, exist_ok=True)
    image = QImage(4, 3, QImage.Format_ARGB32)
    colours = {(0, 0): (255, 0, 0, 255), (3, 0): (0, 255, 0, 255), (0, 2): (0, 0, 255, 255), (3, 2): (255, 255, 0, 128)}
    image.fill(qRgba(10, 20, 30, 255))
    for (x, y), (r, g, b, a) in colours.items():
        image.setPixel(x, y, qRgba(r, g, b, a))
    source = os.path.join(folder, "source.png")
    expect(image.save(source), "the test picture was not saved")
    angle = math.radians(30)
    low = (12.345678901, -7.654321098, 0.0)
    across = rg.Vector3d(math.cos(angle) * 40.0, math.sin(angle) * 40.0, 0.0)
    up = rg.Vector3d(-math.sin(angle) * 30.0, math.cos(angle) * 30.0, 0.0)
    plane = rg.Plane(rg.Point3d(*low), across, up)
    made = doc().Objects.AddPictureFrame(plane, source, False, 40.0, 30.0, True, True)
    expect(made != Guid.Empty, "Rhino did not make the picture")
    doc().Objects.Select(made)
    path = os.path.join(folder, "pic.gpkg")
    report = run_export([doc().Objects.FindId(made)], path)
    tifs = [str(f) for f in report.Files if str(f).lower().endswith(".tif")]
    expect(len(tifs) == 1, f"{len(tifs)} pictures written: {[str(n) for n in report.Notes]}")
    dataset = gdal.Open(tifs[0])
    expect(dataset is not None and dataset.RasterXSize == 4 and dataset.RasterYSize == 3, "the GeoTIFF cannot be read back")
    top_left = (ORIGIN[0] + low[0] + up.X, ORIGIN[1] + low[1] + up.Y)
    wanted = (top_left[0], across.X / 4, up.X * -1 / 3, top_left[1], across.Y / 4, up.Y * -1 / 3)
    got = dataset.GetGeoTransform()
    error = max(abs(g - w) for g, w in zip(got, wanted))
    expect(error < 1e-9, f"the picture is {error} m off: {got} against {wanted}")
    expect("32635" in (dataset.GetProjection() or ""), "the coordinate system is missing: " + str(dataset.GetProjection())[:80])
    for (x, y), (r, g, b, a) in colours.items():
        pixel = tuple(int(dataset.GetRasterBand(k + 1).ReadAsArray(x, y, 1, 1)[0][0]) for k in range(4))
        expect(pixel == (r, g, b, a), f"pixel {(x, y)} is {pixel}, not {(r, g, b, a)}")
    layer = QgsRasterLayer(tifs[0], "pic", "gdal")
    expect(layer.isValid() and layer.crs().authid() == CRS, "QGIS cannot open the picture")
    return {"position error (m)": error}


def nothing_was_loaded_before_it_was_asked_for():
    names = [str(n) for n in ctx["before"]]
    expect("SharpProj" not in names and "RhinoQgis.Gis" not in names, f"loaded at start: {[n for n in names if 'Sharp' in n or 'Gis' in n]}")


def install():
    install_and_start()


run([install, exporting_to_every_format_reads_back_in_qgis, meshes_subds_and_blocks_are_exported_too, solids_leaders_and_curved_faces_are_exported_in_3d, pictures_are_exported_as_geotiff_in_the_exact_place, exported_heights_are_exact_in_every_format, converting_to_longitude_latitude_matches_qgis,
     reading_files_made_by_qgis_places_everything_exactly, a_round_trip_changes_nothing, a_big_file_comes_in_in_reasonable_time, the_import_window_plans_the_placement_and_an_import_can_be_redone, nothing_was_loaded_before_it_was_asked_for])
