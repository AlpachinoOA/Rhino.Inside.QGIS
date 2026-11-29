"""Draw by height: higher things on top on the 2D map, as in a top view.

Within a layer QGIS sorts the features each time it draws. Between layers it can only
draw one whole layer over another, so the linked layers are put in order of their
typical height; layers whose objects interleave cannot both be right.
"""
import logging

from qgis.core import QgsFeatureRequest, QgsProject, QgsWkbTypes

log = logging.getLogger(__name__)

EXPRESSION = "z_max($geometry)"
FEATURE_LIMIT = 50_000  # sorting makes every redraw slower: very large layers are left alone
# moving layers one by one in QGIS's layer list gets very slow when there are many
LAYER_LIMIT = 60
SAMPLE = 1_000  # features looked at to find a layer's typical height
REMEMBERED = "rq/drawOrder"
# at the same height, points lie over lines and lines over surfaces
FAMILY_RANK = {QgsWkbTypes.PointGeometry: 2, QgsWkbTypes.LineGeometry: 1}


def _is_ours(renderer) -> bool:
    clauses = renderer.orderBy().list()
    return len(clauses) == 1 and clauses[0].expression().expression() == EXPRESSION


def order_features(layer, on=True) -> bool:
    """Switches height sorting on or off for one layer. A drawing order the user set is
    left as it is. Returns whether anything changed."""
    renderer = layer.renderer()
    if renderer is None or not layer.isSpatial():
        return False
    if renderer.orderByEnabled() and not _is_ours(renderer):
        return False  # the user's own order
    active = renderer.orderByEnabled()
    wanted = bool(on) and layer.featureCount() <= FEATURE_LIMIT
    if wanted == active:
        return False
    changed = renderer.clone()
    if wanted:
        changed.setOrderBy(QgsFeatureRequest.OrderBy([QgsFeatureRequest.OrderByClause(EXPRESSION, True)]))
    changed.setOrderByEnabled(wanted)
    layer.setRenderer(changed)
    layer.triggerRepaint()
    return True


def height_of(layer):
    """The middle value of the tops of (up to SAMPLE) features, or None."""
    request = QgsFeatureRequest().setNoAttributes().setLimit(SAMPLE)
    tops = []
    for feature in layer.getFeatures(request):
        geometry = feature.geometry()
        if not geometry.isNull():
            box = geometry.constGet().boundingBox3D()
            tops.append(box.zMaximum())
    tops = sorted(t for t in tops if t == t)  # drops "no height"
    return tops[len(tops) // 2] if tops else None


def order_layers(layers, group_name) -> bool:
    """Puts the linked layers of the plugin's group in order of height, highest on top.
    Other layers keep their places. When the user has rearranged them since the last
    time, their arrangement stays. Returns whether the tree changed."""
    if len(layers) > LAYER_LIMIT:
        return False
    group = QgsProject.instance().layerTreeRoot().findGroup(group_name)
    if group is None:
        return False
    wanted_ids = {layer.id() for layer in layers}
    nodes = [(position, node) for position, node in enumerate(group.children())
             if getattr(node, "layerId", None) and node.layerId() in wanted_ids]
    if len(nodes) < 2:
        return False
    current = [node.layerId() for _, node in nodes]
    before = str(group.customProperty(REMEMBERED, "") or "").split(",")
    known = [i for i in before if i in current]
    if known and [i for i in current if i in known] != known:
        return False

    def rank(layer):
        height = height_of(layer)
        return (height if height is not None else float("-inf"), FAMILY_RANK.get(layer.geometryType(), 0))

    by_id = {layer.id(): layer for layer in layers}
    ranked = {i: rank(by_id[i]) for i in current}
    wanted = sorted(current, key=lambda i: ranked[i], reverse=True)  # equal layers keep their order
    group.setCustomProperty(REMEMBERED, ",".join(wanted))
    if wanted == current:
        return False
    positions = [position for position, _ in nodes]
    for index, layer_id in enumerate(wanted):
        here = positions[index]
        if group.children()[here].layerId() != layer_id:
            there = next(p for p in positions[index + 1:] if group.children()[p].layerId() == layer_id)
            _swap(group, here, there)
    return True


def _swap(group, first, second):
    """Exchanges two nodes (``first`` before ``second``); every other node keeps its
    place. Both copies go in before either original goes: QGIS drops a layer the moment
    no node shows it."""
    one, other = group.children()[first].clone(), group.children()[second].clone()
    group.insertChildNode(first, other)  # the originals move one down
    group.insertChildNode(second + 1, one)  # just before the second original
    group.removeChildNode(group.children()[first + 1])
    group.removeChildNode(group.children()[second + 1])
