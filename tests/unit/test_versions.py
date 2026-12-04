"""One version number everywhere, and honest compatibility notes."""
import configparser
import pathlib
import re
import unittest

from rhino_inside_qgis.core import versions

ROOT = pathlib.Path(__file__).resolve().parents[2]


class VersionTests(unittest.TestCase):
    def test_every_component_carries_the_plugin_version(self):
        metadata = configparser.ConfigParser()
        metadata.read(ROOT / "rhino_inside_qgis" / "metadata.txt", encoding="utf-8")
        expected = metadata["general"]["version"]
        found = {str(path.name): re.search(r"<Version>(.*?)</Version>", path.read_text(encoding="utf-8")).group(1)
                 for path in (ROOT / "dotnet").glob("*/*.csproj")}
        common = (ROOT / "dotnet" / "RhinoQgis.GH" / "Common.cs").read_text(encoding="utf-8")
        found["QgisInfo"] = re.search(r'Version => "(.*?)"', common).group(1)
        self.assertEqual(len(found), 4)  # three projects and the Grasshopper version string
        self.assertEqual(set(found.values()), {expected}, found)

    def test_only_untested_versions_are_reported(self):
        self.assertEqual(versions.untested("3.40.15-Bratislava", "8.32.26160.13001"), [])
        self.assertEqual(len(versions.untested("3.44.0", "9.1.0")), 2)
        self.assertEqual(len(versions.untested("garbage")), 1)
        self.assertEqual(versions.untested(), [])


class LicenseTests(unittest.TestCase):
    def test_every_pinned_package_is_listed_and_has_a_license_text(self):
        pinned = re.findall(r"^([\w.-]+)==([\w.]+)",
                            (ROOT / "tools" / "requirements.txt").read_text(encoding="utf-8"), re.M)
        notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
        self.assertEqual(len(pinned), 7)
        for name, version in pinned:
            self.assertIn(f"| {name} ", notices)
            self.assertIn(f"| {version} |", notices)
            ours = ROOT / "licenses" / f"{name}-LICENSE.txt"
            wheel = ROOT / "vendor" / "site" / f"{name}-{version}.dist-info"
            if ours.is_file():
                self.assertIn("Permission is hereby granted", ours.read_text(encoding="utf-8"))
            elif wheel.is_dir():  # vendor/ is not committed, so absent on a fresh checkout
                self.assertTrue([p for p in wheel.rglob("*") if p.name.upper().startswith("LICENSE")
                                 and p.is_file()], f"no license text for {name}")


if __name__ == "__main__":
    unittest.main()
