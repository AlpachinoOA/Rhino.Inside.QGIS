"""M5 spike (V-09, V-20): can every geometry type be stored and rebuilt, and is
the stored form stable enough to hash?  Run with python-qgis-ltr.bat (headless).
"""
import hashlib
import importlib.util
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("rq_m1", os.path.join(HERE, "m1_load.py"))
m1 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m1)
m1.preflight()
m1.load_runtime()
m1.load_rhinocommon()
m1.start_core()

import Rhino  # noqa: E402
import Rhino.Geometry as rg  # noqa: E402
from Rhino.FileIO import SerializationOptions  # noqa: E402
from System import Array  # noqa: E402
from System.Collections.Generic import List  # noqa: E402

doc = Rhino.RhinoDoc.CreateHeadless(None)


def points(*coordinates):
    result = List[rg.Point3d]()
    for c in coordinates:
        result.Add(rg.Point3d(*c))
    return result


def fixtures():
    box = rg.BoundingBox(rg.Point3d(0, 0, 0), rg.Point3d(10, 20, 30))
    plane = rg.Plane(rg.Point3d(1, 2, 3), rg.Vector3d(1, 1, 1))
    circle = rg.Circle(plane, 5.0)
    nurbs = rg.Curve.CreateInterpolatedCurve(points((0, 0, 0), (5, 3, 1), (10, 0, 2), (15, 4, 0)), 3)
    poly = rg.PolyCurve()
    poly.Append(rg.LineCurve(rg.Point3d(0, 0, 0), rg.Point3d(10, 0, 0)))
    poly.Append(rg.ArcCurve(rg.Arc(rg.Point3d(10, 0, 0), rg.Point3d(15, 5, 0), rg.Point3d(10, 10, 0))))
    sphere = rg.Sphere(rg.Point3d(0, 0, 0), 5).ToBrep()
    cylinder = rg.Cylinder(circle, 8).ToBrep(True, True)
    trimmed = rg.Brep.CreateBooleanDifference(rg.Box(box).ToBrep(),
                                             rg.Sphere(rg.Point3d(10, 20, 30), 6).ToBrep(), 0.001)[0]
    surface = rg.NurbsSurface.CreateFromPoints(points((0, 0, 0), (0, 5, 2), (5, 0, 1), (5, 5, 4)), 2, 2, 1, 1)
    extrusion = rg.Extrusion.Create(rg.Circle(rg.Plane.WorldXY, 3).ToNurbsCurve(), 7, True)
    mesh = rg.Mesh.CreateFromBox(box, 2, 2, 2)
    mesh.VertexColors.CreateMonotoneMesh(__import__("System").Drawing.Color.Red) if False else None
    ngon = rg.Mesh()
    for c in ((0, 0, 0), (4, 0, 0), (5, 3, 0), (2, 5, 1), (-1, 3, 0)):
        ngon.Vertices.Add(*c)
    ngon.Faces.AddFace(0, 1, 2, 3)
    ngon.Faces.AddFace(0, 3, 4)
    subd = rg.SubD.CreateFromMesh(rg.Mesh.CreateFromBox(box, 1, 1, 1))
    creased = rg.SubD.CreateFromMesh(rg.Mesh.CreateFromBox(box, 2, 2, 2), rg.SubDCreationOptions.ConvexCornersAndCreases
                                     if hasattr(rg.SubDCreationOptions, "ConvexCornersAndCreases")
                                     else rg.SubDCreationOptions())
    cloud = rg.PointCloud()
    for i in range(50):
        cloud.Add(rg.Point3d(i, i * 2, i % 3))
    hatches = rg.Hatch.Create(rg.Rectangle3d(rg.Plane.WorldXY, 10, 5).ToNurbsCurve(), 0, 0, 1, 0.001)
    dot = rg.TextDot("label İ", rg.Point3d(1, 2, 3))
    text = rg.TextEntity()
    text.Plane = rg.Plane.WorldXY
    text.PlainText = "hello"
    return {
        "point": rg.Point(rg.Point3d(1, 2, 3)), "pointcloud": cloud,
        "line": rg.LineCurve(rg.Point3d(0, 0, 0), rg.Point3d(1, 1, 1)),
        "arc": rg.ArcCurve(rg.Arc(circle, 2.0)), "circle": rg.ArcCurve(circle),
        "ellipse": rg.Ellipse(plane, 6, 3).ToNurbsCurve(), "nurbs": nurbs, "polycurve": poly,
        "surface_brep": surface.ToBrep(), "sphere_brep": sphere, "capped_cylinder": cylinder,
        "trimmed_brep": trimmed, "extrusion": extrusion, "mesh_box": mesh, "mesh_quad_tri": ngon,
        "subd": subd, "subd_creased": creased, "hatch": hatches[0], "textdot": dot, "text": text,
    }


def facts(g):
    box = g.GetBoundingBox(True)
    out = {"type": g.GetType().Name, "valid": bool(g.IsValid),
           "bbox": [round(v, 6) for p in (box.Min, box.Max) for v in (p.X, p.Y, p.Z)]}
    if isinstance(g, rg.Brep):
        out.update(faces=g.Faces.Count, edges=g.Edges.Count, vertices=g.Vertices.Count, solid=bool(g.IsSolid))
    if isinstance(g, rg.Mesh):
        out.update(faces=g.Faces.Count, vertices=g.Vertices.Count, quads=g.Faces.QuadCount)
    if isinstance(g, rg.SubD):
        out.update(faces=g.Faces.Count, edges=g.Edges.Count, vertices=g.Vertices.Count,
                   creases=sum(1 for e in g.Edges if str(e.Tag).startswith("Crease")))
    if isinstance(g, rg.Curve):
        out.update(length=round(g.GetLength(), 6), degree=g.Degree)
    if isinstance(g, rg.PointCloud):
        out.update(count=g.Count)
    return out


def dumps(g):
    options = SerializationOptions()
    options.WriteUserData = False
    return g.ToJSON(options)


def loads(text):
    return Rhino.Runtime.CommonObject.FromJSON(text)


def use_in_document(g):
    """What Rhino does to an object in a document: add, mesh for display, read back."""
    object_id = doc.Objects.Add(g)
    stored = doc.Objects.FindId(object_id)
    geometry = stored.Geometry
    if isinstance(geometry, (rg.Brep, rg.Extrusion, rg.SubD, rg.Mesh)):
        stored.CreateMeshes(Rhino.Geometry.MeshType.Render, rg.MeshingParameters.Default, True)
        stored = doc.Objects.FindId(object_id)
    return stored.Geometry


results = {}
for name, geometry in fixtures().items():
    row = results[name] = {}
    try:
        first = dumps(geometry)
        back = loads(first)
        row["facts_equal"] = facts(geometry) == facts(back)
        if not row["facts_equal"]:
            row["diff"] = [facts(geometry), facts(back)]
        row["type"] = facts(geometry)["type"]
        row["bytes"] = len(first)
        row["same_twice"] = dumps(geometry) == first
        row["stable_after_roundtrip"] = dumps(back) == first
        in_doc = use_in_document(back)
        row["doc_type"] = in_doc.GetType().Name
        a = dumps(in_doc)
        row["stable_after_document_and_meshing"] = a == first
        again = loads(a)
        row["second_generation_stable"] = dumps(again) == dumps(loads(dumps(again)))
        duplicate = in_doc.Duplicate()
        row["stable_after_duplicate"] = dumps(duplicate) == a
        moved = in_doc.Duplicate()
        moved.Translate(rg.Vector3d(1, 0, 0))
        row["changes_when_moved"] = dumps(moved) != a
        if isinstance(in_doc, (rg.Brep, rg.Extrusion, rg.SubD, rg.Mesh)):
            stripped = in_doc.Duplicate()
            if isinstance(stripped, rg.Brep):
                stripped.Faces.ClearRenderMeshes() if hasattr(stripped.Faces, "ClearRenderMeshes") else None
            stripped.Compact() if hasattr(stripped, "Compact") else None
            row["stripped_equals_original"] = dumps(stripped) == first
    except Exception as error:  # noqa: BLE001 - every outcome is a result
        row["error"] = f"{type(error).__name__}: {error}"[:300]

for name, row in results.items():
    print(name, json.dumps(row, ensure_ascii=False))
doc.Dispose()
m1.dispose()
