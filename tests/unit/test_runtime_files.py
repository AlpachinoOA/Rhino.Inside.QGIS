"""Staged copies of the binaries."""
import os
import tempfile
import unittest

from rhino_inside_qgis.host import runtime_files


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


class StagingTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.source = os.path.join(folder.name, "plugin", "vendor")
        self.root = os.path.join(folder.name, "runtime")
        write(os.path.join(self.source, "a", "one.dll"), "v1")
        write(os.path.join(self.source, "__pycache__", "x.pyc"), "noise")

    def test_same_content_is_reused_and_new_content_replaces_the_old_copy(self):
        first = runtime_files.stage(self.source, self.root)
        self.assertEqual(runtime_files.stage(self.source, self.root), first)
        self.assertFalse(os.path.exists(os.path.join(first, "__pycache__")))
        write(os.path.join(self.source, "a", "one.dll"), "v2")
        second = runtime_files.stage(self.source, self.root)
        self.assertNotEqual(first, second)
        self.assertEqual(os.listdir(self.root), [os.path.basename(second)])

    def test_a_copy_in_use_survives_pruning(self):
        first = runtime_files.stage(self.source, self.root)
        write(os.path.join(self.source, "a", "one.dll"), "v2")
        with open(os.path.join(first, "a", "one.dll"), "rb"):  # Windows refuses to move it
            second = runtime_files.stage(self.source, self.root)
        self.assertTrue(os.path.isfile(os.path.join(second, "a", "one.dll")))
        if os.name == "nt":
            self.assertTrue(os.path.isdir(first))

    def test_a_single_file_keeps_its_name(self):
        path = os.path.join(self.source, "a", "one.dll")
        self.assertEqual(os.path.basename(runtime_files.stage(path, self.root)), "one.dll")

    def test_stable_copies(self):
        runtime_files.stage_stable([os.path.join(self.source, "a", "one.dll"), "missing"], self.root)
        self.assertEqual(os.listdir(self.root), ["one.dll"])


if __name__ == "__main__":
    unittest.main()
