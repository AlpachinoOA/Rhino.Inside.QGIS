"""3D display for linked layers, so that a QGIS 3D map view shows the model as drawn."""
import logging

from qgis.core import Qgis, QgsWkbTypes
from qgis.PyQt.QtGui import QColor

log = logging.getLogger(__name__)


def symbol_for(layer, colour=None):
    """A new 3D symbol for the layer's kind of geometry, or None when it has none.
    Heights are absolute: the stored Z values are real heights, not heights above terrain."""
    from qgis._3d import QgsLine3DSymbol, QgsPhongMaterialSettings, QgsPoint3DSymbol, QgsPolygon3DSymbol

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
        return None
    symbol.setAltitudeClamping(Qgis.AltitudeClamping.Absolute)
    colour = colour if colour is not None else _colour_of(layer)
    if colour is not None:
        material = QgsPhongMaterialSettings()
        material.setDiffuse(colour)
        material.setAmbient(colour.darker(180))
        symbol.setMaterialSettings(material)
    return symbol


def show(layer, symbol):
    from qgis._3d import QgsVectorLayer3DRenderer

    layer.setRenderer3D(QgsVectorLayer3DRenderer(symbol))


def enable(layer):
    """Gives a layer a 3D symbol unless it already has one (the user's choice stays)."""
    try:
        if layer.renderer3D() is not None:
            return
        symbol = symbol_for(layer)
        if symbol is not None:
            show(layer, symbol)
    except Exception:  # a QGIS build without 3D still links normally
        log.warning("The 3D view could not be set up for %s", layer.name(), exc_info=True)


def _colour_of(layer):
    """The colour the layer has on the 2D map, so both views match."""
    symbol = getattr(layer.renderer(), "symbol", None)
    return QColor(symbol().color()) if symbol is not None and symbol() is not None else None
