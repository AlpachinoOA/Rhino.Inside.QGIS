"""Host-free form of the editable (class A) geometry of docs/03-GEOMETRY.md.

``parts`` always has this shape: parts -> rings -> points.
A point part is one ring with one point; a line part is one ring; a polygon part
is its outer ring followed by its holes. Coordinates are map coordinates.

``arcs`` names vertices as (part, ring, index) that are the middle of a circular
arc: the vertex before and after it are the arc's ends, as in a QGIS CircularString.
Such arcs are level circles seen from above.
"""
import math
from dataclasses import dataclass
from typing import Tuple

from .transform import LinkFrame, Point

FAMILIES = ("point", "line", "polygon")
Ring = Tuple[Point, ...]


def _finite_points(ring) -> bool:
    finite = math.isfinite
    for point in ring:
        if len(point) != 3:
            return False
        x, y, z = point
        if not (finite(x) and finite(y) and finite(z)):
            return False
    return True


@dataclass(frozen=True)
class SimpleGeometry:
    family: str
    parts: Tuple[Tuple[Ring, ...], ...]
    multi: bool = False
    has_z: bool = True
    arcs: frozenset = frozenset()

    def __post_init__(self):
        problem = self.problem()
        if problem:
            raise ValueError(problem)

    def problem(self) -> str:
        if self.family not in FAMILIES:
            return f"unknown geometry family '{self.family}'"
        if not self.parts:
            return "geometry is empty"
        if len(self.parts) > 1 and not self.multi:
            return "several parts need multi=True"
        for part in self.parts:
            if not part or (self.family != "polygon" and len(part) != 1):
                return "invalid part structure"
            for ring in part:
                if not _finite_points(ring):
                    return "coordinates must be finite x, y, z"
                if self.family == "point" and len(ring) != 1:
                    return "a point part has exactly one point"
                if self.family == "line" and len(ring) < 2:
                    return "a line needs two points"
                if self.family == "polygon" and (len(ring) < 4 or ring[0] != ring[-1]):
                    return "a ring needs four points and must be closed"
        for part, ring, index in self.arcs:
            if self.family == "point" or not (0 <= part < len(self.parts) and 0 <= ring < len(self.parts[part])
                                              and 0 < index < len(self.parts[part][ring]) - 1):
                return "an arc needs a vertex before and after its middle"
            if (part, ring, index + 1) in self.arcs:
                return "two arc middles cannot follow each other"
        return ""

    def middles(self, part: int, ring: int) -> frozenset:
        """Indices of arc middles in one ring."""
        return frozenset(i for p, r, i in self.arcs if p == part and r == ring)

    def map_points(self, function) -> "SimpleGeometry":
        parts = tuple(tuple(tuple(function(p) for p in ring) for ring in part) for part in self.parts)
        return SimpleGeometry(self.family, parts, self.multi, self.has_z, self.arcs)

    def to_model(self, frame: LinkFrame) -> "SimpleGeometry":
        return self.map_points(frame.to_model)

    def to_map(self, frame: LinkFrame) -> "SimpleGeometry":
        return self.map_points(frame.to_map)
