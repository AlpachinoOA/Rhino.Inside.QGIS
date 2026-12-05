"""The Rhino Side. Import only while Rhino is running.

Linked objects carry the user text rq_uuid and rq_link; the pieces of multipart
or non-planar polygons also carry rq_part and rq_ring (docs/03-GEOMETRY.md).
"""
import math
import uuid as uuidlib
from contextlib import contextmanager

import Rhino
import Rhino.Geometry as rg
from System import Array, Guid, String
from System.Collections.Generic import List

from ..core import compact, payload, texts
from ..core.geometry import SimpleGeometry
from ..core.transform import LinkFrame
from ..core.hashing import CHANGE_TOLERANCE_METRES, geometry_hash
from ..core.model import LAYER_TARGET, Issue, ObjectRecord, OperationKind, OpResult, Severity
from ..core.schema import GEOMETRY_PREFIX, PROPERTY_PREFIX
from . import blocks, native, scopes
from .events import DocumentEvents
from .geometry import UNSUPPORTED, Piece, Unsupported, build_pieces, outline_curve, read_pieces
from .raster import RASTER_KEY
from .proxy import ProxyError, block_proxy, make_proxy

LINK_KEY, UUID_KEY, PART_KEY, RING_KEY = "rq_link", "rq_uuid", "rq_part", "rq_ring"
FAR_METRES = 20_000


def active_document():
    document = Rhino.RhinoDoc.ActiveDoc
    if document is None:
        raise RuntimeError("Rhino has no active document.")
    return document


def metres_per_unit(document) -> float:
    return Rhino.RhinoMath.UnitScale(document.ModelUnitSystem, Rhino.UnitSystem.Meters)


def unit_name(document) -> str:
    return str(document.ModelUnitSystem)


_SEPARATOR = chr(0)


def _user_text(obj):
    """Every crossing into .NET costs about 10 microseconds: with long attribute lists
    reading key by key took most of a sync, so keys and values cross as two strings."""
    attributes = obj.Attributes
    count = attributes.UserStringCount
    if not count:
        return {}
    strings = attributes.GetUserStrings()
    if count <= 4:  # the usual case: asking for each text is then the cheapest way
        return {str(strings.GetKey(i)): str(strings.Get(i)) for i in range(count)}
    values = Array.CreateInstance(String, count)
    strings.CopyTo(values, 0)
    keys = str(String.Join(_SEPARATOR, strings.AllKeys)).split(_SEPARATOR)
    found = str(String.Join(_SEPARATOR, values)).split(_SEPARATOR)
    if len(keys) != count or len(found) != count:  # a text holds the separator itself
        return {str(strings.GetKey(i)): str(strings.Get(i)) for i in range(count)}
    return dict(zip(keys, found))


def _number(text):
    try:
        return int(text)
    except (TypeError, ValueError):
        return 0


class ApplyError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


# link settings that change what a record of an object looks like
SHOWN_BY = ("compact_paths", "link_id", "frame", "curves", "curve_accuracy_mm", "proxy_mode", "quality", "tolerance",
            "all_layers")


def _listed(obj) -> bool:
    """Whether the document's normal object list (what a whole read walks) holds it."""
    return not (obj.IsDeleted or obj.IsInstanceDefinitionGeometry or obj.IsReference
                or obj.ObjectType in (Rhino.DocObjects.ObjectType.Grip, Rhino.DocObjects.ObjectType.Light,
                                      Rhino.DocObjects.ObjectType.Phantom))


class RhinoSide(DocumentEvents):
    def __init__(self, settings, linked_layers, state_provider, document=None):
        self._settings = None
        # The linked objects as last read. While events are watched, a live step brings
        # this up to date from the objects the events named instead of reading everything.
        self._index = None  # object id -> grouping key
        self._buckets, self._made, self._groups = {}, {}, {}
        self._changed_ids, self._id_texts, self._paths = set(), {}, {}
        self._shapes = {}  # how editable objects were read: key -> (shape, hash)
        self.settings = settings
        self.families = {}  # Rhino layer path -> the geometry families linked to it
        for info in linked_layers:
            self.add_layer(info)
        self._state = state_provider
        self._document = document or active_document()
        self._serial = self._document.RuntimeSerialNumber
        self._objects = {}  # uuid -> [RhinoObject], refreshed by every scan
        self._issues = []
        self._subscriptions, self._sink, self._sequence, self._commands = [], None, 0, 0
        self._by_id = {}  # object id -> identity, as of the last scan
        self._batch_depth, self._cached_scan = 0, None
        # Rhino gives an object a new runtime serial number on every edit, so results for a
        # serial number never go stale. Hashing and meshing are slow and repeat within a sync.
        self._native = {}  # runtime serial number -> (change hash, payload, Proxy, type name)
        # runtime serial number -> user text. Used only for live steps, whose knowledge
        # comes from Rhino's events anyway: every event drops its object's entry.
        # A full preview, push or pull always reads again.
        self._texts, self._trust_texts = {}, False
        self._unit_metres = None
        self.reporter = None  # callable(label, done, total) while someone is waiting
        self._blocks = blocks.Definitions()

    @property
    def settings(self):
        return self._settings

    @settings.setter
    def settings(self, value):
        before, self._settings = self._settings, value
        if before is not None and any(getattr(before, n, None) != getattr(value, n, None) for n in SHOWN_BY):
            self.redraw_displays()
            self.invalidate()

    def invalidate(self):
        """The next read walks the whole document."""
        self._index = None
        self._cached_scan = None

    def mark_changed(self, obj):
        if obj is not None:
            self._changed_ids.add(str(obj.Id))

    def trust_events(self, on):
        self._trust_texts = bool(on) and bool(self._subscriptions)

    def forget_text(self, obj):
        if obj is not None:
            self._texts.pop(int(obj.RuntimeSerialNumber), None)

    def file_path(self):
        return str(self._document.Path or "")

    def _text_of(self, obj):
        serial = int(obj.RuntimeSerialNumber)
        if self._trust_texts:
            found = self._texts.get(serial)
            if found is not None:
                return found
        found = self._texts[serial] = _user_text(obj)
        return found

    def add_layer(self, info):
        new_path = info.rhino_path not in self.families
        self.families.setdefault(info.rhino_path, set()).add(info.family)
        # which objects belong to the link changes only with a newly linked Rhino layer;
        # what a record looks like is checked against the families when it is reused
        if new_path and not getattr(self.settings, "all_layers", False):
            self.invalidate()
        self._cached_scan = None

    def set_layers(self, linked_layers):
        self.families.clear()
        for info in linked_layers:
            self.add_layer(info)

    def linked(self, path) -> bool:
        """Whether this Rhino layer belongs to the link."""
        if getattr(self.settings, "all_layers", False) or path in self.families:
            return True
        return compact.ANY in self.families and compact.takes(self.settings, path)

    def _families_of(self, path) -> set:
        found = self.families.get(path)
        if found is None and compact.ANY in self.families and compact.takes(self.settings, path):
            found = self.families[compact.ANY]
        return found or set()

    def layer_names(self, uuids=None) -> dict:
        """{identity: Rhino layer path} of linked objects, as of the last read."""
        document, groups = self._scan()
        chosen = groups if uuids is None else [u for u in uuids if u in groups]
        return {u: self._layer_path(document, groups[u][0][0]) for u in chosen}

    def layer_colours(self) -> dict:
        document = self.document()
        found = {}
        for layer in document.Layers:
            if not layer.IsDeleted:
                colour = layer.Color
                found[str(layer.FullPath)] = f"{colour.R},{colour.G},{colour.B}"
        return found

    def _closed_curves_are_polygons(self, path, tagged_as_ring):
        """On a layer linked only for polygons a closed polyline is a polygon; where lines
        are linked too, only pieces marked as polygon rings are."""
        families = self._families_of(path)
        return "polygon" in families and (families == {"polygon"} or tagged_as_ring)

    def document(self):
        """A link belongs to one document and one unit system (docs/05-SYNC.md)."""
        current = active_document()
        if current.RuntimeSerialNumber != self._serial:
            raise RuntimeError("A different Rhino document is active. Close and reopen the link.")
        expected = self.settings.rhino_units
        if unit_name(current) != expected:
            raise RuntimeError(f"Rhino units are {unit_name(current)} but the link uses {expected}.")
        return current

    def count_present(self, ids, limit=400):
        """How many of the object ids (up to ``limit`` of them) are in the document."""
        from System import Guid

        found = 0
        objects = active_document().Objects
        for text in list(ids)[:limit]:
            ok, identity = Guid.TryParse(text)
            if ok and objects.FindId(identity) is not None:
                found += 1
        return found

    def take_issues(self):
        issues, self._issues = self._issues, []
        return issues

    def object_ids(self):
        found = {}
        for uuid, objects in self._objects.items():
            known = self._id_texts.get(uuid)
            if known is None or known[0] is not objects:  # asking Rhino for ids adds up
                known = self._id_texts[uuid] = (objects, [str(o.Id) for o in objects])
            found[uuid] = list(known[1])
        return found

    def close(self):
        self.unsubscribe()
        self._objects = {}
        self._native = {}
        self._texts, self._shapes = {}, {}
        self._index, self._id_texts = None, {}
        # holding on to Rhino objects makes Rhino's shutdown slow
        self._buckets, self._made, self._groups = {}, {}, {}
        self._by_id, self._paths, self._cached_scan = {}, {}, None
        self._changed_ids = set()
        self._blocks.clear()

    # -- reading -------------------------------------------------------------
    def _layer_path(self, document, obj):
        index = obj.Attributes.LayerIndex
        if not self._batch_depth:
            return str(document.Layers[index].FullPath)
        found = self._paths.get(index)
        if found is None:
            found = self._paths[index] = str(document.Layers[index].FullPath)
        return found

    def _provisional(self, key):
        return str(uuidlib.uuid5(uuidlib.UUID(self.settings.link_id), f"rhino:{key}"))

    @contextmanager
    def batch(self):
        """Within one synchronous sync step nothing else can edit the document, so one
        scan serves every read. Any write of ours discards it."""
        self._batch_depth += 1
        try:
            yield
        finally:
            self._batch_depth -= 1
            if not self._batch_depth:
                self._cached_scan = None

    def _scan(self):
        if not self._batch_depth:
            return self._read_document()
        if self._cached_scan is None:
            self._cached_scan = self._read_document()
        else:
            self.document()  # still refuse a document or unit change
        return self._cached_scan

    def _read_document(self):
        """Groups document objects into linked objects without changing anything."""
        document = self.document()
        self._blocks.new_read()
        self._paths = {}
        if self._trust_texts and self._index is not None:
            self._update_index(document)
        else:
            self._build_index(document)
        return document, self._groups

    def _key_of(self, document, obj, text):
        """What an object is grouped by, or None when it is not part of this link."""
        if RASTER_KEY in text:
            return None
        if text.get(LINK_KEY) == self.settings.link_id and text.get(UUID_KEY):
            return "tag", text[UUID_KEY]
        if LINK_KEY not in text and self.linked(self._layer_path(document, obj)):
            return "new", str(obj.Id)  # drawn in Rhino on a linked layer
        return None

    def _file(self, document, ref, obj, text):
        key = self._key_of(document, obj, text)
        if key is not None:
            self._index[ref] = key
            self._buckets.setdefault(key, {})[ref] = (obj, text)
        return key

    def _build_index(self, document):
        self._changed_ids = set()
        self._index, self._buckets, self._made, self._groups = {}, {}, {}, {}
        self._objects, self._id_texts = {}, {}
        settings = Rhino.DocObjects.ObjectEnumeratorSettings()
        settings.NormalObjects = settings.LockedObjects = settings.HiddenObjects = True
        for obj in document.Objects.GetObjectList(settings):
            self._file(document, str(obj.Id), obj, self._text_of(obj))
        known = self._state().object_ids
        for key in sorted(self._buckets, key=lambda k: k[0] != "tag"):  # linked ones first
            self._regroup(key, known)

    def _update_index(self, document):
        """Re-reads only the objects that events have named since the last read."""
        changed, self._changed_ids = self._changed_ids, set()
        touched = {}
        for ref in changed:
            old = self._index.pop(ref, None)
            if old is not None:
                self._buckets[old].pop(ref, None)
                touched[old] = None
            obj = document.Objects.FindId(Guid(ref))
            if obj is not None and _listed(obj):
                key = self._file(document, ref, obj, self._text_of(obj))
                if key is not None:
                    touched[key] = None
        known = self._state().object_ids
        for key in touched:
            self._regroup(key, known)

    def _regroup(self, key, known):
        for uuid in self._made.pop(key, ()):
            self._groups.pop(uuid, None)
            self._objects.pop(uuid, None)
        bucket = self._buckets.get(key)
        if not bucket:
            self._buckets.pop(key, None)
            return
        kind, value = key
        if kind == "tag":
            made = self._split_copies(value, list(bucket.values()), set(known.get(value, ())))
        else:
            made = {self._provisional(value): list(bucket.values())}
        for uuid, entries in made.items():
            if len(entries) > 1:
                entries.sort(key=lambda e: (_number(e[1].get(PART_KEY)), _number(e[1].get(RING_KEY))))
            self._groups[uuid] = entries
            self._objects[uuid] = [obj for obj, _ in entries]
            for ref, (obj, _) in zip(self._refs_of(bucket, entries), entries):
                self._by_id[ref] = uuid
        self._made[key] = list(made)

    @staticmethod
    def _refs_of(bucket, entries):
        refs = {id(entry[0]): ref for ref, entry in bucket.items()}
        return [refs[id(obj)] for obj, _ in entries]

    def _split_copies(self, uuid, entries, known_ids):
        """Copy and paste duplicates the identity. Originals (known at the last sync,
        otherwise oldest) keep it; each copied set becomes a new object."""
        slots = {}
        for obj, text in entries:
            slot = (_number(text.get(PART_KEY)), _number(text.get(RING_KEY)))
            slots.setdefault(slot, []).append((obj, text))
        original, copies = [], []
        for candidates in slots.values():
            candidates.sort(key=lambda e: (str(e[0].Id) not in known_ids, e[0].RuntimeSerialNumber))
            original.append(candidates[0])
            copies.extend(candidates[1:])
        result = {uuid: original}
        clusters = {}
        for obj, text in copies:
            group_list = obj.Attributes.GetGroupList()
            cluster = f"group:{group_list[0]}" if group_list and (PART_KEY in text) else f"object:{obj.Id}"
            clusters.setdefault(cluster, []).append((obj, text))
        for members in clusters.values():
            first = min(str(obj.Id) for obj, _ in members)
            result[self._provisional(first)] = members
        return result

    def _attributes(self, document, uuid, obj, user_text):
        """Every key-value of a linked object: object text, geometry text, enabled properties."""
        found = {}
        for key, value in user_text.items():
            if key.startswith("rq_"):
                continue
            if scopes.reserved(key):
                self._issues.append(Issue(Severity.WARNING, "W_KEY_NAME",
                                          f"The key '{key}' is reserved and is not synced.",
                                          "Rename it in Rhino.", uuid))
                continue
            found[key] = value
        found.update(scopes.geometry_text(obj.Geometry))
        schema = getattr(self._state(), "schema", None)
        wanted = schema.property_keys() if schema is not None else ()
        if wanted:
            metres = metres_per_unit(document)
            for key in wanted:
                value = scopes.property_value(document, obj, key[len(PROPERTY_PREFIX):], metres)
                if value is not None:
                    found[key] = value
        return found

    def _record(self, document, uuid, entries):
        first_object = entries[0][0]
        path = self._layer_path(document, first_object)
        attributes = self._attributes(document, uuid, first_object, entries[0][1])
        first_text = {k: v for k, v in entries[0][1].items() if not k.startswith("rq_")}
        if any({k: v for k, v in text.items() if not k.startswith("rq_")} != first_text
               for _, text in entries[1:]):
            self._issues.append(Issue(Severity.WARNING, "W_PART_ATTRIBUTES",
                                      "The pieces of one linked object have different attributes; the first "
                                      "piece's values are used.", "Make the pieces' user text equal.", uuid))
        ids = tuple(str(obj.Id) for obj, _ in entries)
        polygon_layer = self._closed_curves_are_polygons(path, any(RING_KEY in t for _, t in entries))
        try:
            slots = [(int(obj.RuntimeSerialNumber), _number(t.get(PART_KEY)), _number(t.get(RING_KEY)))
                     for obj, t in entries]
            key = (polygon_layer, *slots)
            found = self._shapes.get(key)
            if found is None:
                if len(entries) == 1:
                    serial = slots[0][0]
                    families = None if self.settings.all_layers else frozenset(self._families_of(path))
                    context = (polygon_layer, families)
                    cached = self._native.get(serial)
                    if (cached is not None and cached[5] == context) or not self._is_editable(
                            first_object.Geometry, polygon_layer, document.ModelAbsoluteTolerance):
                        return self._native_record(document, uuid, path, ids[0], attributes, first_object,
                                                   serial, context)
                shape = read_pieces([(obj.Geometry, part, ring) for (obj, _), (_, part, ring)
                                     in zip(entries, slots)], self.settings.frame,
                                    document.ModelAbsoluteTolerance, polygon_layer=polygon_layer,
                                    **self._arc_options(document))
                found = self._shapes[key] = (shape, geometry_hash(shape, self.settings.tolerance))
            shape, shape_hash = found
            self._check_distance(uuid, shape)
            return ObjectRecord(uuid, shape.family, path, ids[0], attributes=attributes,
                                geom_hash=shape_hash, geometry=shape)
        except (Unsupported, ProxyError, payload.PayloadError, ValueError) as error:
            self._issues.append(Issue(Severity.WARNING, "W_RHINO_GEOMETRY",
                                      f"A Rhino object cannot be linked: {error}.",
                                      "It is kept unchanged on the QGIS side.", uuid))
            serials = ",".join(str(obj.RuntimeSerialNumber) for obj, _ in entries)
            return ObjectRecord(uuid, UNSUPPORTED, path, ids[0], attributes=attributes,
                                geom_hash=f"{UNSUPPORTED}:{serials}")

    def _check_distance(self, uuid, shape):
        """Looks at one vertex: enough to catch an object placed in the wrong coordinates."""
        frame = self.settings.frame
        if frame.origin[0] == 0 and frame.origin[1] == 0:
            return  # Rhino coordinates are the map coordinates: distance from 0,0 means nothing
        point = shape.parts[0][0][0]
        model = frame.to_model(point)
        metres = math.hypot(model[0], model[1]) * self._model_metres()
        if metres > FAR_METRES:
            self._issues.append(Issue(Severity.WARNING, "W_FAR_FROM_ORIGIN",
                                      f"An object is {metres / 1000:.0f} km from the link origin.",
                                      "Check that it was not drawn using map coordinates: the link origin is "
                                      "Rhino's 0,0.", uuid))

    def _accuracy(self, document):
        """The curve display accuracy in model units; 0 when it is left to the quality."""
        return self.settings.curve_accuracy_mm / 1000 / metres_per_unit(document)

    def redraw_displays(self):
        """Forgets display copies, so that the next read draws them again."""
        self._native, self._shapes = {}, {}
        self._blocks.clear()
        self._cached_scan = None

    def _model_metres(self):
        """Metres per model unit. Asked once: a link refuses a document whose units
        change, and asking Rhino for every object was measurably slow."""
        if self._unit_metres is None:
            self._unit_metres = metres_per_unit(self._document)
        return self._unit_metres

    def _arc_options(self, document):
        """An arc must be level and circular to the precision edits are detected at."""
        return {"arcs": self.settings.curves, "exact": 10 * CHANGE_TOLERANCE_METRES / self._model_metres()}

    def _is_editable(self, geometry, polygon_layer, tolerance):
        """Class A: QGIS can edit it and Rhino can rebuild it as the same type."""
        kind = geometry.GetType().Name
        if kind in ("ArcCurve", "PolyCurve") and self.settings.curves:
            try:
                read_pieces([(geometry, 0, 0)], self.settings.frame, tolerance, polygon_layer,
                            **self._arc_options(self._document))
                return True
            except Unsupported:
                return False
        if kind in ("Point", "LineCurve"):
            return not (polygon_layer and kind == "LineCurve")
        if kind == "PolylineCurve":
            return True
        if kind != "Brep":
            return False
        try:
            read_pieces([(geometry, 0, 0)], self.settings.frame, tolerance, polygon_layer,
                        **self._arc_options(self._document))
            return True
        except Unsupported:
            return False

    def _block(self, document, geometry, path):
        """(change hash, payload, Proxy, type name, stamp) of one copy of a block."""
        families = None if self.settings.all_layers else (self._families_of(path) or None)
        return (native.HASH_PREFIX + self._blocks.hash(document, geometry, native.change_tolerance(document)),
                self._blocks.serialize(document, geometry),
                block_proxy(self._blocks, document, geometry, self.settings.frame, self.settings.proxy_mode,
                            self.settings.quality, families),
                geometry.GetType().Name, self._blocks.stamp(document, geometry.ParentIdefId))

    def _native_record(self, document, uuid, path, native_ref, attributes, obj, serial, context):
        cached = self._native.get(serial)
        if cached is not None and cached[5] != context:
            cached = None  # it moved to a layer that shows it differently
        if cached is not None and cached[4] is not None:
            # editing a block definition need not replace its copies: compare its stamp
            if self._blocks.stamp(document, obj.Geometry.ParentIdefId) != cached[4]:
                cached = None
        if cached is None:
            geometry = obj.Geometry
            reason = native.skip_reason(geometry)
            if reason:
                raise Unsupported(reason)
            if isinstance(geometry, rg.InstanceReferenceGeometry):
                cached = self._block(document, geometry, path) + (context,)
            else:
                cached = (native.change_hash(geometry, native.change_tolerance(document), document),
                          native.serialize(geometry, document),
                          make_proxy(geometry, self.settings.frame, document.ModelAbsoluteTolerance,
                                     self.settings.proxy_mode, self.settings.quality, self._accuracy(document)),
                          geometry.GetType().Name, None, context)
            self._native[serial] = cached
        change, blob, proxy, kind = cached[:4]
        self._check_distance(uuid, proxy.geometry)
        if proxy.note:
            self._issues.append(Issue(Severity.INFO, "I_PROXY_REDUCED", f"A QGIS display shape {proxy.note}.",
                                      "The Rhino geometry itself is stored in full.", uuid))
        return ObjectRecord(uuid, kind, path, native_ref, payload=blob, attributes=attributes,
                            geom_hash=change, geometry=proxy.geometry)

    def _pieces_for(self, document, record):
        """Rhino geometry for a record: rebuilt exactly from the payload, or from the editable shape."""
        if record.payload:
            return [Piece(native.deserialize(record.payload, document=document), 0, None)]
        if record.geometry is None:
            raise ApplyError("E_CONVERT", "This geometry cannot be created in Rhino. "
                                          "The Rhino object was left unchanged.")
        return build_pieces(record.geometry, self.settings.frame, document.ModelAbsoluteTolerance)

    def _text_targets(self):
        """uuid -> target of the layer and document text that is synced."""
        paths = {p for p in self.families if p != compact.ANY}
        if compact.ANY in self.families:
            paths |= set(self.settings.compact_paths)
        return {texts.text_uuid(self.settings.link_id, t): t for t in texts.targets(paths)}

    def snapshot(self, uuids=None):
        document, groups = self._scan()
        records, report = [], self.reporter if uuids is None else None
        # a copy: reporting runs the event loop, during which the index may be rebuilt
        chosen = (list(groups.items()) if uuids is None
                  else [(u, groups[u]) for u in uuids if u in groups])
        for number, (u, entries) in enumerate(chosen):
            if report is not None and number % 100 == 0:
                report("Reading the Rhino model", number, len(chosen))
            records.append(self._record(document, u, entries))
        for uuid, target in self._text_targets().items():
            if uuids is None or uuid in uuids:
                records.append(texts.record(self.settings.link_id, target, scopes.read_text(document, target)))
        return records

    def identity_of_new(self, ref):
        """The identity of an object no scan has met: "" when it is not linked, and
        None when only reading the model can tell (it carries another object's tag)."""
        document = self.document()
        obj = document.Objects.FindId(Guid(ref))
        if obj is None or obj.IsDeleted:
            return ""
        text = self._text_of(obj)
        if RASTER_KEY in text:
            return ""
        if LINK_KEY in text:
            return None
        if not self.linked(self._layer_path(document, obj)):
            return ""
        found = self._by_id[ref] = self._provisional(obj.Id)
        return found

    def geometry_from(self, blobs):
        """Rhino geometry from stored forms, as Grasshopper sends it."""
        document = self.document()
        return [native.deserialize(blob, document=document) for blob in blobs]

    def peek(self, uuid):
        """The record of one object as it was last found, without reading the model;
        None when it is not known."""
        document = self.document()
        entries = []
        for known in self._objects.get(uuid, ()):
            obj = document.Objects.FindId(known.Id)
            if obj is None:
                return None
            entries.append((obj, self._text_of(obj)))
        return self._record(document, uuid, entries) if entries else None

    # -- writing -------------------------------------------------------------
    def apply(self, operations, tick=None):
        document, _ = self._scan()
        results = []
        self._targets_now = None  # worked out once for all operations
        undo = document.BeginUndoRecord("QGIS sync")
        try:
            for index, operation in enumerate(operations):
                if tick is not None and not tick(index):
                    break
                try:
                    self._apply_one(document, operation)
                    results.append(OpResult(operation.uuid, True))
                except (ApplyError, Unsupported, payload.PayloadError) as error:
                    results.append(OpResult(operation.uuid, False, Issue(
                        Severity.ERROR, getattr(error, "code", "E_CONVERT"), str(error), uuid=operation.uuid)))
        finally:
            self._cached_scan = None
            document.EndUndoRecord(undo)
            document.Views.Redraw()
        return results

    def _ensure_layer(self, document, path):
        index = document.Layers.FindByFullPath(path, -1)
        if index >= 0:
            return index
        parent, current = Guid.Empty, ""
        for name in path.split("::"):
            current = f"{current}::{name}" if current else name
            index = document.Layers.FindByFullPath(current, -1)
            if index < 0:
                layer = Rhino.DocObjects.Layer()
                layer.Name = name
                layer.ParentLayerId = parent
                index = document.Layers.Add(layer)
                if index < 0:
                    raise ApplyError("E_LAYER", f"Could not create the Rhino layer '{current}'.")
            parent = document.Layers[index].Id
        return index

    def _tag(self, attributes, uuid, piece):
        attributes.SetUserString(UUID_KEY, uuid)
        attributes.SetUserString(LINK_KEY, self.settings.link_id)
        if piece.ring is not None:
            attributes.SetUserString(PART_KEY, str(piece.part))
            attributes.SetUserString(RING_KEY, str(piece.ring))

    def _add(self, document, uuid, pieces, template):
        """``template`` supplies layer, user text and other object properties."""
        added = List[Guid]()
        for piece in pieces:
            attributes = template.Duplicate()
            attributes.ObjectId = Guid.Empty
            attributes.RemoveFromAllGroups()
            for key in (PART_KEY, RING_KEY):
                attributes.DeleteUserString(key)
            self._tag(attributes, uuid, piece)
            if isinstance(piece.geometry, rg.InstanceReferenceGeometry):
                definition = document.InstanceDefinitions.FindId(piece.geometry.ParentIdefId)
                object_id = document.Objects.AddInstanceObject(definition.Index, piece.geometry.Xform, attributes)
            else:
                object_id = document.Objects.Add(piece.geometry, attributes)
            if object_id == Guid.Empty:
                raise ApplyError("E_ADD_OBJECT", "Rhino refused the new geometry.")
            added.Add(object_id)
        if added.Count > 1:
            document.Groups.Add(added)
        return [document.Objects.FindId(object_id) for object_id in added]

    def _refresh(self, document, uuid, ids):
        """Rhino replaces object instances on every edit: never reuse an old reference."""
        self._objects[uuid] = [document.Objects.FindId(object_id) for object_id in ids]

    def _delete(self, document, objects):
        for obj in objects:
            if obj.IsLocked or obj.IsHidden or document.Layers[obj.Attributes.LayerIndex].IsLocked:
                raise ApplyError("E_LOCKED", "The Rhino object is locked or hidden; it was not changed.")
        for obj in objects:
            if not document.Objects.Delete(obj, True):
                raise ApplyError("E_DELETE", "Rhino refused to delete the object.")

    def _apply_one(self, document, operation):
        kind, record, uuid = operation.kind, operation.record, operation.uuid
        if self._targets_now is None:
            self._targets_now = self._text_targets()
        target = self._targets_now.get(uuid)
        if target is not None:
            changes = (operation.attribute_changes if kind is OperationKind.UPDATE_ATTRIBUTES
                       else dict(record.attributes) if kind is OperationKind.CREATE else None)
            if changes is None or not scopes.write_text(document, target, changes, self._ensure_layer):
                raise ApplyError("E_TEXT", f"Rhino refused the change to the {texts.describe(target)}.")
            return
        if kind is OperationKind.CREATE:
            pieces = self._pieces_for(document, record)
            template = Rhino.DocObjects.ObjectAttributes()
            template.LayerIndex = self._ensure_layer(document, record.layer_path)
            for key, value in record.attributes.items():
                if key == PROPERTY_PREFIX + "name":
                    template.Name = value
                elif key.startswith(GEOMETRY_PREFIX):
                    for piece in pieces:
                        scopes.set_geometry_text(piece.geometry, {key: value})
                elif not key.startswith(PROPERTY_PREFIX):
                    template.SetUserString(key, value)
            self._add(document, uuid, pieces, template)
            return
        objects = self._objects.get(uuid)
        if not objects:
            raise ApplyError("E_MISSING", "The Rhino object no longer exists.")
        if kind is OperationKind.DELETE:
            self._delete(document, objects)
        elif kind is OperationKind.UPDATE_GEOMETRY:
            pieces = self._pieces_for(document, record)
            if len(objects) == 1 and isinstance(objects[0].Geometry, rg.Curve) and not record.payload:
                # the user drew a closed curve: a QGIS edit must not turn it into a surface
                outline = outline_curve(record.geometry, self.settings.frame, document.ModelAbsoluteTolerance)
                if outline is not None:
                    pieces = [Piece(outline, 0, None)]
            kept = scopes.geometry_text(objects[0].Geometry)  # a new shape keeps the old geometry's text
            for piece in pieces:
                scopes.set_geometry_text(piece.geometry, kept)
            same_type = len(objects) == 1 and (objects[0].Geometry.ObjectType == pieces[0].geometry.ObjectType)
            replaceable = not isinstance(pieces[0].geometry, rg.InstanceReferenceGeometry)
            if len(pieces) == 1 and same_type and replaceable and pieces[0].ring is None:
                # replace keeps the Rhino object id and its properties
                object_id = objects[0].Id
                if not document.Objects.Replace(object_id, pieces[0].geometry, False):
                    raise ApplyError("E_REPLACE", "Rhino refused the new geometry (is the object locked?).")
                self._refresh(document, uuid, [object_id])
            else:
                template = objects[0].Attributes.Duplicate()
                self._delete(document, objects)
                self._objects[uuid] = self._add(document, uuid, pieces, template)
        else:
            changes = dict(operation.attribute_changes)
            shape_text = {k: changes.pop(k) for k in list(changes) if k.startswith(GEOMETRY_PREFIX)}
            if shape_text:
                self._write_geometry_text(document, uuid, objects, shape_text)
                objects = self._objects[uuid]
            for obj in objects if changes else ():
                attributes = obj.Attributes.Duplicate()
                for key, value in changes.items():
                    if key.startswith("rq_"):
                        raise ApplyError("E_KEY_NAME", f"The key '{key}' is reserved.")
                    if key == PROPERTY_PREFIX + "name":
                        attributes.Name = value or ""
                    elif key.startswith(PROPERTY_PREFIX):
                        continue  # derived by Rhino: QGIS mirrors it
                    elif value is None:
                        attributes.DeleteUserString(key)
                    else:
                        attributes.SetUserString(key, value)
                if not document.Objects.ModifyAttributes(obj, attributes, True):
                    raise ApplyError("E_ATTRIBUTES", "Rhino refused the attribute change.")
            self._refresh(document, uuid, [obj.Id for obj in objects])

    def _write_geometry_text(self, document, uuid, objects, changes):
        ids = []
        for obj in objects:
            if isinstance(obj.Geometry, rg.InstanceReferenceGeometry):
                raise ApplyError("E_GEOMETRY_TEXT", "Rhino does not allow editing the geometry text of a "
                                                    "block instance.")
            changed = obj.Geometry.Duplicate()
            scopes.set_geometry_text(changed, changes)
            if not document.Objects.Replace(obj.Id, changed, False):
                raise ApplyError("E_GEOMETRY_TEXT", "Rhino refused the geometry text (is the object locked?).")
            ids.append(obj.Id)
        self._refresh(document, uuid, ids)

    # -- arcify ------------------------------------------------------------------
    def selected_polylines(self):
        """{object id: shape in model coordinates}; None for anything but a polyline."""
        found = {}
        for obj in self._selected():
            geometry, shape = obj.Geometry, None
            if isinstance(geometry, rg.PolylineCurve) or (isinstance(geometry, rg.PolyCurve)
                                                          and geometry.TryGetPolyline()[0]):
                ok, polyline = geometry.TryGetPolyline()[:2]
                points = tuple((p.X, p.Y, p.Z) for p in polyline)
                if ok and len(points) >= 2:
                    shape = SimpleGeometry("line", ((points,),))
            found[str(obj.Id)] = shape
        return found

    def metres_per_model_unit(self):
        return metres_per_unit(self.document())

    def replace_curves(self, shapes):
        """Replaces Rhino curves by the fitted arcs, keeping ids and properties."""
        document, problems = self.document(), []
        tolerance = native.change_tolerance(document) * 10
        undo = document.BeginUndoRecord("Arcify")
        try:
            for object_id, shape in shapes.items():
                obj = document.Objects.FindId(Guid(object_id))
                if obj is None or obj.IsLocked or obj.IsHidden:
                    problems.append("An object is gone, locked or hidden.")
                    continue
                try:
                    piece = build_pieces(shape, LinkFrame(), tolerance)[0].geometry
                except Unsupported as error:
                    problems.append(str(error))
                    continue
                if not document.Objects.Replace(obj.Id, piece, False):
                    problems.append("Rhino refused a new curve.")
        finally:
            self._cached_scan = None
            document.EndUndoRecord(undo)
            document.Views.Redraw()
        return problems

    # -- geometry for Grasshopper ------------------------------------------------
    def encode(self, geometry):
        """The stored form of any supported geometry."""
        reason = native.skip_reason(geometry)
        if reason:
            raise ValueError(reason)
        return native.serialize(geometry, self.document())

    def payloads_of(self, record):
        """The record's geometry in stored form, in link-local coordinates."""
        if record.payload:
            return [record.payload]
        if record.geometry is None:
            return []
        document = self.document()
        pieces = build_pieces(record.geometry, self.settings.frame, document.ModelAbsoluteTolerance)
        return [native.serialize(piece.geometry, document) for piece in pieces]

    def record_from_payloads(self, uuid, layer_path, blobs, family):
        """What a Rhino object made of this geometry would be as a record."""
        document = self.document()
        tolerance = document.ModelAbsoluteTolerance
        shapes = [native.deserialize(blob, document=document) for blob in blobs]
        polygon_layer = family == "polygon"
        try:
            if len(shapes) > 1 or self._is_editable(shapes[0], polygon_layer, tolerance):
                shape = read_pieces([(g, index, 0) for index, g in enumerate(shapes)], self.settings.frame,
                                    tolerance, polygon_layer, **self._arc_options(document))
                return ObjectRecord(uuid, shape.family, layer_path,
                                    geom_hash=geometry_hash(shape, self.settings.tolerance), geometry=shape)
            proxy = make_proxy(shapes[0], self.settings.frame, tolerance, self.settings.proxy_mode,
                               self.settings.quality, self._accuracy(document))
        except (Unsupported, ProxyError, ValueError) as error:
            raise payload.PayloadError(str(error))
        return ObjectRecord(uuid, shapes[0].GetType().Name, layer_path, payload=blobs[0],
                            geom_hash=native.change_hash(shapes[0], native.change_tolerance(document), document),
                            geometry=proxy.geometry)

    def transform(self, uuids, similarity):
        """Moves linked objects by a plan rotation, scale and shift (a coordinate change)."""
        document, _ = self._scan()
        xform = rg.Transform.Identity
        c = math.cos(similarity.angle) * similarity.scale
        s = math.sin(similarity.angle) * similarity.scale
        for name, value in (("M00", c), ("M01", -s), ("M10", s), ("M11", c), ("M22", similarity.z_scale),
                            ("M03", similarity.shift[0]), ("M13", similarity.shift[1]),
                            ("M23", similarity.shift[2])):
            setattr(xform, name, value)
        undo = document.BeginUndoRecord("Change coordinate system")
        try:
            for uuid in uuids:
                for obj in list(self._objects.get(uuid, ())):
                    if document.Objects.Transform(obj, xform, True) == Guid.Empty:
                        raise RuntimeError("Rhino refused to move an object.")
        finally:
            self._cached_scan = None
            document.EndUndoRecord(undo)
            document.Views.Redraw()

    def locked(self, uuids) -> int:
        """How many linked objects among ``uuids`` cannot be modified."""
        document, _ = self._scan()
        return sum(1 for uuid in uuids for obj in self._objects.get(uuid, ())
                   if obj.IsLocked or obj.IsHidden or document.Layers[obj.Attributes.LayerIndex].IsLocked)

    # -- key-value editing of the Rhino selection (used by the Rhino window) -----
    def _selected(self):
        return list(self.document().Objects.GetSelectedObjects(False, False))

    def selection_text(self):
        """(object count, {key: shared value, or None when the objects differ})."""
        selected = self._selected()
        values = [{k: v for k, v in _user_text(o).items() if not k.startswith("rq_")} for o in selected]
        keys = sorted(set().union(*values)) if values else []
        shared = {}
        for key in keys:
            found = {v.get(key) for v in values}
            shared[key] = found.pop() if len(found) == 1 else None
        return len(selected), shared

    def set_selection_text(self, key, value) -> int:
        """Sets (or with None removes) one key on the selected objects."""
        if not key or key.lower().startswith("rq_"):
            raise ValueError("The key is empty or reserved.")
        document, changed = self.document(), 0
        undo = document.BeginUndoRecord("Edit user text")
        try:
            for obj in self._selected():
                attributes = obj.Attributes.Duplicate()
                if value is None:
                    attributes.DeleteUserString(key)
                else:
                    attributes.SetUserString(key, value)
                changed += bool(document.Objects.ModifyAttributes(obj, attributes, True))
        finally:
            document.EndUndoRecord(undo)
        return changed

    def selected_layer_paths(self):
        document = self.document()
        return {self._layer_path(document, obj) for obj in self._selected()}

    def rename_selection_text(self, old, new) -> int:
        """Renames one key on the selected objects; each keeps its own value."""
        for key in (old, new):
            if not key or key.lower().startswith("rq_"):
                raise ValueError("The key is empty or reserved.")
        found = [(obj, _user_text(obj)) for obj in self._selected()]
        if any(old in text and new in text for _, text in found):
            raise ValueError(f"Some objects already have a key named '{new}'.")
        document, changed = self.document(), 0
        undo = document.BeginUndoRecord("Rename user text")
        try:
            for obj, text in found:
                if old not in text:
                    continue
                attributes = obj.Attributes.Duplicate()
                attributes.SetUserString(new, text[old])
                attributes.DeleteUserString(old)
                changed += bool(document.Objects.ModifyAttributes(obj, attributes, True))
        finally:
            document.EndUndoRecord(undo)
        return changed

    def adopt(self, uuids):
        """Writes identities onto new or copied objects that now exist in QGIS."""
        document = self.document()
        self._cached_scan = None
        for uuid in uuids:
            members = self._objects.get(uuid, ())  # text records have none
            for obj in members:
                attributes = obj.Attributes.Duplicate()
                # remember that a lone closed curve was linked as a polygon, whatever the layer holds later
                path = self._layer_path(document, obj)
                if len(members) == 1 and isinstance(obj.Geometry, rg.Curve) and obj.Geometry.IsClosed \
                        and self._closed_curves_are_polygons(path, False):
                    attributes.SetUserString(PART_KEY, "0")
                    attributes.SetUserString(RING_KEY, "0")
                attributes.SetUserString(UUID_KEY, uuid)
                attributes.SetUserString(LINK_KEY, self.settings.link_id)
                if not document.Objects.ModifyAttributes(obj, attributes, True):
                    self._issues.append(Issue(Severity.ERROR, "E_TAG", "Could not tag a Rhino object.",
                                              "Unlock it and sync again.", uuid))

    def detach(self, uuid):
        """Unlinks an object's Rhino pieces so that they count as a new object ("keep both")."""
        document, _ = self._scan()
        for obj in self._objects.get(uuid, ()):
            attributes = obj.Attributes.Duplicate()
            for key in (UUID_KEY, LINK_KEY, PART_KEY, RING_KEY):
                attributes.DeleteUserString(key)
            if not document.Objects.ModifyAttributes(obj, attributes, True):
                raise RuntimeError("The Rhino object is locked; it could not be separated.")
        self._by_id = {i: u for i, u in self._by_id.items() if u != uuid}
        self._cached_scan = None

    def move_to_layer(self, uuids, path) -> int:
        document, _ = self._scan()
        index = self._ensure_layer(document, path)
        moved = 0
        for uuid in uuids:
            for obj in self._objects.get(uuid, ()):
                attributes = obj.Attributes.Duplicate()
                attributes.LayerIndex = index
                if not document.Objects.ModifyAttributes(obj, attributes, True):
                    raise RuntimeError("Rhino refused to move an object to the new layer.")
                moved += 1
        self._cached_scan = None
        return moved

    def move_layer_text(self, old, new):
        document = self.document()
        found = scopes.read_text(document, LAYER_TARGET + old)
        if found:
            scopes.write_text(document, LAYER_TARGET + new, found, self._ensure_layer)
            scopes.write_text(document, LAYER_TARGET + old, {k: None for k in found}, self._ensure_layer)

    # -- selection -----------------------------------------------------------------
    def get_selection(self):
        """Asks Rhino only for the selected objects: a click must not read the model."""
        if not self._by_id:
            self._scan()
        found = set()
        for obj in self.document().Objects.GetSelectedObjects(False, False):
            uuid = self._by_id.get(str(obj.Id))
            if uuid:
                found.add(uuid)
        return found

    def set_selection(self, uuids):
        if any(u not in self._objects for u in uuids):
            self._scan()
        document = self.document()
        document.Objects.UnselectAll()
        for uuid in uuids:
            for known in self._objects.get(uuid, ()):
                obj = document.Objects.FindId(known.Id)
                if obj is not None:
                    obj.Select(True)
        document.Views.Redraw()

    def zoom_to(self, uuids):
        self.set_selection(uuids)
        Rhino.RhinoApp.RunScript("_Zoom _Selected", False)
