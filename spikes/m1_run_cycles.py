"""Run repeated QGIS desktop start / load Rhino / quit cycles with a throwaway profile.

Usage: python m1_run_cycles.py <cycles> <profile-dir> [m1|m2|m3|m4|m5|m6|m7|m8|m8plugin|m9|m10install|m10soak|g1..]

m3 installs the plugin ZIP from dist/ and needs a new profile folder per run.
"""
import datetime
import glob
import json
import os
import subprocess
import sys
import time

QGIS_ROOT = os.environ.get("RQ_QGIS_ROOT", r"C:\Program Files\QGIS 3.40.15")
SPIKES = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.path.join(SPIKES, "results")
TIMEOUT = int(os.environ.get("RQ_TIMEOUT", "480"))


def running(image):
    out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {image}"],
                         capture_output=True, text=True, errors="replace").stdout
    return image.lower() in out.lower()


def qgis_environment():
    """Capture the environment that the shipped QGIS launcher sets up."""
    command = f'call "{QGIS_ROOT}\\bin\\o4w_env.bat" >nul && set'
    out = subprocess.run(f'cmd /s /c "{command}"', capture_output=True, text=True,
                         errors="replace", check=True).stdout
    env = dict(line.split("=", 1) for line in out.splitlines() if "=" in line[1:])
    key = next(k for k in env if k.upper() == "PATH")
    env[key] = f"{QGIS_ROOT}\\apps\\qgis-ltr\\bin;{env[key]}"
    env["QGIS_PREFIX_PATH"] = f"{QGIS_ROOT}\\apps\\qgis-ltr".replace("\\", "/")
    env["QT_PLUGIN_PATH"] = f"{QGIS_ROOT}\\apps\\qgis-ltr\\qtplugins;{QGIS_ROOT}\\apps\\qt5\\plugins"
    env["GDAL_FILENAME_IS_UTF8"] = "YES"
    return env


def main(cycles, profile, suite="m1"):
    gap_suites = {f"g{n}": os.path.join("..", "tests", "e2e", f"g{n}_gui.py") for n in range(1, 40)}
    script = {**gap_suites, "m1": "m1_gui_cycle.py", "m2": "m2_ui.py",
              "m3": os.path.join("..", "tests", "e2e", "m3_gui.py"),
              "m4": os.path.join("..", "tests", "e2e", "m4_gui.py"),
              "m5": os.path.join("..", "tests", "e2e", "m5_gui.py"),
              "m6": os.path.join("..", "tests", "e2e", "m6_gui.py"),
              "m7": os.path.join("..", "tests", "e2e", "m7_gui.py"),
              "m8": os.path.join("..", "tests", "e2e", "m8_gui.py"),
              "m8plugin": os.path.join("..", "tests", "e2e", "m8_plugin_gui.py"),
              "m9": os.path.join("..", "tests", "e2e", "m9_gui.py"),
              "m10install": os.path.join("..", "tests", "e2e", "m10_install_gui.py"),
              "m10soak": os.path.join("..", "tests", "e2e", "m10_soak_gui.py")}[suite]
    archives = sorted(glob.glob(os.path.join(SPIKES, "..", "dist", "*.zip")), key=os.path.getmtime)
    if running("qgis-ltr-bin.exe") and not os.environ.get("RQ_PARALLEL"):  # tools/run_tests.py checks once, then runs several
        sys.exit("Close QGIS first.")
    os.makedirs(RESULTS, exist_ok=True)
    base = qgis_environment()
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    summary = []
    for number in range(1, cycles + 1):
        out = os.path.join(RESULTS, f"cycle-{stamp}-{suite}-{number:02d}.json")  # the suite is in the name: several run at once
        # each m3 cycle installs into its own empty profile
        folder = os.path.join(profile, f"{stamp}-{number:02d}") if suite in ("m3", "m4", "m5", "m6", "m7", "m8", "m8plugin", "m9", "m10install", "m10soak", *gap_suites) else profile
        env = dict(base, RQ_ZIP=os.path.abspath(archives[-1]) if archives else "",
                   RQ_REPO=os.path.dirname(SPIKES), RQ_NO_DIALOGS="1",
                   RQ_SPIKE=os.path.join(SPIKES, "m1_load.py"), RQ_CYCLE_OUT=out,
                   RQ_M2_AUTO="1" if suite == "m2" else "0",
                   RQ_BASEMAP="1" if number in (1, cycles) else "0")
        os.makedirs(folder, exist_ok=True)
        start = time.time()
        process = subprocess.Popen(
            [os.path.join(QGIS_ROOT, "bin", "qgis-ltr-bin.exe"), "--noversioncheck", "--nologo",
             "--profiles-path", folder, "--code", os.path.join(SPIKES, script)], env=env,
            cwd=folder)  # not the repository: Python must not import the package from the working folder
        hung = False
        try:
            process.wait(TIMEOUT)
        except subprocess.TimeoutExpired:
            hung = True
            process.kill()  # only ever the process this runner started
            process.wait()
        row = {"cycle": number, "seconds": round(time.time() - start, 1),
               "exit_code": process.returncode, "hung": hung}
        if os.path.exists(out):
            with open(out, encoding="utf-8") as handle:
                row.update(json.load(handle))
        row["ok"] = bool(not hung and row["exit_code"] == 0 and row.get("load_passed")
                         and row.get("quit_signal") and row.get("core_disposed"))
        summary.append(row)
        print({k: v for k, v in row.items() if k not in ("error", "steps")}, flush=True)
        for item in row.get("steps", []):
            if number == 1 or not item["ok"]:
                print("  ", item["name"], "OK" if item["ok"] else item.get("state"), item.get("seconds", ""), item.get("detail", ""),
                      item.get("error", "")[-900:])
        if row.get("error"):
            print(row["error"])
        if not row["ok"]:
            break  # investigate before launching more
    passed = sum(r["ok"] for r in summary)
    with open(os.path.join(RESULTS, f"summary-{suite}-{stamp}.json"), "w", encoding="utf-8") as handle:
        json.dump({"requested": cycles, "passed": passed, "cycles": summary}, handle, indent=2)
    for path in glob.glob(os.path.join(RESULTS, f"cycle-{stamp}-{suite}-*.json")):
        os.remove(path)  # contents are in the summary
    print(f"{passed}/{cycles} cycles passed; leftover QGIS: {running('qgis-ltr-bin.exe')}")


if __name__ == "__main__":
    main(int(sys.argv[1]), *sys.argv[2:4])
