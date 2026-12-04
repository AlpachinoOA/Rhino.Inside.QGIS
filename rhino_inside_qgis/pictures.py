"""Rhino's pictures in the QGIS map, with their texture.

A picture frame in Rhino is a flat surface that shows an image. As a link feature it is only the outline, so QGIS would
draw a plain polygon. This writes each picture as a GeoTIFF in the exact place (the Rhino plug-in does the work, with the same
numbers as the link) and shows it as a raster layer above the Rhino layers. Pictures follow the link: moving one in Rhino and
syncing moves it in QGIS. Nothing here changes Rhino or the link itself; any failure is only logged.
"""
import logging
import os

from qgis.core import QgsProject, QgsRasterLayer

from .qgis_adapter import crs as vcrs

log = logging.getLogger(__name__)
GROUP = "Rhino pictures"


def _entry():
    """The plug-in's plain-typed door, or None when the plug-in is not loaded in this Rhino."""
    import System

    for assembly in System.AppDomain.CurrentDomain.GetAssemblies():
        if assembly.GetName().Name == "RhinoQgis.Rhino":
            kind = assembly.GetType("RhinoQgis.GhEntry")
            return kind.GetMethod("PicturesForLink") if kind is not None else None
    return None


def refresh(link):
    """Writes the document's pictures beside the link file and puts them in the QGIS project. Returns the files."""
    path = getattr(link, "path", None)
    settings = getattr(link, "settings", None)
    if not path or settings is None:
        return []
    method = _entry()
    if method is None:
        return []
    import System

    horizontal = vcrs.horizontal(vcrs.from_text(settings.crs))
    text = horizontal.authid() or vcrs.as_text(horizontal)
    if not text:
        return []
    folder = os.path.join(os.path.dirname(path), os.path.splitext(os.path.basename(path))[0] + "_pictures")
    origin = System.Array[System.Double]([float(v) for v in settings.origin])
    reply = method.Invoke(None, System.Array[System.Object]([folder, text, origin]))
    files = [str(line)[5:] for line in reply if str(line).startswith("file:")]
    for line in reply:
        if str(line).startswith("Picture"):
            log.info("%s", line)
    _show(files)
    return files


def _show(files):
    project = QgsProject.instance()
    root = project.layerTreeRoot()
    group = root.findGroup(GROUP)
    known = {os.path.normcase(os.path.abspath(layer.source())): layer for layer in project.mapLayers().values()
             if isinstance(layer, QgsRasterLayer)}
    for file in files:
        key = os.path.normcase(os.path.abspath(file))
        layer = known.get(key)
        if layer is not None:
            layer.reload()
            continue
        raster = QgsRasterLayer(file, os.path.splitext(os.path.basename(file))[0])
        if not raster.isValid():
            log.warning("QGIS could not read the picture file %s", file)
            continue
        project.addMapLayer(raster, False)
        if group is None:
            group = root.insertGroup(0, GROUP)
        group.addLayer(raster)
