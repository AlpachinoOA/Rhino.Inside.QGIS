"""RhinoDoc events -> change hints. Import only while Rhino is running.

Handlers only record; they never touch the document (docs/02, Threading).
"""
import logging

import Rhino

from ..core.model import ChangeEvent, ChangeKind, SideName

log = logging.getLogger(__name__)


class DocumentEvents:
    """Mixin for RhinoSide; uses ``settings``, ``families``, ``_serial`` and ``_scan``."""

    def subscribe(self, sink):
        self.unsubscribe()
        self._sink = sink
        self._commands = 0

        def single(kind, name):
            return lambda sender, args: self._object_event(kind, getattr(args, name))

        def replaced(sender, args):
            self._object_event(ChangeKind.MODIFY, args.OldRhinoObject)
            self._object_event(ChangeKind.MODIFY, args.NewRhinoObject)

        def selection(sender, args):
            self._emit(ChangeKind.SELECT)

        def rescan(sender, args):
            self._emit(ChangeKind.RESCAN)

        # A whole comparison takes seconds in a large model, so it is asked for only
        # when something that is synced may have changed. Objects have their own events.
        def layers(sender, args):
            if self._layer_matters(args):
                self._emit(ChangeKind.RESCAN)

        def definitions(sender, args):
            # a new definition arrives with objects of its own; sorting changes nothing
            if str(args.EventType) in ("Modified", "Undeleted", "Deleted"):
                self._emit(ChangeKind.RESCAN)

        def properties(sender, args):
            if str(self._document.ModelUnitSystem) != self.settings.rhino_units:
                self._emit(ChangeKind.RESCAN)

        def begin(sender, args):
            self._commands += 1

        def end(sender, args):
            self._commands = max(0, self._commands - 1)

        document = Rhino.RhinoDoc
        command = Rhino.Commands.Command
        for owner, name, handler in (
                (document, "AddRhinoObject", single(ChangeKind.ADD, "TheObject")),
                (document, "DeleteRhinoObject", single(ChangeKind.DELETE, "TheObject")),
                (document, "UndeleteRhinoObject", single(ChangeKind.ADD, "TheObject")),
                (document, "ModifyObjectAttributes", single(ChangeKind.ATTRIBUTES, "RhinoObject")),
                (document, "ReplaceRhinoObject", replaced),
                (document, "SelectObjects", selection),
                (document, "DeselectObjects", selection),
                (document, "DeselectAllObjects", selection),
                (document, "LayerTableEvent", layers),
                (document, "InstanceDefinitionTableEvent", definitions),
                (document, "DocumentPropertiesChanged", properties),
                (document, "UserStringChanged", rescan),
                (document, "CloseDocument", rescan),
                (document, "EndOpenDocument", rescan),
                (command, "BeginCommand", begin),
                (command, "EndCommand", end)):
            safe = self._safe(handler)
            event = getattr(owner, name)
            event += safe
            self._subscriptions.append((owner, name, safe))  # keeps the delegate alive

    def _layer_matters(self, args) -> bool:
        """Whether a layer change touches paths or layer text. Choosing the current layer,
        showing, hiding, locking, colouring, sorting and adding empty layers do not."""
        kind = str(args.EventType)
        if kind in ("Current", "Sorted", "Added"):
            return False
        if kind != "Modified":
            return True
        old, new = args.OldState, args.NewState
        if old is None or new is None:
            return True
        if str(old.Name) != str(new.Name) or old.ParentLayerId != new.ParentLayerId:
            return True
        return self._strings(old) != self._strings(new)

    @staticmethod
    def _strings(layer):
        found = layer.GetUserStrings()
        return sorted((str(k), str(found[k])) for k in found.AllKeys)

    @staticmethod
    def _safe(handler):
        def safe(sender, args):
            try:
                handler(sender, args)
            except Exception:  # an exception must not cross into .NET
                log.exception("A Rhino event handler failed")

        return safe

    def unsubscribe(self):
        for owner, name, handler in self._subscriptions:
            try:
                event = getattr(owner, name)
                event -= handler
            except Exception:
                log.exception("Could not remove a Rhino event handler")
        self._subscriptions = []
        self._texts.clear()  # without events nothing tells us what changed
        self.invalidate()
        self._sink = None
        self._commands = 0

    def _emit(self, kind, ref="", uuid=None):
        if kind is ChangeKind.RESCAN:
            self.invalidate()
        if self._sink is not None:
            self._sequence += 1
            self._sink(ChangeEvent(SideName.RHINO, kind, ref, self._sequence, uuid=uuid))

    def _object_event(self, kind, obj):
        self.forget_text(obj)
        self.mark_changed(obj)
        if obj is None or obj.Document is None or obj.Document.RuntimeSerialNumber != self._serial:
            return
        ref = str(obj.Id)
        tag = obj.Attributes.GetUserString("rq_link")
        uuid = obj.Attributes.GetUserString("rq_uuid") or self._by_id.get(ref)
        if tag and str(tag) != self.settings.link_id:
            return
        if not tag and ref not in self._by_id:
            index = obj.Attributes.LayerIndex
            if index < 0 or (not self.settings.all_layers
                             and str(obj.Document.Layers[index].FullPath) not in self.families):
                return  # drawing outside the linked layers is none of our business
        if kind is ChangeKind.DELETE and not uuid:
            kind, ref = ChangeKind.RESCAN, ""  # nothing to look up after it is gone
        self._emit(kind, ref, str(uuid) if uuid else None)

    def resolve(self, refs):
        """Identities of objects named by events. The model is read only when that is
        needed to tell: for a new copy of a linked object."""
        found, unclear = set(), []
        for ref in refs:
            known = self._by_id.get(ref)
            if known is None:
                known = self.identity_of_new(ref)
            if known is None:
                unclear.append(ref)
            elif known:
                found.add(known)
        if unclear:
            self._scan()
            found.update(self._by_id[r] for r in unclear if r in self._by_id)
        return found

    def busy(self) -> bool:
        return self._commands > 0
