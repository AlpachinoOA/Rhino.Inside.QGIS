"""One open link: sync sessions plus persistence that follows the QGIS edit buffer.

The adapters supply, besides the Side port: ``object_ids()`` and ``feature_ids()``
(identity at last sync), ``has_uncommitted()``, ``take_issues()`` and ``close()``.
"""
import os
from contextlib import contextmanager, nullcontext
from dataclasses import replace

from .attributes import AttributeService
from ..core import compact
from ..core import linkstore, texts
from ..core.model import TEXT_KIND, Issue, Severity
from ..core.schema import display_key
from ..core.reconcile import QGIS, RHINO
from ..core.session import SyncSession


def _short(record, key):
    value = record.attributes.get(key) if record else None
    return "(none)" if value is None else repr(value[:40])


class ActiveLink:
    def __init__(self, path, settings, layers, state, qgis_side, rhino_side):
        self.path = path
        self.settings = settings
        self.layers = layers
        self.state = state
        self.qgis = qgis_side
        self.rhino = rhino_side
        self.unsaved = False  # baselines waiting for a QGIS commit
        self.unclean = False  # the last session never closed the link
        self.session = SyncSession(qgis_side, rhino_side, state.baselines, self._excluded_keys,
                                   self._one_way, self._allowed)
        if hasattr(qgis_side, "on_layer_added"):
            qgis_side.on_layer_added = self._layer_added

    def _layer_added(self, info):
        if info not in self.layers:
            self.layers.append(info)
        self.rhino.add_layer(info)

    reporter = None

    def report_to(self, reporter):
        """``reporter(label, done, total)``, or None to stop reporting."""
        self.reporter = self.qgis.reporter = self.rhino.reporter = reporter

    def describe_one(self, uuid):
        """(Rhino record, QGIS record, plan) of one object without reading the model."""
        with self._trusting_events():
            rhino = getattr(self.rhino, "peek", None)
            record = rhino(uuid) if rhino else None
            if record is None:
                record = next((r for r in self.rhino.snapshot({uuid})), None)
            mirrored = next((r for r in self.qgis.snapshot({uuid})), None)
        self.qgis.take_issues()
        self.rhino.take_issues()
        plan = None
        if record is not None and mirrored is not None:
            current = {QGIS: self.session._filtered({uuid: mirrored}),
                       RHINO: self.session._filtered({uuid: record})}
            plan = self.session.preview({uuid}, current)
        return record, mirrored, plan

    def table_of(self, record) -> str:
        """The linked layer a record belongs to: by Rhino layer and geometry family."""
        on_path = [l for l in self.layers if l.rhino_path == record.layer_path] \
            or [l for l in self.layers if l.rhino_path == compact.ANY]
        family = record.geometry.family if record.geometry is not None else None
        found = next((l for l in on_path if l.family == family), on_path[0] if on_path else None)
        return found.table if found else ""

    def _excluded_keys(self, record):
        table = self.table_of(record)
        if not table:
            return set()
        schema = self.state.schema
        # a property is synced only where it was added to the list
        return schema.excluded_keys(table) | (schema.property_keys() - schema.property_keys(table))

    def _one_way(self, record):
        table = self.table_of(record)
        return self.state.schema.one_way(table) if table else {}

    def _allowed(self, action, record):
        """Per-layer direction: a restricted layer only receives on one side, or not at all."""
        directions = getattr(self.settings, "layer_directions", None)
        if not directions or record is None:
            return True
        direction = directions.get(self.table_of(record), "both")
        return direction == "both" or direction == f"to_{action.target.value}"

    def drift_issues(self, held, limit=20):
        """What one-way syncing is not carrying over, one line per object."""
        words = {"create": "is new", "update_geometry": "has another shape",
                 "update_attributes": "has other values", "delete": "was deleted"}
        found = {}
        for action, record in held:
            source = "Rhino" if action.target is QGIS else "QGIS"
            table = (self.table_of(record) if record else "") or "layer text"
            found.setdefault(action.operation.uuid, f"{table}: the object {words[action.operation.kind.value]} "
                                                    f"in {source}")
        issues = [Issue(Severity.INFO, "I_DRIFT", f"Not carried over (one-way): {text}.",
                        "Push, pull or change the direction to make both sides match.", uuid)
                  for uuid, text in list(found.items())[:limit]]
        if len(found) > limit:
            issues.append(Issue(Severity.INFO, "I_DRIFT",
                                f"{len(found) - limit} more object(s) differ because syncing is one-way."))
        return issues

    # -- the Rhino file, auto-save, directions -------------------------------
    def rhino_file(self):
        read = getattr(self.rhino, "file_path", None)
        return read() if read else ""

    def saved_as(self):
        """The Rhino file's new path when it differs from the one the link knows."""
        known = getattr(self.settings, "rhino_file", "")
        current = self.rhino_file()
        if current and known and os.path.normcase(current) != os.path.normcase(known):
            return current
        return ""

    def model_match(self):
        """(objects the link remembers, how many of those are in the Rhino model now), looking at up to 400."""
        ids = [i for found in self.state.object_ids.values() for i in found]
        count = getattr(self.rhino, "count_present", None)
        return (len(ids), count(ids)) if ids and count else (len(ids), len(ids))

    def start_over_from_qgis(self):
        """Forgets what this link knew about Rhino's objects, so that the QGIS features count as new for this model.
        Nothing is deleted anywhere; the next preview shows what would be made."""
        self.state.baselines.clear()
        self.state.object_ids.clear()
        self.state.feature_ids.clear()
        self.state.written.clear()
        linkstore.save_state(self.path, self.state)
        self.remember_rhino_file()

    def remember_rhino_file(self):
        current = self.rhino_file()
        if current and self.settings is not None and current != self.settings.rhino_file:
            self._store_settings(replace(self.settings, rhino_file=current))

    def set_all_layers(self, on):
        changes = {"all_layers": bool(on)}
        if not on and self.settings.all_layers and any(l.rhino_path == compact.ANY for l in self.layers):
            # a compact link keeps covering every layer there is now; only new ones stay out
            changes["compact_paths"] = sorted(set(self.settings.compact_paths) | set(self.rhino.layer_colours()))
        self._store_settings(replace(self.settings, **changes))

    def leave_out(self, rhino_path):
        """A compact link stops covering this Rhino layer."""
        if rhino_path in self.settings.compact_paths:
            self._store_settings(replace(self.settings, compact_paths=[
                p for p in self.settings.compact_paths if p != rhino_path]))

    def set_draw_by_height(self, on):
        self._store_settings(replace(self.settings, draw_by_height=bool(on)))
        apply = getattr(self.qgis, "apply_draw_order", None)
        if apply:
            apply()

    def set_downsample_pictures(self, on):
        self._store_settings(replace(self.settings, downsample_pictures=bool(on)))

    def set_auto_commit(self, on):
        self._store_settings(replace(self.settings, auto_commit=bool(on)))

    def set_layer_direction_unchecked(self, table):
        """Forgets the direction of a layer that left the link."""
        self._store_settings(replace(self.settings, layer_directions={
            k: v for k, v in self.settings.layer_directions.items() if k != table}))

    def set_layer_direction(self, table, direction):
        if table not in {layer.table for layer in self.layers}:
            raise ValueError(f"'{table}' is not a linked layer.")
        directions = {k: v for k, v in self.settings.layer_directions.items() if k != table}
        if direction != "both":
            directions[table] = direction
        self._store_settings(replace(self.settings, layer_directions=directions))

    @property
    def name(self):
        return os.path.basename(self.path)

    def batch(self):
        """Wraps one synchronous step so that adapters may reuse what they read."""
        make = getattr(self.rhino, "batch", None)
        return make() if make else nullcontext()

    def preview(self):
        with self.batch():
            return self.session.preview()

    def push(self, confirmed=False, progress=None):
        return self._sync((RHINO,), confirmed, progress=progress)

    def pull(self, confirmed=False, progress=None):
        return self._sync((QGIS,), confirmed, progress=progress)

    def sync_scope(self, targets, scope=None, confirmed=False):
        """One live step. Confirms a mass deletion only when the user did, in the preview that began the live link. With a ``scope`` the Rhino
        side may reuse what it read of objects Rhino has not reported as changed."""
        with self._trusting_events(scope is not None):
            result = self._sync(targets, confirmed, scope)
        if result.held and (len(targets) < 2 or self.settings.layer_directions):
            result.issues.extend(self.drift_issues(result.held))
        return result

    def resolve_refs(self, side, refs):
        """Identities of the native objects named by events (a live step)."""
        if not refs:
            return set()
        with self._trusting_events():
            return set((self.qgis if side is QGIS else self.rhino).resolve(refs))

    @contextmanager
    def _trusting_events(self, on=True):
        """Within a live step the sides may reuse what they read of anything that no
        event has reported as changed."""
        switches = [s.trust_events for s in (self.qgis, self.rhino) if hasattr(s, "trust_events")]
        for switch in switches:
            switch(on)
        try:
            yield
        finally:
            for switch in switches:
                switch(False)

    def selection_from(self, side):
        return (self.qgis if side is QGIS else self.rhino).get_selection()

    def select_on(self, side, uuids):
        (self.qgis if side is QGIS else self.rhino).set_selection(uuids)

    def conflicts(self):
        return list(self.preview().conflicts)

    def describe_conflicts(self, conflicts):
        """(conflict, readable text) pairs showing both versions."""
        if not conflicts:
            return []
        scope = {c.uuid for c in conflicts}
        sides = [{r.uuid: r for r in side.snapshot(scope)} for side in (self.qgis, self.rhino)]
        described = []
        for conflict in conflicts:
            q, r = (records.get(conflict.uuid) for records in sides)
            record = q or r
            where = self.table_of(record) if record else "?"
            if record is not None and record.geom_kind == TEXT_KIND:
                where = texts.describe(record.layer_path)
            if conflict.kind == "attribute":
                detail = (f"key '{display_key(conflict.key)}': QGIS = {_short(q, conflict.key)}, "
                          f"Rhino = {_short(r, conflict.key)}")
            elif conflict.kind == "geometry":
                detail = "the shape changed on both sides"
            elif conflict.kind == "delete_modify":
                detail = ("deleted in QGIS, changed in Rhino" if q is None
                          else "deleted in Rhino, changed in QGIS")
            else:
                detail = "the two versions differ and have no common history"
            described.append((conflict, f"{where} [{conflict.uuid[:8]}]: {detail}"))
        return described

    def resolve(self, conflict, choice):
        """``choice`` is "qgis", "rhino" or "both" (keep both as separate objects)."""
        if choice == "both":
            self.rhino.detach(conflict.uuid)  # the Rhino version becomes a new object
            # a full pass creates the missing counterpart for each of the two objects
            self.state.baselines.pop(conflict.uuid, None)
            result = self._sync((QGIS, RHINO), False)
        else:
            self.qgis.take_issues()
            self.rhino.take_issues()
            result = self.session.resolve(conflict, QGIS if choice == "qgis" else RHINO)
            result.issues.extend(self.qgis.take_issues() + self.rhino.take_issues())
            self._after_write()
        return result

    def _after_write(self):
        self._remember_identity()
        self.unsaved = True
        self.persist_if_committed()

    def _sync(self, targets, confirmed, scope=None, progress=None):
        # every write discards the reused scan, including writes made while progress is shown
        with self.batch():
            return self._sync_now(targets, confirmed, scope, progress)

    def _sync_now(self, targets, confirmed, scope, progress):
        self.qgis.take_issues()
        self.rhino.take_issues()
        # auto-save must never save edits the user has not saved: remember those layers
        auto = self.settings is not None and getattr(self.settings, "auto_commit", False)
        unsaved_before = self.qgis.modified_layers() if auto else set()
        deletes = []
        if QGIS in targets or RHINO in targets:
            deletes = AttributeService(self).follow_removed_fields()
        result = self.session.sync(targets, confirmed, scope, progress)
        result.issues.extend(deletes)
        self._keep_compact(result, scope)
        # the session's last snapshot saw both sides after the changes were applied
        edited = set(self.qgis.edited_proxies)
        restored = []
        if edited:
            records = {r.uuid: r for r in self.rhino.snapshot(edited)}
            restored = self.qgis.restore_proxies(records)
        fixed = {issue.uuid for issue in restored}
        # every snapshot repeats its warnings: report each one once
        found = self.qgis.take_issues() + self.rhino.take_issues()
        unique = dict.fromkeys(i for i in found if not (i.code == "W_PROXY_EDITED" and i.uuid in fixed))
        result.issues.extend(list(unique) + restored)
        new_keys = getattr(self.qgis, "take_new_keys", set)()
        if new_keys:
            names = ", ".join(sorted({key for _, key in new_keys})[:8])
            result.issues.append(Issue(Severity.INFO, "I_NEW_KEYS",
                                       f"New Rhino keys are waiting for approval: {names}.",
                                       "Approve them in the attribute list. Their values are already stored."))
        new_fields = getattr(self.qgis, "take_new_fields", set)()
        if new_fields:
            names = ", ".join(sorted({name for _, name in new_fields})[:8])
            result.issues.append(Issue(Severity.INFO, "I_NEW_FIELDS",
                                       f"New QGIS fields are not sent to Rhino yet: {names}.",
                                       "Choose 'Send new fields to Rhino' or approve them in the attribute list."))
        if self.settings is not None and self.settings.adopt_fields:  # one-time, after migration
            self._store_settings(replace(self.settings, adopt_fields=False))
        if self.reporter is not None:
            self.reporter("Saving the link", 0, 0)
        self._after_write()
        if auto:
            # every saved layer reports itself: the link is brought up to date once, after all
            self._saving_layers = True
            try:
                problems = self.qgis.commit(except_layers=unsaved_before)
            finally:
                self._saving_layers = False
            self.committed()
            for problem in problems:
                result.issues.append(Issue(Severity.ERROR, "E_AUTO_SAVE", f"QGIS could not save: {problem}"))
        # keys that Rhino no longer has anywhere take their fields with them
        candidates = set(self._unused_later)
        for uuid, key in result.removed:
            table = getattr(self.qgis, "table_of_identity", lambda _u: "")(uuid)
            if table:
                candidates.add((table, key))
        if candidates:
            issues, later = AttributeService(self).drop_unused_keys(candidates)
            self._unused_later = later
            if issues:
                result.issues.extend(issues)
                self._after_write()
        # after a whole push or pull only: live edits are never slowed by this
        if scope is None and result.applied and getattr(self.settings, "draw_by_height", False):
            apply = getattr(self.qgis, "apply_draw_order", None)
            if apply:
                apply()
        if not self.saved_as():
            self.remember_rhino_file()
        return result

    def _remember_identity(self):
        known = self.state.baselines
        self.state.object_ids = {u: ids for u, ids in self.rhino.object_ids().items() if u in known}
        self.state.feature_ids = {u: f for u, f in self.qgis.feature_ids().items() if u in known}

    def persist_if_committed(self):
        """Baselines describe committed data only (docs/05-SYNC.md, Applying to QGIS)."""
        if self.unsaved and not self.qgis.has_uncommitted():
            linkstore.save_state(self.path, self.state)
            self.unsaved = False

    _saving_layers = False

    def _keep_compact(self, result, scope):
        """A compact link keeps each feature's Rhino layer name and its colours current."""
        if not any(l.rhino_path == compact.ANY for l in self.layers):
            return
        names = getattr(self.rhino, "layer_names", None)
        if names is None or (scope is None and not result.applied):
            return
        self.qgis.follow_layer_names(names(scope))
        if result.applied:
            self.qgis.colour_compact(self.rhino.layer_colours)
    _unused_later = ()  # (table, key) waiting for their layer to be saved

    def committed(self):
        if self._saving_layers:
            return
        # a commit renumbers new features: relearn which id belongs to which identity
        refresh = getattr(self.qgis, "refresh_identities", None)
        if refresh:
            refresh()
        if self.unsaved:
            self._remember_identity()  # new features now have permanent ids
        self.persist_if_committed()

    def rolled_back(self):
        """Forget what was never committed: the next preview shows Rhino as ahead."""
        stored = linkstore.load(self.path)[2]
        self.state.baselines.clear()  # the session shares this mapping
        self.state.baselines.update(stored.baselines)
        self.state.object_ids = stored.object_ids
        self.state.feature_ids = stored.feature_ids
        self.state.schema.replace_with(stored.schema)
        self.state.written = {}  # the next save rewrites everything
        self.unsaved = False

    def _store_settings(self, settings):
        linkstore.save_settings(self.path, settings)
        self.settings = self.qgis.settings = self.rhino.settings = settings

    def set_new_key_policy(self, policy):
        self._store_settings(replace(self.settings, new_keys=policy))

    def close(self):
        if self.path and os.path.isfile(self.path):
            try:
                linkstore.mark_closed(self.path)
            except Exception:
                pass  # the marker only produces a warning next time
        self.qgis.close()
        self.rhino.close()
