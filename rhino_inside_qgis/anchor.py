"""Where the Rhino model sits on the map (docs/05-SYNC.md, Anchor).

Moving the anchor is a rigid move: nothing is stretched, so every shape, Rhino-owned
ones included, stays exact. Needs QGIS and a running Rhino.
"""
import math
from dataclasses import dataclass, replace
from typing import Optional, Tuple

from .app.controller import HostError
from .core import linkstore
from .core.model import TEXT_KIND, Operation, OperationKind
from .core.transform import Similarity, align, origin_for

KEEP = ("model", "map")


@dataclass(frozen=True)
class Request:
    """``model_point`` (Rhino coordinates) belongs at ``map_point`` (link coordinates
    and heights). ``keep`` says what stays put when objects are already linked:
    "model" moves them on the map, "map" moves them in Rhino."""

    model_point: Tuple[float, float, float]
    map_point: Tuple[float, float, float]
    rotation: float = 0.0
    second_model: Optional[Tuple[float, float, float]] = None
    second_map: Optional[Tuple[float, float]] = None
    keep: str = "model"


@dataclass
class Plan:
    settings: object
    similarity: object  # how Rhino objects move when the map is kept
    linked: int
    moved_metres: float
    notes: list

    def text(self) -> str:
        s = self.settings
        lines = [f"Rhino 0,0,0 will be at {s.origin[0]:.4f}, {s.origin[1]:.4f}, height {s.origin[2]:.4f}.",
                 f"The model is turned {s.rotation:.6f}° counter-clockwise on the map."]
        if not self.linked:
            lines.append("Nothing is linked yet, so nothing has to move.")
        elif self.similarity is None:
            lines.append(f"{self.linked} linked object(s) move on the map by about {self.moved_metres:.3f} m; "
                         "the Rhino model stays as it is.")
        else:
            lines.append(f"{self.linked} linked object(s) move in the Rhino model by about "
                         f"{self.moved_metres:.3f} m; their map positions stay.")
        return "\n".join(lines + self.notes)


def _synced(link):
    """Identities of linked shapes: everything with a sync history except text."""
    text = {r.uuid for r in link.rhino.snapshot() if r.geom_kind == TEXT_KIND}
    link.rhino.take_issues()
    return set(link.state.baselines) - text


def plan(link, request: Request) -> Plan:
    from .rhino_adapter.side import active_document, metres_per_unit

    if request.keep not in KEEP:
        raise HostError("E_ANCHOR", f"Unknown choice '{request.keep}'.")
    old = link.settings
    rhino_metres = metres_per_unit(active_document())
    frame = old.frame
    notes, rotation = [], float(request.rotation)
    try:
        if (request.second_model is None) != (request.second_map is None):
            raise ValueError("give both the second Rhino point and its map position, or neither")
        if request.second_model is not None:
            rotation, difference = align(request.model_point, request.second_model, request.map_point,
                                         request.second_map, frame.unit_scale)
            metres = difference * frame.unit_scale * rhino_metres
            notes.append(f"From the two points the model is turned {rotation:.6f}°. Their distance on the map "
                         f"differs from the model by {metres * 1000:+.1f} mm. The first point is placed "
                         "exactly; nothing is stretched. (Map distances differ slightly from ground distances.)")
        rotation = (rotation + 180) % 360 - 180
        origin = origin_for(tuple(request.model_point), tuple(request.map_point), rotation, frame.unit_scale,
                            frame.z_scale)
        settings = replace(old, origin=origin, rotation=rotation)
    except ValueError as error:
        raise HostError("E_ANCHOR", str(error).capitalize() + ".")
    linked = _synced(link)
    fresh = settings.frame
    similarity, moved = None, 0.0
    if linked:
        reference = tuple(request.model_point)
        before, after = frame.to_map(reference), fresh.to_map(reference)
        if request.keep == "model":
            moved = math.dist(before, after) * frame.unit_scale * rhino_metres
        else:
            shift = fresh.to_model(frame.to_map((0.0, 0.0, 0.0)))
            similarity = Similarity(math.radians(old.rotation - rotation), 1.0, shift, 1.0)
            moved = math.dist(reference, similarity.apply(reference)) * rhino_metres
            notes.append("Objects in Rhino that are not linked yet do not move.")
    return Plan(settings, similarity, len(linked), moved, notes)


def apply(link, request: Request, reopen):
    """Returns (reopened link, plan)."""
    from . import rebase

    for layer in link.qgis.all_layers():
        if layer.isEditable() and layer.isModified():
            raise HostError("E_ANCHOR", f"Save or discard the edits in '{layer.name()}' first.")
    linked = _synced(link)
    pending = link.preview()
    if any(a.operation.uuid in linked for a in pending.actions) or any(c.uuid in linked for c in pending.conflicts):
        raise HostError("E_ANCHOR", "Push or pull until the linked objects match before moving the anchor.")
    link.qgis.take_issues()
    link.rhino.take_issues()
    change = plan(link, request)
    records = {r.uuid: r for r in link.qgis.snapshot(linked)}
    link.qgis.take_issues()
    stuck = [u for u in linked if u in records and records[u].geometry is None]
    if linked and request.keep == "model" and stuck:
        raise HostError("E_ANCHOR", f"{len(stuck)} linked object(s) have a shape that cannot be rewritten. "
                                    "See the Issues list.")
    if request.keep == "map" and link.rhino.locked(linked):
        raise HostError("E_ANCHOR", "Some linked Rhino objects are locked or hidden.")
    path = link.path
    saved = linkstore.backup(path, ".before-anchor.bak")
    link.close()
    linkstore.save_settings(path, change.settings)
    fresh = reopen(path)
    try:
        if linked and request.keep == "model":
            moved = fresh.rhino.snapshot(linked)
            _write_qgis(fresh, [r for r in moved if r.geometry is not None])
        elif linked:
            if change.similarity is not None:
                native = {u for u in linked if u in records and records[u].payload}
                if native:
                    fresh.rhino.transform(native, change.similarity)
                editable = [r for r in fresh.qgis.snapshot(linked - native)]
                fresh.qgis.take_issues()
                _check(fresh.rhino.apply([Operation(OperationKind.UPDATE_GEOMETRY, r.uuid, r) for r in editable]))
                _write_qgis(fresh, fresh.rhino.snapshot(native) if native else [])
        rebase.accept_current(fresh, linked)
    except Exception as error:
        raise HostError("E_ANCHOR", f"Moving the anchor is incomplete: {error}. Restore the link file from "
                                    f"{saved} and undo in Rhino or reopen your saved .3dm.")
    return fresh, change


def _check(results):
    failed = [r for r in results if not r.ok]
    if failed:
        raise RuntimeError(failed[0].issue.message)


def _write_qgis(link, records):
    if not records:
        return
    _check(link.qgis.apply([Operation(OperationKind.UPDATE_GEOMETRY, r.uuid, r) for r in records]))
    problems = link.qgis.commit()
    if problems:
        raise RuntimeError("; ".join(problems))
