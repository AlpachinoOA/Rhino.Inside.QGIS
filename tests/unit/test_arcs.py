import math
import random
import unittest

from rhino_inside_qgis.core.arcfit import arcify
from rhino_inside_qgis.core.geometry import SimpleGeometry
from rhino_inside_qgis.core.hashing import geometry_hash


def arc_points(cx, cy, radius, start, sweep, segments, z=0.0):
    return [(cx + radius * math.cos(start + sweep * i / segments),
             cy + radius * math.sin(start + sweep * i / segments), z) for i in range(segments + 1)]


def circle_through(a, m, b):
    d = 2 * ((m[0] - a[0]) * (b[1] - a[1]) - (m[1] - a[1]) * (b[0] - a[0]))
    ms = (m[0] - a[0]) ** 2 + (m[1] - a[1]) ** 2
    bs = (b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2
    ux = ((b[1] - a[1]) * ms - (m[1] - a[1]) * bs) / d
    uy = ((m[0] - a[0]) * bs - (b[0] - a[0]) * ms) / d
    return a[0] + ux, a[1] + uy, math.hypot(ux, uy)


def traced(fitted):
    """The fitted shape as many tiny segments, arcs included."""
    result, index = [], 0
    while index < len(fitted.points) - 1:
        a = fitted.points[index]
        if index + 1 in fitted.arcs:
            m, b = fitted.points[index + 1], fitted.points[index + 2]
            cx, cy, radius = circle_through(a, m, b)
            angles = [math.atan2(p[1] - cy, p[0] - cx) for p in (a, m, b)]
            first = (angles[1] - angles[0]) % (2 * math.pi)
            total = (angles[2] - angles[0]) % (2 * math.pi)
            if first > total:
                total -= 2 * math.pi
            result += [(cx + radius * math.cos(angles[0] + total * k / 600),
                        cy + radius * math.sin(angles[0] + total * k / 600)) for k in range(601)]
            index += 2
        else:
            result += [a[:2], fitted.points[index + 1][:2]]
            index += 1
    return result


def distance(point, line):
    best = float("inf")
    for a, b in zip(line, line[1:]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = dx * dx + dy * dy
        t = 0 if length == 0 else max(0, min(1, ((point[0] - a[0]) * dx + (point[1] - a[1]) * dy) / length))
        best = min(best, math.hypot(point[0] - a[0] - t * dx, point[1] - a[1] - t * dy))
    return best


def along(points, per_segment=12):
    for a, b in zip(points, points[1:]):
        for k in range(per_segment + 1):
            yield tuple(a[i] + (b[i] - a[i]) * k / per_segment for i in range(3))


class Arcify(unittest.TestCase):
    def check(self, points, tolerance):
        fitted = arcify(points, tolerance)
        self.assertEqual(fitted.points[0], tuple(map(float, points[0])))
        self.assertEqual(fitted.points[-1], tuple(map(float, points[-1])))
        self.assertLessEqual(fitted.deviation, tolerance)
        shape = traced(fitted)
        for point in along(points):  # the promise holds along whole segments, not only at vertices
            self.assertLessEqual(distance(point, shape), tolerance + 1e-4)
        return fitted

    def test_corners_are_never_rounded(self):
        square = [(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0), (0, 0, 0)]
        hexagon = arc_points(0, 0, 10, 0, 2 * math.pi, 6)
        for shape in (square, hexagon):
            fitted = arcify(shape, 0.01)
            self.assertEqual((fitted.arc_count, len(fitted.points)), (0, len(shape)))

    def test_line_fillet_line(self):
        points = ([(0, 0, 3), (5, 0, 3)] + arc_points(10, 5, 5, -math.pi / 2, math.pi / 2, 18, 3)
                  + [(15, 10, 3), (15, 15, 3)])
        # each chord of 5 degrees lies 4.8 mm inside its arc: a smaller limit must refuse
        self.assertEqual(arcify(points, 0.004).arc_count, 0)
        fitted = self.check(points, 0.006)
        self.assertEqual(fitted.arc_count, 1)
        self.assertEqual(len(fitted.points), 7)  # start, vertex, arc start, middle, end, two vertices
        middle = fitted.points[next(iter(fitted.arcs))]
        self.assertAlmostEqual(math.hypot(middle[0] - 10, middle[1] - 5), 5, places=6)

    def test_a_segmented_circle_becomes_two_arcs(self):
        fitted = self.check(arc_points(2, 3, 20, 0.3, 2 * math.pi, 72), 0.05)
        self.assertEqual((fitted.arc_count, len(fitted.points), sorted(fitted.arcs)), (1, 5, [1, 3]))

    def test_clockwise_and_noisy_at_map_coordinates(self):
        random.seed(4)
        points = [(x + random.uniform(-.001, .001), y + random.uniform(-.001, .001), z)
                  for x, y, z in arc_points(500000, 4500000, 30, 2.0, -1.8, 25)]
        self.assertGreaterEqual(self.check(points, 0.03).arc_count, 1)

    def test_a_slope_stays_segments(self):
        points = [(p[0], p[1], i * 0.5) for i, p in enumerate(arc_points(0, 0, 10, 0, 2, 12))]
        self.assertEqual(arcify(points, 0.01).arc_count, 0)

    def test_random_polylines_keep_the_promise(self):
        random.seed(11)
        for _ in range(25):
            points = [(0.0, 0.0, 0.0)]
            for _ in range(10):
                points.append((points[-1][0] + random.uniform(.5, 2), points[-1][1] + random.uniform(-1, 1), 0.0))
            self.check(points, random.choice((0.01, 0.1, 0.4)))


class ArcGeometry(unittest.TestCase):
    ARC = ((0, 0, 0), (1, 1, 0), (2, 0, 0))

    def test_an_arc_is_not_the_same_shape_as_its_chords(self):
        plain = SimpleGeometry("line", ((self.ARC,),))
        arc = SimpleGeometry("line", ((self.ARC,),), arcs=frozenset({(0, 0, 1)}))
        self.assertNotEqual(geometry_hash(plain), geometry_hash(arc))

    def test_a_curved_ring_may_be_listed_from_another_vertex(self):
        ring = [(0, 0, 0), (1, 1, 0), (2, 0, 0), (1, -2, 0), (0, 0, 0)]
        first = SimpleGeometry("polygon", ((tuple(ring),),), arcs=frozenset({(0, 0, 1)}))
        turned = ring[2:-1] + ring[:3]
        second = SimpleGeometry("polygon", ((tuple(turned),),), arcs=frozenset({(0, 0, 3)}))
        self.assertEqual(geometry_hash(first), geometry_hash(second))

    def test_arc_markers_are_checked(self):
        for bad in ({(0, 0, 0)}, {(0, 0, 2)}, {(1, 0, 1)}):
            with self.assertRaises(ValueError):
                SimpleGeometry("line", ((self.ARC,),), arcs=frozenset(bad))


if __name__ == "__main__":
    unittest.main()
