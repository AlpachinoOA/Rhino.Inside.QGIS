"""QGIS field values <-> canonical text (docs/04-ATTRIBUTES.md, Types).

Text is the M4 interchange form; the typed registry arrives in M6.
"""
import json
import math

from qgis.core import NULL
from qgis.PyQt.QtCore import QDate, QDateTime, QMetaType, Qt, QTime, QVariant


def is_null(value) -> bool:
    return value is None or (isinstance(value, QVariant) and value.isNull()) or value == NULL


def to_text(value):
    """None means the key is absent."""
    if is_null(value):
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        if value.is_integer() and abs(value) < 1e15:
            return str(int(value))
        return repr(value)
    if isinstance(value, (QDate, QDateTime, QTime)):
        return value.toString(Qt.ISODate)
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return str(value)


def from_text(text, field):
    """Converts Rhino text to the field's type, or raises ValueError. Never truncates."""
    if text is None:
        return NULL
    kind = field.type()
    if kind == QMetaType.QString:
        if field.length() > 0 and len(text) > field.length():
            raise ValueError(f"longer than {field.length()} characters")
        return text
    if kind == QMetaType.Bool:
        lowered = text.strip().lower()
        if lowered in ("true", "1", "yes"):
            return True
        if lowered in ("false", "0", "no"):
            return False
        raise ValueError("not a yes/no value")
    if kind in (QMetaType.Int, QMetaType.UInt, QMetaType.LongLong, QMetaType.ULongLong):
        number = int(text.strip())
        limit = 2 ** 31 if kind in (QMetaType.Int, QMetaType.UInt) else 2 ** 63
        if not -limit <= number < limit:
            raise ValueError("number out of range")
        return number
    if kind == QMetaType.Double:
        number = float(text.strip())
        if not math.isfinite(number):
            raise ValueError("not a finite number")
        return number
    if kind in (QMetaType.QDate, QMetaType.QDateTime, QMetaType.QTime):
        parser = {QMetaType.QDate: QDate, QMetaType.QDateTime: QDateTime, QMetaType.QTime: QTime}[kind]
        parsed = parser.fromString(text.strip(), Qt.ISODate)
        if not parsed.isValid():
            raise ValueError("not an ISO 8601 value")
        return parsed
    raise ValueError("this field type cannot be written")
