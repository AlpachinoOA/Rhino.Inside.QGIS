"""Reading a shapefile as Rhino geometry with its key-values (docs/03-GEOMETRY.md,
Shapefiles). Used for the import that needs no link, and by Grasshopper.

QGIS reads the file; the file is never written. Every feature that cannot become Rhino
geometry is reported with its number and the reason.
"""
import os
from typing import NamedTuple

from .core.transform import LinkFrame

FEATURE_LIMIT = 200_000
FAR_METRES = 20_000
# remembered in the Rhino file, so that later imports line up with the first
ORIGIN_KEY, CRS_KEY = "rq_shp_origin", "rq_shp_crs"


class ShapefileError(ValueError):
    pass


class Feature(NamedTuple):
    number: int  # the feature's id in the file
    pieces: list  # rhino_adapter.geometry.Piece
    values: dict  # key -> text; empty values are left out


class Reading(NamedTuple):
    name: str
    keys: list
    features: list
    problems: list  # readable, one per feature or field that could not be taken over
    notes: list


def open_layer(path):
    from qgis.core import QgsVectorLayer

    path = str(path).strip().strip('"')
    if not path.lower().endswith(".shp") or not os.path.isfile(path):
        raise ShapefileError(f"'{path}' is not an existing .shp file.")
    name = os.path.splitext(os.path.basename(path))[0]
    layer = QgsVectorLayer(path, name, "ogr")
    if not layer.isValid():
        raise ShapefileError(f"'{name}.shp' cannot be read. Its .shx and .dbf files must be next to it.")
    return layer


def _stored_placement(document):
    origin = document.Strings.GetValue(ORIGIN_KEY)
    if not origin:
        return None, ""
    try:
        east, north = (float(v) for v in str(origin).split(";"))
    except ValueError:
        return None, ""
    return (east, north, 0.0), str(document.Strings.GetValue(CRS_KEY) or "")


def placement(layer, document, metres_per_model_unit, link=None):
    """(frame, target CRS or None, notes, origin to remember or None). With a link its
    placement is used. Without one, coordinates stay as they are unless that would put
    the data far from Rhino's 0,0, where Rhino works poorly."""
    from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsPointXY, QgsProject,
                           QgsUnitTypes)

    from .qgis_adapter import crs as vcrs

    if link is not None:
        settings = link.settings
        return settings.frame, vcrs.horizontal(vcrs.from_text(settings.crs)), \
            ["Placed with the open link's coordinate system and origin."], None
    notes = []
    stored, stored_crs = _stored_placement(document)
    source, target = layer.crs(), None
    if not source.isValid():
        notes.append("The file has no .prj, so its numbers are used as they are, taken to be metres.")
    elif stored_crs:
        target = QgsCoordinateReferenceSystem(stored_crs)
    elif source.isGeographic():
        centre = layer.extent().center()
        zone = int((centre.x() + 180) // 6) % 60 + 1
        target = QgsCoordinateReferenceSystem(f"EPSG:{(32600 if centre.y() >= 0 else 32700) + zone}")
        notes.append(f"The file is in latitude and longitude; it was converted to {target.authid()}.")
    used = target if target is not None and target.isValid() else source
    per_unit = 1.0
    if used.isValid():
        per_unit = QgsUnitTypes.fromUnitToUnitFactor(used.mapUnits(), QgsUnitTypes.DistanceMeters)
    origin, remember = stored, None
    if origin is None:
        box = layer.extent()
        if target is not None and source.isValid() and target != source:
            box = QgsCoordinateTransform(source, target, QgsProject.instance()).transformBoundingBox(box)
        far = max(abs(box.xMinimum()), abs(box.xMaximum()), abs(box.yMinimum()), abs(box.yMaximum())) * per_unit
        if far > FAR_METRES:
            corner = QgsPointXY(box.xMinimum(), box.yMinimum())
            origin = (corner.x() // 100 * 100.0, corner.y() // 100 * 100.0, 0.0)
            notes.append(f"To keep the model near 0,0, Rhino's 0,0 stands for {origin[0]:.0f}, {origin[1]:.0f}. "
                         "This is saved in the Rhino file, so later imports line up.")
        else:
            origin = (0.0, 0.0, 0.0)
        remember = (origin, used.authid() if used.isValid() else "")
    else:
        notes.append(f"Lined up with the earlier import: Rhino's 0,0 is {origin[0]:.0f}, {origin[1]:.0f}.")
    scale = per_unit / metres_per_model_unit
    return LinkFrame(origin=origin, unit_scale=scale), target if target and target.isValid() else None, notes, remember


def read(path, document, metres_per_model_unit, link=None, limit=FEATURE_LIMIT):
    """(Reading, placement to remember or None). Changes nothing."""
    from qgis.core import QgsCoordinateTransform, QgsProject

    from .qgis_adapter import geometry as qgeometry
    from .qgis_adapter.values import is_null, to_text
    from .rhino_adapter.geometry import Unsupported, build_pieces

    layer = open_layer(path)
    frame, target, notes, remember = placement(layer, document, metres_per_model_unit, link)
    change = None
    if target is not None and layer.crs().isValid() and target != layer.crs():
        change = QgsCoordinateTransform(layer.crs(), target, QgsProject.instance())
    keys, problems = [], []
    for field in layer.fields():
        if field.name().lower().startswith("rq_"):
            problems.append(f"Field '{field.name()}' uses the reserved rq_ prefix and was left out.")
        else:
            keys.append(field.name())
    features = []
    for feature in layer.getFeatures():
        if len(features) >= limit:
            problems.append(f"Only the first {limit:,} features were read.")
            break
        number = feature.id()
        shape = feature.geometry()
        if shape.isNull() or shape.isEmpty():
            problems.append(f"Feature {number}: it has no geometry.")
            continue
        try:
            if change is not None:
                shape.transform(change)
            pieces = build_pieces(qgeometry.from_qgis(shape), frame, document.ModelAbsoluteTolerance)
        except (qgeometry.Unsupported, Unsupported, ValueError) as error:
            problems.append(f"Feature {number}: {error}.")
            continue
        except Exception as error:  # e.g. a coordinate that cannot be transformed
            problems.append(f"Feature {number}: {type(error).__name__}: {error}.")
            continue
        values = {}
        for key in keys:
            value = feature[key]
            if not is_null(value):
                text = to_text(value)
                if text not in (None, ""):
                    values[key] = str(text)
        features.append(Feature(number, pieces, values))
    return Reading(layer.name(), keys, features, problems, notes), remember


def add_to_rhino(reading, document, remember=None) -> dict:
    """The read features as Rhino objects on ``Imported::<name>``, in one undo step."""
    import Rhino
    from System import Guid
    from System.Collections.Generic import List

    def layer_index(path):
        index = document.Layers.FindByFullPath(path, -1)
        if index >= 0:
            return index
        parent, current = Guid.Empty, ""
        for part in path.split("::"):
            current = f"{current}::{part}" if current else part
            index = document.Layers.FindByFullPath(current, -1)
            if index < 0:
                layer = Rhino.DocObjects.Layer()
                layer.Name, layer.ParentLayerId = part, parent
                index = document.Layers.Add(layer)
                if index < 0:
                    raise ShapefileError(f"Rhino could not create the layer '{current}'.")
            parent = document.Layers[index].Id
        return index

    if not reading.features:
        raise ShapefileError("Nothing could be imported. " + " ".join(reading.problems[:5]))
    safe = "".join("_" if c in ':{}' else c for c in reading.name).strip() or "shapefile"
    problems, made, objects = list(reading.problems), 0, 0
    undo = document.BeginUndoRecord("Import shapefile")
    try:
        index = layer_index(f"Imported::{safe}")
        for feature in reading.features:
            attributes = Rhino.DocObjects.ObjectAttributes()
            attributes.LayerIndex = index
            for key, value in feature.values.items():
                attributes.SetUserString(key, value)
            added = List[Guid]()
            for piece in feature.pieces:
                identity = document.Objects.Add(piece.geometry, attributes)
                if identity != Guid.Empty:
                    added.Add(identity)
            if added.Count < len(feature.pieces):
                problems.append(f"Feature {feature.number}: Rhino refused "
                                f"{len(feature.pieces) - added.Count} of its shapes.")
            if added.Count > 1:
                document.Groups.Add(added)
            made += added.Count > 0
            objects += added.Count
        if remember is not None:
            origin, crs = remember
            document.Strings.SetString(ORIGIN_KEY, f"{origin[0]!r};{origin[1]!r}")
            document.Strings.SetString(CRS_KEY, crs)
    finally:
        document.EndUndoRecord(undo)
    document.Views.Redraw()
    report = [f"Imported {made:,} feature(s) as {objects:,} object(s) onto the layer 'Imported::{safe}', "
              f"with {len(reading.keys)} key(s)."]
    report += reading.notes
    if problems:
        report.append(f"{len(problems)} problem(s):")
        report += [f"  {p}" for p in problems[:20]]
        if len(problems) > 20:
            report.append(f"  … and {len(problems) - 20} more.")
    return {"features": made, "objects": objects, "problems": problems, "report": "\n".join(report),
            "layer": f"Imported::{safe}"}
