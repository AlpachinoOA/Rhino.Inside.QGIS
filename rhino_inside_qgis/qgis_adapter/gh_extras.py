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

    def calculate(self, table, expression, fids):
        """{feature id: result as text, or None} of a QGIS expression, as the field
        calculator would work it out. Raises when the expression is wrong."""
        from qgis.core import QgsExpression

        from .values import is_null, to_text

        layer = self._layer(table)
        parsed = QgsExpression(expression)
        if parsed.hasParserError():
            raise ValueError(f"The expression is not valid: {parsed.parserErrorString()}")
        context = QgsExpressionContext(QgsExpressionContextUtils.globalProjectLayerScopes(layer))
        parsed.prepare(context)
        request = QgsFeatureRequest()
        request.setFilterFids(list(fids))
        result = {}
        for number, feature in enumerate(layer.getFeatures(request), start=1):
            context.setFeature(feature)
            context.lastScope().setVariable("row_number", number)
            value = parsed.evaluate(context)
            if parsed.hasEvalError():
                raise ValueError(f"The expression failed: {parsed.evalErrorString()}")
            result[feature.id()] = None if value is None or is_null(value) else str(to_text(value))
        return result

    def style(self, table, kind, **options):
        """``kind``: symbol, by_value, by_field, labels or three_d (see styling)."""
        from . import file_styles, styling

        layer = self._layer(table)
        actions = {"symbol": styling.set_style, "by_value": styling.colour_by,
                   "by_field": styling.colour_from_field, "labels": styling.set_labels,
                   "three_d": styling.set_3d}
        result = actions[kind](layer, **options)
        self._order_features(table)  # a new renderer starts without it
        if layer.source().startswith(self.path):  # the look travels with the link file
            file_styles.store(self.path, table, layer)
        return result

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
