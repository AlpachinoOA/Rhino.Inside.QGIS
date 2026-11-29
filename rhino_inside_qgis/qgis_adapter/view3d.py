"""3D display for linked layers, so that a QGIS 3D map view shows the model as drawn."""
import logging

from qgis.core import Qgis, QgsWkbTypes
from qgis.PyQt.QtGui import QColor

log = logging.getLogger(__name__)


def enable(layer):
    """Gives a layer a 3D symbol unless it already has one (the user's choice stays).
    Heights are absolute: the stored Z values are real heights, not heights above terrain."""
    try:
        if layer.renderer3D() is not None:
            return
        from qgis._3d import (QgsLine3DSymbol, QgsPhongMaterialSettings, QgsPoint3DSymbol, QgsPolygon3DSymbol,
                              QgsVectorLayer3DRenderer)

        kind = layer.geometryType()
        if kind == QgsWkbTypes.PolygonGeometry:
            symbol = QgsPolygon3DSymbol()
            symbol.setAddBackFaces(True)  # surfaces from Rhino have no fixed outer side
        elif kind == QgsWkbTypes.LineGeometry:
            symbol = QgsLine3DSymbol()
            symbol.setRenderAsSimpleLines(True)
            symbol.setWidth(2)
        elif kind == QgsWkbTypes.PointGeometry:
            symbol = QgsPoint3DSymbol()
            symbol.setShape(Qgis.Point3DShape.Sphere)
            symbol.setShapeProperties({"radius": 0.5})
        else:
            return
        symbol.setAltitudeClamping(Qgis.AltitudeClamping.Absolute)
        colour = _colour_of(layer)
        if colour is not None:
            material = QgsPhongMaterialSettings()
            material.setDiffuse(colour)
            material.setAmbient(colour.darker(180))
            symbol.setMaterialSettings(material)
        renderer = QgsVectorLayer3DRenderer(symbol)
        layer.setRenderer3D(renderer)
    except Exception:  # a QGIS build without 3D still links normally
        log.warning("The 3D view could not be set up for %s", layer.name(), exc_info=True)


def _colour_of(layer):
    """The colour the layer has on the 2D map, so both views match."""
    symbol = getattr(layer.renderer(), "symbol", None)
    return QColor(symbol().color()) if symbol is not None and symbol() is not None else None
