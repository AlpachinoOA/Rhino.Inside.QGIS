"""Replaces runs of polyline segments by circular arcs, within a stated tolerance
("arcify", docs/03-GEOMETRY.md, Arcs).

An arc is accepted only when the whole polyline run, not just its vertices, stays
within the tolerance of the arc, so a square never becomes a circle. Arc ends are
original vertices; straight parts keep every vertex. Arcs are horizontal circles
seen from above, the only kind QGIS can store, so a run must be level.
"""
import math
from typing import NamedTuple

MIN_SEGMENTS = 3  # any three points lie on some circle: that proves nothing
MAX_SEGMENT_ANGLE = 35.0  # degrees of arc that one original segment may stand for


class Fitted(NamedTuple):
    points: tuple  # the new vertices
    arcs: frozenset  # indices in points that are the middle of an arc
    deviation: float  # largest distance between the old polyline and the new shape
    arc_count: int


class _Circle(NamedTuple):
    cx: float
    cy: float
    radius: float


def _circle(a, b, c):
    """Through three points in plan, or None when they are in line."""
    bx, by, cx, cy = b[0] - a[0], b[1] - a[1], c[0] - a[0], c[1] - a[1]
    d = 2 * (bx * cy - by * cx)
    if abs(d) <= 1e-12 * (math.hypot(bx, by) * math.hypot(cx, cy) or 1.0):
        return None
    ux = (cy * (bx * bx + by * by) - by * (cx * cx + cy * cy)) / d
    uy = (bx * (cx * cx + cy * cy) - cx * (bx * bx + by * by)) / d
    return _Circle(a[0] + ux, a[1] + uy, math.hypot(ux, uy))


def _segment_distance(px, py, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = dx * dx + dy * dy
    t = 0.0 if length == 0 else max(0.0, min(1.0, ((px - a[0]) * dx + (py - a[1]) * dy) / length))
    return math.hypot(px - a[0] - t * dx, py - a[1] - t * dy)


def _fit(run, tolerance, z_tolerance, max_angle):
    """(circle, signed sweep in radians, deviation) when the run is one arc, else None."""
    heights = [p[2] for p in run]
    if max(heights) - min(heights) > z_tolerance:
        return None
    closed = math.dist(run[0][:2], run[-1][:2]) <= tolerance
    third = len(run) // 3
    circle = _circle(run[0], run[third], run[2 * third]) if closed else \
        _circle(run[0], run[len(run) // 2], run[-1])
    if circle is None or circle.radius <= tolerance:
        return None
    sweep, direction, worst = 0.0, 0, 0.0
    for a, b in zip(run, run[1:]):
        first = math.atan2(a[1] - circle.cy, a[0] - circle.cx)
        second = math.atan2(b[1] - circle.cy, b[0] - circle.cx)
        step = (second - first + math.pi) % (2 * math.pi) - math.pi
        if step == 0 or abs(step) > math.radians(max_angle) + 1e-9:
            return None
        turn = 1 if step > 0 else -1
        if direction and turn != direction:
            return None
        direction = turn
        sweep += step
        # every point of a segment lies between its nearest and farthest distance from the centre
        outer = max(math.hypot(p[0] - circle.cx, p[1] - circle.cy) for p in (a, b)) - circle.radius
        inner = circle.radius - _segment_distance(circle.cx, circle.cy, a, b)
        worst = max(worst, outer, inner)
        if worst > tolerance:
            return None
    if abs(sweep) > 2 * math.pi + 1e-6:
        return None
    return circle, sweep, worst


def _on(circle, angle, z):
    return (circle.cx + circle.radius * math.cos(angle), circle.cy + circle.radius * math.sin(angle), z)


def arcify(points, tolerance, z_tolerance=None, max_angle=MAX_SEGMENT_ANGLE, min_segments=MIN_SEGMENTS) -> Fitted:
    """``points``: (x, y, z) of an open or closed polyline, in units of ``tolerance``."""
    if not tolerance > 0:
        raise ValueError("the tolerance must be positive")
    z_tolerance = tolerance if z_tolerance is None else z_tolerance
    points = [tuple(float(v) for v in p) for p in points]
    result, arcs, worst, count = [points[0]], set(), 0.0, 0
    start = 0
    while start < len(points) - 1:
        best = None
        end = start + min_segments
        while end < len(points):
            found = _fit(points[start:end + 1], tolerance, z_tolerance, max_angle)
            if found is None:
                break
            best = (end, found)
            end += 1
        if best is None:
            result.append(points[start + 1])
            start += 1
            continue
        end, (circle, sweep, deviation) = best
        first = math.atan2(points[start][1] - circle.cy, points[start][0] - circle.cx)
        z = (points[start][2] + points[end][2]) / 2
        full = abs(abs(sweep) - 2 * math.pi) < 1e-6 and math.dist(points[start], points[end]) <= tolerance
        if full:  # a circle is two arcs, so that each has a middle
            for fraction, is_middle in ((0.25, True), (0.5, False), (0.75, True)):
                if is_middle:
                    arcs.add(len(result))
                result.append(_on(circle, first + sweep * fraction, z))
        else:
            arcs.add(len(result))
            result.append(_on(circle, first + sweep / 2, z))
        result.append(points[end])
        worst, count = max(worst, deviation), count + 1
        start = end
    return Fitted(tuple(result), frozenset(arcs), worst, count)
