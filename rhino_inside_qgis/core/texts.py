"""Layer and document user text as records, so that they sync, conflict and persist
like object attributes (docs/04-ATTRIBUTES.md, Layer and document text)."""
import uuid
from functools import lru_cache

from .model import DOCUMENT_TARGET, LAYER_TARGET, TEXT_KIND, ObjectRecord


def targets(layer_paths):
    return [DOCUMENT_TARGET] + [LAYER_TARGET + path for path in sorted(set(layer_paths))]


@lru_cache(maxsize=65536)
def text_uuid(link_id: str, target: str) -> str:
    return str(uuid.uuid5(uuid.UUID(link_id), f"text:{target}"))


def record(link_id: str, target: str, attributes) -> ObjectRecord:
    return ObjectRecord(text_uuid(link_id, target), TEXT_KIND, target, target,
                        attributes=dict(attributes), geom_hash=TEXT_KIND)


def describe(target: str) -> str:
    if target == DOCUMENT_TARGET:
        return "Rhino document text"
    return f"text of Rhino layer {target[len(LAYER_TARGET):]}"
