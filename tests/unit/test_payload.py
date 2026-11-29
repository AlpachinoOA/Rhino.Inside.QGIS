"""Stored geometry limits and display settings."""
import unittest
import zlib

from rhino_inside_qgis.core import linkstore, payload


class PayloadTests(unittest.TestCase):
    def test_round_trip_keeps_unicode(self):
        self.assertEqual(payload.unpack(payload.pack('{"name": "\u0130"}')), '{"name": "\u0130"}')

    def test_oversize_is_refused_both_ways(self):
        with self.assertRaises(payload.PayloadError):
            payload.pack("x" * 101, limit=100)
        bomb = zlib.compress(b"0" * 1_000_000)
        with self.assertRaises(payload.PayloadError):
            payload.unpack(bomb, limit=1000)

    def test_damaged_truncated_and_unknown_data_are_refused(self):
        good = payload.pack("hello" * 100)
        for blob, form in ((b"junk", payload.FORMAT), (good[:-5], payload.FORMAT), (good, "other/9"),
                           (zlib.compress(b"\xff\xfe"), payload.FORMAT)):
            with self.assertRaises(payload.PayloadError):
                payload.unpack(blob, form)


class DisplaySettingTests(unittest.TestCase):
    def make(self, **extra):
        return linkstore.LinkSettings("6f6f1f0e-0000-4000-8000-000000000003", "EPSG:32635", (0.0, 0.0, 0.0), 1.0, "Meters", 0.001, **extra)

    def test_defaults_let_older_links_load(self):
        self.assertEqual((self.make().proxy_mode, self.make().quality), ("surface", "standard"))

    def test_unknown_values_from_a_file_are_refused(self):
        for extra in ({"proxy_mode": "hologram"}, {"quality": "ultra"}):
            with self.assertRaises(ValueError):
                self.make(**extra)


if __name__ == "__main__":
    unittest.main()
