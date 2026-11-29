"""RhinoCommon geometry <-> SimpleGeometry (class A only; the rest arrives in M5).

A planar polygon is one planar Brep face. A non-planar polygon, which must not be
given an invented surface, is its closed boundary polylines with ring numbers.
"""
from typing import NamedTuple, Optional

import Rhino.Geometry as rg
from System.Collections.Generic import List

from ..core.geometry import SimpleGeometry

UNSUPPORTED = "unsupported"


class Unsupported(ValueError):
    pass


class Piece(NamedTuple):
    geometry: object
    part: int
    ring: Optional[int]  # None for a piece that needs no ring bookkeeping


def _level(points, tolerance):
    heights = [p.Z for p in points]
    return max(heights) - min(heights) <= tolerance


def _same_circle(a, b, tolerance):
    return a.Center.DistanceTo(b.Center) <= tolerance and abs(a.Radius - b.Radius) <= tolerance


def _arc_curve(ring, middles, frame, tolerance):
    """The Rhino curve of a ring with arcs: an arc, a circle or a polycurve."""
    points = [rg.Point3d(*frame.to_model(p)) for p in ring]
    segments, run, index = [], [points[0]], 0

    def close_run():
        if len(run) == 2:
            segments.append(rg.LineCurve(run[0], run[1]))
        elif len(run) > 2:
            items = List[rg.Point3d]()
            for point in run:
                items.Add(point)
            segments.append(rg.PolylineCurve(items))

    while index < len(points) - 1:
        if index + 1 in middles:
            three = points[index:index + 3]
            if not _level(three, tolerance):
                raise Unsupported("an arc whose points have different heights cannot be built as in QGIS")
            arc = rg.Arc(three[0], three[1], three[2])
            if not arc.IsValid:
                raise Unsupported("an arc whose three points are in line")
            close_run()
            segments.append(rg.ArcCurve(arc))
            index += 2
            run = [points[index]]
        else:
            run.append(points[index + 1])
            index += 1
    close_run()
    if len(segments) == 2 and all(isinstance(s, rg.ArcCurve) for s in segments) \
            and points[0].DistanceTo(points[-1]) <= tolerance \
            and _same_circle(segments[0].Arc, segments[1].Arc, tolerance):
        # two halves of one circle: keep it a circle, starting where QGIS starts it
        centre = segments[0].Arc.Center
        x = points[0] - centre
        y = segments[0].PointAtNormalizedLength(0.5) - centre
        normal = rg.Vector3d.CrossProduct(x, y)
        across = rg.Vector3d.CrossProduct(normal, x)
        return rg.ArcCurve(rg.Circle(rg.Plane(centre, x, across), segments[0].Arc.Radius))
    if len(segments) == 1:
        return segments[0]
    joined = rg.PolyCurve()
    for segment in segments:
        if not joined.Append(segment):
            raise Unsupported("the pieces of a curve do not join")
    return joined


def _curve_of(shape, number, position, frame, tolerance, line):
    middles = shape.middles(number, position) if shape.arcs else None
    ring = shape.parts[number][position]
    if middles:
        return _arc_curve(ring, middles, frame, tolerance)
    return _line_curve(ring, frame) if line else _polyline_curve(ring, frame)


def outline_curve(shape, frame, tolerance):
    """The outline of a polygon without holes or further parts, as a closed curve."""
    if shape.family != "polygon" or len(shape.parts) != 1 or len(shape.parts[0]) != 1:
        return None
    curve = _curve_of(shape, 0, 0, frame, tolerance, False)
    if not curve.IsValid:
        raise Unsupported("a polygon ring is shorter than Rhino's tolerance")
    return curve


def _polyline_curve(ring, frame):
    points = List[rg.Point3d]()
    for point in ring:
        points.Add(rg.Point3d(*frame.to_model(point)))
    return rg.PolylineCurve(points)


def _line_curve(points, frame):
    """Two points are a line; more are a polyline, so that each keeps its Rhino type."""
    if len(points) == 2:
        return rg.LineCurve(rg.Point3d(*frame.to_model(points[0])), rg.Point3d(*frame.to_model(points[1])))
    return _polyline_curve(points, frame)


def _planar_brep(curves, tolerance):
    """One Brep with exactly the given outline and holes, or None."""
    if not all(c.IsPlanar(tolerance) for c in curves):
        return None
    inputs = List[rg.Curve]()
    for curve in curves:
        inputs.Add(curve)
    breps = rg.Brep.CreatePlanarBreps(inputs, tolerance)
    if breps is None or len(breps) != 1:
        return None
    brep = breps[0]
    if brep.Faces.Count != 1 or brep.Faces[0].Loops.Count != len(curves):
        return None
    return brep


def build_pieces(shape: SimpleGeometry, frame, tolerance):
    count = len(shape.parts)
    pieces = []
    for index, part in enumerate(shape.parts):
        single_ring = None if count == 1 else 0
        if shape.family == "point":
            pieces.append(Piece(rg.Point(rg.Point3d(*frame.to_model(part[0][0]))), index, single_ring))
        elif shape.family == "line":
            pieces.append(Piece(_curve_of(shape, index, 0, frame, tolerance, True), index, single_ring))
        else:
            curves = [_curve_of(shape, index, position, frame, tolerance, False) for position in range(len(part))]
            if not all(c.IsValid for c in curves):
                raise Unsupported("a polygon ring is shorter than Rhino's tolerance")
            brep = _planar_brep(curves, tolerance)
            if brep is not None:
                pieces.append(Piece(brep, index, single_ring))
            else:
                pieces.extend(Piece(curve, index, number) for number, curve in enumerate(curves))
    for piece in pieces:
        if not piece.geometry.IsValid:
            raise Unsupported("the geometry is degenerate in Rhino (check for zero-length segments)")
    return pieces


def _arc_points(arc_curve, exact):
    """[points after the start], indices of middles within them: for a level arc or circle."""
    arc = arc_curve.Arc
    normal = arc.Plane.ZAxis
    ends = [arc_curve.PointAtStart, arc_curve.PointAt(arc_curve.Domain.Mid), arc_curve.PointAtEnd]
    if abs(normal.X) > 1e-9 or abs(normal.Y) > 1e-9 or not _level(ends, exact):
        raise Unsupported("a tilted arc: seen from above it is not a circle")
    if arc_curve.IsClosed:  # a circle: two arcs, so that each has a middle
        at = [arc_curve.PointAtNormalizedLength(f) for f in (0.25, 0.5, 0.75)]
        return at + [arc_curve.PointAtStart], (0, 2)
    return ends[1:], (0,)


def _segments(curve):
    if isinstance(curve, rg.PolyCurve):
        for number in range(curve.SegmentCount):
            yield from _segments(curve.SegmentCurve(number))
    else:
        yield curve


def _traced(curve, exact, arcs_allowed):
    """(model points, indices of arc middles) of a line, polyline, arc or a curve made
    of those. ``exact`` is the largest height difference of a level arc."""
    result = curve.TryGetPolyline()
    if result[0] and not (arcs_allowed and isinstance(curve, rg.PolyCurve)):
        return list(result[1]), []
    if not arcs_allowed or not isinstance(curve, (rg.ArcCurve, rg.PolyCurve)):
        raise Unsupported("a curve that is not a line or polyline")
    points, middles = [curve.PointAtStart], []
    for segment in _segments(curve):
        if isinstance(segment, rg.ArcCurve):
            found, inner = _arc_points(segment, exact)
            middles.extend(len(points) + i for i in inner)
            points.extend(found)
        elif isinstance(segment, (rg.LineCurve, rg.PolylineCurve)):
            ok, polyline = segment.TryGetPolyline()[:2]
            points.extend(list(polyline)[1:])
        else:
            raise Unsupported("a curve with a piece that is not a line or an arc")
    if not middles:
        raise Unsupported("a joined curve without arcs keeps its Rhino form")
    return points, middles


def _closed(ring):
    # exact closure: end points may differ by floating noise
    return ring[:-1] + (ring[0],)


def _edge_arc(edge, reversed_, exact):
    """[points after the edge's start], middles: for an edge that is exactly an arc."""
    curve = edge.DuplicateCurve()
    if reversed_:
        curve.Reverse()
    found = curve.TryGetArc(rg.Arc.Unset, exact)  # (found, arc)
    if not found[0]:
        raise Unsupported("a face with curved or singular edges")
    arc_curve = rg.ArcCurve(found[1])
    if arc_curve.PointAtStart.DistanceTo(curve.PointAtStart) > exact:
        arc_curve.Reverse()
    return _arc_points(arc_curve, exact)


def _brep_rings(brep, frame, tolerance, exact=0.0, arcs_allowed=False):
    """(rings, [(ring number, middle index)]) of one flat face."""
    if brep.Faces.Count != 1 or not brep.Faces[0].IsPlanar(tolerance):
        raise Unsupported("a surface or polysurface that is not one flat face")
    outer, holes = None, []
    for loop in brep.Faces[0].Loops:
        points, middles = [], []
        for trim in loop.Trims:
            edge = trim.Edge
            if edge is None:
                raise Unsupported("a face with curved or singular edges")
            start = edge.PointAtEnd if trim.IsReversed() else edge.PointAtStart
            points.append(start)
            if not edge.IsLinear(tolerance):
                if not arcs_allowed:
                    raise Unsupported("a face with curved or singular edges")
                found, inner = _edge_arc(edge, trim.IsReversed(), exact)
                middles.extend(len(points) + i for i in inner)
                points.extend(found[:-1])  # the end is the next edge's start
        mapped = [frame.to_map((p.X, p.Y, p.Z)) for p in points]
        ring = (tuple(mapped) + (mapped[0],), middles)
        if loop.LoopType == rg.BrepLoopType.Outer:
            outer = ring
        elif loop.LoopType == rg.BrepLoopType.Inner:
            holes.append(ring)
    if outer is None:
        raise Unsupported("a face without an outline")
    found = [outer] + holes
    return (tuple(ring for ring, _ in found),
            [(number, i) for number, (_, middles) in enumerate(found) for i in middles])


def read_pieces(entries, frame, tolerance, polygon_layer=False, arcs=False, exact=0.0) -> SimpleGeometry:
    """``entries`` are (geometry, part, ring), sorted by part and ring. On a linked
    polygon layer a closed polyline is a polygon outline or hole; elsewhere it is a line.
    ``arcs``: level arcs stay arcs; ``exact`` is how closely they must be level circles."""
    families, parts, middles = set(), [], {}  # middles: part -> [(ring, index)]
    rings = {}  # part -> boundary rings of a non-planar polygon
    for geometry, part, ring in entries:
        if isinstance(geometry, rg.Point):
            location = geometry.Location
            families.add("point")
            parts.append((part, ((frame.to_map((location.X, location.Y, location.Z)),),)))
        elif isinstance(geometry, rg.Extrusion):
            raise Unsupported("an extrusion")
        elif isinstance(geometry, rg.Brep):
            families.add("polygon")
            found, inner = _brep_rings(geometry, frame, tolerance, exact, arcs)
            parts.append((part, found))
            middles.setdefault(part, []).extend(inner)
        elif isinstance(geometry, rg.Curve):
            traced, inner = _traced(geometry, exact, arcs)
            points = tuple(frame.to_map((p.X, p.Y, p.Z)) for p in traced)
            if polygon_layer and geometry.IsClosed and len(points) >= 4:
                families.add("polygon")
                middles.setdefault(part, []).extend((len(rings.get(part, ())), i) for i in inner)
                rings.setdefault(part, []).append(_closed(points))
            else:
                families.add("line")
                parts.append((part, (points,)))
                middles.setdefault(part, []).extend((0, i) for i in inner)
        else:
            raise Unsupported(f"{geometry.GetType().Name} objects")
    parts.extend((part, tuple(found)) for part, found in rings.items())
    if len(families) != 1:
        raise Unsupported("pieces of different kinds")
    parts.sort(key=lambda item: item[0])
    ordered = tuple(shape for _, shape in parts)
    marked = frozenset((position, ring, i) for position, (part, _) in enumerate(parts)
                       for ring, i in middles.get(part, ()))
    try:
        return SimpleGeometry(families.pop(), ordered, multi=len(ordered) > 1, arcs=marked)
    except ValueError as error:
        raise Unsupported(str(error))
