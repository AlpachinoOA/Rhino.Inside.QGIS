"""One-click link from the Rhino window (docs/06-UI.md, New link from Rhino).

The model's own Rhino layers are linked where they are, so nothing has to be moved
onto special layers. Needs QGIS and a running Rhino.
"""
import math
import os
import sqlite3
from contextlib import closing

from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsPointXY,
                       QgsProject, QgsUnitTypes)

from .app.controller import HostError
from .qgis_adapter import crs as vcrs

ORDER = ("point", "line", "polygon")
# a model whose coordinates are this far from 0,0 was most likely drawn in map coordinates
MAP_COORDINATE_METRES = 20_000


def _family(geometry, document):
    """Which kind of QGIS layer an object needs; None when it cannot be linked."""
    import Rhino.Geometry as rg

    from .rhino_adapter import blocks, native

    if isinstance(geometry, rg.InstanceReferenceGeometry):
        return blocks.family(document, geometry.ParentIdefId)
    if isinstance(geometry, (rg.Point, rg.PointCloud, rg.TextDot, rg.TextEntity,
                             rg.LinearDimension, rg.AngularDimension, rg.RadialDimension)):
        return "point"
    if native.skip_reason(geometry):
        return None
    if isinstance(geometry, (rg.Curve, rg.Leader)):
        return "line"
    return "polygon"


def model_layers(document):
    """[{path, count, families}] for Rhino layers that hold objects which can be linked,
    and the plan box (xmin, ymin, xmax, ymax) of those objects."""
    import Rhino

    wanted = Rhino.DocObjects.ObjectEnumeratorSettings()
    wanted.NormalObjects = wanted.LockedObjects = wanted.HiddenObjects = True
    found, box = {}, None
    for obj in document.Objects.GetObjectList(wanted):
        if obj.Attributes.GetUserString("rq_raster"):
            continue  # a picture of a QGIS raster
        if obj.Attributes.GetUserString("rq_link"):
            continue  # belongs to another link
        family = _family(obj.Geometry, document)
        if family is None:
            continue
        path = str(document.Layers[obj.Attributes.LayerIndex].FullPath)
        entry = found.setdefault(path, {"path": path, "count": 0, "families": set()})
        entry["count"] += 1
        entry["families"].add(family)
        bounds = obj.Geometry.GetBoundingBox(True)
        if bounds.IsValid:
            low, high = bounds.Min, bounds.Max
            box = (low.X, low.Y, high.X, high.Y) if box is None else (
                min(box[0], low.X), min(box[1], low.Y), max(box[2], high.X), max(box[3], high.Y))
    layers = [dict(entry, families=[f for f in ORDER if f in entry["families"]])
              for _, entry in sorted(found.items())]
    return layers, box


def _usable(crs):
    flat = vcrs.horizontal(crs)
    return flat.isValid() and not flat.isGeographic()


def _degrees_wide(rect, source):
    try:
        return QgsCoordinateTransform(source, QgsCoordinateReferenceSystem("EPSG:4326"),
                                      QgsProject.instance()).transformBoundingBox(rect).width()
    except Exception:
        return 360.0


def _view():
    """(rectangle, coordinate system, "map" or "layers") of the place the user means: the QGIS map when it is zoomed to
    a region, else the extent of the project's layers; (None, None, "") when neither says anything."""
    from qgis.utils import iface

    best = None
    if iface is not None:
        canvas = iface.mapCanvas()
        if not canvas.extent().isEmpty():
            best = (canvas.extent(), canvas.mapSettings().destinationCrs(), "map")
    if best is not None and best[1].isValid() and _degrees_wide(best[0], best[1]) < 20:
        return best
    try:
        project = QgsProject.instance()
        full = project.viewSettings().fullExtent()
        if not full.isEmpty() and project.crs().isValid() and _degrees_wide(full, project.crs()) < 20:
            return full, project.crs(), "layers"
    except Exception:
        pass
    return best if best is not None else (None, None, "")


def _view_centre():
    """The centre of the place (see _view) as (point, coordinate system), or (None, None)."""
    rect, source, _ = _view()
    return (rect.center(), source) if rect is not None else (None, None)


def _transformed(point, source, target):
    return QgsCoordinateTransform(source, target, QgsProject.instance()).transform(QgsPointXY(point))


def _view_degrees():
    """(longitude, latitude) of the middle of a zoomed-in QGIS map, or None."""
    centre, source = _view_centre()
    if centre is None or not source.isValid():
        return None
    try:
        if not iface_shows_a_region():
            return None
        point = _transformed(centre, source, QgsCoordinateReferenceSystem("EPSG:4326"))
    except Exception:
        return None
    return (point.x(), point.y()) if abs(point.x()) > 0.5 or abs(point.y()) > 0.5 else None


def _candidates(words):
    """(code, name) of projected EPSG systems in QGIS's own database matching every word."""
    sql = ("select auth_id, description from tbl_srs where auth_name='EPSG' and is_geo=0 and deprecated=0")
    values = []
    for word in words:
        sql += " and (auth_id like ? or description like ?)"
        values += [word + "%", "%" + word + "%"]
    with closing(sqlite3.connect(QgsApplication.srsDatabaseFilePath())) as database:
        return [(str(code), str(name)) for code, name in database.execute(sql + " limit 2000", values)]


def _map_utm_codes(here):
    """EPSG codes of the UTM zone under the map and its two neighbours."""
    zone = int((here[0] + 180) // 6) % 60 + 1
    first = 32600 if here[1] >= 0 else 32700
    return {str(first + number) for number in (zone, zone % 60 + 1, (zone - 2) % 60 + 1)}


def crs_search(text, limit=12):
    """Suggestions for what has been typed so far, as in QGIS's own selector. Systems
    made for the area on the QGIS map come first. Each has {code, name, details, here}."""
    words = [w for w in str(text).upper().replace("EPSG:", " ").replace("EPSG", " ").split() if w][:6]
    here = _view_degrees()
    if words:
        found = _candidates(words)
        typed = words[0]
        found.sort(key=lambda c: (c[0] != typed, not c[0].startswith(typed), len(c[1]), c[1]))
        # looking up each one's area takes a moment: fewer while the search is still vague
        local = [c for c in found if here is not None and c[0] in _map_utm_codes(here)]
        found = local + [c for c in found if c not in local]
        found = found[:150 if len(" ".join(words)) >= 4 else 24]
    elif here is not None:  # nothing typed: the UTM zones that fit the map
        found = [c for code in sorted(_map_utm_codes(here)) for c in _candidates([code]) if c[0] == code]
    else:
        return []
    results = []
    for code, name in found:
        crs = QgsCoordinateReferenceSystem(f"EPSG:{code}")
        if not crs.isValid() or crs.isGeographic():
            continue
        area = crs.bounds()
        covers = here is not None and area.xMinimum() <= here[0] <= area.xMaximum() \
            and area.yMinimum() <= here[1] <= area.yMaximum()
        unit = QgsUnitTypes.toString(crs.mapUnits())
        details = (f"EPSG:{code}  {name}\nUnits: {unit}\nMade for longitude {area.xMinimum():.1f} to "
                   f"{area.xMaximum():.1f}, latitude {area.yMinimum():.1f} to {area.yMaximum():.1f}")
        if here is not None:
            details += "\nCovers the middle of your QGIS map." if covers else \
                "\nDoes NOT cover the middle of your QGIS map."
        results.append({"code": f"EPSG:{code}", "name": name, "details": details, "here": covers})
    results.sort(key=lambda r: (not (words and r["code"] == f"EPSG:{words[0]}"), not r["here"]))
    return results[:limit]


def suggested_crs():
    """(authority code or "", note). The project's system when it is projected, else the
    UTM zone under the middle of the QGIS map."""
    project = QgsProject.instance().crs()
    elsewhere = False
    if _usable(project):
        here = _view_degrees()
        try:
            area = project.bounds()
            elsewhere = here is not None and not area.isEmpty() and not area.contains(QgsPointXY(here[0], here[1]))
        except Exception:
            elsewhere = False
        if not elsewhere:
            return project.authid(), "from the QGIS project"
    centre, source = _view_centre()
    if centre is not None and source.isValid():
        try:
            degrees = _transformed(centre, source, QgsCoordinateReferenceSystem("EPSG:4326"))
        except Exception:
            degrees = None
        # the middle of an empty or whole-world view says nothing about where the project is
        if degrees is not None and (abs(degrees.x()) > 0.5 or abs(degrees.y()) > 0.5) \
                and abs(degrees.y()) < 84 and iface_shows_a_region():
            zone = int((degrees.x() + 180) // 6) % 60 + 1
            code = f"EPSG:{(32600 if degrees.y() >= 0 else 32700) + zone}"
            why = ""
            if elsewhere:
                why = f"your QGIS project uses {project.authid()}, which is made for another area than your map, so "
            if project.isValid() and vcrs.horizontal(project).isGeographic():
                why = f"your QGIS project uses {project.authid()} (degrees), which has no lengths for Rhino, so "
            return code, why + "the UTM zone under " + _place_name() + ": check it"
    return "", "type the EPSG code of a projected system, for example your UTM zone"


def iface_shows_a_region():
    """Whether the map (or, failing that, the layers) is zoomed in enough (under 20 degrees wide) to mean a place."""
    rect, source, _ = _view()
    return rect is not None and source.isValid() and _degrees_wide(rect, source) < 20


def _place_name():
    return "the middle of your QGIS layers" if _view()[2] == "layers" else "the middle of the QGIS map"


def suggested_origin(crs_text, box, metres_per_model_unit):
    """((east, north, height) of Rhino's 0,0,0, note)."""
    if box is not None:
        far = max(abs(v) for v in box) * metres_per_model_unit
        if far > MAP_COORDINATE_METRES:
            return (0.0, 0.0, 0.0), "your model seems to be drawn in map coordinates, so 0,0,0 stays 0,0,0"
    crs = vcrs.from_text(crs_text)
    centre, source = _view_centre()
    if centre is not None and _usable(crs) and source.isValid():
        try:
            here = _transformed(centre, source, vcrs.horizontal(crs))
        except Exception:
            here = None
        if here is not None and math.isfinite(here.x()) and math.isfinite(here.y()) \
                and (abs(here.x()) > 1000 or abs(here.y()) > 1000):
            return ((round(here.x() / 100) * 100.0, round(here.y() / 100) * 100.0, 0.0),
                    _place_name() + "; place the model exactly later on the Map tab")
    return (0.0, 0.0, 0.0), "type where Rhino's 0,0,0 is, or place the model later on the Map tab"


def default_path(document):
    """Next to the .3dm, never over an existing file; empty for an unsaved document."""
    source = str(document.Path or "")
    if not source:
        return ""
    base = os.path.splitext(source)[0] + "_link"
    path, number = base + ".gpkg", 2
    while os.path.exists(path):
        path, number = f"{base}_{number}.gpkg", number + 1
    return path


DOCUMENT_CRS, DOCUMENT_ORIGIN = "RhinoQgis.Gis.ModelCrs", "RhinoQgis.Gis.Origin"  # the same keys the Rhino plug-in writes


def document_system(document):
    """(EPSG code or definition, (east, north, up)) of the Rhino document, or None when none was set."""
    crs = str(document.Strings.GetValue(DOCUMENT_CRS) or "").strip()
    try:
        origin = tuple(float(v) for v in str(document.Strings.GetValue(DOCUMENT_ORIGIN) or "").split(","))
    except ValueError:
        return None
    if not crs or len(origin) < 2 or not all(math.isfinite(v) for v in origin):
        return None
    return crs, (origin + (0.0,))[:3]


def remember_system(document, crs_text, origin):
    """Makes this the document's coordinate system, so that map files, CAD files and new links agree with it. Rhino's
    Earth Anchor Point follows: the latitude and longitude of Rhino's 0,0,0 and the direction of true north."""
    document.Strings.SetString(DOCUMENT_CRS, str(crs_text))
    document.Strings.SetString(DOCUMENT_ORIGIN, ",".join(repr(float(v)) for v in origin))
    try:
        set_earth_anchor(document, crs_text, origin)
    except Exception:   # the anchor is a convenience for other tools; the link itself never depends on it
        pass


def set_earth_anchor(document, crs_text, origin):
    import Rhino
    import Rhino.DocObjects  # noqa: F401
    import Rhino.Geometry as rg

    crs = vcrs.horizontal(vcrs.from_text(crs_text))
    geographic = QgsCoordinateReferenceSystem("EPSG:4326")
    if not crs.isValid() or crs.isGeographic():
        return
    down = QgsCoordinateTransform(crs, geographic, QgsProject.instance())
    up = QgsCoordinateTransform(geographic, crs, QgsProject.instance())
    east, north = float(origin[0]), float(origin[1])
    at = down.transform(QgsPointXY(east, north))
    if not (math.isfinite(at.x()) and math.isfinite(at.y())) or abs(at.y()) > 90 or abs(at.x()) > 180:
        return
    step = up.transform(QgsPointXY(at.x(), at.y() + 0.001))   # a step north along the meridian, back on the map
    direction = rg.Vector3d(step.x() - east, step.y() - north, 0.0)
    if direction.IsTiny():
        direction = rg.Vector3d.YAxis
    direction.Unitize()
    height = float(origin[2]) if len(origin) > 2 else 0.0
    anchor = document.EarthAnchorPoint
    anchor.EarthBasepointLatitude = at.y()
    anchor.EarthBasepointLongitude = at.x()
    anchor.EarthBasepointElevation = height
    anchor.EarthBasepointElevationZero = (Rhino.DocObjects.BasepointZero.GroundLevel if height == 0
                                          else Rhino.DocObjects.BasepointZero.MeanSeaLevel)
    anchor.ModelBasePoint = rg.Point3d(0.0, 0.0, 0.0)
    anchor.ModelNorth = direction
    anchor.ModelEast = rg.Vector3d(direction.Y, -direction.X, 0.0)
    document.EarthAnchorPoint = anchor


def options():
    from .rhino_adapter.side import active_document, metres_per_unit, unit_name

    document = active_document()
    layers, box = model_layers(document)
    code, crs_note = suggested_crs()
    origin, origin_note = suggested_origin(code, box, metres_per_unit(document))
    settled = document_system(document)
    if settled is not None:  # this document already says where it is: a new link starts from that
        code, crs_note = settled[0], "from this Rhino document's coordinate system"
        origin, origin_note = settled[1], "where Rhino's 0,0,0 lies in this document's coordinate system"
    return {"path": default_path(document), "crs": code, "crsNote": crs_note, "origin": list(origin),
            "originNote": origin_note, "units": unit_name(document), "layers": layers}


def link_arguments(path, crs, origin, layers, drawing_layers):
    """Checked arguments for the link factory. ``layers`` are the chosen Rhino paths."""
    from .rhino_adapter.side import active_document

    path = str(path).strip()
    if not path:
        raise HostError("E_QUICK", "Choose where to save the link file.")
    if not path.lower().endswith(".gpkg"):
        path += ".gpkg"
    if not os.path.isdir(os.path.dirname(os.path.abspath(path))):
        raise HostError("E_QUICK", "The folder of the link file does not exist.")
    system = vcrs.from_text(str(crs).strip())
    if not _usable(system):
        raise HostError("E_QUICK", f"'{crs}' is not a projected coordinate system. Type an EPSG code in metres "
                                   "or feet, for example EPSG:32635 (latitude and longitude cannot be used). "
                                   "To have your UTM zone filled in, zoom the QGIS map to your site and open "
                                   "New link again.")
    if len(origin) != 3 or not all(math.isfinite(float(v)) for v in origin):
        raise HostError("E_QUICK", "Give east, north and height of Rhino's 0,0,0 as numbers.")
    available = {entry["path"]: entry for entry in model_layers(active_document())[0]}
    missing = [name for name in layers if name not in available]
    if missing:
        raise HostError("E_QUICK", f"The Rhino layer '{missing[0]}' no longer has objects. Open the dialog again.")
    chosen = [(family, name) for name in layers for family in available[name]["families"]]
    if drawing_layers or not chosen:  # also gives an empty model something to start from
        taken = set(chosen)
        chosen += [(family, f"QGIS::rhino_{family}s") for family in ORDER
                   if (family, f"QGIS::rhino_{family}s") not in taken]
    return {"path": path, "crs": system, "origin": tuple(float(v) for v in origin), "sources": [],
            "rhino_layers": chosen, "new_keys": "add", "all_layers": set(layers) == set(available)}
