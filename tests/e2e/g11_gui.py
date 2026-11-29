"""Gap closing (M9): the added Grasshopper components and Bake, in hosted Grasshopper.

The test raster is a tilted plane, so every expected height can be computed here.

Run through spikes/m1_run_cycles.py with suite g11 and a NEW profile folder.
"""
import math
import os

exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())

from qgis.core import (QgsCoordinateTransform, QgsPointXY, QgsRasterLayer, QgsRectangle,  # noqa: E402
                       QgsSingleSymbolRenderer, QgsSymbol)

WEST, NORTH, CELL, SIDE = 499900.0, 4500200.0, 2.0, 200  # 400 m square around the origin


def plane(x, y):
    """Metres at a map position: what the raster holds at the cell containing it."""
    column, row = int((x - WEST) // CELL), int((NORTH - y) // CELL)
    cx, cy = WEST + (column + 0.5) * CELL, NORTH - (row + 0.5) * CELL
    return 100.0 + (cx - 500000.0) * 0.1 + (cy - 4500000.0) * 0.05


def make_raster():
    from osgeo import gdal, osr

    path = os.path.join(WORK, f"dem-{time.time_ns()}.tif")
    data = gdal.GetDriverByName("GTiff").Create(path, SIDE, SIDE, 1, gdal.GDT_Float64)
    data.SetGeoTransform((WEST, CELL, 0.0, NORTH, 0.0, -CELL))
    reference = osr.SpatialReference()
    reference.ImportFromEPSG(32635)
    data.SetProjection(reference.ExportToWkt())
    band = data.GetRasterBand(1)
    band.SetNoDataValue(-9999)
    import struct

    for row in range(SIDE):
        y = NORTH - (row + 0.5) * CELL
        values = [plane(WEST + (c + 0.5) * CELL, y) for c in range(SIDE)]
        if 98 <= row <= 101:  # a hole just north and south of the origin
            for c in range(60, 66):
                values[c] = -9999
        band.WriteRaster(0, row, SIDE, 1, struct.pack(f"{SIDE}d", *values))
    data = None
    layer_ = QgsRasterLayer(path, "dem")
    expect(layer_.isValid(), "raster")
    QgsProject.instance().addMapLayer(layer_)


class Gh:
    def __init__(self):
        import Grasshopper

        self.gh = Grasshopper
        self.document = Grasshopper.Kernel.GH_Document()
        Grasshopper.Instances.DocumentServer.AddDocument(self.document)
        Grasshopper.Instances.ActiveCanvas.Document = self.document
        self.document.Enabled = True

    def place(self, number):
        from System import Guid
        from System.Drawing import PointF

        made = self.gh.Instances.ComponentServer.EmitObject(Guid(f"5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b{number}"))
        expect(made is not None, f"component {number} is missing")
        item = getattr(made, "__implementation__", made)
        item.CreateAttributes()
        item.Attributes.Pivot = PointF(0.0, 0.0)
        self.document.AddObject(item, False)
        return item

    def give(self, component, index, *values):
        import Rhino.Geometry as rg

        kinds = self.gh.Kernel.Types
        parameter = getattr(component.Params.Input[index], "__implementation__", component.Params.Input[index])
        parameter.PersistentData.Clear()
        for value in values:
            if isinstance(value, bool):
                goo = kinds.GH_Boolean(value)
            elif isinstance(value, int):
                goo = kinds.GH_Integer(value)
            elif isinstance(value, float):
                goo = kinds.GH_Number(value)
            elif isinstance(value, str):
                goo = kinds.GH_String(value)
            elif isinstance(value, rg.Point3d):
                goo = kinds.GH_Point(value)
            else:
                goo = kinds.GH_Curve(value)
            parameter.AddPersistentData(goo)
        component.ExpireSolution(False)

    def solve(self, *components, seconds=0.5):
        for component in components:
            component.ExpireSolution(False)
        self.document.NewSolution(False)
        wait(seconds)
        for component in components:
            level = self.gh.Kernel.GH_RuntimeMessageLevel.Error
            errors = [str(m) for m in component.RuntimeMessages(level)]
            expect(not errors, f"{component.Name}: {errors}")

    def out(self, component, index):
        parameter = getattr(component.Params.Output[index], "__implementation__", component.Params.Output[index])
        result = []
        for goo in parameter.VolatileData.AllData(False):
            if goo is None:
                result.append(None)
                continue
            goo = getattr(goo, "__implementation__", goo)
            value = goo.ScriptVariable()
            result.append(getattr(value, "__implementation__", value))
        return result

    def messages(self, component):
        level = self.gh.Kernel.GH_RuntimeMessageLevel.Warning
        return [str(m) for m in component.RuntimeMessages(level)]


def rectangle(x0, y0, x1, y1):
    import Rhino.Geometry as rg
    from System.Collections.Generic import List

    points = List[rg.Point3d]()
    for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)):
        points.Add(rg.Point3d(x, y, 0))
    return rg.PolylineCurve(points)


def a_link_with_features():
    import Rhino.Geometry as rg

    new_link("m9", rhino_layers=("point",))
    for name, x in (("inside-1", 5.0), ("inside-2", 15.0), ("outside", 80.0)):
        doc().Objects.Add(rg.Point(rg.Point3d(x, 5, 0)), attributes_on("QGIS::rhino_points", name=name))
    transfer("pull", True)
    commit_all()
    expect(control().open_grasshopper(), str(control().state.issues[-2:]))
    wait(3.0)
    ctx["ids"] = {f["name"]: str(f["rq_uuid"]) for _, f in features("rhino_points")}
    ctx["gh"] = Gh()
    make_raster()


def add_layer_creates_once():
    g = ctx["gh"]
    component = g.place("11")
    g.give(component, 0, "gh_lines")
    g.give(component, 1, "lines")
    g.give(component, 3, False)
    g.solve(component)
    expect("gh_lines" not in link().qgis.layers, "a preview created a layer")
    g.give(component, 3, True)
    g.solve(component, seconds=2.0)
    expect("gh_lines" in link().qgis.layers and g.out(component, 0) == ["gh_lines"], str(g.out(component, 0)))
    g.solve(component, seconds=1.0)
    expect(len([t for t in link().qgis.layers if t.startswith("gh_lines")]) == 1, str(list(link().qgis.layers)))
    settled("added layer")


def extent_style_and_filter():
    g = ctx["gh"]
    canvas = iface.mapCanvas()
    canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:32635"))
    canvas.setExtent(QgsRectangle(500000, 4500000, 500200, 4500100))
    shown = canvas.extent()
    extent = g.place("12")
    g.solve(extent)
    outline = g.out(extent, 0)[0]
    box = outline.GetBoundingBox(True)
    expect(abs(box.Min.X - (shown.xMinimum() - 500000)) < 1e-6 and abs(box.Max.Y - (shown.yMaximum() - 4500000))
           < 1e-6, f"{box.Min} {box.Max} {shown.toString()}")
    target = layer("rhino_points")
    symbol = QgsSymbol.defaultSymbol(target.geometryType())
    from qgis.PyQt.QtGui import QColor

    symbol.setColor(QColor("#cc3300"))
    target.setRenderer(QgsSingleSymbolRenderer(symbol))
    style = g.place("13")
    ids = [ctx["ids"][n] for n in ("inside-1", "inside-2", "outside")]
    g.give(style, 0, *ids)
    g.solve(style)
    colors = g.out(style, 0)
    expect([(c.R, c.G, c.B) for c in colors] == [(0xcc, 0x33, 0)] * 3, str(colors))
    found = g.place("14")
    g.give(found, 0, *ids)
    g.give(found, 1, rectangle(0, 0, 20, 10))
    g.solve(found)
    expect(g.out(found, 0) == ids[:2] and g.out(found, 1) == ids[2:], f"{g.out(found, 0)} {g.out(found, 1)}")
    g.give(found, 2, "line")
    g.solve(found)
    expect(g.out(found, 0) == [], "points matched 'line'")


def convert_coordinates():
    import Rhino.Geometry as rg

    g = ctx["gh"]
    component = g.place("15")
    g.give(component, 0, rg.Point3d(29.0, 40.65, 12.0))
    g.give(component, 1, "EPSG:4326")
    g.solve(component)
    found = g.out(component, 0)[0]
    change = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4326"),
                                    QgsCoordinateReferenceSystem("EPSG:32635"), QgsProject.instance())
    wanted = change.transform(QgsPointXY(29.0, 40.65))
    expect(math.dist((found.X, found.Y), (wanted.x(), wanted.y())) < 1e-6 and abs(found.Z - 12) < 1e-9, str(found))


def raster_sample_and_terrain():
    import Rhino.Geometry as rg

    g = ctx["gh"]
    sample = g.place("16")
    g.give(sample, 0, "dem")
    positions = [(1.0, 1.0), (33.3, -17.7), (25.0, 1.0), (1000.0, 0.0)]  # third: no data, fourth: outside
    g.give(sample, 1, *[rg.Point3d(x, y, 0) for x, y in positions])
    g.solve(sample)
    values, moved = g.out(sample, 0), g.out(sample, 1)
    for (x, y), value, point in list(zip(positions, values, moved))[:2]:
        wanted = plane(500000 + x, 4500000 + y)
        expect(value is not None and abs(value - wanted) < 1e-9 and abs(point.Z - wanted) < 1e-9,
               f"{x},{y}: {value} wanted {wanted}")
    expect(values[2] is None and values[3] is None, str(values))
    mesh_part = g.place("17")
    g.give(mesh_part, 0, "dem")
    g.give(mesh_part, 1, rectangle(0, -20, 40, 20))  # includes the hole
    g.give(mesh_part, 2, 5.0)
    g.solve(mesh_part, seconds=1.0)
    mesh = g.out(mesh_part, 0)[0]
    expect(mesh.Faces.Count > 0 and mesh.Vertices.Count < 9 * 9, f"{mesh.Vertices.Count} {mesh.Faces.Count}")
    for index in range(mesh.Vertices.Count):
        v = mesh.Vertices.Point3dAt(index)
        expect(abs(v.Z - plane(500000 + v.X, 4500000 + v.Y)) < 1e-9, f"terrain at {v}")
    # heights given in feet become metres in this metre model
    g.give(sample, 3, 0.3048)
    g.solve(sample)
    expect(abs(g.out(sample, 1)[0].Z - plane(500001, 4500001) * 0.3048) < 1e-9, "feet raster")
    return {"vertices": mesh.Vertices.Count, "faces": mesh.Faces.Count}


def preview_changes_lists_pending_work():
    g = ctx["gh"]
    component = g.place("18")
    g.solve(component)
    expect(g.out(component, 0) == ["Both sides match."], str(g.out(component, 0)))
    set_text(one(name="outside"), note="changed")
    g.give(component, 0, True)
    g.solve(component)
    expect(g.out(component, 1) == [ctx["ids"]["outside"]], str(g.out(component, 1)))
    expect(any("attributes" in line for line in g.out(component, 2)), str(g.out(component, 2)))
    transfer("pull", True)
    commit_all()


def bake_selected_geometry():
    import Rhino.Geometry as rg
    from rhino_inside_qgis.host import grasshopper

    g = ctx["gh"]
    for item in list(g.document.SelectedObjects()):
        getattr(item, "__implementation__", item).Attributes.Selected = False
    curves = g.gh.Kernel.Parameters.Param_Curve()
    curves.CreateAttributes()
    curves.PersistentData.Append(g.gh.Kernel.Types.GH_Curve(rg.LineCurve(rg.Point3d(0, 30, 1), rg.Point3d(9, 30, 1))))
    curves.PersistentData.Append(g.gh.Kernel.Types.GH_Curve(
        rg.ArcCurve(rg.Arc(rg.Point3d(0, 40, 1), rg.Point3d(5, 45, 1), rg.Point3d(10, 40, 1)))))
    g.document.AddObject(curves, False)
    g.solve()
    curves.Attributes.Selected = True
    geometry, skipped = grasshopper.selected_geometry()
    expect(len(geometry) == 2 and skipped == 0, f"{len(geometry)} {skipped}")
    report = control().bake("gh_lines", geometry)
    expect(report["fit"] == 2 and not report["applied"], str(report))
    expect(layer("gh_lines").featureCount() == 0, "a preview baked")
    wrong = control().bake("rhino_points", geometry)
    expect(wrong["fit"] == 0 and wrong["rejected"] == 2 and wrong["reasons"], str(wrong))
    report = control().bake("gh_lines", geometry, True)
    expect(report["applied"] and not report["problems"], str(report))
    expect(layer("gh_lines").featureCount() == 2 and layer("gh_lines").isModified(), "not in the edit buffer")
    commit_all()
    result = transfer("push", True)
    commit_all()
    expect(not problems(result), str(problems(result)))
    kinds = sorted(o.Geometry.GetType().Name for o in objects()
                   if str(doc().Layers[o.Attributes.LayerIndex].FullPath) == "QGIS::gh_lines")
    expect(kinds == ["ArcCurve", "LineCurve"], str(kinds))
    settled("baked")
    from qgis.PyQt.QtWidgets import QToolButton

    menu = iface.mainWindow().findChild(QToolButton, "grasshopperMenu")
    expect(menu is not None and any("Bake" in a.text() for a in menu.menu().actions()), "no bake action")
    g.document.IsModified = False


def install():
    install_and_start()


run([install, a_link_with_features, add_layer_creates_once, extent_style_and_filter, convert_coordinates,
     raster_sample_and_terrain, preview_changes_lists_pending_work, bake_selected_geometry])
