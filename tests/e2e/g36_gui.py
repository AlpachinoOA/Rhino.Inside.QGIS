"""The document's coordinate system and Earth Anchor Point, and a CAD file placed by them.

Run through spikes/m1_run_cycles.py with suite g36 and a NEW profile folder. Needs the setup program's package installed
(for the command that places a CAD file).
"""
import math
import os

exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())

from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsPointXY, QgsProject  # noqa: E402

BIN = os.path.join(REPO, "dotnet", "bin")
ORIGIN = (500000.0, 4500000.0, 0.0)  # what the harness's new_link uses


def project_api():
    from System import AppDomain
    from System.IO import File
    from System.Reflection import Assembly

    if "gis" not in ctx:
        for name in ("SharpProj.dll", "Microsoft.Data.Sqlite.dll", "SQLitePCLRaw.core.dll", "SQLitePCLRaw.batteries_v2.dll",
                     "SQLitePCLRaw.provider.e_sqlite3.dll", "RhinoQgis.Gis.dll"):
            Assembly.LoadFrom(os.path.join(BIN, name))
        ctx["gis"] = Assembly.Load(File.ReadAllBytes(os.path.join(BIN, "RhinoQgis.Rhino.rhp")))
    return ctx["gis"].GetType("RhinoQgis.GisProject")


def setting_the_project_crs_sets_the_earth_anchor_point_like_qgis_would():
    from System import Array, Double, Object

    project = project_api()
    clear_rhino()
    origin = (550000.5, 4510000.25, 12.5)
    message = project.GetMethod("Set").Invoke(None, Array[Object]([doc(), "EPSG:32635", Array[Double](list(origin)), True]))
    anchor = doc().EarthAnchorPoint
    to_geographic = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:32635"), QgsCoordinateReferenceSystem("EPSG:4326"), QgsProject.instance())
    wanted = to_geographic.transform(QgsPointXY(origin[0], origin[1]))
    expect(abs(anchor.EarthBasepointLongitude - wanted.x()) < 1e-9 and abs(anchor.EarthBasepointLatitude - wanted.y()) < 1e-9,
           f"anchor {anchor.EarthBasepointLatitude}, {anchor.EarthBasepointLongitude} against QGIS {wanted.y()}, {wanted.x()}")
    expect(abs(anchor.EarthBasepointElevation - 12.5) < 1e-12, "elevation")
    # true north in the model: a step north along the meridian, seen in the projected system
    back = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4326"), QgsCoordinateReferenceSystem("EPSG:32635"), QgsProject.instance())
    north = back.transform(QgsPointXY(wanted.x(), wanted.y() + 0.001))
    angle = math.degrees(math.atan2(north.x() - origin[0], north.y() - origin[1]))
    got = math.degrees(math.atan2(anchor.ModelNorth.X, anchor.ModelNorth.Y))
    expect(abs(angle) > 0.1 and abs(angle - got) < 1e-6, f"true north {got} degrees, QGIS {angle}")
    expect(doc().Strings.GetValue("RhinoQgis.Gis.ModelCrs") == "EPSG:32635", "the coordinate system is not in the document")
    # and back: the suggestion read from the Earth Anchor Point is the same system and origin
    suggested = project.GetMethod("FromAnchor").Invoke(None, Array[Object]([doc()]))
    expect(suggested.Crs == "EPSG:32635", suggested.Crs)
    error = max(abs(suggested.Origin[0] - origin[0]), abs(suggested.Origin[1] - origin[1]))
    expect(error < 1e-6, f"read back {error} m away")
    return {"message": str(message)[:120], "true north (degrees)": got, "read back error (m)": error}


def a_bad_system_is_refused_with_words():
    from System import Array, Double, Object

    project = project_api()
    for text, fragment in (("", "Give the coordinate system"), ("EPSG:4326", "projected"), ("not a crs", "not known")):
        try:
            project.GetMethod("Set").Invoke(None, Array[Object]([doc(), text, Array[Double]([1.0, 2.0, 0.0]), True]))
            expect(False, f"'{text}' was accepted")
        except Exception as error:  # TargetInvocationException
            expect(fragment in str(error), f"'{text}': {error}")


def a_dxf_in_map_coordinates_lands_next_to_rhinos_origin():
    import Rhino
    from System import Array, Double, Object

    import System
    from rhino_inside_qgis.rhino_panel_host import PLUGIN_GUID

    expect(Rhino.PlugIns.PlugIn.LoadPlugIn(System.Guid(PLUGIN_GUID)), "the installed plug-in did not load")
    project = project_api()
    clear_rhino()
    project.GetMethod("Set").Invoke(None, Array[Object]([doc(), "EPSG:32635", Array[Double]([500000.0, 4500000.0, 0.0]), False]))
    folder = os.path.join(WORK, "cad")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "site.dxf")
    lines = ["0", "SECTION", "2", "HEADER", "9", "$INSUNITS", "70", "6", "0", "ENDSEC",
             "0", "SECTION", "2", "ENTITIES",
             "0", "LINE", "8", "0", "10", "500100.5", "20", "4500200.25", "30", "0.0", "11", "500150.5", "21", "4500250.25", "31", "0.0",
             "0", "ENDSEC", "0", "EOF"]
    with open(path, "w", encoding="ascii") as handle:
        handle.write("\n".join(lines) + "\n")
    ran = Rhino.RhinoApp.RunScript(f'-_RQImportCad "{path}" "" _Enter _Enter _Enter ', False)
    expect(ran, "RQImportCad did not run: " + str(Rhino.RhinoApp.CommandHistoryWindowText)[-500:])
    curves = [o for o in doc().Objects if o.Geometry.ObjectType.ToString() == "Curve"]
    expect(len(curves) == 1, f"{len(curves)} curves came in")
    start = curves[0].Geometry.PointAtStart
    end = curves[0].Geometry.PointAtEnd
    expect(abs(start.X - 100.5) < 1e-6 and abs(start.Y - 200.25) < 1e-6 and abs(end.X - 150.5) < 1e-6 and abs(end.Y - 250.25) < 1e-6,
           f"the line lies at {start.X}, {start.Y} to {end.X}, {end.Y}")
    return {"start": [start.X, start.Y]}


def new_links_start_from_the_document_and_the_document_follows_its_link():
    from System import Array, Double, Object

    project = project_api()
    clear_rhino()
    project.GetMethod("Set").Invoke(None, Array[Object]([doc(), "EPSG:32636", Array[Double]([400000.0, 4400000.0, 5.0]), False]))
    options = control().quick_link_options()
    expect(options["crs"] == "EPSG:32636" and abs(options["origin"][0] - 400000.0) < 1e-9 and abs(options["origin"][1] - 4400000.0) < 1e-9,
           f"a new link starts from {options['crs']} {options['origin']}, not from the document")
    # the link's own system becomes the document's
    new_link("follow", rhino_layers=("point",))
    expect(doc().Strings.GetValue("RhinoQgis.Gis.ModelCrs") == "EPSG:32635", doc().Strings.GetValue("RhinoQgis.Gis.ModelCrs"))
    origin = [float(v) for v in str(doc().Strings.GetValue("RhinoQgis.Gis.Origin")).split(",")]
    expect(abs(origin[0] - ORIGIN[0]) < 1e-9 and abs(origin[1] - ORIGIN[1]) < 1e-9, f"origin {origin}")
    return {"document follows the link": origin}


def a_point_outside_the_system_is_refused_and_nothing_is_written():
    from System import Array, Double, Object

    project = project_api()
    clear_rhino()
    before = doc().Strings.GetValue("RhinoQgis.Gis.ModelCrs")
    try:
        project.GetMethod("Set").Invoke(None, Array[Object]([doc(), "EPSG:32701", Array[Double]([1e12, 1e12, 0.0]), True]))
        expect(False, "a point outside the system was accepted")
    except Exception as error:
        expect("Infinity" not in str(error), str(error))
    anchor = doc().EarthAnchorPoint
    expect(abs(anchor.EarthBasepointLatitude) <= 90 and abs(anchor.EarthBasepointLongitude) <= 180, "the Earth Anchor Point was damaged")
    expect(doc().Strings.GetValue("RhinoQgis.Gis.ModelCrs") == before, "the document was changed by a refused set")


def the_coordinate_system_is_in_the_saved_file():
    import Rhino
    from System import Array, Double, Object

    project = project_api()
    project.GetMethod("Set").Invoke(None, Array[Object]([doc(), "EPSG:32635", Array[Double]([500000.0, 4500000.0, 0.0]), True]))
    path = os.path.join(WORK, "saved.3dm")
    expect(doc().Write3dmFile(path, Rhino.FileIO.FileWriteOptions()), "the file was not written")
    again = Rhino.FileIO.File3dm.Read(path)
    expect(again is not None, "the saved file cannot be read")
    expect(again.Strings.GetValue("RhinoQgis.Gis.ModelCrs") == "EPSG:32635", "the coordinate system is not in the saved file")


def the_coordinate_system_list_finds_systems_by_number_and_words():
    project_api()
    catalog = ctx["gis"].GetType("RhinoQgis.Gis.CrsCatalog") or __import__("System").AppDomain.CurrentDomain.GetAssemblies()
    from System import AppDomain
    found = None
    for assembly in AppDomain.CurrentDomain.GetAssemblies():
        found = found or assembly.GetType("RhinoQgis.Gis.CrsCatalog")
    expect(found is not None, "the list is not loaded")
    search = found.GetMethod("Search")
    from System import Array, Boolean, Int32, Object
    for text, code in (("32635", 32635), ("UTM zone 35N", 32635), ("TUREF TM30", 5254)):
        rows = list(search.Invoke(None, Array[Object]([text, Boolean(False), Int32(40)])))
        expect(any(r.Code == code for r in rows), f"'{text}' did not find {code}: {[r.Code for r in rows][:8]}")


def the_windows_that_ask_for_a_coordinate_system_open_with_the_picker():
    from System import Activator, Array, Double, Object

    project_api()
    clear_rhino()
    project_api().GetMethod("Set").Invoke(None, Array[Object]([doc(), "EPSG:32635", Array[Double]([500000.0, 4500000.0, 0.0]), False]))
    dialog_type = ctx["gis"].GetType("RhinoQgis.ProjectCrsDialog")
    dialog = Activator.CreateInstance(dialog_type, Array[Object]([doc(), None, None, None]))
    expect(str(dialog.Crs) == "EPSG:32635", f"the window shows '{dialog.Crs}'")
    expect(abs(float(dialog.Origin[0]) - 500000.0) < 1e-9, f"the window shows origin {list(dialog.Origin)}")
    # nothing set yet: the window starts from what QGIS suggests, and a document that has a system keeps its own
    kept = Activator.CreateInstance(dialog_type, Array[Object]([doc(), "EPSG:32619", Array[Double]([1.0, 2.0, 0.0]), "test"]))
    expect(str(kept.Crs) == "EPSG:32635", "a suggestion replaced the document's own system")
    doc().Strings.Delete("RhinoQgis.Gis.ModelCrs")
    doc().Strings.Delete("RhinoQgis.Gis.Origin")
    suggested = Activator.CreateInstance(dialog_type, Array[Object]([doc(), "EPSG:32619", Array[Double]([326000.0, 4690000.0, 0.0]), "test"]))
    expect(str(suggested.Crs) == "EPSG:32619" and abs(float(suggested.Origin[1]) - 4690000.0) < 1e-9,
           f"the window shows {suggested.Crs} {list(suggested.Origin)}")


def rhino_on_its_own_has_its_own_smaller_panel():
    import System
    from System.Reflection import BindingFlags

    kind = ctx["gis"].GetType("RhinoQgis.RqPanel")
    flags = BindingFlags.NonPublic | BindingFlags.Instance
    key = "RhinoQgis.Bridge"
    old = System.AppDomain.CurrentDomain.GetData(key)

    def build():
        return System.Activator.CreateInstance(kind, System.Array[System.Object]([System.UInt32(doc().RuntimeSerialNumber)]))

    hosted = build()
    expect(not kind.GetField("_alone", flags).GetValue(hosted), "the panel inside QGIS is in the stand-alone mode")
    System.AppDomain.CurrentDomain.SetData(key, None)
    try:
        alone = build()
        expect(kind.GetField("_alone", flags).GetValue(alone), "the panel of a Rhino on its own is not in the stand-alone mode")
        expect(len(list(kind.GetField("_tabPages", flags).GetValue(alone))) == 2, "a Rhino on its own should have two tabs")
        kind.GetMethod("ProbeTab").Invoke(alone, System.Array[System.Object]([System.Int32(1)]))
        kind.GetMethod("ProbeTab").Invoke(alone, System.Array[System.Object]([System.Int32(0)]))
    finally:
        System.AppDomain.CurrentDomain.SetData(key, old)


def objects_move_between_systems_like_qgis_says():
    from System import Activator, Array, Object
    from System.Collections.Generic import List
    import Rhino
    import Rhino.Geometry as rg

    clear_rhino()
    gis = ctx["gis"]
    frame = gis.GetType("RhinoQgis.Frame")
    a = Activator.CreateInstance(frame)
    a.Crs = "EPSG:32635"
    a.Origin = Array[__import__("System").Double]([500000.0, 4500000.0, 0.0])
    b = Activator.CreateInstance(frame)
    b.Crs = "EPSG:32636"
    b.Origin = Array[__import__("System").Double]([300000.0, 4600000.0, 0.0])
    identity = doc().Objects.AddPoint(rg.Point3d(1234.5, -987.25, 3.0))
    items = List[Rhino.DocObjects.RhinoObject]()
    items.Add(doc().Objects.FindId(identity))
    reprojection = gis.GetType("RhinoQgis.Reprojection")
    message = reprojection.GetMethod("Move").Invoke(None, Array[Object]([doc(), items, a, b]))
    moved = doc().Objects.FindId(identity).Geometry.Location
    transform = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:32635"), QgsCoordinateReferenceSystem("EPSG:32636"), QgsProject.instance())
    there = transform.transform(QgsPointXY(500000.0 + 1234.5, 4500000.0 - 987.25))
    error = max(abs(moved.X - (there.x() - 300000.0)), abs(moved.Y - (there.y() - 4600000.0)))
    expect(error < 1e-6, f"the point is {error} m from where QGIS puts it: {message}")
    return {"error (m)": error}


def a_dxf_export_writes_map_coordinates():
    import Rhino
    import System
    import Rhino.Geometry as rg
    from System import Array, Double, Object

    project = project_api()
    clear_rhino()
    project.GetMethod("Set").Invoke(None, Array[Object]([doc(), "EPSG:32635", Array[Double]([500000.0, 4500000.0, 0.0]), False]))
    identity = doc().Objects.AddLine(rg.Point3d(100.5, 200.25, 0), rg.Point3d(150.5, 250.25, 0))
    doc().Objects.UnselectAll()
    doc().Objects.Select(identity)
    path = os.path.join(WORK, "cad", "out.dxf")
    ran = Rhino.RhinoApp.RunScript(f'-_RQExportCad "{path}" "" _Enter _Enter _Enter ', False)
    expect(ran and os.path.exists(path), "RQExportCad did not write a file: " + str(Rhino.RhinoApp.CommandHistoryWindowText)[-300:])
    text = open(path, encoding="utf-8", errors="ignore").read()
    expect("500100.5" in text and "4500200.25" in text, "the DXF does not hold map coordinates")
    expect(sum(1 for o in doc().Objects) == 1, "export left copies in the document")
    return {"file": os.path.getsize(path)}


run([install_and_start, setting_the_project_crs_sets_the_earth_anchor_point_like_qgis_would, a_bad_system_is_refused_with_words,
     a_dxf_in_map_coordinates_lands_next_to_rhinos_origin, a_dxf_export_writes_map_coordinates, objects_move_between_systems_like_qgis_says,
     new_links_start_from_the_document_and_the_document_follows_its_link, a_point_outside_the_system_is_refused_and_nothing_is_written,
     the_coordinate_system_is_in_the_saved_file, the_coordinate_system_list_finds_systems_by_number_and_words,
     the_windows_that_ask_for_a_coordinate_system_open_with_the_picker, rhino_on_its_own_has_its_own_smaller_panel])
