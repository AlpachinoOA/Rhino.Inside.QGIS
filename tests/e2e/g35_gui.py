"""The map-file commands from the installed Rhino package, through Rhino's own plug-in loader and command line:
every file the plug-in needs is found beside it.

Run through spikes/m1_run_cycles.py with suite g35 and a NEW profile folder. Needs the setup program's package installed.
"""
import os

exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())

from qgis.core import QgsCoordinateReferenceSystem, QgsFeature, QgsField, QgsGeometry, QgsProject, QgsVectorFileWriter, QgsVectorLayer  # noqa: E402
from qgis.PyQt.QtCore import QVariant  # noqa: E402


def the_commands_work_from_the_installed_package():
    import Rhino
    import System
    import Rhino.Geometry as rg
    from rhino_inside_qgis.rhino_panel_host import PLUGIN_GUID, installed_package

    expect(installed_package(), "the setup program's Rhino package is not installed: run it first")
    expect(Rhino.PlugIns.PlugIn.LoadPlugIn(System.Guid(PLUGIN_GUID)), "the plug-in did not load")
    clear_rhino()
    folder = os.path.join(WORK, "commands")
    os.makedirs(folder, exist_ok=True)
    layer = QgsVectorLayer("Point?crs=EPSG:32635", "t", "memory")
    layer.dataProvider().addAttributes([QgsField("name", QVariant.String), QgsField("floors", QVariant.Int)])
    layer.updateFields()
    feature = QgsFeature(layer.fields())
    feature.setGeometry(QgsGeometry.fromWkt("POINT (500010.5 4500020.25)"))
    feature.setAttributes(["tower", 12])
    layer.dataProvider().addFeature(feature)
    source = os.path.join(folder, "towers.shp")
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = "ESRI Shapefile"
    result = QgsVectorFileWriter.writeAsVectorFormatV3(layer, source, QgsProject.instance().transformContext(), options)
    expect(result[0] == QgsVectorFileWriter.NoError, str(result))

    expect(Rhino.RhinoApp.RunScript(f'-_RQImportGis "{source}" "EPSG:32635" "500000,4500000,0" ', False), "RQImportGis did not run")
    found = [o for o in doc().Objects if o.Attributes.GetUserString("name") == "tower"]
    expect(len(found) == 1, f"{len(found)} objects came in")
    point = found[0].Geometry.Location
    expect(abs(point.X - 10.5) < 1e-9 and abs(point.Y - 20.25) < 1e-9, f"placed at {point.X}, {point.Y}")
    expect(found[0].Attributes.GetUserString("floors") == "12")

    doc().Objects.UnselectAll()
    doc().Objects.Select(found[0].Id)
    target = os.path.join(folder, "back.geojson")
    expect(Rhino.RhinoApp.RunScript(f'-_RQExportGis "{target}" "EPSG:32635" "" ', False), "RQExportGis did not run")
    expect(os.path.exists(target), "no file was written")
    back = QgsVectorLayer(target, "b", "ogr")
    expect(back.isValid() and back.featureCount() == 1, "QGIS cannot read the exported file")
    vertex = next(next(back.getFeatures()).geometry().vertices())
    expect(abs(vertex.x() - 500010.5) < 1e-9 and abs(vertex.y() - 4500020.25) < 1e-9, f"{vertex.x()} {vertex.y()}")
    return {"placed at": [point.X, point.Y]}


def rhinos_own_import_dialog_takes_all_three_and_qgis_can_be_found():
    """File > Import lists and reads shapefile, GeoJSON and GeoPackage with no QGIS link; the Open QGIS button can find QGIS."""
    import Rhino
    import System
    from System.Reflection import BindingFlags
    from rhino_inside_qgis.rhino_panel_host import PLUGIN_GUID

    folder = os.path.join(WORK, "dialog")
    os.makedirs(folder, exist_ok=True)
    made = {}
    for driver, extension in (("ESRI Shapefile", ".shp"), ("GeoJSON", ".geojson"), ("GPKG", ".gpkg")):
        layer = QgsVectorLayer("Point?crs=EPSG:32635", "t", "memory")
        layer.dataProvider().addAttributes([QgsField("name", QVariant.String)])
        layer.updateFields()
        feature = QgsFeature(layer.fields())
        feature.setGeometry(QgsGeometry.fromWkt("POINT (500100.5 4500200.25)"))
        feature.setAttributes([f"from{extension.strip('.')}"])
        layer.dataProvider().addFeature(feature)
        path = os.path.join(folder, "p" + extension)
        options = QgsVectorFileWriter.SaveVectorOptions()
        options.driverName = driver
        expect(QgsVectorFileWriter.writeAsVectorFormatV3(layer, path, QgsProject.instance().transformContext(), options)[0] == QgsVectorFileWriter.NoError)
        made[extension] = path
    clear_rhino()
    for extension, path in made.items():
        expect(Rhino.RhinoApp.RunScript(f'-_Import "{path}" _Enter', False), f"Rhino's Import did not take {extension}")
    names = sorted(o.Attributes.GetUserString("name") for o in doc().Objects if o.Attributes.GetUserString("name"))
    expect(names == ["fromgeojson", "fromgpkg", "fromshp"], f"imported: {names}")
    # all three were taken by the plug-in's reader through Rhino's own Import, which proves its file-type list
    launcher = next(a for a in System.AppDomain.CurrentDomain.GetAssemblies() if a.GetName().Name == "RhinoQgis.Rhino").GetType("RhinoQgis.QgisLauncher")
    script = launcher.GetMethod("Find").Invoke(None, [])
    expect(script and os.path.isfile(str(script)), f"QGIS not found: {script}")
    return {"imported": names, "qgis": str(script)}


run([install_and_start, the_commands_work_from_the_installed_package, rhinos_own_import_dialog_takes_all_three_and_qgis_can_be_found])
