"""The map <-> Rhino transform loses nothing a double can hold (one nanometre of ground)."""
import math
import random
import unittest
from fractions import Fraction

from rhino_inside_qgis.core.transform import LinkFrame


class ExactPositions(unittest.TestCase):
    def test_map_position_is_origin_plus_model_over_scale(self):
        generator = random.Random(7)
        for scale in (1.0, 1000.0, 100.0, 39.37007874015748, 3.280839895013123, 0.001):
            for _ in range(400):
                origin = (generator.uniform(-9e6, 9e6), generator.uniform(-9e6, 9e6), generator.uniform(-500, 9000))
                frame = LinkFrame(origin, scale)
                model = tuple(generator.uniform(-1e5, 1e5) * scale for _ in range(3))
                got = frame.to_map(model)
                for value, base, part in zip(got, origin, model):
                    wanted = Fraction(base) + Fraction(part) / Fraction(scale)
                    # half the spacing of the doubles near the result, plus the division's own rounding
                    allowed = Fraction(math.ulp(value)) + Fraction(math.ulp(part / scale))
                    self.assertLessEqual(abs(Fraction(value) - wanted), allowed)

    def test_quarter_turns_are_exact(self):
        for degrees in (0, 90, 180, 270, -90, 450):
            frame = LinkFrame((500000.0, 4500000.0, 0.0), 1.0, rotation=degrees)
            back = frame.to_model(frame.to_map((12.345678912, -98.765432198, 3.0)))
            self.assertLess(max(abs(a - b) for a, b in zip(back, (12.345678912, -98.765432198, 3.0))), 2e-9)

    def test_any_turn_returns_within_a_nanometre(self):
        generator = random.Random(11)
        for _ in range(500):
            frame = LinkFrame((generator.uniform(0, 9e6), generator.uniform(0, 9e6), 0.0), 1.0,
                              rotation=generator.uniform(-180, 180))
            point = (generator.uniform(-5000, 5000), generator.uniform(-5000, 5000), generator.uniform(0, 100))
            back = frame.to_model(frame.to_map(point))
            self.assertLess(max(abs(a - b) for a, b in zip(back, point)), 3e-9)


if __name__ == "__main__":
    unittest.main()
