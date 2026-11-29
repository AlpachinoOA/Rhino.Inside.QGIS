"""Linking layers where they are ("Adopt", docs/05-SYNC.md, Links and layers).

The layers must already be in the GeoPackage that becomes the link file. They gain
the rq_ fields through the edit buffer; nothing else in them changes. The file is
backed up first.
"""
import os
import sqlite3
import uuid
from contextlib import closing

from qgis.core import NULL, QgsField, QgsMapLayerType, QgsWkbTypes

from ..core import validate
from . import crs as vcrs
from . import geometry as qgeometry


def source_of(layer):
    """(GeoPackage path, table name) of a layer, or ("", "")."""
    if layer.type() != QgsMapLayerType.VectorLayer or layer.providerType() != "ogr":
        return "", ""
    parts = layer.source().split("|")
    if not parts[0].lower().endswith(".gpkg"):
        return "", ""
    options = dict(p.split("=", 1) for p in parts[1:] if "=" in p)
    if "subset" in options:
        return "", ""
    table = options.get("layername", "")
    if not table:
        tables = _tables(parts[0])
        table = tables[0] if len(tables) == 1 else ""
    return parts[0], table


def same_file(a, b) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _tables(path):
    """Every table of a GeoPackage, in lower case."""
    if not os.path.isfile(path):
        return []
    with closing(sqlite3.connect(path)) as db:
        return [row[0] for row in db.execute("select table_name from gpkg_contents")]


def existing_names(path):
    if not os.path.isfile(path):
        return set()
    with closing(sqlite3.connect(path)) as db:
        return {row[0].lower() for row in db.execute("select name from sqlite_master where type='table'")}


def why_not(layer, path="", horizontal=None) -> str:
    """Empty when the layer can be linked in place, else the reason."""
    file, table = source_of(layer)
    if not file or not table:
        return "not a plain GeoPackage layer: copy it instead"
    if path and not same_file(file, path):
        return "it is in another file"
    if layer.subsetString():
        return "it shows a filtered subset"
    if layer.isEditable() and layer.isModified():
        return "it has unsaved edits"
    if not layer.isSpatial() or qgeometry.FAMILY_BY_TYPE.get(layer.geometryType()) is None:
        return "it has no supported geometry"
    if not QgsWkbTypes.hasZ(layer.wkbType()):
        return "it is two-dimensional, so heights from Rhino would be lost: copy it instead"
    if QgsWkbTypes.hasM(layer.wkbType()):
        return "it stores measure (M) values, which Rhino cannot keep: copy it instead"
    flat = vcrs.horizontal(layer.crs())
    if not flat.isValid() or flat.isGeographic():
        return "its coordinate system is not projected: copy it into a projected link instead"
    if horizontal is not None and flat != vcrs.horizontal(horizontal):
        return "its coordinate system differs from the link's: copy it instead"
    if any(f.name().lower().startswith("rq_") for f in layer.fields()):
        return "it already has rq_ fields (linked before?)"
    try:
        validate.table_name(table)
    except ValueError:
        return "its table name cannot be used in a link"
    return ""


def prepare(layer, system_fields):
    """Adds the link's fields and an identity per feature, through the edit buffer."""
    was_editable = layer.isEditable()
    if not was_editable and not layer.startEditing():
        raise ValueError(f"'{layer.name()}' cannot be edited.")
    try:
        for name, kind in system_fields:
            if not layer.addAttribute(QgsField(name, kind)):
                raise ValueError(f"Could not add '{name}' to '{layer.name()}'.")
        layer.updateFields()
        identity, origin = layer.fields().indexOf("rq_uuid"), layer.fields().indexOf("rq_origin")
        for feature in layer.getFeatures():
            layer.changeAttributeValue(feature.id(), identity, str(uuid.uuid4()), NULL)
            layer.changeAttributeValue(feature.id(), origin, "qgis", NULL)
        if not layer.commitChanges(not was_editable):
            raise ValueError(f"QGIS could not save '{layer.name()}': {'; '.join(layer.commitErrors())}")
    except Exception:
        if layer.isEditable():
            layer.rollBack()
        raise
    layer.updateFields()
