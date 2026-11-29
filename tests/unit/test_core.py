"""Sync core: coordinates, hashing, the reconciliation table and convergence."""
import random
import unittest

from rhino_inside_qgis.core.geometry import SimpleGeometry
from rhino_inside_qgis.core.hashing import geometry_hash
from rhino_inside_qgis.core.model import OpResult
from rhino_inside_qgis.core.ports import Side
from rhino_inside_qgis.core.reconcile import QGIS, RHINO
from rhino_inside_qgis.core.session import ConfirmationRequired, SyncSession
from rhino_inside_qgis.core.transform import LinkFrame, suggested_origin
from tests.fakes import FakeSide

FOOT = 0.3048


def square(offset=0.0):
    ring = ((offset, 0, 0), (offset + 1, 0, 0), (offset + 1, 1, 0), (offset, 1, 0), (offset, 0, 0))
    return SimpleGeometry("polygon", ((ring,),))


class CoordinateTests(unittest.TestCase):
    def test_round_trip_far_from_origin_with_feet(self):
        frame = LinkFrame((500000.0, 4500000.0, 0.0), 1 / FOOT)
        point = (500123.456, 4500789.012, 35.5)
        for expected, actual in zip(point, frame.to_map(frame.to_model(point))):
            self.assertAlmostEqual(expected, actual, places=7)
        self.assertAlmostEqual(frame.to_model((500000.0 + FOOT, 4500000.0, 0.0))[0], 1.0, places=7)

    def test_invalid_frames_are_refused(self):
        for scale in (0, -1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                LinkFrame(unit_scale=scale)

    def test_heights_have_their_own_unit(self):
        # map in US survey feet, heights in metres, model in millimetres
        frame = LinkFrame((0.0, 0.0, 0.0), 1000 * 1200 / 3937, 1000.0)
        x, _, z = frame.to_model((100.0, 0.0, 100.0))
        self.assertAlmostEqual(x, 30480.060960122, places=6)
        self.assertEqual(z, 100000.0)
        self.assertAlmostEqual(frame.to_map((x, 0.0, z))[2], 100.0)
        self.assertEqual(LinkFrame(unit_scale=2.0).z_scale, 2.0)
        with self.assertRaises(ValueError):
            LinkFrame(unit_scale=1.0, z_scale=0.0)

    def test_a_similarity_recovers_rotation_scale_and_shift(self):
        from rhino_inside_qgis.core.transform import Similarity, fit_similarity, largest_error

        truth = Similarity(0.03, 1.0004, (12.0, -7.0, 2.5))
        points = [(0, 0, 0), (1000, 0, 0), (0, 1000, 0), (1000, 1000, 5)]
        found = fit_similarity(points, [truth.apply(p) for p in points])
        self.assertAlmostEqual(found.angle, truth.angle, places=9)
        self.assertAlmostEqual(found.scale, truth.scale, places=9)
        self.assertLess(largest_error(found, points, [truth.apply(p) for p in points]), 1e-6)
        with self.assertRaises(ValueError):
            fit_similarity([(1, 1, 0), (1, 1, 0)], [(0, 0, 0), (1, 0, 0)])

    def test_suggested_origin_is_rounded(self):
        self.assertEqual(suggested_origin(500012, 4500090, 500112, 4500190), (500100.0, 4500100.0, 0.0))


class GeometryTests(unittest.TestCase):
    def test_invalid_structures_are_refused(self):
        bad = [("point", ()), ("line", ((((0, 0, 0),),),)),
               ("polygon", (((((0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0))),),)),
               ("point", ((((float("nan"), 0, 0),),),)), ("circle", ((((0, 0, 0),),),))]
        for family, parts in bad:
            with self.assertRaises(ValueError, msg=family):
                SimpleGeometry(family, parts)

    def test_hash_ignores_noise_below_tolerance_and_storage_flags(self):
        base = geometry_hash(square())
        self.assertEqual(base, geometry_hash(square(0.0000001)))
        self.assertNotEqual(base, geometry_hash(square(0.01)))
        multi = SimpleGeometry("polygon", square().parts, multi=True, has_z=False)
        self.assertEqual(base, geometry_hash(multi))

    def test_model_and_back_keeps_the_hash(self):
        frame = LinkFrame((500000.0, 4500000.0, 0.0), 1000.0)
        geometry = square(500010.125)
        self.assertEqual(geometry_hash(geometry), geometry_hash(geometry.to_model(frame).to_map(frame)))


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.q, self.r, self.baselines = FakeSide(), FakeSide(), {}
        self.session = SyncSession(self.q, self.r, self.baselines)

    def linked(self, *uuids):
        for uuid in uuids:
            self.q.put(uuid, name=uuid, height="3")
        self.session.sync((RHINO,))

    def assert_settled(self):
        self.assertTrue(self.session.preview().is_empty, self.session.preview())

    def test_fake_satisfies_the_port(self):
        self.assertIsInstance(self.q, Side)

    def test_push_twice_makes_no_duplicates(self):
        self.linked("a", "b")
        writes = self.r.writes
        self.assertEqual(self.session.sync((RHINO,)).applied, 0)
        self.assertEqual((self.r.writes, len(self.r.objects)), (writes, 2))
        self.assert_settled()

    def test_each_direction_travels_only_when_asked(self):
        self.linked("a")
        self.r.put("a", "g2", name="a", height="3")
        self.assertEqual(self.session.sync((RHINO,)).waiting, 1)
        self.assertEqual(self.q.objects["a"].geom_hash, "g1")
        self.assertEqual(self.session.sync((QGIS,)).applied, 1)
        self.assertEqual(self.q.objects["a"].geom_hash, "g2")
        self.assert_settled()

    def test_different_keys_and_geometry_merge(self):
        self.linked("a")
        self.q.put("a", "g1", name="new name", height="3")
        self.r.put("a", "g2", name="a", height="9")
        self.assertEqual(self.session.sync().conflicts, 0)
        self.assertEqual(self.q.contents(), self.r.contents())
        self.assertEqual(self.q.contents()["a"], ("g2", {"name": "new name", "height": "9"}))
        self.assert_settled()

    def test_same_key_conflicts_and_stays_untouched_until_equal(self):
        self.linked("a")
        self.q.put("a", name="a", height="4")
        self.r.put("a", name="a", height="5")
        for _ in range(3):
            self.assertEqual(self.session.sync().conflicts, 1)
        self.assertEqual(self.q.objects["a"].attributes["height"], "4")
        self.assertEqual(self.r.objects["a"].attributes["height"], "5")
        self.r.put("a", name="a", height="4")
        self.assertEqual(self.session.sync().conflicts, 0)
        self.assert_settled()

    def test_added_and_removed_keys(self):
        self.linked("a")
        self.q.put("a", name="a", note="x")  # height removed, note added
        self.session.sync()
        self.assertEqual(self.r.objects["a"].attributes, {"name": "a", "note": "x"})
        self.assert_settled()

    def test_delete_travels_and_delete_against_modify_conflicts(self):
        self.linked(*[f"o{i}" for i in range(20)])
        del self.q.objects["o1"]
        self.session.sync()
        self.assertNotIn("o1", self.r.objects)
        del self.q.objects["o2"]
        self.r.put("o2", "changed")
        self.assertEqual(self.session.sync().conflicts, 1)
        self.assertIn("o2", self.r.objects)

    def test_empty_side_cannot_wipe_the_other_without_confirmation(self):
        self.linked("a", "b", "c")
        self.r.objects.clear()  # e.g. the wrong document was opened
        with self.assertRaises(ConfirmationRequired):
            self.session.sync()
        self.assertEqual(len(self.q.objects), 3)
        self.session.sync(confirmed=True)
        self.assertEqual((self.q.objects, self.baselines), ({}, {}))

    def test_failed_operation_is_retried_not_forgotten(self):
        self.linked("a")
        self.q.put("a", "g2", name="a", height="3")
        self.r.fail.add("a")
        result = self.session.sync()
        self.assertEqual((result.applied, len(result.issues)), (0, 1))
        self.r.fail.clear()
        self.assertEqual(self.session.sync().applied, 1)
        self.assertEqual(self.r.objects["a"].geom_hash, "g2")
        self.assert_settled()

    def test_failed_create_is_retried(self):
        self.q.put("a")
        self.r.fail.add("a")
        self.session.sync()
        self.assertEqual(self.baselines, {})
        self.r.fail.clear()
        self.session.sync()
        self.assert_settled()


class IgnoredWriteTests(unittest.TestCase):
    def test_a_write_that_silently_does_nothing_is_reported_and_retried(self):
        class Deaf(FakeSide):
            deaf = False

            def apply(self, operations, tick=None):
                if self.deaf:
                    return [OpResult(o.uuid, True) for o in operations]
                return super().apply(operations, tick)

        q, r = FakeSide(), Deaf()
        session = SyncSession(q, r, {})
        q.put("a", name="old")
        session.sync()
        r.deaf = True
        q.put("a", "g2", name="new")
        result = session.sync((RHINO,))
        self.assertEqual((result.applied, {i.code for i in result.issues}), (0, {"E_NOT_APPLIED"}))
        self.assertEqual(len(session.preview().actions), 2)
        r.deaf = False
        self.assertEqual(session.sync((RHINO,)).applied, 2)
        self.assertEqual(q.contents(), r.contents())

    def test_accepted_normalisation_is_not_reported(self):
        class Normalising(FakeSide):
            def apply(self, operations, tick=None):
                results = super().apply(operations, tick)
                for uuid, record in list(self.objects.items()):
                    self.put(uuid, record.geom_hash, **{k: ("20" if v == "20.00" else v)
                                                        for k, v in record.attributes.items() if v != ""})
                return results

        q, r = Normalising(), FakeSide()
        session = SyncSession(q, r, {})
        q.put("a", height="20", note="x")
        session.sync()
        r.put("a", height="20.00", note="")
        self.assertEqual(session.sync((QGIS,)).issues, [])
        self.assertTrue(session.preview().is_empty)


class ConvergenceTests(unittest.TestCase):
    def test_random_edits_on_one_side_per_object_always_converge(self):
        for seed in range(40):
            rng = random.Random(seed)
            q, r = FakeSide(), FakeSide()
            session = SyncSession(q, r, {})
            counter = 0
            for _ in range(25):
                touched = set()
                for _ in range(rng.randint(1, 6)):
                    side = rng.choice((q, r))
                    free = sorted(set(side.objects) - touched)
                    choice = rng.choice(("add", "geometry", "attribute", "delete"))
                    counter += 1
                    if choice == "add" or not free:
                        uuid = f"u{counter}"
                        side.put(uuid, f"g{counter}", a="1")
                    else:
                        uuid = rng.choice(free)
                        old = side.objects[uuid]
                        if choice == "delete":
                            del side.objects[uuid]
                        elif choice == "geometry":
                            side.put(uuid, f"g{counter}", **old.attributes)
                        else:
                            side.put(uuid, old.geom_hash, **{**old.attributes, rng.choice("abc"): str(counter)})
                    touched.add(uuid)
                result = session.sync(confirmed=True)
                self.assertEqual((result.conflicts, result.issues), (0, []), f"seed {seed}")
                self.assertEqual(q.contents(), r.contents(), f"seed {seed}")
                self.assertTrue(session.preview().is_empty, f"seed {seed}")


if __name__ == "__main__":
    unittest.main()
