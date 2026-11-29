"""Arcify the selection: turn segmented polylines back into arcs, on request only.

It changes shapes, so it is always previewed with the largest deviation first.
Host-free; the sides supply:

QGIS ``selected_shapes()`` -> {key: SimpleGeometry or None}, ``replace_shapes({key: SimpleGeometry})``;
Rhino ``selected_polylines()`` -> {key: model points or None}, ``replace_curves({key: SimpleGeometry in
model coordinates})``. ``replace_*`` return readable problems.
"""
from dataclasses import dataclass, field, replace
from typing import List

from ..core.arcfit import arcify
from ..core.geometry import SimpleGeometry

WHERE = ("qgis", "rhino")


class ArcifyError(ValueError):
    pass


@dataclass
class Report:
    selected: int = 0
    changed: int = 0
    arcs: int = 0
    segments_before: int = 0
    segments_after: int = 0
    deviation_metres: float = 0.0
    skipped: List[str] = field(default_factory=list)
    problems: List[str] = field(default_factory=list)
    applied: bool = False

    def text(self) -> str:
        if not self.selected:
            return "Nothing is selected."
        lines = [f"{self.changed} of {self.selected} selected shape(s) get {self.arcs} arc(s).",
                 f"{self.segments_before} segments become {self.segments_after}.",
                 f"The new shapes stray at most {self.deviation_metres * 1000:.1f} mm from the old ones."]
        for reason in dict.fromkeys(self.skipped):
            lines.append(f"{self.skipped.count(reason)} unchanged: {reason}")
        return "\n".join(lines + self.problems)


def segments(count_points, middles):
    """Lines and arcs in a ring: an arc takes two steps between its three points."""
    return count_points - 1 - middles


def fit_shape(shape: SimpleGeometry, tolerance, level):
    """(new shape or None, arcs made, segments before, segments after, deviation).
    ``tolerance`` and ``level`` (how level an arc must be) are in the shape's units."""
    parts, marks, made, before, after, worst = [], set(), 0, 0, 0, 0.0
    for number, part in enumerate(shape.parts):
        rings = []
        for position, ring in enumerate(part):
            old = shape.middles(number, position)
            before += segments(len(ring), len(old))
            if old:  # it already has arcs: leave it as it is
                rings.append(ring)
                marks.update((number, position, i) for i in old)
                after += segments(len(ring), len(old))
                continue
            fitted = arcify(ring, tolerance, level)
            points = fitted.points
            closed = ring[0] == ring[-1]
            if closed and points[-1] != points[0]:
                points = points[:-1] + (points[0],)
            if shape.family == "polygon" and len(points) < 4:
                points, fitted = ring, fitted._replace(arcs=frozenset(), arc_count=0)
            rings.append(points)
            marks.update((number, position, i) for i in fitted.arcs)
            after += segments(len(points), len(fitted.arcs))
            made += fitted.arc_count
            if fitted.arc_count:
                worst = max(worst, fitted.deviation)
        parts.append(tuple(rings))
    if not made:
        return None, 0, before, before, 0.0
    return replace(shape, parts=tuple(parts), arcs=frozenset(marks)), made, before, after, worst


class ArcifyService:
    def __init__(self, link):
        self.link = link

    def run(self, where, tolerance_metres, apply=False) -> Report:
        if where not in WHERE:
            raise ArcifyError(f"unknown selection '{where}'")
        if not 0 < tolerance_metres <= 100:
            raise ArcifyError("The largest deviation must be more than 0 and at most 100 m.")
        settings = self.link.settings
        if where == "qgis":
            if not settings.curves:
                raise ArcifyError("This link was made before arcs could be stored: its layers hold only "
                                  "straight segments. Make a new link to use arcs.")
            side = self.link.qgis
            found = side.selected_shapes()
            metres = side.metres_per_map_unit()
            level = settings.tolerance
        else:
            side = self.link.rhino
            found = side.selected_polylines()
            metres = side.metres_per_model_unit()
            level = 1e-6 / metres
        report, changes = Report(selected=len(found)), {}
        for key, shape in found.items():
            if shape is None:
                report.skipped.append("not a polyline or polygon with straight segments")
                continue
            if shape.family == "point":
                report.skipped.append("points have no segments")
                continue
            new, arcs, before, after, deviation = fit_shape(shape, tolerance_metres / metres, level)
            if new is None:
                report.skipped.append("no run of at least three level segments fits an arc within the limit")
                continue
            changes[key] = new
            report.changed += 1
            report.arcs += arcs
            report.segments_before += before
            report.segments_after += after
            report.deviation_metres = max(report.deviation_metres, deviation * metres)
        if where == "rhino" and not settings.curves and changes:
            report.problems.append("This older link cannot hold arcs: QGIS will keep a display copy only.")
        if apply and changes:
            failed = side.replace_shapes(changes) if where == "qgis" else side.replace_curves(changes)
            report.problems.extend(failed)
            report.changed -= len(failed)
            report.applied = True
        return report
