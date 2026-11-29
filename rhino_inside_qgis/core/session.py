"""Preview and apply a manual push or pull between two Sides."""
from dataclasses import dataclass, field, replace
from typing import Dict, List, MutableMapping, Optional, Set

from .hashing import attribute_hashes
from .model import TEXT_KIND, Issue, ObjectRecord, Operation, OperationKind, Severity, SideName
from .ports import Side
from .reconcile import QGIS, RHINO, Baseline, Plan, SideBaseline, reconcile

BOTH = (QGIS, RHINO)
CHUNK = 200  # operations between progress reports


class ConfirmationRequired(Exception):
    def __init__(self, reasons: List[str]):
        super().__init__(" ".join(reasons))
        self.reasons = reasons


@dataclass
class SyncResult:
    applied: int = 0
    waiting: int = 0  # changes that travel in the direction not being synced
    conflicts: int = 0
    issues: List[Issue] = field(default_factory=list)
    conflict_list: list = field(default_factory=list)
    scope: Optional[Set[str]] = None  # None: everything was compared
    cancelled: bool = False
    held: list = field(default_factory=list)  # (action, record) kept back by a direction
    removed: set = field(default_factory=set)  # (uuid, key) that QGIS lost because Rhino did


def _snapshot(side: Side, uuids: Optional[Set[str]] = None) -> Dict[str, ObjectRecord]:
    records: Dict[str, ObjectRecord] = {}
    for record in side.snapshot(uuids):
        if record.uuid in records:
            raise ValueError(f"adapter returned duplicate identity {record.uuid}")
        records[record.uuid] = record
    return records


def _equivalent(requested, actual) -> bool:
    """Differences a side may legitimately introduce when storing a value."""
    if requested == actual:
        return True
    if requested == "" and actual is None:  # Rhino does not keep empty user text
        return True
    try:
        return float(requested) == float(actual)  # "20.00" stored in a number field
    except (TypeError, ValueError):
        return False


def _ignored_writes(side, before, operations, filtered):
    """Successful updates after which the target still holds its old, different value.
    Without this check the baseline would record the mismatch as synchronized."""
    checked = [o for o in operations
               if o.kind in (OperationKind.UPDATE_GEOMETRY, OperationKind.UPDATE_ATTRIBUTES)]
    if not checked:
        return []
    after = filtered(_snapshot(side, {o.uuid for o in checked}))
    found = []
    for operation in checked:
        old, new = before.get(operation.uuid), after.get(operation.uuid)
        if new is None:
            found.append((operation, ["all"]))
        elif operation.kind is OperationKind.UPDATE_GEOMETRY:
            if old and new.geom_hash == old.geom_hash != operation.record.geom_hash:
                found.append((operation, ["geometry"]))
        else:
            parts = [f"key:{key}" for key, value in operation.attribute_changes.items()
                     if old and new.attributes.get(key) == old.attributes.get(key)
                     and not _equivalent(value, new.attributes.get(key))]
            if parts:
                found.append((operation, parts))
    return found


class SyncSession:
    """``baselines`` is any mutable mapping uuid -> Baseline; persistence is the
    caller's concern."""

    def __init__(self, qgis: Side, rhino: Side, baselines: MutableMapping[str, Baseline], excluded=None,
                 one_way=None, allowed=None):
        """``excluded(record)`` returns the attribute keys that must not sync, and
        ``one_way(record)`` the keys that travel in one direction (Registry.one_way)."""
        self._one_way = one_way
        self._allowed = allowed  # allowed(action, record): False keeps a change waiting
        self.sides = {QGIS: qgis, RHINO: rhino}
        self.baselines = baselines
        self._excluded = excluded

    def _filtered(self, records):
        if self._excluded is None:
            return records
        result = {}
        for uuid, record in records.items():
            hidden = self._excluded(record)
            if hidden and not hidden.isdisjoint(record.attributes):
                record = replace(record, attributes={
                    k: v for k, v in record.attributes.items() if k not in hidden})
            result[uuid] = record
        return result

    def _both(self, scope=None):
        # QGIS is read first: it may discover fields that change what is excluded
        raw = {side: _snapshot(self.sides[side], scope) for side in BOTH}
        return {side: self._filtered(records) for side, records in raw.items()}

    def preview(self, scope=None, current=None) -> Plan:
        """``scope`` limits the comparison to those identities."""
        current = self._both(scope) if current is None else current
        if scope is None:
            return reconcile(current[QGIS], current[RHINO], self.baselines, attribute_hashes,
                             one_way=self._one_way)
        baselines = {u: self.baselines[u] for u in scope if u in self.baselines}
        return reconcile(current[QGIS], current[RHINO], baselines, attribute_hashes,
                         total_linked=len(self.baselines), one_way=self._one_way)

    def sync(self, targets=BOTH, confirmed: bool = False, scope=None, progress=None) -> SyncResult:
        """``targets=(RHINO,)`` is a push, ``targets=(QGIS,)`` is a pull."""
        current = self._both(scope)
        plan = self.preview(scope, current)
        chosen, held = [], []
        for action in plan.actions:
            record = current[action.target].get(action.operation.uuid) or action.operation.record
            open_way = self._allowed is None or self._allowed(action, record)
            if action.target in targets and open_way:
                chosen.append(action)
            else:
                held.append((action, record))
        if plan.needs_confirmation and not confirmed and any(
                a.operation.kind is OperationKind.DELETE for a in chosen):
            raise ConfirmationRequired(plan.confirmation_reasons)

        result = SyncResult(waiting=len(plan.actions) - len(chosen), conflicts=len(plan.conflicts))
        blocked = set()  # (uuid, part) pairs whose baseline must not move
        for conflict in plan.conflicts:
            if conflict.kind == "geometry":
                blocked.add((conflict.uuid, "geometry"))
            elif conflict.kind == "attribute":
                blocked.add((conflict.uuid, f"key:{conflict.key}"))
            else:
                blocked.add((conflict.uuid, "all"))
        for action, _ in held:
            blocked.update(self._parts(action.operation))
        result.held = held

        done, total = 0, len(chosen)
        reporting = progress is not None and total > CHUNK
        for target in targets:
            operations = [a.operation for a in chosen if a.target is target]
            if not operations:
                continue
            if result.cancelled:
                for operation in operations:
                    blocked.update(self._parts(operation))
                continue
            tick = None
            if reporting:
                def tick(index, offset=done):
                    """Called by the adapter before each operation; False stops it."""
                    if index % CHUNK == 0 and progress(offset + index, total) is False:
                        result.cancelled = True
                    return not result.cancelled

            self._apply(target, operations, result, blocked, tick, current[target])
            done += len(operations)

        touched = {a.operation.uuid for a in chosen}
        self._update_baselines(plan, blocked, scope, self._after(current, touched, scope))
        result.conflict_list = list(plan.conflicts)
        result.scope = scope
        return result

    def _after(self, current, touched, scope):
        """What both sides hold once ``touched`` has been written. Everything else is as
        it was read at the start, so a large model is not read a second time."""
        if not touched:
            return current
        if len(touched) * 2 > max(len(current[QGIS]), len(current[RHINO])):
            return None  # most of it changed: one whole read is simpler and no slower
        if scope is not None:
            touched = touched & scope
        fresh = self._both(touched)
        after = {}
        for side in BOTH:
            records = {u: r for u, r in current[side].items() if u not in touched}
            records.update(fresh[side])
            after[side] = records
        return after

    def _apply(self, target, operations, result, blocked, tick=None, before=None) -> None:
        if before is None:
            before = self._filtered(_snapshot(self.sides[target], {o.uuid for o in operations}))
        applied = []
        outcomes = {o.uuid: [] for o in operations}
        side = self.sides[target]
        for outcome in (side.apply(operations, tick) if tick else side.apply(operations)):
            outcomes.setdefault(outcome.uuid, []).append(outcome)
        for operation in operations:
            reported = outcomes[operation.uuid]
            if reported and all(o.ok for o in reported):
                applied.append(operation)
                result.applied += 1
                if target is QGIS and operation.kind is OperationKind.UPDATE_ATTRIBUTES:
                    result.removed.update((operation.uuid, key) for key, value
                                          in operation.attribute_changes.items() if value is None)
                if operation.kind is OperationKind.CREATE:
                    # the source object may still need its identity written onto it
                    adopt = getattr(self.sides[RHINO if target is QGIS else QGIS], "adopt", None)
                    if adopt:
                        adopt([operation.uuid])
                continue
            blocked.update(self._parts(operation))
            if result.cancelled and not reported:
                continue  # never attempted: it simply stays pending
            issue = next((o.issue for o in reported if o.issue), None)
            result.issues.append(issue or Issue(Severity.ERROR, "E_APPLY", "The change was not applied.",
                                                uuid=operation.uuid))
        for operation, parts in _ignored_writes(self.sides[target], before, applied, self._filtered):
            blocked.update((operation.uuid, part) for part in parts)
            result.applied -= 1
            result.issues.append(Issue(
                Severity.ERROR, "E_NOT_APPLIED",
                "A change was reported as done but did not take effect; it will be retried.",
                "Check that the object is not locked.", operation.uuid))

    # -- conflict resolution -------------------------------------------------
    def resolve(self, conflict, winner) -> SyncResult:
        """Applies the winner's version of exactly the conflicting part to the other side."""
        scope = {conflict.uuid}
        current = self._both(scope)
        loser = RHINO if winner is QGIS else QGIS
        source, target = current[winner].get(conflict.uuid), current[loser].get(conflict.uuid)
        operations = []
        if source is None and target is not None:
            operations.append(Operation(OperationKind.DELETE, conflict.uuid))
        elif source is not None and target is None:
            operations.append(Operation(OperationKind.CREATE, conflict.uuid, source))
        elif source is not None:
            whole = conflict.kind in ("no_baseline", "delete_modify")
            if (whole or conflict.kind == "geometry") and source.geom_hash != target.geom_hash:
                operations.append(Operation(OperationKind.UPDATE_GEOMETRY, conflict.uuid, source))
            keys = ([conflict.key] if conflict.kind == "attribute" else
                    sorted(set(source.attributes) | set(target.attributes)) if whole else [])
            changes = {k: source.attributes.get(k) for k in keys
                       if source.attributes.get(k) != target.attributes.get(k)}
            if changes:
                operations.append(Operation(OperationKind.UPDATE_ATTRIBUTES, conflict.uuid, source,
                                            attribute_changes=changes))
        result = SyncResult()
        if operations:
            for outcome in self.sides[loser].apply(operations):
                if not outcome.ok:
                    result.issues.append(outcome.issue or Issue(Severity.ERROR, "E_APPLY",
                                                                "The change was not applied.", uuid=conflict.uuid))
            result.applied = 0 if result.issues else len(operations)
        if not result.issues:
            self._settle_part(conflict)
        return result

    def _settle_part(self, conflict) -> None:
        """Records the resolved part as synchronized; other pending changes keep their baseline."""
        current = self._both({conflict.uuid})
        q, r = current[QGIS].get(conflict.uuid), current[RHINO].get(conflict.uuid)
        if q is None and r is None:
            self.baselines.pop(conflict.uuid, None)
            return
        if q is None or r is None:
            return
        old = self.baselines.get(conflict.uuid)
        hashes = {QGIS: attribute_hashes(q.attributes), RHINO: attribute_hashes(r.attributes)}
        if old is None or conflict.kind in ("no_baseline", "delete_modify"):
            self.baselines[conflict.uuid] = Baseline(SideBaseline(q.geom_hash, hashes[QGIS]),
                                                     SideBaseline(r.geom_hash, hashes[RHINO]))
            return
        sides = []
        for side, record, previous in ((QGIS, q, old.qgis), (RHINO, r, old.rhino)):
            geometry, kept = previous.geom_hash, dict(previous.attr_hashes)
            if conflict.kind == "geometry":
                geometry = record.geom_hash
            else:
                if conflict.key in hashes[side]:
                    kept[conflict.key] = hashes[side][conflict.key]
                else:
                    kept.pop(conflict.key, None)
            sides.append(SideBaseline(geometry, kept))
        self.baselines[conflict.uuid] = Baseline(*sides)

    @staticmethod
    def _parts(operation):
        if operation.kind is OperationKind.UPDATE_GEOMETRY:
            return {(operation.uuid, "geometry")}
        if operation.kind is OperationKind.UPDATE_ATTRIBUTES:
            return {(operation.uuid, f"key:{key}") for key in operation.attribute_changes}
        return {(operation.uuid, "all")}

    def _update_baselines(self, plan: Plan, blocked, scope=None, current=None) -> None:
        """Baselines come from what each side holds now, so that rounding or
        serialization differences cannot bounce back as new changes."""
        current = self._both(scope) if current is None else current
        everything = set(current[QGIS]) | set(current[RHINO]) | set(self.baselines)
        if scope is not None:
            everything &= scope
        for uuid in everything:
            if (uuid, "all") in blocked:
                continue
            q, r = current[QGIS].get(uuid), current[RHINO].get(uuid)
            if q is None and r is None:
                self.baselines.pop(uuid, None)
                continue
            if q is None or r is None:
                continue  # not yet mirrored: keep what we knew
            if q.geom_kind == TEXT_KIND and not (q.attributes or r.attributes):
                self.baselines.pop(uuid, None)  # no text on either side: nothing to remember
                continue
            old = self.baselines.get(uuid)
            hashes = {QGIS: attribute_hashes(q.attributes), RHINO: attribute_hashes(r.attributes)}
            geometry = {QGIS: q.geom_hash, RHINO: r.geom_hash}
            if (uuid, "geometry") in blocked:
                geometry = {QGIS: old.qgis.geom_hash, RHINO: old.rhino.geom_hash}
            prefix_keys = {part[4:] for owner, part in blocked if owner == uuid and part.startswith("key:")}
            for key in prefix_keys:
                for side, previous in ((QGIS, old.qgis), (RHINO, old.rhino)):
                    if key in previous.attr_hashes:
                        hashes[side][key] = previous.attr_hashes[key]
                    else:
                        hashes[side].pop(key, None)
            self.baselines[uuid] = Baseline(SideBaseline(geometry[QGIS], hashes[QGIS]),
                                            SideBaseline(geometry[RHINO], hashes[RHINO]))
