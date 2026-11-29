"""Attribute types (docs/04-ATTRIBUTES.md). Rhino user text is always a string;
the type belongs to the attribute list."""
import json
import math
import re
from datetime import date, datetime

TYPES = ("text", "integer", "int64", "real", "bool", "date", "datetime", "json")
_INTEGER = re.compile(r"[+-]?\d+\Z")
_REAL = re.compile(r"[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?\Z")
_TRUE, _FALSE = {"true", "1", "yes"}, {"false", "0", "no"}


def normalize(kind: str, text: str) -> str:
    """The canonical form of ``text``, or ValueError. Nothing is ever truncated."""
    if kind not in TYPES:
        raise ValueError(f"unknown type '{kind}'")
    if kind == "text":
        return text
    value = text.strip()
    if kind in ("integer", "int64"):
        if not _INTEGER.match(value):
            raise ValueError("not a whole number")
        number, limit = int(value), 2 ** (31 if kind == "integer" else 63)
        if not -limit <= number < limit:
            raise ValueError("number out of range")
        return str(number)
    if kind == "real":
        if not _REAL.match(value):
            raise ValueError("not a number")
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("not a finite number")
        return str(int(number)) if number.is_integer() and abs(number) < 1e15 else repr(number)
    if kind == "bool":
        lowered = value.lower()
        if lowered in _TRUE:
            return "true"
        if lowered in _FALSE:
            return "false"
        raise ValueError("not a yes/no value")
    if kind == "date":
        return date.fromisoformat(value).isoformat()
    if kind == "datetime":
        return datetime.fromisoformat(value.replace("Z", "+00:00")).isoformat()
    try:
        return json.dumps(json.loads(value), ensure_ascii=False, separators=(",", ":"))
    except ValueError:
        raise ValueError("not valid JSON")


def invalid(kind: str, values):
    """The values that do not fit ``kind``."""
    found = []
    for value in values:
        try:
            normalize(kind, value)
        except ValueError:
            found.append(value)
    return found


def suggest(samples) -> str:
    """A stronger type only when every sample fits without losing anything.
    Leading zeros and very long digit strings are identifiers, so they stay text."""
    values = [v for v in samples if v not in (None, "")]
    if not values:
        return "text"
    if all(v in ("true", "false") for v in values):
        return "bool"
    digits = [v.lstrip("+-") for v in values]
    if any(len(d) > 1 and d[0] == "0" and d[1] != "." for d in digits):
        return "text"
    if all(_INTEGER.match(v) for v in values):
        for kind in ("integer", "int64"):
            if not invalid(kind, values):
                return kind
        return "text"
    if all(_REAL.match(v) for v in values):
        precise = all(len(re.sub(r"\D", "", d.split("e")[0])) <= 15 for d in digits)
        return "real" if precise else "text"
    if all(len(v) == 10 for v in values) and not invalid("date", values):
        return "date"
    return "text"
