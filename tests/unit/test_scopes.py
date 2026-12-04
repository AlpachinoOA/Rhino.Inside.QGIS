import unittest

from rhino_inside_qgis.core import schema, texts
from rhino_inside_qgis.core.hashing import attribute_hashes
from rhino_inside_qgis.core.model import TEXT_KIND, ObjectRecord, SideName
from rhino_inside_qgis.core.reconcile import Baseline, SideBaseline, reconcile

LINK = "12345678-1234-1234-1234-123456789012"


def record(attributes, kind="point"):
    return {"u": ObjectRecord("u", kind, attributes=attributes, geom_hash="g")}


def synced(attributes):
    side = SideBaseline("g", attribute_hashes(attributes))
    return {"u": Baseline(side, side)}


def run(qgis, rhino, baseline, rules):
    return reconcile(record(qgis), record(rhino), synced(baseline), attribute_hashes, one_way=lambda _r: rules)


def writes(plan):
    return [(a.target, dict(a.operation.attribute_changes)) for a in plan.actions]


class OneWay(unittest.TestCase):
    RULES = {"k": ("qgis", False)}  # Rhino to QGIS only

    def test_source_change_travels_even_when_both_changed(self):
        plan = run({"k": "q"}, {"k": "r"}, {"k": "old"}, self.RULES)
        self.assertEqual(writes(plan), [(SideName.QGIS, {"k": "r"})])
        self.assertFalse(plan.conflicts)

    def test_receiving_side_edit_stays_and_is_reported_as_drift(self):
        plan = run({"k": "q"}, {"k": "old"}, {"k": "old"}, self.RULES)
        self.assertEqual((plan.actions, plan.conflicts, plan.drift), ([], [], [("u", "k")]))

    def test_mirrored_key_is_restored(self):
        plan = run({"k": "q"}, {"k": "old"}, {"k": "old"}, {"k": ("qgis", True)})
        self.assertEqual(writes(plan), [(SideName.QGIS, {"k": "old"})])


class TextRecords(unittest.TestCase):
    def test_first_sync_merges_key_by_key(self):
        qgis = texts.record(LINK, "document", {"a": "1", "same": "x", "clash": "q"})
        rhino = texts.record(LINK, "document", {"b": "2", "same": "x", "clash": "r"})
        plan = reconcile({qgis.uuid: qgis}, {rhino.uuid: rhino}, {}, attribute_hashes)
        self.assertEqual(qgis.geom_kind, TEXT_KIND)
        self.assertEqual([(c.kind, c.key) for c in plan.conflicts], [("attribute", "clash")])
        self.assertEqual(sorted(writes(plan)), sorted([(SideName.QGIS, {"b": "2"}), (SideName.RHINO, {"a": "1"})]))


class Scopes(unittest.TestCase):
    def test_reserved_prefixes_and_labels(self):
        for key in ("@geometry:a", "@property:name", "rq_x", " "):
            with self.assertRaises(schema.SchemaError):
                schema.check_user_key(key)
        self.assertEqual(schema.display_key("@geometry:a"), "a (geometry)")

    def test_old_rows_load_and_settings_are_checked(self):
        old = [{"attr_id": "1", "table": "t", "key": "k", "field": "k", "type": "text", "status": "active",
                "direction": "both"}]
        registry = schema.Registry.from_rows(old)
        self.assertEqual(registry.get("1").choices, [])
        registry.update("1", required=True, allowed="a\nb")
        self.assertTrue(registry.get("1").problem_with(None))
        self.assertTrue(registry.get("1").problem_with("c"))
        self.assertFalse(registry.get("1").problem_with("a"))
        with self.assertRaises(schema.SchemaError):
            registry.update("1", required="yes")

    def test_read_only_property_is_mirrored_into_qgis(self):
        registry = schema.Registry()
        registry.add("t", "@property:color", "rhino_color")
        registry.add("t", "@property:name", "rhino_name")
        self.assertEqual(registry.one_way("t"), {"@property:color": ("qgis", True)})


if __name__ == "__main__":
    unittest.main()

