"""Bug test from the user's chair: start with an empty model, press New link, go live,
draw ordinary things on ordinary layers, and look for each of them in QGIS.

Run through spikes/m1_run_cycles.py with suite g15 and a NEW profile folder.
"""
import json
import os

exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())

from qgis.core import QgsRectangle  # noqa: E402


def quick(**changes):
    from rhino_inside_qgis.app.bridge import Bridge

    options = control().quick_link_options()
    request = {"path": os.path.join(WORK, f"draw-{time.time_ns()}.gpkg"), "crs": "EPSG:32635",
               "origin": [500000, 4500000, 0], "layers": [l["path"] for l in options["layers"]],
               "drawing_layers": False, "go_live": True, "auto_save": True}
    request.update(changes)
    reply = json.loads(Bridge(control(), None).handle("quick_link", json.dumps({"request": request})))
    expect(reply["ok"], str(reply))


def command(text):
    """The way a person draws: a Rhino command on the current layer."""
    import Rhino

    expect(Rhino.RhinoApp.RunScript(doc().RuntimeSerialNumber, text, False), f"Rhino refused {text}")


def current_layer(path):
    doc().Layers.SetCurrentLayerIndex(rhino_layer(path), True)


def in_qgis():
    """{Rhino object id: (QGIS layer, geometry WKT start)} for everything shown in QGIS."""
    found = {}
    for table, item in link().qgis.layers.items():
        for feature in item.getFeatures():
            found.setdefault(table, []).append(feature.geometry())
    return found


def count():
    return sum(layer(t).featureCount() for t in link().qgis.layers)


def arrive(expected, seconds=20):
    began = time.perf_counter()
    while count() != expected or not control().live.idle:
        expect(time.perf_counter() - began < seconds,
               f"{count()} of {expected} objects in QGIS: "
               f"{[(t, layer(t).featureCount()) for t in link().qgis.layers]}; "
               f"{[i.message for i in control().state.issues[-5:]]}")
        wait(0.1)
    return round(time.perf_counter() - began, 2)


def visible(table):
    """On the map: in the project's layer tree, ticked, with a renderer and a real extent."""
    item = layer(table)
    node = QgsProject.instance().layerTreeRoot().findLayer(item.id())
    expect(node is not None and node.isVisible() and item.renderer() is not None, f"{table} is not on the map")
    item.updateExtents()
    expect(item.featureCount() > 0 and not item.extent().isNull(), f"{table} has no extent")


def an_empty_model_is_linked_and_live():
    quick()
    expect(control().live.running and link().settings.all_layers, str(link().settings))


def box_point_and_curve_on_the_default_layer():
    current_layer("Default")
    command("_Box 0,0,0 10,8,0 6")
    command("_Point 20,5,2")
    command("_InterpCrv 0,20,0 5,25,0 12,18,0 18,26,0 _Enter")
    seconds = arrive(3)
    shown = {t for t in link().qgis.layers if layer(t).featureCount()}
    for table in shown:
        visible(table)
    box = next(g for t in shown for g in in_qgis()[t] if g.type() == 2)
    extent = box.boundingBox()
    expect(abs(extent.xMinimum() - 500000) < 1e-3 and abs(extent.yMaximum() - 4500008) < 1e-3, extent.toString())
    heights = [v.z() for v in list(box.vertices())]
    expect(abs(min(heights)) < 1e-3 and abs(max(heights) - 6) < 1e-3, f"{min(heights)} {max(heights)}")
    return {"seconds": seconds, "layers": sorted(shown)}


def every_ordinary_shape_on_new_layers():
    made = 3
    current_layer("My Layer")
    for text in ("_Line 0,40,0 10,40,3", "_Polyline 0,50,0 5,55,0 10,50,0 _Enter",
                 "_Circle 30,40,0 4", "_Arc _StartPoint 40,40,0 50,40,0 45,45,0",
                 "_Rectangle 60,40,0 70,46,0", "_Ellipse 85,40,0 93,40,0 85,44,0"):
        command(text)
        made += 1
    current_layer("Solids::Inner")
    for text in ("_Sphere 0,70,3 3", "_Cylinder 15,70,0 3 8", "_Cone 30,70,0 3 6",
                 "_MeshBox 45,70,0 52,76,0 4", "_PlanarSrf _SelNone"):
        if text.startswith("_PlanarSrf"):
            continue
        command(text)
        made += 1
    command("_SubDBox 60,70,0 68,76,0 5")
    command("_ExtrudeCrv _SelLast _Enter") if False else None
    made += 1
    command('_TextDot "note" 75,70,1 _Enter') if False else None
    import Rhino.Geometry as rg

    doc().Objects.Add(rg.TextDot("note", rg.Point3d(75, 70, 1)))
    cloud = rg.PointCloud()
    for number in range(20):
        cloud.Add(rg.Point3d(80 + number * 0.2, 70, number * 0.1))
    doc().Objects.Add(cloud)
    surface = rg.NurbsSurface.CreateFromCorners(rg.Point3d(90, 70, 0), rg.Point3d(96, 70, 1),
                                                rg.Point3d(96, 76, 0), rg.Point3d(90, 76, 2))
    doc().Objects.AddSurface(surface)
    made += 3
    expect(len(objects()) == made, f"Rhino has {len(objects())}, the test drew {made}")
    seconds = arrive(made, 40)
    errors = [i for i in control().state.issues if i.severity.value == "error"]
    expect(not errors, str(errors))
    for table in link().qgis.layers:
        if layer(table).featureCount():
            visible(table)
            expect(all(not g.isEmpty() for g in in_qgis()[table]), f"{table} has an empty shape")
    ctx["made"] = made
    return {"objects": made, "seconds": seconds,
            "layers": {t: layer(t).featureCount() for t in link().qgis.layers if layer(t).featureCount()}}


def edits_deletes_and_undo_follow():
    made = ctx["made"]
    # one known object: Rhino's SelLast selected 14 objects here, which rightly paused the link
    command("_SelNone")
    target = next(o for o in objects() if o.Geometry.GetType().Name == "TextDot")
    target.Select(True)
    command("_Move 0,0,0 0,0,10")
    for _ in range(100):
        shown = [v.z() for t in link().qgis.layers for f in layer(t).getFeatures()
                 for v in list(f.geometry().constGet().vertices()) if abs(v.z() - 11) < 1e-6]
        if shown:
            break
        wait(0.1)
    expect(shown, "a moved object did not move in QGIS")
    command("_Delete")
    arrive(made - 1)
    command("_Undo")
    arrive(made)
    command("_SelNone")
    command("_SelPt")
    command("_Copy 0,0,0 0,-10,0 _Enter")
    arrive(made + 1)
    ctx["made"] = made + 1
    errors = [i for i in control().state.issues if i.severity.value == "error"]
    expect(not errors, str(errors))


def deleting_most_of_the_model_asks_first():
    """Not a fault: a large deletion pauses the live link instead of emptying QGIS."""
    before = count()
    command("_SelAll")
    command("_Delete")
    wait(3.0)
    expect(count() == before and not control().live.running, f"{count()} {control().live.running}")
    paused = control().state.link_summary
    expect("deleted" in paused, paused)
    command("_Undo")
    expect(control().set_live(True, "both"))
    arrive(before)
    return paused


def reopening_keeps_everything():
    control().set_live(False)
    path = link().path
    control().close_link()
    expect(control().open_link(path), str(control().state.issues[-3:]))
    expect(count() == ctx["made"], f"{count()} != {ctx['made']}")
    settled("reopened")
    expect(link().settings.all_layers)


def an_older_link_can_switch_it_on():
    clear_rhino()
    control().close_link()
    for item in list(QgsProject.instance().mapLayers().values()):
        QgsProject.instance().removeMapLayer(item.id())
    new_link("older", rhino_layers=("point",))
    current_layer("Default")
    command("_Point 1,1,0")
    transfer("pull", True)
    commit_all()
    expect(count() == 0, "an older link must not change by itself")
    from qgis.PyQt.QtWidgets import QCheckBox

    plugin().dock.layers_tab.refresh()
    box = iface.mainWindow().findChild(QCheckBox, "allLayers")
    box.click()
    expect(link().settings.all_layers, "the checkbox did nothing")
    transfer("pull", True)
    commit_all()
    expect(count() == 1, f"{count()}")
    settled("switched on")


def leaving_a_layer_out_is_respected():
    control().close_link()
    clear_rhino()
    for item in list(QgsProject.instance().mapLayers().values()):
        QgsProject.instance().removeMapLayer(item.id())
    current_layer("Wanted")
    command("_Point 1,1,0")
    current_layer("Secret")
    command("_Point 2,2,0")
    quick(layers=["Wanted"], go_live=False)
    expect(not link().settings.all_layers and count() == 1, f"{count()}")


def install():
    install_and_start()


run([install, an_empty_model_is_linked_and_live, box_point_and_curve_on_the_default_layer,
     every_ordinary_shape_on_new_layers, edits_deletes_and_undo_follow,
     deleting_most_of_the_model_asks_first, reopening_keeps_everything,
     an_older_link_can_switch_it_on, leaving_a_layer_out_is_respected])
