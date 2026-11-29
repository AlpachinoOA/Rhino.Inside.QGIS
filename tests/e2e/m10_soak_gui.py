"""M10: long run of the live link, tracking process memory.

Repeats the M7 random-operation test on a fresh link each round, reusing its steps.
RQ_SOAK_MINUTES sets the duration (default 20).

Run through spikes/m1_run_cycles.py with suite m10soak and a NEW profile folder.
"""
import ctypes
import gc
import os
import time
from ctypes import wintypes

_source = open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "m7_gui.py"), encoding="utf-8").read()
exec(compile(_source[:_source.index("STEPS = [")], "m7_gui", "exec"))
_runner = _source[_source.index("def run_step(index):"):_source.index("QTimer.singleShot(3000, lambda: run_step(0))")]

MINUTES = float(os.environ.get("RQ_SOAK_MINUTES", "20"))


class _Counters(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
        (name, ctypes.c_size_t) for name in (
            "PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage",
            "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage",
            "PrivateUsage")]


def private_mb():
    counters = _Counters()
    counters.cb = ctypes.sizeof(counters)
    kernel = ctypes.windll.kernel32
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
    expect(kernel.K32GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb))
    return round(counters.PrivateUsage / 2**20)


def fresh_link():
    control().close_link()
    doc().Objects.UnselectAll()
    for obj in objects():
        doc().Objects.Delete(obj, True)
    for item in list(QgsProject.instance().mapLayers().values()):
        if item.isEditable():
            item.rollBack()
    QgsProject.instance().removeAllMapLayers()
    doc().ClearUndoRecords(True)
    source = QgsVectorLayer("Point?crs=EPSG:32635&field=name:string&field=height:integer", "trees", "memory")
    new = QgsFeature(source.fields())
    new.setGeometry(QgsGeometry.fromWkt("Point (500000 4500000)"))
    new.setAttributes(["seed", 1])
    source.dataProvider().addFeatures([new])
    QgsProject.instance().addMapLayer(source)
    ctx["path"] = os.path.join(WORK, f"soak-{time.time_ns()}.gpkg")
    expect(control().create_link(ctx["path"], QgsCoordinateReferenceSystem("EPSG:32635"), ORIGIN, [source],
                                 [], new_keys="add"), str(control().state.issues[-3:]))
    control().set_live(True)
    synced("round start")


def long_live_run():
    deadline = time.perf_counter() + MINUTES * 60
    started = time.perf_counter()
    rounds, total, samples = 0, 0, []
    while True:
        fresh_link()
        outcome = thousand_random_operations()
        rounds += 1
        total += outcome["operations"]
        gc.collect()
        samples.append(private_mb())
        report["steps"][-1]["progress"] = {"rounds": rounds, "operations": total, "private_mb": samples}
        save()
        if time.perf_counter() >= deadline:
            break
    return {"minutes": round((time.perf_counter() - started) / 60, 1), "rounds": rounds, "operations": total,
            "private_mb": samples}


STEPS = [install_start_and_link, long_live_run]
exec(compile(_runner, "m7_runner", "exec"))
QTimer.singleShot(3000, lambda: run_step(0))
