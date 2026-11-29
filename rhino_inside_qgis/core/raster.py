"""Where raster cells and picture corners are (docs/03-GEOMETRY.md, Rasters). Host-free.

A geotransform is GDAL's six numbers: x = g0 + column*g1 + row*g2 and
y = g3 + column*g4 + row*g5, with columns and rows counted from the top left corner.
"""
import math
from dataclasses import dataclass

CELL_LIMIT = 1_000_000  # cells of an elevation raster made from Rhino geometry
NO_DATA = -9999.0


def geotransform_from_corners(top_left, top_right, bottom_left, width: int, height: int):
    """For an image lying level, possibly turned. Corners are map (x, y, z)."""
    if width < 1 or height < 1:
        raise ValueError("The picture has no pixels.")
    size = max(math.dist(top_left[:2], top_right[:2]), math.dist(top_left[:2], bottom_left[:2]))
    if size <= 0:
        raise ValueError("The picture has no size on the map.")
    heights = (top_left[2], top_right[2], bottom_left[2])
    if max(heights) - min(heights) > size * 1e-4:
        raise ValueError("The picture is tilted; only a level picture can become a raster.")
    return (top_left[0], (top_right[0] - top_left[0]) / width, (bottom_left[0] - top_left[0]) / height,
            top_left[1], (top_right[1] - top_left[1]) / width, (bottom_left[1] - top_left[1]) / height)


@dataclass(frozen=True)
class Grid:
    """A north-up grid of square cells covering a map box."""

    west: float
    north: float
    spacing: float
    columns: int
    rows: int

    @property
    def geotransform(self):
        return (self.west, self.spacing, 0.0, self.north, 0.0, -self.spacing)

    def centres(self):
        """Map (x, y) of every cell centre, row by row from the north."""
        for row in range(self.rows):
            y = self.north - (row + 0.5) * self.spacing
            for column in range(self.columns):
                yield self.west + (column + 0.5) * self.spacing, y


def grid_over(box, spacing: float, limit: int = CELL_LIMIT) -> Grid:
    """``box`` is (xmin, ymin, xmax, ymax) on the map."""
    xmin, ymin, xmax, ymax = box
    if not (math.isfinite(spacing) and spacing > 0):
        raise ValueError("The cell size must be a positive number.")
    if not (xmax > xmin and ymax > ymin):
        raise ValueError("The area is empty.")
    columns = max(1, math.ceil((xmax - xmin) / spacing - 1e-9))
    rows = max(1, math.ceil((ymax - ymin) / spacing - 1e-9))
    if columns * rows > limit:
        enough = math.sqrt((xmax - xmin) * (ymax - ymin) / limit)
        raise ValueError(f"That would be {columns * rows:,} cells (limit {limit:,}). "
                         f"Use a cell size of at least {enough:.3g}.")
    return Grid(xmin, ymax, spacing, columns, rows)
