"""What is built and released must load on other computers: compiled for the oldest Rhino and
.NET we support, nothing of the build machine inside, no Rhino files shipped."""
import json
import pathlib
import re
import sys
import unittest
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
BIN = ROOT / "dotnet" / "bin"
sys.path.insert(0, str(ROOT / "vendor" / "site"))
try:
    import dnfile
except ImportError:  # pragma: no cover
    dnfile = None

OLDEST_RHINO = (8, 12)
RHINO_ASSEMBLIES = {"RhinoCommon", "Grasshopper", "GH_IO", "Rhino.UI"}
PLUGINS = ("RhinoQgis.Rhino.rhp", "RhinoQgis.GH.gha")


@unittest.skipUnless(dnfile and all((BIN / n).is_file() for n in PLUGINS), "plugins are not built")
class BuiltPlugins(unittest.TestCase):
    def test_compiled_against_the_oldest_supported_rhino(self):
        for name in PLUGINS:
            pe = dnfile.dnPE(str(BIN / name))
            used = {str(r.Name): (r.MajorVersion, r.MinorVersion) for r in pe.net.mdtables.AssemblyRef
                    if str(r.Name) in RHINO_ASSEMBLIES}
            self.assertTrue(used, name)
            for assembly, version in used.items():
                self.assertLessEqual(version, OLDEST_RHINO, f"{name} needs {assembly} {version}: Rhino {OLDEST_RHINO} would refuse it")

    def test_targets_net7_not_something_newer(self):
        for name in ("RhinoQgis.Rhino.runtimeconfig.json", "RhinoQgis.GH.runtimeconfig.json"):
            config = json.loads((BIN / name).read_text("utf-8"))
            self.assertEqual(config["runtimeOptions"]["tfm"], "net7.0", name)

    def test_nothing_of_the_build_machine_inside(self):
        for name in PLUGINS:
            data = (BIN / name).read_bytes()
            for needle in (rb"\Users" + b"\\", rb"C:\Users", "\\Users\\".encode("utf-16-le"), b"AppData"):
                self.assertNotIn(needle, data, f"{name} holds {needle!r}")


class ReleasedZip(unittest.TestCase):
    def test_no_rhino_files_and_no_local_paths(self):
        version = re.search(r"(?m)^version=(.+)$", (ROOT / "rhino_inside_qgis" / "metadata.txt").read_text("utf-8")).group(1).strip()
        zips = list((ROOT / "dist").glob(f"rhino_inside_qgis-{version}.zip"))
        if not zips:
            self.skipTest("no ZIP built")
        with zipfile.ZipFile(zips[0]) as archive:
            names = archive.namelist()
            lowered = [n.lower() for n in names]
            self.assertFalse([n for n in lowered if re.search(r"(^|/)(rhinocommon|grasshopper|gh_io|rhino\.ui|eto)\.dll$", n)], "Rhino files shipped")
            self.assertFalse([n for n in lowered if n.endswith((".3dm", ".gpkg", ".pdb"))])
            for n in names:
                if n.endswith((".json", ".txt", ".py", ".md", ".cfg")) and not n.endswith("/"):
                    text = archive.read(n).decode("utf-8", "ignore")
                    self.assertNotRegex(text, r"[A-Za-z]:\\Users\\", n)


if __name__ == "__main__":
    unittest.main()
