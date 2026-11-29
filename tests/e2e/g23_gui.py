"""Keys and fields added and deleted on either side, while the link is live and the QGIS
attribute table is open.

Run through spikes/m1_run_cycles.py with suite g23 and a NEW profile folder.
"""
import os

exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())

from qgis.core import QgsField  # noqa: E402
from qgis.PyQt.QtCore import QVariant  # noqa: E402


def until(label, done, seconds=25):
    began = time.perf_counter()
    while not done():
        expect(time.perf_counter() - began < seconds,
               f"{label}: never happened. Keys in Rhino: {rhino_keys()}; fields: {fields()}; "
               f"{control().state.link_summary}; {[i.message for i in control().state.issues[-4:]]}")
        wait(0.1)
    wait(0.8)
    expect(control().live.running, f"{label}: the live link stopped: {control().state.link_summary}")


def table():
    return next(t for t in link().qgis.layers if layer(t).featureCount() == 4)


def fields():
    return [f.name() for f in layer(table()).fields() if not f.name().startswith("rq_") and f.name() != "fid"]


def rhino_keys():
    return sorted({k for o in objects() for k in o.Attributes.GetUserStrings().AllKeys if not k.startswith("rq_")})


def with_key(key):
    return [o for o in objects() if o.Attributes.GetUserString(key)]


def set_key(obj, key, value):
    attributes = obj.Attributes.Duplicate()
    if value is None:
        attributes.DeleteUserString(key)
    else:
        attributes.SetUserString(key, value)
    doc().Objects.ModifyAttributes(obj, attributes, True)


def start():
    import Rhino.Geometry as rg

    doc().Layers.SetCurrentLayerIndex(rhino_layer("Things"), True)
    for number in range(4):
        made = doc().Objects.AddPoint(rg.Point3d(number, 0, 0))
        set_key(doc().Objects.FindId(made), "asset", f"A{number}")
        set_key(doc().Objects.FindId(made), "note", "keep")
    options = control().quick_link_options()
    expect(control().quick_link(os.path.join(WORK, f"keys-{time.time_ns()}.gpkg"), "EPSG:32635",
                                [500000, 4500000, 0], [l["path"] for l in options["layers"]], go_live=True),
           str(control().state.issues[-3:]))
    until("linked", lambda: {"asset", "note"} <= set(fields()))
    iface.showAttributeTable(layer(table()))
    wait(1.0)


def a_new_qgis_field_reaches_rhino():
    item = layer(table())
    item.startEditing()
    expect(item.addAttribute(QgsField("zone", QVariant.String)))
    item.updateFields()
    feature = next(item.getFeatures())
    item.changeAttributeValue(feature.id(), item.fields().indexOf("zone"), "north")
    until("value of a new field", lambda: len(with_key("zone")) == 1)
    expect(item.addAttribute(QgsField("spare", QVariant.String)))
    item.updateFields()
    expect(item.commitChanges(), str(item.commitErrors()))
    wait(2.0)
    # a field without values: the panel still shows it for selected objects
    doc().Objects.UnselectAll()
    next(iter(objects())).Select(True)
    shown = {v["key"] for v in plugin().panel_host.selection()["values"]}
    expect({"zone", "spare"} <= shown, str(shown))
    doc().Objects.UnselectAll()


def deleting_a_qgis_field_removes_the_rhino_key():
    item = layer(table())
    item.startEditing()
    expect(item.deleteAttribute(item.fields().indexOf("asset")))
    item.updateFields()
    wait(2.5)
    expect(len(with_key("asset")) == 4, "Rhino changed before the deletion was saved")
    expect(item.commitChanges(), str(item.commitErrors()))
    until("delete a field", lambda: not with_key("asset"))
    expect("asset" not in fields(), str(fields()))
    expect(not any(a.key == "asset" for a in link().state.schema.all()), "still in the key list")
    expect(len(with_key("note")) == 4, "another key was touched")
    return rhino_keys()


def deleting_two_fields_at_once():
    item = layer(table())
    item.startEditing()
    for name in ("zone", "spare"):
        expect(item.deleteAttribute(item.fields().indexOf(name)))
        item.updateFields()
    expect(item.commitChanges(), str(item.commitErrors()))
    until("delete two fields", lambda: not with_key("zone"))
    expect(fields() == ["note"], str(fields()))


def rhino_keys_come_and_go():
    for number, obj in enumerate(list(objects())):
        set_key(obj, "owner", f"o{number}")
    until("a new Rhino key", lambda: "owner" in fields()
          and sum(1 for f in layer(table()).getFeatures() if str(f["owner"]).startswith("o")) == 4)
    set_key(list(objects())[0], "owner", None)
    until("one value removed", lambda: sum(1 for f in layer(table()).getFeatures()
                                           if str(f["owner"]).startswith("o")) == 3)
    expect("owner" in fields(), "the field went although other objects still have the key")
    for obj in list(objects()):
        set_key(obj, "owner", None)
    until("the key removed everywhere", lambda: "owner" not in fields())
    expect(not any(a.key == "owner" for a in link().state.schema.all()))
    set_key(list(objects())[0], "owner", "back")
    until("the key again", lambda: "owner" in fields())


def without_live_a_push_follows_too():
    control().set_live(False)
    commit_all()
    item = layer(table())
    item.startEditing()
    expect(item.deleteAttribute(item.fields().indexOf("note")))
    expect(item.commitChanges(), str(item.commitErrors()))
    wait(1.5)
    expect(len(with_key("note")) == 4, "changed without a push")
    transfer("push")
    expect(not with_key("note") and "note" not in fields(), f"{rhino_keys()} {fields()}")
    expect(control().preview().is_empty, "something is left to do")
    errors = [i.message for i in control().state.issues if i.severity.value == "error"]
    expect(not errors, str(errors))


def the_plugin_offers_shp_import_and_has_an_icon():
    """Loads the assembly from bytes: Rhino's registration is not touched."""
    import System
    from System.IO import File
    from System.Reflection import Assembly, BindingFlags

    assembly = Assembly.Load(File.ReadAllBytes(os.path.join(REPO, "dotnet", "bin", "RhinoQgis.Rhino.rhp")))
    plugin_type = assembly.GetType("RhinoQgis.RqPlugin")
    expect(plugin_type.BaseType.Name == "FileImportPlugIn", str(plugin_type.BaseType))
    method = assembly.GetType("RhinoQgis.PanelIcon").GetMethod("Make", BindingFlags.Public | BindingFlags.Static)
    icon = method.Invoke(None, System.Array[System.Object]([]))
    icon = getattr(icon, "__implementation__", icon)
    bitmap = icon.ToBitmap()
    middle = bitmap.GetPixel(bitmap.Width // 2, 3)
    expect(bitmap.Width == 32 and middle.A == 255 and middle.G > middle.R, f"{bitmap.Width} {middle}")
    return str(middle)


def install():
    install_and_start()


run([install, start, a_new_qgis_field_reaches_rhino, deleting_a_qgis_field_removes_the_rhino_key,
     deleting_two_fields_at_once, rhino_keys_come_and_go, without_live_a_push_follows_too])
