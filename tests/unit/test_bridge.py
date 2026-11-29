"""The JSON bridge, diagnostics privacy, and progress with cancel."""
import json
import os
import tempfile
import unittest
import zipfile

from rhino_inside_qgis.app import diagnostics
from rhino_inside_qgis.app.bridge import Bridge
from rhino_inside_qgis.app.controller import Controller
from rhino_inside_qgis.core.model import Issue, Severity
from rhino_inside_qgis.core.reconcile import RHINO
from rhino_inside_qgis.core.session import CHUNK, SyncSession
from tests.fakes import FakeSide
from tests.unit.test_app import FakeHost


class BridgeHost:
    def __init__(self):
        self.calls = []

    def show_qgis(self):
        self.calls.append("show")

    def selected_uuids(self):
        return set()

    def selection(self):
        raise RuntimeError("no document")


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.controller = Controller(FakeHost())
        self.bridge = Bridge(self.controller, BridgeHost())

    def call(self, command, **args):
        return json.loads(self.bridge.handle(command, json.dumps(args) if args else ""))

    def test_state_is_plain_json(self):
        self.controller.start_rhino()
        self.controller.report(Issue(Severity.WARNING, "W_X", "Şişli İ", "fix it"))
        state = self.call("state")["state"]
        self.assertTrue(state["running"])
        self.assertEqual(state["issues"][0]["message"], "Şişli İ")
        self.assertEqual(self.call("hello")["protocol"], 1)

    def test_errors_come_back_as_data_never_as_exceptions(self):
        with self.assertLogs("rhino_inside_qgis", "ERROR"):
            for command, arguments in (("nonsense", ""), ("resolve", "{bad json"), ("selection", ""),
                                       ("_outcome", ""), ("live", '{"wrong": 1}')):
                reply = json.loads(self.bridge.handle(command, arguments))
                self.assertFalse(reply["ok"], command)
                self.assertIn("error", reply)

    def test_actions_report_why_they_failed(self):
        reply = self.call("push")
        self.assertFalse(reply["ok"])
        self.assertIn("Rhino", reply["error"])

    def test_a_stale_conflict_choice_is_refused(self):
        self.assertIn("changed", self.call("resolve", index=0, choice="qgis", text="old")["error"])

    def test_diagnostics_hold_no_values_or_home_paths(self):
        self.controller.report(Issue(Severity.ERROR, "E_VALUE", "secret value 'TOPSECRET'", uuid="u1"))
        with tempfile.TemporaryDirectory() as folder:
            log = os.path.join(folder, "plugin.log")
            with open(log, "w", encoding="utf-8") as handle:
                handle.write(f"opened {os.path.expanduser('~')}\\project\\x.gpkg\n")
            path = diagnostics.export(os.path.join(folder, "d.zip"), self.controller, log, {"qgis": "3.40"})
            with zipfile.ZipFile(path) as archive:
                text = archive.read("summary.json").decode() + archive.read("plugin.log").decode()
        self.assertNotIn("TOPSECRET", text)
        self.assertNotIn(os.path.expanduser("~"), text)
        self.assertIn("E_VALUE", text)


class ProgressTests(unittest.TestCase):
    def test_large_batches_report_progress_and_can_be_cancelled_safely(self):
        q, r = FakeSide(), FakeSide()
        for index in range(CHUNK * 3 + 7):
            q.put(f"u{index:05}")
        session = SyncSession(q, r, {})
        seen = []

        def stop_after_first(done, total):
            seen.append((done, total))
            return len(seen) < 2

        result = session.sync((RHINO,), progress=stop_after_first)
        self.assertTrue(result.cancelled)
        self.assertEqual((result.applied, len(r.objects)), (CHUNK, CHUNK))
        self.assertEqual(seen, [(0, CHUNK * 3 + 7), (CHUNK, CHUNK * 3 + 7)])
        self.assertEqual(r.apply_calls, 1, "progress must not split the work into repeated passes")
        again = session.sync((RHINO,))
        self.assertEqual((again.applied, len(r.objects)), (CHUNK * 2 + 7, CHUNK * 3 + 7))
        self.assertTrue(session.preview().is_empty, "cancelling must leave a consistent link")


if __name__ == "__main__":
    unittest.main()
