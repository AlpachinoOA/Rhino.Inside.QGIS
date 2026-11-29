"""A link file from someone else must be refused cleanly, never half-trusted."""
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing

from rhino_inside_qgis.core import linkstore, validate

GOOD = {"link_id": "6f6f1f0e-0000-4000-8000-000000000001", "crs": "EPSG:32635", "origin": [0, 0, 0],
        "unit_scale": 1.0, "rhino_units": "Meters", "tolerance": 0.001}
GOOD_SIDE = {"geom_hash": "x", "attr_hashes": {}}


class HostileFileTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.count = 0

    def make(self):
        self.count += 1
        path = os.path.join(self.folder, f"{self.count}.gpkg")
        settings = linkstore.LinkSettings(**dict(GOOD, origin=(0.0, 0.0, 0.0)))
        linkstore.create(path, settings, [linkstore.LinkedLayer("a", "point", "QGIS::a")])
        return path

    def refused(self, label, statement, *values):
        path = self.make()
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(statement, values)
        with self.assertRaises(linkstore.LinkStoreError, msg=label):
            linkstore.load(path)

    def test_the_untouched_file_loads(self):
        linkstore.load(self.make())

    def test_settings(self):
        for change in ({"tolerance": float("inf")}, {"tolerance": float("nan")}, {"tolerance": 0},
                       {"tolerance": 1e9}, {"tolerance": "0.001"}, {"tolerance": True},
                       {"unit_scale": float("inf")}, {"unit_scale": -1}, {"link_id": "abc"}, {"link_id": 5},
                       {"crs": ["x"]}, {"crs": ""}, {"rhino_units": None}, {"origin": ["a", "b", "c"]},
                       {"origin": [0, 0]}, {"proxy_mode": "x"}, {"new_keys": "x"}, {"unexpected": 1},
                       {"adopt_fields": "yes"}):
            self.refused(str(change), "update rq_link set settings=?", json.dumps(dict(GOOD, **change)))
        self.refused("not json", "update rq_link set settings=?", "{")
        self.refused("a list", "update rq_link set settings=?", "[1]")

    def test_layers(self):
        update = "update rq_layers set table_name=?, family=?, rhino_path=?"
        for row in (("a|subset=1", "point", "QGIS::a"), ("a?x=1", "point", "QGIS::a"), ("rq_link", "point", "a"),
                    ("a", "volume", "QGIS::a"), ("a", "point", ""), ("a", "point", "QGIS::::a"),
                    ("a\n", "point", "QGIS::a"), (None, "point", "QGIS::a")):
            self.refused(str(row), update, *row)
        self.refused("same layer twice", "insert into rq_layers values ('A', 'point', 'QGIS::b')")

    def test_baselines_and_attribute_list(self):
        insert = "insert into rq_baseline values ('u', ?)"
        for bad in ({"qgis": {"geom_hash": 5, "attr_hashes": {}}, "rhino": GOOD_SIDE},
                    {"qgis": {"geom_hash": "x", "attr_hashes": []}, "rhino": GOOD_SIDE},
                    {"qgis": GOOD_SIDE}, {"qgis": GOOD_SIDE, "rhino": GOOD_SIDE, "object_ids": [1]},
                    {"qgis": GOOD_SIDE, "rhino": GOOD_SIDE, "fid": "x"}, []):
            self.refused(str(bad), insert, json.dumps(bad))
        self.refused("deep nesting", insert, "[" * 100000 + "]" * 100000)
        self.refused("bad attribute", "insert into rq_schema values ('i', ?)", json.dumps(
            {"attr_id": "i", "table": "a", "key": 5, "field": "", "type": "text", "status": "active",
             "direction": "both"}))

    def test_names_the_plugin_creates_are_always_accepted(self):
        from rhino_inside_qgis.core.schema import field_name_for

        for name in ("parcels", "Şişli İ", "layer_rq_x", "roads_2", "a b-c.d"):
            validate.table_name(name)
        self.assertTrue(field_name_for("x|y", []))


if __name__ == "__main__":
    unittest.main()
