"""Gap closing (M8): the link wizard, linking layers in place, changing the linked
layers, sync history and resolving several conflicts at once.

Run through spikes/m1_run_cycles.py with suite g10 and a NEW profile folder.
"""
import json
import os

exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())

from qgis.core import QgsVectorFileWriter, QgsWkbTypes  # noqa: E402


def pull():
    result = transfer("pull", True)
    commit_all()
    return result


def push():
    result = transfer("push", True)
    commit_all()
    return result


def reset():
    control().close_link()
    clear_rhino()
    for item in list(QgsProject.instance().mapLayers().values()):
        if item.isEditable():
            item.rollBack()
        QgsProject.instance().removeMapLayer(item.id())


def write_table(path, table, definition, rows, first):
    memory = QgsVectorLayer(definition, table, "memory")
    added = []
    for wkt, values in rows:
        item = QgsFeature(memory.fields())
        item.setGeometry(QgsGeometry.fromWkt(wkt))
        item.setAttributes(values)
        added.append(item)
    memory.dataProvider().addFeatures(added)
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.layerName = "GPKG", table
    options.actionOnExistingFile = (QgsVectorFileWriter.CreateOrOverwriteFile if first
                                    else QgsVectorFileWriter.CreateOrOverwriteLayer)
    result = QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, QgsProject.instance().transformContext(),
                                                       options)
    expect(result[0] == QgsVectorFileWriter.NoError, str(result))


def project_layer(path, table):
    item = QgsVectorLayer(f"{path}|layername={table}", table, "ogr")
    expect(item.isValid(), table)
    QgsProject.instance().addMapLayer(item)
    return item


def check(widget, name):
    from qgis.PyQt.QtCore import Qt

    for index in range(widget.count()):
        item = widget.item(index)
        if item.text() == name or item.text().startswith(name + " "):
            item.setCheckState(Qt.Checked)
            return item
    raise AssertionError(f"{name} is not listed: {[widget.item(i).text() for i in range(widget.count())]}")


def the_wizard_walks_through_a_new_link():
    from rhino_inside_qgis.ui_qgis.wizard import CHECK, COORDINATES, FILE, LAYERS, NewLinkDialog

    reset()
    memory_layer("trees", "PointZ?crs=EPSG:32635&field=species:string",
                 [("PointZ(500120 4500310 4)", ["oak"]), ("PointZ(500180 4500330 5)", ["pine"])])
    wizard = NewLinkDialog(iface.mainWindow())
    wizard.restart()
    expect(wizard.currentId() == FILE and wizard.file_problem(), "an empty file name must be refused")
    path = os.path.join(WORK, f"wizard-{time.time_ns()}.gpkg")
    wizard.path_edit.setText(path)
    wizard.next()
    expect(wizard.currentId() == LAYERS and wizard.layer_problem(), "nothing chosen must be refused")
    check(wizard.layer_list, "trees")
    wizard.families["line"].setChecked(True)
    wizard.next()
    expect(wizard.currentId() == COORDINATES, str(wizard.currentId()))
    expect(not wizard.coordinate_problem(), wizard.coordinate_problem())
    origin = wizard.values()["origin"]
    expect(abs(origin[0] - 500150) <= 100 and abs(origin[1] - 4500320) <= 100, f"origin not suggested: {origin}")
    wizard.crs.setCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
    expect(wizard.coordinate_problem(), "degrees must be refused")
    wizard.crs.setCrs(QgsCoordinateReferenceSystem("EPSG:32635"))
    wizard.next()
    wizard.next()
    expect(wizard.currentId() == CHECK, str(wizard.currentId()))
    expect("trees" in wizard.summary.text() and path in wizard.summary.text(), wizard.summary.text())
    expect(control().create_link(**wizard.values()), str(control().state.issues[-3:]))
    expect(sorted(link().qgis.layers) == ["rhino_lines", "trees"], str(list(link().qgis.layers)))
    push()
    expect(len(objects()) == 2)


def make_project_file():
    path = os.path.join(WORK, f"project-{time.time_ns()}.gpkg")
    write_table(path, "wells", "MultiPointZ?crs=EPSG:32635&field=name:string&field=depth:integer",
                [("MultiPointZ((500010 4500010 1))", ["w1", 12]), ("MultiPointZ((500020 4500020 2))", ["w2", 30])],
                True)
    write_table(path, "pipes", "LineStringZ?crs=EPSG:32635&field=name:string",
                [("LineStringZ(500000 4500000 1, 500050 4500000 1)", ["p1"])], False)
    write_table(path, "flat", "Point?crs=EPSG:32635&field=name:string", [("Point(500000 4500000)", ["f"])], False)
    return path


def existing_layers_are_linked_in_place():
    from rhino_inside_qgis.ui_qgis.wizard import NewLinkDialog

    reset()
    path = make_project_file()
    ctx["project"] = path
    layers = {t: project_layer(path, t) for t in ("wells", "pipes", "flat")}
    before = len(QgsProject.instance().mapLayers())
    wizard = NewLinkDialog(iface.mainWindow())
    wizard.restart()
    wizard.in_place.setChecked(True)
    wizard.path_edit.setText(path)
    wizard.next()
    check(wizard.adopt_list, "wells")
    check(wizard.adopt_list, "pipes")
    greyed = [wizard.adopt_list.item(i).text() for i in range(wizard.adopt_list.count())
              if not wizard.adopt_list.item(i).flags() & 32]  # 32: enabled
    expect(len(greyed) == 1 and "flat" in greyed[0] and "two-dimensional" in greyed[0], str(greyed))
    wizard.next()
    expect(not wizard.crs.isEnabled() and wizard.crs.crs().authid() == "EPSG:32635", "the layers fix the CRS")
    values = wizard.values()
    values["origin"] = ORIGIN
    values["new_keys"] = "add"
    expect(control().create_link(**values), str(control().state.issues[-3:]))
    ctx["path"] = path
    expect({l.id() for l in link().qgis.layers.values()} == {layers["wells"].id(), layers["pipes"].id()},
           "the project's own layers must be the linked ones, not second copies")
    expect(len(QgsProject.instance().mapLayers()) == before + 1, "only the text table is added")
    expect(os.path.isfile(path + ".before-link.bak"), "no backup")
    expect(QgsWkbTypes.displayString(layers["pipes"].wkbType()) == "LineStringZ", "the layer type changed")
    expect([f["depth"] for f in layers["wells"].getFeatures()] == [12, 30])
    expect(all(f["rq_uuid"] for f in layers["wells"].getFeatures()))
    result = push()
    expect(not problems(result), str(problems(result)))
    expect(len(objects()) == 3 and one(name="w2").Geometry.Location.Z == 2)
    settled("adopted")


def edits_go_into_the_adopted_layers_and_misfits_are_reported():
    import Rhino.Geometry as rg

    set_text(one(name="w1"), depth="15")
    doc().Objects.Transform(one(name="p1").Id, rg.Transform.Translation(0, 5, 0), True)
    result = pull()
    expect(not problems(result), str(problems(result)))
    expect(sorted(f["depth"] for f in layer("wells").getFeatures()) == [15, 30])
    line = next(layer("pipes").getFeatures()).geometry()
    expect(abs(line.vertexAt(0).y() - 4500005) < 1e-6 and not line.isMultipart(), line.asWkt(2))
    settled("edited")
    # an arc cannot go into a straight-segment layer: say so, never approximate silently
    doc().Objects.Add(rg.ArcCurve(rg.Arc(rg.Point3d(0, 20, 1), rg.Point3d(5, 25, 1), rg.Point3d(10, 20, 1))),
                      attributes_on("QGIS::pipes", name="arc"))
    result = pull()
    expect([i for i in result.issues if i.severity.value == "error" and "pipes" in i.message], str(result.issues))
    expect(layer("pipes").featureCount() == 1 and len(objects(name="arc")) == 1)
    doc().Objects.Delete(one(name="arc"), True)
    control().close_link()
    expect(control().open_link(ctx["path"]), str(control().state.issues[-3:]))
    settled("adopted, reopened")
    reasons = []
    expect(not control().create_link(ctx["path"], QgsCoordinateReferenceSystem("EPSG:32635"), ORIGIN, [], [],
                                     adopt=[project_layer(ctx["project"], "flat")]), "a second link was made")
    reasons.append(control().state.issues[-1].message)
    expect("already holds a link" in reasons[0], reasons[0])


def layers_can_be_added_moved_and_unlinked():
    import Rhino.Geometry as rg

    reset()
    new_link("mapping", rhino_layers=("point",))
    doc().Objects.Add(rg.Point(rg.Point3d(1, 1, 0)), attributes_on("QGIS::rhino_points", name="keep"))
    pull()
    expect(control().add_linked_layer("line", "Site::Roads"), str(control().state.issues[-2:]))
    expect(not control().add_linked_layer("line", "Site::Roads"), "added twice")
    source = memory_layer("benches", "PointZ?crs=EPSG:32635&field=name:string",
                          [("PointZ(500030 4500030 1)", ["bench"])])
    expect(control().add_linked_layer(source=source), str(control().state.issues[-2:]))
    expect(sorted(link().qgis.layers) == ["benches", "rhino_lines", "rhino_points"], str(list(link().qgis.layers)))
    result = push()
    expect(not problems(result), str(problems(result)))
    expect(one(name="bench").Geometry.Location.X == 30)
    doc().Objects.Add(rg.LineCurve(rg.Point3d(0, 0, 0), rg.Point3d(9, 0, 0)), attributes_on("Site::Roads",
                                                                                            name="road"))
    doc().Layers[rhino_layer("Site::Roads")].SetUserString("owner", "city")
    pull()
    settled("added")
    # change the Rhino layer
    expect(control().move_rhino_layer("Site::Roads", "Design::Streets"), str(control().state.issues[-3:]))
    road = one(name="road")
    expect(str(doc().Layers[road.Attributes.LayerIndex].FullPath) == "Design::Streets")
    expect(str(doc().Layers[rhino_layer("Design::Streets")].GetUserString("owner")) == "city", "layer text lost")
    pull()
    settled("moved")
    # unlink it again: both sides keep their data
    set_text(road, name="road changed")
    expect(not control().unlink_rhino_layer("Design::Streets"), "unlinked with pending changes")
    pull()
    expect(control().unlink_rhino_layer("Design::Streets"), str(control().state.issues[-3:]))
    expect(sorted(link().qgis.layers) == ["benches", "rhino_points"])
    kept = one(name="road changed")
    expect(not kept.Attributes.GetUserString("rq_uuid") and not kept.Attributes.GetUserString("rq_link"))
    expect(any(l.name() == "rhino_lines" and l.featureCount() == 1
               for l in QgsProject.instance().mapLayers().values()), "the QGIS layer lost its feature")
    settled("unlinked")
    result = pull()
    expect(not problems(result), f"unlinking leaves warnings behind: {result.issues}")
    control().close_link()
    expect(control().open_link(ctx["path"]), str(control().state.issues[-3:]))
    settled("mapping reopened")
    expect(control().unlink_rhino_layer("QGIS::benches"), str(control().state.issues[-3:]))
    expect(not control().unlink_rhino_layer("QGIS::rhino_points"), "unlinked the last layer")


def history_records_what_each_sync_did():
    set_text(one(name="keep"), note="x")
    result = pull()
    expect(not problems(result), str(result.issues))
    rows = control().history()
    expect(rows and rows[0][1] == "Pull from Rhino" and rows[0][2] >= 1, str(rows[:3]))
    expect(any(r[1] == "layers changed" for r in rows), str(rows))
    expect(all("keep" not in str(r) for r in rows), "history must hold counts only")
    expect(control().set_live(True, "both"))
    wait(1.0)
    set_text(one(name="keep"), note="live")
    wait(2.0)
    control().set_live(False)
    commit_all()
    expect(control().history()[0][1] == "Live", str(control().history()[:2]))
    from rhino_inside_qgis.ui_qgis.more_tabs import HistoryDialog

    plugin().dock.issues_tab.buttons["history"].click()
    dialog = plugin().dock.issues_tab.history_dialog
    expect(dialog.table.rowCount() == len(control().history()))
    dialog.close()
    return control().history()[:3]


def several_conflicts_are_resolved_at_once():
    from rhino_inside_qgis.app.bridge import Bridge

    reset()
    new_link("bulk", rhino_layers=("point",))
    import Rhino.Geometry as rg

    for number in range(4):
        doc().Objects.Add(rg.Point(rg.Point3d(number, 0, 0)),
                          attributes_on("QGIS::rhino_points", name=f"c{number}", v="0"))
    pull()
    for number in range(4):
        table, item = feature_by("name", f"c{number}")
        layer(table).startEditing()
        layer(table).changeAttributeValue(item.id(), layer(table).fields().indexOf("v"), f"qgis{number}")
        set_text(one(name=f"c{number}"), v=f"rhino{number}")
    commit_all()
    bridge = Bridge(control(), None)

    def call(command, **args):
        return json.loads(bridge.handle(command, json.dumps(args)))

    call("find_conflicts")
    shown = call("state")["state"]["conflicts"]
    expect(len(shown) == 4, str(shown))
    refused = call("resolve_many", items=[{"index": 0, "text": "stale"}], choice="rhino")
    expect(not refused["ok"] and len(call("state")["state"]["conflicts"]) == 4, str(refused))
    chosen = [{"index": i, "text": shown[i]} for i in (0, 1, 2)]
    done = call("resolve_many", items=chosen, choice="qgis")
    expect(done["ok"] and done["resolved"] == 3, str(done))
    commit_all()
    call("find_conflicts")
    expect(len(call("state")["state"]["conflicts"]) == 1)
    resolved = [o for o in objects() if str(o.Attributes.GetUserString("v")).startswith("qgis")]
    expect(len(resolved) == 3, str([o.Attributes.GetUserString("v") for o in objects()]))
    expect(call("history")["rows"], "no history over the bridge")


def the_layers_tab_offers_the_changes():
    from qgis.PyQt.QtWidgets import QPushButton

    names = {b.objectName() for b in iface.mainWindow().findChildren(QPushButton)}
    expect({"addLinkedLayer", "moveRhinoLayer", "unlinkLayer", "history"} <= names, str(sorted(names)))


def install():
    install_and_start()


run([install, the_wizard_walks_through_a_new_link, existing_layers_are_linked_in_place,
     edits_go_into_the_adopted_layers_and_misfits_are_reported, layers_can_be_added_moved_and_unlinked,
     history_records_what_each_sync_did, several_conflicts_are_resolved_at_once,
     the_layers_tab_offers_the_changes])
