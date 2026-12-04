"""Controller, state and preflight. Runs without QGIS or Rhino."""
import os
import tempfile
import unittest

from rhino_inside_qgis.app.controller import Controller, HostError
from rhino_inside_qgis.app.state import RhinoStatus
from rhino_inside_qgis.host import preflight


class FakeHost:
    def __init__(self, running=False, error=None, unsaved=()):
        self.running, self.error, self.unsaved = running, error, list(unsaved)
        self.starts = 0

    def is_running(self):
        return self.running

    def version(self):
        return "8.0"

    def start(self):
        self.starts += 1
        if self.error:
            raise self.error
        self.running = True

    def show_window(self):
        pass

    def open_grasshopper(self):
        raise RuntimeError("boom")

    def unsaved_work(self):
        return self.unsaved


class ControllerTests(unittest.TestCase):
    def test_start_publishes_starting_then_running(self):
        controller, seen = Controller(FakeHost()), []
        controller.subscribe(lambda state: seen.append(state.rhino))
        self.assertTrue(controller.start_rhino())
        self.assertEqual(seen, [RhinoStatus.NOT_STARTED, RhinoStatus.STARTING,
                                RhinoStatus.RUNNING, ])
        self.assertEqual(controller.state.rhino_text, "Running (8.0)")

    def test_two_views_see_the_same_state(self):
        controller, first, second = Controller(FakeHost()), [], []
        controller.subscribe(first.append)
        controller.subscribe(second.append)
        controller.start_rhino()
        self.assertEqual(first[-1], second[-1])

    def test_second_start_does_nothing(self):
        host = FakeHost()
        controller = Controller(host)
        controller.start_rhino()
        controller.start_rhino()
        self.assertEqual(host.starts, 1)

    def test_recoverable_failure_can_be_retried(self):
        host = FakeHost(error=HostError("E_RHINO_PATH", "missing", "choose a folder"))
        controller = Controller(host)
        self.assertFalse(controller.start_rhino())
        self.assertEqual(controller.state.rhino, RhinoStatus.FAILED)
        self.assertEqual(controller.state.issues[-1].code, "E_RHINO_PATH")
        host.error = None
        self.assertTrue(controller.start_rhino())
        self.assertEqual(controller.state.error_code, "")

    def test_unrecoverable_failure_requires_restart(self):
        host = FakeHost(error=HostError("E_RHINO_START", "x", restart_required=True))
        controller = Controller(host)
        controller.start_rhino()
        self.assertFalse(controller.state.can_start)
        controller.start_rhino()
        self.assertEqual(host.starts, 1)

    def test_unexpected_exception_is_contained(self):
        controller = Controller(FakeHost(error=ValueError("odd")))
        with self.assertLogs("rhino_inside_qgis", "ERROR"):
            self.assertFalse(controller.start_rhino())
        self.assertEqual(controller.state.error_code, "E_UNEXPECTED")

    def test_running_core_is_adopted(self):
        self.assertTrue(Controller(FakeHost(running=True)).state.is_running)

    def test_actions_report_instead_of_raising(self):
        controller = Controller(FakeHost())
        self.assertFalse(controller.show_rhino())
        controller.start_rhino()
        with self.assertLogs("rhino_inside_qgis", "ERROR"):
            self.assertFalse(controller.open_grasshopper())
        self.assertEqual(controller.state.issues[-1].code, "E_ACTION")

    def test_broken_listener_does_not_block_others(self):
        controller, seen = Controller(FakeHost()), []

        def broken(_state):
            raise RuntimeError("view bug")

        with self.assertLogs("rhino_inside_qgis", "ERROR"):
            controller.subscribe(broken)
            controller.subscribe(seen.append)
            controller.start_rhino()
        self.assertTrue(seen[-1].is_running)

    def test_unsubscribe(self):
        controller, seen = Controller(FakeHost()), []
        controller.subscribe(seen.append)()
        controller.start_rhino()
        self.assertEqual(len(seen), 1)

    def test_unsaved_work_only_while_running(self):
        controller = Controller(FakeHost(unsaved=["doc"]))
        self.assertEqual(controller.unsaved_work(), [])
        controller.start_rhino()
        self.assertEqual(controller.unsaved_work(), ["doc"])


class PreflightTests(unittest.TestCase):
    def test_explicit_path_wins_even_when_wrong(self):
        found = preflight.find_rhino_system(r"C:\nope", {}, lambda: r"C:\registry")
        self.assertEqual(found, os.path.normpath(r"C:\nope"))

    def test_order_environment_then_registry(self):
        self.assertTrue(preflight.find_rhino_system("", {"RQ_RHINO_SYSTEM": "env"}, lambda: "reg") == "env")
        self.assertEqual(preflight.find_rhino_system("", {}, lambda: "reg"), "reg")
        self.assertIsNone(preflight.find_rhino_system("", {}, lambda: None))

    def test_vendor_layouts_and_checks(self):
        with tempfile.TemporaryDirectory() as root:
            plugin = os.path.join(root, "plugin")
            self.assertIsNone(preflight.find_vendor(plugin))
            folder = os.path.join(plugin, "vendor", "rhinoinside")
            os.makedirs(folder)
            open(os.path.join(folder, preflight.RESOLVER_NAME), "w").close()
            vendor = preflight.find_vendor(plugin)
            self.assertEqual(vendor, os.path.join(plugin, "vendor"))
            open(os.path.join(root, "RhinoCommon.dll"), "w").close()
            checks = preflight.run_preflight(root, vendor, "win32", True, {}, python=(3, 12), rhino_version=(8, 32, 26160, 13001))
            preflight.require(checks)
            self.assertTrue(all(c.ok for c in checks))

    def test_other_python_and_old_rhino_are_refused_with_their_own_codes(self):
        with tempfile.TemporaryDirectory() as root:
            open(os.path.join(root, "RhinoCommon.dll"), "w").close()
            for kwargs, code in (({"python": (3, 9), "rhino_version": (8, 32, 0, 0)}, "E_PYTHON"),
                                 ({"python": (3, 12), "rhino_version": (8, 11, 0, 0)}, "E_RHINO_VERSION")):
                checks = preflight.run_preflight(root, "vendor", "win32", True, {}, **kwargs)
                with self.assertRaises(HostError) as raised:
                    preflight.require(checks)
                self.assertEqual(raised.exception.code, code)
            # a version that cannot be read is not a reason to refuse
            checks = preflight.run_preflight(root, "vendor", "win32", True, {}, python=(3, 12), rhino_version=None)
            self.assertTrue(all(c.ok for c in checks))

    def test_first_problem_is_raised_with_its_code(self):
        checks = preflight.run_preflight(None, None, "win32", True, {"clr": 1}, python=(3, 12))
        with self.assertRaises(HostError) as raised:
            preflight.require(checks)
        self.assertEqual(raised.exception.code, "E_RHINO_PATH")
        self.assertFalse(raised.exception.restart_required)


class ScriptFolderTests(unittest.TestCase):
    def test_definitions_are_listed_by_folder(self):
        from rhino_inside_qgis.host.grasshopper import library_file, scripts_in

        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "Massing"))
            for name in ("b.gh", "A.ghx", "notes.txt", os.path.join("Massing", "tower.gh")):
                open(os.path.join(root, name), "w").close()
            listed = [(parts, os.path.basename(path)) for parts, path in scripts_in(root)]
            self.assertEqual(listed, [((), "A.ghx"), ((), "b.gh"), (("Massing",), "tower.gh")])
            self.assertEqual(scripts_in(os.path.join(root, "missing")), [])
            self.assertIsNone(library_file(os.path.join(root, "plugin")))


if __name__ == "__main__":
    unittest.main()
