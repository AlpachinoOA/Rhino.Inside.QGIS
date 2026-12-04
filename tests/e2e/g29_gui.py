"""Exact positions: whatever is drawn in Rhino lies on the same place in QGIS, to a nanometre.

Several unit systems, origins with many decimals, a projected system, a system with US survey feet,
and a local system with no EPSG code. Rhino -> QGIS, then a QGIS edit back into Rhino, then nothing
at all drifting while the link only sits there.

Run through spikes/m1_run_cycles.py with suite g29 and a NEW profile folder.
"""
import math
import os
import random
from fractions import Fraction

exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())

from qgis.core import QgsCoordinateReferenceSystem, QgsGeometry, QgsPoint, QgsProject, QgsUnitTypes  # noqa: E402

NM = 1e-9
LOCAL = ('ENGCRS["Local site",EDATUM["Local site"],CS[Cartesian,2],AXIS["x",east,ORDER[1],LENGTHUNIT["metre",1]],'
         'AXIS["y",north,ORDER[2],LENGTHUNIT["metre",1]]]')
# (label, crs, Rhino unit name, origin, spread in Rhino units)
CASES = [
    ("metres, UTM", "EPSG:32635", "Meters", (500000.123456789, 4500000.987654321, 12.345678912), 5000.0),
    ("millimetres, UTM", "EPSG:32635", "Millimeters", (512345.678901234, 4412345.109876543, -3.210987654), 2_000_000.0),
    ("centimetres, UTM", "EPSG:32635", "Centimeters", (400000.000000001, 4000000.999999999, 0.0), 300_000.0),
    ("inches, UTM", "EPSG:32635", "Inches", (610000.5, 4700000.25, 100.125), 200_000.0),
    ("international feet, US survey feet CRS", "EPSG:2263", "Feet", (987654.321098765, 212345.678901234, 55.5), 20_000.0),
    ("metres, no EPSG (local system)", LOCAL, "Meters", (12345.678901234, 98765.432109876, 7.654321098), 5000.0),
]


def fresh():
    control().close_link()
    clear_rhino()
    for item in list(QgsProject.instance().mapLayers().values()):
        if item.isEditable():
            item.rollBack()
        QgsProject.instance().removeMapLayer(item.id())


def settle(label, seconds=90):
    began = time.perf_counter()
    wait(0.8)
    while not (control().live.idle and control().live.remaining == 0):
        expect(time.perf_counter() - began < seconds, f"{label}: the live link did not finish")
        wait(0.1)
    wait(0.4)
    expect(control().live.running, f"{label}: stopped: {control().state.link_summary}")
    errors = [i.message for i in control().state.issues if i.severity.value == "error"]
    expect(not errors, f"{label}: {errors[:3]}")


def ulp(value):
    return math.ulp(abs(value)) if abs(value) > 0 else 0.0


def expected(frame_origin, scale, model):
    """The exact map value (a Fraction) of a Rhino coordinate: origin + model / scale."""
    return Fraction(frame_origin) + Fraction(model) / Fraction(scale)


def points_of(table, name):
    feature = next(f for f in layer(table).getFeatures() if f["name"] == name)
    return list(feature.geometry().vertices())


def one_case(case, number):
    import Rhino
    import Rhino.Geometry as rg
    from System.Collections.Generic import List

    label, crs_text, unit_name, origin, spread = case
    fresh()
    unit = getattr(Rhino.UnitSystem, unit_name)
    doc().AdjustModelUnitSystem(unit, False)
    rhino_m = Rhino.RhinoMath.UnitScale(unit, Rhino.UnitSystem.Meters)
    crs = QgsCoordinateReferenceSystem(crs_text) if not crs_text.startswith("ENGCRS") else QgsCoordinateReferenceSystem.fromWkt(crs_text)
    expect(crs.isValid(), f"{label}: QGIS does not accept the coordinate system")
    crs_m = QgsUnitTypes.fromUnitToUnitFactor(crs.mapUnits(), QgsUnitTypes.DistanceMeters)
    scale = Fraction(crs_m) / Fraction(rhino_m)  # Rhino units per CRS unit, as the link derives it

    generator = random.Random(1000 + number)
    drawn = {}
    for i in range(8):  # points with figures down to the last decimal a double holds
        p = rg.Point3d(generator.uniform(-spread, spread), generator.uniform(-spread, spread), generator.uniform(-50, 50) * spread / 5000)
        identity = doc().Objects.AddPoint(p)
        drawn[f"p{i}"] = (identity, [p])
    for i in range(4):
        vertices = [rg.Point3d(generator.uniform(-spread, spread), generator.uniform(-spread, spread), generator.uniform(0, 30) * spread / 5000)
                    for _ in range(6)]
        points = List[rg.Point3d]()
        for vertex in vertices:
            points.Add(vertex)
        identity = doc().Objects.AddPolyline(points)
        drawn[f"l{i}"] = (identity, vertices)
    corner = rg.Point3d(generator.uniform(-spread, spread), generator.uniform(-spread, spread), generator.uniform(-5, 5) * spread / 5000)
    size = spread / 50
    box = rg.Box(rg.BoundingBox(corner, rg.Point3d(corner.X + size * 1.37, corner.Y + size * 0.91, corner.Z + size * 0.53))).ToBrep()
    drawn["b0"] = (doc().Objects.AddBrep(box), [box.Vertices[i].Location for i in range(box.Vertices.Count)])
    for name, (identity, _) in drawn.items():
        obj = doc().Objects.FindId(identity)
        attributes = obj.Attributes.Duplicate()
        attributes.SetUserString("name", name)
        doc().Objects.ModifyAttributes(obj, attributes, True)
    before = {name: [(v.X, v.Y, v.Z) for v in vertices] for name, (_, vertices) in drawn.items() if not name.startswith("b")}

    options = control().quick_link_options()
    expect(control().quick_link(os.path.join(WORK, f"exact-{number}-{time.time_ns()}.gpkg"), crs_text, list(origin),
                                [l["path"] for l in options["layers"]], go_live=True), str(control().state.issues[-3:]))
    settle(label)
    z_scale = Fraction(link().settings.z_unit_scale or link().settings.unit_scale)
    tables = {info.family: t for t, info in link().qgis.info.items()}

    worst = 0.0
    for name, (identity, vertices) in drawn.items():
        table = tables["point" if name.startswith("p") else "line" if name.startswith("l") else "polygon"]
        found = points_of(table, name)
        if name.startswith("b"):  # a solid: its flat faces are exact, so every corner must be among the vertices
            pairs = []
            for source in vertices:
                near = min(found, key=lambda v: abs(Fraction(v.x()) - expected(origin[0], scale, source.X)) + abs(Fraction(v.y()) - expected(origin[1], scale, source.Y)) + abs(Fraction(v.z()) - expected(origin[2], z_scale, source.Z)))
                pairs.append((near, source))
        else:
            expect(len(found) == len(vertices), f"{label} {name}: {len(found)} vertices instead of {len(vertices)}")
            pairs = list(zip(found, vertices))
        for got, source in pairs:
            for value, model, base, by in ((got.x(), source.X, origin[0], scale), (got.y(), source.Y, origin[1], scale),
                                           (got.z(), source.Z, origin[2], z_scale)):
                wanted = expected(base, by, model)
                error = abs(Fraction(value) - wanted)
                # a double near this value cannot be nearer than half its spacing
                allowed = max(Fraction(NM) / 2 * Fraction(crs_m), Fraction(ulp(value)))
                worst = max(worst, float(error / Fraction(crs_m)))
                expect(error <= allowed, f"{label} {name}: {float(error)} crs units off, allowed {float(allowed)}")

    # nothing drifts while the link sits there: Rhino's own coordinates are untouched, bit for bit
    wait(1.0)
    after = {}
    for name, (identity, _) in drawn.items():
        if name.startswith("b"):
            continue
        curve = doc().Objects.FindId(identity).Geometry
        points = [curve.Location] if name.startswith("p") else [curve.Point(i) for i in range(curve.PointCount)]
        after[name] = [(p.X, p.Y, p.Z) for p in points]
    expect(after == before, f"{label}: Rhino coordinates changed by themselves")

    # an edit in QGIS reaches Rhino exactly: move one vertex by a quarter of a CRS unit
    table = tables["line"]
    item = layer(table)
    feature = next(f for f in item.getFeatures() if f["name"] == "l0")
    moved = QgsGeometry(feature.geometry())
    vertex = moved.vertexAt(2)
    expect(moved.moveVertex(QgsPoint(vertex.x() + 0.25, vertex.y() - 0.5, vertex.z()), 2), "could not move the vertex")
    item.startEditing()
    item.changeGeometry(feature.id(), moved)
    settle(label + " edit")
    expect(item.commitChanges(), str(item.commitErrors()))
    settle(label + " commit")
    curve = doc().Objects.FindId(drawn["l0"][0]).Geometry
    for i in range(curve.PointCount):
        p = curve.Point(i)
        original = before["l0"][i]
        shift = (0.25 * float(scale), -0.5 * float(scale)) if i == 2 else (0.0, 0.0)
        error = max(abs(p.X - (original[0] + shift[0])), abs(p.Y - (original[1] + shift[1])), abs(p.Z - original[2]))
        # one nanometre of ground, in Rhino units, plus the doubles' own rounding
        allowed = NM / rhino_m + 4 * max(ulp(p.X), ulp(p.Y)) + 1e-12
        expect(error <= allowed, f"{label} edit, vertex {i}: {error} Rhino units off, allowed {allowed}")
    return worst


def exact_positions():
    worst = {}
    for number, case in enumerate(CASES):
        worst[case[0]] = one_case(case, number)
        print(f"[exact] {case[0]}: worst {worst[case[0]]:.3e} map units", flush=True)
    report["worst error, map units"] = worst
    return worst


def install():
    install_and_start()


run([install, exact_positions])
