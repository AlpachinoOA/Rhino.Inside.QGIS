import math
import unittest

from rhino_inside_qgis.core.transform import LinkFrame, align, origin_for


class RotatedFrame(unittest.TestCase):
    def test_round_trip_and_anchor(self):
        for rotation in (0, 30, 90, -90, 180, 123.456789):
            origin = origin_for((2000.0, 3000.0, 150.0), (500123.45, 4500678.9, 87.65), rotation, 1000.0, 1000.0)
            frame = LinkFrame(origin, 1000.0, 1000.0, rotation)
            for a, b in zip(frame.to_map((2000.0, 3000.0, 150.0)), (500123.45, 4500678.9, 87.65)):
                self.assertAlmostEqual(a, b, delta=1e-8)
            for a, b in zip(frame.to_model(frame.to_map((12345.6, -789.1, 5.5))), (12345.6, -789.1, 5.5)):
                self.assertAlmostEqual(a, b, delta=1e-5)  # model millimetres: 10 nm

    def test_direction_of_rotation_is_counter_clockwise(self):
        frame = LinkFrame((10.0, 20.0, 0.0), 1.0, 1.0, 90.0)
        self.assertEqual(frame.to_map((1.0, 0.0, 0.0)), (10.0, 21.0, 0.0))

    def test_align_two_points(self):
        angle = math.radians(25)
        rotation, difference = align((0, 0, 0), (10, 0, 0), (100, 100, 0),
                                     (100 + 10.003 * math.cos(angle), 100 + 10.003 * math.sin(angle)), 1.0)
        self.assertAlmostEqual(rotation, 25, places=9)
        self.assertAlmostEqual(difference, 0.003, places=9)
        with self.assertRaises(ValueError):
            align((1, 1, 0), (1, 1, 5), (0, 0, 0), (1, 1), 1.0)


if __name__ == "__main__":
    unittest.main()
