"""M1 spike: load Rhino 8 headless in the QGIS Python process. Throwaway code.

QGIS Python console:
    import runpy; runpy.run_path(r"<repo>\\spikes\\m1_load.py", run_name="__main__")

Standalone pre-test (does NOT satisfy the M1 gate):
    python-qgis-ltr.bat <repo>\\spikes\\m1_load.py

Environment: RQ_RHINO_SYSTEM overrides the Rhino System folder.
Writes a JSON report to spikes/results/.
"""
import ctypes
import datetime
import json
import os
import platform
import sys
import threading
import time
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VENDOR = os.path.join(ROOT, "vendor", "site")
RHINO_SYSTEM = os.environ.get("RQ_RHINO_SYSTEM", r"C:\Program Files\Rhino 8\System")
RESOLVER = os.path.join(VENDOR, "rhinoinside", "Rhino.Inside_v8_net8.0.dll")

report = {"started": datetime.datetime.now().isoformat(timespec="seconds"),
          "python": platform.python_version(), "executable": sys.executable,
          "rhino_system": RHINO_SYSTEM, "steps": []}


def step(name, func):
    """Run one step, record the outcome, and stop the run on failure."""
    start = time.perf_counter()
    entry = {"name": name, "ok": False}
    report["steps"].append(entry)
    print(f"[m1] {name} ...", flush=True)
    try:
        entry["detail"] = func()
        entry["ok"] = True
    except BaseException:
        entry["error"] = traceback.format_exc()
        raise
    finally:
        entry["seconds"] = round(time.perf_counter() - start, 2)
        print(f"[m1] {name}: {'OK' if entry['ok'] else 'FAILED'} {entry.get('detail', '')}", flush=True)


def apartment_before_clr():
    # CoGetApartmentType: 0 STA, 1 MTA, 2 NA, 3 main STA
    kind, qualifier = ctypes.c_int(-1), ctypes.c_int(-1)
    hr = ctypes.windll.ole32.CoGetApartmentType(ctypes.byref(kind), ctypes.byref(qualifier))
    return {"hresult": hr, "type": kind.value,
            "python_main_thread": threading.current_thread() is threading.main_thread()}


def preflight():
    if sys.maxsize <= 2**32:
        raise RuntimeError("E_ARCH: 64-bit Python required")
    if not os.path.isfile(os.path.join(RHINO_SYSTEM, "RhinoCommon.dll")):
        raise RuntimeError(f"E_RHINO_PATH: RhinoCommon.dll not found in '{RHINO_SYSTEM}'")
    if not os.path.isfile(RESOLVER):
        raise RuntimeError(f"E_DEPENDENCY: resolver not found: {RESOLVER}")
    if "clr" in sys.modules:
        raise RuntimeError("E_CLR_LOADED: pythonnet already loaded; restart QGIS")
    if VENDOR not in sys.path:
        sys.path.insert(0, VENDOR)


def load_runtime():
    import clr_loader
    import pythonnet

    specs = [r for r in clr_loader.find_runtimes()
             if r.name == "Microsoft.WindowsDesktop.App" and r.version.startswith("8.")]
    if not specs:
        raise RuntimeError("E_DOTNET: .NET 8 Desktop Runtime not found")
    # numeric sort, so that 8.0.31 ranks above 8.0.4
    spec = max(specs, key=lambda r: tuple(int(p) for p in r.version.split("-")[0].split(".")))
    pythonnet.load(clr_loader.get_coreclr(runtime_spec=spec))
    import clr  # noqa: F401

    from System import Environment
    from System.Threading import Thread

    return {"dotnet": str(Environment.Version), "requested": spec.version,
            "apartment": str(Thread.CurrentThread.GetApartmentState())}


def load_rhinocommon():
    import clr

    clr.AddReference(RESOLVER)
    import RhinoInside

    RhinoInside.Resolver.Initialize(RHINO_SYSTEM)
    clr.AddReference("RhinoCommon")


def start_core():
    from Rhino.Runtime.InProcess import RhinoCore, WindowStyle
    from System import Array, String

    core = RhinoCore(Array[String](["/nosplash"]), WindowStyle.NoWindow)
    sys._rq_core = core  # survives re-running this script; one core per process
    from Rhino import RhinoApp

    return {"rhino": str(RhinoApp.Version)}


def geometry():
    import Rhino
    import Rhino.Geometry as rg

    doc = Rhino.RhinoDoc.CreateHeadless(None)
    try:
        box = rg.BoundingBox(rg.Point3d(0, 0, 0), rg.Point3d(10, 10, 10))
        mesh = rg.Mesh.CreateFromBox(box, 1, 1, 1)
        ids = {"line": doc.Objects.AddLine(rg.Point3d(0, 0, 0), rg.Point3d(10, 0, 0)),
               "brep": doc.Objects.AddBrep(rg.Box(box).ToBrep()),
               "subd": doc.Objects.AddSubD(rg.SubD.CreateFromMesh(mesh))}
        found = {}
        for name, object_id in ids.items():
            obj = doc.Objects.FindId(object_id)
            if obj is None or not obj.Geometry.IsValid:
                raise RuntimeError(f"E_GEOMETRY: {name} missing or invalid")
            found[name] = str(obj.Geometry.GetType().Name)
        return found
    finally:
        doc.Dispose()


def qgis_still_works():
    """Exercise PROJ, GDAL and SSL after .NET is loaded, to catch DLL clashes."""
    import ssl

    from osgeo import gdal, ogr, osr
    from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                           QgsPointXY, QgsProject)
    from qgis.PyQt.QtNetwork import QSslSocket

    transform = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4326"),
                                       QgsCoordinateReferenceSystem("EPSG:3857"), QgsProject.instance())
    x = transform.transform(QgsPointXY(29.0, 41.0)).x()
    if not 3_228_000 < x < 3_229_000:
        raise RuntimeError(f"E_PROJ: unexpected transform result {x}")
    source = osr.SpatialReference()
    source.ImportFromEPSG(32635)
    if ogr.CreateGeometryFromWkt("POINT (1 2)").Buffer(1).GetArea() <= 0:
        raise RuntimeError("E_GEOS: buffer failed")
    ssl.create_default_context()
    return {"gdal": gdal.__version__, "openssl": ssl.OPENSSL_VERSION,
            "qt_ssl": bool(QSslSocket.supportsSsl())}


def dispose():
    core = getattr(sys, "_rq_core", None)
    if core is not None:
        sys._rq_core = None
        core.Dispose()


def write_report():
    folder = os.path.join(ROOT, "spikes", "results")
    os.makedirs(folder, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    path = os.path.join(folder, f"m1-{stamp}.json")
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2)
    print(f"[m1] report: {path}", flush=True)


def main():
    from qgis.core import QgsApplication

    standalone = QgsApplication.instance() is None
    report["host"] = "standalone" if standalone else "qgis"
    app = None
    if standalone:
        app = QgsApplication([], False)
        app.initQgis()
    passed = False
    try:
        if getattr(sys, "_rq_core", None) is not None:
            print("[m1] Rhino is already running in this process; restart QGIS to test a cold start.")
            return None
        step("apartment (before .NET)", apartment_before_clr)
        step("preflight", preflight)
        step("load .NET 8", load_runtime)
        step("load RhinoCommon", load_rhinocommon)
        step("start RhinoCore (no window)", start_core)
        step("create line, Brep, SubD", geometry)
        step("QGIS libraries after load", qgis_still_works)
        if standalone:
            step("dispose RhinoCore", dispose)
        else:
            QgsApplication.instance().aboutToQuit.connect(dispose)
        passed = True
    except Exception:
        traceback.print_exc()
    finally:
        report["passed"] = passed
        if report["steps"]:
            write_report()
        if app is not None:
            app.exitQgis()
    print(f"[m1] {'PASSED' if passed else 'FAILED'} ({report['host']})", flush=True)
    return passed


if __name__ == "__main__":
    result = main()
    if report.get("host") == "standalone":
        sys.exit(0 if result else 1)
