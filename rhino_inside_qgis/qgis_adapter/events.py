"""QGIS layer signals -> change hints (docs/05-SYNC.md, Events)."""
import logging

from qgis.core import QgsProject

from ..core.model import ChangeEvent, ChangeKind, SideName

log = logging.getLogger(__name__)


class LayerEvents:
    """Mixin for QgisSide; uses ``layers``, ``_layer`` and ``_identities``."""

    def subscribe(self, sink):
        self.listen()
        self._sink = sink

    def unsubscribe(self):
        self._sink = None

    def listen(self):
        """Connects once, for the life of the link: Grasshopper follows changes with or
        without a live link."""
        if self._event_connections:
            return
        for table, layer in self.layers.items():
            self._listen_layer(table, layer)

        self._listen_texts()

        def removed(layer_ids):
            ids = set()
            for layer in list(self.layers.values()) + [self.text_table.layer]:
                try:
                    ids.add(layer.id())
                except RuntimeError:
                    pass
            if ids & set(layer_ids):
                self._emit(ChangeKind.RESCAN)

        self._listen(QgsProject.instance().layersWillBeRemoved, removed)

    def _listen_texts(self):
        """Text rows have no identity of their own: any change compares everything."""
        layer = self.text_table.layer
        quiet = {"saving": False}

        def changed(*_):
            if not quiet["saving"]:
                self._emit(ChangeKind.RESCAN)

        def saving(*_):
            quiet["saving"] = True

        def saved(*_):
            quiet["saving"] = False

        for signal in (layer.featureAdded, layer.featureDeleted, layer.attributeValueChanged):
            self._listen(signal, changed, layer)
        self._listen(layer.beforeCommitChanges, saving, layer)
        self._listen(layer.afterCommitChanges, saved, layer)
        self._listen(layer.beforeRollBack, saving, layer)

        def rolled_back(*_):
            quiet["saving"] = False
            self._emit(ChangeKind.ROLLBACK)

        self._listen(layer.afterRollBack, rolled_back, layer)

    def _follow(self, layer):
        """Notes when QGIS deletes a layer, and returns a key for it. A signal of a deleted
        layer must never be touched again: disconnecting it crashes QGIS (this happened on
        closing, when QGIS removes its layers before it unloads plugins)."""
        key = id(layer)
        if key not in self._followed:
            self._followed[key] = layer  # keeps the Python object, so the key stays unique
            layer.willBeDeleted.connect(lambda k=key: self._deleted.add(k))
        return key

    def _listen(self, signal, slot, layer=None):
        def safe(*args):
            try:
                slot(*args)
            except Exception:  # an exception must not escape into Qt
                log.exception("A QGIS event handler failed")

        owner = None if layer is None else self._follow(layer)
        signal.connect(safe)
        self._event_connections.append((signal, safe, owner))

    def _listen_layer(self, table, layer):
        # commit renumbers new features and rollback undoes them: neither is a user edit
        quiet = {"commit": False, "rollback": False, "discarding": False}

        def change(kind):
            def handler(fid, *_):
                if not quiet["commit"] and not quiet["rollback"]:
                    self._emit(kind, table, fid)

            return handler

        def schema_changed(*_):
            if not quiet["commit"] and not quiet["rollback"]:
                self._emit(ChangeKind.RESCAN)

        deleting = []  # fields the pending save removes

        def before_commit(*_):
            quiet["commit"] = True
            deleting.clear()
            buffer = layer.editBuffer()
            if buffer is not None:
                saved = layer.dataProvider().fields()
                deleting.extend(saved.at(i).name() for i in buffer.deletedAttributeIds()
                                if 0 <= i < saved.count())

        def after_commit(*_):
            quiet["commit"] = False
            if deleting:  # saved for good: Rhino follows at the next sync (at once when live)
                self._removed_fields.update((table, name) for name in deleting)
                deleting.clear()
                self._emit(ChangeKind.RESCAN)

        def before_rollback(*_):
            quiet["rollback"], quiet["discarding"] = True, layer.isModified()

        def after_rollback(*_):
            quiet["rollback"] = False
            if quiet["discarding"]:
                self._emit(ChangeKind.ROLLBACK)

        def renumbered(*_):  # saved new features get other ids
            revision = self._revisions[table] = self._revisions.get(table, 0) + 1
            self._structure[table] = revision

        self._listen(layer.committedFeaturesAdded, renumbered, layer)
        self._listen(layer.committedFeaturesRemoved, renumbered, layer)
        self._listen(layer.featureAdded, change(ChangeKind.ADD), layer)
        self._listen(layer.featureDeleted, change(ChangeKind.DELETE), layer)
        self._listen(layer.geometryChanged, change(ChangeKind.MODIFY), layer)
        self._listen(layer.attributeValueChanged, change(ChangeKind.ATTRIBUTES), layer)
        self._listen(layer.attributeAdded, schema_changed, layer)
        self._listen(layer.attributeDeleted, schema_changed, layer)
        self._listen(layer.beforeCommitChanges, before_commit, layer)
        self._listen(layer.afterCommitChanges, after_commit, layer)
        self._listen(layer.beforeRollBack, before_rollback, layer)
        self._listen(layer.afterRollBack, after_rollback, layer)
        self._listen(layer.selectionChanged, lambda *_: self._emit(ChangeKind.SELECT), layer)
        # writes that bypass the edit buffer, such as some processing tools
        self._listen(layer.dataProvider().dataChanged, schema_changed, layer)

    def changes_since(self, table, revision):
        """Feature ids whose values changed after ``revision``, or None when features or
        fields were added or removed, so that everything must be read again."""
        if self._structure.get(table, 0) > revision:
            return None
        return {fid for fid, at in self._changed.get(table, {}).items() if at > revision}

    def _emit(self, kind, table="", fid=None):
        if kind is not ChangeKind.SELECT:
            for name in ([table] if table else list(self.layers)):
                revision = self._revisions[name] = self._revisions.get(name, 0) + 1
                if fid is not None and kind in (ChangeKind.ATTRIBUTES, ChangeKind.MODIFY):
                    self._changed.setdefault(name, {})[fid] = revision
                else:
                    self._structure[name] = revision
        if self._sink is None:
            return
        if table and table not in self.layers:
            return  # a layer that is no longer part of the link
        ref = f"{table}:{fid}" if fid is not None else ""
        if kind is ChangeKind.DELETE and ref not in self._by_ref:
            # an unknown deletion cannot be looked up afterwards: compare everything instead
            kind, ref = ChangeKind.RESCAN, ""
        self._sequence += 1
        self._sink(ChangeEvent(SideName.QGIS, kind, ref, self._sequence, uuid=self._by_ref.get(ref)))

    def stop_listening(self):
        for signal, slot, owner in self._event_connections:
            if owner in self._deleted:
                continue  # Qt dropped the connection together with the layer
            try:
                signal.disconnect(slot)
            except (TypeError, RuntimeError):
                pass
        self._event_connections = []
        self._sink = None

    def refresh_identities(self):
        """After a commit: saved new features have other ids. The layers concerned said
        so by signal, so only they are read again."""
        self._by_ref.clear()  # ids from before a commit may now mean other features
        self._identity_key = None
        before, self._trusting = self._trusting, bool(self._event_connections)
        try:
            self._identities()
        finally:
            self._trusting = before

    def resolve(self, refs):
        """Identities of features named by events, as they are now."""
        self._identities()
        return {self._by_ref[r] for r in refs if r in self._by_ref}

    def busy(self) -> bool:
        for table in self.layers:
            active = getattr(self._layer(table), "isEditCommandActive", None)
            if active is not None and active():
                return True
        return False
