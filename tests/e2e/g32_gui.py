"""Round edges of flat faces (a column's top and bottom, a round hole) reach QGIS as true arcs.

Run through spikes/m1_run_cycles.py with suite g32 and a NEW profile folder.
"""
import math
import os

exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())

ORIGIN = (500000.123456789, 4500000.987654321, 0.0)


def settle(label, seconds=60):
    began = time.perf_counter()
    wait(0.8)
    while not (control().live.idle and control().live.remaining == 0):
        expect(time.perf_counter() - began < seconds, f"{label}: the live link did not finish")
        wait(0.1)
    wait(0.4)
    errors = [i.message for i in control().state.issues if i.severity.value == "error"]
    expect(not errors, f"{label}: {errors[:3]}")


def curved_rings(geometry):
    """[(arc count, vertices)] of every ring of every part that holds a true arc."""
    found = []
    collection = geometry.constGet()
    for number in range(collection.numGeometries()):
        part = collection.geometryN(number)
        rings = [part.exteriorRing()] + [part.interiorRing(i) for i in range(part.numInteriorRings())]
        for ring in rings:
            if ring.hasCurvedSegments():
                found.append(list(ring.vertices()))
    return found


def round_faces_are_true_arcs():
    import Rhino.Geometry as rg

    clear_rhino()
    centre = rg.Point3d(1234.5678901, -987.6543219, 2.5)
    radius, height = 3.3333333, 9.0
    cylinder = rg.Cylinder(rg.Circle(rg.Plane(centre, rg.Vector3d.ZAxis), radius), height).ToBrep(True, True)
    identity = doc().Objects.AddBrep(cylinder)
    obj = doc().Objects.FindId(identity)
    attributes = obj.Attributes.Duplicate()
    attributes.SetUserString("name", "column")
    doc().Objects.ModifyAttributes(obj, attributes, True)
    options = control().quick_link_options()
    expect(control().quick_link(os.path.join(WORK, f"arcs-{time.time_ns()}.gpkg"), "EPSG:32635", list(ORIGIN),
                                [l["path"] for l in options["layers"]], go_live=True), str(control().state.issues[-3:]))
    settle("link")
    table = next(t for t, info in link().qgis.info.items() if info.family == "polygon")
    feature = next(f for f in layer(table).getFeatures() if str(f["name"]) == "column")
    rings = curved_rings(feature.geometry())
    expect(len(rings) >= 2, f"the top and the bottom should hold arcs, found {len(rings)} curved rings")
    wanted = (ORIGIN[0] + centre.X, ORIGIN[1] + centre.Y)
    worst = 0.0
    for vertices in rings:
        expect(len(vertices) <= 7, f"a circle should be a few arc points, not {len(vertices)}")
        for v in vertices:
            worst = max(worst, abs(math.hypot(v.x() - wanted[0], v.y() - wanted[1]) - radius))
    expect(worst < 2e-9, f"the arc points are {worst} m off the true circle")
    # nothing else about the solid changed: its sides are still there
    expect(feature.geometry().constGet().numGeometries() >= 3, "the sides of the column are missing")
    return {"curved rings": len(rings), "worst distance off the circle (m)": worst}


run([install_and_start, round_faces_are_true_arcs])
