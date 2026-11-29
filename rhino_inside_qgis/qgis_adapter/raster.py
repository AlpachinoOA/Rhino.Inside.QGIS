"""Rasters on the QGIS side: pictures of QGIS rasters, and new GeoTIFF layers."""
import os
from array import array

from osgeo import gdal, gdal_array  # noqa: F401  (gdal ships with QGIS)
from qgis.core import (QgsCoordinateTransform, QgsMapRendererSequentialJob, QgsMapSettings, QgsProject,
                       QgsRasterLayer)
from qgis.PyQt.QtCore import QSize, Qt
from qgis.PyQt.QtGui import QColor, QImage

from ..core.raster import NO_DATA
from . import crs as vcrs

MAX_SIDE = 4096  # pixels of a picture sent to Rhino


def names():
    return sorted(layer.name() for layer in QgsProject.instance().mapLayers().values()
                  if isinstance(layer, QgsRasterLayer))


def find(name) -> QgsRasterLayer:
    found = [layer for layer in QgsProject.instance().mapLayers().values()
             if isinstance(layer, QgsRasterLayer) and layer.name() == name]
    if len(found) != 1:
        raise ValueError(f"No single raster layer is named '{name}'. Rasters: {', '.join(names()) or 'none'}.")
    return found[0]


def render(layer, link_crs, path, max_side=MAX_SIDE):
    """Draws the raster as QGIS styles it, in the link's coordinate system, to a PNG.
    Returns (west, south, east, north) of the picture."""
    flat = vcrs.horizontal(link_crs)
    change = QgsCoordinateTransform(vcrs.horizontal(layer.crs()), flat, QgsProject.instance())
    box = change.transformBoundingBox(layer.extent())
    if box.isEmpty() or not box.isFinite():
        raise ValueError(f"'{layer.name()}' has no usable extent.")
    # about the raster's own resolution, within the limit
    own = max(layer.width(), layer.height()) if layer.width() > 0 else max_side
    longest = max(16, min(max_side, own))
    scale = longest / max(box.width(), box.height())
    size = QSize(max(1, round(box.width() * scale)), max(1, round(box.height() * scale)))
    settings = QgsMapSettings()
    settings.setLayers([layer])
    settings.setDestinationCrs(flat)
    settings.setTransformContext(QgsProject.instance().transformContext())
    settings.setBackgroundColor(QColor(Qt.transparent))
    settings.setOutputSize(size)
    settings.setExtent(box)
    job = QgsMapRendererSequentialJob(settings)
    job.start()
    job.waitForFinished()
    if not job.renderedImage().save(path, "PNG"):
        raise ValueError("The picture of the raster could not be saved.")
    shown = settings.visibleExtent()  # what the image really covers
    return shown.xMinimum(), shown.yMinimum(), shown.xMaximum(), shown.yMaximum()


def image_size(path):
    image = QImage(path)
    if image.isNull():
        raise ValueError("The picture file cannot be read.")
    return image.width(), image.height()


def _create(path, width, height, bands, kind, geotransform, link_crs):
    dataset = gdal.GetDriverByName("GTiff").Create(path, width, height, bands, kind, ["COMPRESS=DEFLATE"])
    if dataset is None:
        raise ValueError(f"The raster could not be created: {path}")
    dataset.SetGeoTransform(geotransform)
    dataset.SetProjection(vcrs.horizontal(link_crs).toWkt())
    return dataset


def write_picture(path, picture, geotransform, link_crs):
    """A georeferenced RGBA GeoTIFF with the pixels of ``picture``."""
    image = QImage(picture)
    if image.isNull():
        raise ValueError("The picture file cannot be read.")
    image = image.convertToFormat(QImage.Format_RGBA8888)
    width, height = image.width(), image.height()
    pixels = image.constBits()
    pixels.setsize(image.sizeInBytes())
    data = bytes(pixels)
    dataset = _create(path, width, height, 4, gdal.GDT_Byte, geotransform, link_crs)
    for band in range(4):
        dataset.GetRasterBand(band + 1).WriteRaster(0, 0, width, height, data[band::4])
    dataset.GetRasterBand(4).SetColorInterpretation(gdal.GCI_AlphaBand)
    dataset = None  # closes and flushes the file


def write_heights(path, grid, heights, link_crs):
    """A one-band height raster; ``heights`` run row by row from the north, None for no data."""
    values = array("f", (NO_DATA if v is None else v for v in heights))
    dataset = _create(path, grid.columns, grid.rows, 1, gdal.GDT_Float32, grid.geotransform, link_crs)
    band = dataset.GetRasterBand(1)
    band.SetNoDataValue(NO_DATA)
    band.WriteRaster(0, 0, grid.columns, grid.rows, values.tobytes())
    dataset = None


def add_to_project(path) -> str:
    """Adds the GeoTIFF as a layer and returns its name."""
    name = os.path.splitext(os.path.basename(path))[0]
    layer = QgsRasterLayer(path, name, "gdal")
    if not layer.isValid():
        raise ValueError(f"QGIS cannot open the new raster: {path}")
    QgsProject.instance().addMapLayer(layer)
    return name
