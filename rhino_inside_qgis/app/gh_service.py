"""What the Grasshopper components can do (docs/09-GRASSHOPPER.md). Host-free.

Geometry crosses the bridge as the stored payload form (base64), in link-local
Rhino coordinates. Writes go only to the QGIS edit buffer; the normal sync
pipeline carries them to Rhino, and nothing is committed here.

The link supplies, besides ``qgis`` and ``rhino`` Sides:
QGIS ``query(table, expression, selected, limit)``, ``commit(tables)``, ``revision(table)``;
Rhino ``payloads_of(record)``, ``record_from_payloads(uuid, layer_path, blobs, family)``.
"""
import base64
import hashlib
import json
import time
import uuid as uuidlib
from collections import deque

from ..core import compact
from ..core.hashing import attribute_hashes
from ..core.model import Operation, OperationKind
from ..core.reconcile import MASS_DELETE_COUNT
from .attributes import AttributeService

MODES = ("update", "replace", "disabled")
DEFAULT_LIMIT = 1000
TABLE_LIMIT = 100_000  # rows of an attribute table
GRID_LIMIT = 250_000  # points of a terrain grid
KINDS = ("point", "line", "polygon")
CYCLE_WRITES, CYCLE_SECONDS = 5, 20.0


def _new_in(info) -> str:
    """The Rhino layer for something added to this linked layer."""
    return compact.ADDED if info.rhino_path == compact.ANY else info.rhino_path


class GhError(ValueError):
    pass


class GhService:
    def __init__(self, link, clock=time.monotonic):
        self.link = link
        self._clock = clock
        self._auto_writes = {}  # component id -> times of writes caused by its own refreshes

    # -- helpers -------------------------------------------------------------
    @property
    def link_id(self):
        return self.link.settings.link_id

    def _layer(self, table):
        found = next((l for l in self.link.layers if l.table == table), None)
        if found is None:
            raise GhError(f"'{table}' is not a linked layer.")
        return found

    def _quiet(self, work):
        """Reading must not leave warnings behind for the next sync to report."""
        with self.link.batch():
            try:
                return work()
            finally:
                self.link.qgis.take_issues()
                self.link.rhino.take_issues()

    def _records(self, uuids):
        return {r.uuid: r for r in self.link.qgis.snapshot(set(uuids))} if uuids else {}

    def _excluded(self, table):
        return self.link.state.schema.excluded_keys(table)

    # -- queries (no side effects) -------------------------------------------
    def info(self):
        settings = self.link.settings
        return {"linkId": settings.link_id, "name": self.link.name, "crs": settings.crs,
                "verticalCrs": settings.vertical_crs, "heightScale": settings.frame.z_scale,
                "origin": list(settings.origin), "rotation": settings.rotation, "unitScale": settings.unit_scale,
                "units": settings.rhino_units, "tolerance": settings.tolerance}

    def layers(self):
        return [{"table": l.table, "family": l.family, "rhinoPath": l.rhino_path,
                 "count": self.link.qgis.layers[l.table].featureCount()} for l in self.link.layers]

    def features(self, table, expression="", selected=False, limit=DEFAULT_LIMIT, geometry=True):
        self._layer(table)
        limit = max(0, int(limit))

        def read():
            uuids, truncated = self.link.qgis.query(table, expression, selected, limit)
            records = self._records(uuids)
            hidden = self._excluded(table)
            result = []
            for identity in uuids:
                record = records.get(identity)
                if record is None:
                    continue
                shapes = []
                if geometry:
                    shapes = [base64.b64encode(b).decode("ascii") for b in self.link.rhino.payloads_of(record)]
                result.append({"uuid": identity, "kind": record.geom_kind, "geometry": shapes,
                               "attributes": {k: v for k, v in record.attributes.items() if k not in hidden}})
            return result, truncated

        result, truncated = self._quiet(read)
        return {"features": result, "truncated": truncated}

    # -- references: chosen objects a definition keeps hold of ---------------------
    def selected_features(self, side="qgis"):
        """Identities of the linked objects selected in QGIS or in Rhino."""
        if side not in ("qgis", "rhino"):
            raise GhError(f"Unknown side '{side}'.")
        chosen = (self.link.qgis if side == "qgis" else self.link.rhino).get_selection()
        return {"uuids": sorted(chosen)}

    def referenced(self, uuids):
        """What the referenced objects are now, in the given order, with their layer."""
        uuids = list(uuids)

        def read():
            records = self._records(uuids)
            hidden, result = {}, []
            for identity in uuids:
                record = records.get(identity)
                if record is None:
                    continue
                table = self.link.table_of(record)
                if table not in hidden:
                    hidden[table] = self._excluded(table)
                result.append({"uuid": identity, "table": table, "kind": record.geom_kind,
                               "geometry": [base64.b64encode(b).decode("ascii")
                                            for b in self.link.rhino.payloads_of(record)],
                               "attributes": {k: v for k, v in record.attributes.items()
                                              if k not in hidden[table]}})
            return result

        found = self._quiet(read)
        return {"features": found, "missing": len(uuids) - len(found)}

    # -- attribute tables: dense lists, as columns -----------------------------
    def _columns(self, table, keys):
        """The list entries behind the asked-for keys; all synced keys when none are named."""
        hidden = self._excluded(table)
        known = [a for a in self.link.state.schema.for_table(table)
                 if a.key not in hidden and a.status != "orphaned"]
        if not keys:
            return known
        by_name = {}
        for item in known:
            for name in (item.field, item.alias, item.key):
                if name:
                    by_name[name.lower()] = item
        missing = [k for k in keys if k.lower() not in by_name]
        if missing:
            raise GhError(f"'{table}' has no synced key '{missing[0]}'. Keys: "
                          f"{', '.join(a.key for a in known)[:300] or 'none'}.")
        return [by_name[k.lower()] for k in keys]

    def table_read(self, table, keys=(), expression="", selected=False, limit=TABLE_LIMIT, token=""):
        """Values only, one list per key. With the ``token`` of an earlier answer the reply
        is {"unchanged"}, or only the rows that changed ("delta"), when possible."""
        self._layer(table)
        keys, limit = list(keys or ()), max(0, int(limit))
        qgis = self.link.qgis

        def read():
            qgis.discover(table)
            columns = self._columns(table, keys)
            query = hashlib.sha256(json.dumps(
                [self.link_id, table, [a.attr_id for a in columns], [a.key for a in columns], expression,
                 bool(selected), limit]).encode("utf-8")).hexdigest()[:16]
            revision = qgis.revision(table)
            fresh = f"{query}:{revision}"
            old_query, _, old_revision = str(token).partition(":")
            # a filter or the selection can change which rows belong: then read everything
            if old_query == query and old_revision.isdigit() and not selected and not expression.strip():
                if int(old_revision) == revision:
                    return {"unchanged": True, "token": fresh}
                changed = qgis.changes_since(table, int(old_revision))
                if changed is not None:
                    rows = qgis.values(table, columns, changed) if changed else {}
                    ids = [qgis.known_identity(table, fid) for fid in rows]
                    if all(ids):
                        return {"delta": True, "token": fresh, "ids": ids, "keys": [a.key for a in columns],
                                "columns": [[row[i] for row in rows.values()] for i in range(len(columns))]}
            if expression.strip() or selected:
                uuids, truncated = qgis.query(table, expression, selected, limit)
                fids = {u: f for f, u in qgis.identities_in(table).items()}
                order = [fids[u] for u in uuids]
                found = qgis.values(table, columns, order) if order else {}
            else:
                mapping = qgis.identities_in(table)
                order = list(mapping)[:limit]
                truncated = len(mapping) > limit
                uuids = [mapping[fid] for fid in order]
                found = qgis.values(table, columns, None if not truncated else order)
            blank = [None] * len(columns)
            rows = [found.get(fid, blank) for fid in order]
            return {"delta": False, "token": fresh, "ids": uuids, "keys": [a.key for a in columns],
                    "columns": [[row[i] for row in rows] for i in range(len(columns))],
                    "truncated": truncated}

        return self._quiet(read)

    def table_write(self, table, uuids, keys, columns, apply=False, component="", auto=False):
        """``columns``: one list per key, with a value per feature or one for all. An empty
        or missing value removes the key. Only cells that differ are written, as one
        undo step in the edit buffer."""
        self._layer(table)
        uuids, keys = list(uuids), list(keys)
        if len(columns) != len(keys):
            raise GhError(f"Give one column of values for each of the {len(keys)} keys.")
        for key, column in zip(keys, columns):
            if len(column) not in (1, len(uuids)):
                raise GhError(f"'{key}' has {len(column)} values for {len(uuids)} features.")
        if len(set(uuids)) != len(uuids):
            raise GhError("A feature is listed twice.")
        qgis = self.link.qgis

        def plan():
            qgis.discover(table)
            entries = self._columns(table, keys)
            fids = {u: f for f, u in qgis.identities_in(table).items()}
            rows = [fids[u] for u in uuids if u in fids]
            current = qgis.values(table, entries, rows) if rows else {}
            changes, cells, missing = {}, 0, 0
            for index, identity in enumerate(uuids):
                fid = fids.get(identity)
                if fid is None:
                    missing += 1
                    continue
                for position, (entry, column) in enumerate(zip(entries, columns)):
                    if entry.read_only:
                        raise GhError(f"'{entry.key}' is computed by Rhino and cannot be written.")
                    wanted = column[0] if len(column) == 1 else column[index]
                    wanted = None if wanted is None or wanted == "" else str(wanted)
                    if (current[fid][position] or None) != wanted:
                        changes.setdefault(fid, {})[entry.key] = wanted
                        cells += 1
            return changes, cells, missing

        changes, cells, missing = self._quiet(plan)
        result = {"changes": cells, "rows": len(changes), "applied": False, "problems": []}
        if missing:
            result["problems"].append(f"{missing} feature ID(s) are not in '{table}'.")
        if apply and changes and not result["problems"]:
            if auto:
                self._check_cycle(component)
            result["problems"] = qgis.write_values(table, changes)[:20]
            qgis.take_issues()
            result["applied"] = True
        return result

    # -- layers, the map view, terrain and coordinates ---------------------------
    def add_layer(self, name, family, rhino_path="", apply=False):
        """A new empty linked layer. Existing names are reported, not duplicated."""
        name, family = str(name).strip(), str(family).strip().lower().rstrip("s")
        if not name:
            raise GhError("Give the new layer a name.")
        if family not in KINDS:
            raise GhError("The layer holds points, lines or polygons.")
        existing = next((l for l in self.link.layers if l.table.lower() == name.lower()), None)
        if existing is not None:
            matches = existing.family == family
            return {"exists": True, "table": existing.table, "applied": False,
                    "problems": [] if matches else [f"'{existing.table}' already holds {existing.family}s."]}
        result = {"exists": False, "table": name, "applied": False, "problems": []}
        if apply:
            try:
                result["table"] = self.link.add_named_layer(name, family, rhino_path.strip())
                result["applied"] = result["exists"] = True
            except Exception as error:
                result["problems"] = [str(error)]
        return result

    def map_extent(self):
        """The QGIS map view as a rectangle in model coordinates."""
        xmin, ymin, xmax, ymax = self.link.qgis.canvas_extent()
        frame = self.link.settings.frame
        base = frame.origin[2]
        return {"corners": [list(frame.to_model((x, y, base)))
                            for x, y in ((xmin, ymin), (xmax, ymin), (xmax, ymax), (xmin, ymax))]}

    def styles(self, uuids):
        def read():
            colors = {}
            wanted = set(uuids)
            for layer in self.link.layers:
                by_fid = {f: u for f, u in self.link.qgis.identities_in(layer.table).items() if u in wanted}
                for fid, color in self.link.qgis.symbol_colors(layer.table, list(by_fid)).items():
                    colors[by_fid[fid]] = color
            return colors

        colors = self._quiet(read)
        return {"colors": [colors.get(u, "") for u in uuids]}

    def filter_features(self, uuids, corners=None, kinds=()):
        """Splits identities into those that match a plan rectangle (model coordinates,
        any corners) and a geometry kind (point, line, polygon), and the rest."""
        kinds = [str(k).lower().rstrip("s") for k in kinds or () if str(k).strip()]
        if any(k not in KINDS for k in kinds):
            raise GhError("Kinds are point, line and polygon.")
        records = self._quiet(lambda: self._records(uuids))
        box = None
        if corners:
            frame = self.link.settings.frame
            mapped = [frame.to_map((float(c[0]), float(c[1]), 0.0)) for c in corners]
            box = (min(p[0] for p in mapped), min(p[1] for p in mapped),
                   max(p[0] for p in mapped), max(p[1] for p in mapped))
        matching, rest = [], []
        for identity in uuids:
            record = records.get(identity)
            shape = record.geometry if record else None
            good = shape is not None and (not kinds or shape.family in kinds)
            if good and box is not None:
                points = [p for part in shape.parts for ring in part for p in ring]
                # a feature matches when its own bounding box touches the rectangle
                good = (min(p[0] for p in points) <= box[2] and max(p[0] for p in points) >= box[0]
                        and min(p[1] for p in points) <= box[3] and max(p[1] for p in points) >= box[1])
            (matching if good else rest).append(identity)
        return {"matching": matching, "rest": rest}

    def _heights(self, name, model_points, band, metres_per_value):
        """Model heights of a raster under model positions, None where it has none."""
        frame = self.link.settings.frame
        positions = [frame.to_map((p[0], p[1], 0.0))[:2] for p in model_points]
        values = self.link.qgis.raster_values(name, positions, band)
        metres = frame.z_scale * self.link.rhino.metres_per_model_unit()  # metres per height unit
        result = []
        for (x, y), value in zip(positions, values):
            result.append(None if value is None else
                          frame.to_model((x, y, value * metres_per_value / metres))[2])
        return result, values

    def raster_sample(self, name, points, band=1, metres_per_value=1.0):
        heights, values = self._heights(name, points, int(band), float(metres_per_value))
        return {"values": values,
                "points": [None if z is None else [p[0], p[1], z] for p, z in zip(points, heights)]}

    def terrain(self, name, corners, spacing, band=1, metres_per_value=1.0):
        """A grid over the rectangle's bounding box: rows of model points, None for gaps."""
        spacing = float(spacing)
        if not spacing > 0:
            raise GhError("The spacing must be more than 0.")
        xs, ys = [float(c[0]) for c in corners], [float(c[1]) for c in corners]
        width, depth = max(xs) - min(xs), max(ys) - min(ys)
        if width <= 0 or depth <= 0:
            raise GhError("The rectangle is empty.")
        columns, rows = int(width / spacing) + 1, int(depth / spacing) + 1
        if columns < 2 or rows < 2:
            raise GhError("The spacing is larger than the rectangle.")
        if columns * rows > GRID_LIMIT:
            raise GhError(f"{columns * rows:,} points: use a spacing of at least "
                          f"{(width * depth / GRID_LIMIT) ** 0.5:.3g}.")
        grid = [(min(xs) + c * spacing, min(ys) + r * spacing) for r in range(rows) for c in range(columns)]
        heights, _ = self._heights(name, grid, int(band), float(metres_per_value))
        return {"columns": columns, "rows": rows,
                "points": [None if z is None else [x, y, z] for (x, y), z in zip(grid, heights)]}

    def convert_crs(self, points, source="", target=""):
        converted, notes = self.link.qgis.convert_crs(points, source, target)
        return {"points": [list(p) for p in converted], "notes": notes}

    def preview_changes(self, limit=500):
        """What the next push or pull would do, without doing it."""
        plan = self._quiet(self.link.session.preview)
        lines = [{"to": a.target.value, "kind": a.operation.kind.value, "uuid": a.operation.uuid}
                 for a in plan.actions[:limit]]
        return {"summary": plan.counts(), "actions": lines, "conflicts": len(plan.conflicts),
                "total": len(plan.actions)}

    def identify(self, uuids):
        def read():
            records = self._records(uuids)
            plan = self.link.session.preview(set(uuids))
            pending = {a.operation.uuid for a in plan.actions}
            conflicted = {c.uuid for c in plan.conflicts}
            result = []
            for identity in uuids:
                record = records.get(identity)
                if record is None:
                    result.append({"uuid": identity, "found": False})
                    continue
                result.append({"uuid": identity, "found": True,
                               "table": self.link.table_of(record),
                               "shape": "rhino" if record.payload else "both",
                               "state": "conflict" if identity in conflicted
                               else "pending" if identity in pending else "in sync"})
            return result

        return {"features": self._quiet(read)}

    def attribute_values(self, uuids):
        records = self._quiet(lambda: self._records(uuids))
        result = []
        for identity in uuids:
            record = records.get(identity)
            table = self.link.table_of(record) if record else ""
            hidden = self._excluded(table)
            values = {k: v for k, v in record.attributes.items() if k not in hidden} if record else {}
            result.append({"uuid": identity, "attributes": values})
        return {"features": result}

    def attribute_list(self):
        return {"rows": [{"table": a.table, "key": a.key, "field": a.field, "type": a.type,
                          "status": a.status, "direction": a.direction} for a in self.link.state.schema.all()]}

    def revision(self, table):
        self._layer(table)
        return {"revision": self.link.qgis.revision(table)}

    def convert_points(self, points, to_model):
        frame = self.link.settings.frame
        convert = frame.to_model if to_model else frame.to_map
        return {"points": [list(convert(tuple(p))) for p in points]}

    # -- tracked writes ------------------------------------------------------
    def write(self, component, table, items, state=None, mode="update", apply=False,
              allow_large_delete=False, auto=False):
        """``items``: [{"slot", "geometry": [base64] or None, "attributes": {key: text or None}}].
        ``state`` is what an earlier call returned for this component.
        With ``apply`` false nothing is changed: the result is the preview."""
        if mode not in MODES:
            raise GhError(f"Unknown tracking mode '{mode}'.")
        info = self._layer(table)
        slots = [str(item["slot"]) for item in items]
        if len(set(slots)) != len(slots):
            raise GhError("Two items have the same tracking key.")
        state = dict(state or {})
        if state.get("link") != self.link_id or state.get("table") != table:
            state = {}  # another link or layer: never take over features from elsewhere
        tracked = dict(state.get("slots", {}))
        fingerprint = hashlib.sha256(json.dumps(items, sort_keys=True).encode("utf-8")).hexdigest()

        def plan():
            operations, new_slots, counts = [], {}, {"create": 0, "update": 0, "delete": 0, "unchanged": 0}
            if mode == "disabled":
                if state.get("last") == fingerprint:  # unchanged inputs never write again
                    counts["unchanged"] = len(items)
                    return operations, tracked, counts
                tracked.clear()
            existing = self._records(tracked.values())
            hidden = self._excluded(table)
            for item, slot in zip(items, slots):
                identity = tracked.get(slot)
                current = existing.get(identity) if identity else None
                if current is not None and self.link.table_of(current) != table:
                    current = None
                wanted = {k: v for k, v in (item.get("attributes") or {}).items() if k not in hidden}
                shape = None
                if item.get("geometry"):
                    blobs = [base64.b64decode(text) for text in item["geometry"]]
                    shape = self.link.rhino.record_from_payloads(
                        identity or str(uuidlib.uuid4()), _new_in(info), blobs, info.family)
                    if shape.geometry is None or shape.geometry.family != info.family:
                        raise GhError(f"Item {slot}: this geometry does not fit the {info.family} layer '{table}'.")
                if current is None:
                    if shape is None:
                        raise GhError(f"Item {slot}: geometry is needed to create a feature.")
                    values = {k: v for k, v in wanted.items() if v is not None}
                    record = type(shape)(**dict(shape.__dict__, attributes=values))
                    operations.append(Operation(OperationKind.CREATE, shape.uuid, record))
                    new_slots[slot] = shape.uuid
                    counts["create"] += 1
                    continue
                new_slots[slot] = identity
                geometry_changed = shape is not None and shape.geom_hash != current.geom_hash
                before = attribute_hashes(current.attributes)
                after = attribute_hashes(wanted)
                changes = {k: v for k, v in wanted.items() if before.get(k) != after.get(k)}
                if not geometry_changed and not changes:
                    counts["unchanged"] += 1
                    continue
                if mode == "replace":
                    fresh = str(uuidlib.uuid4())
                    base = shape or current
                    values = dict(current.attributes, **wanted)
                    values = {k: v for k, v in values.items() if v is not None}
                    record = type(base)(**dict(base.__dict__, uuid=fresh, layer_path=_new_in(info),
                                               attributes=values))
                    operations.append(Operation(OperationKind.DELETE, identity))
                    operations.append(Operation(OperationKind.CREATE, fresh, record))
                    new_slots[slot] = fresh
                else:
                    if geometry_changed:
                        operations.append(Operation(OperationKind.UPDATE_GEOMETRY, identity, shape))
                    if changes:
                        operations.append(Operation(OperationKind.UPDATE_ATTRIBUTES, identity,
                                                    shape or current, attribute_changes=changes))
                counts["update"] += 1
            if mode != "disabled":
                gone = [identity for slot, identity in tracked.items() if slot not in new_slots]
                for identity in self._records(gone):
                    operations.append(Operation(OperationKind.DELETE, identity))
                    counts["delete"] += 1
            return operations, new_slots, counts

        operations, new_slots, counts = self._quiet(plan)
        result = {"counts": counts, "changes": len(operations), "applied": False,
                  "ids": [new_slots.get(slot, "") for slot in slots], "state": state, "problems": []}
        if counts["delete"] > MASS_DELETE_COUNT and not allow_large_delete:
            result["problems"].append(f"This would delete {counts['delete']} features. Allow it from the "
                                      "component's menu.")
        if not apply or result["problems"]:
            if not apply:
                # identities of features that do not exist yet are not promised
                known = set(tracked.values())
                result["ids"] = [i if i in known else "" for i in result["ids"]]
            return result
        if operations:
            if auto:
                self._check_cycle(component)
            failed = self._apply(operations)
            if failed:
                result["problems"] = failed
                refused = {u for u, _ in failed_pairs(failed)}
                new_slots = {s: i for s, i in new_slots.items() if i not in refused}
        result["applied"] = True
        result["state"] = {"link": self.link_id, "table": table, "slots": new_slots if mode != "disabled" else {},
                           "last": fingerprint if not result["problems"] else ""}
        result["ids"] = [new_slots.get(slot, "") for slot in slots]
        return result

    def _check_cycle(self, component):
        times = self._auto_writes.setdefault(component, deque())
        now = self._clock()
        times.append(now)
        while times and now - times[0] > CYCLE_SECONDS:
            times.popleft()
        if len(times) >= CYCLE_WRITES:
            times.clear()
            raise GhError("This definition keeps rewriting what it reads. 'Update on change' was stopped.")

    def _apply(self, operations):
        """Into the edit buffer. Returns readable problems."""
        outcomes = self.link.qgis.apply(operations)
        self.link.qgis.take_issues()
        return [f"{o.uuid}: {o.issue.message}" for o in outcomes if not o.ok]

    # -- direct writes ---------------------------------------------------------
    def delete(self, uuids, apply=False, allow_large_delete=False):
        found = list(self._quiet(lambda: self._records(uuids)))
        result = {"count": len(found), "applied": False, "problems": []}
        if len(found) > MASS_DELETE_COUNT and not allow_large_delete:
            result["problems"].append(f"This would delete {len(found)} features. Allow it from the "
                                      "component's menu.")
        if apply and found and not result["problems"]:
            result["problems"] = self._apply([Operation(OperationKind.DELETE, u) for u in found])
            result["applied"] = True
        return result

    def set_attribute(self, uuids, key, values, apply=False):
        """``values``: one per feature, or one for all. None removes the key."""
        if not key or key.lower().startswith("rq_"):
            raise GhError("The key is empty or reserved.")
        if values and len(values) not in (1, len(uuids)):
            raise GhError("Give one value, or one per feature.")
        records = self._quiet(lambda: self._records(uuids))
        operations, current = [], []
        for index, identity in enumerate(uuids):
            record = records.get(identity)
            if record is None:
                current.append(None)
                continue
            current.append(record.attributes.get(key))
            if values:
                wanted = values[0] if len(values) == 1 else values[index]
                if record.attributes.get(key) != wanted:
                    operations.append(Operation(OperationKind.UPDATE_ATTRIBUTES, identity, record,
                                                attribute_changes={key: wanted}))
        result = {"changes": len(operations), "values": current, "applied": False, "problems": []}
        if apply and operations:
            result["problems"] = self._apply(operations)
            result["applied"] = True
            after = self._quiet(lambda: self._records(uuids))
            result["values"] = [after[u].attributes.get(key) if u in after else None for u in uuids]
        return result

    def calculate(self, table, uuids, expression):
        """The result of a QGIS expression for each of the features, in their order.
        Nothing is written."""
        self._layer(table)
        uuids = list(uuids)

        def work():
            fids = {u: f for f, u in self.link.qgis.identities_in(table).items()}
            missing = [u for u in uuids if u not in fids]
            if missing:
                raise GhError(f"{len(missing)} feature(s) are no longer in '{table}'.")
            found = self.link.qgis.calculate(table, str(expression), [fids[u] for u in uuids])
            return {"values": [found.get(fids[u]) for u in uuids]}

        return self._quiet(work)

    def style(self, table, kind, options=None):
        """Changes how a linked layer looks in QGIS; no data changes."""
        self._layer(table)
        if kind not in ("symbol", "by_value", "by_field", "labels", "three_d"):
            raise GhError(f"Unknown style '{kind}'.")
        options = dict(options or {})
        if kind in ("by_value", "by_field"):  # keys are given as the user knows them
            options["field"] = self._columns(table, [options["field"]])[0].field
        return {"made": self.link.qgis.style(table, kind, **options), "problems": []}

    def define_attribute(self, table, key, type="text", apply=False):
        self._layer(table)
        existing = self.link.state.schema.by_key(table, key)
        if existing is not None:
            matches = existing.type == type
            return {"exists": True, "applied": False,
                    "problems": [] if matches else [f"'{key}' already exists with type {existing.type}."]}
        service = AttributeService(self.link)
        change = service.preview("add", table=table, key=key, type=type)
        result = {"exists": False, "applied": False, "problems": list(change.problems)}
        if apply and not change.problems:
            service.apply("add", table=table, key=key, type=type)
            result["applied"] = True
        return result

    def commit(self):
        """Only ever called by an explicit user trigger."""
        problems = self.link.qgis.commit()
        return {"problems": problems}

    def select(self, uuids, zoom=False):
        wanted = set(uuids)
        (self.link.qgis.zoom_to if zoom else self.link.qgis.set_selection)(wanted)
        return {"count": len(wanted)}


def failed_pairs(problems):
    return [tuple(text.split(": ", 1)) for text in problems if ": " in text]
