"""A scripted tour that tools/record_demo.py films for the website: not a test of the product.

Run through spikes/m1_run_cycles.py with suite g37 and a NEW profile folder; RQ_DEMO_DIR is the folder where the
recorder and this script leave each other notes.
"""
import json
import os
import time

exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())

from qgis.core import QgsGeometry, QgsPointXY  # noqa: E402

DEMO = os.environ["RQ_DEMO_DIR"]
MARKS = {}


def note(name, value=None):
    with open(os.path.join(DEMO, name), "w", encoding="utf-8") as handle:
        handle.write(json.dumps(value if value is not None else time.time()))


def mark(label):
    MARKS[label] = time.time()
    note("marks.json", MARKS)


def arrange():
    import Rhino

    window = iface.mainWindow()
    window.showNormal()
    window.setGeometry(0, 0, 1000, 700)
    from qgis.PyQt.QtWidgets import QDockWidget, QTabWidget

    for dock in window.findChildren(QDockWidget):  # the file browser lists folders of the computer: not for a film
        if dock.objectName() == "Browser" or "rowser" in dock.windowTitle() or "arayıcı" in dock.windowTitle():
            dock.hide()
    for tabs in window.findChildren(QTabWidget):  # the Rhino.Inside panel: its Link tab, not the system checks that show folders
        names = [tabs.tabText(i) for i in range(tabs.count())]
        if "Link" in names and "Session" in names:
            tabs.setCurrentIndex(names.index("Link"))
    wait(1)
    Rhino.RhinoApp.RunScript("-_MaxViewport", False)
    wait(0.5)


def windows_ready():
    arrange()
    new_link("demo")
    iface.mapCanvas().setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:32635"))
    note("ready")
    for _ in range(600):  # the recorder says go once both windows are being filmed
        if os.path.exists(os.path.join(DEMO, "go")):
            break
        wait(0.2)
    expect(os.path.exists(os.path.join(DEMO, "go")), "the recorder never said go")
    wait(1.5)


def draw_in_rhino():
    import Rhino
    import Rhino.Geometry as rg
    from System.Collections.Generic import List

    mark("draw-start")
    sites = [("Library", 4, (0, 0), (40, 25)), ("Cafe", 1, (55, 5), (80, 30)), ("Studio", 3, (10, 40), (45, 70)),
             ("Workshop", 2, (60, 45), (95, 75))]
    for name, floors, (x0, y0), (x1, y1) in sites:
        points = List[rg.Point3d]()
        for corner in ((x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)):
            points.Add(rg.Point3d(corner[0], corner[1], 0))
        curves = List[rg.Curve]()
        curves.Add(rg.PolylineCurve(points))
        brep = rg.Brep.CreatePlanarBreps(curves, 1e-6)[0]
        attributes = attributes_on("QGIS::rhino_polygons", tag=name, floors=str(floors))
        doc().Objects.AddBrep(brep, attributes)
        Rhino.RhinoApp.RunScript("_Zoom _Extents", False)
        wait(1.0)
    wait(1.0)
    mark("draw-end")


def send_to_qgis():
    mark("send-start")
    transfer("pull")
    commit_all()
    iface.mapCanvas().zoomToFullExtent()
    iface.mapCanvas().refresh()
    wait(2.5)
    mark("send-end")


def edit_in_qgis():
    mark("edit-start")
    table, feature = feature_by("tag", "Cafe")
    target = layer(table)
    target.startEditing()
    moved = QgsGeometry(feature.geometry())
    moved.translate(0, 30)
    target.changeGeometry(feature.id(), moved)
    target.changeAttributeValue(feature.id(), target.fields().indexOf("floors"), "6")
    wait(1.5)
    commit_all()
    wait(1.0)
    transfer("push")
    import Rhino

    Rhino.RhinoApp.RunScript("_Zoom _Extents", False)
    wait(2.5)
    mark("edit-end")


def import_a_file():
    import Rhino

    control().close_link()
    clear_rhino()
    folder = os.path.join(WORK, "demo")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "parcels.geojson")
    features = []
    for number, (x0, y0, x1, y1) in enumerate([(0, 0, 60, 40), (70, 0, 130, 40), (0, 50, 60, 90), (70, 50, 130, 90)], 1):
        east, north = 500000 + x0 * 3, 4500000 + y0 * 3
        ring = [[east, north], [east + (x1 - x0) * 3, north], [east + (x1 - x0) * 3, north + (y1 - y0) * 3], [east, north + (y1 - y0) * 3], [east, north]]
        features.append({"type": "Feature", "properties": {"parcel": f"P-{number}", "owner": "City"}, "geometry": {"type": "Polygon", "coordinates": [ring]}})
    with open(path, "w", encoding="utf-8") as handle:
        json.dump({"type": "FeatureCollection", "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::32635"}}, "features": features}, handle)
    import System
    from rhino_inside_qgis.rhino_panel_host import PLUGIN_GUID

    expect(Rhino.PlugIns.PlugIn.LoadPlugIn(System.Guid(PLUGIN_GUID)), "the installed plug-in did not load")
    from System import Array, Double, Object
    from System.Reflection import Assembly
    bin_folder = os.path.join(REPO, "dotnet", "bin")
    for name in ("SharpProj.dll", "Microsoft.Data.Sqlite.dll", "SQLitePCLRaw.core.dll", "SQLitePCLRaw.batteries_v2.dll",
                 "SQLitePCLRaw.provider.e_sqlite3.dll", "RhinoQgis.Gis.dll"):
        Assembly.LoadFrom(os.path.join(bin_folder, name))
    from System.IO import File
    gis = Assembly.Load(File.ReadAllBytes(os.path.join(bin_folder, "RhinoQgis.Rhino.rhp")))
    gis.GetType("RhinoQgis.GisProject").GetMethod("Set").Invoke(None, Array[Object]([doc(), "EPSG:32635", Array[Double]([500000.0, 4500000.0, 0.0]), False]))
    wait(1.5)
    mark("import-start")
    Rhino.RhinoApp.RunScript(f'-_RQImportGis "{path}" "EPSG:32635" "500000,4500000,0" ', False)
    Rhino.RhinoApp.RunScript("_Zoom _Extents", False)
    wait(3.0)
    mark("import-end")
    note("done")


run([install_and_start, windows_ready, draw_in_rhino, send_to_qgis, edit_in_qgis, import_a_file])
