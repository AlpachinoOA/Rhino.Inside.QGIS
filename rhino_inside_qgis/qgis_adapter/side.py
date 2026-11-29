"""The QGIS Side: linked GeoPackage layers. All writes go to the edit buffer."""
import logging
import hashlib
import json
import uuid as uuidlib

from qgis.core import (QgsWkbTypes, QgsUnitTypes, NULL, QgsCoordinateReferenceSystem, QgsEditorWidgetSetup, QgsExpression,
                       QgsExpressionContext, QgsExpressionContextUtils, QgsFeature, QgsFeatureRequest, QgsField,
                       QgsProject, QgsVectorLayer)
from qgis.PyQt.QtCore import QByteArray

from . import draw_order, file_styles, view3d
from .quiet import quiet_map
from . import compact as qcompact
from ..core import compact
from ..core import linkstore, payload
from ..core.hashing import geometry_hash
from ..core.model import Issue, ObjectRecord, OperationKind, OpResult, Severity
from ..core.schema import SchemaError, field_name_for
from . import geometry as qgeometry
from . import adopt as adoption, text_table
from .gh_extras import GhExtras
from .attributes import VARIANT, AttributeFields, meta_text, read_meta, read_raw, value_text
from .create import create_empty_layer, safe_table_name
from .events import LayerEvents
from .values import is_null

GROUP_NAME = "Rhino link"
UNSUPPORTED = "unsupported"


log = logging.getLogger(__name__)

def _problem(uuid, code, message, severity=Severity.ERROR, action=""):
    return Issue(severity, code, message, action, uuid)


def payload_format(blob) -> str:
    """Informational: the reader recognizes the form from the data itself."""
    try:
        block = payload.unpack(blob, payload.FORMAT)[:20].startswith('{"rq_block"')
    except payload.PayloadError:
        return payload.FORMAT
    return "rhino-block-zlib/1" if block else payload.FORMAT


def _native_info(feature):
    """(meta, payload bytes) of a class B feature, else None."""
    text, blob = feature["rq_meta"], feature["rq_payload"]
    if is_null(text) or is_null(blob):
        return None
    try:
        meta = json.loads(str(text))
        if meta.get("class") != "B" or not str(meta["hash"]).startswith("B:"):
            return None
        return meta, bytes(blob)
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return None


def _hide_system_fields(layer):
    config = layer.attributeTableConfig()
    config.update(layer.fields())
    columns = config.columns()
    for column in columns:
        if column.name.startswith("rq_") and column.name != compact.FIELD:
            column.hidden = True
    config.setColumns(columns)
    layer.setAttributeTableConfig(config)
    for index, field in enumerate(layer.fields()):
        if field.name().startswith("rq_") and field.name() != compact.FIELD:
            layer.setEditorWidgetSetup(index, QgsEditorWidgetSetup("Hidden", {}))
    qcompact.show_field(layer)


class ApplyError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class QgisSide(AttributeFields, LayerEvents, GhExtras):
    def __init__(self, path, settings, linked_layers, state_provider, report=None):
        """``state_provider()`` returns the LinkState holding last-sync identities."""
        self.path = path
        self.settings = settings
        self.info = {info.table: info for info in linked_layers}
        self._state = state_provider
        self._issues = []
        self._new_keys = set()  # (table, key) first seen in Rhino, waiting for approval
        self._new_fields = set()  # (table, field) first seen in QGIS, waiting for approval
        self._where = {}  # uuid -> (table, fid), refreshed by every snapshot
        self._connections = []
        self._removed_fields = set()  # (table, field) deleted and saved, not yet followed
        self._followed, self._deleted = {}, set()  # layers whose deletion is watched
        self._revisions = {}  # table -> count of changes seen
        self._trusting, self._identity_key, self._identity_epoch = False, None, 0
        self._table_epochs, self._rows = {}, {}  # table -> own writes; table -> (stamp, rows)
        self.edited_proxies = {}
        self._changed, self._structure = {}, {}  # table -> {fid: revision}, table -> revision
        self._event_connections, self._sink, self._sequence = [], None, 0
        self._by_ref = {}  # "table:fid" -> identity, as of the last scan
        self._shapes = {}  # digest of a display shape's WKB -> (shape, hash): hashing many faces is slow
        self.edited_proxies = {}  # uuid -> (table, fid): class B display shapes changed in QGIS
        self.layers = {}
        for number, table in enumerate(self.info):
            if report is not None and number % 5 == 0:
                report("Opening the QGIS layers", number, len(self.info))
            self.layers[table] = self._open(table)
        for layer in self.layers.values():
            view3d.enable(layer)
        self.on_layer_added = None  # callback(LinkedLayer)
        self._watchers = None
        for layer in self.layers.values():
            _hide_system_fields(layer)
        self.text_table = self._open_texts()
        for table in self.layers:
            self._order_features(table)
        self.store_styles(report)
        self.listen()

    # -- layers --------------------------------------------------------------
    def _open(self, table):
        uri = f"{self.path}|layername={table}"
        for layer in QgsProject.instance().mapLayers().values():
            if not isinstance(layer, QgsVectorLayer):
                continue
            file, name = adoption.source_of(layer)
            if layer.source() == uri or (name == table and file and adoption.same_file(file, self.path)):
                return layer
        options = QgsVectorLayer.LayerOptions()
        # looking for a stored style that is not there is slow in a file with many layers
        options.loadDefaultStyle = file_styles.has(self.path, table)
        layer = QgsVectorLayer(uri, table, "ogr", options)
        if not layer.isValid():
            raise ValueError(f"The linked layer '{table}' is missing from the GeoPackage.")
        QgsProject.instance().addMapLayer(layer, False)
        root = QgsProject.instance().layerTreeRoot()
        (root.findGroup(GROUP_NAME) or root.insertGroup(0, GROUP_NAME)).addLayer(layer)
        return layer

    # -- draw by height ----------------------------------------------------------
    def _order_features(self, table):
        """Only a link that asks for it is touched; switching off is apply_draw_order."""
        if getattr(self.settings, "draw_by_height", False):
            try:
                draw_order.order_features(self._layer(table))
            except Exception:  # a display nicety must never break the link
                log.warning("The drawing order of %s was not set", table, exc_info=True)

    def apply_draw_order(self, layers_too=True):
        """Brings features and, with ``layers_too``, the linked layers into the order
        the link asks for."""
        on = bool(getattr(self.settings, "draw_by_height", False))
        try:
            found = [self._layer(table) for table in self.layers]
            changed = [layer for layer in found if draw_order.order_features(layer, on)]
            if on and layers_too:
                draw_order.order_layers(found, GROUP_NAME)
            if changed:
                self.store_styles()
        except Exception:
            log.warning("The drawing order was not updated", exc_info=True)

    def store_styles(self, report=None):
        """Keeps the file's copy of every linked layer's look up to date."""
        inside = {}
        for table in list(self.layers):
            try:
                layer = self._layer(table)
                if layer.source().startswith(self.path):  # not an adopted layer living elsewhere
                    inside[table] = layer
            except (ApplyError, RuntimeError):
                continue  # removed from the project, as happens while QGIS closes
        file_styles.store_all(self.path, inside, report)

    def watch(self, committed, rolled_back):
        self._watchers = (committed, rolled_back)
        for layer in self.all_layers():
            self._watch_layer(layer)

    def _watch_layer(self, layer):
        committed, rolled_back = self._watchers
        owner = self._follow(layer)
        for signal, slot in ((layer.afterCommitChanges, committed), (layer.afterRollBack, rolled_back)):
            signal.connect(slot)
            self._connections.append((signal, slot, owner))

    def ensure_layer(self, rhino_path, family):
        """The linked layer for this Rhino layer and geometry family. A Rhino layer can
        hold anything, so missing QGIS layers are created when first needed. Returns
        None when the Rhino layer is not linked at all."""
        siblings = [i for i in self.info.values() if i.rhino_path == rhino_path]
        for info in siblings:
            if info.family == family:
                return info.table
        if not siblings:
            shared = compact.tables(self.info.values()).get(family)
            if shared and compact.takes(self.settings, rhino_path):
                return shared
        if not siblings and not (self.settings.all_layers and rhino_path):
            return None
        taken = {t.lower() for t in self.info} | adoption.existing_names(self.path)
        if siblings:
            base = f"{min((i.table for i in siblings), key=len)}_{family}s"
            model = siblings[0].table
        else:  # a Rhino layer seen for the first time: named after it
            base = rhino_path.split("::")[-1]
            model = next(iter(self.layers))
        table = safe_table_name(base, taken)
        crs = QgsCoordinateReferenceSystem(self.layers[model].crs())  # includes any vertical system
        create_empty_layer(self.path, table, family, crs, self.settings.curves)
        info = linkstore.LinkedLayer(table, family, rhino_path)
        linkstore.add_layer(self.path, info)
        self.attach_layer(info)
        return table

    def attach_layer(self, info):
        """Brings a layer that is now part of the link into this session."""
        self.info[info.table] = info
        layer = self.layers[info.table] = self._open(info.table)
        _hide_system_fields(layer)
        view3d.enable(layer)
        self._order_features(info.table)
        file_styles.store(self.path, info.table, layer)
        if self._watchers:
            self._watch_layer(layer)
        if self._sink is not None:
            self._listen_layer(info.table, layer)
        if self.on_layer_added:
            self.on_layer_added(info)

    def detach_layer(self, table):
        self.info.pop(table, None)
        self.layers.pop(table, None)  # its signals are ignored from now: _emit checks membership
        self._by_ref = {r: u for r, u in self._by_ref.items() if not r.startswith(table + ":")}

    def _shape_for(self, layer, shape):
        """The geometry in the layer's own type. Layers made by the plugin are multi (and
        curve) layers; adopted ones may be single or straight-segment layers."""
        try:
            made = qgeometry.to_qgis(shape, QgsWkbTypes.isCurvedType(layer.wkbType()))
        except qgeometry.Unsupported as error:
            raise ApplyError("E_GEOMETRY_KIND", f"'{layer.name()}': {error}.")
        if not QgsWkbTypes.isMultiType(layer.wkbType()):
            if len(shape.parts) > 1:
                raise ApplyError("E_GEOMETRY_KIND", f"'{layer.name()}' holds single shapes only; this object "
                                                    "has several parts and was not copied.")
            made.convertToSingleType()
        return made

    def retarget_text(self, old, new):
        table = self.text_table.layer
        rows = [f.id() for f in table.getFeatures() if str(f["target"]) == old]
        if not rows:
            return
        if not table.isEditable() and not table.startEditing():
            raise ValueError("The text table cannot be edited.")
        for fid in rows:
            table.changeAttributeValue(fid, table.fields().indexOf("target"), new)
        if not table.commitChanges():
            raise ValueError(f"QGIS could not save the text table: {table.commitErrors()}")

    def _target_table(self, record):
        if record.geometry is None:
            return None
        return self.ensure_layer(record.layer_path, record.geometry.family)

    def _move(self, operation, table, fid, used):
        """The Rhino shape now belongs to another family: same identity, other layer."""
        record = operation.record
        target = self._target_table(record)
        if target is None:
            raise ApplyError("E_GEOMETRY_KIND", "No linked layer can hold this Rhino shape. "
                                                "The QGIS feature was left unchanged.")
        source = self._layer(table)
        current = self._record(operation.uuid, table, source.getFeature(fid))
        layer = self._editable(target, used)
        schema = self._state().schema
        for key in current.attributes:  # keep each attribute's type and field
            old = schema.by_key(table, key)
            if old is None or schema.by_key(target, key) or not old.field:
                continue
            name = field_name_for(old.field, [f.name() for f in layer.fields()])
            if not layer.addAttribute(QgsField(name, VARIANT[old.type])):
                raise ApplyError("E_ADD_FIELD", f"Could not add the field '{name}' to '{target}'.")
            schema.add(target, key, name, old.type)
        self._create(operation.uuid, target, record, current.attributes, used)
        self._touch_identities(table)
        if not self._editable(table, used).deleteFeature(fid):
            raise ApplyError("E_EDIT", f"QGIS refused to remove the old feature from '{table}'.")

    def _create(self, uuid, table, record, attributes, used):
        layer = self._editable(table, used)
        entries = self._resolve(layer, table, attributes)  # may add fields
        values, raw = self._prepare(layer, entries, attributes, {}, uuid)
        feature = QgsFeature(layer.fields())
        feature.setGeometry(self._shape_for(layer, record.geometry))
        for index, value in values.items():
            feature.setAttribute(index, value)
        feature["rq_uuid"] = uuid
        feature["rq_origin"] = "rhino"
        if self.info[table].rhino_path == compact.ANY:
            feature[compact.FIELD] = record.layer_path
        fields = self._geometry_fields(record, raw)
        for name, value in fields.items():
            feature[name] = value
        if record.payload and record.geometry is not None:
            self._remember_shape(feature.geometry(), record.geometry, json.loads(fields["rq_meta"])["proxy"])
        if not layer.addFeature(feature):
            raise ApplyError("E_ADD_FEATURE", f"Could not add a feature to '{table}'.")
        self._where[uuid] = (table, feature.id())
        self._touch_identities(table)

    def close(self):
        self.store_styles()
        self.unsubscribe()
        self.stop_listening()
        for signal, slot, owner in self._connections:
            if owner in self._deleted:
                continue
            try:
                signal.disconnect(slot)
            except (TypeError, RuntimeError):
                pass
        self._connections = []

    def _layer(self, table):
        layer = self.layers[table]
        try:
            layer.id()
        except RuntimeError:
            raise ApplyError("E_LAYER_REMOVED", f"The linked layer '{table}' was removed from the project.")
        return layer

    def take_removed_fields(self):
        found, self._removed_fields = self._removed_fields, set()
        return found

    def table_of_identity(self, uuid):
        where = self._where.get(uuid)
        return where[0] if where else ""

    def has_uncommitted(self):
        return any(layer.isEditable() and layer.isModified() for layer in self.all_layers())

    def take_issues(self):
        issues, self._issues = self._issues, []
        return issues

    def feature_ids(self):
        return {uuid: where[1] for uuid, where in self._where.items()}

    # -- reading -------------------------------------------------------------
    def trust_events(self, on):
        """Live steps only: identities stay valid until features are added or removed."""
        self._trusting = bool(on) and bool(self._event_connections)

    def _touch_identities(self, table):
        self._table_epochs[table] = self._table_epochs.get(table, 0) + 1

    def _identity_rows(self, table):
        """[(stored identity or "", feature id)], read without geometry. While events are
        trusted, a table is read again only after features came or went."""
        stamp = (self._structure.get(table, 0), self._table_epochs.get(table, 0), self._identity_epoch)
        cached = self._rows.get(table)
        if self._trusting and cached is not None and cached[0] == stamp:
            return cached[1]
        layer = self._layer(table)
        request = QgsFeatureRequest().setFlags(QgsFeatureRequest.NoGeometry)
        request.setSubsetOfAttributes(["rq_uuid"], layer.fields())
        rows = []
        for feature in layer.getFeatures(request):
            value = feature["rq_uuid"]
            rows.append(("" if is_null(value) else str(value), feature.id()))
        self._rows[table] = (stamp, rows)
        return rows

    def _identities(self):
        """uuid -> (table, feature id). New and copied features get a stable provisional
        identity; it is written to the feature only once it has been mirrored."""
        key = (tuple(self.layers), tuple(sorted(self._structure.items())), self._identity_epoch,
               tuple(sorted(self._table_epochs.items())))
        if self._trusting and key == self._identity_key:
            return self._where
        self._identity_key = key
        found = {}
        for table in self.layers:
            for value, fid in self._identity_rows(table):
                found.setdefault(value, []).append((table, fid))
        known = self._state().feature_ids
        result = {}

        def provisional(table, fid):
            return str(uuidlib.uuid5(uuidlib.UUID(self.settings.link_id), f"qgis:{table}:{fid}"))

        for key, entries in found.items():
            if key:
                # a copy carries the same id: the feature known at the last sync keeps it
                entries.sort(key=lambda e: (e[1] != known.get(key), e[1] < 0, abs(e[1])))
                result[key] = entries.pop(0)
            for table, fid in entries:
                result[provisional(table, fid)] = (table, fid)
        self._where = result
        # kept across scans too: a deleted feature must still be nameable by its event
        self._by_ref.update({f"{table}:{fid}": u for u, (table, fid) in result.items()})
        return result

    def _path_of(self, table, feature) -> str:
        """The Rhino layer of a feature: the linked layer's, or in a compact one its own."""
        path = self.info[table].rhino_path
        if path != compact.ANY:
            return path
        value = feature[compact.FIELD]
        return compact.ADDED if is_null(value) or not str(value).strip() else str(value)

    def _record(self, uuid, table, feature, items=None):
        info = self.info[table]
        attributes = self._attributes_of(table, feature, items)
        stored = _native_info(feature)
        if stored:
            return self._native_record(uuid, table, feature, attributes, *stored)
        try:
            shape, shape_hash = self._display_shape(feature.geometry())
            return ObjectRecord(uuid, shape.family, self._path_of(table, feature), str(feature.id()),
                                attributes=attributes, geom_hash=shape_hash, geometry=shape)
        except qgeometry.Unsupported as error:
            self._issues.append(_problem(uuid, "W_QGIS_GEOMETRY", f"{table}, feature {feature.id()}: {error}.",
                                         Severity.WARNING))
            marker = f"{UNSUPPORTED}:{bytes(feature.geometry().asWkb()).hex()}"
            return ObjectRecord(uuid, UNSUPPORTED, self._path_of(table, feature), str(feature.id()),
                                attributes=attributes, geom_hash=marker)

    def _native_record(self, uuid, table, feature, attributes, meta, blob):
        """Rhino owns this geometry (docs/03, class B): a QGIS shape edit is never sent."""
        try:
            shape, shape_hash = self._display_shape(feature.geometry())
            intact = shape_hash == meta.get("proxy")
        except qgeometry.Unsupported:
            shape, intact = None, False
        if not intact:
            self.edited_proxies[uuid] = (table, feature.id())
            self._issues.append(_problem(
                uuid, "W_PROXY_EDITED", f"{table}, feature {feature.id()}: this shape is edited in Rhino. "
                "The QGIS shape change is not sent and will be restored by the next push or pull.",
                Severity.WARNING, "Edit the shape in Rhino."))
        family = shape.family if shape else self.info[table].family
        return ObjectRecord(uuid, family, self._path_of(table, feature), str(feature.id()), payload=blob,
                            attributes=attributes, geom_hash=meta["hash"], geometry=shape)

    def _remember_shape(self, geometry, shape, shape_hash) -> None:
        """What the display shape just written reads back as: reading it again, with its
        thousands of faces, was a large part of a first link."""
        key = (hashlib.sha256(bytes(geometry.asWkb())).digest(), self.settings.tolerance)
        self._shapes[key] = (shape, shape_hash)

    def _display_shape(self, geometry):
        key = (hashlib.sha256(bytes(geometry.asWkb())).digest(), self.settings.tolerance)
        found = self._shapes.get(key)
        if found is None:
            if len(self._shapes) > 200_000:  # long sessions must not keep every old shape
                self._shapes.clear()
            shape = qgeometry.from_qgis(geometry)
            found = self._shapes[key] = (shape, geometry_hash(shape, self.settings.tolerance))
        return found

    reporter = None  # callable(label, done, total) while someone is waiting

    def refresh_list(self):
        """Brings fields and identities up to date without reading shapes."""
        for table in self.layers:
            self.discover(table)
        self._identities()

    def snapshot(self, uuids=None):
        for table in self.layers:
            self.discover(table)
        identities = self._identities()
        # a partial read must not forget what an earlier read found about other features
        self.edited_proxies = ({} if uuids is None else
                               {u: v for u, v in self.edited_proxies.items() if u not in uuids})
        wanted = {}
        for uuid, (table, fid) in identities.items():
            if uuids is None or uuid in uuids:
                wanted.setdefault(table, {})[fid] = uuid
        records = []
        for table, by_id in wanted.items():
            request = QgsFeatureRequest()
            if uuids is not None:
                request.setFilterFids(list(by_id))
            items = self._state().schema.for_table(table)  # sorted once per table, not per feature
            for feature in self._layer(table).getFeatures(request):
                if self.reporter is not None and uuids is None and len(records) % 200 == 0:
                    self.reporter("Reading the QGIS layers", len(records), len(identities))
                if feature.id() in by_id:
                    records.append(self._record(by_id[feature.id()], table, feature, items))
        records.extend(self.text_table.records(self._rhino_paths(), uuids))
        self._issues.extend(self.text_table.issues)
        self.text_table.issues = []
        return records

    def _rhino_paths(self):
        return compact.real_paths(self.settings, self.info.values())

    # -- compact links -----------------------------------------------------------
    def follow_layer_names(self, paths) -> None:
        """``paths``: {identity: Rhino layer path}. Objects moved to another layer in
        Rhino get that name on their compact feature."""
        wanted = {}
        for uuid, path in paths.items():
            where = self._where.get(uuid)
            if where and self.info.get(where[0]) and self.info[where[0]].rhino_path == compact.ANY:
                wanted.setdefault(where[0], {})[where[1]] = path
        used = {}
        for table, by_id in wanted.items():
            layer = self._layer(table)
            index = layer.fields().indexOf(compact.FIELD)
            for fid, stored in qcompact.names_of(layer, by_id).items():
                if stored != by_id[fid]:
                    self._editable(table, used).changeAttributeValue(fid, index, by_id[fid])
        for layer in used.values():
            layer.endEditCommand()

    def colour_compact(self, colours) -> None:
        """``colours()`` gives {Rhino layer path: "r,g,b"}."""
        tables = compact.tables(self.info.values()).values()
        if not tables:
            return
        try:
            found = colours()
            changed = [t for t in tables if qcompact.colour(self._layer(t), found)]
            if changed:
                for table in changed:
                    self._order_features(table)
                self.store_styles()
        except Exception:  # a display matter must never break the link
            log.warning("The compact layers were not coloured", exc_info=True)

    def _open_texts(self):
        """Layer and document text. Links made before it existed get the table now."""
        uri = f"{self.path}|layername={text_table.TABLE}"
        for layer in QgsProject.instance().mapLayers().values():
            if isinstance(layer, QgsVectorLayer) and layer.source() == uri:
                return text_table.TextTable(layer, self.settings.link_id)
        layer = QgsVectorLayer(uri, text_table.TITLE, "ogr")
        if not layer.isValid():
            text_table.create_table(self.path)
            layer = QgsVectorLayer(uri, text_table.TITLE, "ogr")
            if not layer.isValid():
                raise ValueError("The text table cannot be opened.")
        QgsProject.instance().addMapLayer(layer, False)
        root = QgsProject.instance().layerTreeRoot()
        (root.findGroup(GROUP_NAME) or root.insertGroup(0, GROUP_NAME)).addLayer(layer)
        return text_table.TextTable(layer, self.settings.link_id)

    def all_layers(self):
        """Every QGIS layer the link writes to."""
        return [self._layer(t) for t in self.layers] + [self.text_table.layer]

    def _geometry_fields(self, record, raw):
        """The stored values that go with a geometry. ``raw`` is the attribute original-text map."""
        meta = {"raw": raw}
        if record.payload:
            meta.update({"class": "B", "hash": record.geom_hash,
                         "proxy": geometry_hash(record.geometry, self.settings.tolerance)})
        return {"rq_kind": record.geom_kind,
                "rq_payload": QByteArray(record.payload) if record.payload else NULL,
                "rq_payload_fmt": payload_format(record.payload) if record.payload else NULL,
                "rq_meta": meta_text(meta)}

    # -- for Grasshopper ---------------------------------------------------------
    def query(self, table, expression="", selected=False, limit=1000, known=None):
        """(identities in feature-id order, whether the limit cut the result)."""
        self.discover(table)
        by_fid = self.identities_in(table)
        layer = self._layer(table)
        request = QgsFeatureRequest().setFlags(QgsFeatureRequest.NoGeometry)
        request.setSubsetOfAttributes([])
        if expression.strip():
            parsed = QgsExpression(expression)
            if parsed.hasParserError():
                raise ValueError(f"Invalid filter expression: {parsed.parserErrorString()}")
            request = QgsFeatureRequest(parsed)
            if not parsed.needsGeometry():
                request.setFlags(QgsFeatureRequest.NoGeometry)
            request.setExpressionContext(
                QgsExpressionContext(QgsExpressionContextUtils.globalProjectLayerScopes(layer)))
        wanted = set(layer.selectedFeatureIds()) if selected else None
        found = sorted((f.id() for f in layer.getFeatures(request) if wanted is None or f.id() in wanted),
                       key=lambda fid: (fid < 0, abs(fid)))
        return [by_fid[fid] for fid in found[:limit] if fid in by_fid], len(found) > limit

    # -- columns of values (dense attribute lists) ---------------------------------
    def _value_features(self, table, attributes, fids=None):
        """Features with only the fields of ``attributes``, without geometry."""
        layer = self._layer(table)
        request = QgsFeatureRequest().setFlags(QgsFeatureRequest.NoGeometry)
        names = ["rq_uuid", "rq_meta"] + [a.field for a in attributes
                                          if a.field and layer.fields().indexOf(a.field) >= 0]
        request.setSubsetOfAttributes(names, layer.fields())
        if fids is not None:
            request.setFilterFids(list(fids))
        return layer.getFeatures(request)

    def identities_in(self, table):
        """{feature id: identity} of one table, in feature-id order."""
        by_fid = {fid: u for u, (t, fid) in self._identities().items() if t == table}
        return {fid: by_fid[fid] for fid in sorted(by_fid, key=lambda fid: (fid < 0, abs(fid)))}

    def known_identity(self, table, fid):
        return self._by_ref.get(f"{table}:{fid}")

    def values(self, table, attributes, fids=None):
        """{feature id: [text or None per attribute]}."""
        result = {}
        for feature in self._value_features(table, attributes, fids):
            raw = {} if is_null(feature["rq_meta"]) else read_raw(feature)
            result[feature.id()] = [value_text(feature, a, raw) for a in attributes]
        return result

    def write_values(self, table, changes):
        """``changes``: {feature id: {key: text or None}}. One undo step in the edit
        buffer. Returns readable problems."""
        if not changes:
            return []
        used, problems = {}, []
        try:
            layer = self._editable(table, used)
            keys = {}
            for wanted in changes.values():
                keys.update(wanted)
            entries = self._resolve(layer, table, {k: v if v is not None else "" for k, v in keys.items()})
            attributes = [a for a in entries.values()]
            current = {f.id(): f for f in self._value_features(table, attributes, changes)}
            meta_index = layer.fields().indexOf("rq_meta")
            for fid, wanted in changes.items():
                feature = current.get(fid)
                if feature is None:
                    problems.append(f"Feature {fid} no longer exists.")
                    continue
                before = {} if is_null(feature["rq_meta"]) else read_raw(feature)
                values, raw = self._prepare(layer, entries, wanted, before, self.known_identity(table, fid))
                for index, value in values.items():
                    if not layer.changeAttributeValue(fid, index, value):
                        problems.append(f"QGIS refused a value of feature {fid}.")
                if raw != before:
                    meta = read_meta(feature)
                    meta["raw"] = raw
                    layer.changeAttributeValue(fid, meta_index, meta_text(meta))
        except (ApplyError, SchemaError) as error:
            problems.append(str(error))
        finally:
            for item in used.values():
                item.endEditCommand()
                item.triggerRepaint()
        return problems

    def modified_layers(self):
        """Ids of linked layers that hold unsaved edits."""
        return {layer.id() for layer in self.all_layers() if layer.isEditable() and layer.isModified()}

    # -- arcify ------------------------------------------------------------------
    def selected_shapes(self):
        """{(table, feature id): shape} of the selected linked features. A display copy
        of a Rhino-owned shape, or a shape that cannot be read, gives None."""
        found = {}
        for table in self.layers:
            for feature in self._layer(table).getSelectedFeatures():
                shape = None
                if not _native_info(feature):
                    try:
                        shape = qgeometry.from_qgis(feature.geometry())
                    except qgeometry.Unsupported:
                        pass
                found[(table, feature.id())] = shape
        return found

    def metres_per_map_unit(self):
        crs = self._layer(next(iter(self.layers))).crs()
        return QgsUnitTypes.fromUnitToUnitFactor(crs.mapUnits(), QgsUnitTypes.DistanceMeters)

    def replace_shapes(self, shapes):
        """One undo step per layer, in the edit buffer."""
        used, problems = {}, []
        for (table, fid), shape in shapes.items():
            try:
                layer = self._editable(table, used)
                if not layer.changeGeometry(fid, qgeometry.to_qgis(shape, self.settings.curves)):
                    problems.append(f"{table}, feature {fid}: QGIS refused the new shape.")
            except (ApplyError, qgeometry.Unsupported) as error:
                problems.append(f"{table}, feature {fid}: {error}")
        for layer in used.values():
            layer.endEditCommand()
            layer.triggerRepaint()
        return problems

    def commit(self, except_layers=()):
        """Saves the linked layers' edits. Returns readable problems."""
        problems = []
        with quiet_map():
            return self._commit(except_layers, problems)

    def _commit(self, except_layers, problems):
        changed = [layer for layer in self.all_layers() if layer.id() not in except_layers
                   and layer.isEditable() and layer.isModified()]
        for number, layer in enumerate(changed):
            if self.reporter is not None and len(changed) > 5:
                self.reporter("Saving the QGIS layers", number, len(changed))
            if layer.isEditable() and layer.isModified() and not layer.commitChanges(False):
                problems.append(f"{layer.name()}: {'; '.join(layer.commitErrors())}")
        return problems

    def revision(self, table) -> int:
        return self._revisions.get(table, 0)

    def restore_proxies(self, records):
        """Puts back display shapes that were edited in QGIS. ``records`` come from Rhino;
        only an object Rhino has not changed is restored here."""
        self.snapshot()
        edited, used, restored = dict(self.edited_proxies), {}, []
        for uuid, (table, fid) in edited.items():
            record = records.get(uuid)
            stored = _native_info(self._layer(table).getFeature(fid))
            if record is None or record.geometry is None or not stored or record.geom_hash != stored[0]["hash"]:
                continue
            layer = self._editable(table, used)
            if layer.changeGeometry(fid, self._shape_for(layer, record.geometry)):
                for name, value in self._geometry_fields(record, read_raw(layer.getFeature(fid))).items():
                    layer.changeAttributeValue(fid, layer.fields().indexOf(name), value)
                restored.append(uuid)
        for layer in used.values():
            layer.endEditCommand()
            layer.triggerRepaint()
        return [_problem(u, "I_PROXY_RESTORED", "A shape edited in QGIS was restored from Rhino.",
                         Severity.INFO) for u in restored]

    # -- writing -------------------------------------------------------------
    def apply(self, operations, tick=None):
        if len(operations) > 200:  # a bulk write: the map is drawn once, at the end
            with quiet_map():
                return self._apply(operations, tick)
        return self._apply(operations, tick)

    def _apply(self, operations, tick=None):
        self._identities()
        self._text_targets_now = None  # worked out once for all operations
        results, used = [], {}
        for index, operation in enumerate(operations):
            if tick is not None and not tick(index):
                break
            try:
                self._apply_one(operation, used)
                results.append(OpResult(operation.uuid, True))
            except (ApplyError, SchemaError) as error:
                results.append(OpResult(operation.uuid, False, _problem(
                    operation.uuid, getattr(error, "code", "E_ATTRIBUTE"), str(error))))
        for layer in used.values():
            layer.endEditCommand()
            layer.triggerRepaint()
        return results

    def _editable(self, table, used):
        layer = self.text_table.layer if table == text_table.TABLE else self._layer(table)
        if table not in used:
            if not layer.isEditable() and not layer.startEditing():
                raise ApplyError("E_READ_ONLY", f"'{table}' cannot be edited.")
            layer.beginEditCommand("Rhino sync")
            used[table] = layer
        return layer

    def _apply_one(self, operation, used):
        kind, record = operation.kind, operation.record
        if self._text_targets_now is None:
            self._text_targets_now = self.text_table.targets(self._rhino_paths())
        target = self._text_targets_now.get(operation.uuid)
        if target is not None:
            self._editable(text_table.TABLE, used)
            if not self.text_table.apply(target, operation):
                raise ApplyError("E_EDIT", f"QGIS refused the change in '{text_table.TITLE}'.")
            return
        if kind is OperationKind.CREATE:
            table = self._target_table(record)
            if table is None:
                raise ApplyError("E_NO_TARGET", "There is no linked layer that can hold this Rhino object.")
            self._create(operation.uuid, table, record, record.attributes, used)
            return
        if operation.uuid not in self._where:
            raise ApplyError("E_MISSING", "The QGIS feature no longer exists.")
        table, fid = self._where[operation.uuid]
        layer = self._editable(table, used)
        if kind is OperationKind.DELETE:
            ok = layer.deleteFeature(fid)
            self._touch_identities(table)
        elif kind is OperationKind.UPDATE_GEOMETRY:
            if record.geometry is None:
                raise ApplyError("E_GEOMETRY_KIND", "This Rhino shape cannot be stored in QGIS. "
                                                    "The QGIS feature was left unchanged.")
            if record.geometry.family != self.info[table].family:
                self._move(operation, table, fid, used)
                return
            raw = read_raw(layer.getFeature(fid))
            ok = layer.changeGeometry(fid, self._shape_for(layer, record.geometry))
            for name, value in self._geometry_fields(record, raw).items():
                ok = layer.changeAttributeValue(fid, layer.fields().indexOf(name), value) and ok
        else:
            entries = self._resolve(layer, table, operation.attribute_changes)
            feature = layer.getFeature(fid)
            values, raw = self._prepare(layer, entries, operation.attribute_changes, read_raw(feature),
                                        operation.uuid)
            ok = all([layer.changeAttributeValue(fid, i, v) for i, v in values.items()])
            meta = read_meta(layer.getFeature(fid))
            meta["raw"] = raw
            ok = layer.changeAttributeValue(fid, layer.fields().indexOf("rq_meta"), meta_text(meta)) and ok
        if not ok:
            raise ApplyError("E_EDIT", f"QGIS refused the change in '{table}'.")

    def adopt(self, uuids):
        """Writes identities onto new or copied features that now exist in Rhino."""
        used = {}
        for uuid in uuids:
            if uuid not in self._where:
                continue
            table, fid = self._where[uuid]
            current = self._layer(table).getFeature(fid)["rq_uuid"]
            if not is_null(current) and str(current) == uuid:
                continue
            layer = self._editable(table, used)
            layer.changeAttributeValue(fid, layer.fields().indexOf("rq_uuid"), uuid)
            self._touch_identities(table)
        for layer in used.values():
            layer.endEditCommand()

    # -- selection -----------------------------------------------------------------
    def get_selection(self):
        selected = {t: set(self._layer(t).selectedFeatureIds()) for t in self.layers}
        self._identities()
        return {u for u, (table, fid) in self._where.items() if fid in selected[table]}

    def set_selection(self, uuids):
        self._identities()
        for table in self.layers:
            self._layer(table).selectByIds([f for u, (t, f) in self._where.items() if t == table and u in uuids])

    def zoom_to(self, uuids):
        self.set_selection(uuids)
        from qgis.utils import iface

        for table in self.layers:
            if self._layer(table).selectedFeatureCount():
                iface.mapCanvas().zoomToSelected(self._layer(table))
                return
