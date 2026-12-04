"""Change detection for native geometry (V-20).

Rhino's serialized form is not stable (render caches, SubD internals), so the
hash is computed from the defining geometry, quantized to a tolerance.
"""
import hashlib

import Rhino.Geometry as rg


class _Digest:
    def __init__(self, tolerance):
        if not tolerance > 0:
            raise ValueError("tolerance must be positive")
        self._tolerance = tolerance
        self._hash = hashlib.sha256()

    def raw(self, data):
        """Every byte of the hash goes through here."""
        self._hash.update(data)

    def text(self, *values):
        self.raw(("|".join(map(str, values)) + ";").encode("utf-8"))

    def numbers(self, *values):
        self.text(*(round(v / self._tolerance) for v in values))

    def ratios(self, *values):
        """Dimensionless values such as knots and weights."""
        self.text(*(round(v, 6) for v in values))

    def point(self, p):
        # the same bytes as numbers(), written out: this runs a million times for a big model
        t = self._tolerance
        self.raw(f"{round(p.X / t)}|{round(p.Y / t)}|{round(p.Z / t)};".encode("ascii"))

    @property
    def tolerance(self):
        return self._tolerance

    def result(self):
        return self._hash.hexdigest()


class Recorder(_Digest):
    """Collects the bytes a digest would be fed, so that they can be fed again."""

    def __init__(self, tolerance):
        super().__init__(tolerance)
        self.parts = []

    def raw(self, data):
        self.parts.append(data)


def _curve(digest, curve):
    if isinstance(curve, rg.PolyCurve):
        digest.text("poly", curve.SegmentCount)
        for index in range(curve.SegmentCount):
            _curve(digest, curve.SegmentCurve(index))
        return
    digest.text(curve.GetType().Name)
    nurbs = curve.ToNurbsCurve()
    digest.text(nurbs.Degree, nurbs.IsRational, nurbs.Points.Count)
    start = nurbs.Knots[0]
    span = (nurbs.Knots[nurbs.Knots.Count - 1] - start) or 1.0
    digest.ratios(*((k - start) / span for k in nurbs.Knots))  # parameter scaling is not shape
    digest.raw(_control_bytes(digest.tolerance, nurbs.Points, nurbs.IsRational))


def _control_bytes(tolerance, points, rational):
    """The bytes of every control point and weight, in one piece. A weight of a non-rational
    shape is always 1.0, so it is not asked for (each question crosses into .NET)."""
    one, chunks = b"1.0;", []
    for control in points:
        p = control.Location
        chunks.append(f"{round(p.X / tolerance)}|{round(p.Y / tolerance)}|{round(p.Z / tolerance)};".encode("ascii"))
        chunks.append(f"{round(control.Weight, 6)};".encode("ascii") if rational else one)
    return b"".join(chunks)


def _surface(digest, surface):
    nurbs = surface.ToNurbsSurface()
    digest.text("surface", nurbs.Degree(0), nurbs.Degree(1), nurbs.Points.CountU, nurbs.Points.CountV)
    for knots in (nurbs.KnotsU, nurbs.KnotsV):
        start = knots[0]
        span = (knots[knots.Count - 1] - start) or 1.0
        digest.ratios(*((k - start) / span for k in knots))
    points, tolerance, rational, one, chunks = nurbs.Points, digest.tolerance, nurbs.IsRational, b"1.0;", []
    for u in range(points.CountU):
        for v in range(points.CountV):
            control = points.GetControlPoint(u, v)
            p = control.Location
            chunks.append(f"{round(p.X / tolerance)}|{round(p.Y / tolerance)}|{round(p.Z / tolerance)};".encode("ascii"))
            chunks.append(f"{round(control.Weight, 6)};".encode("ascii") if rational else one)
    digest.raw(b"".join(chunks))


def _brep(digest, brep):
    digest.text("brep", brep.Faces.Count, brep.Edges.Count, brep.Vertices.Count)
    edges = {}  # edge index -> its bytes: each edge borders two faces and is worked out once
    for face in brep.Faces:
        digest.text("face", face.OrientationIsReversed, face.Loops.Count)
        _surface(digest, face.UnderlyingSurface())
        for loop in face.Loops:
            digest.text("loop", loop.LoopType, loop.Trims.Count)
            for trim in loop.Trims:
                edge = trim.Edge
                if edge is None:
                    digest.text("singular")
                    continue
                index = edge.EdgeIndex
                known = edges.get(index)
                if known is None:
                    recorder = Recorder(digest.tolerance)
                    _curve(recorder, edge.DuplicateCurve())
                    known = edges[index] = b"".join(recorder.parts)
                digest.raw(known)


def _mesh(digest, mesh):
    digest.text("mesh", mesh.Vertices.Count, mesh.Faces.Count, mesh.Ngons.Count)
    for vertex in mesh.Vertices:
        digest.point(vertex)
    for face in mesh.Faces:
        digest.text(face.A, face.B, face.C, face.D)
    for color in mesh.VertexColors:
        digest.text(color.ToArgb())
    for uv in mesh.TextureCoordinates:
        digest.ratios(uv.X, uv.Y)


def _subd(digest, subd):
    digest.text("subd", subd.Vertices.Count, subd.Edges.Count, subd.Faces.Count)
    for face in subd.Faces:
        digest.text("face", face.VertexCount)
        for index in range(face.VertexCount):
            vertex = face.VertexAt(index)
            digest.point(vertex.ControlNetPoint)
            digest.text(vertex.Tag)
            edge = face.EdgeAt(index)
            digest.text(edge.Tag)


def native_hash(geometry, tolerance) -> str:
    digest = _Digest(tolerance)
    if isinstance(geometry, rg.Extrusion):
        digest.text("extrusion")
        _brep(digest, geometry.ToBrep())
    elif isinstance(geometry, rg.Brep):
        _brep(digest, geometry)
    elif isinstance(geometry, rg.Curve):
        _curve(digest, geometry)
    elif isinstance(geometry, rg.Mesh):
        _mesh(digest, geometry)
    elif isinstance(geometry, rg.SubD):
        _subd(digest, geometry)
    elif isinstance(geometry, rg.PointCloud):
        digest.text("cloud", geometry.Count, geometry.ContainsColors, geometry.ContainsNormals)
        for item in geometry:
            digest.point(item.Location)
            if geometry.ContainsColors:
                digest.text(item.Color.ToArgb())
    elif isinstance(geometry, rg.Hatch):
        digest.text("hatch", geometry.PatternIndex)
        digest.ratios(geometry.PatternRotation, geometry.PatternScale)
        for outer in (True, False):
            for curve in geometry.Get3dCurves(outer):
                _curve(digest, curve)
    elif isinstance(geometry, rg.TextDot):
        digest.text("dot", geometry.Text, geometry.SecondaryText, geometry.FontHeight)
        digest.point(geometry.Point)
    elif isinstance(geometry, rg.Leader):
        digest.text("leader", geometry.PlainText)
        for point in geometry.Points3D:
            digest.point(point)
    elif isinstance(geometry, (rg.LinearDimension, rg.AngularDimension, rg.RadialDimension)):
        # The serialized form, bounding box and shown text vary (Rhino fills the text in when
        # it draws); the defining points and the editable text formula do not.
        digest.text(geometry.GetType().Name, getattr(geometry, "TextFormula", "") or "")
        result = geometry.Get3dPoints()
        for value in list(result)[1:] if isinstance(result, tuple) else []:
            if hasattr(value, "X"):
                digest.point(value)
    elif isinstance(geometry, rg.TextEntity):
        # RichText is rewritten by serialization; formatting-only edits are not detected yet
        digest.text("text", geometry.PlainText)
        digest.numbers(geometry.TextHeight)
        digest.point(geometry.Plane.Origin)
        digest.ratios(geometry.Plane.XAxis.X, geometry.Plane.XAxis.Y, geometry.Plane.XAxis.Z,
                      geometry.Plane.ZAxis.X, geometry.Plane.ZAxis.Y, geometry.Plane.ZAxis.Z)
    elif isinstance(geometry, rg.Point):
        digest.text("point")
        digest.point(geometry.Location)
    else:
        raise ValueError(f"no canonical hash for {geometry.GetType().Name}")
    return digest.result()
