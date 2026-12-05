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


def _find():
    import System

    for assembly in System.AppDomain.CurrentDomain.GetAssemblies():
        if assembly.GetName().Name == "RhinoQgis.Rhino":
            kind = assembly.GetType("RhinoQgis.GhEntry")
            return kind.GetMethod("PicturesForLink") if kind is not None else None
    return None


def _entry():
    """The plug-in's plain-typed door. The plug-in is loaded first when Rhino has not done it yet; None when it cannot be."""
    found = _find()
    if found is not None:
        return found
    try:
        import Rhino
        from System import Guid

        from .rhino_panel_host import PLUGIN_GUID

        Rhino.PlugIns.PlugIn.LoadPlugIn(Guid(PLUGIN_GUID))
    except Exception:
        log.debug("The Rhino plug-in could not be loaded for pictures", exc_info=True)
        return None
    return _find()


def changed():
    """True once after a picture in Rhino was added, changed, moved, turned, scaled or deleted (and at first)."""
    try:
        import System

        for assembly in System.AppDomain.CurrentDomain.GetAssemblies():
            if assembly.GetName().Name == "RhinoQgis.Rhino":
                return bool(assembly.GetType("RhinoQgis.GhEntry").GetMethod("PicturesDirty").Invoke(None, None))
        _entry()   # loads the plug-in; the next look sees it
        return True
    except Exception:
        return False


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
    reply = method.Invoke(None, System.Array[System.Object]([folder, text, origin, bool(getattr(settings, "downsample_pictures", False))]))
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
            try:   # reload() keeps the old extent for a picture that moved or changed size; the source is read again instead
                from qgis.core import QgsDataProvider

                layer.setDataSource(file, layer.name(), "gdal", QgsDataProvider.ProviderOptions())
            except Exception:
                layer.reload()
            layer.triggerRepaint()
            continue
        raster = QgsRasterLayer(file, os.path.splitext(os.path.basename(file))[0])
        if not raster.isValid():
            log.warning("QGIS could not read the picture file %s", file)
            continue
        project.addMapLayer(raster, False)
        if group is None:
            group = root.insertGroup(0, GROUP)
        group.addLayer(raster)
