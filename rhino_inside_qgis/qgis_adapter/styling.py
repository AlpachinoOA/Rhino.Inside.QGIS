"""How linked layers look, set from Grasshopper. Only the look changes: no data.

Every function changes just what it is given and keeps the rest, then redraws.
Colours are "r,g,b,a" texts, widths and sizes millimetres on the map.
"""
from qgis.core import (Qgis, QgsCategorizedSymbolRenderer, QgsFillSymbol, QgsGradientColorRamp,
                       QgsGraduatedSymbolRenderer, QgsLineSymbol, QgsMarkerSymbol, QgsPalLayerSettings,
                       QgsProject, QgsProperty, QgsRendererCategory, QgsRendererRange, QgsSingleSymbolRenderer,
                       QgsSymbol, QgsSymbolLayer, QgsTextFormat, QgsVectorLayerSimpleLabeling, QgsWkbTypes)
from qgis.PyQt.QtGui import QColor

from . import view3d

LINE_STYLES = ("solid", "dash", "dot", "dash dot", "dash dot dot", "no")
FILL_PATTERNS = ("solid", "no", "horizontal", "vertical", "cross", "b_diagonal", "f_diagonal", "diagonal_x",
                 "dense1", "dense3", "dense5", "dense7")
MARKERS = ("circle", "square", "diamond", "triangle", "pentagon", "hexagon", "star", "cross", "cross2",
           "arrow", "line")
# the palette used when no colours are given
PALETTE = ("31,119,180", "255,127,14", "44,160,44", "214,39,40", "148,103,189", "140,86,75", "227,119,194",
           "127,127,127", "188,189,34", "23,190,207")
CATEGORY_LIMIT = 200


def colour(text) -> QColor:
    try:
        parts = [int(float(v)) for v in str(text).split(",")]
    except ValueError:
        raise ValueError(f"'{text}' is not a colour.")
    if len(parts) not in (3, 4) or not all(0 <= v <= 255 for v in parts):
        raise ValueError(f"'{text}' is not a colour.")
    return QColor(*parts)


def _rgba(text) -> str:
    value = colour(text)
    return f"{value.red()},{value.green()},{value.blue()},{value.alpha()}"


def _choice(value, options, what) -> str:
    text = str(value).strip().lower()
    if text not in options:
        raise ValueError(f"'{value}' is not a {what}. Use one of: {', '.join(options)}.")
    return text


def _kind(layer):
    return {QgsWkbTypes.PointGeometry: "point", QgsWkbTypes.LineGeometry: "line",
            QgsWkbTypes.PolygonGeometry: "polygon"}.get(layer.geometryType())


def _current_properties(layer):
    renderer = layer.renderer()
    if isinstance(renderer, QgsSingleSymbolRenderer) and renderer.symbol().symbolLayerCount():
        return dict(renderer.symbol().symbolLayer(0).properties())
    return {}


def symbol_for(layer, fill=None, outline=None, width=None, line_style=None, pattern=None, size=None,
               marker=None):
    """The layer's single symbol with the given things changed. What does not apply to
    the layer's kind of geometry is ignored."""
    kind, found = _kind(layer), _current_properties(layer)
    if kind is None:
        raise ValueError(f"'{layer.name()}' has no geometry to style.")
    if kind == "polygon":
        if fill is not None:
            found["color"] = _rgba(fill)
        if outline is not None:
            found["outline_color"] = _rgba(outline)
        if width is not None:
            found["outline_width"] = str(float(width))
        if line_style:
            found["outline_style"] = _choice(line_style, LINE_STYLES, "line style")
        if pattern:
            found["style"] = _choice(pattern, FILL_PATTERNS, "fill pattern")
        return QgsFillSymbol.createSimple(found)
    if kind == "line":
        if outline is not None or fill is not None:
            found["line_color"] = _rgba(outline if outline is not None else fill)
        if width is not None:
            found["line_width"] = str(float(width))
        if line_style:
            found["line_style"] = _choice(line_style, LINE_STYLES, "line style")
        return QgsLineSymbol.createSimple(found)
    if fill is not None:
        found["color"] = _rgba(fill)
    if outline is not None:
        found["outline_color"] = _rgba(outline)
    if width is not None:
        found["outline_width"] = str(float(width))
    if size is not None:
        found["size"] = str(float(size))
    if marker:
        found["name"] = _choice(marker, MARKERS, "point shape")
    return QgsMarkerSymbol.createSimple(found)


def _redraw(layer):
    layer.triggerRepaint()
    from qgis.utils import iface

    if iface is not None:
        iface.layerTreeView().refreshLayerSymbology(layer.id())


def set_style(layer, opacity=None, visible=None, **symbol):
    if any(value not in (None, "") for value in symbol.values()):
        layer.setRenderer(QgsSingleSymbolRenderer(symbol_for(layer, **symbol)))
    if opacity is not None:
        layer.setOpacity(min(1.0, max(0.0, float(opacity))))
    if visible is not None:
        node = QgsProject.instance().layerTreeRoot().findLayer(layer.id())
        if node is not None:
            node.setItemVisibilityChecked(bool(visible))
    _redraw(layer)


def _filled(layer, text):
    """The layer's symbol (or QGIS's default one) in this colour."""
    if _current_properties(layer):
        return symbol_for(layer, fill=text)
    symbol = QgsSymbol.defaultSymbol(layer.geometryType())
    symbol.setColor(colour(text))
    return symbol


def colour_by(layer, field, colours=(), classes=0) -> int:
    """One colour per value of ``field`` (``classes`` 0), or ``classes`` equal steps of a
    numeric field, blending from the first colour to the last. Returns the number made."""
    index = layer.fields().indexOf(field)
    if index < 0:
        raise ValueError(f"'{layer.name()}' has no field '{field}'.")
    colours = [_rgba(c) for c in colours]
    values = [v for v in layer.uniqueValues(index) if str(v) not in ("NULL", "")]
    if classes > 0:
        try:
            numbers = sorted(float(v) for v in values)
        except (TypeError, ValueError):
            raise ValueError(f"'{field}' holds text: use 0 classes to give each value its own colour.")
        if not numbers:
            raise ValueError(f"'{field}' has no values.")
        low, high = numbers[0], numbers[-1]
        classes = min(int(classes), 100) if high > low else 1
        ramp = QgsGradientColorRamp(colour(colours[0] if colours else "255,245,235"),
                                    colour(colours[-1] if len(colours) > 1 else "127,39,4"))
        ranges = []
        for step in range(classes):
            a = low + (high - low) * step / classes
            b = high if step == classes - 1 else low + (high - low) * (step + 1) / classes
            blend = ramp.color(step / max(1, classes - 1))
            symbol = _filled(layer, ",".join(str(v) for v in blend.getRgb()))
            ranges.append(QgsRendererRange(a, b, symbol, f"{a:g} – {b:g}"))
        renderer = QgsGraduatedSymbolRenderer(f'to_real("{field}")', ranges)
        made = len(ranges)
    else:
        if len(values) > CATEGORY_LIMIT:
            raise ValueError(f"'{field}' has {len(values)} different values (limit {CATEGORY_LIMIT}). "
                             "Use classes for a numeric field.")
        choices = colours or list(PALETTE)
        categories = [QgsRendererCategory(value, _filled(layer, choices[n % len(choices)]), str(value))
                      for n, value in enumerate(sorted(values, key=str))]
        categories.append(QgsRendererCategory(None, _filled(layer, "190,190,190,160"), "other"))
        renderer = QgsCategorizedSymbolRenderer(field, categories)
        made = len(categories) - 1
    layer.setRenderer(renderer)
    _redraw(layer)
    return made


def colour_from_field(layer, field):
    """Each feature takes the colour written in its own ``field``."""
    if layer.fields().indexOf(field) < 0:
        raise ValueError(f"'{layer.name()}' has no field '{field}'.")
    symbol = symbol_for(layer)
    kind = _kind(layer)
    wanted = (QgsSymbolLayer.PropertyStrokeColor if kind == "line" else QgsSymbolLayer.PropertyFillColor)
    symbol.symbolLayer(0).setDataDefinedProperty(
        wanted, QgsProperty.fromExpression(f'coalesce(nullif("{field}", \'\'), \'160,160,160\')'))
    layer.setRenderer(QgsSingleSymbolRenderer(symbol))
    _redraw(layer)


def set_labels(layer, expression="", size=None, text_colour=None):
    """Labels from a field name or any QGIS expression; an empty one switches them off."""
    if not str(expression).strip():
        layer.setLabelsEnabled(False)
        _redraw(layer)
        return
    settings = QgsPalLayerSettings()
    text = str(expression).strip()
    settings.fieldName = text
    settings.isExpression = layer.fields().indexOf(text) < 0
    if settings.isExpression:
        from qgis.core import QgsExpression

        parsed = QgsExpression(text)
        if parsed.hasParserError():
            raise ValueError(f"The label expression is not valid: {parsed.parserErrorString()}")
    style = QgsTextFormat()
    if size is not None:
        style.setSize(float(size))
    if text_colour is not None:
        style.setColor(colour(text_colour))
    halo = style.buffer()
    halo.setEnabled(True)
    halo.setSize(0.7)
    style.setBuffer(halo)
    settings.setFormat(style)
    layer.setLabeling(QgsVectorLayerSimpleLabeling(settings))
    layer.setLabelsEnabled(True)
    _redraw(layer)


def set_3d(layer, fill=None, height=None, offset=None):
    """The layer's 3D look, set as a whole. ``height`` extrudes: a number, or a QGIS
    expression such as "floors" * 3.2. ``offset`` raises everything."""
    from qgis.core import QgsAbstract3DSymbol

    symbol = view3d.symbol_for(layer, colour(fill) if fill is not None else None)
    if symbol is None:
        raise ValueError(f"'{layer.name()}' has no geometry to show in 3D.")
    if height not in (None, "") and hasattr(symbol, "setExtrusionHeight"):
        try:
            symbol.setExtrusionHeight(float(height))
        except ValueError:
            wanted = getattr(QgsAbstract3DSymbol, "PropertyExtrusionHeight", None)
            if wanted is None:
                wanted = QgsAbstract3DSymbol.Property.ExtrusionHeight
            properties = symbol.dataDefinedProperties()
            properties.setProperty(wanted, QgsProperty.fromExpression(str(height)))
            symbol.setDataDefinedProperties(properties)
    if offset is not None and hasattr(symbol, "setOffset"):
        symbol.setOffset(float(offset))
    view3d.show(layer, symbol)
    _redraw(layer)
