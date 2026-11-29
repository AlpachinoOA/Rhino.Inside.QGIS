"""Enforces the dependency rules of docs/02 and docs/11."""
import ast
import pathlib
import unittest

PACKAGE = pathlib.Path(__file__).resolve().parents[2] / "rhino_inside_qgis"
FORBIDDEN = {"qgis", "PyQt5", "PyQt6", "osgeo", "clr", "clr_loader", "pythonnet", "Rhino", "System", "Eto"}
HOST_LIBRARIES = {"clr", "Rhino", "System", "Eto", "Grasshopper"}
LAZY = {"ui_rhino", "rhino_adapter"}


def imports(path, top_level_only=False):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    nodes = tree.body if top_level_only else ast.walk(tree)
    for node in nodes:
        if isinstance(node, ast.Import):
            yield from (alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            yield node.module.split(".")[0]


class DependencyRules(unittest.TestCase):
    def test_core_and_app_are_host_free(self):
        for folder in ("core", "app"):
            for path in (PACKAGE / folder).rglob("*.py"):
                self.assertFalse(FORBIDDEN & set(imports(path)), f"{path} imports a host library")

    def test_core_does_not_depend_on_outer_layers(self):
        for path in (PACKAGE / "core").rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.ImportFrom):
                    self.assertLessEqual(node.level, 1, f"{path} reaches outside core")

    def test_rhino_is_never_imported_when_the_plugin_loads(self):
        for path in PACKAGE.rglob("*.py"):
            if LAZY & set(path.parts) or "vendor" in path.parts:
                continue  # imported only while Rhino runs
            self.assertFalse(HOST_LIBRARIES & set(imports(path, top_level_only=True)), str(path))
            for node in ast.parse(path.read_text(encoding="utf-8")).body:
                if isinstance(node, ast.ImportFrom):
                    names = (node.module or "").split(".") + [alias.name for alias in node.names]
                    self.assertFalse(LAZY & set(names), f"{path} loads a Rhino-only module at import time")


if __name__ == "__main__":
    unittest.main()
