"""What Grasshopper asks of QGIS beyond features: the map extent, symbol colours, raster
values and coordinate conversion. Mixed into QgisSide."""
from qgis.core import (QgsCoordinateTransform, QgsExpressionContext, QgsExpressionContextUtils, QgsFeatureRequest,
                       QgsGeometry, QgsMapLayerType, QgsPoint, QgsPointXY, QgsProject, QgsRenderContext)

from . import crs as vcrs


class GhExtras:
    def _link_crs(self):
        return vcrs.from_text(self.settings.crs)

    def canvas_extent(self):
        """(xmin, ymin, xmax, ymax) of the QGIS map view in the link's coordinate system."""
        from qgis.utils import iface

        if iface is None:
            raise ValueError("QGIS has no map view.")
        canvas = iface.mapCanvas()
        change = QgsCoordinateTransform(canvas.mapSettings().destinationCrs(), vcrs.horizontal(self._link_crs()),
                                        QgsProject.instance())
        box = change.transformBoundingBox(canvas.extent())
        return (box.xMinimum(), box.yMinimum(), box.xMaximum(), box.yMaximum())

    def symbol_colors(self, table, fids):
        """{feature id: "#rrggbb" of the symbol QGIS draws it with, or ""}."""
        layer = self._layer(table)
        renderer = layer.renderer().clone() if layer.renderer() is not None else None
        result = {fid: "" for fid in fids}
        if renderer is None or not fids:
            return result
        context = QgsRenderContext()
        expressions = QgsExpressionContext(QgsExpressionContextUtils.globalProjectLayerScopes(layer))
        context.setExpressionContext(expressions)
        renderer.startRender(context, layer.fields())
        try:
            request = QgsFeatureRequest()
            request.setFilterFids(list(fids))
            for feature in layer.getFeatures(request):
                context.expressionContext().setFeature(feature)
                symbol = renderer.symbolForFeature(feature, context)
                if symbol is not None:
                    result[feature.id()] = symbol.color().name()
        finally:
            renderer.stopRender(context)
        return result

    def raster_values(self, name, points, band=1):
        """The nearest cell's value under each map position (x, y) given in the link's
        coordinate system; None outside the raster or on no-data cells."""
        found = [layer for layer in QgsProject.instance().mapLayers().values()
                 if layer.type() == QgsMapLayerType.RasterLayer and layer.name() == name]
        if len(found) != 1:
            names = sorted(layer.name() for layer in QgsProject.instance().mapLayers().values()
                           if layer.type() == QgsMapLayerType.RasterLayer)
            raise ValueError(f"No single raster layer is named '{name}'. Rasters: {', '.join(names) or 'none'}.")
        raster = found[0]
        if not 1 <= band <= raster.bandCount():
            raise ValueError(f"'{name}' has {raster.bandCount()} band(s).")
        change = QgsCoordinateTransform(vcrs.horizontal(self._link_crs()), vcrs.horizontal(raster.crs()),
                                        QgsProject.instance())
        provider = raster.dataProvider()
        values = []
        for x, y in points:
            value, ok = provider.sample(change.transform(QgsPointXY(x, y)), band)
            values.append(float(value) if ok and value == value else None)
        return values

    def convert_crs(self, points, source, target):
        """Map points between two coordinate systems (authority codes, WKT, or
        "EPSG:a+EPSG:b" for a horizontal and vertical pair). Returns (points, notes)."""
        def parse(text):
            if "+" in text and "WKT" not in text and "[" not in text:
                flat, up = text.split("+", 1)
                up = up if ":" in up else f"EPSG:{up}"
                crs = vcrs.combine(vcrs.from_text(flat), vcrs.from_text(up))
            else:
                crs = vcrs.from_text(text) if text else self._link_crs()
            if not crs.isValid():
                raise ValueError(f"'{text}' is not a coordinate system.")
            return crs

        a, b = parse(source), parse(target)
        up_a, up_b = vcrs.vertical(a), vcrs.vertical(b)
        converter = vcrs.Converter(a, up_a, b, up_b, vcrs.height_metres(b, up_b))
        result = []
        for point in points:
            shape = QgsGeometry(QgsPoint(*point))
            converter.apply(shape)
            moved = shape.vertexAt(0)
            result.append((moved.x(), moved.y(), moved.z()))
        return result, list(converter.notes)
