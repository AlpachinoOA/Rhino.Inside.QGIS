"""The QGIS side of compact links: Rhino layer names on features, and their colours."""
from qgis.core import (QgsCategorizedSymbolRenderer, QgsFeatureRequest, QgsRendererCategory,
                       QgsSingleSymbolRenderer, QgsSymbol)
from qgis.PyQt.QtGui import QColor

from ..core import compact
from .values import is_null

# set once this plugin has coloured a layer, so that a look the user chose later stays
COLOURED = "rq/compactColours"
CATEGORY_LIMIT = 1_000


def show_field(layer) -> None:
    """The Rhino layer column is visible, named plainly and not editable: moving an
    object to another layer is done in Rhino."""
    index = layer.fields().indexOf(compact.FIELD)
    if index < 0:
        return
    layer.setFieldAlias(index, "Rhino layer")
    form = layer.editFormConfig()
    form.setReadOnly(index, True)
    layer.setEditFormConfig(form)


def names_of(layer, wanted=None) -> dict:
    """{feature id: stored Rhino layer path}, read without geometry."""
    request = QgsFeatureRequest().setFlags(QgsFeatureRequest.NoGeometry)
    request.setSubsetOfAttributes([compact.FIELD], layer.fields())
    if wanted is not None:
        request.setFilterFids(list(wanted))
    return {f.id(): ("" if is_null(f[compact.FIELD]) else str(f[compact.FIELD]))
            for f in layer.getFeatures(request)}


def _ours(layer) -> bool:
    renderer = layer.renderer()
    if isinstance(renderer, QgsCategorizedSymbolRenderer):
        return renderer.classAttribute() == compact.FIELD
    return isinstance(renderer, QgsSingleSymbolRenderer) and not layer.customProperty(COLOURED)


def colour(layer, colours) -> bool:
    """One legend entry per Rhino layer, in that layer's Rhino colour. Ticking entries
    off in the legend hides those Rhino layers. ``colours``: {path: "r,g,b"}."""
    index = layer.fields().indexOf(compact.FIELD)
    if index < 0 or not _ours(layer):
        return False
    paths = sorted(str(v) for v in layer.uniqueValues(index) if not is_null(v))
    if not paths or len(paths) > CATEGORY_LIMIT:
        return False
    old = layer.renderer()
    kept = {}
    if isinstance(old, QgsCategorizedSymbolRenderer):
        kept = {str(c.value()): c for c in old.categories()}
        if set(paths) <= set(kept):
            return False
    categories = []
    for path in paths:
        if path in kept:  # keeps the user's colour and tick
            categories.append(QgsRendererCategory(kept[path]))
            continue
        symbol = QgsSymbol.defaultSymbol(layer.geometryType())
        if path in colours:
            symbol.setColor(QColor(*(int(v) for v in colours[path].split(","))))
        categories.append(QgsRendererCategory(path, symbol, path))
    renderer = QgsCategorizedSymbolRenderer(compact.FIELD, categories)
    if old is not None and old.orderByEnabled():
        renderer.setOrderBy(old.orderBy())
        renderer.setOrderByEnabled(True)
    layer.setRenderer(renderer)
    layer.setCustomProperty(COLOURED, True)
    layer.triggerRepaint()
    return True
