"""Other plug-ins that read and write Rhino key-values (Elefront and the like) work with the link.

They all end up in Rhino's own object user text, through a few different calls. Each one must reach
QGIS, whatever it is called; a QGIS edit must reach Rhino with the key's spelling untouched; and the
geometry Grasshopper gets from our components carries the Rhino object's id, which is how such plug-ins
find an object's attributes.

Run through spikes/m1_run_cycles.py with suite g30 and a NEW profile folder.
"""
import os

exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())

from qgis.core import QgsProject  # noqa: E402

ORIGIN = (500000.0, 4500000.0, 0.0)


def settle(label, seconds=60):
    began = time.perf_counter()
    wait(0.8)
    while not (control().live.idle and control().live.remaining == 0):
        expect(time.perf_counter() - began < seconds, f"{label}: the live link did not finish")
        wait(0.1)
    wait(0.4)
    expect(control().live.running, f"{label}: stopped: {control().state.link_summary}")
    errors = [i.message for i in control().state.issues if i.severity.value == "error"]
    expect(not errors, f"{label}: {errors[:3]}")


def point_feature(name):
    for table in link().qgis.layers:
        for feature in layer(table).getFeatures():
            if feature.fieldNameIndex("name") >= 0 and str(feature["name"]) == name:
                return layer(table), feature
    return None, None


def values_of(item, feature):
    return {field.name(): feature[field.name()] for field in item.fields()}


def other_plugins_write_user_text_in_every_way():
    import Rhino
    import Rhino.DocObjects as dobj
    import Rhino.Geometry as rg

    clear_rhino()
    first = doc().Objects.AddPoint(rg.Point3d(10, 20, 30))
    options = control().quick_link_options()
    expect(control().quick_link(os.path.join(WORK, f"interop-{time.time_ns()}.gpkg"), "EPSG:32635", list(ORIGIN),
                                [l["path"] for l in options["layers"]], go_live=True), str(control().state.issues[-3:]))
    settle("link")

    # 1 a bake: the object is born with its user text (what "bake with attributes" does)
    attributes = dobj.ObjectAttributes()
    attributes.SetUserString("name", "baked")
    attributes.SetUserString("Fläche (m²)", "12,5")
    attributes.SetUserString("ELEF_Key", "A")
    baked = doc().Objects.AddPoint(rg.Point3d(1, 2, 3), attributes)
    # 2 an existing object changed through ModifyAttributes
    obj = doc().Objects.FindId(first)
    changed = obj.Attributes.Duplicate()
    changed.SetUserString("name", "modified")
    changed.SetUserString("via", "ModifyAttributes")
    doc().Objects.ModifyAttributes(obj, changed, True)
    # 3 the same object's attributes edited in place, then committed
    third = doc().Objects.AddPoint(rg.Point3d(4, 5, 6))
    live = doc().Objects.FindId(third)
    live.Attributes.SetUserString("name", "committed")
    live.Attributes.SetUserString("via", "CommitChanges")
    live.CommitChanges()
    settle("three ways of writing")

    item, feature = point_feature("baked")
    expect(feature is not None, "the baked object did not reach QGIS")
    found = values_of(item, feature)
    expect(found.get("Fläche (m²)") == "12,5" or any(v == "12,5" for v in found.values()), str(found))
    expect(any(k.lower() == "elef_key" and v == "A" for k, v in found.items()), str(found))
    _, feature = point_feature("modified")
    expect(feature is not None and "ModifyAttributes" in [str(v) for v in values_of(*point_feature("modified")).values()], "ModifyAttributes did not arrive")
    item, feature = point_feature("committed")
    expect(feature is not None and "CommitChanges" in [str(v) for v in values_of(item, feature).values()], "CommitChanges did not arrive")

    # 4 a value edited in QGIS reaches Rhino, and the key keeps its spelling, accents and case
    item, feature = point_feature("baked")
    column = next(f.name() for f in item.fields() if f.name().lower().startswith("fl") and "m" in f.name().lower())
    item.startEditing()
    item.changeAttributeValue(feature.id(), item.fields().indexOf(column), "13,25")
    expect(item.commitChanges(), str(item.commitErrors()))
    settle("QGIS edit")
    strings = {k: doc().Objects.FindId(baked).Attributes.GetUserString(k) for k in ("Fläche (m²)", "ELEF_Key")}
    expect(strings["Fläche (m²)"] == "13,25" and strings["ELEF_Key"] == "A", str(strings))
    # rq_uuid and rq_link are the link's own marks on every linked object; nothing else is added
    keys = [str(k) for k in doc().Objects.FindId(baked).Attributes.GetUserStrings().AllKeys if not str(k).startswith("rq_")]
    expect(sorted(keys) == sorted(["name", "Fläche (m²)", "ELEF_Key"]), f"keys changed: {keys}")
    return {"user text written four ways": 4}


def geometry_from_our_components_carries_the_rhino_id():
    import System
    from System import Array, Object
    from System.IO import File
    from System.Reflection import Assembly, BindingFlags
    import Rhino
    import Rhino.Geometry as rg

    expect(control().open_grasshopper(), str(control().state.issues[-2:]))
    identity = doc().Objects.AddPoint(rg.Point3d(7, 8, 9))
    assembly = Assembly.Load(File.ReadAllBytes(os.path.join(REPO, "dotnet", "bin", "RhinoQgis.GH.gha")))
    wire = next(t for t in assembly.GetTypes() if t.Name == "Wire")
    flags = BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Static
    method = next(m for m in wire.GetMethods(flags) if m.Name == "ToGoo" and len(m.GetParameters()) == 3)
    point = rg.Point(rg.Point3d(7, 8, 9))
    goo = method.Invoke(None, Array[Object]([point, str(identity), True]))
    expect(goo.ReferenceID == identity, f"the geometry carries {goo.ReferenceID}, not {identity}")
    none = method.Invoke(None, Array[Object]([point, str(System.Guid.NewGuid()), True]))
    expect(none.ReferenceID == System.Guid.Empty, "an id that is not in the document must not be claimed")
    several = method.Invoke(None, Array[Object]([point, str(identity), False]))
    expect(several.ReferenceID == System.Guid.Empty, "one feature of many shapes must not claim one id")
    return {"reference id": str(goo.ReferenceID)}


def only_standalone_components_show_without_qgis():
    import System
    from System import AppDomain
    from System.IO import File
    from System.Reflection import Assembly
    import Grasshopper.Kernel as gk

    expect(control().open_grasshopper(), str(control().state.issues[-2:]))
    assembly = Assembly.Load(File.ReadAllBytes(os.path.join(REPO, "dotnet", "bin", "RhinoQgis.GH.gha")))
    components = [t for t in assembly.GetTypes() if (not t.IsAbstract) and t.IsSubclassOf(gk.GH_Component)]
    expect(len(components) > 30, f"only {len(components)} components found")

    def exposures():
        return {System.Activator.CreateInstance(t).Name: str(System.Activator.CreateInstance(t).Exposure) for t in components}

    linked = exposures()
    expect(all(v == "primary" for v in linked.values()), "with QGIS every component shows: " + str([k for k, v in linked.items() if v != "primary"]))
    key = "RhinoQgis.Bridge"
    saved = AppDomain.CurrentDomain.GetData(key)
    AppDomain.CurrentDomain.SetData(key, None)
    try:
        alone = exposures()
    finally:
        AppDomain.CurrentDomain.SetData(key, saved)
    shown = sorted(k for k, v in alone.items() if v == "primary")
    expected = sorted(["Project CRS", "Set Project CRS", "Convert Coordinates", "Map to Model", "Model to Map", "Import Map File", "Export Map File"])
    expect(shown == expected, f"alone, Grasshopper shows {shown}")
    return {"components": len(components), "shown alone": len(shown)}


def install():
    install_and_start()


run([install, other_plugins_write_user_text_in_every_way, geometry_from_our_components_carries_the_rhino_id, only_standalone_components_show_without_qgis])
