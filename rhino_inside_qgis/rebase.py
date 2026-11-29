"""Set or change the coordinate system of an open link (docs/05-SYNC.md, Rebase).

*set* relabels: map numbers stay, and the Rhino model is rescaled only if units differ.
*change* reprojects: QGIS-editable shapes are converted vertex by vertex. Rhino-owned
shapes (Brep, mesh, SubD...) cannot be reprojected point by point without damaging
them, so they are carried by a fitted plan rotation, scale and shift.

Needs QGIS and a running Rhino.
"""
from dataclasses import dataclass, replace

from qgis.core import QgsFeature, QgsGeometry, QgsPoint, QgsVectorLayer

from .app.controller import HostError
from .core import linkstore
from .core.hashing import CHANGE_TOLERANCE_METRES, attribute_hashes
from .core.model import TEXT_KIND, Operation, OperationKind
from .core.reconcile import Baseline, SideBaseline
from .core.transform import fit_similarity, largest_error
from .qgis_adapter import crs as vcrs
from .qgis_adapter.create import _write
from .qgis_adapter.geometry import storage_type

MODES = ("set", "change")


@dataclass(frozen=True)
class Request:
    mode: str
    crs: str  # authority code or WKT of the horizontal system
    vertical: str = ""
    height_unit: str = ""  # used only without a vertical system


@dataclass
class Plan:
    settings: object  # the new LinkSettings
    similarity: object
    error_metres: float
    objects: int
    native_objects: int
    notes: list
    converter: object

    def text(self) -> str:
        lines = [f"{self.objects} linked object(s), {self.native_objects} with Rhino-owned shapes.",
                 f"Origin becomes {', '.join(f'{v:g}' for v in self.settings.origin)}."]
        if self.similarity is not None:
            import math

            lines.append(f"Rhino-owned shapes turn {math.degrees(self.similarity.angle):.4f}° and scale by "
                         f"{self.similarity.scale:.6f}.")
            if self.native_objects:
                lines.append(f"Largest placement error for them: about {self.error_metres:.3f} m.")
        return "\n".join(lines + self.notes + ["A backup of the link file is made first. "
                                               "Save a copy of the .3dm yourself before continuing."])


def _converted_point(converter, point):
    shape = QgsGeometry(QgsPoint(*point))
    converter.apply(shape)
    moved = shape.vertexAt(0)
    return (moved.x(), moved.y(), moved.z())


def _records(link):
    link.qgis.take_issues()
    records = {r.uuid: r for r in link.qgis.snapshot() if r.geom_kind != TEXT_KIND}
    link.qgis.take_issues()
    return records


def plan(link, request: Request) -> Plan:
    if request.mode not in MODES:
        raise HostError("E_REBASE", f"Unknown mode '{request.mode}'.")
    old = link.settings
    try:
        flat = vcrs.from_text(request.crs)
        up = vcrs.from_text(request.vertical)
        vcrs.check_horizontal(flat)
        vcrs.check_vertical(up)
        target = vcrs.combine(flat, up)
        height_metres = vcrs.height_metres(target, up, request.height_unit)
    except vcrs.CrsError as error:
        raise HostError("E_REBASE", str(error))
    from .rhino_adapter.side import active_document, metres_per_unit  # Rhino must be running

    rhino_metres = metres_per_unit(active_document())
    old_crs = vcrs.from_text(old.crs)
    old_up = vcrs.from_text(old.vertical_crs)
    unit_scale = vcrs.metres_per_unit(target) / rhino_metres
    converter = None
    origin = tuple(old.origin)
    if request.mode == "change":
        converter = vcrs.Converter(old_crs, old_up, target, up, height_metres)
        origin = tuple(float(round(v)) for v in _converted_point(converter, origin))
    settings = replace(old, crs=vcrs.as_text(target), vertical_crs=vcrs.as_text(up), origin=origin,
                       unit_scale=unit_scale, z_unit_scale=height_metres / rhino_metres,
                       tolerance=CHANGE_TOLERANCE_METRES / vcrs.metres_per_unit(target))

    records = _records(link)
    points = [p for r in records.values() if r.geometry for part in r.geometry.parts for ring in part for p in ring]
    if points:
        xs, ys, zs = ([p[i] for p in points] for i in range(3))
        low, high, height = (min(xs), min(ys)), (max(xs), max(ys)), sum(zs) / len(zs)
    else:
        low, high, height = old.origin[:2], old.origin[:2], 0.0
    pad = 100 / vcrs.metres_per_unit(old_crs)
    corners = [(x, y, height) for x in (low[0] - pad, high[0] + pad) for y in (low[1] - pad, high[1] + pad)]
    corners.append(((low[0] + high[0]) / 2, (low[1] + high[1]) / 2, height))

    def to_new_model(map_point):
        moved = _converted_point(converter, map_point) if converter else map_point
        return settings.frame.to_model(moved)

    sources = [old.frame.to_model(p) for p in corners]
    targets = [to_new_model(p) for p in corners]
    # heights: model z' = a z + b, measured at the middle of the data
    centre = corners[-1]
    step = 100.0
    first, second = to_new_model(centre)[2], to_new_model((centre[0], centre[1], centre[2] + step))[2]
    z_factor = (second - first) / (step * old.frame.z_scale)
    similarity = fit_similarity(sources, targets, z_factor)
    similarity = replace(similarity, shift=(similarity.shift[0], similarity.shift[1],
                                            first - sources[-1][2] * z_factor))
    error = largest_error(similarity, sources, targets) * rhino_metres
    native = sum(1 for r in records.values() if r.payload)
    notes = list(converter.notes) if converter else []
    if abs(similarity.z_scale - similarity.scale) > 1e-3 * similarity.scale and native:
        notes.append("Heights scale differently from the plan: Rhino-owned shapes will be stretched vertically "
                     "and some may change their Rhino type.")
    identity = (abs(similarity.angle) < 1e-12 and abs(similarity.scale - 1) < 1e-12
                and abs(similarity.z_scale - 1) < 1e-12 and max(map(abs, similarity.shift)) < 1e-9)
    return Plan(settings, None if identity else similarity, error, len(records), native, notes, converter)


def _rewrite_layer(link, table, settings, converter):
    """Writes the table again with the new coordinate system, keeping ids and values."""
    source = link.qgis.layers[table]
    memory = QgsVectorLayer(storage_type(link.qgis.info[table].family, settings.curves), "rq", "memory")
    memory.setCrs(vcrs.from_text(settings.crs))
    memory.dataProvider().addAttributes(list(source.fields()))
    memory.updateFields()
    features = []
    for feature in source.getFeatures():
        copy = QgsFeature(memory.fields())
        shape = QgsGeometry(feature.geometry())
        if converter and not shape.isNull():
            converter.apply(shape)
        copy.setGeometry(shape)
        copy.setAttributes(feature.attributes())
        features.append(copy)
    if features and not memory.dataProvider().addFeatures(features)[0]:
        raise HostError("E_REBASE", f"Could not copy the features of '{table}'.")
    return memory


def apply(link, request: Request, reopen):
    """``reopen(path)`` opens a link. Returns the reopened link."""
    from qgis.core import QgsProject

    for table in link.qgis.layers:
        layer = link.qgis.layers[table]
        if layer.isEditable() and layer.isModified():
            raise HostError("E_REBASE", f"Save or discard the edits in '{table}' first.")
    if not link.preview().is_empty:
        raise HostError("E_REBASE", "Push or pull until both sides match before changing coordinates.")
    link.qgis.take_issues()
    link.rhino.take_issues()
    change = plan(link, request)
    locked = link.rhino.locked(set(link.state.baselines))
    if locked:
        raise HostError("E_REBASE", f"{locked} linked Rhino object(s) are locked or hidden.")
    path = link.path
    saved = linkstore.backup(path, ".before-crs-change.bak")
    tables = list(link.qgis.layers)
    old_records = _records(link)
    try:
        rewritten = {t: _rewrite_layer(link, t, change.settings, change.converter) for t in tables}
        project = QgsProject.instance()
        for layer in list(link.qgis.layers.values()):
            if layer.isEditable():
                layer.commitChanges()
        ids = [layer.id() for layer in link.qgis.layers.values()]
        link.close()
        project.removeMapLayers(ids)
        for table in tables:
            _write(rewritten[table], path, table, False)
        linkstore.save_settings(path, change.settings)
        fresh = reopen(path)
    except Exception as error:
        raise HostError("E_REBASE", f"The coordinate change stopped: {error}. Restore the link file from "
                                    f"{saved}; the Rhino model was not changed.")
    try:
        native = [u for u, r in old_records.items() if r.payload]
        if change.similarity is not None:
            if native:
                fresh.rhino.transform(set(native), change.similarity)
            editable = [r for r in _records(fresh).values() if not r.payload]
            results = fresh.rhino.apply([Operation(OperationKind.UPDATE_GEOMETRY, r.uuid, r) for r in editable])
            failed = [r for r in results if not r.ok]
            if failed:
                raise RuntimeError(failed[0].issue.message)
        if native:
            carried = fresh.rhino.snapshot(set(native))
            results = fresh.qgis.apply([Operation(OperationKind.UPDATE_GEOMETRY, r.uuid, r) for r in carried])
            failed = [r for r in results if not r.ok]
            if failed:
                raise RuntimeError(failed[0].issue.message)
            problems = fresh.qgis.commit()
            if problems:
                raise RuntimeError("; ".join(problems))
        accept_current(fresh)
    except Exception as error:
        raise HostError("E_REBASE", f"The coordinate change is incomplete: {error}. Restore the link file "
                                    f"from {saved} and reopen your saved .3dm.")
    return fresh, change


def accept_current(link, only=None):
    """Both sides were just moved together: what they hold now is the synced state.
    ``only`` limits this to those identities; others keep their history."""
    with link.batch():
        qgis = {r.uuid: r for r in link.qgis.snapshot()}
        rhino = {r.uuid: r for r in link.rhino.snapshot()}
        link.qgis.take_issues()
        link.rhino.take_issues()
        baselines = link.state.baselines
        scope = set(baselines) | set(qgis) | set(rhino) if only is None else set(only)
        for uuid in set(qgis) & set(rhino) & scope:
            q, r = qgis[uuid], rhino[uuid]
            baselines[uuid] = Baseline(SideBaseline(q.geom_hash, attribute_hashes(q.attributes)),
                                       SideBaseline(r.geom_hash, attribute_hashes(r.attributes)))
        for uuid in (set(baselines) & scope) - (set(qgis) & set(rhino)):
            baselines.pop(uuid)
        link._remember_identity()
        linkstore.save_state(link.path, link.state)
        link.unsaved = False
