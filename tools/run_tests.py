"""Runs the automated checks, the slow ones side by side.

    python tools/run_tests.py            unit tests, installer test, then the quick QGIS and Rhino suites
    python tools/run_tests.py --all      every suite (about 25 minutes one after another)
    python tools/run_tests.py g1 g29     only these suites
    --jobs N                             how many QGIS and Rhino pairs at once (default 3)

Each suite starts its own QGIS with its own new profile and its own Rhino, so they do not touch each
other; they do open windows, so leave the computer alone while it runs. Build first
(`python tools/build_zip.py`): the suites install the ZIP from dist/.
"""
import argparse
import concurrent.futures
import os
import pathlib
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
# one of each kind of thing: links, exact positions, the close of a window, compact mode, keys, heights, arcs, updates
# the window-close test opens Rhino's panel and hangs when other Rhinos start beside it: it runs alone, last
ALONE = {"g14"}
QUICK = ["g1", "g3", "g14", "g26", "g29", "g30", "g31", "g32", "g33", "g34", "g35", "g36", "g37"]
EVERYTHING = ([f"g{n}" for n in (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 17, 18, 19, 20, 21, 22, 23, 24, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36)]
              + ["m3", "m4", "m5", "m6", "m7", "m8", "m9"])


def run(command, label):
    began = time.time()
    done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return label, done.returncode == 0, time.time() - began, (done.stdout + done.stderr)[-1500:]


def suite(name, profiles):
    profile = pathlib.Path(profiles) / name
    environment = dict(os.environ, RQ_TIMEOUT=os.environ.get("RQ_TIMEOUT", "300"), PYTHONIOENCODING="utf-8", RQ_PARALLEL="1")
    command = [sys.executable, "spikes/m1_run_cycles.py", "1", str(profile), name]
    began = time.time()
    done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          env=environment, timeout=900)
    text = done.stdout + done.stderr
    return name, "1/1 cycles passed" in text, time.time() - began, text[-1500:]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("suites", nargs="*")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--jobs", type=int, default=3)
    arguments = parser.parse_args()
    chosen = arguments.suites or (EVERYTHING if arguments.all else QUICK)
    open_now = subprocess.run(["tasklist"], capture_output=True, text=True, errors="replace").stdout.lower()
    if "qgis" in open_now or "rhino.exe" in open_now:
        sys.exit("Close QGIS and Rhino first: the suites open their own and must not meet yours.")
    failures, began = [], time.time()
    for label, command in (("unit tests", [sys.executable, "-m", "unittest", "discover", "-s", "tests/unit", "-t", "."]),
                           ("installer", [sys.executable, "tests/installer/test_setup.py", tempfile.mkdtemp(prefix="rq-setup-")])):
        if arguments.suites:
            break
        name, ok, seconds, text = run(command, label)
        print(f"{'PASS' if ok else 'FAIL'} {name} ({seconds:.0f} s)", flush=True)
        if not ok:
            failures.append(name)
            print(text.encode("ascii", "replace").decode())
    profiles = tempfile.mkdtemp(prefix="rq-profiles-")
    together = [n for n in chosen if n not in ALONE]
    alone = [n for n in chosen if n in ALONE]
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, arguments.jobs)) as pool:
        results = list(pool.map(lambda n: suite(n, profiles), together))
    results += [suite(n, profiles) for n in alone]
    if True:
        for name, ok, seconds, text in results:
            print(f"{'PASS' if ok else 'FAIL'} {name} ({seconds:.0f} s)", flush=True)
            if not ok:
                failures.append(name)
                print(text.encode("ascii", "replace").decode())
    print(f"{len(failures)} failed, {time.time() - began:.0f} s in all")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
