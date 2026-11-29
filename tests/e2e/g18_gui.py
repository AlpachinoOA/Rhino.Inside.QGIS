"""Bug hunt: awkward things a person does while the link is live, then a long random
mix of edits on both sides. After every action the link must still run, have nothing
left to do, report no errors, and its incremental reads must match whole reads.

Run through spikes/m1_run_cycles.py with suite g18 and a NEW profile folder.
"""
import os
import random

_g17 = open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "g17_gui.py"), encoding="utf-8").read()
exec(_g17[:_g17.index("def install():")])

problems = report["problems"] = []


def check(label):
    """Records what is wrong instead of stopping, so that one run shows every fault."""
    try:
        counts = settle(label)
        errors = sorted({f"{i.code}: {i.message}" for i in control().state.issues if i.severity.value == "error"})
        expect(not errors, f"{label}: {errors[:3]}")
        control().clear_issues()
        return counts
    except Exception as error:
        problems.append(str(error)[:700])
        print(f"[problem] {str(error)[:700]}", flush=True)
        control().clear_issues()
        if not control().live.running:
            try:
                control().set_live(True, "both")
            except Exception:
                pass
        save()
        return None


def block_of(name, shapes):
    import Rhino
    import Rhino.Geometry as rg
    from System.Collections.Generic import List

    geometry, attributes = List[rg.GeometryBase](), List[Rhino.DocObjects.ObjectAttributes]()
    for shape in shapes:
        geometry.Add(shape)
        attributes.Add(Rhino.DocObjects.ObjectAttributes())
    return doc().InstanceDefinitions.Add(name, "", rg.Point3d.Origin, geometry, attributes)


def blocks_while_live():
    import Rhino.Geometry as rg

    index = block_of("tree", [rg.Point(rg.Point3d(0, 0, 0)), rg.Point(rg.Point3d(0, 0, 3)),
                              rg.Box(rg.BoundingBox(rg.Point3d(-1, -1, 0), rg.Point3d(1, 1, 2))).ToBrep()])
    made = doc().Objects.AddInstanceObject(index, rg.Transform.Translation(50, 50, 0))
    check("insert a block")
    shown = [f for t in link().qgis.layers if layer(t).geometryType() == 2 for f in layer(t).getFeatures()]
    expect(shown, "the block shows no surfaces in QGIS")
    doc().Objects.Transform(made, rg.Transform.Translation(5, 0, 0), True)
    check("move a block")
    from System.Collections.Generic import List
    import Rhino

    shapes, attributes = List[rg.GeometryBase](), List[Rhino.DocObjects.ObjectAttributes]()
    shapes.Add(rg.Box(rg.BoundingBox(rg.Point3d(-2, -2, 0), rg.Point3d(2, 2, 9))).ToBrep())
    attributes.Add(Rhino.DocObjects.ObjectAttributes())
    expect(doc().InstanceDefinitions.ModifyGeometry(index, shapes, attributes), "definition edit refused")
    check("edit the block definition")
    tall = max(v.z() for t in link().qgis.layers if layer(t).geometryType() == 2
               for f in layer(t).getFeatures() for v in f.geometry().vertices())
    expect(tall > 8, f"the edited definition did not reach QGIS: highest point {tall}")
    copy = doc().Objects.Transform(made, rg.Transform.Translation(20, 0, 0), False)
    check("copy a block")
    doc().Objects.Delete(copy, True)
    check("delete a block")


def layers_while_live():
    import Rhino
    import Rhino.Geometry as rg

    current = doc().Layers.FindByFullPath("Work", -1)
    doc().Layers[current].IsVisible = True
    child = Rhino.DocObjects.Layer()
    child.Name = "Sub"
    child.ParentLayerId = doc().Layers[current].Id
    sub = doc().Layers.Add(child)
    doc().Layers.SetCurrentLayerIndex(sub, True)
    doc().Objects.AddPoint(rg.Point3d(1, 60, 0))
    check("draw on a new sublayer")
    doc().Layers[sub].Name = "Renamed sublayer"
    check("rename a layer with objects")
    doc().Layers[current].Name = "Work renamed"
    check("rename a parent layer")
    command("_SelNone")


def bulk_while_live():
    import Rhino.Geometry as rg

    made = [doc().Objects.AddPoint(rg.Point3d(i * 0.5, 80, 0)) for i in range(900)]
    check("900 new points at once (more than one batch)")
    for identity in made[:450]:
        doc().Objects.Transform(identity, rg.Transform.Translation(0, 1, 0), True)
    check("move 450 points")
    command("_SelNone")


def keys_while_live():
    obj = objects()[0]
    attributes = obj.Attributes.Duplicate()
    for key, value in (("Name With Spaces", "a"), ("ölçü ünitesi", "değer"), ("quote'\"key", "x;y|z"),
                       ("long", "v" * 4000), ("fid", "reserved-name"), ("empty", "")):
        attributes.SetUserString(key, value)
    doc().Objects.ModifyAttributes(obj, attributes, True)
    check("awkward key names and values")
    attributes = doc().Objects.FindId(obj.Id).Attributes.Duplicate()
    attributes.DeleteUserString("long")
    doc().Objects.ModifyAttributes(doc().Objects.FindId(obj.Id), attributes, True)
    check("delete a key")


def attribute_list_while_live():
    import Rhino.Geometry as rg

    def row(key):
        return next((r for r in control().attribute_rows() if r.key == key), None)

    def apply(action, **args):
        for table in link().qgis.layers:
            if layer(table).isEditable():
                expect(layer(table).commitChanges(), str(layer(table).commitErrors()))
        settle(f"before {action}")
        expect(control().attribute_apply(action, **args), f"{action}: {[i.message for i in control().state.issues[-3:]]}")
        control().live.request_rescan()
        return check(f"attribute list: {action}")

    table = next(t for t in link().qgis.layers if layer(t).featureCount() > 400)
    apply("add", table=table, key="status", type="text")
    obj = next(o for o in objects() if o.Geometry.GetType().Name == "Point"
               and str(doc().Layers[o.Attributes.LayerIndex].FullPath) == link().qgis.info[table].rhino_path)
    attributes = obj.Attributes.Duplicate()
    attributes.SetUserString("status", "12")
    doc().Objects.ModifyAttributes(obj, attributes, True)
    check("a value for the new key")
    apply("rename", attr_id=row("status").attr_id, new_key="phase")
    expect(doc().Objects.FindId(obj.Id).Attributes.GetUserString("phase") == "12", "rename did not reach Rhino")
    apply("retype", attr_id=row("phase").attr_id, type="integer")
    apply("ignore", attr_id=row("phase").attr_id)
    apply("delete", attr_id=row("phase").attr_id)


def moving_the_anchor():
    def first_point():
        table = next(t for t in link().qgis.layers if layer(t).geometryType() == 0 and layer(t).featureCount())
        feature = next(layer(table).getFeatures())
        return table, feature.id(), next(feature.geometry().vertices())

    for table in link().qgis.layers:
        if layer(table).isEditable():
            expect(layer(table).commitChanges(), str(layer(table).commitErrors()))
    settle("before the anchor")
    table, fid, before = first_point()
    control().set_live(False)
    expect(control().move_anchor(model_point=(0.0, 0.0, 0.0), map_point=(500100.0, 4500050.0, 3.0), keep="model"),
           str([i.message for i in control().state.issues[-3:]]))
    after = next(layer(table).getFeature(fid).geometry().vertices())
    moved = (after.x() - before.x(), after.y() - before.y(), after.z() - before.z())
    expect(max(abs(a - b) for a, b in zip(moved, (100, 50, 3))) < 1e-6, f"moved by {moved}")
    commit_all()
    plan = control().preview()
    expect(plan.is_empty, f"after the anchor: {plan.counts()}")
    expect(control().set_live(True, "both"))
    check("live after moving the anchor")
    import Rhino.Geometry as rg

    doc().Objects.AddPoint(rg.Point3d(7, 7, 0))
    check("draw after moving the anchor")


def random_mix():
    from qgis.core import QgsGeometry

    import Rhino.Geometry as rg

    rnd = random.Random(7)
    log = []
    for step in range(60):
        pool = [o for o in objects() if o.Geometry.GetType().Name in ("Point", "LineCurve", "InstanceReferenceGeometry")]
        action = rnd.choice(("add", "move", "copy", "delete", "key", "undo", "qgis move", "qgis key", "qgis delete",
                             "two at once"))
        try:
            if action == "add":
                p = rg.Point3d(rnd.uniform(0, 90), rnd.uniform(90, 120), rnd.uniform(0, 5))
                if rnd.random() < 0.5:
                    doc().Objects.AddPoint(p)
                else:
                    doc().Objects.AddLine(p, rg.Point3d(p.X + 3, p.Y + 1, p.Z))
            elif action in ("move", "copy"):
                doc().Objects.Transform(rnd.choice(pool).Id, rg.Transform.Translation(0.25, 0.5, 0), action == "move")
            elif action == "delete":
                doc().Objects.Delete(rnd.choice(pool).Id, True)
            elif action == "key":
                obj = rnd.choice(pool)
                attributes = obj.Attributes.Duplicate()
                attributes.SetUserString("use", f"v{rnd.randrange(5)}")
                doc().Objects.ModifyAttributes(obj, attributes, True)
            elif action == "undo":
                command("_Undo")
            elif action == "two at once":
                a, b = rnd.sample(pool, 2)
                copy = doc().Objects.Transform(a.Id, rg.Transform.Translation(0, 0, 1), False)
                doc().Objects.Delete(a.Id, True)
                doc().Objects.Transform(copy, rg.Transform.Translation(1, 0, 0), True)
            else:
                tables = [t for t in link().qgis.layers if layer(t).featureCount() and layer(t).geometryType() != 2]
                item = layer(rnd.choice(tables))
                feature = rnd.choice(list(item.getFeatures()))
                item.startEditing()
                if action == "qgis delete":
                    item.deleteFeature(feature.id())
                elif action == "qgis move":
                    shape = QgsGeometry(feature.geometry())
                    shape.translate(0.5, 0.25)
                    item.changeGeometry(feature.id(), shape)
                else:
                    index = item.fields().indexOf("use")
                    if index >= 0:
                        item.changeAttributeValue(feature.id(), index, f"q{step}")
                if rnd.random() < 0.4:
                    item.commitChanges()
        except StopIteration:
            pass
        log.append(action)
        before = len(problems)
        check(f"random step {step} ({action})")
        if len(problems) - before and len(problems) > 6:
            break
    return {"steps": len(log)}


def reopen_after_it_all():
    for table in link().qgis.layers:
        if layer(table).isEditable():
            expect(layer(table).commitChanges(), str(layer(table).commitErrors()))
    settle("before closing")
    path, before = link().path, {t: layer(t).featureCount() for t in link().qgis.layers}
    control().set_live(False)
    control().close_link()
    expect(control().open_link(path), str(control().state.issues[-3:]))
    after = {t: layer(t).featureCount() for t in link().qgis.layers}
    expect(after == before, f"{before} {after}")
    plan = control().preview()
    expect(plan.is_empty, f"after reopening: {plan.counts()}")


def no_problems():
    expect(not problems, f"{len(problems)} problem(s): " + " || ".join(problems[:5]))


def install():
    install_and_start()


run([install, start, blocks_while_live, layers_while_live, bulk_while_live, keys_while_live, attribute_list_while_live, moving_the_anchor, random_mix,
     reopen_after_it_all, no_problems])
