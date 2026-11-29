"""The copy installed by the setup .exe works in QGIS (M11). The test profile is a
throwaway one: the setup is pointed at it, never at the user's own profiles.

Build the installer first (python tools/build_installer.py), then run through
spikes/m1_run_cycles.py with suite g12 and a NEW profile folder.
"""
import os
import subprocess

exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())

SETUP = os.path.join(REPO, "dist", "RhinoInsideQGIS-Setup-0.2.0.exe")


def profile_folder():
    return os.path.normpath(QgsApplication.qgisSettingsDirPath())


def setup_runs_into_this_throwaway_profile():
    expect(os.path.isfile(SETUP), "build the installer first")
    folder = profile_folder()
    expect("scratchpad" in folder.lower() or "temp" in folder.lower(), f"not a throwaway profile: {folder}")
    log = os.path.join(WORK, f"setup-{time.time_ns()}.log")
    program = os.path.join(os.path.dirname(folder), "setup-program")
    menu = os.path.join(os.path.dirname(folder), "setup-menu")
    code = subprocess.run(
        [SETUP, "/silent", f"/profiles-root={os.path.dirname(folder)}", f"/profiles={os.path.basename(folder)}",
         f"/install-dir={program}", f"/start-menu={menu}", "/no-registry", "/no-rhino",  # never the user's Rhino
         "/no-enable", "/ignore-running", f"/log={log}"], timeout=90).returncode
    text = open(log, encoding="utf-8-sig").read() if os.path.exists(log) else ""
    expect(code == 0, f"setup returned {code}: {text}")
    ctx["installed"] = os.path.join(folder, "python", "plugins", NAME)
    expect(os.path.isfile(os.path.join(ctx["installed"], "metadata.txt")), "nothing installed")
    return text


def qgis_loads_the_installed_plugin():
    qgis.utils.updateAvailablePlugins()
    expect(NAME in qgis.utils.available_plugins, "QGIS does not list the plugin")
    expect(qgis.utils.loadPlugin(NAME) and qgis.utils.startPlugin(NAME), "the plugin did not start")
    loaded = os.path.normcase(os.path.dirname(sys.modules[NAME].__file__))
    expect(loaded == os.path.normcase(ctx["installed"]), f"loaded from {loaded}")
    QgsProject.instance().setCrs(QgsCoordinateReferenceSystem("EPSG:32635"))


def rhino_grasshopper_and_a_sync_work():
    import Rhino.Geometry as rg  # noqa: F401  (available only after start)


def start_and_sync():
    expect(control().start_rhino(), str(control().state))
    import Rhino
    import Rhino.Geometry as rg

    doc().ModelUnitSystem = Rhino.UnitSystem.Meters
    new_link("installed", rhino_layers=("point",))
    doc().Objects.Add(rg.Point(rg.Point3d(1, 2, 3)), attributes_on("QGIS::rhino_points", name="from setup"))
    result = transfer("pull", True)
    commit_all()
    expect(not problems(result), str(problems(result)))
    found = next(layer("rhino_points").getFeatures())
    vertex = found.geometry().vertexAt(0)
    expect((vertex.x(), vertex.y(), vertex.z()) == (500001.0, 4500002.0, 3.0), f"{vertex.x()} {vertex.y()}")
    settled("installed copy")
    expect(control().open_grasshopper(), str(control().state.issues[-2:]))
    wait(3.0)
    from rhino_inside_qgis.host import grasshopper

    expect(grasshopper.components_loaded(), "the installed Grasshopper components did not load")
    import Grasshopper
    from System import Guid

    for number in ("01", "0f", "10", "11", "17", "18"):
        proxy = Grasshopper.Instances.ComponentServer.EmitObjectProxy(Guid(f"5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b{number}"))
        expect(proxy is not None, f"component {number} missing")


run([setup_runs_into_this_throwaway_profile, qgis_loads_the_installed_plugin, start_and_sync])
