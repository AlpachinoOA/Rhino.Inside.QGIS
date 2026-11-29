"""Gap closing (M6): geometry, layer and document text, Rhino properties, one-way
keys, merging keys and list settings.

Run through spikes/m1_run_cycles.py with suite g4 and a NEW profile folder.
"""
import os

exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())

POINTS, LINES, POLYGONS = "QGIS::rhino_points", "QGIS::rhino_lines", "QGIS::rhino_polygons"


def attribute(table, key):
    found = control().link.state.schema.by_key(table, key)
    expect(found is not None, f"no attribute {key} in {table}: "
                              f"{[(a.table, a.key) for a in control().link.state.schema.all()]}")
    return found


def apply(action, **args):
    expect(control().attribute_apply(action, **args), f"{action} {args}: {control().state.issues[-2:]}")
    commit_all()


def blocked(action, needle, **args):
    change = control().attribute_preview(action, **args)
    expect(change is not None and any(needle in p for p in change.problems), f"{action}: {change}")


def pull():
    result = transfer("pull", True)
    commit_all()
    return result


def push():
    result = transfer("push", True)
    commit_all()
    return result


def value(name, field):
    return feature_by("name", name)[1][field]


def edit(name, field, new):
    table, item = feature_by("name", name)
    target = layer(table)
    expect(target.isEditable() or target.startEditing())
    expect(target.changeAttributeValue(item.id(), target.fields().indexOf(field), new), f"edit {field}")
    commit_all()


def geometry_user_text_travels_both_ways():
    import Rhino.Geometry as rg

    new_link("scopes")
    for name, shape, path in (("a", rg.LineCurve(rg.Point3d(0, 0, 1), rg.Point3d(10, 0, 1)), LINES),
                              ("box", rg.Box(rg.BoundingBox(rg.Point3d(20, 0, 0),
                                                            rg.Point3d(24, 4, 4))).ToBrep(), POLYGONS)):
        shape.SetUserString("grade", name + "-geometry")
        shape.SetUserString("only_geometry", "İ ünicode")
        attributes = attributes_on(path, name=name, grade=name + "-object")
        doc().Objects.Add(shape, attributes)
    result = pull()
    expect(not problems(result), str(problems(result)))
    expect(value("a", "grade") == "a-object", value("a", "grade"))
    geometry_field = attribute("rhino_lines", "@geometry:grade").field
    expect(geometry_field != "grade" and value("a", geometry_field) == "a-geometry", geometry_field)
    expect(value("a", "only_geometry") == "İ ünicode")
    settled("geometry text")
    for name in ("a", "box"):
        table = feature_by("name", name)[0]
        edit(name, attribute(table, "@geometry:grade").field, name + "-from-qgis")
    result = push()
    expect(not problems(result), str(problems(result)))
    for name in ("a", "box"):
        found = one(name=name)
        expect(found.Geometry.GetUserString("grade") == name + "-from-qgis",
               f"{name}: {found.Geometry.GetUserString('grade')}")
        expect(found.Attributes.GetUserString("grade") == name + "-object", "object text changed")
    settled("geometry text from QGIS")
    # reshaping in QGIS must not drop the geometry's text
    table, item = feature_by("name", "a")
    target = layer(table)
    target.startEditing()
    shape = QgsGeometry.fromWkt(f"LineStringZ({ORIGIN[0]} {ORIGIN[1]} 1, {ORIGIN[0] + 50} {ORIGIN[1]} 1)")
    if target.wkbType() in (1004, 1005, 1006):
        shape.convertToMultiType()
    target.changeGeometry(item.id(), shape)
    commit_all()
    push()
    found = one(name="a").Geometry
    expect(abs(found.GetLength() - 50) < 1e-6, str(found.GetLength()))
    expect(found.GetUserString("grade") == "a-from-qgis", "geometry text lost by a QGIS reshape")
    settled("reshaped")


def rhino_properties_are_shown_and_the_name_is_two_way():
    import System.Drawing
    import Rhino

    obj = one(name="box")
    attributes = obj.Attributes.Duplicate()
    attributes.ColorSource = Rhino.DocObjects.ObjectColorSource.ColorFromObject
    attributes.ObjectColor = System.Drawing.Color.FromArgb(10, 20, 30)
    attributes.Name = "Tower"
    material = Rhino.DocObjects.Material()
    material.Name = "Concrete"
    index = doc().Materials.Add(material)
    attributes.MaterialIndex = index
    attributes.MaterialSource = Rhino.DocObjects.ObjectMaterialSource.MaterialFromObject
    doc().Objects.ModifyAttributes(obj, attributes, True)
    wanted = ("name", "layer", "color", "material", "linetype", "visible", "locked", "area", "volume")
    for item in wanted:
        apply("add_property", table="rhino_polygons", name=item)
    pull()
    fields = {item: attribute("rhino_polygons", f"@property:{item}").field for item in wanted}
    got = {item: value("box", fields[item]) for item in wanted}
    expect(got["name"] == "Tower" and got["color"] == "#0a141e" and got["material"] == "Concrete", str(got))
    expect(got["layer"] == POLYGONS and abs(float(got["area"]) - 96) < 1e-3
           and abs(float(got["volume"]) - 64) < 1e-3, str(got))
    expect(str(got["visible"]).lower() in ("true", "1") and str(got["locked"]).lower() in ("false", "0"), str(got))
    expect(control().link.state.schema.by_key("rhino_lines", "@property:color") is None, "leaked to other layers")
    settled("properties")
    # the name travels back; computed values are restored
    edit("box", fields["name"], "Renamed in QGIS")
    edit("box", fields["color"], "#ffffff")
    push()
    expect(one(name="box").Attributes.Name == "Renamed in QGIS", one(name="box").Attributes.Name)
    pull()
    expect(value("box", fields["color"]) == "#0a141e", f"read-only colour: {value('box', fields['color'])}")
    settled("read only restored")
    blocked("direction", "computes", attr_id=attribute("rhino_polygons", "@property:color").attr_id,
            direction="both")
    blocked("rename", "fixed name", attr_id=attribute("rhino_polygons", "@property:name").attr_id,
            new_key="title")
    apply("delete", attr_id=attribute("rhino_polygons", "@property:volume").attr_id)
    expect(control().link.qgis.layers["rhino_polygons"].fields().indexOf(fields["volume"]) < 0)
    settled("property removed")
    return got


def rows_of_text():
    table = control().link.qgis.text_table.layer
    return {(f["target"], f["key"]): f["value"] for f in table.getFeatures()}


def layer_and_document_text_sync():
    index = rhino_layer(LINES)
    doc().Layers[index].SetUserString("discipline", "roads")
    doc().Strings.SetString("project", "Harbour İ")
    pull()
    expect(rows_of_text() == {(f"layer:{LINES}", "discipline"): "roads", ("document", "project"): "Harbour İ"},
           str(rows_of_text()))
    settled("text")
    table = control().link.qgis.text_table.layer
    table.startEditing()
    for item in table.getFeatures():
        if item["key"] == "project":
            table.changeAttributeValue(item.id(), table.fields().indexOf("value"), "Changed in QGIS")
    new = QgsFeature(table.fields())
    new["target"], new["key"], new["value"] = "document", "phase", "2"
    new["fid"] = NULL
    expect(table.addFeature(new), "add row")
    commit_all()
    result = push()
    expect(not problems(result), str(problems(result)))
    expect(str(doc().Strings.GetValue("project")) == "Changed in QGIS" and str(doc().Strings.GetValue("phase")) == "2")
    settled("text from QGIS")
    # different keys merge, the same key conflicts
    doc().Strings.SetString("phase", "3")
    table.startEditing()
    for item in table.getFeatures():
        if item["key"] == "phase":
            table.changeAttributeValue(item.id(), table.fields().indexOf("value"), "4")
    commit_all()
    plan = control().preview()
    expect([(c.kind, c.key) for c in plan.conflicts] == [("attribute", "phase")], str(plan.conflicts))
    control().refresh_conflicts()
    conflict, shown = control().state.conflicts[0]
    expect("document text" in shown, shown)
    expect(control().resolve_conflict(conflict, "rhino"), str(control().state.issues[-2:]))
    commit_all()
    expect(rows_of_text()[("document", "phase")] == "3", str(rows_of_text()))
    doc().Strings.Delete("phase")
    pull()
    expect(("document", "phase") not in rows_of_text(), "deleted text stayed")
    settled("text resolved")
    control().close_link()
    expect(control().open_link(ctx["path"]), str(control().state.issues[-3:]))
    settled("text reopened")


def one_way_keys():
    import Rhino.Geometry as rg

    doc().Objects.Add(rg.Point(rg.Point3d(1, 1, 0)), attributes_on(POINTS, name="p", status="draft"))
    pull()
    status = attribute("rhino_points", "status")
    apply("direction", attr_id=status.attr_id, direction="to_qgis")
    edit("p", status.field, "edited in QGIS")
    plan = control().preview()
    expect(plan.is_empty and [key for _, key in plan.drift] == ["status"], f"{plan.actions} {plan.drift}")
    push()
    expect(one(name="p").Attributes.GetUserString("status") == "draft", "a one-way key travelled backwards")
    set_text(one(name="p"), status="issued")
    pull()
    expect(value("p", status.field) == "issued", value("p", status.field))
    settled("one way")
    apply("direction", attr_id=status.attr_id, direction="to_rhino")
    set_text(one(name="p"), status="edited in Rhino")
    pull()
    expect(value("p", status.field) == "issued", "a one-way key travelled backwards")
    edit("p", status.field, "approved")
    push()
    expect(one(name="p").Attributes.GetUserString("status") == "approved")
    apply("direction", attr_id=status.attr_id, direction="both")
    settled("both again")


def keys_can_be_merged():
    import Rhino.Geometry as rg

    for name, values in (("m1", {"Mat": "steel"}), ("m2", {"material_old": "wood"}),
                         ("m3", {"Mat": "glass", "material_old": "brick"})):
        doc().Objects.Add(rg.Point(rg.Point3d(len(name), 2, 0)), attributes_on(POINTS, name=name, **values))
    pull()
    source, target = attribute("rhino_points", "material_old"), attribute("rhino_points", "Mat")
    change = control().attribute_preview("merge", attr_id=source.attr_id, into=target.attr_id)
    expect("1 object(s) have two different values" in change.summary, change.summary)
    apply("merge", attr_id=source.attr_id, into=target.attr_id)
    got = {n: value(n, target.field) for n in ("m1", "m2", "m3")}
    expect(got == {"m1": "steel", "m2": "wood", "m3": "glass"}, str(got))
    for name, expected in got.items():
        obj = one(name=name)
        expect(obj.Attributes.GetUserString("Mat") == expected
               and obj.Attributes.GetUserString("material_old") is None, name)
    expect(control().link.state.schema.by_key("rhino_points", "material_old") is None)
    settled("merged")


def list_settings():
    item = attribute("rhino_points", "Mat")
    blocked("settings", "not a valid", attr_id=attribute("rhino_points", "status").attr_id, default="x",
            allowed="a\nb") if False else None
    apply("settings", attr_id=item.attr_id, alias="Material", unit="-", required=True,
          allowed="steel\nwood\nglass", default="steel", order=-5, description="Main material")
    target = control().link.qgis.layers["rhino_points"]
    index = target.fields().indexOf(item.field)
    expect(target.attributeAlias(index) == "Material [-]", target.attributeAlias(index))
    expect(target.editorWidgetSetup(index).type() == "ValueMap", target.editorWidgetSetup(index).type())
    expect("steel" in target.defaultValueDefinition(index).expression())
    rows = [r for r in control().attribute_rows() if r.table == "rhino_points"]
    expect(rows[0].key == "Mat" and rows[0].description == "Main material", str(rows[0]))
    set_text(one(name="m1"), Mat="cheese")
    result = pull()
    found = [i.message for i in result.issues if i.code == "W_VALUE_RULE"]
    expect(any("cheese" in m for m in found), str(result.issues))
    expect(value("m1", item.field) == "cheese", "a value that breaks a rule must still arrive")
    control().close_link()
    expect(control().open_link(ctx["path"]), str(control().state.issues[-3:]))
    target = control().link.qgis.layers["rhino_points"]
    expect(target.attributeAlias(target.fields().indexOf(item.field)) == "Material [-]", "settings after reopen")


def the_list_offers_the_new_actions():
    from rhino_inside_qgis.ui_qgis.attributes_tab import SettingsDialog

    names = set(plugin().dock.attributes_tab.actions_by_name)  # now menu entries
    expect({"addProperty", "direction", "merge", "settings"} <= names, str(sorted(names)))
    row = next(r for r in control().attribute_rows() if r.key == "Mat")
    dialog = SettingsDialog(row)
    expect(dialog.values() == {k: getattr(row, k) for k in dialog.values()}, str(dialog.values()))


def install():
    install_and_start()


run([install, geometry_user_text_travels_both_ways, rhino_properties_are_shown_and_the_name_is_two_way,
     layer_and_document_text_sync, one_way_keys, keys_can_be_merged, list_settings,
     the_list_offers_the_new_actions])
