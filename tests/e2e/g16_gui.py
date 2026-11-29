"""Responsiveness on a real model. Every time is how long QGIS and Rhino do not respond.

RQ_MODEL names a .3dm that is COPIED into the run folder; the original is only read.
RQ_PROFILE=1 writes the heaviest functions of each action to spikes/profile.txt.

Run through spikes/m1_run_cycles.py with suite g16 and a NEW profile folder.
"""
import cProfile
from dataclasses import replace
import io
import os
import pstats
import shutil

exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())

timings = report["timings"] = {}
PROFILE = os.path.join(REPO, "spikes", "profile.txt")


def timed(label, work):
    profile = cProfile.Profile() if os.environ.get("RQ_PROFILE") else None
    began = time.perf_counter()
    result = profile.runcall(work) if profile else work()
    timings[label] = round(time.perf_counter() - began, 2)
    print(f"[time] {label}: {timings[label]}s", flush=True)
    if profile and timings[label] > 0.5:
        text = io.StringIO()
        stats = pstats.Stats(profile, stream=text)
        stats.strip_dirs().sort_stats("tottime").print_stats(12)
        stats.sort_stats("cumulative").print_stats(22)
        with open(PROFILE, "a", encoding="utf-8") as handle:
            handle.write("=== " + label + chr(10) + text.getvalue())
    save()
    return result


def watch_live():
    """Records how long each live tick keeps the interfaces busy."""
    steps, engine = [], control().live
    original = control().tick

    def measured():
        began = time.perf_counter()
        original()
        spent = time.perf_counter() - began
        if spent > 0.02:
            steps.append(spent)

    control().tick = measured
    ctx["steps"] = steps
    return engine


def after(label, work, done, seconds=240):
    """Does something in Rhino, then waits until the live link has finished with it."""
    steps = ctx["steps"]
    steps.clear()
    profile = cProfile.Profile() if os.environ.get("RQ_PROFILE") else None
    if profile:
        profile.enable()
    began = time.perf_counter()
    work()
    wait(0.8)
    while not (done() and control().live.idle and control().live.remaining == 0):
        expect(time.perf_counter() - began < seconds, f"{label}: never finished")
        wait(0.1)
    wait(0.3)
    if profile:
        profile.disable()
        if steps and max(steps) > 0.5:
            text = io.StringIO()
            stats = pstats.Stats(profile, stream=text)
            stats.strip_dirs().sort_stats("tottime").print_stats(12)
            stats.sort_stats("cumulative").print_stats(24)
            with open(PROFILE, "a", encoding="utf-8") as handle:
                handle.write("=== " + label + chr(10) + text.getvalue())
    timings[label] = {"total": round(time.perf_counter() - began - 0.3, 2),
                      "longest freeze": round(max(steps), 2) if steps else 0.0,
                      "busy": round(sum(steps), 2)}
    print(f"[time] {label}: {timings[label]}", flush=True)
    save()


def open_the_model():
    import Rhino

    source = os.environ["RQ_MODEL"]
    copy = os.path.join(WORK, f"model-{time.time_ns()}.3dm")
    shutil.copy2(source, copy)
    doc().Modified = False
    Rhino.RhinoApp.RunScript(doc().RuntimeSerialNumber, f'_-Open "{copy}" _Enter', False)
    wait(5.0)
    expect(os.path.normcase(str(doc().Path or "")) == os.path.normcase(copy), f"opened {doc().Path}")
    return {"objects": len(objects())}


def link_it():
    options = control().quick_link_options()
    seen = []
    original = control().progress

    def progress(done, total, *rest):
        seen.append((done, total) + rest)
        return original(done, total, *rest) if original else True

    progress.finish = getattr(original, "finish", None)
    labels = {}

    def step(label, done=0, total=0):
        labels[label] = labels.get(label, 0) + 1
        return original.step(label, done, total)

    progress.step = step
    control().progress = progress
    path = os.path.join(WORK, f"real-{time.time_ns()}.gpkg")
    timed("new link: whole", lambda: expect(
        control().quick_link(path, "EPSG:32635", [500000, 4500000, 0], [l["path"] for l in options["layers"]],
                             go_live=False, auto_save=True), str(control().state.issues[-4:])))
    control().progress = original
    counts = {t: layer(t).featureCount() for t in link().qgis.layers}
    codes = {}
    for issue in control().state.issues:
        codes.setdefault(issue.code, [0, issue.message])[0] += 1
    flat = [t for t in link().qgis.layers if layer(t).renderer3D() is None]
    expect(not flat, f"no 3D view on {flat}")
    shapes = {t: next(layer(t).getFeatures()).geometry().asWkt(0)[:40] for t in counts if "Block" in t}
    return {"steps": labels, "block shapes": shapes, "features": sum(counts.values()), "layers": counts, "issues": codes, "progress reports": len(seen),
            "last progress": seen[-4:]}


def block_results_match_the_full_computation():
    """The per-definition shortcut must give exactly what working out one copy gives."""
    from rhino_inside_qgis.core import payload
    from rhino_inside_qgis.rhino_adapter import blocks

    shortcut, seen = blocks.Definitions(), set()
    for obj in objects():
        geometry = obj.Geometry
        if geometry.GetType().Name != "InstanceReferenceGeometry" or len(seen) >= 6:
            continue
        seen.add(str(obj.Id))
        for _ in range(2):
            expect(shortcut.hash(doc(), geometry, 1e-6) == blocks.instance_hash(doc(), geometry, 1e-6), "hash")
            expect(payload.unpack(shortcut.serialize(doc(), geometry))
                   == blocks.pack_text(doc(), geometry), "stored form")
    return {"compared": len(seen)}


def second_sync_changes_nothing():
    plan = timed("preview with nothing to do", control().preview)
    expect(plan.is_empty, f"{plan.counts()} {[(c.kind, c.key) for c in plan.conflicts][:5]}")


def going_live():
    watch_live()
    timed("go live", lambda: expect(control().set_live(True, "both")))
    after("first live comparison", lambda: None, lambda: True)


def everyday_actions():
    import Rhino
    import Rhino.Geometry as rg

    total = lambda: sum(layer(t).featureCount() for t in link().qgis.layers)
    count = total()
    after("draw one line", lambda: doc().Objects.AddLine(rg.Point3d(1, 1, 0), rg.Point3d(30, 30, 0)),
          lambda: total() == count + 1)

    def switch_layer():
        index = doc().Layers.FindByFullPath("Context", -1)
        doc().Layers.SetCurrentLayerIndex(index, True)

    after("make another layer current", switch_layer, lambda: True)

    def new_layer():
        added = Rhino.DocObjects.Layer()
        added.Name = "My drawing layer"
        doc().Layers.SetCurrentLayerIndex(doc().Layers.Add(added), True)

    after("add a layer and draw on it", lambda: (new_layer(), doc().Objects.AddPoint(rg.Point3d(5, 5, 0))),
          lambda: total() == count + 2)
    target = next(o for o in objects() if o.Geometry.GetType().Name == "Extrusion")

    def click():
        doc().Objects.UnselectAll()
        target.Select(True)
        doc().Views.Redraw()

    after("click one object", click, lambda: True)
    timed("click: read keys for the Rhino panel", lambda: plugin().panel_host.selection())

    def select_many():
        points = [o for o in objects() if o.Geometry.GetType().Name == "Point"][:2000]
        for item in points:
            item.Select(True)

    after("select 2,000 points", select_many, lambda: True)
    doc().Objects.UnselectAll()
    wait(1.0)

    def one_key():
        obj = doc().Objects.FindId(target.Id)
        attributes = obj.Attributes.Duplicate()
        attributes.SetUserString("height_note", "12")
        doc().Objects.ModifyAttributes(obj, attributes, True)

    after("add a new key to one object", one_key,
          lambda: any(layer(t).fields().indexOf("height_note") >= 0 for t in link().qgis.layers))

    def many_keys():
        for obj in [o for o in objects() if o.Geometry.GetType().Name in ("Extrusion", "Brep")]:
            attributes = obj.Attributes.Duplicate()
            attributes.SetUserString("use", "office")
            doc().Objects.ModifyAttributes(obj, attributes, True)

    after("add a key to 550 solids", many_keys,
          lambda: sum(1 for t in link().qgis.layers if layer(t).fields().indexOf("use") >= 0) > 0)

    def move_one():
        doc().Objects.Transform(target.Id, rg.Transform.Translation(1, 0, 0), True)

    after("move one solid", move_one, lambda: True)


def attribute_list_actions():
    control().set_live(False)
    commit_all()
    table = next(t for t in link().qgis.layers if layer(t).featureCount() > 1000)
    timed("attribute list: open", control().attribute_rows)
    timed("attribute list: add a key", lambda: expect(
        control().attribute_apply("add", table=table, key="status", type="text"), str(control().state.issues[-2:])))


def what_draw_by_height_costs():
    """The time to put layers in order, and one whole map redraw with and without sorting."""
    from qgis.core import QgsMapRendererSequentialJob, QgsMapSettings, QgsRectangle
    from qgis.PyQt.QtCore import QSize

    qgis_side = link().qgis
    layers = [layer(t) for t in qgis_side.layers]

    def redraw():
        settings = QgsMapSettings()
        settings.setLayers(layers)
        settings.setDestinationCrs(layers[0].crs())
        box = QgsRectangle()
        for item in layers:
            item.updateExtents()
            box.combineExtentWith(item.extent())
        settings.setExtent(box)
        settings.setOutputSize(QSize(1600, 1000))
        best = []
        for _ in range(3):
            began = time.perf_counter()
            job = QgsMapRendererSequentialJob(settings)
            job.start()
            job.waitForFinished()
            best.append(time.perf_counter() - began)
        return round(sorted(best)[1], 2)

    qgis_side.settings = replace(qgis_side.settings, draw_by_height=False)
    qgis_side.apply_draw_order()
    timings["map redraw, unsorted"] = redraw()
    qgis_side.settings = replace(qgis_side.settings, draw_by_height=True)
    from rhino_inside_qgis.qgis_adapter import draw_order

    timed("draw order: sort the layers", lambda: (__import__("rhino_inside_qgis.qgis_adapter.side", fromlist=["x"]).GROUP_NAME and draw_order.order_layers(layers, "Rhino link"), None)[1])
    qgis_side.apply_draw_order()
    timings["map redraw, by height"] = redraw()
    save()
    return {k: v for k, v in timings.items() if "redraw" in k or "draw order" in k}


def install():
    install_and_start()


run([install, open_the_model, block_results_match_the_full_computation, link_it, second_sync_changes_nothing, going_live, everyday_actions,
     attribute_list_actions, what_draw_by_height_costs])
