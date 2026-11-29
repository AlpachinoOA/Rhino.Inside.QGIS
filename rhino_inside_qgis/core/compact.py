"""Compact links: one QGIS layer per kind of shape instead of one per Rhino layer
(docs/05-SYNC.md, Compact links). Host-free.

A compact linked layer has ANY as its Rhino path; each of its features names its own
Rhino layer in the FIELD column.
"""

ANY = "*"
FIELD = "rq_layer"
# what the interfaces show instead of ANY
LABEL = "(compact: each feature's Rhino layer)"
# where features made on the QGIS side, with no Rhino layer named, go
ADDED = "QGIS::added"


def tables(linked_layers) -> dict:
    """{family: table} of the compact layers among ``linked_layers``."""
    return {info.family: info.table for info in linked_layers if info.rhino_path == ANY}


def takes(settings, path: str) -> bool:
    """Whether a compact link covers this Rhino layer."""
    return bool(path) and (settings.all_layers or path == ADDED or path in settings.compact_paths)


def real_paths(settings, linked_layers) -> set:
    """The Rhino layers a link names: ordinary linked ones plus those a compact link lists."""
    found = {info.rhino_path for info in linked_layers if info.rhino_path != ANY}
    if any(info.rhino_path == ANY for info in linked_layers):
        found |= set(settings.compact_paths)
    return found
