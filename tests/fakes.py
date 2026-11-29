"""An in-memory Side, for testing the sync core without QGIS or Rhino."""
from dataclasses import replace

from rhino_inside_qgis.core.model import Issue, ObjectRecord, OperationKind, OpResult, Severity


class FakeSide:
    def __init__(self):
        self.objects = {}
        self.fail = set()  # uuids whose operations fail
        self.writes = 0

    def put(self, uuid, geom="g1", **attributes):
        self.objects[uuid] = ObjectRecord(uuid, "point", geom_hash=geom, attributes=dict(attributes))

    def contents(self):
        return {u: (o.geom_hash, dict(o.attributes)) for u, o in self.objects.items()}

    def snapshot(self, uuids=None):
        return [o for u, o in self.objects.items() if uuids is None or u in uuids]

    def apply(self, operations, tick=None):
        self.apply_calls = getattr(self, "apply_calls", 0) + 1
        results = []
        for index, operation in enumerate(operations):
            if tick is not None and not tick(index):
                break
            uuid = operation.uuid
            if uuid in self.fail:
                results.append(OpResult(uuid, False, Issue(Severity.ERROR, "E_FAKE", "refused", uuid=uuid)))
                continue
            self.writes += 1
            if operation.kind is OperationKind.CREATE:
                self.objects[uuid] = replace(operation.record, attributes=dict(operation.record.attributes))
            elif operation.kind is OperationKind.DELETE:
                del self.objects[uuid]
            elif operation.kind is OperationKind.UPDATE_GEOMETRY:
                self.objects[uuid] = replace(self.objects[uuid], geom_hash=operation.record.geom_hash)
            else:
                attributes = dict(self.objects[uuid].attributes)
                for key, value in operation.attribute_changes.items():
                    if value is None:
                        attributes.pop(key, None)
                    else:
                        attributes[key] = value
                self.objects[uuid] = replace(self.objects[uuid], attributes=attributes)
            results.append(OpResult(uuid, True))
        return results

    def subscribe(self, sink):
        pass

    def unsubscribe(self):
        pass

    def get_selection(self):
        return set()

    def set_selection(self, uuids):
        pass

    def zoom_to(self, uuids):
        pass
