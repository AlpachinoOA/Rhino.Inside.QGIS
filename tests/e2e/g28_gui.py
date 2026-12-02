"""After the plug-in is installed and registered: the Rhino panel and Grasshopper open without an error.

Run through spikes/m1_run_cycles.py with suite g28 and a NEW profile folder.
"""
import os
exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())

LOG = os.path.join(os.environ["TEMP"], "rq_probe.txt")


def note(text):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(text + "\n")


def probe():
    import Rhino
    import System
    from rhino_inside_qgis.rhino_panel_host import PANEL_GUID, PLUGIN_GUID

    open(LOG, "w").close()
    plugin().panel_host.connect()
    note("connected")
    note("LoadPlugIn " + str(Rhino.PlugIns.PlugIn.LoadPlugIn(System.Guid(PLUGIN_GUID))))
    try:
        note("OpenPanel start")
        Rhino.UI.Panels.OpenPanel(System.Guid(PANEL_GUID))
        note("OpenPanel done")
    except Exception as error:
        note("OpenPanel failed: " + repr(error)[:600])
    wait(2.0)
    try:
        note("open_grasshopper " + str(control().open_grasshopper()))
    except Exception as error:
        note("grasshopper failed: " + repr(error)[:600])
    wait(1.0)
    note("end")


run([install_and_start, probe])
