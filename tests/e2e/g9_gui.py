"""Curve display accuracy in millimetres: the QGIS copy of a Rhino curve is measured
against the true curve, in both directions.

Run through spikes/m1_run_cycles.py with suite g9 and a NEW profile folder.
"""
import os

exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())

LINES = "QGIS::rhino_lines"
NAMES = ("big", "wiggle", "tilted")


def draw_curves():
    import Rhino.Geometry as rg
    from System.Collections.Generic import List

    def spline(points, name):
        items = List[rg.Point3d]()
        for x, y, z in points:
            items.Add(rg.Point3d(x, y, z))
        add(rg.Curve.CreateControlPointCurve(items, 3), name)

    def add(shape, name):
        doc().Objects.Add(shape, attributes_on(LINES, name=name))

    spline([(0, 0, 0), (30, 60, 2), (70, -40, 5), (100, 20, 1)], "big")  # about 100 m across
    spline([(0, 100, 0)] + [(i * 4, 100 + (3 if i % 2 else -3), 0) for i in range(1, 12)] + [(48, 100, 0)],
           "wiggle")
    add(rg.ArcCurve(rg.Arc(rg.Point3d(0, 200, 0), rg.Point3d(20, 220, 12), rg.Point3d(40, 200, 0))), "tilted")


def shown(name):
    """The QGIS vertices of one curve, as model coordinates."""
    import Rhino.Geometry as rg

    geometry = feature_by("name", name)[1].geometry()
    frame = link().settings.frame
    return [rg.Point3d(*frame.to_model((v.x(), v.y(), v.z()))) for v in list(geometry.vertices())]


def stray(name):
    """(largest distance in millimetres between the copy and the curve, vertex count)."""
    import Rhino.Geometry as rg
    from System.Collections.Generic import List

    curve = one(name=name).Geometry
    points = shown(name)
    items = List[rg.Point3d]()
    for point in points:
        items.Add(point)
    chords = rg.PolylineCurve(items)
    worst = 0.0
    for a, b in zip(points, points[1:]):  # along each chord, not only at its ends
        for fraction in (0.25, 0.5, 0.75):
            sample = a + (b - a) * fraction
            parameter = curve.ClosestPoint(sample)[1]
            worst = max(worst, sample.DistanceTo(curve.PointAt(parameter)))
    for number in range(4001):  # and nothing of the curve is left out
        sample = curve.PointAt(curve.Domain.ParameterAt(number / 4000))
        parameter = chords.ClosestPoint(sample)[1]
        worst = max(worst, sample.DistanceTo(chords.PointAt(parameter)))
    return round(worst * 1000, 4), len(points)


def measure():
    return {name: stray(name) for name in NAMES}


def stored_forms():
    return {name: (bytes(feature_by("name", name)[1]["rq_payload"]),
                   one(name=name).RuntimeSerialNumber) for name in NAMES}


def set_accuracy(millimetres):
    began = time.perf_counter()
    expect(control().set_curve_accuracy(millimetres), str(control().state.issues[-3:]))
    return round(time.perf_counter() - began, 2)


def automatic_display_is_measured():
    new_link("accuracy", rhino_layers=("line",))
    draw_curves()
    transfer("pull", True)
    commit_all()
    ctx["automatic"] = measure()
    ctx["forms"] = stored_forms()
    settled("automatic")
    return ctx["automatic"]


def each_setting_is_kept_without_touching_either_shape():
    results = {}
    for millimetres in (50.0, 10.0, 1.0, 0.1):
        seconds = set_accuracy(millimetres)
        found = measure()
        for name, (worst, count) in found.items():
            expect(worst <= millimetres * 1.001, f"{name} at {millimetres} mm strays {worst} mm")
        expect(stored_forms() == ctx["forms"], "the stored Rhino shape or object changed")
        expect(not layer("rhino_lines").isModified(), "the redraw was left unsaved")
        settled(f"{millimetres} mm")
        results[f"{millimetres} mm"] = {"measured (mm, points)": found, "seconds": seconds}
    counts = [results[k]["measured (mm, points)"]["big"][1] for k in results]
    expect(counts == sorted(counts) and counts[-1] > counts[0], str(counts))
    return results


def it_is_remembered_and_used_for_new_curves():
    set_accuracy(1.0)
    control().close_link()
    expect(control().open_link(ctx["path"]), str(control().state.issues[-3:]))
    expect(link().settings.curve_accuracy_mm == 1.0)
    settled("reopened")
    import Rhino.Geometry as rg

    doc().Objects.Add(rg.Ellipse(rg.Plane(rg.Point3d(200, 0, 0), rg.Vector3d.ZAxis), 60.0, 25.0).ToNurbsCurve(),
                      attributes_on(LINES, name="later"))
    transfer("pull", True)
    commit_all()
    worst, count = stray("later")
    expect(worst <= 1.001, f"a new curve strays {worst} mm")
    settled("new curve")
    return {"new curve (mm, points)": (worst, count)}


def automatic_restores_the_first_display():
    set_accuracy(0.0)
    expect(measure() == ctx["automatic"], f"{measure()} != {ctx['automatic']}")
    settled("automatic again")


def unsafe_requests_are_refused():
    expect(not control().set_curve_accuracy(0.000001), "accepted an absurd value")
    expect(link().settings.curve_accuracy_mm == 0.0)
    table, item = feature_by("name", "big")
    target = layer(table)
    target.startEditing()
    target.changeAttributeValue(item.id(), target.fields().indexOf("name"), "big")
    target.changeAttributeValue(item.id(), target.fields().indexOf("name"), "big ")
    expect(not control().set_curve_accuracy(5.0), "redrew over unsaved edits")
    expect("Save or discard" in control().state.issues[-1].message, control().state.issues[-1].message)
    target.rollBack()
    set_text(one(name="wiggle"), note="pending")
    expect(not control().set_curve_accuracy(5.0), "redrew with pending changes")
    expect(link().settings.curve_accuracy_mm == 0.0)


def the_layers_tab_offers_it():
    from qgis.PyQt.QtWidgets import QDoubleSpinBox, QPushButton

    transfer("pull", True)
    commit_all()
    tab = plugin().dock.layers_tab
    tab.refresh()
    box = iface.mainWindow().findChild(QDoubleSpinBox, "curveAccuracy")
    expect(box is not None and box.text() == "Automatic", str(box and box.text()))
    box.setValue(2.5)
    iface.mainWindow().findChild(QPushButton, "applyAccuracy").click()
    expect(link().settings.curve_accuracy_mm == 2.5, str(link().settings.curve_accuracy_mm))
    expect(stray("big")[0] <= 2.5 * 1.001, str(stray("big")))


def install():
    install_and_start()


run([install, automatic_display_is_measured, each_setting_is_kept_without_touching_either_shape,
     it_is_remembered_and_used_for_new_curves, automatic_restores_the_first_display,
     unsafe_requests_are_refused, the_layers_tab_offers_it])
