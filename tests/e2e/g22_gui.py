"""Shapefile straight into Rhino, the field calculator, styling from Grasshopper's calls,
and pictures of the Rhino panel.

Run through spikes/m1_run_cycles.py with suite g22 and a NEW profile folder.
"""
import json
import os

exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())

_m8 = open(os.path.join(REPO, "tests", "e2e", "m8_gui.py"), encoding="utf-8").read()
exec(_m8[_m8.index("def shoot(panel, form, kind):"):_m8.index("    buttons = [str(b)", _m8.index("def shoot("))])


def call(name, **args):
    from rhino_inside_qgis.app.bridge import Bridge

    return json.loads(Bridge(control(), None).handle(name, json.dumps(args)))


def gh(name, **args):
    reply = call("gh", call=name, args=args)
    expect(reply["ok"], f"{name}: {reply}")
    return reply["result"]


def shapefile(name, x, y, crs="EPSG:32635"):
    from qgis.core import QgsFeature, QgsField, QgsGeometry, QgsVectorFileWriter, QgsVectorLayer
    from qgis.PyQt.QtCore import QVariant

    memory = QgsVectorLayer(f"Polygon?crs={crs}", name, "memory")
    memory.dataProvider().addAttributes([QgsField("name", QVariant.String), QgsField("floors", QVariant.Int)])
    memory.updateFields()
    features = []
    for i in range(5):
        feature = QgsFeature(memory.fields())
        if i != 3:  # one feature without geometry: it must be reported, not lost silently
            west = x + i * 20
            feature.setGeometry(QgsGeometry.fromWkt(
                f"Polygon(({west} {y}, {west + 10} {y}, {west + 10} {y + 10}, {west} {y + 10}, {west} {y}))"))
        feature.setAttributes([f"house {i} Ş", i + 1])
        features.append(feature)
    memory.dataProvider().addFeatures(features)
    path = os.path.join(WORK, f"{name}-{time.time_ns()}.shp")
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.fileEncoding = "ESRI Shapefile", "UTF-8"
    outcome = QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, QgsProject.instance().transformContext(),
                                                        options)
    expect(outcome[0] == QgsVectorFileWriter.NoError, str(outcome))
    return path


def into_rhino_without_a_link():
    expect(control().link is None)
    far = shapefile("far_site", 500000, 4500000)
    reply = call("import_shapefile", path=far)
    expect(reply["ok"], str(reply))
    made = [o for o in objects() if o.Attributes.GetUserString("name")]
    expect(len(made) == 4 and reply["features"] == 4, f"{len(made)} {reply}")
    expect(any("no geometry" in p for p in reply["problems"]) and "problem" in reply["report"], reply["report"])
    first = next(o for o in made if o.Attributes.GetUserString("name") == "house 0 Ş")
    expect(first.Attributes.GetUserString("floors") == "1")
    low = first.Geometry.GetBoundingBox(True).Min
    expect(abs(low.X) < 100 and abs(low.Y) < 100, f"not brought next to 0,0: {low}")
    layer_name = str(doc().Layers[first.Attributes.LayerIndex].FullPath)
    expect(layer_name.startswith("Imported::far_site"), layer_name)
    # a second file 500 m east lines up with the first
    expect(call("import_shapefile", path=shapefile("neighbour", 500500, 4500000))["ok"])
    other = next(o for o in objects() if str(doc().Layers[o.Attributes.LayerIndex].FullPath).startswith(
        "Imported::neighbour") and o.Attributes.GetUserString("name") == "house 0 Ş")
    shift = other.Geometry.GetBoundingBox(True).Min.X - low.X
    expect(abs(shift - 500) < 1e-6, f"shifted by {shift}")
    bad = call("import_shapefile", path=os.path.join(WORK, "nothing.shp"))
    expect(not bad["ok"] and "not an existing" in bad["error"], str(bad))
    read = gh("read_shapefile", path=far)
    expect(read["keys"] == ["name", "floors"] and len(read["features"]) == 4 and read["problems"], str(read)[:300])
    expect(read["features"][1]["values"] == ["house 1 Ş", "2"] and read["features"][1]["geometry"])
    control().clear_issues()
    return reply["report"]


def linked_model():
    import Rhino.Geometry as rg

    clear_rhino()
    doc().Layers.SetCurrentLayerIndex(rhino_layer("Blocks"), True)
    for i in range(6):
        brep = rg.Box(rg.BoundingBox(rg.Point3d(i * 12, 0, 0), rg.Point3d(i * 12 + 8, 8, 3))).ToBrep().Faces[0]
        made = doc().Objects.AddBrep(brep.DuplicateFace(False))
        obj = doc().Objects.FindId(made)
        attributes = obj.Attributes.Duplicate()
        attributes.SetUserString("floors", str(i + 1))
        attributes.SetUserString("use", "home" if i % 2 else "shop")
        doc().Objects.ModifyAttributes(obj, attributes, True)
    options = control().quick_link_options()
    expect(control().quick_link(os.path.join(WORK, f"style-{time.time_ns()}.gpkg"), "EPSG:32635",
                                [500000, 4500000, 0], [l["path"] for l in options["layers"]], go_live=False),
           str(control().state.issues[-3:]))
    commit_all()
    ctx["table"] = next(t for t in link().qgis.layers if layer(t).featureCount() == 6)


def the_field_calculator():
    table = ctx["table"]
    rows = gh("table_read", table=table, keys=["floors", "use"])
    ids = rows["ids"]
    found = gh("calculate", table=table, uuids=ids, expression='to_int("floors") * 3.5')["values"]
    wanted = [str(float(v) * 3.5) for v in rows["columns"][0]]
    expect([float(a) for a in found] == [float(b) for b in wanted], f"{found} {wanted}")
    reply = call("gh", call="calculate", args={"table": table, "uuids": ids, "expression": '"floors" *'})
    expect(not reply["ok"] and "not valid" in reply["error"], str(reply))
    expect(gh("define_attribute", table=table, key="height_m", type="real", apply=True)["applied"])
    written = gh("table_write", table=table, uuids=ids, keys=["height_m"], columns=[found], apply=True)
    expect(not written["problems"], str(written))
    transfer("push")
    got = sorted(float(o.Attributes.GetUserString("height_m")) for o in objects())
    expect(got == [3.5 * n for n in range(1, 7)], str(got))
    commit_all()
    return found


def every_kind_of_styling():
    table = ctx["table"]
    item = layer(table)
    gh("style", table=table, kind="symbol", options={"fill": "200,100,50,128", "outline": "0,0,0,255",
                                                     "width": 0.8, "line_style": "dash", "pattern": "b_diagonal",
                                                     "opacity": 0.5, "visible": True})
    symbol = item.renderer().symbol()
    props = symbol.symbolLayer(0).properties()
    expect(props["outline_style"] == "dash" and props["style"] == "b_diagonal"
           and props["color"].startswith("200,100,50,128") and abs(item.opacity() - 0.5) < 1e-9, str(props))
    gh("style", table=table, kind="symbol", options={"width": 1.5})  # the rest stays
    expect(item.renderer().symbol().symbolLayer(0).properties()["outline_style"] == "dash")
    made = gh("style", table=table, kind="by_value", options={"field": "use", "colours": [], "classes": 0})["made"]
    expect(made == 2 and item.renderer().type() == "categorizedSymbol", f"{made} {item.renderer().type()}")
    made = gh("style", table=table, kind="by_value",
              options={"field": "floors", "colours": ["255,255,255,255", "0,0,0,255"], "classes": 3})["made"]
    expect(made == 3 and item.renderer().type() == "graduatedSymbol", f"{made}")
    gh("style", table=table, kind="by_field", options={"field": "use"})
    expect(item.renderer().type() == "singleSymbol")
    gh("style", table=table, kind="labels", options={"expression": '"use" || \' \' || "floors"', "size": 9})
    expect(item.labelsEnabled())
    gh("style", table=table, kind="labels", options={"expression": ""})
    expect(not item.labelsEnabled())
    gh("style", table=table, kind="three_d", options={"fill": "10,200,10,255", "height": 'to_real("floors") * 3',
                                                      "offset": 1.0})
    expect(item.renderer3D() is not None)
    for options, words in (({"fill": "red"}, "not a colour"), ({"line_style": "wavy"}, "line style")):
        reply = call("gh", call="style", args={"table": table, "kind": "symbol", "options": options})
        expect(not reply["ok"] and (words in reply["error"] or "invalid literal" in reply["error"]), str(reply))
    # no data was touched
    expect(control().preview().is_empty, "styling changed data")
    return "all kinds applied"


def pictures_of_the_rhino_panel():
    import clr
    import System
    from System.IO import File
    from System.Reflection import Assembly, BindingFlags

    clr.AddReference("Eto")
    import Eto.Forms as forms
    from Rhino.UI import RhinoEtoApp

    plugin().panel_host.connect()
    assembly = Assembly.Load(File.ReadAllBytes(os.path.join(REPO, "dotnet", "bin", "RhinoQgis.Rhino.rhp")))
    kind = assembly.GetType("RhinoQgis.RqPanel")
    panel = System.Activator.CreateInstance(kind, System.Array[System.Object](
        [System.UInt32(doc().RuntimeSerialNumber)]))
    panel = getattr(panel, "__implementation__", panel)
    form = forms.Form()
    form.Content = panel
    form.Owner = RhinoEtoApp.MainWindow
    form.Show()
    wait(2.0)
    flags = BindingFlags.NonPublic | BindingFlags.Instance
    doc().Objects.UnselectAll()
    for obj in list(objects())[:2]:
        obj.Select(True)
    kind.GetMethod("ProbeTab").Invoke(panel, System.Array[System.Object]([System.Int32(2)]))
    kind.GetMethod("RefreshSelection", flags).Invoke(panel, None)
    kind.GetMethod("RefreshAttributes", flags).Invoke(panel, None)   # the key list is on the Objects tab now
    wait(1.0)
    listing = kind.GetField("_attributes", flags).GetValue(panel)
    getattr(listing, "__implementation__", listing).SelectRow(0)
    shoot(panel, form, kind)
    # renaming on the selection keeps each object's own value
    reply = call_host("rename_selection_text", "floors", "storeys")
    expect(reply == 2, str(reply))
    values = sorted(o.Attributes.GetUserString("storeys") for o in list(objects())[:2])
    expect(len(set(values)) == 2, str(values))
    form.Close()


def call_host(name, *args):
    return getattr(plugin().panel_host, name)(*args)


def install():
    install_and_start()


run([install, into_rhino_without_a_link, linked_model, the_field_calculator, every_kind_of_styling,
     pictures_of_the_rhino_panel])
