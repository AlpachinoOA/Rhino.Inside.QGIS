"""Attribute list actions: preview, then apply to both sides (docs/04, Schema changes).

Adapters supply, besides the Side port: QGIS ``texts``, ``feature_ids_in``, ``require_clean``,
``add_field``, ``rename_field``, ``delete_field``, ``store_texts``, ``retype_field``,
``field_names``; Rhino ``locked``.
"""
from dataclasses import dataclass, field
from typing import List

from ..core import linkstore
from ..core.hashing import attribute_hashes
from ..core.csv_export import write_csv
from ..core.model import TEXT_KIND, Issue, Operation, OperationKind, Severity
from ..core.reconcile import Baseline, SideBaseline
from ..core.schema import (DIRECTIONS, GEOMETRY_PREFIX, PROPERTIES, PROPERTY_PREFIX, SchemaError,
                           check_key, check_user_key, display_key, field_name_for, plain_key)
from ..core.types import TYPES, invalid, suggest

ACTIONS = ("add", "add_property", "rename", "delete", "retype", "ignore", "direction", "merge",
           "settings", "approve")
SETTINGS = ("alias", "description", "required", "default", "allowed", "unit", "order")


@dataclass
class Change:
    action: str
    summary: str = ""
    qgis_objects: int = 0
    rhino_objects: int = 0
    problems: List[str] = field(default_factory=list)  # any of these blocks the action
    destructive: bool = False

    def text(self) -> str:
        lines = [self.summary, f"Affects {self.qgis_objects} QGIS feature(s) and "
                               f"{self.rhino_objects} Rhino object(s)."]
        return "\n".join(lines + [f"Cannot continue: {p}" for p in self.problems])


@dataclass(frozen=True)
class Row:
    attr_id: str
    table: str
    key: str
    field: str
    type: str
    status: str
    direction: str
    count: int
    distinct: int
    samples: str
    invalid: int
    suggested: str
    label: str = ""
    alias: str = ""
    description: str = ""
    required: bool = False
    default: str = ""
    allowed: str = ""
    unit: str = ""
    order: int = 0


class AttributeService:
    def __init__(self, link):
        self.link = link

    @property
    def schema(self):
        return self.link.state.schema

    def _path(self, table):
        found = next((l.rhino_path for l in self.link.layers if l.table == table), None)
        if found is None:
            raise SchemaError(f"'{table}' is not a linked layer.")
        return found

    def _scan(self):
        """Fresh Rhino records, after QGIS has refreshed its fields and identities."""
        refresh = getattr(self.link.qgis, "refresh_list", None) or self.link.qgis.snapshot
        refresh()
        records = list(self.link.rhino.snapshot())
        self.link.qgis.take_issues()
        self.link.rhino.take_issues()
        return records

    def _rhino_values(self, records, table, key):
        return {r.uuid: r.attributes[key] for r in self._in_table(records, table) if key in r.attributes}

    def _in_table(self, records, table):
        self._path(table)  # refuses a layer that is not linked
        return [r for r in records if self.link.table_of(r) == table]

    # -- the list ------------------------------------------------------------
    def rows(self) -> List[Row]:
        records = self._scan()
        result = []
        # grouped once: asking for every attribute again was slow in large models
        tables = {}
        for record in records:
            tables.setdefault(self.link.table_of(record), []).append(record)
        for item in self.schema.all():
            in_qgis = {} if item.status == "orphaned" else self.link.qgis.texts(item.table, item)
            self._path(item.table)
            in_rhino = {r.uuid: r.attributes[item.key] for r in tables.get(item.table, ())
                        if item.key in r.attributes}
            values = list(in_rhino.values()) or list(in_qgis.values())
            every = list(in_qgis.values()) + list(in_rhino.values())
            distinct = sorted(set(every))
            bad = len(invalid(item.type, [v for v in values if v != ""]))
            result.append(Row(item.attr_id, item.table, item.key, item.field, item.type, item.status,
                              item.direction, max(len(in_qgis), len(in_rhino)), len(distinct),
                              ", ".join(distinct[:3])[:80], bad, suggest(distinct), display_key(item.key),
                              *(getattr(item, name) for name in SETTINGS)))
        return result

    # -- actions ---------------------------------------------------------------
    def preview(self, action, **args) -> Change:
        return self._plan(action, args)[0]

    def apply(self, action, **args) -> Change:
        """Raises SchemaError without changing anything when the preview has problems."""
        change, run = self._plan(action, args)
        if change.problems:
            raise SchemaError(change.text())
        for layer in self.link.layers:  # another unsaved layer could roll the list back later
            self.link.qgis.require_clean(layer.table)
        linkstore.backup(self.link.path)
        run()
        for layer in self.link.layers:
            show = getattr(self.link.qgis, "apply_list_settings", None)
            if show:
                show(layer.table)
        self.link.unsaved = True
        self.link.persist_if_committed()
        return change

    def waiting_fields(self):
        """QGIS fields that are not sent to Rhino until approved."""
        for layer in self.link.layers:
            self.link.qgis.discover(layer.table)
        return [a for a in self.schema.all() if a.status == "pending" and a.field]

    def send_fields(self) -> int:
        """Approves every waiting QGIS field. Only the list changes, so this also works
        with unsaved edits, as left by the field calculator."""
        waiting = self.waiting_fields()
        for item in waiting:
            self.schema.update(item.attr_id, status="active")
        if waiting:
            self.link.unsaved = True
            self.link.persist_if_committed()
        return len(waiting)

    # -- deletes made in one application reach the other ------------------------
    def follow_removed_fields(self) -> list:
        """A field deleted (and saved) in QGIS removes its key from the Rhino objects.
        Returns Issues that say what happened."""
        take = getattr(self.link.qgis, "take_removed_fields", None)
        found = []
        for table, name in sorted(take() if take else ()):
            if table not in {l.table for l in self.link.layers}:
                continue
            item = self.schema.by_field(table, name)
            if item is None or name in self.link.qgis.field_names(table):
                continue  # already handled, or replaced by a field of the same name
            records = self._scan()
            uuids = self._table_uuids(records, table)
            in_rhino = self._rhino_values(records, table, item.key)
            label = display_key(item.key)
            if item.property_name or item.direction in ("to_qgis", "ignore"):
                in_rhino = {}  # Rhino computes or owns these: nothing is removed there
            elif in_rhino and self.link.rhino.locked(set(in_rhino)):
                found.append(Issue(Severity.WARNING, "W_FIELD_DELETE",
                                   f"The field '{name}' was deleted in QGIS, but some Rhino objects that have "
                                   f"'{label}' are locked or hidden.",
                                   "Unlock them, then delete the key in the Rhino panel's key list."))
                continue
            linkstore.backup(self.link.path)
            if in_rhino:
                self._write_rhino({u: {item.key: None} for u in in_rhino})
            self.schema.remove(item.attr_id)
            self._rewrite_baselines(uuids, item.key)
            self.link.unsaved = True
            found.append(Issue(Severity.INFO, "I_KEY_REMOVED",
                               f"'{label}' was deleted in QGIS: removed from {len(in_rhino)} Rhino object(s).",
                               "Rhino's Undo brings the values back there." if in_rhino else ""))
        return found

    def drop_unused_keys(self, candidates) -> list:
        """``candidates``: (table, key) pairs that a sync has just removed from a QGIS
        feature because Rhino removed them. When no object has the key any more, its
        field goes too. Keys carrying settings or a type of their own are kept: they
        were set up on purpose. Returns (Issues, pairs to try again after saving)."""
        found, later = [], []
        records = None
        for table, key in sorted(candidates):
            item = self.schema.by_key(table, key)
            if (item is None or item.property_name or key.startswith((GEOMETRY_PREFIX, PROPERTY_PREFIX))
                    or item.direction != "both" or item.type != "text" or item.status == "orphaned"
                    or any(getattr(item, name) for name in ("alias", "description", "required", "default",
                                                            "allowed", "unit"))):
                continue
            records = self._scan() if records is None else records
            if self._rhino_values(records, table, key) or self.link.qgis.texts(table, item):
                continue
            try:
                self.link.qgis.require_clean(table)
            except SchemaError:
                later.append((table, key))
                continue
            linkstore.backup(self.link.path)
            uuids = self._table_uuids(records, table)
            if item.field:
                self.link.qgis.delete_field(table, item.field)
            self.schema.remove(item.attr_id)
            self._rewrite_baselines(uuids, key)
            self.link.unsaved = True
            found.append(Issue(Severity.INFO, "I_KEY_REMOVED",
                               f"No Rhino object has '{display_key(key)}' any more: its field was removed "
                               f"from '{table}'.", "Adding the key again in Rhino brings the field back."))
        if take := getattr(self.link.qgis, "take_removed_fields", None):
            take()  # our own deletions are not the user's
        return found, later

    def approve_all(self) -> int:
        pending = [a for a in self.schema.all() if a.status == "pending"]
        for item in pending:
            self.apply("approve", attr_id=item.attr_id)
        return len(pending)

    def _plan(self, action, args):
        if action not in ACTIONS:
            raise SchemaError(f"Unknown action '{action}'.")
        records = self._scan()
        change = Change(action)
        for layer in self.link.layers:
            try:
                self.link.qgis.require_clean(layer.table)
            except SchemaError as error:
                change.problems.append(str(error))
        if action in ("add", "add_property"):
            return change, getattr(self, "_" + action)(change, records, **args)
        item = self.schema.get(args.pop("attr_id"))
        in_qgis = {} if item.status == "orphaned" else self.link.qgis.texts(item.table, item)
        in_rhino = self._rhino_values(records, item.table, item.key)
        change.qgis_objects, change.rhino_objects = len(in_qgis), len(in_rhino)
        return change, getattr(self, "_" + action)(change, records, item, in_qgis, in_rhino, **args)

    def _require_writable(self, change, uuids):
        locked = self.link.rhino.locked(set(uuids))
        if locked:
            change.problems.append(f"{locked} Rhino object(s) are locked or hidden.")

    def _write_rhino(self, changes_by_uuid):
        operations = [Operation(OperationKind.UPDATE_ATTRIBUTES, u, attribute_changes=c)
                      for u, c in changes_by_uuid.items()]
        failed = [r for r in self.link.rhino.apply(operations) if not r.ok]
        if failed:
            raise SchemaError(f"Rhino refused {len(failed)} change(s): {failed[0].issue.message} "
                              "A backup of the link file was made before this action.")

    def _rewrite_baselines(self, table_uuids, old_key, new_key=None):
        for uuid in table_uuids:
            baseline = self.link.state.baselines.get(uuid)
            if baseline is None:
                continue
            sides = []
            for side in (baseline.qgis, baseline.rhino):
                hashes = dict(side.attr_hashes)
                value = hashes.pop(old_key, None)
                if new_key and value is not None:
                    hashes[new_key] = value
                sides.append(SideBaseline(side.geom_hash, hashes))
            self.link.state.baselines[uuid] = Baseline(*sides)

    def _table_uuids(self, records, table):
        self.link.qgis.snapshot()
        own = set(self.link.qgis.feature_ids_in(table))
        return own | {r.uuid for r in self._in_table(records, table)}

    def _add(self, change, records, table, key, type="text"):
        change.summary = f"Add the key '{key}' ({type}) to '{table}'."
        try:
            check_user_key(key)
            twin = self.schema.case_twin(table, key)
            if twin:
                change.problems.append(f"'{twin.key}' already exists (Rhino ignores capitals in keys).")
        except SchemaError as error:
            change.problems.append(str(error))
        if type not in TYPES:
            change.problems.append(f"Unknown type '{type}'.")
        if any(key.lower() in map(str.lower, r.attributes) for r in self._in_table(records, table)):
            change.problems.append(f"Rhino objects already use '{key}'; pull and approve it instead.")

        def run():
            name = field_name_for(key, self.link.qgis.field_names(table))
            self.link.qgis.add_field(table, name, type)
            self.schema.add(table, key, name, type)

        return run

    def _add_property(self, change, records, table, name):
        change.summary = f"Show the Rhino property '{name}' in '{table}'."
        self._path(table)
        key = PROPERTY_PREFIX + name
        if name not in PROPERTIES:
            change.problems.append(f"Unknown property '{name}'.")
        elif self.schema.by_key(table, key):
            change.problems.append(f"The property is already shown in '{table}'.")

        def run():
            kind = PROPERTIES[name][0]
            field_name = field_name_for(f"rhino_{name}", self.link.qgis.field_names(table))
            self.link.qgis.add_field(table, field_name, kind)
            self.schema.add(table, key, field_name, kind)

        return run

    def _direction(self, change, records, item, in_qgis, in_rhino, direction):
        names = {"both": "both ways", "to_qgis": "from Rhino to QGIS only",
                 "to_rhino": "from QGIS to Rhino only", "ignore": "not at all"}
        change.summary = f"Sync '{display_key(item.key)}' {names.get(direction, '?')}."
        if direction not in DIRECTIONS:
            change.problems.append(f"Unknown direction '{direction}'.")
        elif item.read_only and direction in ("both", "to_rhino"):
            change.problems.append("Rhino computes this property: QGIS can only display it.")
        elif direction in ("to_qgis", "to_rhino"):
            change.summary += " Later edits on the receiving side stay there until the other side changes."

        def run():
            if direction == "ignore":
                self._rewrite_baselines(self._table_uuids(records, item.table), item.key)
            self.schema.update(item.attr_id, direction=direction)

        return run

    def _settings(self, change, records, item, in_qgis, in_rhino, **values):
        change.summary = f"Change the list settings of '{display_key(item.key)}'. No values are altered."
        unknown = set(values) - set(SETTINGS)
        updated = item
        if unknown:
            change.problems.append(f"Unknown setting(s): {', '.join(sorted(unknown))}.")
        else:
            try:
                updated = type(item)(**dict(item.__dict__, **values))
            except SchemaError as error:
                change.problems.append(str(error))
        if not change.problems:
            if updated.default and invalid(updated.type, [updated.default]):
                change.problems.append(f"The default is not a valid {updated.type}.")
            bad = invalid(updated.type, updated.choices)
            if bad:
                change.problems.append(f"'{bad[0]}' is not a valid {updated.type}.")
            breaking = sum(1 for v in (in_rhino or in_qgis).values() if updated.problem_with(v))
            if breaking:
                change.summary += f" {breaking} existing value(s) do not meet them and will be reported."

        def run():
            self.schema.update(item.attr_id, **values)

        return run

    def _merge(self, change, records, item, in_qgis, in_rhino, into, winner="target"):
        """Moves one key's values into another key of the same layer, then deletes it."""
        other = self.schema.get(into)
        change.destructive = True
        change.summary = f"Merge '{display_key(item.key)}' into '{display_key(other.key)}' in '{item.table}'."
        if other.attr_id == item.attr_id or other.table != item.table:
            change.problems.append("Choose another key of the same layer.")
        if item.property_name or other.property_name:
            change.problems.append("Rhino properties cannot be merged.")
        if winner not in ("target", "source"):
            change.problems.append("Choose which value wins.")
        if "orphaned" in (item.status, other.status):
            change.problems.append("A field is missing.")
        if change.problems:
            return lambda: None

        def pick(source, target):
            """The merged value, given each key's value or None."""
            if source is None:
                return target
            return source if target is None or winner == "source" else target

        other_qgis = self.link.qgis.texts(other.table, other)
        other_rhino = self._rhino_values(records, other.table, other.key)
        self._require_writable(change, in_rhino)
        both = set(in_rhino) & set(other_rhino)
        clashes = sum(1 for u in both if in_rhino[u] != other_rhino[u])
        features = set(in_qgis) & set(other_qgis)
        clashes = max(clashes, sum(1 for f in features if in_qgis[f] != other_qgis[f]))
        if clashes:
            change.summary += f" {clashes} object(s) have two different values; the {winner}'s is kept."
        values = [pick(in_qgis.get(f), other_qgis.get(f)) for f in set(in_qgis) | set(other_qgis)]
        bad = invalid(other.type, sorted({v for v in values if v}))
        if bad:
            change.problems.append(f"'{bad[0]}' is not a valid {other.type}.")

        def run():
            uuids = self._table_uuids(records, item.table)
            writes = {u: {item.key: None, other.key: pick(v, other_rhino.get(u))} for u, v in in_rhino.items()}
            self._write_rhino(writes)
            self.link.qgis.store_texts(item.table, other,
                                       {f: pick(v, other_qgis.get(f)) for f, v in in_qgis.items()})
            self.link.qgis.store_texts(item.table, item, {f: None for f in in_qgis})
            if item.field:
                self.link.qgis.delete_field(item.table, item.field)
            self.schema.remove(item.attr_id)
            self._rewrite_baselines(uuids, item.key)
            self._agree(uuids, other)

        return run

    def _agree(self, uuids, item):
        """Records a key as synchronized where both sides now hold the same text; where
        they differ it is forgotten, so the difference is shown as a conflict."""
        qgis = {r.uuid: r for r in self.link.qgis.snapshot(set(uuids))}
        rhino = {r.uuid: r for r in self.link.rhino.snapshot(set(uuids))}
        for uuid in uuids:
            baseline = self.link.state.baselines.get(uuid)
            if baseline is None or uuid not in qgis or uuid not in rhino:
                continue
            values = [records[uuid].attributes.get(item.key) for records in (qgis, rhino)]
            sides = []
            for side, value in zip((baseline.qgis, baseline.rhino), values):
                hashes = dict(side.attr_hashes)
                hashes.pop(item.key, None)
                if value is not None and values[0] == values[1]:
                    hashes.update(attribute_hashes({item.key: value}))
                sides.append(SideBaseline(side.geom_hash, hashes))
            self.link.state.baselines[uuid] = Baseline(*sides)

    def _rename(self, change, records, item, in_qgis, in_rhino, new_key):
        if item.key.startswith(GEOMETRY_PREFIX) and not new_key.startswith(GEOMETRY_PREFIX):
            new_key = GEOMETRY_PREFIX + new_key
        change.summary = (f"Rename '{display_key(item.key)}' to '{display_key(new_key)}' in '{item.table}' "
                          "and on its Rhino objects.")
        if item.property_name:
            change.problems.append("A Rhino property has a fixed name. Set an alias instead.")
        try:
            check_key(new_key)
            check_user_key(plain_key(new_key))
        except SchemaError as error:
            change.problems.append(str(error))
        if new_key == item.key:
            change.problems.append("The name is unchanged.")
        elif self.schema.case_twin(item.table, new_key, ignore=item.attr_id) or any(
                key.lower() == new_key.lower() and key != item.key
                for r in self._in_table(records, item.table) for key in r.attributes):
            change.problems.append(f"'{new_key}' is already in use.")
        self._require_writable(change, in_rhino)

        def run():
            uuids = self._table_uuids(records, item.table)
            self._write_rhino({u: {item.key: None, new_key: v} for u, v in in_rhino.items()})
            name = item.field
            if item.field and item.status != "orphaned":
                others = [n for n in self.link.qgis.field_names(item.table) if n != item.field]
                name = field_name_for(plain_key(new_key), others)
                if name != item.field:
                    self.schema.update(item.attr_id, field=name)
                    self.link.qgis.rename_field(item.table, item.field, name)
            self.schema.update(item.attr_id, key=new_key, field=name)
            self._rewrite_baselines(uuids, item.key, new_key)

        return run

    def _delete(self, change, records, item, in_qgis, in_rhino, keep_data=False):
        if item.property_name:
            change.summary = f"Stop showing the property '{item.property_name}' in '{item.table}'."

            def hide():
                uuids = self._table_uuids(records, item.table)
                if item.field and item.status != "orphaned":
                    self.link.qgis.delete_field(item.table, item.field)
                self.schema.remove(item.attr_id)
                self._rewrite_baselines(uuids, item.key)

            return hide
        if keep_data:
            return self._ignore(change, records, item, in_qgis, in_rhino, ignored=True)
        change.destructive = True
        change.summary = (f"Delete '{item.key}' and its values from '{item.table}' and from its "
                          "Rhino objects.")
        self._require_writable(change, in_rhino)

        def run():
            uuids = self._table_uuids(records, item.table)
            self._write_rhino({u: {item.key: None} for u in in_rhino})
            if item.status != "orphaned":
                self.link.qgis.store_texts(item.table, item, {f: None for f in in_qgis})
                if item.field:
                    self.link.qgis.delete_field(item.table, item.field)
            self.schema.remove(item.attr_id)
            self._rewrite_baselines(uuids, item.key)

        return run

    def _ignore(self, change, records, item, in_qgis, in_rhino, ignored=True):
        change.summary = (f"Stop syncing '{item.key}'. Both sides keep their values." if ignored
                          else f"Sync '{item.key}' again. Values that differ will show as conflicts.")

        def run():
            if ignored:  # forget the last synced value, so differences ask instead of overwriting
                self._rewrite_baselines(self._table_uuids(records, item.table), item.key)
            self.schema.update(item.attr_id, direction="ignore" if ignored else "both")

        return run

    def _retype(self, change, records, item, in_qgis, in_rhino, type):
        change.summary = f"Change '{item.key}' from {item.type} to {type}. Stored text is not altered."
        if type not in TYPES:
            change.problems.append(f"Unknown type '{type}'.")
        else:
            bad = invalid(type, sorted({v for v in list(in_qgis.values()) + list(in_rhino.values()) if v != ""}))
            if bad:
                shown = ", ".join(repr(v) for v in bad[:5])
                change.problems.append(f"{len(bad)} value(s) are not valid {type}: {shown}")
        if item.status == "orphaned":
            change.problems.append("The field is missing.")

        def run():
            if item.field:
                self.link.qgis.retype_field(item.table, item, type)
            self.schema.update(item.attr_id, type=type)

        return run

    def _approve(self, change, records, item, in_qgis, in_rhino, type=None):
        chosen = type or (item.type if item.field else "text")
        change.summary = f"Approve '{item.key}' as {chosen} in '{item.table}'."
        if item.status != "pending":
            change.problems.append("Only pending attributes can be approved.")
        if chosen not in TYPES:
            change.problems.append(f"Unknown type '{chosen}'.")

        def run():
            if item.field:
                self.schema.update(item.attr_id, status="active")
                return
            texts = self.link.qgis.texts(item.table, item)
            name = field_name_for(plain_key(item.key), self.link.qgis.field_names(item.table))
            self.link.qgis.add_field(item.table, name, chosen)
            updated = self.schema.update(item.attr_id, field=name, type=chosen, status="active")
            self.link.qgis.store_texts(item.table, updated, texts)

        return run

    # -- export --------------------------------------------------------------
    def export_list(self, path):
        names = list(Row.__dataclass_fields__)
        write_csv(path, names, [[getattr(row, n) for n in names] for row in self.rows()])

    def export_values(self, path):
        """One line per object and key, with Rhino's exact text."""
        records = self._scan()
        lines = []
        for record in records:
            table = record.layer_path if record.geom_kind == TEXT_KIND else self.link.table_of(record)
            for key, value in sorted(record.attributes.items()):
                item = self.schema.by_key(table, key)
                lines.append([record.uuid, table, key, value, item.type if item else ""])
        write_csv(path, ["uuid", "layer", "key", "value", "type"], lines)
