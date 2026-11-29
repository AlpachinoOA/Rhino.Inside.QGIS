"""Independent XY and Z accuracy check.

Expected map coordinates are computed here from the legal unit definitions, not
with the plugin's own conversion code, and results are read back from the
GeoPackage with OGR, not through the plugin. All errors are reported in metres.

Run through spikes/m1_run_cycles.py with suite g3 and a NEW profile folder.
"""
import math
import os

exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())

from osgeo import ogr  # noqa: E402
from qgis.core import QgsPoint  # noqa: E402

US_FOOT = 1200 / 3937
RHINO_UNITS = {"Millimeters": 0.001, "Meters": 1.0, "Feet": 0.3048, "Inches": 0.0254}
EXACT = 1e-6  # metres: shapes QGIS can edit, and points of every kind
MESHED = 1e-4  # metres: corners of display meshes made from solids

POINTS, LINES, POLYGONS = "QGIS::rhino_points", "QGIS::rhino_lines", "QGIS::rhino_polygons"

# name, Rhino unit, link CRS, vertical CRS, height unit option, metres per map unit,
# metres per height unit, origin in map units
CASES = [
    ("mm_utm", "Millimeters", "EPSG:32635", "", "", 1.0, 1.0, (500000.0, 4500000.0, 0.0)),
    ("m_utm_highorigin", "Meters", "EPSG:32635", "", "", 1.0, 1.0, (612300.0, 4987600.0, 1500.0)),
    ("ft_usft_navd88ft", "Feet", "EPSG:2229", "EPSG:6360", "", US_FOOT, US_FOOT, (6500000.0, 1850000.0, 0.0)),
    ("in_utm_feetheights", "Inches", "EPSG:32635", "", "feet", 1.0, 0.3048, (500000.0, 4500000.0, 100.0)),
    ("mm_usft_metreheights", "Millimeters", "EPSG:2229", "EPSG:5703", "", US_FOOT, 1.0,
     (6500000.0, 1850000.0, 0.0)),
]


class Case:
    def __init__(self, row):
        (self.name, self.unit, self.crs, self.vertical, self.height_unit, self.map_metres, self.height_metres,
         self.origin) = row
        self.rhino_metres = RHINO_UNITS[self.unit]
        self.worst = {}

    def model(self, metres):
        """A position given in metres from the link origin, as Rhino model coordinates."""
        return tuple(v / self.rhino_metres for v in metres)

    def p(self, x, y, z):
        import Rhino.Geometry as rg

        return rg.Point3d(*self.model((x, y, z)))

    def map(self, metres):
        """The same position as map coordinates and map heights."""
        x, y, z = metres
        return (self.origin[0] + x / self.map_metres, self.origin[1] + y / self.map_metres,
                self.origin[2] + z / self.height_metres)

    def distance(self, a, b):
        """Metres between two map positions: (horizontal, vertical)."""
        return (math.hypot(a[0] - b[0], a[1] - b[1]) * self.map_metres, abs(a[2] - b[2]) * self.height_metres)

    def match(self, label, found, expected, tolerance, exact_count=True):
        """Every expected vertex (metres from origin) is among ``found`` map vertices."""
        expect(found, f"{self.name} {label}: no vertices")
        wanted = [self.map(e) for e in expected]
        worst_xy = worst_z = 0.0
        for target in wanted:
            xy, z = min((self.distance(f, target) for f in found), key=lambda d: math.hypot(*d))
            worst_xy, worst_z = max(worst_xy, xy), max(worst_z, z)
        if exact_count:
            for point in found:  # and nothing stray
                xy, z = min((self.distance(point, t) for t in wanted), key=lambda d: math.hypot(*d))
                worst_xy, worst_z = max(worst_xy, xy), max(worst_z, z)
        self.worst[label] = (float(f"{worst_xy:.2e}"), float(f"{worst_z:.2e}"))
        expect(worst_xy <= tolerance and worst_z <= tolerance,
               f"{self.name} {label}: off by {worst_xy:.3e} m in plan, {worst_z:.3e} m in height; "
               f"found {found[:4]} wanted {wanted[:4]}")


def vertices(geometry):
    if geometry.GetGeometryCount():
        return [v for i in range(geometry.GetGeometryCount()) for v in vertices(geometry.GetGeometryRef(i))]
    return [geometry.GetPoint(i) for i in range(geometry.GetPointCount())]


def stored(name):
    """(table, vertices, payload, spatial reference) of one feature, straight from the file."""
    source = ogr.Open(ctx["path"])
    found = []
    for index in range(source.GetLayerCount()):
        table = source.GetLayerByIndex(index)
        names = [table.GetLayerDefn().GetFieldDefn(i).GetName() for i in
                 range(table.GetLayerDefn().GetFieldCount())]
        if "name" not in names:
            continue
        table.ResetReading()
        for item in table:
            if item.GetField("name") == name:
                blob = item.GetFieldAsBinary("rq_payload") if item.IsFieldSetAndNotNull("rq_payload") else None
                found.append((table.GetName(), vertices(item.GetGeometryRef()),
                              bytes(blob) if blob else None, table.GetSpatialRef().Clone()))
    if len(found) != 1:
        listing = []
        for index in range(source.GetLayerCount()):
            table = source.GetLayerByIndex(index)
            listing.append((table.GetName(), table.GetFeatureCount(),
                            [table.GetLayerDefn().GetFieldDefn(i).GetName()
                             for i in range(table.GetLayerDefn().GetFieldCount())]))
        raise AssertionError(f"{name}: {len(found)} features in the file: {listing}; "
                             f"pushed {ctx.get('pushed')}; {[i.message for i in control().state.issues[-8:]]}")
    return found[0]


def start(case, **options):
    import Rhino

    control().close_link()
    clear_rhino()
    expect(not objects(), "model not empty")
    system = getattr(Rhino.UnitSystem, case.unit)
    doc().AdjustModelUnitSystem(system, False)
    doc().ModelAbsoluteTolerance = 0.001 / case.rhino_metres  # 1 mm, as a surveyor might leave it
    for item in list(QgsProject.instance().mapLayers().values()):
        if item.isEditable():
            item.rollBack()
        QgsProject.instance().removeMapLayer(item.id())
    path = os.path.join(WORK, f"{case.name}-{time.time_ns()}.gpkg")
    options.setdefault("new_keys", "add")
    if case.vertical:
        options["vertical"] = QgsCoordinateReferenceSystem(case.vertical)
    if case.height_unit:
        options["height_unit"] = case.height_unit
    expect(control().create_link(path, QgsCoordinateReferenceSystem(case.crs), case.origin, [],
                                 ["point", "line", "polygon"], **options), str(control().state.issues[-3:]))
    ctx["path"] = path


def add(path, geometry, name):
    attributes = attributes_on(path, name=name)
    added = doc().Objects.Add(geometry, attributes)
    expect(str(added) != "00000000-0000-0000-0000-000000000000", f"could not add {name}")
    return added


def curve(case, points):
    import Rhino.Geometry as rg
    from System.Collections.Generic import List

    items = List[rg.Point3d]()
    for q in points:
        items.Add(case.p(*q))
    return rg.PolylineCurve(items)


# positions in metres from the link origin, deliberately with sub-millimetre digits
A = (1234.567891, -987.654321, 45.678912)
LINE = [(10.0000017, 20.1234567, -3.7654321), (4999.9999931, 4321.0000049, 812.3456789)]
POLY = [(0.1111111, 0.2222222, 0.3333333), (100.4444444, 3.5555555, 7.6666666),
        (150.7777777, 80.8888888, 2.9999991), (20.0101012, 140.0202023, -11.0303034)]
OUTER = [(300.000013, 300.000027, 12.345678), (420.000031, 300.000043, 12.345678),
         (420.000057, 390.000061, 12.345678), (300.000079, 390.000083, 12.345678)]
HOLE = [(330.000011, 320.000019, 12.345678), (370.000023, 320.000029, 12.345678),
        (370.000037, 350.000041, 12.345678), (330.000047, 350.000053, 12.345678)]
WARPED = [(500.5, 500.25, 1.000001), (560.75, 505.125, 9.250002), (555.375, 570.625, 3.500003),
          (495.0625, 565.875, 14.750004)]
LOW, HIGH = (-2500.123457, 1800.654323, 7.000001), (-2489.987653, 1809.123459, 12.500009)
BOX = [(x, y, z) for x in (LOW[0], HIGH[0]) for y in (LOW[1], HIGH[1]) for z in (LOW[2], HIGH[2])]
MESH = [(8000.0000031, 6000.0000047, 101.0000053), (8012.3456789, 6000.5000061, 102.5000067),
        (8011.0000071, 6009.7654321, 99.2500073), (7999.5000079, 6008.2500083, 100.7500089)]
CLOUD = [(-40.000001, -50.000002, -6.000003), (-41.100004, -51.200005, -6.300006),
         (-42.400007, -52.500008, -6.600009)]
LEADER = [(700.0000013, 100.0000017, 5.0), (703.5000019, 104.2500023, 5.0), (709.0000029, 104.2500023, 5.0)]
DIMENSION = [(800.1234567, 200.7654321, 8.2500001), (812.9876543, 200.7654321, 8.2500001)]
CENTRE, RADIUS = (900.0000011, 900.0000022, 33.3333333), 25.0000044


def draw(case):
    import Rhino
    import Rhino.Geometry as rg
    from System.Collections.Generic import List

    add(POINTS, rg.Point(case.p(*A)), "point")
    add(LINES, rg.LineCurve(case.p(*LINE[0]), case.p(*LINE[1])), "line")
    add(LINES, curve(case, POLY), "polyline")
    rings = List[rg.Curve]()
    for ring in (OUTER, HOLE):
        rings.Add(curve(case, ring + ring[:1]))
    faces = rg.Brep.CreatePlanarBreps(rings, doc().ModelAbsoluteTolerance)
    expect(faces is not None and len(faces) == 1, "holed face")
    add(POLYGONS, faces[0], "holed")
    add(POLYGONS, curve(case, WARPED + WARPED[:1]), "warped")
    plane = rg.Plane(case.p(*CENTRE), rg.Vector3d.ZAxis)
    add(LINES, rg.ArcCurve(rg.Circle(plane, RADIUS / case.rhino_metres)), "circle")
    box = rg.Box(rg.BoundingBox(case.p(*LOW), case.p(*HIGH))).ToBrep()
    add(POLYGONS, box, "box")
    base = curve(case, [(LOW[0] + 30, LOW[1], LOW[2]), (HIGH[0] + 30, LOW[1], LOW[2]),
                        (HIGH[0] + 30, HIGH[1], LOW[2]), (LOW[0] + 30, HIGH[1], LOW[2]),
                        (LOW[0] + 30, LOW[1], LOW[2])])
    solid = rg.Extrusion.Create(base, (HIGH[2] - LOW[2]) / case.rhino_metres, True)
    expect(solid is not None, "extrusion")
    ctx["extrusion_box"] = solid.GetBoundingBox(True)
    add(POLYGONS, solid, "extrusion")
    mesh = rg.Mesh()
    for q in MESH:
        mesh.Vertices.Add(case.p(*q))
    mesh.Faces.AddFace(0, 1, 2)
    mesh.Faces.AddFace(0, 2, 3)
    mesh.Normals.ComputeNormals()
    add(POLYGONS, mesh, "mesh")
    cloud = rg.PointCloud()
    for q in CLOUD:
        cloud.Add(case.p(*q))
    add(POINTS, cloud, "cloud")
    add(POINTS, rg.TextDot("dot", case.p(*A[:2], A[2] + 1.0000007)), "dot")
    entity = rg.TextEntity()
    entity.Plane = rg.Plane(case.p(60.0000033, 70.0000044, 2.0000055), rg.Vector3d.ZAxis)
    entity.PlainText = "label"
    add(POINTS, entity, "text")
    member = rg.Point(rg.Point3d(0, 0, 0))
    members = List[rg.GeometryBase]()
    members.Add(member)
    member_attributes = List[Rhino.DocObjects.ObjectAttributes]()
    member_attributes.Add(Rhino.DocObjects.ObjectAttributes())
    index = doc().InstanceDefinitions.Add(f"acc-{time.time_ns()}", "", rg.Point3d.Origin, members,
                                          member_attributes)
    expect(index >= 0, "block definition")
    where = case.p(150.0000066, -250.0000077, 17.0000088)
    xform = rg.Transform.Translation(where.X, where.Y, where.Z)
    placed = doc().Objects.AddInstanceObject(index, xform, attributes_on(POINTS, name="block"))
    expect(str(placed) != "00000000-0000-0000-0000-000000000000", "instance")
    points = List[rg.Point3d]()
    for q in LEADER:
        points.Add(case.p(*q))
    style = doc().DimStyles.Current
    lead_plane = rg.Plane(case.p(*LEADER[0]), rg.Vector3d.ZAxis)
    leader = rg.Leader.Create("note", lead_plane, style, points.ToArray())
    expect(leader is not None, "leader")
    add(LINES, leader, "leader")
    dim_plane = rg.Plane(case.p(*DIMENSION[0]), rg.Vector3d.ZAxis)
    span = (DIMENSION[1][0] - DIMENSION[0][0]) / case.rhino_metres
    dimension = rg.LinearDimension(dim_plane, rg.Point2d(0, 0), rg.Point2d(span, 0),
                                   rg.Point2d(span / 2, 3 / case.rhino_metres))
    add(POINTS, dimension, "dimension")
    outline = curve(case, OUTER + OUTER[:1])
    outline.Translate(rg.Vector3d(0, -case.model((0, 200, 0))[1], 0))
    hatches = rg.Hatch.Create(outline, 0, 0.0, 1.0, doc().ModelAbsoluteTolerance)
    expect(hatches is not None and len(hatches) == 1, "hatch")
    add(POLYGONS, hatches[0], "hatch")
    subd_mesh = rg.Mesh.CreateFromBox(rg.BoundingBox(case.p(1000, 1000, 10), case.p(1020, 1016, 22)), 1, 1, 1)
    subd = rg.SubD.CreateFromMesh(subd_mesh)
    expect(subd is not None, "subd")
    add(POLYGONS, subd, "subd")


NAMES = ["point", "line", "polyline", "holed", "warped", "circle", "box", "extrusion", "mesh", "cloud", "dot",
         "text", "block", "leader", "dimension", "hatch", "subd"]


def inside(case, label, found, corners):
    """Every vertex lies on or inside the box with these corners."""
    low = case.map(tuple(min(c[i] for c in corners) for i in range(3)))
    high = case.map(tuple(max(c[i] for c in corners) for i in range(3)))
    slack = (MESHED / case.map_metres, MESHED / case.map_metres, MESHED / case.height_metres)
    for v in found:
        expect(all(low[i] - slack[i] <= v[i] <= high[i] + slack[i] for i in range(3)),
               f"{case.name} {label}: stray vertex {v}")


def check_file(case):
    def get(name):
        return stored(name)[1]

    case.match("point", get("point"), [A], EXACT)
    case.match("line", get("line"), LINE, EXACT)
    case.match("polyline", get("polyline"), POLY, EXACT)
    case.match("polygon with hole", get("holed"), OUTER + HOLE, EXACT)
    case.match("non-planar polygon", get("warped"), WARPED, EXACT)
    around = get("circle")
    centre = case.map(CENTRE)
    radial = max(abs(math.hypot(v[0] - centre[0], v[1] - centre[1]) * case.map_metres - RADIUS) for v in around)
    height = max(abs(v[2] - centre[2]) * case.height_metres for v in around)
    case.worst["circle"] = (float(f"{radial:.2e}"), float(f"{height:.2e}"))
    # a true arc now: its five defining points lie on the circle, and nothing was approximated
    expect(len(around) == 5 and radial < EXACT and height < EXACT, f"circle {len(around)} {radial} {height}")
    expect(stored("circle")[2] is None, "a level circle needs no display copy")
    # a display mesh may add vertices between the corners: all of them must be on the solid
    shifted = [(x + 30, y, z) for x, y, z in BOX]
    for label, name, corners in (("solid corners", "box", BOX), ("extrusion corners", "extrusion", shifted)):
        case.match(label, get(name), corners, MESHED, exact_count=False)
        inside(case, label, get(name), corners)
    case.match("mesh vertices", get("mesh"), MESH, EXACT)
    case.match("point cloud", get("cloud"), CLOUD, EXACT)
    case.match("text dot", get("dot"), [(A[0], A[1], A[2] + 1.0000007)], EXACT)
    case.match("text", get("text"), [(60.0000033, 70.0000044, 2.0000055)], EXACT)
    case.match("block insertion", get("block"), [(150.0000066, -250.0000077, 17.0000088)], EXACT)
    case.match("leader", get("leader"), LEADER, EXACT)
    case.match("dimension", get("dimension"), DIMENSION[:1], EXACT)
    case.match("hatch", get("hatch"), [(x, y - 200, z) for x, y, z in OUTER], EXACT, exact_count=False)
    # a SubD's smooth surface lies inside its control box: check it did not land elsewhere
    low, high = case.map((1000, 1000, 10)), case.map((1020, 1016, 22))
    for v in get("subd"):
        expect(all(low[i] - 1e-6 <= v[i] <= high[i] + 1e-6 for i in range(3)), f"subd vertex {v}")
    middle = [(min(v[i] for v in get("subd")) + max(v[i] for v in get("subd"))) / 2 for i in range(3)]
    xy, z = case.distance(middle, case.map((1010, 1008, 16)))
    expect(xy < 0.05 and z < 0.05, f"subd centre off by {xy} {z}")


def check_reference(case):
    reference = stored("point")[3]
    horizontal = case.crs.split(":")[1]
    if case.vertical:
        expect(reference.IsCompound(), reference.ExportToWkt()[:200])
        expect(reference.GetAuthorityCode("PROJCS") == horizontal, reference.GetAuthorityCode("PROJCS"))
        expect(reference.GetAuthorityCode("VERT_CS") == case.vertical.split(":")[1],
               reference.GetAuthorityCode("VERT_CS"))
    else:
        expect(reference.GetAuthorityCode(None) == horizontal, reference.GetAuthorityCode(None))


def check_payloads(case):
    """Rhino-owned shapes are stored in full: rebuilt, they occupy exactly the same box."""
    from rhino_inside_qgis.rhino_adapter import native

    count = 0
    for name in ("box", "extrusion", "mesh", "cloud", "dot", "text", "leader", "dimension", "hatch",
                 "subd"):
        blob = stored(name)[2]
        expect(blob, f"{name} has no native payload")
        rebuilt = native.deserialize(blob, document=doc())
        original = one(name=name).Geometry
        a, b = rebuilt.GetBoundingBox(True), original.GetBoundingBox(True)
        if name in ("text", "leader", "dimension"):  # their boxes depend on drawn text
            continue
        off = max(a.Min.DistanceTo(b.Min), a.Max.DistanceTo(b.Max)) * case.rhino_metres
        expect(off < EXACT, f"{name} payload differs by {off} m")
        count += 1
    return count


def move(name, case, metres):
    import Rhino.Geometry as rg

    shift = rg.Vector3d(*case.model(metres))
    target = one(name=name)
    expect(str(doc().Objects.Transform(target.Id, rg.Transform.Translation(shift), True))
           != "00000000-0000-0000-0000-000000000000", f"move {name}")


def push():
    """Rhino to QGIS (the plugin calls this direction "pull")."""
    result = transfer("pull", True)
    ctx["pushed"] = str(result)[:900]
    commit_all()
    return result


def edits_of_ten_micrometres_arrive(case):
    for name in ("point", "line", "box", "mesh"):
        before = stored(name)[1]
        move(name, case, (1e-5, 0.0, 1e-5))
        plan = control().preview()
        expect(plan is not None and not plan.is_empty, f"{case.name}: a 10 µm move of {name} went unnoticed")
        push()
        after = stored(name)[1]
        dx = (min(v[0] for v in after) - min(v[0] for v in before)) * case.map_metres
        dz = (min(v[2] for v in after) - min(v[2] for v in before)) * case.height_metres
        expect(abs(dx - 1e-5) < 2e-6 and abs(dz - 1e-5) < 2e-6, f"{case.name} {name}: moved {dx} {dz}")
        move(name, case, (-1e-5, 0.0, -1e-5))
        push()
    settled(f"{case.name} after small edits")


def repeated_trips_do_not_drift(case):
    for _ in range(5):
        for name in ("point", "line", "holed", "mesh"):
            move(name, case, (123.4567891, -98.7654321, 3.2109876))
        push()
        for name in ("point", "line", "holed", "mesh"):
            move(name, case, (-123.4567891, 98.7654321, -3.2109876))
        push()
    case.match("point after 10 pushes", stored("point")[1], [A], EXACT)
    case.match("line after 10 pushes", stored("line")[1], LINE, EXACT)
    case.match("polygon after 10 pushes", stored("holed")[1], OUTER + HOLE, EXACT)
    case.match("mesh after 10 pushes", stored("mesh")[1], MESH, EXACT)


def from_qgis_to_rhino(case):
    """Coordinates typed in QGIS must arrive in Rhino at the same place."""
    wanted = {
        "q_point": [(-321.1234567, 654.7654321, 21.0000019)],
        "q_line": [(-400.0000013, 700.0000029, 1.0000031), (-350.5000043, 760.2500059, 2.2500061)],
        "q_polygon": [(-600.0000071, 800.0000083, 4.5000097), (-550.0000101, 800.0000113, 4.5000097),
                      (-550.0000127, 850.0000131, 4.5000097), (-600.0000149, 850.0000151, 4.5000097)],
    }
    tables = {"q_point": "rhino_points", "q_line": "rhino_lines", "q_polygon": "rhino_polygons"}

    def wkt(name):
        text = ["%.12f %.12f %.12f" % case.map(q) for q in wanted[name]]
        if name == "q_point":
            return f"PointZ({text[0]})"
        if name == "q_line":
            return f"LineStringZ({', '.join(text)})"
        return f"PolygonZ(({', '.join(text + text[:1])}))"

    for name, table in tables.items():
        item = layer(table)
        expect(item.isEditable() or item.startEditing(), table)
        new = QgsFeature(item.fields())
        shape = QgsGeometry.fromWkt(wkt(name))
        if item.wkbType() in (1004, 1005, 1006):  # multi layer types
            shape.convertToMultiType()
        new.setGeometry(shape)
        new["name"] = name
        expect(item.addFeature(new), f"add {name}")
    commit_all()
    transfer("push", True)
    commit_all()
    for name, positions in wanted.items():
        geometry = one(name=name).Geometry
        kind = geometry.GetType().Name
        if kind == "Point":
            found = [geometry.Location]
        elif kind == "LineCurve":
            found = [geometry.PointAtStart, geometry.PointAtEnd]
        elif kind == "PolylineCurve":
            found = [geometry.Point(i) for i in range(geometry.PointCount)]
        else:
            found = [v.Location for v in geometry.Vertices]
        worst = 0.0
        for position in positions:
            target = case.model(position)
            off = min(math.dist((f.X, f.Y, f.Z), target) for f in found) * case.rhino_metres
            worst = max(worst, off)
        case.worst[f"QGIS to Rhino {name}"] = float(f"{worst:.2e}")
        expect(worst < EXACT, f"{case.name} {name} ({kind}): {worst} m off")
    settled(f"{case.name} after pull")


def run_case(row):
    case = Case(row)
    start(case)
    draw(case)
    result = push()
    bad = [f"{i.code}: {i.message}" for i in problems(result)]
    expect(not [b for b in bad if not b.startswith("W_HEIGHTS")], str(bad))
    check_file(case)
    check_reference(case)
    rebuilt = check_payloads(case)
    settled(f"{case.name} first push")
    edits_of_ten_micrometres_arrive(case)
    repeated_trips_do_not_drift(case)
    from_qgis_to_rhino(case)
    control().close_link()
    expect(control().open_link(ctx["path"]), str(control().state.issues[-3:]))
    settled(f"{case.name} reopened")
    check_file(case)
    return {"payloads_rebuilt": rebuilt, "worst_error_metres (plan, height)": case.worst}


def millimetre_model_on_utm():
    return run_case(CASES[0])


def metre_model_far_north_with_origin_height():
    return run_case(CASES[1])


def foot_model_on_us_survey_feet_with_navd88_feet():
    return run_case(CASES[2])


def inch_model_with_heights_in_international_feet():
    return run_case(CASES[3])


def millimetre_model_with_feet_plan_and_metre_heights():
    return run_case(CASES[4])


def footprint_and_centre_displays_are_placed_exactly():
    import Rhino.Geometry as rg

    found = {}
    for mode, expected in (("footprint", [(x, y, LOW[2]) for x in (LOW[0], HIGH[0]) for y in (LOW[1], HIGH[1])]),
                           ("centroid", [tuple((LOW[i] + HIGH[i]) / 2 for i in range(3))])):
        case = Case(CASES[0])
        start(case, proxy_mode=mode)
        add(POLYGONS, rg.Box(rg.BoundingBox(case.p(*LOW), case.p(*HIGH))).ToBrep(), "box")
        push()
        case.match(mode, stored("box")[1], expected, MESHED, exact_count=mode == "centroid")
        settled(mode)
        found.update(case.worst)
    return found


def an_object_drawn_at_map_coordinates_is_reported():
    import Rhino.Geometry as rg

    case = Case(CASES[1])
    start(case)
    add(POINTS, rg.Point(rg.Point3d(612300.0, 4987600.0, 0.0)), "lost")
    result = push()
    expect("W_FAR_FROM_ORIGIN" in [i.code for i in list(result.issues) + list(control().state.issues)], str(result.issues))


def install():
    install_and_start()


run([install, millimetre_model_on_utm, metre_model_far_north_with_origin_height,
     foot_model_on_us_survey_feet_with_navd88_feet, inch_model_with_heights_in_international_feet,
     millimetre_model_with_feet_plan_and_metre_heights, footprint_and_centre_displays_are_placed_exactly,
     an_object_drawn_at_map_coordinates_is_reported])
