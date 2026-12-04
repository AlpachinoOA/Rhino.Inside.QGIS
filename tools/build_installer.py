"""Build the Windows setup: python tools/build_installer.py

Packs the plugin ZIP and the Rhino package (a .yak holding the .rhp and .gha) into a
small .NET Framework program, compiled with the C# compiler that ships with Windows,
so nothing is downloaded. See docs/10-INSTALLER.md.
"""
import struct
import math
import configparser
import hashlib
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
FRAMEWORK = pathlib.Path(os.environ.get("SystemRoot", r"C:\Windows")) / "Microsoft.NET" / "Framework64" / "v4.0.30319"
TESTED_QGIS, TESTED_RHINO = "3.40.15", "8.32"
# the RhinoCommon release the plugins are compiled against (dotnet/*/*.csproj)
MINIMUM_RHINO = "8.12"
YAK = pathlib.Path(os.environ.get("ProgramW6432", r"C:\Program Files")) / "Rhino 8" / "System" / "Yak.exe"
# our own binaries only: Rhino's assemblies are never shipped
PACKAGE_FILES = ("RhinoQgis.Rhino.rhp", "RhinoQgis.Rhino.deps.json", "RhinoQgis.Rhino.runtimeconfig.json",
                 "RhinoQgis.GH.gha",
                 # map files in and out of Rhino with no QGIS (RQImportGis, RQExportGis): PROJ for conversions,
                 # SQLite for GeoPackage, and Microsoft's host for the mixed native/.NET PROJ assembly
                 "RhinoQgis.Gis.dll", "SharpProj.dll", "ijwhost.dll", "proj.db", "proj.ini", "Microsoft.Data.Sqlite.dll",
                 "SQLitePCLRaw.core.dll", "SQLitePCLRaw.batteries_v2.dll", "SQLitePCLRaw.provider.e_sqlite3.dll", "e_sqlite3.dll")


PACKAGE_FOLDER = "net7.0"


def lines(*items):
    return "".join(item + chr(10) for item in items)


def build_rhino_package(folder, version):
    """The Rhino plug-in and Grasshopper components as one Yak package, built offline
    by Rhino's own tool. Returns the .yak file."""
    stage = pathlib.Path(folder) / "yak"
    # Rhino on .NET Core reads the net7.0 folder. Rhino switched to .NET Framework in its settings
    # skips it: files loose in the package folder made it report "Error loading RhinoQgis.Rhino.rhp".
    (stage / PACKAGE_FOLDER).mkdir(parents=True)
    for name in PACKAGE_FILES:
        source = ROOT / "dotnet" / "bin" / name
        if not source.is_file():
            sys.exit(f"{source} is missing: build the projects in dotnet/ first.")
        shutil.copy2(source, stage / PACKAGE_FOLDER / name)
    (stage / "manifest.yml").write_text(lines(
        "name: rhino-inside-qgis", f"version: {version}", "authors:", "- Rhino.Inside.QGIS developers",
        "description: Rhino plug-in and Grasshopper components of the Rhino.Inside.QGIS live link (test build)",
        'url: ""'), encoding="utf-8")
    if not YAK.is_file():
        sys.exit(f"{YAK} is missing: Rhino 8 is needed to build its package.")
    done = subprocess.run([str(YAK), "build", "--platform", "win"], cwd=stage, capture_output=True,
                          encoding="utf-8", errors="replace")
    built = list(stage.glob("*.yak"))
    if done.returncode or len(built) != 1:
        sys.exit(f"Yak could not build the package: {done.stdout} {done.stderr}")
    return built[0]


def product_source(version, package_file):
    return lines(
        "using System.Reflection;",
        '[assembly: AssemblyTitle("Rhino.Inside.QGIS Setup")]',
        '[assembly: AssemblyProduct("Rhino.Inside.QGIS")]',
        f'[assembly: AssemblyVersion("{version}.0")]',
        f'[assembly: AssemblyFileVersion("{version}.0")]',
        "namespace RhinoQgisSetup",
        "{",
        "    internal static class Product",
        "    {",
        '        public const string Name = "Rhino.Inside.QGIS";',
        f'        public const string Version = "{version}";',
        f'        public const string TestedQgis = "{TESTED_QGIS}";',
        f'        public const string TestedRhino = "{TESTED_RHINO}";',
        f'        public const string MinimumRhino = "{MINIMUM_RHINO}";',
        f'        public const string PackageFile = "{package_file}";',
        "    }",
        "}")


def write_icon(path):
    """The setup program's icon (two linked rings on green), made here so that the
    repository holds no image file. A 48 x 48 uncompressed .ico image."""
    size = 48

    def cover(distance):  # smooth edge: how much of a pixel lies inside
        return max(0.0, min(1.0, 0.5 - distance))

    def blend(under, over, amount):
        return tuple(round(u + (o - u) * amount) for u, o in zip(under, over))

    rows = []
    for y in range(size):
        row = bytearray()
        for x in range(size):
            u, v = (x + 0.5) * 32 / size, (y + 0.5) * 32 / size
            disc = cover((math.hypot(u - 16, v - 16) - 15.7) * size / 32)
            colour = (88, 150, 50)
            for (cx, cy), ink in (((12.5, 16.5), (255, 255, 255)), ((19.5, 15.5), (240, 196, 84))):
                ring = cover((abs(math.hypot(u - cx, v - cy) - 6.5) - 1.5) * size / 32)
                colour = blend(colour, ink, ring)
            red, green, blue = colour
            row += bytes((blue, green, red, round(255 * disc)))
        rows.append(bytes(row))
    pixels = b"".join(reversed(rows))  # bitmaps run bottom up
    mask = bytes(((size + 31) // 32) * 4 * size)
    header = struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0, len(pixels), 0, 0, 0, 0)
    image = header + pixels + mask
    entry = struct.pack("<BBBBHHII", size, size, 0, 0, 1, 32, len(image), 22)
    path.write_bytes(struct.pack("<HHH", 0, 1, 1) + entry + image)


def main():
    if "--use-existing-zip" not in sys.argv:
        subprocess.run([sys.executable, str(ROOT / "tools" / "build_zip.py")], check=True)
    metadata = configparser.ConfigParser()
    metadata.read(ROOT / "rhino_inside_qgis" / "metadata.txt", encoding="utf-8")
    version = metadata["general"]["version"]  # the single version source
    package = ROOT / "dist" / f"rhino_inside_qgis-{version}.zip"
    target = ROOT / "dist" / f"RhinoInsideQGIS-Setup-{version}.exe"
    for required in ("grasshopper/RhinoQgis.GH.gha", "rhino/RhinoQgis.Rhino.rhp"):
        with zipfile.ZipFile(package) as archive:
            if f"rhino_inside_qgis/{required}" not in archive.namelist():
                sys.exit(f"The package lacks {required}: build the projects in dotnet/ first.")
    compiler = FRAMEWORK / "csc.exe"
    if not compiler.is_file():
        sys.exit(f"{compiler} is missing (.NET Framework 4.x).")
    with tempfile.TemporaryDirectory() as folder:
        yak = build_rhino_package(folder, version)
        print(f"Rhino package: {yak.name}")
        icon = pathlib.Path(folder) / "app.ico"
        write_icon(icon)
        product = pathlib.Path(folder) / "Product.cs"
        product.write_text(product_source(version, yak.name), encoding="utf-8")
        references = ["System.dll", "System.Core.dll", "System.Drawing.dll", "System.Windows.Forms.dll",
                      "System.IO.Compression.dll", "System.IO.Compression.FileSystem.dll"]
        command = [str(compiler), "/nologo", "/target:winexe", "/platform:anycpu", "/optimize+", "/utf8output",
                   f"/out:{target}", f"/win32manifest:{ROOT / 'installer' / 'app.manifest'}", f"/win32icon:{icon}",
                   f"/resource:{package},payload.zip", f"/resource:{yak},package.yak",
                   *(f"/reference:{r}" for r in references), str(ROOT / "installer" / "Setup.cs"), str(ROOT / "installer" / "Updates.cs"), str(product)]
        done = subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace")
        print(done.stdout.strip())
        if done.returncode:
            sys.exit(done.returncode)
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    print(f"dist/{target.name} ({target.stat().st_size // 1024} KB) sha256 {digest}")


if __name__ == "__main__":
    main()
