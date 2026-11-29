"""Draw by height: the QGIS map shows higher things on top.

Run through spikes/m1_run_cycles.py with suite g24 and a NEW profile folder.
"""
import os

exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())

from qgis.core import QgsMapRendererSequentialJob, QgsMapSettings, QgsRectangle  # noqa: E402
from qgis.PyQt.QtCore import QSize  # noqa: E402

GROUP = "Rhino.Inside"


def surface(low, high, z, name):
    import Rhino.Geometry as rg

    doc().Layers.SetCurrentLayerIndex(rhino_layer(name), True)
    corners = [rg.Point3d(low, low, z), rg.Point3d(high, low, z), rg.Point3d(high, high, z), rg.Point3d(low, high, z)]
    return doc().Objects.AddBrep(rg.Brep.CreateFromCornerPoints(*corners, 0.001))


def table_of(path):
    return next(t for t, info in link().qgis.info.items() if info.rhino_path == path)


def tree_order():
    from qgis.core import QgsLayerTreeLayer

    names = {layer(t).id(): link().qgis.info[t].rhino_path for t in link().qgis.layers}
    group = next(g for g in [QgsProject.instance().layerTreeRoot()] for g in g.findGroups() if g.findLayers())
    return [names[n.layerId()] for n in group.children() if isinstance(n, QgsLayerTreeLayer) and n.layerId() in names]


def sorted_by_height(table):
    renderer = layer(table).renderer()
    return renderer.orderByEnabled() and [c.expression().expression() for c in renderer.orderBy().list()] == ["z_max($geometry)"]


def start():
    # the low layers are made first, so that plain QGIS would not put the roof on top
    surface(0, 30, 0.0, "Ground")
    surface(0, 20, 5.0, "Middle")
    surface(0, 10, 10.0, "Roof")
    surface(40, 50, 8.0, "Stack")  # high first: only sorting by height puts it on top
    surface(40, 50, 2.0, "Stack")
    options = control().quick_link_options()
    expect(control().quick_link(os.path.join(WORK, f"order-{time.time_ns()}.gpkg"), "EPSG:32635",
                                [500000, 4500000, 0], [l["path"] for l in options["layers"]], go_live=False),
           str(control().state.issues[-3:]))
    commit_all()
    expect(link().settings.draw_by_height, "a new link should draw by height")


def features_and_layers_are_in_height_order():
    expect(all(sorted_by_height(t) for t in link().qgis.layers), "a layer is not sorted")
    order = tree_order()
    expect(order.index("Roof") < order.index("Middle") < order.index("Ground"), str(order))
    expect(all(QgsProject.instance().mapLayer(layer(t).id()) is not None for t in link().qgis.layers),
           "a layer left the project")
    # two surfaces in one layer: the higher one, added first, is the one seen
    item = layer(table_of("Stack"))
    features = {round(next(f.geometry().vertices()).z()): f.id() for f in item.getFeatures()}
    from qgis.core import QgsFillSymbol, QgsProperty, QgsSingleSymbolRenderer, QgsSymbolLayer

    symbol = QgsFillSymbol.createSimple({"outline_style": "no"})
    symbol.symbolLayer(0).setDataDefinedProperty(
        QgsSymbolLayer.PropertyFillColor,
        QgsProperty.fromExpression(f"if($id={features[8]},'255,0,0','0,0,255')"))
    old = item.renderer()
    painted = QgsSingleSymbolRenderer(symbol)
    painted.setOrderBy(old.orderBy())
    painted.setOrderByEnabled(True)
    item.setRenderer(painted)
    settings = QgsMapSettings()
    settings.setLayers([item])
    settings.setDestinationCrs(item.crs())
    settings.setExtent(QgsRectangle(500040, 4500040, 500050, 4500050))
    settings.setOutputSize(QSize(50, 50))
    job = QgsMapRendererSequentialJob(settings)
    job.start()
    job.waitForFinished()
    colour = job.renderedImage().pixelColor(25, 25)
    expect(colour.red() > 200 and colour.blue() < 80, f"the lower surface is on top: {colour.name()}")
    return {"layers, top first": order}


def a_new_height_moves_the_layer_at_the_next_pull():
    import Rhino.Geometry as rg

    from qgis.core import QgsVectorLayer

    # a layer that is not linked, in the middle of the group: it must stay where it is
    other = QgsVectorLayer("Point?crs=EPSG:32635", "not linked", "memory")
    QgsProject.instance().addMapLayer(other, False)
    group = next(g for g in QgsProject.instance().layerTreeRoot().findGroups() if g.findLayers())
    group.insertLayer(1, other)
    ground = next(o for o in objects() if str(doc().Layers[o.Attributes.LayerIndex].FullPath) == "Ground")
    doc().Objects.Transform(ground.Id, rg.Transform.Translation(0, 0, 50), True)
    transfer("pull")
    commit_all()
    order = tree_order()
    expect(order[0] == "Ground" and order.index("Roof") < order.index("Middle"), str(order))
    names = [n.name() for n in group.children()]
    expect(names.index("not linked") == 1, f"the other layer moved: {names}")
    expect(all(QgsProject.instance().mapLayer(layer(t).id()) is not None for t in link().qgis.layers))
    QgsProject.instance().removeMapLayer(other.id())
    return order


def the_users_own_arrangement_stays():
    from qgis.core import QgsLayerTreeLayer

    group = next(g for g in QgsProject.instance().layerTreeRoot().findGroups() if g.findLayers())
    nodes = [n for n in group.children() if isinstance(n, QgsLayerTreeLayer)
             and n.layerId() == layer(table_of("Ground")).id()]
    group.addChildNode(nodes[0].clone())
    group.removeChildNode(nodes[0])
    mine = tree_order()
    expect(mine[-1] != "Roof" and mine.index("Ground") > mine.index("Roof"), str(mine))
    surface(60, 70, 1.0, "Roof")
    transfer("pull")
    commit_all()
    expect(tree_order() == mine, f"{mine} became {tree_order()}")


def styling_switching_off_and_reopening():
    table = table_of("Roof")
    from rhino_inside_qgis.app.bridge import Bridge
    import json

    reply = json.loads(Bridge(control(), None).handle("gh", json.dumps(
        {"call": "style", "args": {"table": table, "kind": "symbol", "options": {"fill": "10,200,10,255"}}})))
    expect(reply["ok"] and sorted_by_height(table), f"{reply} styling dropped the order")
    path = link().path
    control().close_link()
    QgsProject.instance().removeAllMapLayers()
    from qgis.core import QgsVectorLayer

    alone = QgsVectorLayer(f"{path}|layername={table}", table, "ogr")
    expect(alone.renderer().orderByEnabled(), "the file alone lost the drawing order")
    expect(control().open_link(path), str(control().state.issues[-3:]))
    expect(control().set_draw_by_height(False))
    expect(not any(layer(t).renderer().orderByEnabled() for t in link().qgis.layers), "still sorted when off")
    expect(control().set_draw_by_height(True) and all(sorted_by_height(t) for t in link().qgis.layers))
    expect(control().preview().is_empty, "drawing order changed data")


def install():
    install_and_start()


run([install, start, features_and_layers_are_in_height_order, a_new_height_moves_the_layer_at_the_next_pull,
     the_users_own_arrangement_stays, styling_switching_off_and_reopening])
