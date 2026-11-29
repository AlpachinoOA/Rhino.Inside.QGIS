import unittest

from rhino_inside_qgis.core.raster import geotransform_from_corners, grid_over


def apply(transform, column, row):
    g0, g1, g2, g3, g4, g5 = transform
    return g0 + column * g1 + row * g2, g3 + column * g4 + row * g5


class Corners(unittest.TestCase):
    def test_a_turned_picture_keeps_its_corners(self):
        top_left, top_right, bottom_left = (10.0, 20.0, 5.0), (10.0, 28.0, 5.0), (14.0, 20.0, 5.0)
        transform = geotransform_from_corners(top_left, top_right, bottom_left, 80, 40)
        self.assertEqual(apply(transform, 80, 0), top_right[:2])
        self.assertEqual(apply(transform, 0, 40), bottom_left[:2])

    def test_a_tilted_picture_is_refused(self):
        with self.assertRaisesRegex(ValueError, "tilted"):
            geotransform_from_corners((0, 0, 0), (10, 0, 2), (0, -10, 0), 10, 10)


class Cells(unittest.TestCase):
    def test_the_grid_covers_the_box_from_the_north_west(self):
        grid = grid_over((100.0, 200.0, 110.0, 205.0), 2.0)
        self.assertEqual((grid.columns, grid.rows), (5, 3))
        self.assertEqual(next(grid.centres()), (101.0, 204.0))
        self.assertEqual(len(list(grid.centres())), 15)

    def test_too_many_cells_say_which_size_would_do(self):
        with self.assertRaisesRegex(ValueError, "at least"):
            grid_over((0, 0, 1000, 1000), 0.1, limit=1000)

    def test_a_bad_cell_size_is_refused(self):
        for spacing in (0, -1, float("nan")):
            with self.assertRaises(ValueError):
                grid_over((0, 0, 1, 1), spacing)
