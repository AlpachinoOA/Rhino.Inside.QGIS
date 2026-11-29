"""Map coordinates <-> link-local Rhino coordinates (docs/05-SYNC.md, Coordinates).

Heights have their own unit: a vertical coordinate system (or the user) says what
Z is measured in, which need not be the unit of the horizontal coordinates.
"""
import math
from dataclasses import dataclass
from typing import Optional, Tuple

Point = Tuple[float, float, float]


@dataclass(frozen=True)
class LinkFrame:
    """rhino = turn(map - origin, -rotation) * scale. ``origin`` is the map position of
    Rhino's 0,0,0 and ``rotation`` the angle in degrees, counter-clockwise, by which
    the model is turned when placed on the map. ``unit_scale`` is Rhino units per
    horizontal map unit and ``z_scale`` Rhino units per height unit (default: the same)."""

    origin: Point = (0.0, 0.0, 0.0)
    unit_scale: float = 1.0
    z_scale: Optional[float] = None
    rotation: float = 0.0

    def __post_init__(self):
        if not math.isfinite(self.rotation):
            raise ValueError("rotation must be a number")
        if self.z_scale is None:
            object.__setattr__(self, "z_scale", self.unit_scale)
        for value in (self.unit_scale, self.z_scale):
            if not (math.isfinite(value) and value > 0):
                raise ValueError("unit scales must be positive finite numbers")
        if len(self.origin) != 3 or not all(math.isfinite(v) for v in self.origin):
            raise ValueError("origin must be three finite numbers")

    @property
    def scales(self) -> Point:
        return (self.unit_scale, self.unit_scale, self.z_scale)

    def to_model(self, point: Point) -> Point:
        x, y, z = (value - base for value, base in zip(point, self.origin))
        if self.rotation:
            x, y = turn(x, y, -self.rotation)
        return (x * self.unit_scale, y * self.unit_scale, z * self.z_scale)

    def to_map(self, point: Point) -> Point:
        x, y, z = point
        x, y, z = x / self.unit_scale, y / self.unit_scale, z / self.z_scale
        if self.rotation:  # turned while still small, so that no precision is lost
            x, y = turn(x, y, self.rotation)
        east, north, up = self.origin
        return (x + east, y + north, z + up)


def turn(x: float, y: float, degrees: float):
    """Counter-clockwise rotation about the origin; exact for quarter turns."""
    quarter = degrees / 90
    if quarter == int(quarter):
        c, s = ((1, 0), (0, 1), (-1, 0), (0, -1))[int(quarter) % 4]
    else:
        c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return c * x - s * y, s * x + c * y


def origin_for(model_point: Point, map_point: Point, rotation: float, unit_scale: float,
               z_scale: float) -> Point:
    """The map position of Rhino's 0,0,0 that puts ``model_point`` on ``map_point``."""
    frame = LinkFrame((0.0, 0.0, 0.0), unit_scale, z_scale, rotation)
    offset = frame.to_map(model_point)
    return tuple(target - part for target, part in zip(map_point, offset))


def align(model_a: Point, model_b: Point, map_a: Point, map_b: Point, unit_scale: float):
    """(rotation in degrees, distance on the map minus distance in the model, in map
    units) for a model whose two points belong on two map positions."""
    mx, my = model_b[0] - model_a[0], model_b[1] - model_a[1]
    gx, gy = map_b[0] - map_a[0], map_b[1] - map_a[1]
    in_model, on_map = math.hypot(mx, my) / unit_scale, math.hypot(gx, gy)
    if in_model <= 0 or on_map <= 0:
        raise ValueError("the two points must be different, in plan, on both sides")
    angle = math.degrees(math.atan2(gy, gx) - math.atan2(my, mx))
    return (angle + 180) % 360 - 180, on_map - in_model


def suggested_origin(min_x: float, min_y: float, max_x: float, max_y: float, step: float = 100.0) -> Point:
    """A rounded centre of the extent, so that the origin is readable."""
    return (round((min_x + max_x) / 2 / step) * step, round((min_y + max_y) / 2 / step) * step, 0.0)


@dataclass(frozen=True)
class Similarity:
    """A plan rotation, uniform plan scale, shift and vertical scale/shift in model
    space. Used to carry exact Rhino shapes through a change of coordinate system."""

    angle: float  # radians, counter-clockwise
    scale: float
    shift: Point
    z_scale: float = 1.0

    def apply(self, point: Point) -> Point:
        x, y, z = point
        c, s = math.cos(self.angle) * self.scale, math.sin(self.angle) * self.scale
        return (c * x - s * y + self.shift[0], s * x + c * y + self.shift[1], z * self.z_scale + self.shift[2])


def fit_similarity(sources, targets, z_scale: float = 1.0) -> Similarity:
    """Least-squares plan similarity taking ``sources`` to ``targets`` (model points)."""
    if len(sources) != len(targets) or len(sources) < 2:
        raise ValueError("at least two point pairs are needed")
    n = len(sources)
    cs = [sum(p[i] for p in sources) / n for i in range(3)]
    ct = [sum(p[i] for p in targets) / n for i in range(3)]
    dot = cross = norm = 0.0
    for p, q in zip(sources, targets):
        px, py, qx, qy = p[0] - cs[0], p[1] - cs[1], q[0] - ct[0], q[1] - ct[1]
        dot += px * qx + py * qy
        cross += px * qy - py * qx
        norm += px * px + py * py
    if norm <= 0:
        raise ValueError("the sample points coincide")
    angle, scale = math.atan2(cross, dot), math.hypot(dot, cross) / norm
    c, s = math.cos(angle) * scale, math.sin(angle) * scale
    shift = (ct[0] - (c * cs[0] - s * cs[1]), ct[1] - (s * cs[0] + c * cs[1]), ct[2] - cs[2] * z_scale)
    return Similarity(angle, scale, shift, z_scale)


def largest_error(similarity: Similarity, sources, targets) -> float:
    return max(math.dist(similarity.apply(p), q) for p, q in zip(sources, targets))
