"""How the attribute list maps to fields, without losing any Rhino text.

When a field cannot show a value exactly (``007`` or ``1.50`` in a number field,
invalid text, an empty string, or a pending key without a field), the original is
kept in ``rq_meta["raw"][attr_id] = {"t": original, "v": what the field showed}``.
It stays authoritative until someone changes the field.
"""
import json

from qgis.core import QgsFeatureRequest, NULL, QgsDefaultValue, QgsEditorWidgetSetup, QgsExpression, QgsField, QgsFieldConstraints
from qgis.PyQt.QtCore import QDateTime, QMetaType, Qt, QVariant

from ..core.model import Issue, Severity
from ..core.schema import SchemaError, field_name_for, plain_key
from ..core.types import normalize
from .values import from_text, is_null, to_text

VARIANT = {"text": QVariant.String, "integer": QVariant.Int, "int64": QVariant.LongLong,
           "real": QVariant.Double, "bool": QVariant.Bool, "date": QVariant.Date,
           "datetime": QVariant.DateTime, "json": QVariant.String}
TYPE_OF_FIELD = {QMetaType.QString: "text", QMetaType.Int: "integer", QMetaType.UInt: "int64",
                 QMetaType.LongLong: "int64", QMetaType.ULongLong: "int64", QMetaType.Double: "real",
                 QMetaType.Bool: "bool", QMetaType.QDate: "date", QMetaType.QDateTime: "datetime"}
TEMPORARY_FIELD = "rq_retype"


def is_attribute_field(name: str) -> bool:
    return name.lower() != "fid" and not name.lower().startswith("rq_")


def read_meta(feature) -> dict:
    text = feature["rq_meta"]
    if is_null(text):
        return {}
    try:
        meta = json.loads(str(text))
        return meta if isinstance(meta, dict) else {}
    except (ValueError, RecursionError):
        return {}


def read_raw(feature) -> dict:
    raw = read_meta(feature).get("raw")
    return raw if isinstance(raw, dict) else {}


def meta_text(meta: dict):
    meta = {k: v for k, v in meta.items() if v not in ({}, None)}
    return json.dumps(meta, ensure_ascii=False) if meta else NULL


def value_text(feature, attribute, raw=None):
    """The text this feature holds for the attribute, or None when absent. ``raw`` is
    ``read_raw(feature)``: pass it when reading many attributes of one feature."""
    entry = (read_raw(feature) if raw is None else raw).get(attribute.attr_id)
    original = entry if isinstance(entry, dict) and isinstance(entry.get("t"), str) else None
    if not attribute.field:
        return original["t"] if original else None
    if feature.fields().indexOf(attribute.field) < 0:
        return None
    current = to_text(feature[attribute.field])
    if original and _unchanged(attribute.type, current, original.get("v")):
        return original["t"]
    return current


def _unchanged(kind, current, shown) -> bool:
    """Whether the field still shows what was written into it."""
    if current == shown:
        return True
    if kind != "datetime" or current is None or shown is None:
        return False
    # GeoPackage hands date-times back converted to UTC: compare the instant, not the text
    first, second = (QDateTime.fromString(v, Qt.ISODate) for v in (current, shown))
    return first.isValid() and second.isValid() and first.toMSecsSinceEpoch() == second.toMSecsSinceEpoch()


def convert(kind, field, text):
    """(field value, original-text entry or None, problem or None)."""
    try:
        value = from_text(normalize(kind, text), field)
    except ValueError as error:
        return NULL, {"t": text, "v": None}, str(error)
    shown = to_text(value)
    keep = shown != text or kind == "datetime"
    return value, ({"t": text, "v": shown} if keep else None), None


class AttributeFields:
    """Mixin for QgisSide; uses its ``_layer``, ``_state``, ``settings`` and ``_issues``."""

    def discover(self, table):
        """Brings the list up to date with the layer's fields (memory only until saved)."""
        schema = self._state().schema
        names = [f.name() for f in self._layer(table).fields() if is_attribute_field(f.name())]
        for attribute in schema.for_table(table):
            if not attribute.field:
                continue
            if attribute.field not in names and attribute.status != "orphaned":
                schema.update(attribute.attr_id, status="orphaned")
            elif attribute.field in names and attribute.status == "orphaned":
                schema.update(attribute.attr_id, status="active")
        automatic = self.settings.adopt_fields or self.settings.new_keys == "add"
        for name in names:
            if schema.by_field(table, name) or schema.by_key(table, name):
                continue
            field = self._layer(table).fields().field(name)
            schema.add(table, name, name, TYPE_OF_FIELD.get(field.type(), "text"),
                       "active" if automatic else "pending")
            if not automatic:
                self._new_fields.add((table, name))
        for attribute in schema.for_table(table):
            if attribute.status == "orphaned":
                self._issues.append(Issue(
                    Severity.WARNING, "W_ORPHANED_ATTRIBUTE",
                    f"The field for '{attribute.key}' in '{table}' is missing; the key is not synced.",
                    "Save the layer to remove the key from Rhino too, or undo the deletion."))

    def _attributes_of(self, table, feature, items=None):
        result = {}
        raw = read_raw(feature)  # parsing it once per attribute made dense lists slow
        items = self._state().schema.for_table(table) if items is None else items
        fields = feature.fields()
        positions = {name: index for index, name in enumerate(fields.names())}
        values = feature.attributes()  # one call for the whole row
        for attribute in items:
            if attribute.status == "orphaned":
                continue
            if raw and attribute.attr_id in raw or not attribute.field:
                text = value_text(feature, attribute, raw)
            else:
                index = positions.get(attribute.field)
                text = None if index is None else to_text(values[index])
            if text is not None:
                result[attribute.key] = text
            if attribute.required or attribute.allowed:
                problem = attribute.problem_with(text)
                if problem:
                    self._issues.append(Issue(Severity.WARNING, "W_VALUE_RULE",
                                              f"{table}, feature {feature.id()}: {problem}.",
                                              "Correct the value, or change the attribute's settings."))
        return result

    def apply_list_settings(self, table):
        """Shows aliases, defaults and permitted values in QGIS forms and tables."""
        layer = self._layer(table)
        for attribute in self._state().schema.for_table(table):
            index = layer.fields().indexOf(attribute.field) if attribute.field else -1
            if index < 0:
                continue
            label = attribute.alias or ""
            if attribute.unit:
                label = f"{label or attribute.field} [{attribute.unit}]"
            if label:
                layer.setFieldAlias(index, label)
            else:
                layer.removeFieldAlias(index)
            default = QgsExpression.quotedValue(attribute.default) if attribute.default else ""
            layer.setDefaultValueDefinition(index, QgsDefaultValue(default))
            if attribute.required:
                layer.setFieldConstraint(index, QgsFieldConstraints.ConstraintNotNull,
                                         QgsFieldConstraints.ConstraintStrengthSoft)
            else:
                layer.removeFieldConstraint(index, QgsFieldConstraints.ConstraintNotNull)
            if attribute.choices:
                layer.setEditorWidgetSetup(index, QgsEditorWidgetSetup(
                    "ValueMap", {"map": [{choice: choice} for choice in attribute.choices]}))
            elif layer.editorWidgetSetup(index).type() == "ValueMap":
                layer.setEditorWidgetSetup(index, QgsEditorWidgetSetup("", {}))

    def _resolve(self, layer, table, changes):
        """The list entry for each key, registering new Rhino keys by the link's policy."""
        schema, found = self._state().schema, {}
        for key, text in changes.items():
            attribute = schema.by_key(table, key)
            if attribute is None:
                if text is None:
                    continue
                if self.settings.new_keys == "add":
                    name = field_name_for(plain_key(key), [f.name() for f in layer.fields()])
                    if not layer.addAttribute(QgsField(name, QVariant.String)) \
                            or layer.fields().indexOf(name) < 0:
                        raise SchemaError(f"Could not add a field for '{key}'.")
                    attribute = schema.add(table, key, name)
                else:
                    attribute = schema.add(table, key, "", status="pending")
                    self._new_keys.add((table, key))
            found[key] = attribute
        return found

    def _prepare(self, layer, entries, changes, raw, uuid):
        """Returns ({field index: value}, updated original-text map)."""
        values, raw = {}, dict(raw)
        for key, text in changes.items():
            attribute = entries.get(key)
            if attribute is None:
                continue
            index = layer.fields().indexOf(attribute.field) if attribute.field else -1
            if attribute.field and index < 0:
                raise SchemaError(f"The field '{attribute.field}' is missing from '{layer.name()}'.")
            if text is None:
                raw.pop(attribute.attr_id, None)
                if index >= 0:
                    values[index] = NULL
            elif index < 0:
                raw[attribute.attr_id] = {"t": text, "v": None}
            else:
                value, original, problem = convert(attribute.type, layer.fields()[index], text)
                values[index] = value
                if original:
                    raw[attribute.attr_id] = original
                else:
                    raw.pop(attribute.attr_id, None)
                if problem:
                    self._issues.append(Issue(
                        Severity.WARNING, "W_INVALID_VALUE",
                        f"'{text}' is not a valid {attribute.type} for '{key}' ({problem}). "
                        "The field is empty; the original text is kept.",
                        "Fix the value, or change the attribute to text.", uuid))
        return values, raw

    def take_new_fields(self):
        found, self._new_fields = self._new_fields, set()
        return found

    def take_new_keys(self):
        found, self._new_keys = self._new_keys, set()
        return found

    # -- attribute list operations (committed immediately, on clean layers) -----
    def require_clean(self, table):
        layer = self._layer(table)
        if layer.isEditable() and layer.isModified():
            raise SchemaError(f"Save or discard the edits in '{table}' first.")

    def texts(self, table, attribute):
        """feature id -> stored text, for features that have a value."""
        result = {}
        request = QgsFeatureRequest().setFlags(QgsFeatureRequest.NoGeometry)
        for feature in self._layer(table).getFeatures(request):
            text = value_text(feature, attribute)
            if text is not None:
                result[feature.id()] = text
        return result

    def feature_ids_in(self, table):
        """Identities of the features in a table, as of the last snapshot."""
        return [u for u, (t, _) in self._where.items() if t == table]

    def field_names(self, table):
        return [f.name() for f in self._layer(table).fields()]

    def _commit_edit(self, table, change):
        self.require_clean(table)
        layer = self._layer(table)
        was_editable = layer.isEditable()
        if not was_editable and not layer.startEditing():
            raise SchemaError(f"'{table}' cannot be edited.")
        try:
            change(layer)
            if not layer.commitChanges(False):
                raise SchemaError(f"QGIS could not save '{table}': {'; '.join(layer.commitErrors())}")
        except Exception:
            layer.rollBack()
            raise
        if not was_editable:
            layer.commitChanges()
        layer.updateFields()

    def add_field(self, table, name, kind):
        def change(layer):
            if not layer.addAttribute(QgsField(name, VARIANT[kind])):
                raise SchemaError(f"Could not add the field '{name}'.")

        self._commit_edit(table, change)

    def rename_field(self, table, old, new):
        def change(layer):
            if not layer.renameAttribute(layer.fields().indexOf(old), new):
                raise SchemaError(f"Could not rename the field '{old}'.")

        self._commit_edit(table, change)

    def delete_field(self, table, name):
        def change(layer):
            if not layer.deleteAttribute(layer.fields().indexOf(name)):
                raise SchemaError(f"Could not delete the field '{name}'.")

        self._commit_edit(table, change)

    def store_texts(self, table, attribute, texts):
        """Writes ``{feature id: text or None}`` into the attribute's field and original-text map."""

        def change(layer):
            index = layer.fields().indexOf(attribute.field) if attribute.field else -1
            for feature_id, text in texts.items():
                feature = layer.getFeature(feature_id)
                meta, raw = read_meta(feature), dict(read_raw(feature))
                raw.pop(attribute.attr_id, None)
                if index >= 0:
                    if text is None:
                        value, original = NULL, None
                    else:
                        value, original, _ = convert(attribute.type, layer.fields()[index], text)
                    layer.changeAttributeValue(feature_id, index, value)
                else:
                    original = None if text is None else {"t": text, "v": None}
                if original:
                    raw[attribute.attr_id] = original
                meta["raw"] = raw
                layer.changeAttributeValue(feature_id, layer.fields().indexOf("rq_meta"), meta_text(meta))

        self._commit_edit(table, change)

    def retype_field(self, table, attribute, kind):
        """A GeoPackage column cannot change type: copy into a new one, then swap."""
        texts = self.texts(table, attribute)
        if self._layer(table).fields().indexOf(TEMPORARY_FIELD) >= 0:
            self.delete_field(table, TEMPORARY_FIELD)
        self.add_field(table, TEMPORARY_FIELD, kind)
        temporary = type(attribute)(attribute.attr_id, attribute.table, attribute.key, TEMPORARY_FIELD, kind)
        self.store_texts(table, temporary, texts)
        self.delete_field(table, attribute.field)
        self.rename_field(table, TEMPORARY_FIELD, attribute.field)
        # "v" refers to what the final field shows
        retyped = type(attribute)(attribute.attr_id, attribute.table, attribute.key, attribute.field, kind)
        self.store_texts(table, retyped, texts)
