"""Creates a link GeoPackage. Source layers are copied ("Convert"), never modified."""
import os
import re
import uuid

from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsField,
                       QgsProject, QgsUnitTypes, QgsVectorFileWriter, QgsVectorLayer)
from qgis.PyQt.QtCore import QVariant

from ..core import compact as compacting
from ..core import linkstore
from ..core.model import Issue, Severity
from ..core.schema import Registry
from ..core.hashing import CHANGE_TOLERANCE_METRES
from . import adopt as adoption
from . import crs as vcrs
from . import geometry as qgeometry
from . import text_table
from .attributes import TYPE_OF_FIELD
from .values import to_text

SYSTEM_FIELDS = (("rq_uuid", QVariant.String), ("rq_origin", QVariant.String), ("rq_kind", QVariant.String),
                 ("rq_payload", QVariant.ByteArray), ("rq_payload_fmt", QVariant.String),
                 ("rq_meta", QVariant.String))
RHINO_ROOT = "QGIS"

class LinkCreationError(Exception):
    pass


def check_crs(crs: QgsCoordinateReferenceSystem) -> None:
    try:
        vcrs.check_horizontal(crs)
    except vcrs.CrsError as error:
        raise LinkCreationError(str(error))


def metres_per_unit(crs) -> float:
    return vcrs.metres_per_unit(crs)


def safe_table_name(name: str, taken) -> str:
    base = re.sub(r"[^\w]+", "_", name, flags=re.UNICODE).strip("_") or "layer"
    if base.lower().startswith(("rq_", "gpkg_", "sqlite_", "rtree_")):
        base = "layer_" + base
    candidate, number = base, 2
    while candidate.lower() in taken:
        candidate, number = f"{base}_{number}", number + 1
    taken.add(candidate.lower())
    return candidate


def _memory_layer(family, crs, source_fields, curves=False):
    layer = QgsVectorLayer(qgeometry.storage_type(family, curves), "rq", "memory")
    layer.setCrs(crs)
    fields = list(source_fields) + [QgsField(name, kind) for name, kind in SYSTEM_FIELDS]
    layer.dataProvider().addAttributes(fields)
    layer.updateFields()
    return layer


def _copy_fields(source, issues):
    """(source name, new field) pairs. ``fid`` is reserved by GeoPackage."""
    pairs, taken = [], {"fid", "geom"}
    for item in source.fields():
        name = item.name()
        if name.lower().startswith("rq_"):
            issues.append(Issue(Severity.WARNING, "W_RESERVED_FIELD",
                                f"{source.name()}: field '{name}' uses the reserved rq_ prefix and was not copied."))
            continue
        new_name = name
        if name.lower() == "fid":
            new_name = "source_fid"
        number = 2
        while new_name.lower() in taken:
            new_name, number = f"{name}_{number}", number + 1
        taken.add(new_name.lower())
        copy = QgsField(item)
        copy.setName(new_name)
        pairs.append((name, copy))
    return pairs


def _convert(source, family, crs, issues, height_metres, curves):
    pairs = _copy_fields(source, issues)
    target = _memory_layer(family, crs, [f for _, f in pairs], curves)
    converter = vcrs.Converter(source.crs(), vcrs.vertical(source.crs(), source), crs, vcrs.vertical(crs),
                               height_metres)
    features, skipped = [], 0
    for feature in source.getFeatures():
        shape = feature.geometry()
        try:
            if not shape.isNull():
                converter.apply(shape)
            converted = qgeometry.from_qgis(shape)
        except Exception:
            skipped += 1
            continue
        copy = QgsFeature(target.fields())
        copy.setGeometry(qgeometry.to_qgis(converted, curves))
        for old, new in pairs:
            value = feature[old]
            # fid is written as an ordinary number; complex values become text
            copy[new.name()] = value if not isinstance(value, (list, dict)) else to_text(value)
        copy["rq_uuid"] = str(uuid.uuid4())
        copy["rq_origin"] = "qgis"
        features.append(copy)
    if any(vertex.is3D() for feature in features[:200] for vertex in feature.geometry().vertices()
           if abs(vertex.z()) > 0):
        issues.extend(Issue(Severity.WARNING, "W_HEIGHTS" if "eight" in note else "W_TRANSFORM",
                            f"{source.name()}: {note}") for note in converter.notes)
    if skipped:
        issues.append(Issue(Severity.WARNING, "W_SKIPPED_FEATURES",
                            f"{source.name()}: {skipped} feature(s) with empty or unsupported geometry "
                            "were not copied."))
    ok, _ = target.dataProvider().addFeatures(features)
    if not ok:
        raise LinkCreationError(f"Could not copy the features of '{source.name()}'.")
    return target


def _write(layer, path, table, first):
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = "GPKG"
    options.layerName = table
    options.actionOnExistingFile = (QgsVectorFileWriter.CreateOrOverwriteFile if first
                                    else QgsVectorFileWriter.CreateOrOverwriteLayer)
    outcome = QgsVectorFileWriter.writeAsVectorFormatV3(
        layer, path, QgsProject.instance().transformContext(), options)
    if outcome[0] != QgsVectorFileWriter.NoError:
        raise LinkCreationError(f"Could not write '{table}': {outcome[1]}")


def _write_all(layers, path, new_file, report=None):
    """``layers``: [(table, memory layer)]. A model can have hundreds of Rhino layers, and
    QGIS's writer takes longer with every table already in the file. So it writes one
    empty table of each shape, and the others are copies of those, made through GDAL in
    one transaction."""
    templates, copies, done = {}, [], 0

    def tick():
        if report is not None:
            report("Creating the QGIS layers", done, len(layers))

    for table, layer in layers:
        shape = (int(layer.wkbType()), tuple((f.name(), int(f.type())) for f in layer.fields()))
        if layer.featureCount() == 0 and shape in templates:
            copies.append((table, templates[shape]))
            continue
        tick()
        _write(layer, path, table, new_file and done == 0)
        done += 1
        if layer.featureCount() == 0:
            templates[shape] = table
    if copies:
        _copy_tables(path, copies, lambda number: report and report("Creating the QGIS layers", done + number,
                                                                    len(layers)))


def _copy_tables(path, copies, tick):
    """``copies``: [(new table, existing empty table to copy)]."""
    from osgeo import ogr

    source = ogr.Open(path, 1)
    if source is None:
        raise LinkCreationError("The new link file cannot be opened.")
    try:
        source.StartTransaction()
        for number, (table, like) in enumerate(copies):
            if number % 10 == 0:
                tick(number)
            original = source.GetLayerByName(like)
            definition = original.GetLayerDefn()
            made = source.CreateLayer(table, original.GetSpatialRef(), original.GetGeomType(),
                                      [f"GEOMETRY_NAME={original.GetGeometryColumn()}",
                                       f"FID={original.GetFIDColumn()}"])
            if made is None:
                raise LinkCreationError(f"Could not create the layer '{table}'.")
            for index in range(definition.GetFieldCount()):
                if made.CreateField(definition.GetFieldDefn(index)) != 0:
                    raise LinkCreationError(f"Could not create the fields of '{table}'.")
        source.CommitTransaction()
    finally:
        original = definition = made = None
        source = None  # closes the file


def create_empty_layer(path, table, family, crs, curves=False):
    """Adds an empty linked-layer table to an existing link GeoPackage."""
    _write(_memory_layer(family, crs, [], curves), path, table, False)


def create_link(path, crs, origin, rhino_metres_per_unit, rhino_units, sources=(), rhino_layers=(),
                proxy_mode="surface", quality="standard", new_keys="ask", vertical=None, height_unit="",
                curves=True, adopt=(), all_layers=False, report=None, compact=False):
    """``sources`` are QGIS vector layers to copy. ``rhino_layers`` are families
    ("point", "line", "polygon") to create empty for objects drawn in Rhino.

    Returns (path, issues).
    """
    check_crs(crs)
    up = vertical if vertical is not None else vcrs.vertical(crs)
    try:
        vcrs.check_vertical(up)
        crs = vcrs.combine(crs, up)
        height_metres = vcrs.height_metres(crs, up, height_unit)
    except vcrs.CrsError as error:
        raise LinkCreationError(str(error))
    adopt = list(adopt)
    if not adopt and os.path.exists(path):
        raise LinkCreationError("Choose a new file name; existing files are never overwritten.")
    if not sources and not rhino_layers and not adopt:
        raise LinkCreationError("Choose at least one layer.")
    if adopt:
        if not os.path.isfile(path):
            raise LinkCreationError("To link layers in place, choose the GeoPackage that holds them.")
        if "rq_link" in adoption.existing_names(path):
            raise LinkCreationError("This GeoPackage already holds a link. Open it instead.")
        for layer in adopt:
            reason = adoption.why_not(layer, path, crs)
            if reason:
                raise LinkCreationError(f"'{layer.name()}' cannot be linked in place: {reason}.")
        if len({adoption.source_of(layer)[1].lower() for layer in adopt}) != len(adopt):
            raise LinkCreationError("A table was chosen twice.")
    scale = metres_per_unit(crs) / rhino_metres_per_unit
    z_scale = height_metres / rhino_metres_per_unit
    issues, planned, taken = [], [], {text_table.TABLE} | (adoption.existing_names(path) if adopt else set())
    for source in sources:
        family = qgeometry.FAMILY_BY_TYPE.get(source.geometryType())
        if family is None:
            raise LinkCreationError(f"'{source.name()}' has no supported geometry type.")
        if not source.crs().isValid():
            raise LinkCreationError(f"'{source.name()}' has no coordinate system.")
        table = safe_table_name(source.name(), taken)
        planned.append((linkstore.LinkedLayer(table, family, f"{RHINO_ROOT}::{table}"),
                        _convert(source, family, crs, issues, height_metres, curves)))
    compact_paths = []
    if compact:  # one layer per kind, whatever the number of Rhino layers
        compact_paths = sorted({e[1] for e in rhino_layers if isinstance(e, tuple) and e[1]
                                and not e[1].startswith(f"{RHINO_ROOT}::rhino_")})
        all_layers = all_layers or not compact_paths
        for family in ("point", "line", "polygon"):
            table = safe_table_name(f"rhino_{family}s", taken)
            planned.append((linkstore.LinkedLayer(table, family, compacting.ANY),
                            _memory_layer(family, crs, [QgsField(compacting.FIELD, QVariant.String)], curves)))
        rhino_layers = []
    for entry in rhino_layers:
        family, rhino_path = entry if isinstance(entry, tuple) else (entry, "")
        if rhino_path.startswith(f"{RHINO_ROOT}::rhino_") or not rhino_path:
            table = safe_table_name(f"rhino_{family}s", taken)
        else:  # named after the Rhino layer; several kinds on it get several tables
            leaf = rhino_path.split("::")[-1]
            several = sum(1 for e in rhino_layers if isinstance(e, tuple) and e[1] == rhino_path) > 1
            table = safe_table_name(f"{leaf}_{family}s" if several else leaf, taken)
        planned.append((linkstore.LinkedLayer(table, family, rhino_path or f"{RHINO_ROOT}::{table}"),
                        _memory_layer(family, crs, [], curves)))
    adopted = []
    for layer in adopt:
        table = adoption.source_of(layer)[1]
        family = qgeometry.FAMILY_BY_TYPE[layer.geometryType()]
        adopted.append((linkstore.LinkedLayer(table, family, f"{RHINO_ROOT}::{table}"), layer))
    backup = linkstore.backup(path, ".before-link.bak") if adopt else ""
    try:
        for _, layer in adopted:
            adoption.prepare(layer, SYSTEM_FIELDS)
        _write_all([(info.table, layer) for info, layer in planned], path, not adopt, report)
        settings = linkstore.LinkSettings(
            link_id=str(uuid.uuid4()), crs=vcrs.as_text(crs), origin=tuple(origin),
            vertical_crs=vcrs.as_text(up), z_unit_scale=z_scale,
            unit_scale=scale, rhino_units=rhino_units, tolerance=CHANGE_TOLERANCE_METRES / metres_per_unit(crs),
            proxy_mode=proxy_mode, quality=quality, new_keys=new_keys, curves=curves,
            all_layers=bool(all_layers), draw_by_height=True, compact_paths=compact_paths)
        schema = Registry()
        planned += adopted
        for info, layer in planned:
            for field in layer.fields():
                if not field.name().lower().startswith("rq_") and field.name().lower() != "fid":
                    schema.add(info.table, field.name(), field.name(), TYPE_OF_FIELD.get(field.type(), "text"))
        text_table.create_table(path)
        linkstore.create(path, settings, [info for info, _ in planned], schema)
    except Exception as error:
        if adopt:  # the user's own file: never delete it
            raise LinkCreationError(f"{error} A copy of the file as it was is at {backup}.")
        if os.path.exists(path):  # created by this call: do not leave half a link
            try:
                os.remove(path)
            except OSError:
                pass
        raise
    return path, issues
