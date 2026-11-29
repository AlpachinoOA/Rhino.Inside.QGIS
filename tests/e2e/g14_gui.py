"""Closing QGIS with its own close button while the link is live, as a user does:
nothing is closed or tidied up by the test first. The runner reports a crash through
the exit code. RQ_CLOSE_PANEL=0 leaves the Rhino panels closed.

Run through spikes/m1_run_cycles.py with suite g14 and a NEW profile folder.
"""
import faulthandler
import os

exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())

ctx["fault"] = open(os.path.join(REPO, "spikes", "fault.txt"), "w")
faulthandler.enable(file=ctx["fault"], all_threads=True)


def a_live_link_with_everything_open():
    install_and_start()
    import Rhino
    import Rhino.Geometry as rg

    new_link("close", rhino_layers=("point", "line", "polygon"))
    expect(control().set_auto_commit(True))
    import System
    from rhino_inside_qgis.rhino_panel_host import PANEL_GUID, PLUGIN_GUID

    if os.environ.get("RQ_CLOSE_PANEL", "1") == "1":  # the compiled panel, as RQPanel opens it
        plugin().panel_host.connect()
        expect(Rhino.PlugIns.PlugIn.LoadPlugIn(System.Guid(PLUGIN_GUID)), "the installed plug-in did not load")
        Rhino.UI.Panels.OpenPanel(System.Guid(PANEL_GUID))
        wait(2.0)
    expect(control().open_grasshopper(), str(control().state.issues[-2:]))
    expect(control().set_live(True, "both"), str(control().state.issues[-2:]))
    wait(1.0)
    doc().Objects.Add(rg.Box(rg.BoundingBox(rg.Point3d(0, 0, 0), rg.Point3d(4, 4, 4))).ToBrep(),
                      attributes_on("QGIS::rhino_polygons"))
    wait(3.0)
    expect(layer("rhino_polygons").featureCount() == 1, "the live link did not carry the box")
    plugin().controller.select_all = None
    layer("rhino_polygons").selectAll()
    wait(1.0)


def close_the_window():
    """The same event as the title-bar X."""
    from qgis.PyQt.QtCore import QTimer

    # the Rhino model stays unsaved: the user is asked, and answers "Discard"
    from qgis.PyQt.QtWidgets import QMessageBox
    from rhino_inside_qgis.host import exit_guard

    def discard(*_args, **_kwargs):
        report["asked_about_unsaved_work"] = True
        save()
        return QMessageBox.Discard

    exit_guard.QMessageBox.warning = discard
    QgsProject.instance().setDirty(False)

    def on_quit():
        report["quit_signal"] = True
        report["core_disposed"] = True
        report["load_passed"] = True
        save()

    QgsApplication.instance().aboutToQuit.connect(on_quit)
    faulthandler.dump_traceback_later(40, file=ctx["fault"])  # where it is if closing hangs
    QTimer.singleShot(500, iface.mainWindow().close)


def run_step(index):
    steps = [a_live_link_with_everything_open]
    entry = {"name": steps[0].__name__.replace("_", " "), "ok": False, "state": "running"}
    report["steps"].append(entry)
    save()
    try:
        steps[0]()
        entry["ok"] = True
        close_the_window()
    except BaseException:
        entry["error"] = traceback.format_exc()
        iface.actionExit().trigger()
    entry["state"] = "done"
    save()


QTimer.singleShot(3000, lambda: run_step(0))
