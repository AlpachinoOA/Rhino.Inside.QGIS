"""Rasters on the Rhino side: picture frames and heights under geometry."""
import os

import Rhino
import Rhino.Geometry as rg
from System import Guid

# marks pictures that show a QGIS raster: they are views of it, never linked objects
RASTER_KEY = "rq_raster"
LAYER_NAME = "QGIS rasters"


def add_picture(document, path, lower_left, lower_right, upper_left, name) -> str:
    """A picture frame with the three corners given in model coordinates. An earlier
    picture of the same raster is replaced."""
    origin = rg.Point3d(*lower_left)
    across = rg.Point3d(*lower_right) - origin
    up = rg.Point3d(*upper_left) - origin
    width, height = across.Length, up.Length
    plane = rg.Plane(origin, across, up)
    if not plane.IsValid or width <= 0 or height <= 0:
        raise ValueError("The raster has no size in the model.")
    undo = document.BeginUndoRecord("Raster from QGIS")
    try:
        for old in list(document.Objects.FindByUserString(RASTER_KEY, name, False)):
            document.Objects.Delete(old, True)
        made = document.Objects.AddPictureFrame(plane, path, False, width, height, True, True)
        if made == Guid.Empty:
            raise ValueError("Rhino could not create the picture.")
        obj = document.Objects.FindId(made)
        attributes = obj.Attributes.Duplicate()
        attributes.SetUserString(RASTER_KEY, name)
        attributes.Name = name
        index = document.Layers.FindByFullPath(LAYER_NAME, -1)
        if index < 0:
            layer = Rhino.DocObjects.Layer()
            layer.Name = LAYER_NAME
            index = document.Layers.Add(layer)
        attributes.LayerIndex = index
        document.Objects.ModifyAttributes(obj, attributes, True)
    finally:
        document.EndUndoRecord(undo)
    document.Views.Redraw()
    return str(made)


def selected(document):
    return list(document.Objects.GetSelectedObjects(False, False))


def _texture_file(obj) -> str:
    material = obj.GetMaterial(True)
    if material is not None:
        for texture in material.GetTextures():
            path = str(texture.FileName or "")
            if path and os.path.isfile(path):
                return path
            reference = getattr(texture, "FileReference", None)
            path = str(reference.FullPath or "") if reference is not None else ""
            if path and os.path.isfile(path):
                return path
    return ""


def pictures(objects):
    """[(name, image file, (top left, top right, bottom left) in model coordinates)] of
    the picture frames among ``objects``, and readable problems for the others."""
    found, problems = [], []
    for obj in objects:
        if not obj.IsPictureFrame:
            continue
        name = str(obj.Attributes.Name or obj.Attributes.GetUserString(RASTER_KEY) or "picture")
        geometry, path = obj.Geometry, _texture_file(obj)
        face = geometry.Faces[0] if isinstance(geometry, rg.Brep) and geometry.Faces.Count == 1 else None
        if not path:
            problems.append(f"'{name}': the picture's image file was not found.")
        elif face is None:
            problems.append(f"'{name}': only a picture made as a surface can be sent.")
        else:
            u, v = face.Domain(0), face.Domain(1)
            corners = [face.PointAt(a, b) for a, b in ((u.T0, v.T1), (u.T1, v.T1), (u.T0, v.T0))]
            found.append((name, path, tuple((p.X, p.Y, p.Z) for p in corners)))
    return found, problems


def surfaces(geometry):
    """One mesh made of every surface, solid and mesh in ``geometry``, or None."""
    combined = rg.Mesh()
    for shape in geometry:
        if isinstance(shape, rg.Mesh):
            combined.Append(shape)
            continue
        if isinstance(shape, rg.Extrusion):
            shape = shape.ToBrep()
        if isinstance(shape, rg.SubD):
            shape = shape.ToBrep()
        if isinstance(shape, rg.Surface):
            shape = shape.ToBrep()
        if isinstance(shape, rg.Brep):
            for piece in rg.Mesh.CreateFromBrep(shape, rg.MeshingParameters.Default) or []:
                combined.Append(piece)
    return combined if combined.Faces.Count else None


def heights_below(mesh, points, report=None):
    """The highest height of ``mesh`` at each model (x, y), None where there is nothing."""
    box = mesh.GetBoundingBox(True)
    top = box.Max.Z + max(1.0, box.Diagonal.Length * 0.01)
    down = rg.Vector3d(0, 0, -1)
    found = []
    for number, (x, y) in enumerate(points):
        if report is not None and number % 2000 == 0:
            report("Measuring heights", number, len(points))
        distance = rg.Intersect.Intersection.MeshRay(mesh, rg.Ray3d(rg.Point3d(x, y, top), down))
        found.append(top - distance if distance >= 0 else None)
    return found
