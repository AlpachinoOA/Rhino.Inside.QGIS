"""Checks for everything read from a link file, which may come from someone else.

Each function returns its value unchanged or raises ValueError.
"""
import math
import uuid

from .geometry import FAMILIES

MAX_TEXT = 20_000
MAX_NAME = 500
MAX_LAYERS = 500
# characters that change the meaning of a QGIS data-source URI, or break a name
_URI_UNSAFE = set('|?\\/"\'<>')


def text(value, name, limit=MAX_TEXT, empty=False):
    if not isinstance(value, str) or len(value) > limit or (not value and not empty):
        raise ValueError(f"invalid {name}")
    return value


def number(value, name, low=None, high=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"invalid {name}")
    if (low is not None and not value > low) or (high is not None and value > high):
        raise ValueError(f"{name} is out of range")
    return value


def identifier(value, name="identity"):
    try:
        uuid.UUID(text(value, name, 64))
    except (ValueError, AttributeError):
        raise ValueError(f"invalid {name}")
    return value


def table_name(value):
    text(value, "layer name", MAX_NAME)
    if _URI_UNSAFE & set(value) or not value.isprintable() or value.lower().startswith(("rq_", "gpkg_", "sqlite_")):
        raise ValueError("invalid layer name")
    return value


def rhino_path(value):
    text(value, "Rhino layer path", MAX_NAME)
    if not value.isprintable() or any(not part.strip() for part in value.split("::")):
        raise ValueError("invalid Rhino layer path")
    return value


def family(value):
    if value not in FAMILIES:
        raise ValueError("invalid layer type")
    return value


def hashes(value, name="hashes"):
    if not isinstance(value, dict):
        raise ValueError(f"invalid {name}")
    for key, item in value.items():
        text(key, name)
        text(item, name, 200)
    return value
