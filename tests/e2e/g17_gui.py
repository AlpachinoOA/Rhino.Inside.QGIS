"""Reading only what changed must give exactly what reading everything gives.

After each kind of edit, in Rhino and in QGIS, the incremental state of both sides is
compared with a whole read. Run through spikes/m1_run_cycles.py with suite g17 and a
NEW profile folder.
"""
import os

exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())


def described(records):
    return {r.uuid: (r.geom_kind, r.geom_hash, r.layer_path, sorted(r.attributes.items())) for r in records}


def both_reads(label):
    """The incremental read first, then a whole one: they must agree."""
    found = {}
    for name in ("rhino", "qgis"):
        side = getattr(link(), name)
        side.trust_events(True)
        quick = described(side.snapshot())
        quick_ids = {u: sorted(map(str, ids if isinstance(ids, list) else [ids]))
                     for u, ids in (side.object_ids() if name == "rhino" else side.feature_ids()).items()}
        side.trust_events(False)
        whole = described(side.snapshot())
        whole_ids = {u: sorted(map(str, ids if isinstance(ids, list) else [ids]))
                     for u, ids in (side.object_ids() if name == "rhino" else side.feature_ids()).items()}
        side.take_issues()
        differ = sorted(u for u in set(quick) | set(whole) if quick.get(u) != whole.get(u))
        expect(not differ, f"{label}, {name} records: {[(quick.get(u), whole.get(u)) for u in differ[:2]]}")
        differ = sorted(u for u in set(quick_ids) | set(whole_ids) if quick_ids.get(u) != whole_ids.get(u))
        if name == "qgis":  # a read keeps ids of features it can no longer see only until the next whole read
            differ = [u for u in differ if u in whole]
        expect(not differ, f"{label}, {name} ids: {[(quick_ids.get(u), whole_ids.get(u)) for u in differ[:2]]}")
        found[name] = len(whole)
    return found


def settle(label):
    waited = time.perf_counter()
    wait(0.8)
    while not (control().live.idle and control().live.remaining == 0):
        expect(time.perf_counter() - waited < 60, f"{label}: the live link did not finish")
        wait(0.1)
    expect(control().live.running, f"{label}: the live link stopped: {control().state.link_summary}")
    counts = both_reads(label)
    plan = control().preview()
    expect(plan.is_empty, f"{label}: left to do {plan.counts()}")
    return counts


def start():
    import Rhino.Geometry as rg

    from rhino_inside_qgis.app.bridge import Bridge  # noqa: F401

    doc().Layers.SetCurrentLayerIndex(rhino_layer("Work"), True)
    for number in range(30):
        doc().Objects.AddPoint(rg.Point3d(number, 0, 0))
        doc().Objects.AddLine(rg.Point3d(number, 5, 0), rg.Point3d(number, 15, 2))
    doc().Objects.AddBrep(rg.Box(rg.BoundingBox(rg.Point3d(0, 30, 0), rg.Point3d(10, 40, 5))).ToBrep())
    options = control().quick_link_options()
    expect(control().quick_link(os.path.join(WORK, f"inc-{time.time_ns()}.gpkg"), "EPSG:32635",
                                [500000, 4500000, 0], [l["path"] for l in options["layers"]], go_live=True),
           str(control().state.issues[-3:]))
    return settle("start")


def edits_in_rhino():
    import Rhino.Geometry as rg

    results = {}
    made = doc().Objects.AddPoint(rg.Point3d(100, 100, 0))
    results["add"] = settle("add")
    doc().Objects.Transform(made, rg.Transform.Translation(0, 1, 0), True)
    results["move"] = settle("move")
    obj = doc().Objects.FindId(made)
    attributes = obj.Attributes.Duplicate()
    attributes.SetUserString("use", "office")
    doc().Objects.ModifyAttributes(obj, attributes, True)
    results["attribute"] = settle("attribute")
    obj = doc().Objects.FindId(made)
    attributes = obj.Attributes.Duplicate()
    attributes.LayerIndex = rhino_layer("Elsewhere")
    doc().Objects.ModifyAttributes(obj, attributes, True)
    results["another layer"] = settle("another layer")
    obj = next(o for o in objects() if o.Geometry.GetType().Name == "LineCurve")
    copy = doc().Objects.Transform(obj.Id, rg.Transform.Translation(0, 0, 7), False)
    expect(doc().Objects.FindId(copy).Attributes.GetUserString("rq_uuid"), "the copy carries no tag")
    results["copy of a linked object"] = settle("copy")
    doc().Objects.Delete(obj.Id, True)
    results["delete the original"] = settle("delete original")
    command("_SelNone")
    target = doc().Objects.FindId(copy)
    target.Select(True)
    command("_Delete")
    results["delete command"] = settle("delete command")
    command("_Undo")
    results["undo"] = settle("undo")
    command("_Redo")
    results["redo"] = settle("redo")
    parent = doc().Layers.FindByFullPath("Elsewhere", -1)
    doc().Layers[parent].SetUserString("zone", "north")
    results["layer text"] = settle("layer text")
    return results


def command(text):
    import Rhino

    expect(Rhino.RhinoApp.RunScript(doc().RuntimeSerialNumber, text, False), f"Rhino refused {text}")


def edits_in_qgis():
    from qgis.core import QgsGeometry

    table = next(t for t in link().qgis.layers if "line" in str(layer(t).wkbType()).lower()
                 or layer(t).geometryType() == 1)
    item, results = layer(table), {}
    first = next(item.getFeatures())
    item.startEditing()
    moved = QgsGeometry(first.geometry())
    moved.translate(0, 3)
    item.changeGeometry(first.id(), moved)
    results["move"] = settle("qgis move")
    new = type(first)(item.fields())
    new.setGeometry(QgsGeometry.fromWkt("MultiLineString Z ((500200 4500200 0, 500210 4500200 1))"))
    item.addFeature(new)
    results["add"] = settle("qgis add")
    item.deleteFeature(next(item.getFeatures()).id())
    results["delete"] = settle("qgis delete")
    expect(item.commitChanges(), str(item.commitErrors()))
    results["commit"] = settle("qgis commit")
    return results


def install():
    install_and_start()


run([install, start, edits_in_rhino, edits_in_qgis])
