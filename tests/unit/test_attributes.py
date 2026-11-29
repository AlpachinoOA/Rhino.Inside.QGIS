"""Types, the attribute list, CSV safety and the store migration."""
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing

from rhino_inside_qgis.core import linkstore, types
from rhino_inside_qgis.core.csv_export import safe_cell
from rhino_inside_qgis.core.schema import Registry, SchemaError, field_name_for


class TypeTests(unittest.TestCase):
    def test_canonical_forms(self):
        cases = {("integer", " +007 "): "7", ("real", "1.50"): "1.5", ("real", "2.000"): "2",
                 ("bool", "Yes"): "true", ("bool", "0"): "false", ("date", "2026-11-28"): "2026-11-28",
                 ("json", '{ "a" : "\u0130" }'): '{"a":"\u0130"}', ("text", "  spaced  "): "  spaced  "}
        for (kind, text), expected in cases.items():
            self.assertEqual(types.normalize(kind, text), expected, (kind, text))

    def test_values_that_do_not_fit_are_refused_not_truncated(self):
        for kind, text in (("integer", "1.5"), ("integer", str(2 ** 31)), ("int64", str(2 ** 63)),
                           ("integer", "1_000"), ("real", "nan"), ("real", "inf"), ("real", "1,5"),
                           ("bool", "maybe"), ("date", "28.11.2026"), ("datetime", "soon"), ("json", "{x")):
            with self.assertRaises(ValueError, msg=(kind, text)):
                types.normalize(kind, text)

    def test_suggestions_never_lose_information(self):
        self.assertEqual(types.suggest(["1", "-2", ""]), "integer")
        self.assertEqual(types.suggest([str(2 ** 40)]), "int64")
        self.assertEqual(types.suggest(["1.5", "2"]), "real")
        self.assertEqual(types.suggest(["true", "false"]), "bool")
        self.assertEqual(types.suggest(["2026-11-28"]), "date")
        for identifiers in (["007"], ["12345678901234567890"], ["0.12345678901234567"], ["1", "a"], ["yes"], []):
            self.assertEqual(types.suggest(identifiers), "text", identifiers)


class RegistryTests(unittest.TestCase):
    def test_field_names_survive_case_collisions_and_reserved_names(self):
        self.assertEqual(field_name_for("Height", ["height"]), "Height_2")
        self.assertEqual(field_name_for("fid", []), "fid_2")
        self.assertEqual(field_name_for("rq_x", []), "key_rq_x")
        self.assertEqual(field_name_for('a"b', []), "ab")
        self.assertEqual(field_name_for("a\\b \u0130", []), "a\\b \u0130")

    def test_keys_are_unique_per_layer_and_rq_is_reserved(self):
        registry = Registry()
        registry.add("roads", "name", "name")
        registry.add("trees", "name", "name")
        registry.add("roads", "Name", "Name_2")
        for key in ("name", "rq_secret", " "):
            with self.assertRaises(SchemaError):
                registry.add("roads", key)

    def test_case_twins_are_found_because_rhino_ignores_case(self):
        registry = Registry()
        item = registry.add("t", "name", "name")
        self.assertEqual(registry.case_twin("t", "NAME").key, "name")
        self.assertIsNone(registry.case_twin("t", "NAME", ignore=item.attr_id))
        self.assertIsNone(registry.case_twin("other", "name"))

    def test_which_entries_sync(self):
        registry = Registry()
        registry.add("t", "active", "active")
        registry.add("t", "new rhino key", "", status="pending")
        registry.add("t", "new field", "new field", status="pending")
        gone = registry.add("t", "gone", "gone", status="orphaned")
        quiet = registry.add("t", "quiet", "quiet")
        registry.update(quiet.attr_id, direction="ignore")
        self.assertEqual(registry.excluded_keys("t"), {"new field", "gone", "quiet"})
        self.assertEqual(Registry.from_rows(registry.to_rows()).to_rows(), registry.to_rows())
        registry.remove(gone.attr_id)
        self.assertIsNone(registry.by_key("t", "gone"))

    def test_invalid_entries_from_a_file_are_refused(self):
        row = Registry()
        row.add("t", "k", "k")
        bad = dict(row.to_rows()[0], type="blob")
        with self.assertRaises(SchemaError):
            Registry.from_rows([bad])


class CsvTests(unittest.TestCase):
    def test_formulas_are_neutralised_and_numbers_kept(self):
        self.assertEqual(safe_cell("=HYPERLINK(1)"), "'=HYPERLINK(1)")
        self.assertEqual(safe_cell("@x"), "'@x")
        self.assertEqual(safe_cell("-12.5"), "-12.5")
        self.assertEqual(safe_cell(None), "")


class MigrationTests(unittest.TestCase):
    def test_a_version_1_link_is_backed_up_then_upgraded(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "old.gpkg")
            old = {"link_id": "6f6f1f0e-0000-4000-8000-000000000002", "crs": "EPSG:32635", "origin": [0, 0, 0], "unit_scale": 1.0,
                   "rhino_units": "Meters", "tolerance": 0.001}
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("create table rq_link (schema_version integer, settings text)")
                db.execute("create table rq_layers (table_name text, family text, rhino_path text)")
                db.execute("create table rq_baseline (uuid text, data text)")
                db.execute("insert into rq_link values (1, ?)", (json.dumps(old),))
            settings, _, state = linkstore.load(path)
            self.assertTrue(settings.adopt_fields)
            self.assertEqual((settings.new_keys, len(state.schema)), ("ask", 0))
            self.assertTrue(os.path.exists(path + ".v1.bak"))
            with closing(sqlite3.connect(path + ".v1.bak")) as db:
                self.assertEqual(db.execute("select schema_version from rq_link").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
