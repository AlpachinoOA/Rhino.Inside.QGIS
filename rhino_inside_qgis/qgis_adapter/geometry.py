"""QgsGeometry <-> SimpleGeometry."""
import math

from qgis.core import (QgsCircularString, QgsCompoundCurve, QgsCurvePolygon, QgsGeometry, QgsLineString,
                       QgsMultiCurve, QgsMultiLineString, QgsMultiPoint, QgsMultiPolygon, QgsMultiSurface,
                       QgsPoint, QgsPolygon, QgsWkbTypes)

from ..core.geometry import SimpleGeometry

FAMILY_BY_TYPE = {QgsWkbTypes.PointGeometry: "point", QgsWkbTypes.LineGeometry: "line",
                  QgsWkbTypes.PolygonGeometry: "polygon"}
STORAGE_TYPE = {"point": "MultiPointZ", "line": "MultiLineStringZ", "polygon": "MultiPolygonZ"}
CURVE_STORAGE_TYPE = {"point": "MultiPointZ", "line": "MultiCurveZ", "polygon": "MultiSurfaceZ"}


def storage_type(family, curves) -> str:
    return (CURVE_STORAGE_TYPE if curves else STORAGE_TYPE)[family]


class Unsupported(ValueError):
    pass


def _xyz(point):
    z = point.z()
    return (point.x(), point.y(), 0.0 if math.isnan(z) else z)


def _points_of(curve):
    return [_xyz(curve.pointN(i)) for i in range(curve.numPoints())]


def _ring(curve):
    """(points, indices of arc middles) of any curve."""
    if isinstance(curve, QgsLineString):
        return tuple(_xyz(p) for p in curve.points()), ()
    if isinstance(curve, QgsCircularString):
        points = _points_of(curve)
        return tuple(points), tuple(range(1, len(points) - 1, 2))
    if isinstance(curve, QgsCompoundCurve):
        points, middles = [], []
        for number in range(curve.nCurves()):
            piece, inner = _ring(curve.curveAt(number))
            offset = len(points) - 1 if points else 0
            points.extend(piece[1:] if points else piece)
            middles.extend(offset + i for i in inner)
        return tuple(points), tuple(middles)
    raise Unsupported(f"{curve.geometryType()} curves are not supported")


def from_qgis(geometry: QgsGeometry) -> SimpleGeometry:
    if geometry is None or geometry.isNull() or geometry.isEmpty():
        raise Unsupported("the geometry is empty")
    family = FAMILY_BY_TYPE.get(geometry.type())
    if family is None:
        raise Unsupported("this geometry type is not supported")
    parts, arcs = [], set()
    for number, part in enumerate(geometry.constParts()):
        if family == "point":
            parts.append(((_xyz(part),),))
            continue
        if family == "line":
            curves = [part]
        else:
            curves = [part.exteriorRing()] + [part.interiorRing(i) for i in range(part.numInteriorRings())]
        rings = []
        for position, curve in enumerate(curves):
            points, middles = _ring(curve)
            rings.append(points)
            arcs.update((number, position, i) for i in middles)
        parts.append(tuple(rings))
    try:
        return SimpleGeometry(family, tuple(parts), multi=len(parts) > 1,
                              has_z=QgsWkbTypes.hasZ(geometry.wkbType()), arcs=frozenset(arcs))
    except ValueError as error:
        raise Unsupported(str(error))


def _line(ring):
    return QgsLineString([QgsPoint(x, y, z) for x, y, z in ring])


def _curve(points, middles):
    """A line string, a circular string, or both joined into a compound curve."""
    if not middles:
        return _line(points)
    pieces, run, index = [], [points[0]], 0
    while index < len(points) - 1:
        if index + 1 in middles:
            if len(run) > 1:
                pieces.append(("line", run))
            if pieces and pieces[-1][0] == "arc":
                pieces[-1][1].extend(points[index + 1:index + 3])
            else:
                pieces.append(("arc", list(points[index:index + 3])))
            index += 2
            run = [points[index]]
        else:
            run.append(points[index + 1])
            index += 1
    if len(run) > 1:
        pieces.append(("line", run))
    made = []
    for kind, found in pieces:
        if kind == "line":
            made.append(_line(found))
        else:
            arc = QgsCircularString()
            arc.setPoints([QgsPoint(x, y, z) for x, y, z in found])
            made.append(arc)
    if len(made) == 1:
        return made[0]
    compound = QgsCompoundCurve()
    for piece in made:
        compound.addCurve(piece)
    return compound


def to_qgis(geometry: SimpleGeometry, curves: bool = False) -> QgsGeometry:
    """Always MultiZ, matching the storage type of linked layers. ``curves``: the
    layer stores curve types."""
    if geometry.arcs and not curves:
        raise Unsupported("this link's layers cannot hold arcs")
    if curves and geometry.family != "point":
        collection = QgsMultiCurve() if geometry.family == "line" else QgsMultiSurface()
        for number, part in enumerate(geometry.parts):
            if geometry.family == "line":
                collection.addGeometry(_curve(part[0], geometry.middles(number, 0)))
                continue
            middles = [geometry.middles(number, position) for position in range(len(part))]
            if any(middles):
                polygon = QgsCurvePolygon()
                polygon.setExteriorRing(_curve(part[0], middles[0]))
                for position, hole in enumerate(part[1:], 1):
                    polygon.addInteriorRing(_curve(hole, middles[position]))
            else:  # the layer type allows both, and QGIS draws plain polygons far faster
                polygon = QgsPolygon()
                polygon.setExteriorRing(_line(part[0]))
                for hole in part[1:]:
                    polygon.addInteriorRing(_line(hole))
            collection.addGeometry(polygon)
        return QgsGeometry(collection)
    if geometry.family == "point":
        collection = QgsMultiPoint()
        for part in geometry.parts:
            collection.addGeometry(QgsPoint(*part[0][0]))
    elif geometry.family == "line":
        collection = QgsMultiLineString()
        for part in geometry.parts:
            collection.addGeometry(_line(part[0]))
    else:
        collection = QgsMultiPolygon()
        for part in geometry.parts:
            polygon = QgsPolygon()
            polygon.setExteriorRing(_line(part[0]))
            for hole in part[1:]:
                polygon.addInteriorRing(_line(hole))
            collection.addGeometry(polygon)
    return QgsGeometry(collection)
