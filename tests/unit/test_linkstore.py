"""Link storage, commit-aware persistence and ring-order independence."""
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing

from rhino_inside_qgis.app.linking import ActiveLink
from rhino_inside_qgis.core import linkstore
from rhino_inside_qgis.core.geometry import SimpleGeometry
from rhino_inside_qgis.core.hashing import geometry_hash
from tests.fakes import FakeSide

SETTINGS = linkstore.LinkSettings("6f6f1f0e-0000-4000-8000-000000000001", "EPSG:32635",
                                  (500000.0, 4500000.0, 0.0), 1.0, "Meters", 0.001)
LAYERS = [linkstore.LinkedLayer("parcels", "polygon", "QGIS::parcels")]


class LinkedFake(FakeSide):
    uncommitted = False
    edited_proxies = {}
    settings = None

    def restore_proxies(self, records):
        return []

    def object_ids(self):
        return {u: [f"id-{u}"] for u in self.objects}

    def feature_ids(self):
        return {u: n for n, u in enumerate(sorted(self.objects), 1)}

    def has_uncommitted(self):
        return self.uncommitted

    def take_issues(self):
        return []

    def close(self):
        pass


class LinkFileCase(unittest.TestCase):
    """A fresh link file for each test."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = os.path.join(self.folder.name, "link.gpkg")
        linkstore.create(self.path, SETTINGS, LAYERS)

    def open_link(self, q, r):
        settings, layers, state = linkstore.load(self.path)
        return ActiveLink(self.path, settings, layers, state, q, r)


class StoreTests(LinkFileCase):
    def test_round_trip(self):
        settings, layers, state = linkstore.load(self.path)
        self.assertEqual((settings, layers, state.baselines), (SETTINGS, LAYERS, {}))

    def test_creating_twice_is_refused(self):
        with self.assertRaises(linkstore.LinkStoreError):
            linkstore.create(self.path, SETTINGS, LAYERS)

    def test_unrelated_newer_and_damaged_files_are_refused(self):
        other = os.path.join(self.folder.name, "other.gpkg")
        sqlite3.connect(other).close()
        with self.assertRaises(linkstore.LinkStoreError):
            linkstore.load(other)
        for statement in ("update rq_link set schema_version=99",
                          "update rq_link set schema_version=1, settings='{\"origin\": 1}'"):
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute(statement)
            with self.assertRaises(linkstore.LinkStoreError):
                linkstore.load(self.path)

    def test_state_survives_reopening_and_push_stays_idempotent(self):
        q, r = LinkedFake(), LinkedFake()
        q.put("a", name="x")
        self.open_link(q, r).push()
        again = self.open_link(q, r)
        self.assertTrue(again.preview().is_empty)
        self.assertEqual(again.state.object_ids, {"a": ["id-a"]})

    def test_baselines_wait_for_the_qgis_commit(self):
        q, r = LinkedFake(), LinkedFake()
        r.put("a")
        link = self.open_link(q, r)
        q.uncommitted = True
        link.pull()
        self.assertEqual(linkstore.load(self.path)[2].baselines, {})
        q.uncommitted = False
        link.committed()
        self.assertEqual(list(linkstore.load(self.path)[2].baselines), ["a"])

    def test_rollback_shows_rhino_ahead_instead_of_deleting_it(self):
        q, r = LinkedFake(), LinkedFake()
        r.put("a")
        link = self.open_link(q, r)
        q.uncommitted = True
        link.pull()
        q.objects.clear()
        q.uncommitted = False
        link.rolled_back()
        plan = link.preview()
        self.assertEqual(plan.counts(), {"create in qgis": 1})
        link.push()
        self.assertIn("a", r.objects)


class IssueReportingTests(LinkFileCase):
    def test_repeated_warnings_appear_once_and_restored_shapes_are_not_warned(self):
        from rhino_inside_qgis.core.model import Issue, Severity

        class Warns(LinkedFake):
            edited_proxies = {"b": 1}
            pending = []

            def snapshot(self, uuids=None):
                self.pending += [Issue(Severity.WARNING, "W_X", "same", uuid="a"),
                                 Issue(Severity.WARNING, "W_PROXY_EDITED", "edited", uuid="b")]
                return super().snapshot(uuids)

            def take_issues(self):
                found, self.pending = self.pending, []
                return found

            def restore_proxies(self, records):
                return [Issue(Severity.INFO, "I_PROXY_RESTORED", "restored", uuid="b")]

        q, r = Warns(), LinkedFake()
        codes = [i.code for i in self.open_link(q, r).push().issues]
        self.assertEqual(sorted(codes), ["I_PROXY_RESTORED", "W_X"])


class RingOrderTests(unittest.TestCase):
    def polygon(self, outer, *holes):
        close = lambda ring: tuple((x, y, 0.0) for x, y in ring + ring[:1])
        return SimpleGeometry("polygon", (tuple(close(r) for r in (outer,) + holes),))

    def test_start_vertex_direction_and_hole_order_are_not_changes(self):
        outer = [(0, 0), (10, 0), (10, 10), (0, 10)]
        a, b = [(1, 1), (2, 1), (2, 2)], [(5, 5), (6, 5), (6, 6)]
        base = geometry_hash(self.polygon(outer, a, b))
        rotated = outer[2:] + outer[:2]
        self.assertEqual(base, geometry_hash(self.polygon(rotated[::-1], b[::-1], a)))

    def test_a_different_vertex_order_that_changes_the_shape_is_a_change(self):
        square = self.polygon([(0, 0), (10, 0), (10, 10), (0, 10)])
        bowtie = self.polygon([(0, 0), (10, 10), (10, 0), (0, 10)])
        self.assertNotEqual(geometry_hash(square), geometry_hash(bowtie))


if __name__ == "__main__":
    unittest.main()
