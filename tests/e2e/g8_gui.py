"""True arcs between Rhino and QGIS, and arcify.

Run through spikes/m1_run_cycles.py with suite g8 and a NEW profile folder.
"""
import math
import os

exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())

from qgis.core import QgsWkbTypes  # noqa: E402


LINES, POLYGONS = "QGIS::rhino_lines", "QGIS::rhino_polygons"
EXACT = 1e-6  # metres


def at(x, y, z=2.5):
    return (ORIGIN[0] + x, ORIGIN[1] + y, z)


def wkt_point(x, y, z=2.5):
    return "%.10f %.10f %.10f" % at(x, y, z)


def p(x, y, z=2.5):
    import Rhino.Geometry as rg

    return rg.Point3d(x, y, z)


def geometry_of(name):
    return feature_by("name", name)[1].geometry()


def wkt(name):
    return geometry_of(name).asWkt(6)


def is_native(name):
    value = feature_by("name", name)[1]["rq_payload"]
    return value is not None and value != NULL and len(value) > 0


def pull():
    result = transfer("pull", True)
    commit_all()
    return result


def push():
    result = transfer("push", True)
    commit_all()
    return result


def on_circle(geometry, centre, radius, label):
    # the geometry must outlive the walk over its vertices: QGIS frees a temporary one
    for v in list(geometry.vertices()):
        off = abs(math.hypot(v.x() - ORIGIN[0] - centre[0], v.y() - ORIGIN[1] - centre[1]) - radius)
        expect(off < EXACT, f"{label}: a stored vertex is {off} m off the circle")


def draw():
    import Rhino.Geometry as rg
    from System.Collections.Generic import List

    def add(path, shape, name):
        doc().Objects.Add(shape, attributes_on(path, name=name))

    add(LINES, rg.ArcCurve(rg.Arc(p(0, 0), p(5, 5), p(10, 0))), "arc")
    add(LINES, rg.ArcCurve(rg.Circle(rg.Plane(p(30, 0), rg.Vector3d.ZAxis), 7.0)), "circle")
    joined = rg.PolyCurve()
    joined.Append(rg.LineCurve(p(50, 0), p(60, 0)))
    joined.Append(rg.ArcCurve(rg.Arc(p(60, 0), p(65, 5), p(60, 10))))
    joined.Append(rg.LineCurve(p(60, 10), p(50, 10)))
    add(LINES, joined, "joined")
    square = List[rg.Point3d]()
    for x, y in ((0, 30), (20, 30), (20, 40), (0, 40), (0, 30)):
        square.Add(p(x, y))
    rounded = rg.Curve.CreateFilletCornersCurve(rg.PolylineCurve(square), 2.0, 0.001, 0.01)
    expect(rounded is not None, "fillet")
    add(POLYGONS, rounded, "rounded")
    holes = List[rg.Curve]()
    outline = rounded.DuplicateCurve()
    outline.Translate(rg.Vector3d(30, 0, 0))
    holes.Add(outline)
    holes.Add(rg.ArcCurve(rg.Circle(rg.Plane(p(40, 35), rg.Vector3d.ZAxis), 3.0)))
    faces = rg.Brep.CreatePlanarBreps(holes, 0.001)
    expect(faces is not None and len(faces) == 1, "holed face")
    add(POLYGONS, faces[0], "face")
    add(LINES, rg.ArcCurve(rg.Arc(p(0, 60, 0), p(5, 65, 3), p(10, 60, 0))), "tilted")
    add(LINES, rg.Ellipse(rg.Plane(p(30, 60), rg.Vector3d.ZAxis), 8.0, 4.0).ToNurbsCurve(), "nurbs")


def new_links_hold_true_curves():
    new_link("curves", rhino_layers=("line", "polygon"))
    expect(link().settings.curves, "new links should store curves")
    kinds = {t: QgsWkbTypes.displayString(layer(t).wkbType()) for t in link().qgis.layers}
    expect(kinds == {"rhino_lines": "MultiCurveZ", "rhino_polygons": "MultiSurfaceZ"}, str(kinds))


def rhino_arcs_arrive_exact():
    draw()
    types = {o.Attributes.GetUserString("name"): o.Geometry.GetType().Name for o in objects()}
    result = pull()
    expect(not problems(result), str(problems(result)))
    for name in ("arc", "circle", "joined", "rounded", "face"):
        expect(not is_native(name), f"{name} is stored as a display copy")
    for name in ("tilted", "nurbs"):
        expect(is_native(name), f"{name} must keep its Rhino form")
    expect("CircularString" in wkt("arc") and "CircularString" in wkt("circle"), wkt("arc") + wkt("circle"))
    expect("CompoundCurve" in wkt("joined") and "CircularString" in wkt("joined"), wkt("joined"))
    expect("CurvePolygon" in wkt("face"), wkt("face"))
    lengths = {"arc": 5 * math.pi, "circle": 14 * math.pi, "joined": 20 + 5 * math.pi,
               "rounded": 2 * (16 + 6) + 4 * math.pi}
    for name in ("arc", "circle", "joined"):
        off = abs(geometry_of(name).length() - lengths[name])
        expect(off < EXACT, f"{name}: length off by {off}")
    on_circle(geometry_of("circle"), (30, 0), 7.0, "circle")
    on_circle(geometry_of("arc"), (5, 0), 5.0, "arc")
    area = 200 - (4 - math.pi) * 4 - math.pi * 9
    expect(abs(geometry_of("face").area() - area) < 0.01, f"face area {geometry_of('face').area()} {area}")
    expect({o.Attributes.GetUserString("name"): o.Geometry.GetType().Name for o in objects()} == types,
           "pulling changed Rhino objects")
    settled("first pull")
    return {name: round(geometry_of(name).length(), 9) for name in ("arc", "circle", "joined")}


def change_in_qgis(name, work):
    table, item = feature_by("name", name)
    target = layer(table)
    expect(target.isEditable() or target.startEditing())
    work(target, item)
    commit_all()


def moving_curves_in_qgis_keeps_their_rhino_types():
    import Rhino.Geometry as rg

    def shift(target, item):
        shape = item.geometry()
        shape.translate(100.0, 50.0)
        expect(target.changeGeometry(item.id(), shape))

    for name in ("arc", "circle", "joined", "rounded", "face"):
        change_in_qgis(name, shift)
    result = push()
    expect(not problems(result), str(problems(result)))
    arc = one(name="arc").Geometry
    expect(arc.GetType().Name == "ArcCurve" and abs(arc.Radius - 5) < EXACT, f"{arc.GetType().Name}")
    expect(arc.PointAtStart.DistanceTo(p(100, 50)) < EXACT and arc.PointAtEnd.DistanceTo(p(110, 50)) < EXACT)
    circle = one(name="circle").Geometry
    expect(circle.GetType().Name == "ArcCurve" and circle.IsClosed and abs(circle.Radius - 7) < EXACT
           and circle.Arc.Center.DistanceTo(p(130, 50)) < EXACT, f"{circle.GetType().Name} {circle.IsClosed}")
    joined = one(name="joined").Geometry
    expect(joined.GetType().Name == "PolyCurve" and abs(joined.GetLength() - (20 + 5 * math.pi)) < EXACT,
           f"{joined.GetType().Name} {joined.GetLength()}")
    face = one(name="face").Geometry
    expect(face.GetType().Name == "Brep" and face.Faces.Count == 1 and face.Faces[0].Loops.Count == 2)
    area = rg.AreaMassProperties.Compute(face).Area
    expect(abs(area - (200 - (4 - math.pi) * 4 - math.pi * 9)) < 1e-4, f"area {area}")
    rounded = one(name="rounded").Geometry
    expect(abs(rounded.GetLength() - (44 + 4 * math.pi)) < 1e-5, f"{rounded.GetLength()}")
    settled("after moving in QGIS")


def reshaping_an_arc_with_the_vertex_tool():
    def drag(target, item):
        expect(target.moveVertex(ORIGIN[0] + 105, ORIGIN[1] + 58, item.id(), 1))

    change_in_qgis("arc", drag)
    push()
    arc = one(name="arc").Geometry
    expect(arc.GetType().Name == "ArcCurve")
    for point in (p(100, 50), p(105, 58), p(110, 50)):
        ok, parameter = arc.ClosestPoint(point)
        expect(arc.PointAt(parameter).DistanceTo(point) < EXACT, f"arc misses {point}")
    expect(abs(arc.Radius - (25 + 64) / 16) < EXACT, str(arc.Radius))
    settled("reshaped arc")


def curves_drawn_in_qgis_become_rhino_curves():
    def add(table, text, name):
        target = layer(table)
        expect(target.isEditable() or target.startEditing())
        shape = QgsGeometry.fromWkt(text)
        shape.convertToMultiType()
        item = QgsFeature(target.fields())
        item.setGeometry(shape)
        item["name"] = name
        item["fid"] = NULL
        expect(target.addFeature(item), name)

    add("rhino_lines", f"CompoundCurveZ(({wkt_point(0, 100)}, {wkt_point(10, 100)}), CircularStringZ("
        f"{wkt_point(10, 100)}, {wkt_point(15, 105)}, {wkt_point(10, 110)}))", "q_joined")
    add("rhino_lines", f"CircularStringZ({wkt_point(40, 100)}, {wkt_point(36, 104)}, {wkt_point(32, 100)}, "
        f"{wkt_point(36, 96)}, {wkt_point(40, 100)})", "q_circle")
    add("rhino_polygons", f"CurvePolygonZ(CompoundCurveZ(CircularStringZ({wkt_point(60, 100)}, "
        f"{wkt_point(65, 105)}, {wkt_point(70, 100)}), ({wkt_point(70, 100)}, {wkt_point(70, 90)}, "
        f"{wkt_point(60, 90)}, {wkt_point(60, 100)})))", "q_dome")
    commit_all()
    result = push()
    expect(not problems(result), str(problems(result)))
    expect(one(name="q_joined").Geometry.GetType().Name == "PolyCurve")
    circle = one(name="q_circle").Geometry
    expect(circle.GetType().Name == "ArcCurve" and circle.IsClosed and abs(circle.Radius - 4) < EXACT
           and circle.PointAtStart.DistanceTo(p(40, 100)) < EXACT, f"{circle.GetType().Name}")
    dome = one(name="q_dome").Geometry
    expect(dome.GetType().Name == "Brep" and dome.Faces.Count == 1, dome.GetType().Name)
    settled("drawn in QGIS")


def an_arc_with_uneven_heights_is_refused_not_bent():
    def lift(target, item):
        vertex = item.geometry().vertexAt(1)
        vertex.setZ(9.0)
        shape = item.geometry()
        expect(shape.moveVertex(vertex, 1))
        expect(target.changeGeometry(item.id(), shape))

    before = one(name="arc").Geometry.Radius
    change_in_qgis("arc", lift)
    result = push()
    expect([i for i in problems(result) if "height" in i.message], str(result.issues))
    expect(abs(one(name="arc").Geometry.Radius - before) < 1e-12, "Rhino was changed")

    def level(target, item):
        vertex = item.geometry().vertexAt(1)
        vertex.setZ(2.5)
        shape = item.geometry()
        shape.moveVertex(vertex, 1)
        target.changeGeometry(item.id(), shape)

    change_in_qgis("arc", level)
    push()
    settled("levelled")


def reopening_and_rotating_keep_arcs_exact():
    control().close_link()
    expect(control().open_link(ctx["path"]), str(control().state.issues[-3:]))
    settled("reopened")
    request = {"model_point": (0.0, 0.0, 0.0), "map_point": at(0, 0, 0.0), "rotation": 37.5, "keep": "model"}
    expect(control().move_anchor(**request), str(control().state.issues[-3:]))
    circle = geometry_of("circle")
    c, s = math.cos(math.radians(37.5)), math.sin(math.radians(37.5))
    centre = (c * 130 - s * 50, s * 130 + c * 50)
    on_circle(circle, centre, 7.0, "rotated circle")
    expect(abs(circle.length() - 14 * math.pi) < EXACT and "CircularString" in wkt("circle"))
    settled("rotated")


def segmented(centre, radius, first, sweep, count):
    return [(centre[0] + radius * math.cos(first + sweep * i / count),
             centre[1] + radius * math.sin(first + sweep * i / count)) for i in range(count + 1)]


def arcify_a_selection_in_qgis():
    new_link("arcify", rhino_layers=("line", "polygon"))
    # a line, a fillet made of 18 chords, and another line; and a square that must stay
    points = [(0, 0), (5, 0)] + segmented((10, 5), 5, -math.pi / 2, math.pi / 2, 18) + [(15, 10), (15, 15)]
    import Rhino.Geometry as rg
    from System.Collections.Generic import List

    for name, shape in (("poly", points), ("square", [(30, 0), (40, 0), (40, 10), (30, 10), (30, 0)])):
        items = List[rg.Point3d]()
        for x, y in shape:
            items.Add(p(x, y))
        doc().Objects.Add(rg.PolylineCurve(items), attributes_on(LINES, name=name))
    pull()
    layer("rhino_lines").selectAll()
    tight = control().arcify("qgis", 0.001)
    expect(tight.changed == 0, tight.text())  # the chords lie 4.8 mm inside the arc
    preview = control().arcify("qgis", 0.01)
    expect(preview.changed == 1 and preview.arcs == 1 and 0.004 < preview.deviation_metres <= 0.01
           and not preview.applied, preview.text())
    expect("CircularString" not in wkt("poly"), "a preview changed the layer")
    done = control().arcify("qgis", 0.01, True)
    expect(done.applied and not done.problems, done.text())
    expect("CircularString" in wkt("poly") and "CircularString" not in wkt("square"), wkt("poly"))
    expect(layer("rhino_lines").isModified(), "the change belongs in the edit buffer")
    commit_all()
    push()
    curve = one(name="poly").Geometry
    expect(curve.GetType().Name == "PolyCurve", curve.GetType().Name)
    arcs = [curve.SegmentCurve(i) for i in range(curve.SegmentCount)
            if isinstance(curve.SegmentCurve(i), rg.ArcCurve)]
    expect(len(arcs) == 1 and abs(arcs[0].Radius - 5) < EXACT and arcs[0].Arc.Center.DistanceTo(p(10, 5)) < EXACT,
           str([(a.Radius, a.Arc.Center) for a in arcs]))
    settled("arcified in QGIS")
    return preview.text()


def arcify_a_selection_in_rhino():
    import Rhino.Geometry as rg
    from System.Collections.Generic import List

    items = List[rg.Point3d]()
    for x, y in segmented((70, 20), 12, 0.0, 2 * math.pi, 96)[:-1]:
        items.Add(p(x, y))
    items.Add(items[0])
    doc().Objects.Add(rg.PolylineCurve(items), attributes_on(LINES, name="ring"))
    pull()
    doc().Objects.UnselectAll()
    one(name="ring").Select(True)
    preview = control().arcify("rhino", 0.01)
    expect(preview.changed == 1 and preview.segments_before == 96 and preview.segments_after == 2, preview.text())
    expect(one(name="ring").Geometry.GetType().Name == "PolylineCurve", "a preview changed Rhino")
    before_id = str(one(name="ring").Id)
    done = control().arcify("rhino", 0.01, True)
    expect(done.applied and not done.problems, done.text())
    ring = one(name="ring")
    expect(str(ring.Id) == before_id and ring.Geometry.GetType().Name == "ArcCurve" and ring.Geometry.IsClosed
           and abs(ring.Geometry.Radius - 12) < EXACT, f"{ring.Geometry.GetType().Name}")
    pull()
    expect("CircularString" in wkt("ring") and abs(geometry_of("ring").length() - 24 * math.pi) < EXACT,
           wkt("ring"))
    expect(sum(1 for _, f in features("rhino_lines") if f["name"] == "ring") == 1, "duplicated")
    settled("arcified in Rhino")
    from qgis.PyQt.QtWidgets import QPushButton

    expect(iface.mainWindow().findChild(QPushButton, "arcify") is not None)


def layers_with_curves_are_copied_with_them():
    source = memory_layer("roads", "CompoundCurve?crs=EPSG:32635&field=name:string",
                          [(f"CompoundCurve((500000 4500200, 500010 4500200), CircularString(500010 4500200, "
                            f"500015 4500205, 500010 4500210))", ["bend"])])
    new_link("curved-source", sources=[source], rhino_layers=())
    expect("CircularString" in wkt("bend"), wkt("bend"))
    result = push()
    expect(not problems(result), str(problems(result)))
    expect(one(name="bend").Geometry.GetType().Name == "PolyCurve")
    settled("curved source")


def older_links_keep_working_without_curve_layers():
    import Rhino.Geometry as rg

    new_link("old-style", rhino_layers=("line",), curves=False)
    expect(QgsWkbTypes.displayString(layer("rhino_lines").wkbType()) == "MultiLineStringZ")
    doc().Objects.Add(rg.ArcCurve(rg.Arc(p(0, 0), p(5, 5), p(10, 0))), attributes_on(LINES, name="old"))
    result = pull()
    expect(not problems(result), str(problems(result)))
    expect(is_native("old") and "CircularString" not in wkt("old"), wkt("old"))
    settled("old style")


def install():
    install_and_start()


run([install, new_links_hold_true_curves, rhino_arcs_arrive_exact, moving_curves_in_qgis_keeps_their_rhino_types,
     reshaping_an_arc_with_the_vertex_tool, curves_drawn_in_qgis_become_rhino_curves,
     an_arc_with_uneven_heights_is_refused_not_bent, reopening_and_rotating_keep_arcs_exact,
     arcify_a_selection_in_qgis, arcify_a_selection_in_rhino, layers_with_curves_are_copied_with_them,
     older_links_keep_working_without_curve_layers])
