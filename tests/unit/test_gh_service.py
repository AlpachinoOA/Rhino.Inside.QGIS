"""Grasshopper writes and tracking, without Grasshopper."""
import base64
import unittest
from contextlib import nullcontext

from rhino_inside_qgis.app.gh_service import CYCLE_WRITES, GhError, GhService
from rhino_inside_qgis.core import linkstore
from rhino_inside_qgis.core.geometry import SimpleGeometry
from rhino_inside_qgis.core.model import ObjectRecord
from tests.fakes import FakeSide
from tests.unit.test_linkstore import SETTINGS

PATH = "QGIS::trees"


class QgisFake(FakeSide):
    def take_issues(self):
        return []


class RhinoFake:
    def take_issues(self):
        return []

    def record_from_payloads(self, uuid, layer_path, blobs, family):
        text = blobs[0].decode()
        shape = SimpleGeometry("line" if text.startswith("line") else "point",
                               ((((0.0, 0.0, 0.0), (1.0, 0.0, 0.0)),),) if text.startswith("line")
                               else ((((0.0, 0.0, 0.0),),),))
        return ObjectRecord(uuid, shape.family, layer_path, geom_hash=text, geometry=shape)


class Link:
    settings = SETTINGS
    layers = [linkstore.LinkedLayer("trees", "point", PATH)]
    name = "test.gpkg"

    def __init__(self):
        self.qgis, self.rhino = QgisFake(), RhinoFake()
        self.state = linkstore.LinkState()

    def batch(self):
        return nullcontext()

    def table_of(self, record):
        return "trees" if record.layer_path == PATH else ""


def item(slot, shape="a", **attributes):
    return {"slot": slot, "geometry": [base64.b64encode(shape.encode()).decode()], "attributes": attributes}


class TrackingTests(unittest.TestCase):
    def setUp(self):
        self.link = Link()
        self.now = 0.0
        self.service = GhService(self.link, clock=lambda: self.now)
        self.state = None

    def run_component(self, items, apply=True, **options):
        result = self.service.write("c1", "trees", items, self.state, apply=apply, **options)
        self.state = result["state"]
        return result

    def objects(self):
        return self.link.qgis.objects

    def test_preview_changes_nothing_and_promises_no_ids(self):
        result = self.run_component([item(0), item(1)], apply=False)
        self.assertEqual((result["counts"]["create"], result["ids"], self.objects()), (2, ["", ""], {}))

    def test_solving_again_writes_nothing(self):
        first = self.run_component([item(0, name="x")])
        writes = self.link.qgis.writes
        again = self.run_component([item(0, name="x")])
        self.assertEqual((again["changes"], self.link.qgis.writes, again["ids"]), (0, writes, first["ids"]))
        self.assertEqual(len(self.objects()), 1)

    def test_update_keeps_identity_and_unlisted_attributes(self):
        identity = self.run_component([item(0, "a", name="x")])["ids"][0]
        self.link.qgis.objects[identity] = ObjectRecord(
            identity, "point", PATH, geom_hash="a", attributes={"name": "x", "keep": "me"})
        result = self.run_component([item(0, "b", name="y")])
        self.assertEqual(result["ids"], [identity])
        record = self.objects()[identity]
        self.assertEqual((record.geom_hash, record.attributes), ("b", {"name": "y", "keep": "me"}))

    def test_removed_slots_delete_only_tracked_features(self):
        self.link.qgis.put("manual")
        self.run_component([item(0), item(1)])
        result = self.run_component([item(0)])
        self.assertEqual((result["counts"]["delete"], len(self.objects())), (1, 2))
        self.assertIn("manual", self.objects())

    def test_keys_keep_features_when_the_list_reorders(self):
        ids = self.run_component([item("a", "1"), item("b", "2")])["ids"]
        result = self.run_component([item("b", "2"), item("a", "1")])
        self.assertEqual((result["ids"], result["changes"]), (ids[::-1], 0))

    def test_replace_makes_a_new_identity_only_when_changed(self):
        first = self.run_component([item(0, "a")], mode="replace")["ids"]
        self.assertEqual(self.run_component([item(0, "a")], mode="replace")["ids"], first)
        second = self.run_component([item(0, "b")], mode="replace")["ids"]
        self.assertNotEqual(first, second)
        self.assertEqual(list(self.objects()), second)

    def test_disabled_never_repeats_for_unchanged_inputs(self):
        self.run_component([item(0, "a")], mode="disabled")
        self.run_component([item(0, "a")], mode="disabled")
        self.assertEqual(len(self.objects()), 1)
        self.run_component([item(0, "b")], mode="disabled")
        self.assertEqual(len(self.objects()), 2)

    def test_state_from_another_link_or_layer_is_ignored(self):
        self.run_component([item(0)])
        self.state = dict(self.state, link="someone-else")
        self.run_component([item(0)])
        self.assertEqual(len(self.objects()), 2, "must create, never adopt or delete the other link's features")

    def test_large_deletions_need_permission(self):
        self.run_component([item(i) for i in range(15)])
        blocked = self.run_component([])
        self.assertEqual((blocked["applied"], len(self.objects())), (False, 15))
        self.assertIn("delete 15", blocked["problems"][0])
        self.run_component([], allow_large_delete=True)
        self.assertEqual(self.objects(), {})

    def test_wrong_geometry_family_and_duplicate_keys_change_nothing(self):
        for items in ([item(0), item(1, "line")], [item("k"), item("k")], [{"slot": 0, "geometry": None}]):
            with self.assertRaises(GhError):
                self.run_component(items)
            self.assertEqual(self.objects(), {})

    def test_a_refused_item_is_not_tracked(self):
        original = self.link.qgis.apply

        def refuse_all(operations, tick=None):
            self.link.qgis.fail = {o.uuid for o in operations}
            return original(operations, tick)

        self.link.qgis.apply = refuse_all
        result = self.run_component([item(0)])
        self.assertTrue(result["problems"])
        self.assertEqual(result["state"]["slots"], {})

    def test_a_self_triggering_definition_is_stopped(self):
        with self.assertRaises(GhError):
            for index in range(CYCLE_WRITES + 1):
                self.now += 1
                self.run_component([item(0, f"shape{index}")], auto=True)
        for index in range(CYCLE_WRITES * 2):  # manual edits are never counted
            self.run_component([item(0, f"manual{index}")])


class DirectWriteTests(unittest.TestCase):
    def setUp(self):
        self.link = Link()
        self.service = GhService(self.link)
        for name in "ab":
            self.link.qgis.put(name, height="1")

    def test_set_attribute_previews_then_writes_only_differences(self):
        preview = self.service.set_attribute(["a", "b"], "height", ["1", "2"])
        self.assertEqual((preview["changes"], preview["applied"], preview["values"]), (1, False, ["1", "1"]))
        done = self.service.set_attribute(["a", "b"], "height", ["1", "2"], apply=True)
        self.assertEqual(done["values"], ["1", "2"])
        self.assertEqual(self.service.set_attribute(["a", "b"], "height", ["1", "2"], apply=True)["changes"], 0)

    def test_reserved_keys_and_mismatched_lists_are_refused(self):
        for key, values in (("rq_uuid", ["x"]), ("", ["x"]), ("height", ["1", "2", "3"])):
            with self.assertRaises(GhError):
                self.service.set_attribute(["a", "b"], key, values, apply=True)

    def test_delete_is_a_preview_until_applied(self):
        self.assertEqual(self.service.delete(["a", "zz"])["count"], 1)
        self.assertEqual(len(self.link.qgis.objects), 2)
        self.service.delete(["a"], apply=True)
        self.assertEqual(list(self.link.qgis.objects), ["b"])


if __name__ == "__main__":
    unittest.main()
