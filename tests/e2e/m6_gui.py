"""M6 end-to-end: attributes and the attribute list with real layers and Rhino objects.

Run through spikes/m1_run_cycles.py with suite m6 and a NEW profile folder.
"""
import json
import os
import sqlite3
import sys
import time
import traceback
from contextlib import closing

from qgis.core import (NULL, QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsField, QgsGeometry,
                       QgsProject, QgsVectorLayer)
from qgis.PyQt.QtCore import QTimer, QVariant
from qgis.PyQt.QtWidgets import QMessageBox
from qgis.utils import iface
import qgis.utils

NAME = "rhino_inside_qgis"
OUT = os.environ["RQ_CYCLE_OUT"]
ZIP = os.environ["RQ_ZIP"]
WORK = os.path.dirname(OUT)
ORIGIN = (500000.0, 4500000.0, 0.0)
LONG = "uzun İ " * 800
report = {"load_passed": False, "quit_signal": False, "core_disposed": None, "steps": []}
ctx = {}


def save():
    with open(OUT, "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, default=str, ensure_ascii=False)


def expect(condition, message="expectation failed"):
    if not condition:
        raise AssertionError(message)


def plugin():
    return qgis.utils.plugins[NAME]


def control():
    return plugin().controller


def link():
    return control().link


def tab():
    return plugin().dock.attributes_tab


def doc():
    import Rhino

    return Rhino.RhinoDoc.ActiveDoc


def layer(table="parcels"):
    return link().qgis.layers[table]


def feature(name, table="parcels"):
    found = [f for f in layer(table).getFeatures() if f["name"] == name]
    expect(len(found) == 1, f"{name}: {len(found)} features")
    return found[0]


def obj(name):
    import Rhino

    for item in doc().Objects.GetObjectList(Rhino.DocObjects.ObjectEnumeratorSettings()):
        if item.Attributes.GetUserString("rq_uuid") == ctx["uuid"][name]:
            return item
    raise AssertionError(f"no Rhino object for {name}")


def text(name, key):
    value = obj(name).Attributes.GetUserString(key)
    return None if value is None or value == "" else str(value)


def set_text(name, **values):
    set_keys(name, values)


def set_keys(name, values):
    target = obj(name)
    attributes = target.Attributes.Duplicate()
    for key, value in values.items():
        if value is None:
            attributes.DeleteUserString(key)
        else:
            attributes.SetUserString(key, value)
    expect(doc().Objects.ModifyAttributes(target, attributes, True), "modify failed")


def rhino_keys(name):
    strings = obj(name).Attributes.GetUserStrings()
    return {str(k): str(strings[k]) for k in strings.AllKeys if not str(k).startswith("rq_")}


def commit_all():
    for table, item in link().qgis.layers.items():
        if item.isEditable():
            expect(item.commitChanges(), f"{table}: {item.commitErrors()}")


def transfer(method):
    result = getattr(control(), method)(False)
    expect(result is not None, f"{method} failed: {control().state.issues[-3:]}")
    return result


def codes(result):
    return {i.code for i in result.issues}


def settled(note=""):
    plan = control().preview()
    expect(plan is not None and plan.is_empty,
           f"{note} not settled: {plan.counts() if plan else control().state.issues[-3:]} "
           f"{[(c.kind, c.key) for c in plan.conflicts] if plan else ''} "
           f"{[dict(a.operation.attribute_changes) for a in plan.actions][:5] if plan else ''}")


def reopen():
    control().close_link()
    expect(control().open_link(ctx["path"]), str(control().state.issues[-3:]))


def row(key, table="parcels"):
    found = [r for r in control().attribute_rows() if r.key == key and r.table == table]
    expect(len(found) == 1, f"row {key}: {len(found)}")
    return found[0]


def apply(action, key=None, table="parcels", answer=QMessageBox.Yes, **args):
    """Through the QGIS tab, answering its dialogs."""
    if key is not None:
        args["attr_id"] = row(key, table).attr_id
    asked, warned = [], []
    question, warning = QMessageBox.question, QMessageBox.warning
    QMessageBox.question = staticmethod(lambda *a, **k: asked.append(a[2]) or answer)
    QMessageBox.warning = staticmethod(lambda *a, **k: warned.append(a[2]) or QMessageBox.Ok)
    try:
        done = tab().run(action, **args)
    finally:
        QMessageBox.question, QMessageBox.warning = question, warning
    return done, asked, warned


def must(action, key=None, **args):
    done, _, warned = apply(action, key, **args)
    expect(done, f"{action} {key}: {warned} {control().state.issues[-2:]}")


# ---- steps ------------------------------------------------------------------

def install_start_and_link():
    from pyplugin_installer import instance

    instance().installFromZipFile(ZIP)
    QgsProject.instance().setCrs(QgsCoordinateReferenceSystem("EPSG:32635"))
    expect(control().start_rhino(), str(control().state))
    source = QgsVectorLayer("Polygon?crs=EPSG:32635&field=name:string&field=height:double&field=count:integer",
                            "parcels", "memory")
    rows = []
    for index, name in enumerate(("alpha", "beta")):
        new = QgsFeature(source.fields())
        x = 500000 + index * 50
        new.setGeometry(QgsGeometry.fromWkt(
            f"Polygon (({x} 4500000, {x + 10} 4500000, {x + 10} 4500010, {x} 4500000))"))
        new.setAttributes([name, 3.0, 2])
        rows.append(new)
    source.dataProvider().addFeatures(rows)
    QgsProject.instance().addMapLayer(source)
    ctx["path"] = os.path.join(WORK, f"attributes-{int(time.time())}.gpkg")
    expect(control().create_link(ctx["path"], QgsCoordinateReferenceSystem("EPSG:32635"), ORIGIN, [source], []),
           str(control().state.issues))
    expect(link().settings.new_keys == "ask", "default policy must be ask")
    transfer("push")
    commit_all()
    ctx["uuid"] = {f["name"]: str(f["rq_uuid"]) for f in layer().getFeatures()}
    listed = {r.key: (r.type, r.status, r.count) for r in control().attribute_rows()}
    expect(listed == {"name": ("text", "active", 2), "height": ("real", "active", 2),
                      "count": ("integer", "active", 2)}, str(listed))
    settled("after link")


def exact_text_survives_typed_fields():
    set_text("alpha", height="1.50", count="007")
    set_text("beta", count="abc")
    result = transfer("pull")
    expect("W_INVALID_VALUE" in codes(result) and "E_APPLY" not in codes(result), str(result.issues))
    commit_all()
    expect(feature("alpha")["height"] == 1.5 and feature("alpha")["count"] == 7, str(feature("alpha").attributes()))
    expect(feature("beta")["count"] == NULL, "invalid text must show as NULL")
    settled("after typed pull")
    reopen()
    settled("after reopen")
    # an unrelated edit must not rewrite the preserved text
    item = layer()
    item.startEditing()
    item.changeAttributeValue(feature("alpha").id(), item.fields().indexOf("name"), "alpha")
    item.changeAttributeValue(feature("beta").id(), item.fields().indexOf("height"), 4.0)
    transfer("push")
    commit_all()
    expect((text("alpha", "height"), text("alpha", "count"), text("beta", "count")) == ("1.50", "007", "abc"),
           str((rhino_keys("alpha"), rhino_keys("beta"))))
    expect(text("beta", "height") == "4")
    # editing the field takes over from the preserved text
    item.startEditing()
    item.changeAttributeValue(feature("alpha").id(), item.fields().indexOf("count"), 8)
    transfer("push")
    commit_all()
    expect(text("alpha", "count") == "8" and text("alpha", "height") == "1.50", str(rhino_keys("alpha")))
    settled("after QGIS typed edit")


def empty_and_cleared_values():
    item = layer()
    item.startEditing()
    item.changeAttributeValue(feature("alpha").id(), item.fields().indexOf("height"), NULL)
    transfer("push")
    commit_all()
    expect(text("alpha", "height") is None and "height" not in rhino_keys("alpha"), str(rhino_keys("alpha")))
    settled("after clearing")
    item.startEditing()
    item.changeAttributeValue(feature("alpha").id(), item.fields().indexOf("name"), "alpha")
    commit_all()
    settled("after no-op")
    set_text("alpha", height="1.50")
    transfer("pull")
    commit_all()


def new_rhino_keys_wait_without_losing_anything():
    new = {"usage": "konut", " padded ": "case twin", "fid": "reserved name", "a\\b": "hierarchy",
           "note": LONG, "formula": "=1+1", "floors": "3", "code": "0042"}
    set_keys("alpha", new)
    fields_before = [f.name() for f in layer().fields()]
    result = transfer("pull")
    expect("I_NEW_KEYS" in codes(result), str(result.issues))
    expect([f.name() for f in layer().fields()] == fields_before, "ask policy must not add fields")
    commit_all()
    settled("with pending keys")
    reopen()
    settled("pending keys after reopen")
    pending = {r.key: r for r in control().attribute_rows() if r.status == "pending"}
    expect(set(pending) == set(new), str(set(pending)))
    expect(pending["floors"].suggested == "integer" and pending["code"].suggested == "text",
           f"{pending['floors'].suggested} {pending['code'].suggested}")
    transfer("push")
    commit_all()
    expect(all(text("alpha", k) == v for k, v in new.items()), "a pending value changed in Rhino")
    ctx["new"] = new


def approve_pending_keys():
    must("approve", "floors", type="integer")
    asked = []
    question = QMessageBox.question
    QMessageBox.question = staticmethod(lambda *a, **k: asked.append(a[2]) or QMessageBox.Yes)
    try:
        tab().approve_all()
    finally:
        QMessageBox.question = question
    expect(asked, "approve all must ask")
    listed = {r.key: r for r in control().attribute_rows()}
    expect(all(r.status == "active" for r in listed.values()), str({k: r.status for k, r in listed.items()}))
    expect(listed["fid"].field != "fid", "a reserved name needs another field name")
    alpha = feature("alpha")
    expect(alpha[listed["floors"].field] == 3 and alpha[listed[" padded "].field] == "case twin")
    twin = control().attribute_preview("add", table="parcels", key="NAME")
    expect(twin.problems and "capitals" in twin.problems[0], str(twin.problems))
    done, _, warned = apply("rename", "usage", new_key="Floors")
    expect(not done and warned and "in use" in warned[0], str(warned))
    expect(alpha[listed["note"].field] == LONG and alpha[listed["a\\b"].field] == "hierarchy")
    expect(all(text("alpha", k) == v for k, v in ctx["new"].items()), "approval changed Rhino text")
    settled("after approval")
    reopen()
    settled("approval after reopen")
    return {"fields": {k: r.field for k, r in listed.items()}}


def new_qgis_field_waits_for_approval():
    item = layer()
    item.startEditing()
    item.addAttribute(QgsField("owner", QVariant.String))
    item.changeAttributeValue(feature("alpha").id(), item.fields().indexOf("owner"), "studio")
    commit_all()
    transfer("push")
    expect(row("owner").status == "pending" and text("alpha", "owner") is None, "pending field was sent")
    commit_all()
    must("approve", "owner", type="text")
    transfer("push")
    commit_all()
    expect(text("alpha", "owner") == "studio", str(rhino_keys("alpha")))
    settled("after owner")


def rename_everywhere():
    done, asked, _ = apply("rename", "usage", new_key="function", answer=QMessageBox.No)
    expect(not done and asked and text("alpha", "usage") == "konut", "declining must change nothing")
    must("rename", "usage", new_key="function")
    expect(text("alpha", "function") == "konut" and "usage" not in rhino_keys("alpha"), str(rhino_keys("alpha")))
    expect(layer().fields().indexOf("function") >= 0 and layer().fields().indexOf("usage") < 0)
    expect(feature("alpha")["function"] == "konut")
    settled("after rename")
    reopen()
    settled("rename after reopen")
    done, _, warned = apply("rename", "function", new_key="owner")
    expect(not done and "already in use" in warned[0], str(warned))
    expect(any(n.startswith(os.path.basename(ctx["path"]) + ".bak") for n in os.listdir(WORK)), "no backup")


def retype_never_truncates():
    done, _, warned = apply("retype", "count", type="int64")
    expect(not done and "'abc'" in warned[0], str(warned))
    expect(text("beta", "count") == "abc")
    must("retype", "height", type="text")
    expect(layer().fields().field("height").typeName().lower() in ("string", "text"),
           layer().fields().field("height").typeName())
    expect(feature("alpha")["height"] == "1.50" and text("alpha", "height") == "1.50",
           str(feature("alpha")["height"]))
    settled("after retype to text")
    must("retype", "height", type="real")
    expect(feature("alpha")["height"] == 1.5 and text("alpha", "height") == "1.50")
    settled("after retype to real")
    set_text("beta", count="5")
    transfer("pull")
    commit_all()
    must("retype", "count", type="int64")
    expect(feature("beta")["count"] == 5)
    settled("after retype to int64")


def ignore_and_resume():
    must("ignore", "owner", ignored=True)
    set_text("alpha", owner="changed in rhino")
    settled("ignored key")
    must("ignore", "owner", ignored=False)
    plan = control().preview()
    expect([(c.kind, c.key) for c in plan.conflicts] == [("attribute", "owner")] and not plan.actions,
           f"{plan.counts()} {plan.conflicts}")
    set_text("alpha", owner="studio")
    transfer("push")
    commit_all()
    settled("after resolving")


def delete_keep_or_remove():
    must("delete", "formula", keep_data=True)
    expect(row("formula").direction == "ignore" and text("alpha", "formula") == "=1+1")
    must("delete", "function", keep_data=False)
    expect("function" not in rhino_keys("alpha") and layer().fields().indexOf("function") < 0)
    expect(not [r for r in control().attribute_rows() if r.key == "function"])
    settled("after delete")
    reopen()
    settled("delete after reopen")


def typed_attributes_round_trip():
    samples = {"flag": ("bool", "true"), "built": ("date", "2026-11-28"),
               "stamp": ("datetime", "2026-11-28T13:45:10"), "meta": ("json", '{"a":[1,2]}'),
               "big": ("int64", "9000000000"), "loose": ("bool", "Yes")}
    for key, (kind, _) in samples.items():
        expect(control().attribute_apply("add", table="parcels", key=key, type=kind), str(control().state.issues[-2:]))
    set_keys("alpha", {key: value for key, (_, value) in samples.items()})
    result = transfer("pull")
    expect("W_INVALID_VALUE" not in codes(result), str(result.issues))
    commit_all()
    settled("typed after commit")
    reopen()
    settled("typed after reopen")
    transfer("push")
    commit_all()
    expect({k: text("alpha", k) for k in samples} == {k: v for k, (_, v) in samples.items()},
           str(rhino_keys("alpha")))
    item = layer()
    item.startEditing()
    item.changeAttributeValue(feature("alpha").id(), item.fields().indexOf("flag"), False)
    transfer("push")
    commit_all()
    expect(text("alpha", "flag") == "false", str(text("alpha", "flag")))
    settled("after bool edit")


def blocked_operations():
    item = layer()
    item.startEditing()
    item.changeAttributeValue(feature("alpha").id(), item.fields().indexOf("owner"), "unsaved")
    done, _, warned = apply("rename", "owner", new_key="client")
    expect(not done and "Save or discard" in warned[0], str(warned))
    item.rollBack()
    target = obj("alpha")
    expect(doc().Objects.Lock(target, True))
    done, _, warned = apply("rename", "owner", new_key="client")
    expect(not done and "locked" in warned[0], str(warned))
    expect(doc().Objects.Unlock(obj("alpha"), True))
    expect(text("alpha", "owner") == "studio")
    settled("after blocked operations")


def rollback_forgets_pending_entries():
    set_text("beta", rolled="yes")
    transfer("pull")
    expect(layer().isModified())
    expect(layer().rollBack())
    plan = control().preview()
    expect([a.target.value for a in plan.actions] == ["qgis"], str(plan.counts()))
    expect(text("beta", "rolled") == "yes")
    transfer("pull")
    commit_all()
    must("approve", "rolled", type="text")
    settled("after rollback and approve")


def field_removed_outside_the_plugin():
    item = layer()
    item.startEditing()
    item.deleteAttribute(item.fields().indexOf("rolled"))
    expect(item.commitChanges())
    result = transfer("push")
    expect("W_ORPHANED_ATTRIBUTE" in codes(result), str(codes(result)))
    expect(text("beta", "rolled") == "yes", "a removed field must not delete Rhino data")
    commit_all()
    expect(row("rolled").status == "orphaned")
    must("delete", "rolled", keep_data=False)
    settled("after orphan removal")


def export_csv():
    lists, values = os.path.join(WORK, "list.csv"), os.path.join(WORK, "values.csv")
    expect(control().export_attributes(lists) and control().export_attributes(values, values=True))
    raw = open(values, "rb").read()
    expect(raw.startswith(b"\xef\xbb\xbf"), "BOM")
    content = raw.decode("utf-8-sig")
    expect("case twin" in content and "uzun İ" in content and ",007" not in content)
    expect(",formula,=1+1" not in content, "formula not neutralised")
    return {"list_lines": len(open(lists, encoding="utf-8-sig").read().splitlines())}


def automatic_policy():
    index = tab().policy.findData("add")
    tab().policy.setCurrentIndex(index)
    tab().policy.activated.emit(index)
    expect(link().settings.new_keys == "add")
    reopen()
    expect(link().settings.new_keys == "add", "policy not saved")
    set_text("alpha", automatic="1")
    result = transfer("pull")
    expect("I_NEW_KEYS" not in codes(result))
    expect(feature("alpha")["automatic"] == "1")
    commit_all()
    settled("automatic")
    control().set_new_key_policy("ask")


def interfaces():
    from qgis.PyQt.QtCore import Qt

    tab().refresh()
    expect(tab().table.rowCount() == len(control().attribute_rows()), "table rows")
    tab().filter_edit.setText("heig")
    expect(tab().table.rowCount() == 1)
    tab().filter_edit.setText("")
    expect(all(button.isEnabled() for button in tab().buttons.values()))

    plugin().show_rhino_panel()
    panel = plugin().rhino_panel
    page = panel.selection_page
    doc().Objects.UnselectAll()
    obj("alpha").Select(True)
    obj("beta").Select(True)
    page.refresh()
    expect(page.info.Text.startswith("2 object") and ("height", None) in page.keys, f"{page.keys}")
    page.key.Text, page.value.Text = "panel key", "from rhino"
    page.set_value()
    expect(text("alpha", "panel key") == "from rhino" and text("beta", "panel key") == "from rhino")
    doc().Objects.UnselectAll()
    transfer("pull")
    commit_all()
    listing = panel.list_page
    listing.refresh()
    index = next(i for i, r in enumerate(listing.rows) if r.key == "panel key")
    listing.list.SelectedIndex = index
    listing._confirm = lambda *a, **k: True
    listing.approve()
    expect(row("panel key").status == "active" and feature("beta")["panel key"] == "from rhino")
    listing.refresh()
    listing.list.SelectedIndex = next(i for i, r in enumerate(listing.rows) if r.key == "panel key")
    listing.new_name.Text = "from panel"
    listing.rename()
    expect(text("beta", "from panel") == "from rhino" and feature("beta")["from panel"] == "from rhino")
    settled("after Rhino panel actions")


def older_link_is_upgraded():
    control().close_link()
    with closing(sqlite3.connect(ctx["path"])) as db, db:
        data = json.loads(db.execute("select settings from rq_link").fetchone()[0])
        for key in ("new_keys", "adopt_fields"):
            data.pop(key, None)
        db.execute("update rq_link set schema_version=1, settings=?", (json.dumps(data),))
        db.execute("drop table rq_schema")
    expect(control().open_link(ctx["path"]), str(control().state.issues[-3:]))
    expect(os.path.exists(ctx["path"] + ".v1.bak"), "no migration backup")
    rows = control().attribute_rows()
    expect(rows and all(r.status == "active" for r in rows), str([(r.key, r.status) for r in rows]))
    transfer("push")
    commit_all()
    expect(text("alpha", "owner") == "studio")
    return {"adopted": len(rows)}


STEPS = [install_start_and_link, exact_text_survives_typed_fields, empty_and_cleared_values,
         new_rhino_keys_wait_without_losing_anything, approve_pending_keys, new_qgis_field_waits_for_approval,
         rename_everywhere, retype_never_truncates, ignore_and_resume, delete_keep_or_remove,
         typed_attributes_round_trip, blocked_operations, rollback_forgets_pending_entries,
         field_removed_outside_the_plugin, export_csv, automatic_policy, interfaces, older_link_is_upgraded]


def run_step(index):
    if index >= len(STEPS):
        report["load_passed"] = len(report["steps"]) == len(STEPS) and all(s["ok"] for s in report["steps"])
        finish()
        return
    func = STEPS[index]
    entry = {"name": func.__name__.replace("_", " "), "ok": False, "state": "running"}
    report["steps"].append(entry)
    save()
    try:
        entry["detail"] = func()
        entry["ok"] = True
    except BaseException:
        entry["error"] = traceback.format_exc()
    entry["state"] = "done"
    save()
    QTimer.singleShot(500, lambda: run_step(index + 1 if entry["ok"] else len(STEPS)))


def finish():
    try:
        if "Rhino" in sys.modules:
            doc().Modified = False
        for item in QgsProject.instance().mapLayers().values():
            if isinstance(item, QgsVectorLayer) and item.isEditable():
                item.rollBack()
        if NAME in qgis.utils.plugins:
            control().close_link()
        QgsProject.instance().removeAllMapLayers()
        QgsProject.instance().setDirty(False)
    except Exception:
        report["cleanup_error"] = traceback.format_exc()

    def on_quit():
        report["quit_signal"] = True
        runtime = getattr(sys, "_rhino_inside_qgis_runtime", None)
        report["core_disposed"] = runtime is None or runtime.get("core") is None
        save()

    QgsApplication.instance().aboutToQuit.connect(on_quit)
    save()
    QTimer.singleShot(1500, iface.actionExit().trigger)


QTimer.singleShot(3000, lambda: run_step(0))
