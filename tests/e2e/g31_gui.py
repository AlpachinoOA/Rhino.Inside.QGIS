"""The Settings tab offers a newer release: a green button appears, with no network used by the test.

Run through spikes/m1_run_cycles.py with suite g31 and a NEW profile folder.
"""
import os

exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())


def settings_tab_offers_an_update():
    from rhino_inside_qgis.app import updater
    from rhino_inside_qgis.core import updates

    tab = plugin().dock.settings_tab
    expect(hasattr(tab, "update_button"), "the Settings tab has no update button")
    expect(not tab.update_button.isVisibleTo(tab), "the button shows before anything is found")
    expect(tab.auto_updates.isChecked(), "the daily check should be on by default")
    release = updates.Release("9.9.9", "", "RhinoInsideQGIS-Setup-9.9.9.exe",
                              "https://github.com/AlpachinoOA/Rhino.Inside.QGIS/releases/download/v9.9.9/RhinoInsideQGIS-Setup-9.9.9.exe",
                              "0" * 64, 1234, "A better version\nmore lines")
    waited = 0.0
    while tab._busy and waited < 30:  # the automatic look, if it is still under way
        wait(0.3)
        waited += 0.3
    original = updater.check
    updater.check = lambda current, *a, **k: release
    try:
        tab.check_now(True)
        waited = 0.0
        while not tab.update_button.isVisibleTo(tab) and waited < 10:
            wait(0.3)
            waited += 0.3
    finally:
        updater.check = original
    expect(tab.update_button.isVisibleTo(tab) and "9.9.9" in tab.update_button.text(),
           f"{tab.update_button.text()} busy={tab._busy} release={tab._release} checker={plugin().update_checker().release} "
           f"running={plugin().update_checker().running} status={tab.update_status.text()} jobs={len(tab._jobs)}")
    expect("A better version" in tab.update_status.text(), tab.update_status.text())
    # a version that is not newer shows nothing
    other = updates.parse_release({"tag_name": "v0.0.1", "assets": []}, plugin().plugin_version())
    expect(other is None)
    # the daily check can be switched off and the choice is kept
    tab.auto_updates.setChecked(False)
    expect(not plugin()._settings.check_updates())
    tab.auto_updates.setChecked(True)
    return {"version shown": tab.version_label.text()}


run([install_and_start, settings_tab_offers_an_update])
