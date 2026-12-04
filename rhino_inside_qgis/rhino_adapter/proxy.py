"""Display shapes for class B objects. Proxies are derived data: lossy by design."""
import ctypes
import math

import Rhino.Geometry as rg
from System.Runtime.InteropServices import GCHandle, GCHandleType

from ..core.geometry import SimpleGeometry
from .geometry import Unsupported, _arc_points, _segments

MAX_FACES = 50_000
MAX_POINTS = 100_000
MAX_CURVE_POINTS = 100_000
# per copy of a block: models place thousands of copies, so each is kept light
BLOCK_FACES, BLOCK_PATHS, BLOCK_POINTS = 48, 100, 100
# (meshing preset, SubD density, curve chord tolerance as a fraction of the object's size)
QUALITY = {"draft": ("FastRenderMesh", 2, 0.01), "standard": ("Default", 3, 0.001),
           "fine": ("QualityRenderMesh", 4, 0.0002)}


class ProxyError(ValueError):
    pass


class Proxy:
    def __init__(self, geometry: SimpleGeometry, note: str = ""):
        self.geometry = geometry
        self.note = note  # non-empty when the proxy was reduced


def _xyz(frame, p):
    return frame.to_map((float(p.X), float(p.Y), float(p.Z)))


def _shape(family, parts, arcs=()):
    if not parts:
        raise ProxyError("no display shape could be made")
    return SimpleGeometry(family, tuple(parts), multi=len(parts) > 1, arcs=frozenset(arcs))


def _polyline(curve, chord):
    polyline_curve = curve.ToPolyline(0, 0, 0.15, 0, 0, chord, 0, 0, True)
    if polyline_curve is None:
        raise ProxyError("the curve could not be approximated")
    result = polyline_curve.TryGetPolyline()
    if not result[0]:
        raise ProxyError("the curve could not be approximated")
    return result[1]


def _off_chord(p, a, b):
    """Distance of the point ``p`` from the segment ``a``-``b`` (all coordinate triples)."""
    d = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
    length = d[0] * d[0] + d[1] * d[1] + d[2] * d[2]
    t = 0.0 if length == 0 else max(0.0, min(1.0, sum((p[i] - a[i]) * d[i] for i in range(3)) / length))
    return math.dist(p, (a[0] + t * d[0], a[1] + t * d[1], a[2] + t * d[2]))


def _adaptive(curve, limit):
    """Points of the curve such that it stays within ``limit`` of the chords between
    them, or None past MAX_CURVE_POINTS. Rhino's own conversion treats its tolerance
    as a target (measured 7 to 15 % over), which is not good enough for a stated figure."""
    def at(t):
        point = curve.PointAt(t)
        return (point.X, point.Y, point.Z)

    breaks = []
    for number in range(curve.SpanCount):
        span = curve.SpanDomain(number)
        breaks.extend(span.ParameterAt(k / 4) for k in range(4))
    breaks.append(curve.Domain.T1)
    result = [at(breaks[0])]
    for start, end in zip(breaks, breaks[1:]):
        waiting = [(start, end, at(end), 0)]
        t0, first = start, result[-1]
        while waiting:
            _, t1, last, depth = waiting.pop()
            samples = [(t0 + (t1 - t0) * k / 6, ) for k in range(1, 6)]
            inside = [at(t) for (t,) in samples]
            if depth < 40 and any(_off_chord(p, first, last) > limit for p in inside):
                waiting.append((None, t1, last, depth + 1))
                waiting.append((None, samples[2][0], inside[2], depth + 1))
                continue
            result.append(last)
            t0, first = t1, last
            if len(result) > MAX_CURVE_POINTS:
                return None
    return [rg.Point3d(*p) for p in result]


def _curve_points(curve, frame, quality, tolerance, accuracy=0.0, notes=None):
    """``accuracy``: the largest distance in model units between the chords and the
    curve; 0 uses a fraction of the curve's size given by the quality."""
    if accuracy > 0:
        limit = accuracy * 0.97  # a small margin for what lies between the samples
        polyline = _adaptive(curve, limit)
        while polyline is None:  # keep QGIS usable
            limit *= 4
            polyline = _adaptive(curve, limit)
            if notes is not None:
                notes.append("is coarser than asked: it would need more than 100,000 points")
    else:
        diagonal = curve.GetBoundingBox(True).Diagonal.Length
        polyline = _polyline(curve, max(tolerance, diagonal * QUALITY[quality][2]))
        if polyline.Count > MAX_CURVE_POINTS:
            polyline = _adaptive(curve, diagonal * QUALITY[quality][2] * 4) or polyline
    return tuple(_xyz(frame, p) for p in polyline)


def _mesh_of(geometry, quality):
    """(mesh, offset). Rhino may mesh in single precision, whose error grows with the
    coordinates, so solids are meshed around the origin; add ``offset`` to every vertex."""
    preset, density, _ = QUALITY[quality]
    if isinstance(geometry, rg.Mesh):
        return geometry, (0.0, 0.0, 0.0)
    centre = geometry.GetBoundingBox(True).Center
    geometry = geometry.Duplicate()
    if not geometry.Translate(rg.Vector3d(-centre.X, -centre.Y, -centre.Z)):
        raise ProxyError("Rhino could not mesh the object")
    mesh = rg.Mesh()
    if isinstance(geometry, rg.SubD):
        built = rg.Mesh.CreateFromSubD(geometry, density)
        pieces = [built] if built is not None else []
    else:
        brep = geometry.ToBrep() if isinstance(geometry, rg.Extrusion) else geometry
        pieces = rg.Mesh.CreateFromBrep(brep, getattr(rg.MeshingParameters, preset)) or []
    for piece in pieces:
        mesh.Append(piece)
    if mesh.Faces.Count == 0:
        raise ProxyError("Rhino could not mesh the object")
    return mesh, (centre.X, centre.Y, centre.Z)


def _numbers(array, kind, per_item):
    """The values of a .NET array of plain numbers (or of structs made of them), copied
    in one step. Reading them one by one crosses into .NET each time."""
    count = array.Length * per_item
    if not count:
        return []
    handle = GCHandle.Alloc(array, GCHandleType.Pinned)
    try:
        return (kind * count).from_address(handle.AddrOfPinnedObject().ToInt64())[:]
    finally:
        handle.Free()


def _flat(a, b, c, d) -> bool:
    """Whether the four corners of a quad lie in one plane, near enough."""
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
    length = math.sqrt(nx * nx + ny * ny + nz * nz)
    if length == 0:
        return False
    size = math.dist(a, c) or 1.0
    height = (d[0] - a[0]) * nx + (d[1] - a[1]) * ny + (d[2] - a[2]) * nz
    return abs(height) <= length * size * 1e-5


def _faces(mesh, frame, offset):
    """One polygon per face; a warped quad becomes two triangles."""
    # double-precision vertices; the flatness test uses them before the offset is added,
    # so that it works with small numbers
    flat = _numbers(mesh.Vertices.ToPoint3dArray(), ctypes.c_double, 3)
    corners = list(zip(flat[0::3], flat[1::3], flat[2::3]))
    indices = _numbers(mesh.Faces.ToIntArray(False), ctypes.c_int32, 1)  # four a face
    ox, oy, oz = offset
    placed = [None] * len(corners)  # each vertex is placed once, however many faces use it

    def at(index):
        found = placed[index]
        if found is None:
            x, y, z = corners[index]
            found = placed[index] = frame.to_map((x + ox, y + oy, z + oz))
        return found

    parts = []
    for start in range(0, len(indices), 4):
        a, b, c, d = indices[start:start + 4]
        if c == d:
            rings = ((a, b, c),)
        elif _flat(corners[a], corners[b], corners[c], corners[d]):
            rings = ((a, b, c, d),)
        else:
            rings = ((a, b, c), (a, c, d))
        for ring in rings:
            points = tuple(at(index) for index in ring)
            parts.append((points + (points[0],),))
    return parts


def _ring(loop, frame, quality, tolerance):
    """One boundary of a flat face as a closed ring, or None when it is too small."""
    curve = loop.To3dCurve()
    if curve is None:
        return None
    straight = curve.TryGetPolyline()
    if straight[0]:  # straight edges: exactly their corners
        points = [_xyz(frame, p) for p in straight[1]]
    else:
        points = list(_curve_points(curve, frame, quality, tolerance))
    ring = [p for n, p in enumerate(points) if n == 0 or p != points[n - 1]]
    if len(ring) > 1 and math.dist(ring[0], ring[-1]) < 1e-9:
        ring.pop()
    return tuple(ring) + (ring[0],) if len(ring) >= 3 else None


def _arc_ring(loop, frame, tolerance):
    """One boundary made only of straight edges and level arcs (a column top, a round hole), as
    (closed ring, positions of the arcs' middle points): the arcs stay arcs, exactly. None when
    the boundary is anything else, such as a tilted circle or a free-form edge."""
    curve = loop.To3dCurve()
    if curve is None:
        return None
    exact = max(float(tolerance), 1e-9)
    points, middles = [curve.PointAtStart], []
    try:
        for segment in _segments(curve):
            found = segment.TryGetPolyline()
            if found[0]:
                points.extend(list(found[1])[1:])
                continue
            fitted = segment.TryGetArc(rg.Arc.Unset, exact)
            if not fitted[0]:
                return None
            arc = rg.ArcCurve(fitted[1])
            if arc.PointAtStart.DistanceTo(segment.PointAtStart) > exact:
                arc.Reverse()
            along, inner = _arc_points(arc, exact)
            middles.extend(len(points) + i for i in inner)
            points.extend(along)
    except Unsupported:
        return None
    if not middles or len(points) < 4:
        return None
    ring = [_xyz(frame, p) for p in points]
    if math.dist(ring[0], ring[-1]) > 1e-6:
        return None
    ring[-1] = ring[0]  # closed exactly, not within noise
    return tuple(ring), middles


def _brep_parts(brep, frame, quality, tolerance):
    """A solid or surface face by face: a flat face is one polygon with its real edges
    and holes, and only curved faces are meshed. A building is then a handful of
    polygons; meshed as a whole it was hundreds, and QGIS redraws every one."""
    parts, arcs = [], set()
    for face in brep.Faces:
        if face.IsPlanar(tolerance):
            outer, holes, rounds = None, [], []
            for loop in face.Loops:
                kind = str(loop.LoopType)
                if kind not in ("Outer", "Inner"):
                    continue
                traced = _arc_ring(loop, frame, tolerance)
                ring, middles = traced if traced else (_ring(loop, frame, quality, tolerance), [])
                if kind == "Outer":
                    outer = ring
                    rounds.insert(0, middles)
                elif ring is not None:
                    holes.append(ring)
                    rounds.append(middles)
            if outer is not None:
                at = len(parts)
                arcs.update((at, r, m) for r, middles in enumerate(rounds[:1 + len(holes)]) for m in middles)
                parts.append((outer, *holes))
                continue
        piece = face.DuplicateFace(False)
        mesh, offset = _mesh_of(piece, quality)
        parts.extend(_faces(mesh, frame, offset))
        if len(parts) > MAX_FACES:
            break
    return parts, arcs


def _box_parts(geometry, frame):
    """The plan rectangle at the object's lowest height."""
    box = geometry.GetBoundingBox(True)
    low, high = box.Min, box.Max
    corners = [rg.Point3d(x, y, low.Z) for x, y in ((low.X, low.Y), (high.X, low.Y), (high.X, high.Y),
                                                    (low.X, high.Y))]
    points = tuple(_xyz(frame, p) for p in corners)
    return [(points + (points[0],),)]


def _footprint(mesh, frame, offset, lowest):
    """The plan outline, at the object's lowest height."""
    outlines = mesh.GetOutlines(rg.Plane.WorldXY) or []
    parts = []
    for outline in outlines:
        points = [frame.to_map((p.X + offset[0], p.Y + offset[1], lowest)) for p in outline]
        if len(points) >= 4:
            points = tuple(points[:-1])
            parts.append((points + (points[0],),))
    return parts


def _box_faces(points):
    """The six sides of the box around the points."""
    low = [min(p[i] for p in points) for i in range(3)]
    high = [max(p[i] for p in points) for i in range(3)]

    def ring(axis, value):
        a, b = [i for i in range(3) if i != axis]
        corners = []
        for u, v in ((low, low), (high, low), (high, high), (low, high)):
            corner = [0.0, 0.0, 0.0]
            corner[axis], corner[a], corner[b] = value, u[a], v[b]
            corners.append(tuple(corner))
        return corners + corners[:1]

    flat = [i for i in range(3) if high[i] - low[i] <= 0]
    if flat:
        return [ring(flat[0], low[flat[0]])]
    return [ring(axis, value) for axis in range(3) for value in (low[axis], high[axis])]


def _lighter(mesh, faces):
    """A mesh with about ``faces`` faces, or None."""
    copy = mesh.DuplicateMesh()
    try:
        copy.Faces.ConvertQuadsToTriangles()
        if copy.Reduce(faces, True, 5, False) and 0 < copy.Faces.Count <= faces * 2:
            return copy
    except Exception:  # Rhino cannot reduce every mesh: the box is shown instead
        pass
    return None


def _xyz3(p):
    return (float(p.X), float(p.Y), float(p.Z))


def _sampled(items, limit):
    step = max(1, -(-len(items) // limit))
    return items[::step]


def _mover(xform):
    m = [getattr(xform, f"M{row}{column}") for row in range(3) for column in range(4)]

    def move(p):
        x, y, z = p
        return (m[0] * x + m[1] * y + m[2] * z + m[3], m[4] * x + m[5] * y + m[6] * z + m[7],
                m[8] * x + m[9] * y + m[10] * z + m[11])

    return move


def _definition_shapes(definitions, document, identity, quality, depth=0):
    """What a block looks like, in its own coordinates: {"polygon": [rings],
    "line": [paths], "point": [points]}, each of (x, y, z)."""
    known = definitions.of(document, identity)
    if known.display is not None:
        return known.display
    shapes = {"polygon": [], "line": [], "point": []}
    combined = rg.Mesh()
    chord = QUALITY[quality][2]
    for obj in document.InstanceDefinitions.FindId(identity).GetObjects():
        shape = obj.Geometry
        if isinstance(shape, rg.InstanceReferenceGeometry):
            if depth < 16:
                child = _definition_shapes(definitions, document, shape.ParentIdefId, quality, depth + 1)
                move = _mover(shape.Xform)
                for kind in ("polygon", "line"):
                    shapes[kind].extend([move(p) for p in path] for path in child[kind])
                shapes["point"].extend(move(p) for p in child["point"])
        elif isinstance(shape, rg.Point):
            shapes["point"].append(_xyz3(shape.Location))
        elif isinstance(shape, rg.TextDot):
            shapes["point"].append(_xyz3(shape.Point))
        elif isinstance(shape, rg.PointCloud):
            shapes["point"].extend(_xyz3(p) for p in _sampled(list(shape.GetPoints()), BLOCK_POINTS))
        elif isinstance(shape, rg.Curve):
            limit = max(1e-9, shape.GetBoundingBox(True).Diagonal.Length * chord)
            try:
                shapes["line"].append([_xyz3(p) for p in _polyline(shape, limit)])
            except ProxyError:
                pass
        elif isinstance(shape, (rg.Brep, rg.Extrusion, rg.Mesh, rg.SubD)):
            try:
                mesh, offset = _mesh_of(shape, "draft")
            except ProxyError:
                box = shape.GetBoundingBox(True)
                shapes["polygon"].extend(_box_faces([_xyz3(box.Min), _xyz3(box.Max)]))
                continue
            piece = mesh.DuplicateMesh()
            if any(offset):
                piece.Translate(rg.Vector3d(*offset))
            combined.Append(piece)
        elif isinstance(shape, rg.Hatch):
            for curve in shape.Get3dCurves(True):
                limit = max(1e-9, curve.GetBoundingBox(True).Diagonal.Length * chord)
                ring = [_xyz3(p) for p in _polyline(curve, limit)]
                if len(ring) >= 4:
                    shapes["polygon"].append(ring[:-1] + ring[:1])
    if combined.Faces.Count:
        room = max(8, BLOCK_FACES - len(shapes["polygon"]))
        mesh = combined if combined.Faces.Count <= room else _lighter(combined, room)
        if mesh is None:
            box = combined.GetBoundingBox(True)
            shapes["polygon"].extend(_box_faces([_xyz3(box.Min), _xyz3(box.Max)]))
        else:
            vertices = mesh.Vertices
            corners = [_xyz3(vertices.Point3dAt(i)) for i in range(vertices.Count)]
            for face in mesh.Faces:
                if face.IsQuad:  # as two triangles, which are always flat
                    triples = ((face.A, face.B, face.C), (face.A, face.C, face.D))
                else:
                    triples = ((face.A, face.B, face.C),)
                for triple in triples:
                    ring = [corners[i] for i in triple]
                    shapes["polygon"].append(ring + ring[:1])
    if len(shapes["polygon"]) > BLOCK_FACES * 3:  # many nested parts
        shapes["polygon"] = _box_faces([p for ring in shapes["polygon"] for p in ring])
    shapes["line"] = _sampled(shapes["line"], BLOCK_PATHS)
    shapes["point"] = _sampled(shapes["point"], BLOCK_POINTS)
    known.display = shapes
    return shapes


def block_proxy(definitions, document, geometry, frame, mode="surface", quality="standard", allowed=None) -> Proxy:
    """One copy of a block, showing what is inside it. ``allowed`` limits the families
    (a link made for single points keeps showing a block as its insertion point)."""
    origin = rg.Point3d(0, 0, 0)
    origin.Transform(geometry.Xform)
    insertion = Proxy(_shape("point", [((_xyz(frame, origin),),)]))
    if mode == "centroid":
        return insertion
    shapes = _definition_shapes(definitions, document, geometry.ParentIdefId, quality)
    kind = next((k for k in ("polygon", "line", "point") if shapes[k]), None)
    if kind is None or (allowed and kind not in allowed):
        return insertion
    move = _mover(geometry.Xform)

    def placed(p):
        return frame.to_map(move(p))

    if kind == "polygon" and mode == "footprint":
        points = [move(p) for ring in shapes[kind] for p in ring]
        low = min(p[2] for p in points)
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        ring = tuple(frame.to_map((x, y, low)) for x, y in ((min(xs), min(ys)), (max(xs), min(ys)),
                                                            (max(xs), max(ys)), (min(xs), max(ys))))
        return Proxy(_shape("polygon", [(ring + ring[:1],)]))
    if kind == "point":
        return Proxy(_shape("point", [((placed(p),),) for p in shapes[kind]]))
    return Proxy(_shape(kind, [(tuple(placed(p) for p in path),) for path in shapes[kind]]))


def make_proxy(geometry, frame, tolerance, mode="surface", quality="standard", accuracy=0.0) -> Proxy:
    if isinstance(geometry, rg.Point):
        return Proxy(_shape("point", [((_xyz(frame, geometry.Location),),)]))
    if isinstance(geometry, rg.TextDot):
        return Proxy(_shape("point", [((_xyz(frame, geometry.Point),),)]))
    if isinstance(geometry, rg.InstanceReferenceGeometry):
        origin = rg.Point3d(0, 0, 0)
        origin.Transform(geometry.Xform)
        return Proxy(_shape("point", [((_xyz(frame, origin),),)]))
    if isinstance(geometry, rg.Leader):
        points = tuple(_xyz(frame, p) for p in geometry.Points3D)
        if len(points) >= 2:
            return Proxy(_shape("line", [(points,)]))
        return Proxy(_shape("point", [((_xyz(frame, geometry.Plane.Origin),),)]))
    if isinstance(geometry, (rg.LinearDimension, rg.AngularDimension, rg.RadialDimension)):
        defining = geometry.Get3dPoints()  # (found, first point, ...)
        point = defining[1] if isinstance(defining, tuple) and defining[0] else geometry.Plane.Origin
        return Proxy(_shape("point", [((_xyz(frame, point),),)]))
    if isinstance(geometry, rg.TextEntity):
        return Proxy(_shape("point", [((_xyz(frame, geometry.Plane.Origin),),)]))
    if isinstance(geometry, rg.PointCloud):
        step = max(1, -(-geometry.Count // MAX_POINTS))
        points = geometry.GetPoints()
        parts = [((_xyz(frame, points[i]),),) for i in range(0, geometry.Count, step)]
        return Proxy(_shape("point", parts), f"shows every {step}th point" if step > 1 else "")
    if mode == "centroid" and isinstance(geometry, (rg.Brep, rg.Extrusion, rg.Mesh, rg.SubD, rg.Hatch)):
        # for very heavy objects: one point at the middle of the bounding box
        return Proxy(_shape("point", [((_xyz(frame, geometry.GetBoundingBox(True).Center),),)]))
    if isinstance(geometry, rg.Curve):
        notes = []
        points = _curve_points(geometry, frame, quality, tolerance, accuracy, notes)
        return Proxy(_shape("line", [(points,)]), notes[0] if notes else "")
    if isinstance(geometry, rg.Hatch):
        rings = []
        for curve in geometry.Get3dCurves(True):
            points = _curve_points(curve, frame, quality, tolerance, accuracy)
            rings.append((points[:-1] + (points[0],),))
        return Proxy(_shape("polygon", [r for r in rings if len(r[0]) >= 4]))
    if mode == "surface" and isinstance(geometry, (rg.Brep, rg.Extrusion)):
        brep = geometry.ToBrep() if isinstance(geometry, rg.Extrusion) else geometry
        try:
            parts, arcs = _brep_parts(brep, frame, quality, tolerance) if brep is not None else ([], ())
        except ProxyError:
            parts, arcs = [], ()  # the whole object is tried as one mesh below
        if parts and len(parts) <= MAX_FACES:
            return Proxy(_shape("polygon", parts, arcs))
    try:
        mesh, offset = _mesh_of(geometry, quality)
    except ProxyError:
        return Proxy(_shape("polygon", _box_parts(geometry, frame)), "shown as its bounding rectangle")
    if mode == "footprint":
        parts = _footprint(mesh, frame, offset, geometry.GetBoundingBox(True).Min.Z)
        if parts:
            return Proxy(_shape("polygon", parts))
    elif mesh.Faces.Count <= MAX_FACES:
        return Proxy(_shape("polygon", _faces(mesh, frame, offset)))
    return Proxy(_shape("polygon", _box_parts(geometry, frame)), "too detailed: shown as its bounding rectangle")
