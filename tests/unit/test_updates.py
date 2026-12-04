"""Updates: only a newer, GitHub-hosted, checksummed setup program is ever offered or run."""
import hashlib
import http.server
import json
import os
import tempfile
import threading
import unittest
from unittest import mock

from rhino_inside_qgis.app import updater
from rhino_inside_qgis.core import updates

DATA = b"MZ" + b"setup program" * 1000
DIGEST = hashlib.sha256(DATA).hexdigest()


def payload(tag="v0.3.0", **changes):
    asset = {"name": "RhinoInsideQGIS-Setup-0.3.0.exe", "size": len(DATA), "digest": "sha256:" + DIGEST,
             "browser_download_url": "https://github.com/AlpachinoOA/Rhino.Inside.QGIS/releases/download/v0.3.0/RhinoInsideQGIS-Setup-0.3.0.exe"}
    asset.update(changes.pop("asset", {}))
    result = {"tag_name": tag, "draft": False, "prerelease": False, "html_url": "https://github.com/AlpachinoOA/Rhino.Inside.QGIS/releases/tag/v0.3.0",
              "body": "notes", "assets": [asset]}
    result.update(changes)
    return result


class Versions(unittest.TestCase):
    def test_order(self):
        self.assertTrue(updates.is_newer("v0.3.0", "0.2.1"))
        self.assertTrue(updates.is_newer("0.10.0", "0.9.9"))
        self.assertTrue(updates.is_newer("1.0", "0.9.9"))
        self.assertFalse(updates.is_newer("0.2.1", "0.2.1"))
        self.assertFalse(updates.is_newer("0.2.1.0", "0.2.1"))
        self.assertFalse(updates.is_newer("0.2.0", "0.2.1"))
        self.assertFalse(updates.is_newer("nightly", "0.2.1"))
        self.assertFalse(updates.is_newer("", "0.2.1"))


class Releases(unittest.TestCase):
    def test_a_good_newer_release_is_offered(self):
        release = updates.parse_release(payload(), "0.2.1")
        self.assertEqual((release.version, release.sha256, release.size), ("0.3.0", DIGEST, len(DATA)))

    def test_nothing_newer_nothing_offered(self):
        self.assertIsNone(updates.parse_release(payload(), "0.3.0"))
        self.assertIsNone(updates.parse_release(payload(), "0.4.0"))

    def test_drafts_and_prereleases_are_not_offered(self):
        self.assertIsNone(updates.parse_release(payload(draft=True), "0.2.1"))
        self.assertIsNone(updates.parse_release(payload(prerelease=True), "0.2.1"))

    def test_anything_unsafe_is_not_offered(self):
        host = "https://evil.example.com/RhinoInsideQGIS-Setup-0.3.0.exe"
        for bad in ({"browser_download_url": host},
                    {"browser_download_url": "http://github.com/x/RhinoInsideQGIS-Setup-0.3.0.exe"},
                    {"browser_download_url": "https://github.com.evil.example/RhinoInsideQGIS-Setup-0.3.0.exe"},
                    {"digest": None}, {"digest": "sha256:abc"}, {"digest": "md5:" + "a" * 32},
                    {"size": 0}, {"size": 10 ** 10}, {"size": "12"},
                    {"name": "other.exe"}, {"name": "RhinoInsideQGIS-Setup-0.2.9.exe"}):
            self.assertIsNone(updates.parse_release(payload(asset=bad), "0.2.1"), bad)
        for junk in (None, [], "x", {"tag_name": 5}, {"tag_name": "v0.3.0", "assets": "no"}):
            self.assertIsNone(updates.parse_release(junk, "0.2.1"))


class Downloads(unittest.TestCase):
    def serve(self, body):
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}/RhinoInsideQGIS-Setup-0.3.0.exe"

    def release(self, url, **changes):
        base = updates.parse_release(payload(), "0.2.1")
        return updates.Release(**{**base.__dict__, "url": url, **changes})

    def test_a_matching_file_is_kept(self):
        url = self.serve(DATA)
        with mock.patch.object(updates, "trusted_url", return_value=True), tempfile.TemporaryDirectory() as folder:
            path = updater.download(self.release(url), folder)
            self.assertEqual(open(path, "rb").read(), DATA)
            self.assertEqual(os.listdir(folder), ["RhinoInsideQGIS-Setup-0.3.0.exe"])

    def test_a_changed_file_is_refused_and_removed(self):
        url = self.serve(DATA[:-1] + b"!")
        with mock.patch.object(updates, "trusted_url", return_value=True), tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(updater.UpdateError):
                updater.download(self.release(url), folder)
            self.assertEqual(os.listdir(folder), [])

    def test_too_much_data_stops_the_download(self):
        url = self.serve(DATA * 2)
        with mock.patch.object(updates, "trusted_url", return_value=True), tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(updater.UpdateError):
                updater.download(self.release(url), folder)
            self.assertEqual(os.listdir(folder), [])

    def test_a_foreign_address_is_never_fetched(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch("urllib.request.urlopen") as opened:
            with self.assertRaises(updater.UpdateError):
                updater.download(self.release("https://evil.example.com/RhinoInsideQGIS-Setup-0.3.0.exe"), folder)
            opened.assert_not_called()

    def test_offline_means_no_news(self):
        self.assertIsNone(updater.check("0.2.1", "http://127.0.0.1:9/none", timeout=1))

    def test_the_checker_asks_once_a_day(self):
        clock = [1000.0]
        checker = updater.Checker("0.2.1", lambda: clock[0])
        self.assertTrue(checker.due())
        with mock.patch.object(updater, "check", return_value=None) as asked:
            checker.run()
            self.assertFalse(checker.due())
            clock[0] += 23 * 3600
            self.assertFalse(checker.due())
            clock[0] += 2 * 3600
            self.assertTrue(checker.due())
            asked.assert_called_once()


if __name__ == "__main__":
    unittest.main()
