"""The attribute list: one entry per linked layer and Rhino key (docs/04-ATTRIBUTES.md).

* active: has a field and syncs.
* pending without a field: a new Rhino key. Its values travel in the stored original
  text, so nothing is lost while the user decides.
* pending with a field: a new QGIS field. Not synced until approved.
* orphaned: its field vanished outside the plugin. Not synced.

A key is usually Rhino object user text. Two prefixes give other scopes: geometry
user text, and Rhino object properties (docs/04-ATTRIBUTES.md, Sources).
"""
import uuid
from dataclasses import asdict, dataclass, replace
from typing import Iterable, List, Optional, Set

from .types import TYPES

STATUSES = ("active", "pending", "orphaned")
DIRECTIONS = ("both", "to_qgis", "to_rhino", "ignore")
GEOMETRY_PREFIX, PROPERTY_PREFIX = "@geometry:", "@property:"
SCOPE_PREFIXES = (GEOMETRY_PREFIX, PROPERTY_PREFIX)
# Rhino object properties: name -> (type, whether QGIS may change it)
PROPERTIES = {"name": ("text", True), "layer": ("text", False), "color": ("text", False),
              "material": ("text", False), "linetype": ("text", False), "visible": ("bool", False),
              "locked": ("bool", False), "length": ("real", False), "area": ("real", False),
              "volume": ("real", False)}
RESERVED_FIELDS = {"fid", "geom"}


class SchemaError(ValueError):
    pass


@dataclass(frozen=True)
class Attribute:
    attr_id: str
    table: str
    key: str  # exact Rhino key
    field: str = ""  # QGIS field name; empty while a new Rhino key is pending
    type: str = "text"
    status: str = "active"
    direction: str = "both"
    # list settings (R-21)
    alias: str = ""
    description: str = ""
    required: bool = False
    default: str = ""
    allowed: str = ""  # one permitted value per line; empty allows anything
    unit: str = ""
    order: int = 0

    def __post_init__(self):
        if not isinstance(self.required, bool) or not isinstance(self.order, int) or abs(self.order) > 10**6:
            raise SchemaError("invalid attribute entry")
        for value in (self.attr_id, self.table, self.key, self.field, self.alias, self.description,
                      self.default, self.allowed, self.unit):
            if not isinstance(value, str) or len(value) > 20_000:
                raise SchemaError("invalid attribute entry")
        if self.type not in TYPES or self.status not in STATUSES or self.direction not in DIRECTIONS:
            raise SchemaError(f"invalid attribute entry for '{self.key}'")

    @property
    def choices(self) -> List[str]:
        return [line for line in self.allowed.split("\n") if line]

    @property
    def property_name(self) -> str:
        return self.key[len(PROPERTY_PREFIX):] if self.key.startswith(PROPERTY_PREFIX) else ""

    @property
    def read_only(self) -> bool:
        """A property QGIS only displays."""
        name = self.property_name
        return bool(name) and not PROPERTIES.get(name, ("text", False))[1]

    def problem_with(self, text: Optional[str]) -> str:
        """Why a value breaks the list settings, or empty."""
        if text is None or text == "":
            return f"'{display_key(self.key)}' is required" if self.required else ""
        if self.choices and text not in self.choices:
            return f"'{text}' is not an allowed value of '{display_key(self.key)}'"
        return ""

    @property
    def synced(self) -> bool:
        if self.direction == "ignore" or self.status == "orphaned":
            return False
        return not (self.status == "pending" and self.field)


def plain_key(key: str) -> str:
    """The name without its scope."""
    for prefix in SCOPE_PREFIXES:
        if key.startswith(prefix):
            return key[len(prefix):]
    return key


def display_key(key: str) -> str:
    if key.startswith(GEOMETRY_PREFIX):
        return f"{plain_key(key)} (geometry)"
    if key.startswith(PROPERTY_PREFIX):
        return f"{plain_key(key)} (property)"
    return key


def check_user_key(key: str) -> None:
    """A name typed by a user, or found in Rhino user text."""
    check_key(key)
    if key.lower().startswith(SCOPE_PREFIXES):
        raise SchemaError(f"Keys starting with {' or '.join(SCOPE_PREFIXES)} are reserved.")


def check_key(key: str) -> None:
    if not key or not key.strip():
        raise SchemaError("A key cannot be empty.")
    if key.lower().startswith("rq_"):
        raise SchemaError("Keys starting with rq_ are reserved.")


def field_name_for(key: str, taken: Iterable[str]) -> str:
    """The key itself when possible. GeoPackage field names ignore case."""
    used = {name.lower() for name in taken} | RESERVED_FIELDS
    base = "".join(c for c in key if c.isprintable() and c != '"').strip() or "key"
    if base.lower().startswith("rq_"):
        base = "key_" + base
    candidate, number = base, 2
    while candidate.lower() in used:
        candidate, number = f"{base}_{number}", number + 1
    return candidate


class Registry:
    def __init__(self, items: Iterable[Attribute] = ()):
        self._items = {item.attr_id: item for item in items}
        self._cache = {}  # answers that hold until the list changes

    def _cached(self, name, make):
        found = self._cache.get(name)
        if found is None:
            found = self._cache[name] = make()
        return found

    def __len__(self):
        return len(self._items)

    def all(self) -> List[Attribute]:
        return list(self._cached("all", lambda: sorted(
            self._items.values(), key=lambda a: (a.table, a.order, a.key.lower(), a.key))))

    def get(self, attr_id: str) -> Attribute:
        if attr_id not in self._items:
            raise SchemaError("That attribute no longer exists.")
        return self._items[attr_id]

    def for_table(self, table: str) -> List[Attribute]:
        return list(self._cached(("table", table), lambda: [a for a in self.all() if a.table == table]))

    def by_key(self, table: str, key: str) -> Optional[Attribute]:
        return self._cached("keys", lambda: {(a.table, a.key): a for a in self._items.values()}).get((table, key))

    def case_twin(self, table: str, key: str, ignore: str = "") -> Optional[Attribute]:
        """An entry Rhino would treat as the same key: Rhino user text ignores case."""
        return next((a for a in self._items.values() if a.table == table and a.attr_id != ignore
                     and a.key.lower() == key.lower()), None)

    def by_field(self, table: str, field: str) -> Optional[Attribute]:
        return next((a for a in self._items.values() if a.table == table and a.field == field), None)

    def add(self, table: str, key: str, field: str = "", type: str = "text",
            status: str = "active") -> Attribute:
        check_key(key)
        if self.by_key(table, key):
            raise SchemaError(f"The key '{key}' already exists in '{table}'.")
        item = Attribute(str(uuid.uuid4()), table, key, field, type, status)
        self._items[item.attr_id] = item
        self._cache.clear()
        return item

    def update(self, attr_id: str, **changes) -> Attribute:
        item = replace(self.get(attr_id), **changes)
        self._items[attr_id] = item
        self._cache.clear()
        return item

    def remove(self, attr_id: str) -> None:
        self._items.pop(attr_id, None)
        self._cache.clear()

    def excluded_keys(self, table: str) -> Set[str]:
        return self._cached(("excluded", table), lambda: frozenset(
            a.key for a in self._items.values() if a.table == table and not a.synced))

    def one_way(self, table: str):
        """key -> (side that receives, whether that side must always mirror the other)."""
        result = {}
        for item in self.for_table(table):
            if item.read_only:
                result[item.key] = ("qgis", True)
            elif item.direction in ("to_qgis", "to_rhino"):
                result[item.key] = (item.direction[3:], False)
        return result

    def property_keys(self, table: str = "") -> Set[str]:
        return self._cached(("properties", table), lambda: frozenset(
            a.key for a in self._items.values() if a.property_name and (not table or a.table == table)))

    def replace_with(self, other: "Registry") -> None:
        self._items = dict(other._items)
        self._cache.clear()

    def to_rows(self):
        return [asdict(a) for a in self.all()]

    @classmethod
    def from_rows(cls, rows) -> "Registry":
        return cls(Attribute(**row) for row in rows)
