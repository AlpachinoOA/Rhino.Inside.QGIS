"""Rasters between QGIS and Rhino. They are sent when asked, not kept in step like
objects. Needs QGIS and a running Rhino.
"""
import os
import re

from .core.raster import geotransform_from_corners, grid_over
from .qgis_adapter import raster as qraster


def _rhino():
    from .rhino_adapter import raster  # loads only while Rhino runs

    return raster


def folder_of(link) -> str:
    """Where the link's new rasters and pictures are kept: next to the link file."""
    path = os.path.splitext(link.path)[0] + "_rasters"
    os.makedirs(path, exist_ok=True)
    return path


def _free_path(folder, name, extension) -> str:
    """A file name made from ``name`` that does not overwrite anything."""
    base = re.sub(r"[^\w\- ]+", "_", name).strip(" _")[:80] or "raster"
    path, number = os.path.join(folder, base + extension), 2
    taken = {n.lower() for n in qraster.names()}
    while os.path.exists(path) or (extension == ".tif" and
                                   os.path.splitext(os.path.basename(path))[0].lower() in taken):
        path, number = os.path.join(folder, f"{base}_{number}{extension}"), number + 1
    return path


def _link_crs(link):
    return link.qgis.layers[next(iter(link.qgis.layers))].crs()


def to_rhino(link, name) -> dict:
    """Places a picture of a QGIS raster at its true position in the model, at height 0."""
    rraster = _rhino()
    layer = qraster.find(name)
    picture = _free_path(folder_of(link), name, ".png")
    west, south, east, north = qraster.render(layer, _link_crs(link), picture)
    frame = link.settings.frame
    level = frame.to_map((0.0, 0.0, 0.0))[2]
    corners = [frame.to_model((x, y, level)) for x, y in ((west, south), (east, south), (west, north))]
    made = rraster.add_picture(link.rhino.document(), picture, *corners, name)
    return {"object": made, "picture": picture, "extent": [west, south, east, north],
            "report": f"'{name}' is in Rhino as a picture on the layer '{rraster.LAYER_NAME}'."}


def pictures_to_qgis(link) -> dict:
    """Every selected Rhino picture becomes a georeferenced raster layer in QGIS."""
    rraster, document = _rhino(), link.rhino.document()
    found, problems = rraster.pictures(rraster.selected(document))
    if not found and not problems:
        raise ValueError("Select one or more pictures in Rhino first (Rhino command: Picture).")
    frame, made = link.settings.frame, []
    for name, image, corners in found:
        try:
            width, height = qraster.image_size(image)
            transform = geotransform_from_corners(*(frame.to_map(c) for c in corners), width, height)
            path = _free_path(folder_of(link), f"{name}_from_rhino", ".tif")
            qraster.write_picture(path, image, transform, _link_crs(link))
            made.append(qraster.add_to_project(path))
        except ValueError as error:
            problems.append(f"'{name}': {error}")
    return {"layers": made, "problems": problems,
            "report": f"{len(made)} picture(s) added to QGIS." + "".join(f" {p}" for p in problems)}


def heights_to_qgis(link, spacing, name="rhino_heights", shapes=None, report=None) -> dict:
    """An elevation raster of surfaces, solids and meshes: the highest height in each cell.
    ``shapes`` are Rhino geometry; without them the objects selected in Rhino are used.
    ``spacing`` is the cell size in map units."""
    rraster, document = _rhino(), link.rhino.document()
    if shapes is None:
        shapes = [obj.Geometry for obj in rraster.selected(document) if not obj.IsPictureFrame]
    mesh = rraster.surfaces(shapes)
    if mesh is None:
        raise ValueError("Select surfaces, solids or meshes in Rhino first.")
    frame = link.settings.frame
    box = mesh.GetBoundingBox(True)
    corners = [frame.to_map((x, y, 0.0)) for x in (box.Min.X, box.Max.X) for y in (box.Min.Y, box.Max.Y)]
    grid = grid_over((min(c[0] for c in corners), min(c[1] for c in corners),
                      max(c[0] for c in corners), max(c[1] for c in corners)), float(spacing))
    level = frame.to_map((0.0, 0.0, 0.0))[2]
    points = [frame.to_model((x, y, level))[:2] for x, y in grid.centres()]
    heights = [None if z is None else frame.to_map((x, y, z))[2]
               for (x, y), z in zip(points, rraster.heights_below(mesh, points, report))]
    if all(h is None for h in heights):
        raise ValueError("No cell centre lies over the geometry. Use a smaller cell size.")
    path = _free_path(folder_of(link), name, ".tif")
    qraster.write_heights(path, grid, heights, _link_crs(link))
    layer = qraster.add_to_project(path)
    filled = sum(h is not None for h in heights)
    return {"layers": [layer], "path": path, "columns": grid.columns, "rows": grid.rows, "filled": filled,
            "report": f"'{layer}' added to QGIS: {grid.columns} x {grid.rows} cells, {filled:,} with a height."}
