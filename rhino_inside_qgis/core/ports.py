"""Interfaces the QGIS and Rhino adapters implement (docs/02-ARCHITECTURE.md)."""
from typing import Callable, Iterable, List, Optional, Set

try:
    from typing import Protocol, runtime_checkable
except ImportError:  # pragma: no cover - Python < 3.8 is unsupported
    raise

from .model import ChangeEvent, ObjectRecord, Operation, OpResult


@runtime_checkable
class Side(Protocol):
    def snapshot(self, uuids: Optional[Set[str]] = None) -> Iterable[ObjectRecord]: ...

    def apply(self, operations: List[Operation], tick=None) -> List[OpResult]:
        """``tick(index)``, if given, is called before each operation; False stops the rest."""

    def subscribe(self, sink: Callable[[ChangeEvent], None]) -> None: ...

    def unsubscribe(self) -> None: ...

    def get_selection(self) -> Set[str]: ...

    def set_selection(self, uuids: Set[str]) -> None: ...

    def zoom_to(self, uuids: Set[str]) -> None: ...
