"""A heavy real model: what it holds, and a new link made as the Rhino window does it,
with memory, time and progress written down as it goes, so that a crash leaves a trail.

RQ_MODEL names a .3dm that is COPIED into the run folder; the original is only read.
RQ_SKIP is a ';' separated list of words: Rhino layers containing one are left out.
Run through spikes/m1_run_cycles.py with suite g25 and a NEW profile folder.
"""
import ctypes
import faulthandler
import os
import shutil
from collections import Counter
from ctypes import wintypes

exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())

TRAIL = os.path.join(REPO, "spikes", "heavy-trail.txt")
_crash = open(os.path.join(REPO, "spikes", "heavy-crash.txt"), "w")
faulthandler.enable(file=_crash, all_threads=True)


class _Memory(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
        (n, ctypes.c_size_t) for n in ("peak", "working", "a", "b", "c", "d", "private", "peak_private")]


def memory_mb():
    data = _Memory()
    data.cb = ctypes.sizeof(data)
    kernel = ctypes.windll.kernel32
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    ctypes.windll.psapi.GetProcessMemoryInfo(wintypes.HANDLE(kernel.GetCurrentProcess()), ctypes.byref(data), data.cb)
    return data.working // (1024 * 1024)


def note(text):
    with open(TRAIL, "a", encoding="utf-8") as handle:
        handle.write(f"{time.strftime('%H:%M:%S')} {memory_mb():6d} MB  {text}\n")


def _close_notice(title, seconds=180):
    """Closes one of Rhino's notices in this process as soon as it shows."""
    import threading

    def watch():
        user32 = ctypes.windll.user32
        kind = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        end = time.time() + seconds
        while time.time() < end:
            def look(window, _):
                process = wintypes.DWORD()
                user32.GetWindowThreadProcessId(window, ctypes.byref(process))
                if process.value == os.getpid() and user32.IsWindowVisible(window):
                    text = ctypes.create_unicode_buffer(200)
                    user32.GetWindowTextW(window, text, 200)
                    if text.value == title:
                        user32.PostMessageW(wintypes.HWND(window), 0x0010, 0, 0)
                return True

            user32.EnumWindows(kind(look), 0)
            time.sleep(0.5)

    threading.Thread(target=watch, daemon=True).start()


def open_the_model():
    import Rhino

    if os.path.exists(TRAIL):
        os.remove(TRAIL)
    copy = os.path.join(WORK, f"heavy-{time.time_ns()}.3dm")
    shutil.copy2(os.environ["RQ_MODEL"], copy)
    note("opening")
    doc().Modified = False
    _close_notice("ModelBasepoint information")  # Rhino's own notice for this model stops the test
    began = time.perf_counter()
    Rhino.RhinoApp.RunScript(doc().RuntimeSerialNumber, f'_-Open "{copy}" _Enter', False)
    wait(5.0)
    note(f"opened in {time.perf_counter() - began:.0f}s: {len(objects())} objects")
    return {"units": str(doc().ModelUnitSystem), "objects": len(objects())}


def what_it_holds():
    kinds, layers, faces = Counter(), Counter(), Counter()
    biggest = []
    for obj in objects():
        geometry = obj.Geometry
        kind = geometry.GetType().Name
        kinds[kind] += 1
        layers[str(doc().Layers[obj.Attributes.LayerIndex].FullPath)] += 1
        size = 0
        if kind == "Brep":
            size = geometry.Faces.Count
        elif kind == "Mesh":
            size = geometry.Faces.Count
        faces[kind] += size
        biggest.append((size, kind, str(doc().Layers[obj.Attributes.LayerIndex].FullPath)))
    biggest.sort(reverse=True)
    found = {"kinds": dict(kinds), "faces": dict(faces), "layers": dict(layers.most_common(30)),
             "biggest": biggest[:8], "block definitions": doc().InstanceDefinitions.ActiveCount}
    for key, value in found.items():
        note(f"{key}: {value}")
    return found


def new_link_from_the_rhino_window():
    note("asking for the options")
    began = time.perf_counter()
    options = control().quick_link_options()
    note(f"options in {time.perf_counter() - began:.0f}s: {len(options['layers'])} layers, crs {options['crs']!r}")
    skip = [w.strip().lower() for w in os.environ.get("RQ_SKIP", "").split(";") if w.strip()]
    chosen = [l["path"] for l in options["layers"] if not any(w in l["path"].lower() for w in skip)]
    note(f"linking {len(chosen)} layers; left out {sorted(set(l['path'] for l in options['layers']) - set(chosen))}")
    original = control().progress
    last = {"at": 0.0}

    def progress(done, total):
        if time.perf_counter() - last["at"] > 2:
            last["at"] = time.perf_counter()
            note(f"writing {done}/{total}")
        return original(done, total)

    def step(label, done=0, total=0):
        if time.perf_counter() - last["at"] > 2 or not total:
            last["at"] = time.perf_counter()
            note(f"{label} {done}/{total}")
        return original.step(label, done, total)

    progress.step, progress.finish = step, original.finish
    control().progress = progress
    path = os.path.join(WORK, f"heavy-{time.time_ns()}.gpkg")
    import cProfile
    import io as _io
    import pstats

    profile = cProfile.Profile()
    began = time.perf_counter()
    profile.enable()
    ok = control().quick_link(path, options["crs"] or "EPSG:32635", options["origin"] if options["crs"] else
                              [500000, 4500000, 0], chosen, go_live=os.environ.get("RQ_LIVE", "1") == "1",
                              auto_save=True, compact=os.environ.get("RQ_COMPACT") == "1")
    profile.disable()
    note(f"quick link returned {ok} after {time.perf_counter() - began:.0f}s")
    text = _io.StringIO()
    stats = pstats.Stats(profile, stream=text)
    stats.strip_dirs().sort_stats("tottime").print_stats(18)
    stats.sort_stats("cumulative").print_stats(45)
    with open(os.path.join(REPO, "spikes", "profile.txt"), "w", encoding="utf-8") as handle:
        handle.write(text.getvalue())
    control().progress = original
    codes = Counter(i.code for i in control().state.issues)
    note(f"issues: {dict(codes)}")
    for issue in control().state.issues[:6]:
        note(issue.message[:300])
    expect(ok, str(control().state.issues[-3:]))
    if control().live.running:
        began = time.perf_counter()
        while not control().live.idle:
            expect(time.perf_counter() - began < 600, "the live link never settled")
            wait(0.5)
        note(f"live link settled after {time.perf_counter() - began:.0f}s")
    counts = {t: layer(t).featureCount() for t in link().qgis.layers}
    note(f"features {sum(counts.values())}; file {os.path.getsize(path) // (1024 * 1024)} MB")
    return {"features": sum(counts.values()), "issues": dict(codes), "gpkg MB": os.path.getsize(path) // 1048576}


def qgis_draws_it():
    note("drawing the map and waiting")
    iface.mapCanvas().zoomToFullExtent()
    wait(20.0)
    note("drawn")


def install():
    install_and_start()


run([install, open_the_model, what_it_holds, new_link_from_the_rhino_window, qgis_draws_it])
