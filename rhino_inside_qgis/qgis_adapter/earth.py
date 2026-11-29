"""Turns Rhino's Earth anchor (latitude, longitude, true north) into link coordinates."""
import math

from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsPointXY, QgsProject

from . import crs as vcrs


def anchor_values(settings, found):
    """{"model_point", "map_point", "rotation"} from rhino_adapter.pick.earth_anchor."""
    target = vcrs.horizontal(vcrs.from_text(settings.crs))
    change = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4326"), target, QgsProject.instance())
    here = change.transform(QgsPointXY(found["longitude"], found["latitude"]))
    ahead = change.transform(QgsPointXY(found["longitude"], found["latitude"] + 1e-4))
    # true north on this grid is not exactly the grid's +Y (grid convergence)
    grid = math.atan2(ahead.y() - here.y(), ahead.x() - here.x())
    rotation = math.degrees(grid - math.atan2(found["north"][1], found["north"][0]))
    metres = vcrs.height_metres(vcrs.from_text(settings.crs), vcrs.from_text(settings.vertical_crs))
    if settings.z_unit_scale and settings.unit_scale:
        metres = vcrs.metres_per_unit(target) * settings.z_unit_scale / settings.unit_scale
    return {"model_point": found["model_point"], "map_point": (here.x(), here.y(), found["elevation"] / metres),
            "rotation": (rotation + 180) % 360 - 180}
