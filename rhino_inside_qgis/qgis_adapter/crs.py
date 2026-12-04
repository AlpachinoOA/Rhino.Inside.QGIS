"""Horizontal, vertical and compound coordinate systems (docs/05-SYNC.md, Heights).

QGIS moves Z only when a transform is asked to, and only between coordinate systems
that say what Z means; PROJ may need grid files that are not installed.
"""
from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsProject, QgsUnitTypes)

# heights with no vertical coordinate system: what they are measured in, in metres
HEIGHT_UNITS = {"metres": 1.0, "feet": 0.3048, "us_survey_feet": 1200 / 3937}


class CrsError(ValueError):
    pass


def from_text(text: str) -> QgsCoordinateReferenceSystem:
    """From an authority code or WKT, as stored in a link."""
    if not text:
        return QgsCoordinateReferenceSystem()
    crs = QgsCoordinateReferenceSystem(text)
    return crs if crs.isValid() else QgsCoordinateReferenceSystem.fromWkt(text)


def as_text(crs) -> str:
    if not crs.isValid():
        return ""
    return crs.authid() or crs.toWkt(QgsCoordinateReferenceSystem.WKT_PREFERRED)


def horizontal(crs):
    part = crs.horizontalCrs()
    return part if part.isValid() else crs


def vertical(crs, layer=None):
    """The vertical system of a coordinate system, else the one set on the layer."""
    part = crs.verticalCrs()
    if part.isValid():
        return part
    if layer is not None and layer.verticalCrs().isValid():
        return layer.verticalCrs()
    return QgsCoordinateReferenceSystem()


def transformation_note(source, target) -> str:
    """Words for a height conversion that QGIS cannot make as well as it could, such as a grid file
    that is not installed. Empty when nothing needs saying or when it cannot be told."""
    try:
        from qgis.core import QgsDatumTransform

        before, after = vertical(source), vertical(target)
        if not (before.isValid() and after.isValid()) or before.authid() == after.authid():
            return ""
        operations = QgsDatumTransform.operations(source, target)
        if not operations:
            return "QGIS knows no way to convert heights between these two systems; only the unit would change."
        best = operations[0]
        if best.isAvailable:
            return ""
        grids = ", ".join(sorted({g.shortName for g in best.grids if not g.isAvailable})) or best.name
        return (f"The best conversion between these height systems needs a grid file that is not installed ({grids}). "
                "QGIS would use a less exact one. Install it with QGIS's Settings > Options > Transformations.")
    except Exception:  # a note, never a reason to stop
        return ""


def combine(flat, up):
    """``flat`` alone, or the compound of ``flat`` and the vertical system ``up``."""
    flat = horizontal(flat)
    if not up.isValid():
        return flat
    result = QgsCoordinateReferenceSystem.createCompoundCrs(flat, up)
    compound = result[0] if isinstance(result, tuple) else result
    if not compound.isValid():
        raise CrsError(f"{flat.authid()} and {up.authid() or up.description()} cannot be combined.")
    return compound


def check_horizontal(crs) -> None:
    flat = horizontal(crs)
    if not flat.isValid():
        raise CrsError("Choose a valid coordinate system.")
    if flat.isGeographic():
        raise CrsError("A projected coordinate system is required; degrees cannot be modelled in.")


def check_vertical(up) -> None:
    if up.isValid() and not (up.hasVerticalAxis() and not horizontal(up).isGeographic()
                             and not up.horizontalCrs().isValid()):
        raise CrsError("Choose a vertical coordinate system, such as an EPSG height system.")


def metres_per_unit(crs) -> float:
    return QgsUnitTypes.fromUnitToUnitFactor(horizontal(crs).mapUnits(), QgsUnitTypes.DistanceMeters)


def height_metres(crs, up, assumed: str = "") -> float:
    """Metres per height unit: from the vertical system, else the chosen unit, else
    the horizontal unit."""
    if up.isValid():
        return QgsUnitTypes.fromUnitToUnitFactor(up.mapUnits(), QgsUnitTypes.DistanceMeters)
    if assumed:
        if assumed not in HEIGHT_UNITS:
            raise CrsError(f"Unknown height unit '{assumed}'.")
        return HEIGHT_UNITS[assumed]
    return metres_per_unit(crs)


class Converter:
    """Moves geometry from a source system into the link system, heights included."""

    def __init__(self, source_crs, source_up, target_crs, target_up, target_height_metres):
        self.notes = []
        self._reported = False
        flat_source, flat_target = horizontal(source_crs), horizontal(target_crs)
        self._shift_heights = False
        self._z_factor = 1.0
        if source_up.isValid() and target_up.isValid():
            if source_up != target_up:
                # PROJ converts between the vertical datums and units
                self._transform = QgsCoordinateTransform(combine(flat_source, source_up),
                                                         combine(flat_target, target_up), QgsProject.instance())
                self._shift_heights = True
                self._expect_unit_only = QgsUnitTypes.fromUnitToUnitFactor(
                    source_up.mapUnits(), target_up.mapUnits())
                return
        else:
            known = height_metres(source_crs, source_up) if source_up.isValid() else None
            if known is not None:
                self._z_factor = known / target_height_metres
                self.notes.append("The layer has a vertical coordinate system but the link has none: heights "
                                  "were converted by unit only.")
            elif target_up.isValid():
                self.notes.append("The layer does not say what its heights mean; they were taken to be in the "
                                  "link's vertical coordinate system.")
        self._transform = None if flat_source == flat_target else \
            QgsCoordinateTransform(flat_source, flat_target, QgsProject.instance())

    def apply(self, geometry):
        """Changes ``geometry`` in place."""
        if self._transform is not None:
            before = [v.z() for v in geometry.vertices()] if self._shift_heights else None
            geometry.transform(self._transform, QgsCoordinateTransform.ForwardTransform, self._shift_heights)
            self._report_operation()
            if before is not None:
                self._check_heights(before, [v.z() for v in geometry.vertices()])
        if self._z_factor != 1.0:
            for index, vertex in enumerate(list(geometry.vertices())):
                if vertex.is3D():
                    vertex.setZ(vertex.z() * self._z_factor)
                    geometry.moveVertex(vertex, index)

    def _report_operation(self):
        """A change of datum is only as accurate as the operation PROJ used."""
        if self._reported:
            return
        self._reported = True
        used = self._transform.instantiatedCoordinateOperationDetails()
        if used.accuracy > 0:
            self.notes.append(f"The coordinate systems use different datums: positions are only accurate to about "
                              f"{used.accuracy:g} m (operation: {used.name}). If a more accurate operation exists "
                              "for your area, choose it in Project Properties, Transformations, first.")
        elif used.accuracy < 0 and self._transform.sourceCrs().geographicCrsAuthId() != \
                self._transform.destinationCrs().geographicCrsAuthId():
            self.notes.append(f"The accuracy of the change of datum is unknown (operation: {used.name}). "
                              "Check a known point.")
        if self._transform.fallbackOperationOccurred():
            self.notes.append("PROJ had to use a fallback operation for some positions; they may be less "
                              "accurate. A transformation grid may be missing.")

    def _check_heights(self, before, after):
        """A missing PROJ grid silently leaves a datum shift out."""
        unshifted = all(abs(b * self._expect_unit_only - a) < 1e-6 for b, a in zip(before, after) if b == b)
        note = ("Heights changed unit only: no vertical datum shift was applied. If the two vertical "
                "systems differ, a PROJ grid may be missing.")
        if before and unshifted and note not in self.notes:
            self.notes.append(note)


def metres_per_unit_of(crs) -> float:
    return QgsUnitTypes.fromUnitToUnitFactor(crs.mapUnits(), QgsUnitTypes.DistanceMeters)
