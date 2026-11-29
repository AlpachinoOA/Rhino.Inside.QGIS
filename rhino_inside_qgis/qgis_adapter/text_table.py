"""The Rhino layer and document text, as a table without geometry: one row per
target, key and value (docs/04-ATTRIBUTES.md, Layer and document text)."""
from qgis.core import (NULL, QgsFeature, QgsProject, QgsVectorFileWriter, QgsVectorLayer)

from ..core import texts
from ..core.model import Issue, OperationKind, Severity
from .values import is_null

TABLE = "rhino_texts"
UNLINKED = "unlinked:"  # rows of a layer that left the link: kept, not synced
TITLE = "Rhino layer and document text"


def create_table(path, first=False):
    memory = QgsVectorLayer("None?field=target:string&field=key:string&field=value:string", TABLE, "memory")
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName, options.layerName = "GPKG", TABLE
    options.actionOnExistingFile = (QgsVectorFileWriter.CreateOrOverwriteFile if first
                                    else QgsVectorFileWriter.CreateOrOverwriteLayer)
    result = QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, QgsProject.instance().transformContext(),
                                                       options)
    if result[0] != QgsVectorFileWriter.NoError:
        raise ValueError(f"Could not create the text table: {result[1]}")


def _text(value):
    return "" if is_null(value) else str(value)


class TextTable:
    def __init__(self, layer, link_id):
        self.layer = layer
        self.link_id = link_id
        self.issues = []

    def targets(self, rhino_paths):
        return {texts.text_uuid(self.link_id, t): t for t in texts.targets(rhino_paths)}

    def _rows(self):
        """target -> {key: [(feature id, value)]}"""
        found = {}
        for feature in self.layer.getFeatures():
            target, key = _text(feature["target"]), _text(feature["key"])
            if target and key:
                found.setdefault(target, {}).setdefault(key, []).append((feature.id(), _text(feature["value"])))
        return found

    def records(self, rhino_paths, uuids=None):
        rows = self._rows()
        targets = self.targets(rhino_paths)
        unknown = sorted(t for t in set(rows) - set(targets.values()) if not t.startswith(UNLINKED))
        if unknown:
            self.issues.append(Issue(Severity.WARNING, "W_TEXT_TARGET",
                                     f"{TITLE}: '{unknown[0]}' is not the document or a linked Rhino layer.",
                                     "Use 'document' or 'layer:' followed by the layer's full path."))
        result = []
        for uuid, target in targets.items():
            if uuids is not None and uuid not in uuids:
                continue
            keys = rows.get(target, {})
            lower = {}
            values = {}
            for key, entries in sorted(keys.items()):
                if len(entries) > 1 or key.lower() in lower or key.lower().startswith(("rq_", "@")):
                    self.issues.append(Issue(Severity.WARNING, "W_TEXT_KEY",
                                             f"{TITLE}: the key '{key}' of '{target}' is repeated or reserved; "
                                             "only the first is synced.", "Keep one row per key."))
                if key.lower() in lower or key.lower().startswith(("rq_", "@")):
                    continue
                lower[key.lower()] = key
                if entries[0][1] != "":  # Rhino keeps no empty text
                    values[key] = entries[0][1]
            result.append(texts.record(self.link_id, target, values))
        return result

    def apply(self, target, operation):
        """Into the edit buffer. The caller has started editing."""
        changes = (operation.attribute_changes if operation.kind is OperationKind.UPDATE_ATTRIBUTES
                   else dict(operation.record.attributes) if operation.kind is OperationKind.CREATE else None)
        if changes is None:
            return False
        rows = self._rows().get(target, {})
        for key, value in changes.items():
            entries = rows.get(key, [])
            if value is None:
                if not all([self.layer.deleteFeature(fid) for fid, _ in entries]):
                    return False
            elif entries:
                if not self.layer.changeAttributeValue(entries[0][0], self.layer.fields().indexOf("value"), value):
                    return False
            else:
                row = QgsFeature(self.layer.fields())
                for name in ("target", "key", "value"):
                    row[name] = {"target": target, "key": key, "value": value}[name]
                row["fid"] = NULL
                if not self.layer.addFeature(row):
                    return False
        return True
