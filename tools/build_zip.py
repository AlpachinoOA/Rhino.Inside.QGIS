"""Build the installable plugin ZIP: python tools/build_zip.py

Bundles the pinned packages from vendor/site (see tools/requirements.txt).
"""
import configparser
import pathlib
import sys
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "rhino_inside_qgis"
VENDOR = ROOT / "vendor" / "site"
SKIP_FOLDERS = {"__pycache__", "bin"}
# pip notes where each package was installed from, which is a folder on the build machine
SKIP_FILES = {"direct_url.json"}


def files(folder):
    for path in sorted(folder.rglob("*")):
        relative = path.relative_to(folder)
        if path.is_file() and path.name not in SKIP_FILES and path.suffix != ".pdb" and not SKIP_FOLDERS & set(relative.parts):
            yield path, relative


def main():
    if not (VENDOR / "rhinoinside").is_dir():
        sys.exit("vendor/site is missing; install the pinned requirements first.")
    metadata = configparser.ConfigParser()
    metadata.read(PACKAGE / "metadata.txt", encoding="utf-8")
    version = metadata["general"]["version"]  # the single version source
    target = ROOT / "dist" / f"rhino_inside_qgis-{version}.zip"
    target.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path, relative in files(PACKAGE):
            if relative.parts[0] != "vendor":
                archive.write(path, pathlib.Path(PACKAGE.name) / relative)
        for path, relative in files(VENDOR):
            archive.write(path, pathlib.Path(PACKAGE.name) / "vendor" / relative)
        archive.write(ROOT / "THIRD_PARTY_NOTICES.md", f"{PACKAGE.name}/THIRD_PARTY_NOTICES.md")
        library = ROOT / "dotnet" / "bin" / "RhinoQgis.GH.gha"
        if library.is_file():
            archive.write(library, f"{PACKAGE.name}/grasshopper/{library.name}")
        for path, relative in files(ROOT / "licenses"):  # texts missing from some wheels
            archive.write(path, pathlib.Path(PACKAGE.name) / "licenses" / relative)
        for path, relative in files(ROOT / "examples"):
            archive.write(path, pathlib.Path(PACKAGE.name) / "examples" / relative)
        rhp = ROOT / "dotnet" / "bin" / "RhinoQgis.Rhino.rhp"
        if rhp.is_file():  # only our own assembly: Rhino's are never shipped
            archive.write(rhp, f"{PACKAGE.name}/rhino/{rhp.name}")
            for extra in ("RhinoQgis.Rhino.deps.json", "RhinoQgis.Rhino.runtimeconfig.json"):
                if (rhp.parent / extra).is_file():
                    archive.write(rhp.parent / extra, f"{PACKAGE.name}/rhino/{extra}")
    print(f"dist/{target.name} ({target.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
