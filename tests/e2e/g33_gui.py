"""Heights: Z lands exactly, whatever unit or vertical system the link measures heights in, and the
vertical choices the window offers are real systems.

Run through spikes/m1_run_cycles.py with suite g33 and a NEW profile folder.
"""
import math
import os
import random
from fractions import Fraction

exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())

from qgis.core import QgsCoordinateReferenceSystem, QgsProject, QgsUnitTypes  # noqa: E402

ORIGIN = (500000.5, 4500000.25, 123.456789012)
# (label, create_link options, metres per height unit)
CASES = [
    ("heights in feet", {"height_unit": "feet"}, Fraction(3048, 10000)),
    ("heights in US survey feet", {"height_unit": "us_survey_feet"}, Fraction(1200, 3937)),
    ("NAVD88, metres", {"vertical": "EPSG:5703"}, Fraction(1)),
    ("NAVD88, US survey feet", {"vertical": "EPSG:6360"}, Fraction(1200, 3937)),
]


def settle(label, seconds=60):
    began = time.perf_counter()
    wait(0.8)
    while not (control().live.idle and control().live.remaining == 0):
        expect(time.perf_counter() - began < seconds, f"{label}: the live link did not finish")
        wait(0.1)
    wait(0.4)
    errors = [i.message for i in control().state.issues if i.severity.value == "error"]
    expect(not errors, f"{label}: {errors[:3]}")


def heights_land_exactly():
    import Rhino.Geometry as rg

    worst = {}
    for number, (label, options, per_unit) in enumerate(CASES):
        control().close_link()
        clear_rhino()
        for item in list(QgsProject.instance().mapLayers().values()):
            QgsProject.instance().removeMapLayer(item.id())
        generator = random.Random(50 + number)
        zs = {}
        for i in range(6):
            p = rg.Point3d(generator.uniform(-500, 500), generator.uniform(-500, 500), generator.uniform(-40, 400))
            doc().Objects.AddPoint(p, attributes_on("QGIS::rhino_points", name=f"p{i}"))
            zs[f"p{i}"] = p.Z
        arguments = dict(options, new_keys="add")
        if "vertical" in arguments:
            up = QgsCoordinateReferenceSystem(arguments.pop("vertical"))
            expect(up.isValid() and up.hasVerticalAxis(), f"{label}: QGIS does not know this vertical system")
            arguments["vertical"] = up
        path = os.path.join(WORK, f"heights-{number}-{time.time_ns()}.gpkg")
        expect(control().create_link(path, QgsCoordinateReferenceSystem("EPSG:32635"), ORIGIN, [], ["point"], **arguments),
               f"{label}: {control().state.issues[-3:]}")
        expect(control().set_auto_commit(True))
        expect(control().pull() is not None, f"{label}: the pull failed {control().state.issues[-3:]}")
        expect(control().set_live(True, "both"))
        settle(label)
        table = next(t for t, info in link().qgis.info.items() if info.family == "point")
        found = {str(f["name"]): f.geometry() for f in layer(table).getFeatures()}
        expect(len(found) == 6, f"{label}: {len(found)} points arrived")
        largest = 0.0
        for name, model_z in zs.items():
            # Rhino is in metres, so Rhino units per height unit is the unit's length in metres
            wanted = Fraction(ORIGIN[2]) + Fraction(model_z) / per_unit
            got = next(found[name].vertices()).z()
            error = abs(Fraction(got) - wanted)
            largest = max(largest, float(error))
            # the exact factor is a rational number, QGIS holds it as a double: that is a picometre at most
            expect(error <= max(Fraction(math.ulp(got)) * 2, Fraction(1, 10 ** 10)), f"{label} {name}: z {got} is {float(error)} off")
        worst[label] = largest
        print(f"[heights] {label}: worst {largest:.3e}", flush=True)
    report["worst height error"] = worst
    return worst


def the_suggested_systems_exist_in_this_qgis():
    from rhino_inside_qgis.core import heights

    known = [code for code, _, _ in heights.SUGGESTIONS
             if QgsCoordinateReferenceSystem(code).isValid() and QgsCoordinateReferenceSystem(code).hasVerticalAxis()]
    expect(len(known) >= 8, f"only {known} of the suggested systems are vertical systems in this QGIS")
    missing = sorted({code for code, _, _ in heights.SUGGESTIONS} - set(known))
    return {"offered": len(known), "not offered by this QGIS": missing}


run([install_and_start, heights_land_exactly, the_suggested_systems_exist_in_this_qgis])
