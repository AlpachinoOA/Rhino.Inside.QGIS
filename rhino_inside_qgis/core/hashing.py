"""Canonical hashes used to detect change (docs/05-SYNC.md, Hashing)."""
import hashlib
from functools import lru_cache
from typing import Dict, Mapping

from .geometry import SimpleGeometry


@lru_cache(maxsize=1 << 20)
def _value_digest(text: str) -> str:
    return _digest(text)


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# The smallest move that counts as an edit. Far above double-precision noise at any
# projected coordinate (about 1e-9 m), far below anything that is surveyed or modelled.
CHANGE_TOLERANCE_METRES = 1e-6


def geometry_hash(geometry: SimpleGeometry, tolerance: float = CHANGE_TOLERANCE_METRES) -> str:
    """Coordinates are quantized to ``tolerance`` (map units). ``multi`` with a
    single part and ``has_z`` with all-zero Z are storage details, not changes."""
    if not tolerance > 0:
        raise ValueError("tolerance must be positive")
    pieces = [geometry.family]
    for number, part in enumerate(geometry.parts):
        # written out because this is the hottest loop of a sync (points always have x, y, z)
        rings = [[f"{round(x / tolerance)},{round(y / tolerance)},{round(z / tolerance)}"
                  for x, y, z in ring] for ring in part]
        for position, ring in enumerate(rings):
            for index in geometry.middles(number, position) if geometry.arcs else ():
                ring[index] += "a"  # the same vertices joined by lines are another shape
        if geometry.family == "polygon":
            # Rhino may restart or reverse a ring and reorder holes: none of that is an edit
            rings = [_canonical_ring(ring) for ring in rings]
            rings = rings[:1] + sorted(rings[1:])
        pieces.append("P")
        pieces.extend("R" + "|".join(ring) for ring in rings)
    return _digest("|".join(pieces))


def _canonical_ring(ring):
    """A closed ring starting at its smallest vertex, in the smaller direction."""
    open_ring = ring[:-1]
    smallest = min(v for v in open_ring if not v.endswith("a"))  # a ring cannot start inside an arc
    candidates = []
    for sequence in (open_ring, open_ring[::-1]):
        candidates.extend(sequence[i:] + sequence[:i] for i, v in enumerate(sequence) if v == smallest)
    return min(candidates)


def attribute_hashes(attributes: Mapping[str, str]) -> Dict[str, str]:
    """One hash per key, so that changes to different keys can be merged.
    A key whose value is None is treated as absent."""
    return {key: _value_digest(str(value)) for key, value in attributes.items() if value is not None}
