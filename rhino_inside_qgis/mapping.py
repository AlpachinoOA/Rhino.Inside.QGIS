"""Changing which layers a link covers (docs/05-SYNC.md, Layer and structure changes).
Nothing is ever deleted: unlinking keeps the data on both sides. Needs QGIS and Rhino.
"""
import math
import os
from .app.controller import HostError
from .core import compact
from .core import linkstore, texts, validate
from .core.model import LAYER_TARGET
from .qgis_adapter import crs as vcrs
from .qgis_adapter.adopt import existing_names
from .qgis_adapter.attributes import TYPE_OF_FIELD
from .qgis_adapter.text_table import UNLINKED
from .qgis_adapter.create import LinkCreationError, _convert, _write, create_empty_layer, safe_table_name


def _check_path(path):
    try:
        validate.rhino_path(path)
    except ValueError:
        raise HostError("E_MAPPING", "Give a Rhino layer path such as Site::Roads.")


def _table_name(link, base):
    taken = existing_names(link.path) | {t.lower() for t in link.qgis.info}
    return safe_table_name(base, taken)


def _require_clean(link):
    for layer in link.qgis.all_layers():
        if layer.isEditable() and layer.isModified():
            raise HostError("E_MAPPING", f"Save or discard the edits in '{layer.name()}' first.")


def _require_synced(link, uuids):
    plan = link.preview()
    if any(a.operation.uuid in uuids for a in plan.actions) or any(c.uuid in uuids for c in plan.conflicts):
        raise HostError("E_MAPPING", "Push or pull until this layer matches on both sides first.")


def _register(link, info):
    linkstore.add_layer(link.path, info)
    link.qgis.attach_layer(info)
    if info not in link.layers:
        link._layer_added(info)


def add_layer(link, family="", rhino_path="", source=None, name="", issues=None) -> str:
    """A new empty layer for Rhino objects, or a copy of a QGIS layer. Returns the table.
    What could not be copied is added to ``issues``."""
    from qgis.core import QgsProject

    link.qgis.take_issues()
    if source is not None:
        from .qgis_adapter.geometry import FAMILY_BY_TYPE

        family = FAMILY_BY_TYPE.get(source.geometryType())
        if family is None or not source.crs().isValid():
            raise HostError("E_MAPPING", f"'{source.name()}' has no supported geometry or coordinate system.")
        if source.id() in {layer.id() for layer in link.qgis.all_layers()}:
            raise HostError("E_MAPPING", f"'{source.name()}' is already part of the link.")
    if family not in ("point", "line", "polygon"):
        raise HostError("E_MAPPING", "Choose points, lines or polygons.")
    table = _table_name(link, name or (source.name() if source is not None else f"rhino_{family}s"))
    rhino_path = rhino_path or f"QGIS::{table}"
    _check_path(rhino_path)
    if any(i.rhino_path == rhino_path and i.family == family for i in link.layers):
        raise HostError("E_MAPPING", f"'{rhino_path}' already has a linked {family} layer.")
    settings = link.settings
    crs = vcrs.from_text(settings.crs)
    issues = [] if issues is None else issues
    try:
        if source is None:
            create_empty_layer(link.path, table, family, crs, settings.curves)
        else:
            from .rhino_adapter.side import metres_per_unit

            height_metres = (settings.frame.z_scale * metres_per_unit(link.rhino.document()))
            layer = _convert(source, family, crs, issues, height_metres, settings.curves)
            _write(layer, link.path, table, False)
    except (LinkCreationError, vcrs.CrsError) as error:
        raise HostError("E_MAPPING", str(error))
    info = linkstore.LinkedLayer(table, family, rhino_path)
    _register(link, info)
    fields = link.qgis.layers[table].fields()
    for field in fields:
        if not field.name().lower().startswith("rq_") and field.name().lower() != "fid" \
                and not link.state.schema.by_key(table, field.name()):
            link.state.schema.add(table, field.name(), field.name(), TYPE_OF_FIELD.get(field.type(), "text"))
    linkstore.save_state(link.path, link.state)
    QgsProject.instance().layerTreeRoot()
    return table


IMPORT_GROUP = "Imported"


def import_file(link, path, issues=None):
    """Copies a shapefile into the link as a new linked layer on its own Rhino layer.
    The file itself is only read. Returns (table, number of features)."""
    from qgis.core import QgsVectorLayer

    path = str(path).strip().strip('"')
    if not path.lower().endswith(".shp") or not os.path.isfile(path):
        raise HostError("E_IMPORT", f"'{path}' is not an existing .shp file.")
    base = os.path.splitext(os.path.basename(path))[0]
    source = QgsVectorLayer(path, base, "ogr")
    if not source.isValid():
        raise HostError("E_IMPORT", f"'{base}.shp' cannot be read. Its .shx and .dbf files must be next to it.")
    if not source.crs().isValid():
        raise HostError("E_IMPORT", f"'{base}.shp' does not say which coordinate system it uses: its .prj file "
                                    "is missing or unreadable. Add the .prj file, then import again.")
    table = _table_name(link, base)
    table = add_layer(link, "", f"{IMPORT_GROUP}::{table}", source, name=table, issues=issues)
    layer = link.qgis.layers[table]
    return table, layer.featureCount()


def distance_from_origin(link, table) -> float:
    """Metres from Rhino's 0,0 to the farthest corner of a linked layer; Rhino draws and
    models poorly far from there. 0 when the model is in map coordinates on purpose."""
    from .qgis_adapter.crs import metres_per_unit_of

    layer = link.qgis.layers[table]
    layer.updateExtents()
    box = layer.extent()
    if box.isNull() or not box.isFinite():
        return 0.0
    east, north = link.settings.frame.origin[:2]
    far = max(math.hypot(x - east, y - north) for x in (box.xMinimum(), box.xMaximum())
              for y in (box.yMinimum(), box.yMaximum()))
    return far * metres_per_unit_of(layer.crs())


def _tables_on(link, rhino_path):
    if rhino_path in (compact.ANY, compact.LABEL):
        raise HostError("E_MAPPING", "A compact layer holds many Rhino layers, so it cannot be unlinked or moved "
                                     "as one. Rename or reorganise the layers in Rhino instead.")
    found = [i for i in link.layers if i.rhino_path == rhino_path]
    if not found:
        raise HostError("E_MAPPING", f"'{rhino_path}' is not a linked Rhino layer.")
    return found


def _identities(link, tables):
    return {u for table in tables for u in link.qgis.identities_in(table).values()}


def unlink(link, rhino_path) -> int:
    """Takes a Rhino layer and its QGIS layers out of the link. Both keep their data.
    Returns how many objects were unlinked."""
    infos = _tables_on(link, rhino_path)
    if len(infos) == len(link.layers):
        raise HostError("E_MAPPING", "This is the only linked layer. Close the link instead.")
    _require_clean(link)
    tables = [i.table for i in infos]
    uuids = _identities(link, tables)
    _require_synced(link, uuids)
    present = {r.uuid for r in link.rhino.snapshot(uuids)}
    if link.rhino.locked(present):
        raise HostError("E_MAPPING", "Some of its Rhino objects are locked or hidden.")
    linkstore.backup(link.path, ".before-unlink.bak")
    if link.settings.all_layers:  # otherwise its objects would be linked again at the next sync
        link.set_all_layers(False)
    link.leave_out(rhino_path)
    for uuid in present:
        link.rhino.detach(uuid)  # without its tags an object is plain Rhino geometry again
    text = texts.text_uuid(link.settings.link_id, LAYER_TARGET + rhino_path)
    for uuid in uuids | {text}:
        link.state.baselines.pop(uuid, None)
    for item in link.state.schema.all():
        if item.table in tables:
            link.state.schema.remove(item.attr_id)
    link.qgis.retarget_text(LAYER_TARGET + rhino_path, UNLINKED + rhino_path)
    for table in tables:
        link.qgis.detach_layer(table)
    link.layers[:] = [i for i in link.layers if i.table not in tables]
    linkstore.set_layers(link.path, link.layers)
    link.rhino.set_layers(link.layers)
    if link.settings.layer_directions:
        for table in tables:
            if table in link.settings.layer_directions:
                link.set_layer_direction_unchecked(table)
    link._remember_identity()
    linkstore.save_state(link.path, link.state)
    link.qgis.take_issues()
    link.rhino.take_issues()
    return len(present)


def move(link, old_path, new_path) -> int:
    """Points a linked Rhino layer at another path, moving its objects and layer text."""
    infos = _tables_on(link, old_path)
    _check_path(new_path)
    if new_path == old_path or any(i.rhino_path == new_path for i in link.layers):
        raise HostError("E_MAPPING", "Choose a Rhino layer that is not linked yet.")
    _require_clean(link)
    uuids = _identities(link, [i.table for i in infos])
    text = texts.text_uuid(link.settings.link_id, LAYER_TARGET + old_path)
    _require_synced(link, uuids | {text})
    if link.rhino.locked(uuids):
        raise HostError("E_MAPPING", "Some of its Rhino objects are locked or hidden.")
    linkstore.backup(link.path, ".before-remap.bak")
    moved = link.rhino.move_to_layer(uuids, new_path)
    link.rhino.move_layer_text(old_path, new_path)
    link.qgis.retarget_text(LAYER_TARGET + old_path, LAYER_TARGET + new_path)
    replaced = [linkstore.LinkedLayer(i.table, i.family, new_path) if i.rhino_path == old_path else i
                for i in link.layers]
    link.layers[:] = replaced
    for info in replaced:
        link.qgis.info[info.table] = info
    linkstore.set_layers(link.path, replaced)
    link.rhino.set_layers(replaced)
    link.state.baselines.pop(text, None)  # the text is the same: the next sync records it anew
    link._remember_identity()
    linkstore.save_state(link.path, link.state)
    link.qgis.take_issues()
    link.rhino.take_issues()
    return moved
