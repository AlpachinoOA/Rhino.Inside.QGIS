"""Dense attribute lists between QGIS, Grasshopper and Rhino, with timings.

10,000 objects with 50 keys each. QGIS, Rhino and Grasshopper share one interface
thread, so every measured call is time during which the interface does not respond.

Run through spikes/m1_run_cycles.py with suite g6 and a NEW profile folder.
"""
import json
import os

exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())

from qgis.core import QgsExpression, QgsExpressionContext, QgsExpressionContextUtils  # noqa: E402
import cProfile  # noqa: E402
import faulthandler  # noqa: E402
import io  # noqa: E402
import pstats  # noqa: E402

ctx["fault"] = open(os.path.join(os.path.dirname(WORK), "fault.txt"), "w")
faulthandler.enable(file=ctx["fault"], all_threads=False)


def profiled(label, work):
    if not os.environ.get("RQ_PROFILE"):
        return timed(label, work)
    profile = cProfile.Profile()
    result = timed(label, lambda: profile.runcall(work))
    text = io.StringIO()
    stats = pstats.Stats(profile, stream=text)
    stats.sort_stats("tottime").print_stats(18)
    stats.sort_stats("cumulative").print_stats(30)
    with open(os.path.join(os.path.dirname(WORK), "profile.txt"), "a", encoding="utf-8") as handle:
        handle.write("=== " + label + chr(10) + text.getvalue())
    return result

POINTS = "QGIS::rhino_points"
TABLE = "rhino_points"
OBJECTS, KEYS = int(os.environ.get("RQ_DENSE_OBJECTS", "10000")), 50
NAMES = [f"k{i:02d}" for i in range(KEYS)]
timings = report["timings"] = {"objects": OBJECTS, "keys": KEYS}


def timed(label, work):
    began = time.perf_counter()
    result = work()
    timings[label] = round(time.perf_counter() - began, 3)
    print(f"[time] {label}: {timings[label]}s", flush=True)
    save()
    return result


def call(name, **args):
    """The way a Grasshopper component calls: through the JSON bridge."""
    from rhino_inside_qgis.app.bridge import Bridge

    reply = json.loads(Bridge(control(), None).handle("gh", json.dumps({"call": name, "args": args})))
    expect(reply["ok"], f"{name}: {reply.get('error')}")
    return reply["result"]


def value_in_rhino(name, key):
    return one(name=name).Attributes.GetUserString(key)


def column(table, key):
    return table["columns"][table["keys"].index(key)]


def a_dense_model_is_linked():
    import Rhino
    import Rhino.Geometry as rg

    new_link("dense", rhino_layers=("point",))
    index = rhino_layer(POINTS)

    def draw():
        for number in range(OBJECTS):
            attributes = Rhino.DocObjects.ObjectAttributes()
            attributes.LayerIndex = index
            attributes.SetUserString("name", f"o{number}")
            for key in NAMES:
                attributes.SetUserString(key, f"{key}-{number}")
            doc().Objects.AddPoint(rg.Point3d(number % 100, number // 100, 0), attributes)

    timed("draw in Rhino", draw)
    timed("first pull into QGIS", lambda: transfer("pull", True))
    timed("save the QGIS layer", commit_all)
    expect(layer(TABLE).featureCount() == OBJECTS)


def reading_is_fast_and_then_only_changes():
    old = timed("old: Query Features, all keys", lambda: call("features", table=TABLE, limit=OBJECTS))
    expect(len(old["features"]) == OBJECTS)
    full = timed("table: first read, all keys", lambda: call("table_read", table=TABLE))
    expect(len(full["ids"]) == OBJECTS and len(full["keys"]) == KEYS + 1, str(full["keys"]))
    expect(column(full, "k07")[:2] == ["k07-0", "k07-1"] or column(full, "k07")[0].startswith("k07-"))
    some = timed("table: first read, 3 keys", lambda: call("table_read", table=TABLE, keys=["name", "k00", "k01"]))
    again = timed("table: nothing changed", lambda: call("table_read", table=TABLE,
                                                         keys=["name", "k00", "k01"], token=some["token"]))
    expect(again.get("unchanged"), str(again)[:200])
    item = layer(TABLE)
    item.startEditing()
    ids = sorted(f.id() for f in item.getFeatures())[:10]
    for fid in ids:
        item.changeAttributeValue(fid, item.fields().indexOf("k00"), "edited in QGIS")
    delta = timed("table: 10 cells changed", lambda: call("table_read", table=TABLE,
                                                          keys=["name", "k00", "k01"], token=some["token"]))
    expect(delta.get("delta") and len(delta["ids"]) == 10 and set(column(delta, "k00")) == {"edited in QGIS"},
           str(delta)[:300])
    # adding a feature cannot be described row by row: everything is read again
    new = QgsFeature(item.fields())
    new.setGeometry(next(item.getFeatures()).geometry())
    new["fid"] = NULL
    item.addFeature(new)
    after = call("table_read", table=TABLE, keys=["name", "k00", "k01"], token=delta["token"])
    expect(not after.get("delta") and len(after["ids"]) == OBJECTS + 1, str(after)[:200])
    item.rollBack()
    filtered = timed("table: filtered read", lambda: call("table_read", table=TABLE, keys=["name"],
                                                          expression="\"k00\" LIKE '%-7'"))
    expect(column(filtered, "name") == ["o7"], str(filtered)[:200])
    ctx["rows"] = full


def writing_columns_changes_only_differences():
    table = call("table_read", table=TABLE, keys=["name", "k01"])
    wanted = [v + "/gh" for v in column(table, "k01")]
    preview = timed("write: preview 1 column", lambda: call(
        "table_write", table=TABLE, uuids=table["ids"], keys=["k01"], columns=[wanted]))
    expect(preview["changes"] == OBJECTS and not preview["applied"], str(preview))
    done = timed("write: apply 1 column", lambda: call(
        "table_write", table=TABLE, uuids=table["ids"], keys=["k01"], columns=[wanted], apply=True))
    expect(done["applied"] and not done["problems"], str(done))
    expect(layer(TABLE).isModified(), "the edit buffer holds the change")
    same = timed("write: unchanged input", lambda: call(
        "table_write", table=TABLE, uuids=table["ids"], keys=["k01"], columns=[wanted], apply=True))
    expect(same["changes"] == 0, str(same))
    sample = feature_by("name", "o5")[1]["k01"]
    expect(sample == "k01-5/gh", sample)
    layer(TABLE).undoStack().undo()
    expect(feature_by("name", "o5")[1]["k01"] == "k01-5", "one undo step takes the whole write back")
    layer(TABLE).undoStack().redo()
    timed("write: save", commit_all)
    result = profiled("push 1 changed key on every object to Rhino", lambda: transfer("push", True))
    expect(not problems(result), str(problems(result)[:3]))
    commit_all()
    expect(value_in_rhino("o5", "k01") == "k01-5/gh")


def field_calculator(item, field, expression):
    """What QGIS's field calculator does: evaluate per feature inside one edit command."""
    parsed = QgsExpression(expression)
    context = QgsExpressionContext(QgsExpressionContextUtils.globalProjectLayerScopes(item))
    expect(item.isEditable() or item.startEditing())
    item.beginEditCommand("Field calculator")
    index = item.fields().indexOf(field)
    for feature in item.getFeatures():
        context.setFeature(feature)
        item.changeAttributeValue(feature.id(), index, parsed.evaluate(context))
    item.endEditCommand()


def field_calculator_updates_reach_rhino_with_the_live_link():
    small = [f"o{i}" for i in range(20)]
    expect(control().set_live(True, "both"), str(control().state.issues[-2:]))
    wait(2.0)
    item = layer(TABLE)
    expression = "if(\"name\" IN (%s), \"k02\" || ' calc', \"k02\")" % ",".join(f"'{n}'" for n in small)
    engine, steps = control().live, []
    original = engine._sync

    def measured():
        started = time.perf_counter()
        original()
        steps.append(time.perf_counter() - started)

    engine._sync = measured
    field_calculator(item, "k02", expression)  # writes every row, as the real calculator does
    began = time.perf_counter()
    wait(0.6)
    # one object's arrival depends on which step it falls in: time the whole batch
    while not (engine.idle and engine.remaining == 0) and time.perf_counter() - began < 180:
        wait(0.1)
    timings["live field calculator over every row: total"] = round(time.perf_counter() - began, 2)
    timings["live field calculator: steps"] = len(steps)
    timings["live field calculator: longest freeze"] = round(max(steps), 2)
    expect(value_in_rhino("o3", "k02") == "k02-3 calc", value_in_rhino("o3", "k02"))
    control().set_live(False)
    commit_all()


def a_new_calculated_field_is_offered_and_sent():
    from qgis.core import QgsField
    from qgis.PyQt.QtCore import QVariant
    from qgis.PyQt.QtWidgets import QPushButton

    control().set_new_key_policy("ask")
    item = layer(TABLE)
    item.startEditing()
    expect(item.addAttribute(QgsField("area_class", QVariant.String)))
    item.updateFields()
    field_calculator(item, "area_class", "'class ' || \"name\"")
    expect(control().waiting_fields() == [(TABLE, "area_class")], str(control().waiting_fields()))
    result = transfer("push", True)
    expect(value_in_rhino("o3", "area_class") is None, "sent without approval")
    expect("I_NEW_FIELDS" in [i.code for i in control().state.issues], str([i.code for i in control().state.issues]))
    wait(0.5)
    button = iface.messageBar().findChild(QPushButton, "sendNewFields")
    expect(button is not None, "no one-click prompt")
    button.click()  # works with the calculator's edits still unsaved
    wait(1.0)
    expect(control().waiting_fields() == [], str(control().waiting_fields()))
    timed("push a new field on every object", lambda: transfer("push", True))
    expect(value_in_rhino("o3", "area_class") == "class o3", str(value_in_rhino("o3", "area_class")))
    commit_all()
    result = transfer("pull", True)
    commit_all()
    settled("after new field")


def the_grasshopper_components_work():
    import clr

    clr.AddReference("Grasshopper")
    import Grasshopper
    from System import Guid
    from System.Drawing import PointF

    expect(control().open_grasshopper(), str(control().state.issues[-2:]))
    wait(3.0)
    document = Grasshopper.Kernel.GH_Document()
    Grasshopper.Instances.DocumentServer.AddDocument(document)
    Grasshopper.Instances.ActiveCanvas.Document = document
    document.Enabled = True

    def concrete(value):
        return getattr(value, "__implementation__", value)

    def place(number):
        made = concrete(Grasshopper.Instances.ComponentServer.EmitObject(
            Guid(f"5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b{number}")))
        made.CreateAttributes()
        made.Attributes.Pivot = PointF(0.0, 0.0)
        document.AddObject(made, False)
        return made

    def give(component, index, *values):
        parameter = concrete(component.Params.Input[index])
        parameter.PersistentData.Clear()
        for value in values:
            kind = (Grasshopper.Kernel.Types.GH_Boolean if isinstance(value, bool)
                    else Grasshopper.Kernel.Types.GH_String)
            parameter.AddPersistentData(kind(value))

    def read(component, index):
        return [str(v) for v in concrete(component.Params.Output[index]).VolatileData.AllData(True)]

    def messages(component):
        level = Grasshopper.Kernel.GH_RuntimeMessageLevel
        return [str(m) for m in component.RuntimeMessages(level.Error)]

    def solve(*components):
        for component in components:
            component.ExpireSolution(False)
        document.NewSolution(False)

    table = place("0f")
    give(table, 0, TABLE)
    give(table, 1, "name", "k03")
    timed("component: Attribute Table first solution", lambda: solve(table))
    expect(not messages(table), str(messages(table)))
    ids, values = read(table, 0), read(table, 2)
    expect(len(ids) == OBJECTS and len(values) == 2 * OBJECTS and values[OBJECTS].startswith("k03-"),
           f"{len(ids)} {len(values)} {values[:2]}")
    timed("component: Attribute Table unchanged", lambda: solve(table))
    expect(len(read(table, 3)) == 0, "nothing changed")
    item = layer(TABLE)
    item.startEditing()
    first = feature_by("name", "o3")[1].id()
    item.changeAttributeValue(first, item.fields().indexOf("k03"), "from QGIS")
    timed("component: Attribute Table after 1 edit", lambda: solve(table))
    expect(len(read(table, 3)) == 1 and "from QGIS" in read(table, 2), str(read(table, 3)))
    commit_all()

    writer = place("10")
    give(writer, 0, TABLE)
    row = feature_by("name", "o3")[1]["rq_uuid"]
    give(writer, 1, str(row))
    give(writer, 2, "k04")
    give(writer, 3, "written by Grasshopper")
    give(writer, 4, True)

    def write():
        solve(writer)
        wait(2.0)

    write()
    expect(not messages(writer), str(messages(writer)))
    expect(feature_by("name", "o3")[1]["k04"] == "written by Grasshopper", str(feature_by("name", "o3")[1]["k04"]))
    transfer("push", True)
    commit_all()
    expect(value_in_rhino("o3", "k04") == "written by Grasshopper")
    document.IsModified = False


def install():
    install_and_start()


run([install, a_dense_model_is_linked, reading_is_fast_and_then_only_changes,
     writing_columns_changes_only_differences, field_calculator_updates_reach_rhino_with_the_live_link,
     a_new_calculated_field_is_offered_and_sent, the_grasshopper_components_work])
