"""The reconciliation table of docs/05-SYNC.md as a pure function."""
from dataclasses import dataclass, field
from typing import Dict, List, Mapping, Optional

from .model import TEXT_KIND, ObjectRecord, Operation, OperationKind, SideName

QGIS, RHINO = SideName.QGIS, SideName.RHINO
MASS_DELETE_COUNT = 10
MASS_DELETE_FRACTION = 0.10


@dataclass(frozen=True)
class SideBaseline:
    """What one side actually held at the last successful sync."""

    geom_hash: str
    attr_hashes: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Baseline:
    qgis: SideBaseline
    rhino: SideBaseline


@dataclass(frozen=True)
class Action:
    target: SideName
    operation: Operation


@dataclass(frozen=True)
class Conflict:
    uuid: str
    kind: str  # geometry | attribute | delete_modify | no_baseline
    key: str = ""


@dataclass
class Plan:
    actions: List[Action] = field(default_factory=list)
    conflicts: List[Conflict] = field(default_factory=list)
    forgotten: List[str] = field(default_factory=list)  # deleted on both sides
    # (uuid, key) of one-way values that differ because the receiving side was edited
    drift: List[tuple] = field(default_factory=list)
    confirmation_reasons: List[str] = field(default_factory=list)

    @property
    def needs_confirmation(self) -> bool:
        return bool(self.confirmation_reasons)

    @property
    def is_empty(self) -> bool:
        return not (self.actions or self.conflicts or self.forgotten)

    def counts(self) -> Dict[str, int]:
        result: Dict[str, int] = {}
        for action in self.actions:
            name = f"{action.operation.kind.value} in {action.target.value}"
            result[name] = result.get(name, 0) + 1
        return result


def _other(side: SideName) -> SideName:
    return RHINO if side is QGIS else QGIS


def _same_content(a: ObjectRecord, b: ObjectRecord, ha, hb) -> bool:
    return a.geom_hash == b.geom_hash and ha == hb


def _compare(uuid: str, records, baseline: Optional[Baseline], hashes, plan: Plan, one_way=None) -> None:
    q, r = records[QGIS], records[RHINO]
    if baseline is None and q and r and q.geom_kind == r.geom_kind == TEXT_KIND:
        # layer and document text exist on both sides from the start: merge key by key
        baseline = Baseline(SideBaseline(q.geom_hash), SideBaseline(r.geom_hash))
    rules = one_way(q or r) if one_way and (q or r) else {}

    if baseline is None:
        if q and r:
            if not _same_content(q, r, hashes[QGIS], hashes[RHINO]):
                plan.conflicts.append(Conflict(uuid, "no_baseline"))
        else:
            source = q or r
            target = RHINO if q else QGIS
            plan.actions.append(Action(target, Operation(OperationKind.CREATE, uuid, source)))
        return

    base = {QGIS: baseline.qgis, RHINO: baseline.rhino}
    if not q and not r:
        plan.forgotten.append(uuid)
        return
    if not q or not r:
        survivor = QGIS if q else RHINO
        unchanged = (records[survivor].geom_hash == base[survivor].geom_hash
                     and hashes[survivor] == dict(base[survivor].attr_hashes))
        if unchanged:
            plan.actions.append(Action(survivor, Operation(OperationKind.DELETE, uuid)))
        else:
            plan.conflicts.append(Conflict(uuid, "delete_modify"))
        return

    geometry_changed = {s: records[s].geom_hash != base[s].geom_hash for s in (QGIS, RHINO)}
    if all(geometry_changed.values()):
        if q.geom_hash != r.geom_hash:
            plan.conflicts.append(Conflict(uuid, "geometry"))
    else:
        for source in (QGIS, RHINO):
            if geometry_changed[source]:
                plan.actions.append(Action(_other(source), Operation(
                    OperationKind.UPDATE_GEOMETRY, uuid, records[source])))

    updates = {QGIS: {}, RHINO: {}}
    keys = set().union(*(hashes[s] for s in hashes), *(base[s].attr_hashes for s in base))
    for key in sorted(keys):
        changed = {s: hashes[s].get(key) != base[s].attr_hashes.get(key) for s in (QGIS, RHINO)}
        if key in rules:
            target, mirror = SideName(rules[key][0]), rules[key][1]
            source = _other(target)
            differs = hashes[QGIS].get(key) != hashes[RHINO].get(key)
            if differs and (changed[source] or mirror):
                updates[target][key] = records[source].attributes.get(key)
            elif differs:
                plan.drift.append((uuid, key))
            continue
        if all(changed.values()):
            if hashes[QGIS].get(key) != hashes[RHINO].get(key):
                plan.conflicts.append(Conflict(uuid, "attribute", key))
        else:
            for source in (QGIS, RHINO):
                if changed[source]:
                    updates[_other(source)][key] = records[source].attributes.get(key)
    for target, changes in updates.items():
        if changes:
            plan.actions.append(Action(target, Operation(
                OperationKind.UPDATE_ATTRIBUTES, uuid, records[_other(target)], attribute_changes=changes)))


def reconcile(qgis: Mapping[str, ObjectRecord], rhino: Mapping[str, ObjectRecord],
              baselines: Mapping[str, Baseline], attribute_hashes, total_linked=None, one_way=None) -> Plan:
    """For a partial comparison, pass only the records and baselines in scope and
    ``total_linked``, the number of linked objects in the whole link."""
    plan = Plan()
    for uuid in sorted(set(qgis) | set(rhino) | set(baselines)):
        records = {QGIS: qgis.get(uuid), RHINO: rhino.get(uuid)}
        hashes = {s: attribute_hashes(rec.attributes) if rec else {} for s, rec in records.items()}
        _compare(uuid, records, baselines.get(uuid), hashes, plan, one_way)
    if total_linked is None:
        _guard(plan, qgis, rhino, len(baselines), check_empty=True)
    else:  # an empty side means nothing in a partial comparison
        _guard(plan, qgis, rhino, total_linked, check_empty=False)
    return plan


def _guard(plan: Plan, qgis, rhino, linked: int, check_empty: bool) -> None:
    """Mass-delete protection: an empty or wrong document must not wipe the other side."""
    if not linked:
        return
    if check_empty:
        for side, records in ((QGIS, qgis), (RHINO, rhino)):
            if not records and any(a.operation.kind is OperationKind.DELETE for a in plan.actions):
                plan.confirmation_reasons.append(f"The {side.value} side has no linked objects.")
    deletes = sum(a.operation.kind is OperationKind.DELETE for a in plan.actions)
    # in a live link single deletions are normal: the fraction needs at least two
    over_fraction = deletes > MASS_DELETE_FRACTION * linked and (check_empty or deletes > 1)
    if deletes > MASS_DELETE_COUNT or over_fraction:
        plan.confirmation_reasons.append(f"{deletes} of {linked} linked objects would be deleted.")
