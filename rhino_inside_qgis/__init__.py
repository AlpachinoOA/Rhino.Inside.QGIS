"""Rhino.Inside.QGIS plugin package."""


def classFactory(iface):
    from .plugin import RhinoInsidePlugin

    return RhinoInsidePlugin(iface)
