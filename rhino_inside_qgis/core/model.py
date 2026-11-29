"""Plain data exchanged between the sync core and the two sides.

Nothing here may hold a QGIS, Qt or Rhino object (see docs/11-LICENSING.md,
sellability rules): every value must stay serializable.
"""
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping, Optional, Tuple

from .geometry import SimpleGeometry


# the user text of a Rhino layer or of the whole document: a "record" without geometry
TEXT_KIND = "text-scope"
DOCUMENT_TARGET = "document"
LAYER_TARGET = "layer:"


class SideName(str, Enum):
    QGIS = "qgis"
    RHINO = "rhino"


class ChangeKind(str, Enum):
    ADD = "add"
    MODIFY = "modify"
    DELETE = "delete"
    ATTRIBUTES = "attributes"
    SELECT = "select"
    ROLLBACK = "rollback"  # a side discarded uncommitted edits
    RESCAN = "rescan"  # something changed that cannot be named: compare everything


class OperationKind(str, Enum):
    CREATE = "create"
    UPDATE_GEOMETRY = "update_geometry"
    UPDATE_ATTRIBUTES = "update_attributes"
    DELETE = "delete"


class Severity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


@dataclass(frozen=True)
class Issue:
    severity: Severity
    code: str
    message: str
    suggested_action: str = ""
    uuid: Optional[str] = None


@dataclass(frozen=True)
class ObjectRecord:
    uuid: str
    geom_kind: str
    layer_path: str = ""
    native_ref: str = ""
    payload: bytes = b""
    proxy_wkb: bytes = b""
    attributes: Mapping[str, Any] = field(default_factory=dict)
    geom_hash: str = ""
    attr_hash: str = ""
    # class A geometry in map coordinates; None means this object cannot be converted
    geometry: Optional[SimpleGeometry] = None


@dataclass(frozen=True)
class ChangeEvent:
    side: SideName
    kind: ChangeKind
    native_ref: str
    sequence: int
    uuid: Optional[str] = None
    origin_tx: Optional[str] = None


@dataclass(frozen=True)
class Operation:
    kind: OperationKind
    uuid: str
    record: Optional[ObjectRecord] = None
    expected_baseline: Optional[Tuple[str, str]] = None
    # for UPDATE_ATTRIBUTES: only these keys change; None removes the key
    attribute_changes: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class OpResult:
    uuid: str
    ok: bool
    issue: Optional[Issue] = None
    native_ref: str = ""
    geom_hash: str = ""
    attr_hash: str = ""
