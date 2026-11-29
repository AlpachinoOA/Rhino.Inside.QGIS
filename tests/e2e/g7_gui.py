"""Gap closing (M7): live speed with 10,000 objects, Save As, crash marker, auto-save,
direction per layer and drift.

Run through spikes/m1_run_cycles.py with suite g7 and a NEW profile folder.
"""
import os

exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())

POINTS, LINES = "QGIS::rhino_points", "QGIS::rhino_lines"
OBJECTS, BULK = 10000, 2000
timings = report["timings"] = {}
steps_taken = []  # duration of every live step: the interfaces do not respond during one


def profile_step():
    """With RQ_PROFILE set, writes what one live step spends its time on."""
    import cProfile
    import io as text_io
    import pstats

    set_text(one(name="o5000"), a="profiled")
    profile = cProfile.Profile()
    control().live._changed_at = 0
    profile.runcall(control().live.tick)
    out = text_io.StringIO()
    stats = pstats.Stats(profile, stream=out)
    stats.strip_dirs().sort_stats("tottime").print_stats(14)
    stats.sort_stats("cumulative").print_stats(28)
    with open(os.path.join(REPO, "spikes", "profile.txt"), "w", encoding="utf-8") as handle:
        handle.write(out.getvalue())


def watch_live():
    engine = control().live
    original = engine._sync

    def timed():
        began = time.perf_counter()
        original()
        steps_taken.append(time.perf_counter() - began)

    engine._sync = timed


def until(condition, seconds=120, note=""):
    began = time.perf_counter()
    while not condition():
        expect(time.perf_counter() - began < seconds, f"timed out: {note}")
        wait(0.05)
    return time.perf_counter() - began


def go_live(direction="both"):
    watch_live()
    expect(control().set_live(True, direction), str(control().state.issues[-2:]))
    wait(0.5)
    until(lambda: control().live.idle, note="first live comparison")


def value(name, field):
    return feature_by("name", name)[1][field]


def qgis_value(table, fid, field):
    return layer(table).getFeature(fid)[field]


def ten_thousand_objects():
    import Rhino
    import Rhino.Geometry as rg

    new_link("speed", rhino_layers=("point", "line"))
    index = rhino_layer(POINTS)
    for number in range(OBJECTS):
        attributes = Rhino.DocObjects.ObjectAttributes()
        attributes.LayerIndex = index
        for key, text in (("name", f"o{number}"), ("a", "1"), ("b", "2"), ("c", "3"), ("d", "4")):
            attributes.SetUserString(key, text)
        doc().Objects.AddPoint(rg.Point3d(number % 100, number // 100, 0), attributes)
    transfer("pull", True)
    began = time.perf_counter()
    commit_all()
    timings["save after the first pull"] = round(time.perf_counter() - began, 2)
    ctx["fid"] = feature_by("name", "o5000")[1].id()


def one_edit_with_ten_thousand_objects():
    go_live()
    if os.environ.get("RQ_PROFILE"):
        profile_step()
        wait(1.0)
    results = {}
    for round_number in range(3):
        steps_taken.clear()
        set_text(one(name="o5000"), a=f"rhino {round_number}")
        seen = until(lambda: qgis_value("rhino_points", ctx["fid"], "a") == f"rhino {round_number}",
                     note="Rhino edit in QGIS")
        results.setdefault("Rhino edit visible in QGIS", []).append(round(seen, 2))
        results.setdefault("longest freeze for it", []).append(round(max(steps_taken), 2))
    layer("rhino_points").commitChanges()
    ctx["fid"] = feature_by("name", "o5000")[1].id()
    wait(1.0)
    until(lambda: control().live.idle)
    for round_number in range(3):
        steps_taken.clear()
        item = layer("rhino_points")
        item.startEditing()
        item.changeAttributeValue(ctx["fid"], item.fields().indexOf("b"), f"qgis {round_number}")
        target = one(name="o5000")
        seen = until(lambda: one(name="o5000").Attributes.GetUserString("b") == f"qgis {round_number}",
                     note="QGIS edit in Rhino")
        results.setdefault("QGIS edit visible in Rhino", []).append(round(seen, 2))
        results.setdefault("longest freeze for that", []).append(round(max(steps_taken), 2))
    timings["one edit"] = results
    commit_all()
    return results


def a_large_live_batch_is_split():
    wait(1.0)
    until(lambda: control().live.idle)
    steps_taken.clear()
    targets = [o for o in objects() if int(o.Attributes.GetUserString("name")[1:]) < BULK]
    began = time.perf_counter()
    for obj in targets:
        attributes = obj.Attributes.Duplicate()
        attributes.SetUserString("c", "bulk")
        doc().Objects.ModifyAttributes(obj, attributes, True)
    timings["bulk edit in Rhino itself"] = round(time.perf_counter() - began, 2)
    wait(0.5)
    total = until(lambda: control().live.idle and control().live.remaining == 0, 400, "bulk")
    found = sum(1 for _, f in features("rhino_points") if f["c"] == "bulk")
    expect(found == BULK, f"{found} of {BULK} arrived")
    result = {"objects": BULK, "steps": len(steps_taken), "longest freeze": round(max(steps_taken), 2),
              "total": round(total, 1)}
    timings["bulk live"] = result
    expect(len(steps_taken) >= BULK // 400, str(result))
    control().set_live(False)
    commit_all()
    settled("after bulk")
    return result


def saved_state_matches_memory():
    from rhino_inside_qgis.core import linkstore

    stored = linkstore.load(ctx["path"])[2]
    memory = link().state.baselines
    expect(set(stored.baselines) == set(memory), f"{len(stored.baselines)} stored, {len(memory)} in memory")
    wrong = [u for u in memory if stored.baselines[u] != memory[u]]
    expect(not wrong, f"{len(wrong)} baselines differ")
    # a deletion must leave the file too
    doc().Objects.Delete(one(name="o9999"), True)
    transfer("pull", True)
    commit_all()
    expect(len(linkstore.load(ctx["path"])[2].baselines) == len(memory) == OBJECTS - 1)
    control().close_link()
    expect(control().open_link(ctx["path"]), str(control().state.issues[-3:]))
    settled("reopened")


def a_crashed_session_is_noticed():
    codes = [i.code for i in control().state.issues]
    expect("W_UNCLEAN" not in codes, "a closed link must not warn")
    new_link("crash", rhino_layers=("point", "line"))
    from rhino_inside_qgis.core import linkstore

    path = ctx["path"]
    control().close_link()
    linkstore.mark_open(path)  # as left behind by a session that never closed
    expect(control().open_link(path))
    expect("W_UNCLEAN" in [i.code for i in control().state.issues], str(control().state.issues))
    control().close_link()
    control().clear_issues()
    expect(control().open_link(path))
    expect("W_UNCLEAN" not in [i.code for i in control().state.issues])


def saving_the_rhino_file_as_another_name_pauses():
    import Rhino
    import Rhino.Geometry as rg

    def save_as(name):
        path = os.path.join(WORK, f"{name}-{time.time_ns()}.3dm")
        Rhino.RhinoApp.RunScript(doc().RuntimeSerialNumber, f'_-SaveAs "{path}" _Enter', False)
        wait(1.0)
        expect(str(doc().Path or "").lower() == path.lower(), f"Rhino path is {doc().Path}")
        return path

    new_link("save-as", rhino_layers=("point",))
    first = save_as("first")
    doc().Objects.Add(rg.Point(rg.Point3d(1, 1, 0)), attributes_on(POINTS, name="s"))
    transfer("pull", True)
    commit_all()
    expect(link().settings.rhino_file.lower() == first.lower(), link().settings.rhino_file)
    go_live()
    second = save_as("second")
    wait(2.0)
    expect(not control().live.running, "the live link kept running")
    expect("W_SAVED_AS" in [i.code for i in control().state.issues], str(control().state.issues))
    from qgis.PyQt.QtWidgets import QPushButton

    button = iface.mainWindow().findChild(QPushButton, "useRhinoFile")
    expect(button is not None and button.isVisibleTo(button.parentWidget()), "no button offered")
    button.click()
    wait(0.5)
    expect(link().settings.rhino_file.lower() == second.lower(), link().settings.rhino_file)
    wait(1.5)
    expect("W_SAVED_AS" not in [i.code for i in control().state.issues])
    settled("saved as")


def auto_save_never_saves_the_users_own_edits():
    import Rhino.Geometry as rg

    expect(control().set_auto_commit(True))
    doc().Objects.Add(rg.Point(rg.Point3d(2, 2, 0)), attributes_on(POINTS, name="t"))
    transfer("pull", True)
    expect(not layer("rhino_points").isModified(), "auto-save did not save")
    item = layer("rhino_points")
    item.startEditing()
    item.changeAttributeValue(feature_by("name", "s")[1].id(), item.fields().indexOf("name"), "mine, unsaved")
    doc().Objects.Add(rg.Point(rg.Point3d(3, 3, 0)), attributes_on(POINTS, name="u"))
    transfer("pull", True)
    expect(item.isModified(), "the user's unsaved edit was saved for them")
    item.rollBack()
    expect(control().set_auto_commit(False))
    transfer("pull", True)
    commit_all()


def each_layer_can_have_a_direction():
    import Rhino.Geometry as rg

    new_link("directions", rhino_layers=("point", "line"))
    doc().Objects.Add(rg.Point(rg.Point3d(1, 1, 0)), attributes_on(POINTS, name="p", note="x"))
    doc().Objects.Add(rg.LineCurve(rg.Point3d(0, 0, 0), rg.Point3d(5, 0, 0)),
                      attributes_on(LINES, name="l", note="x"))
    transfer("pull", True)
    commit_all()
    expect(control().set_layer_direction("rhino_lines", "to_rhino"), str(control().state.issues[-2:]))
    set_text(one(name="p"), note="point changed")
    set_text(one(name="l"), note="line changed")
    go_live()
    wait(1.0)
    until(lambda: control().live.idle)
    expect(value("p", "note") == "point changed" and value("l", "note") == "x",
           f"{value('p', 'note')} {value('l', 'note')}")
    drift = [i for i in control().state.issues if i.code == "I_DRIFT"]
    expect(drift and "rhino_lines" in drift[0].message and drift[0].uuid, str(control().state.issues))
    control().set_live(False)
    commit_all()
    control().close_link()
    expect(control().open_link(ctx["path"]))
    expect(link().settings.layer_directions == {"rhino_lines": "to_rhino"}, str(link().settings.layer_directions))
    result = transfer("pull", True)
    expect(value("l", "note") == "x" and len(result.held) == 1, str(result.held))
    expect(control().set_layer_direction("rhino_lines", "both"))
    transfer("pull", True)
    commit_all()
    expect(value("l", "note") == "line changed")
    settled("directions")
    from qgis.PyQt.QtWidgets import QCheckBox, QComboBox

    plugin().dock.layers_tab.refresh()
    expect(iface.mainWindow().findChild(QComboBox, "direction_rhino_lines") is not None)
    expect(iface.mainWindow().findChild(QCheckBox, "autoSave") is not None)


def install():
    install_and_start()


run([install, ten_thousand_objects, one_edit_with_ten_thousand_objects, a_large_live_batch_is_split,
     saved_state_matches_memory, a_crashed_session_is_noticed, saving_the_rhino_file_as_another_name_pauses,
     auto_save_never_saves_the_users_own_edits, each_layer_can_have_a_direction])
