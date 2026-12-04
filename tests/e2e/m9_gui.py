"""M9 end-to-end: the Grasshopper components in hosted Grasshopper against real layers.

Definitions are built in code. The three example files in examples/ are written here
too, so they are known to open and solve.

Run through spikes/m1_run_cycles.py with suite m9 and a NEW profile folder.
"""
import json
import os
import sys
import time
import traceback

from qgis.core import QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QTimer
from qgis.utils import iface
import qgis.utils

NAME = "rhino_inside_qgis"
OUT = os.environ["RQ_CYCLE_OUT"]
ZIP = os.environ["RQ_ZIP"]
REPO = os.environ["RQ_REPO"]
WORK = os.path.dirname(OUT)
ORIGIN = (500000.0, 4500000.0, 0.0)
IDS = {name: f"5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b{number}" for name, number in (
    ("info", "01"), ("layers", "02"), ("query", "03"), ("identity", "04"), ("get", "05"), ("list", "06"),
    ("to_model", "07"), ("to_map", "08"), ("add", "09"), ("delete", "0a"), ("set", "0b"), ("define", "0c"),
    ("commit", "0d"), ("select", "0e"))}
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


def wait(seconds):
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        QgsApplication.processEvents()
        time.sleep(0.01)


def rhino_objects():
    import Rhino

    return list(Rhino.RhinoDoc.ActiveDoc.Objects.GetObjectList(Rhino.DocObjects.ObjectEnumeratorSettings()))


def layer(table):
    return link().qgis.layers[table]


def count(table):
    return layer(table).featureCount()


def features(table):
    return list(layer(table).getFeatures())


def commit_all():
    for item in link().qgis.layers.values():
        if item.isEditable():
            expect(item.commitChanges(), str(item.commitErrors()))


# ---- Grasshopper helpers -----------------------------------------------------

def concrete(value):
    """pythonnet wraps interface return values."""
    return getattr(value, "__implementation__", value)


def gh():
    import clr

    clr.AddReference("Grasshopper")
    import Grasshopper

    return Grasshopper


def definition():
    document = gh().Kernel.GH_Document()
    gh().Instances.DocumentServer.AddDocument(document)
    gh().Instances.ActiveCanvas.Document = document
    document.Enabled = True
    return document


BUILTIN = {"Extrude": "Surface", "Unit Z": "Vector", "Sphere": "Surface", "Volume": "Surface",
           "Multiplication": "Maths", "Construct Point": "Vector"}


def builtin(name):
    """Grasshopper's own component: plug-ins may offer others with the same name."""
    found = [p for p in gh().Instances.ComponentServer.ObjectProxies
             if str(p.Desc.Name) == name and str(p.Desc.Category) == BUILTIN[name] and not p.Obsolete]
    expect(len(found) >= 1, f"built-in component {name} not found")
    return found[0]


def decorate(document, item, x, y):
    from System.Drawing import PointF

    item.CreateAttributes()
    item.Attributes.Pivot = PointF(float(x), float(y))
    document.AddObject(item, False)
    return item


def note(document, text, x, y, width=330, height=170):
    from System.Drawing import Color, RectangleF

    panel = decorate(document, gh().Kernel.Special.GH_Panel(), x, y)
    panel.NickName = "Read me"
    panel.UserText = text
    panel.Properties.Multiline = True
    panel.Properties.Colour = Color.FromArgb(255, 214, 236, 214)
    panel.Attributes.Bounds = RectangleF(float(x), float(y), float(width), float(height))
    return panel


def slider(document, name, low, value, high, x, y):
    from System.Drawing import RectangleF

    item = decorate(document, gh().Kernel.Special.GH_NumberSlider(), x, y)
    item.NickName = name
    item.SetInitCode(f"{low} < {value} < {high}")
    item.Attributes.Bounds = RectangleF(float(x), float(y), 200.0, 20.0)
    return item


def toggle(document, name, x, y):
    item = decorate(document, gh().Kernel.Special.GH_BooleanToggle(), x, y)
    item.NickName = name
    item.Value = False
    return item


def text_panel(document, text, name, x, y, width=170):
    from System.Drawing import RectangleF

    panel = decorate(document, gh().Kernel.Special.GH_Panel(), x, y)
    panel.NickName = name
    panel.UserText = text
    panel.Attributes.Bounds = RectangleF(float(x), float(y), float(width), 40.0)
    return panel


def wire_panel(panel, component, index):
    inp(component, index).AddSource(panel)


def switch_on(opened):
    for obj in opened.Objects:
        item = concrete(obj)
        if item.GetType().Name == "GH_BooleanToggle":
            item.Value = True
            item.ExpireSolution(False)


def group(document, name, rgb, *items):
    from System.Drawing import Color

    box = gh().Kernel.Special.GH_Group()
    box.CreateAttributes()
    box.NickName = name
    box.Colour = Color.FromArgb(70, *rgb)
    for item in items:
        box.AddObject(item.InstanceGuid)
    document.AddObject(box, False)
    return box


def place(document, kind, x=0, y=0):
    from System import Guid
    from System.Drawing import PointF

    if kind in IDS:
        made = gh().Instances.ComponentServer.EmitObject(Guid(IDS[kind]))
    else:
        made = builtin(kind).CreateInstance()
    expect(made is not None, f"no component {kind}")
    item = concrete(made)
    item.CreateAttributes()
    item.Attributes.Pivot = PointF(float(x), float(y))
    document.AddObject(item, False)
    return item


def inp(component, index):
    return concrete(component.Params.Input[index])


def out(component, index):
    return concrete(component.Params.Output[index])


def goo(value):
    kinds = gh().Kernel.Types
    import Rhino.Geometry as rg

    if isinstance(value, bool):
        return kinds.GH_Boolean(value)
    if isinstance(value, int):
        return kinds.GH_Integer(value)
    if isinstance(value, float):
        return kinds.GH_Number(value)
    if isinstance(value, str):
        return kinds.GH_String(value)
    if isinstance(value, rg.Point3d):
        return kinds.GH_Point(value)
    if isinstance(value, rg.Curve):
        return kinds.GH_Curve(value)
    raise TypeError(type(value))


def give(component, index, *values):
    """Sets the stored values of an input; several values make a list."""
    from System import Object

    parameter = inp(component, index)
    parameter.PersistentData.Clear()
    for value in values:
        parameter.AddPersistentData(goo(value)) if hasattr(parameter, "AddPersistentData") \
            else parameter.PersistentData.Append(goo(value))
    parameter.ExpireSolution(False)
    component.ExpireSolution(False)


def wire(source, source_index, target, target_index):
    inp(target, target_index).AddSource(out(source, source_index))


def read(component, index):
    return [str(item) for item in out(component, index).VolatileData.AllData(True)]


def raw(component, index):
    return [item.ScriptVariable() for item in out(component, index).VolatileData.AllData(True)]


def messages(component):
    kinds = gh().Kernel.GH_RuntimeMessageLevel
    found = []
    for level in (kinds.Error, kinds.Warning):
        found += [str(m) for m in component.RuntimeMessages(level)]
    return found


def solve(document, seconds=1.2):
    """Solves, then lets scheduled follow-up solutions run."""
    document.NewSolution(False)
    wait(seconds)


def member(component, name):
    from System.Reflection import BindingFlags

    kind = component.GetType()
    while kind is not None:
        field = kind.GetField(name, BindingFlags.NonPublic | BindingFlags.Instance | BindingFlags.DeclaredOnly)
        if field is not None:
            return field, component
        kind = kind.BaseType
    raise AssertionError(f"no field {name}")


def get_field(component, name):
    field, target = member(component, name)
    return field.GetValue(target)


def set_field(component, name, value):
    field, target = member(component, name)
    field.SetValue(target, value)


def call_method(component, name):
    from System.Reflection import BindingFlags

    kind = component.GetType()
    flags = BindingFlags.NonPublic | BindingFlags.Public | BindingFlags.Instance
    method = next(m for m in kind.GetMethods(flags) if m.Name == name and not list(m.GetParameters()))
    method.Invoke(component, None)


def save_definition(document, path):
    writer = gh().Kernel.GH_DocumentIO(document)
    expect(writer.SaveQuiet(path), f"could not save {path}")


def close_definition(document):
    document.IsModified = False
    gh().Instances.DocumentServer.RemoveDocument(document)


def modified_all_saved():
    for document in gh().Instances.DocumentServer:
        document.IsModified = False


# ---- steps ------------------------------------------------------------------

def install_start_and_load_components():
    from pyplugin_installer import instance
    import glob

    instance().installFromZipFile(ZIP)
    QgsProject.instance().setCrs(QgsCoordinateReferenceSystem("EPSG:32635"))
    expect(control().start_rhino(), str(control().state))
    import Rhino

    Rhino.RhinoDoc.ActiveDoc.ModelUnitSystem = Rhino.UnitSystem.Meters
    expect(control().open_grasshopper(), str(control().state.issues))
    wait(3.0)
    from rhino_inside_qgis.host import grasshopper as bridge

    expect(bridge.components_loaded(), "components not loaded")
    from System import Guid

    names = [str(gh().Instances.ComponentServer.EmitObjectProxy(Guid(i)).Desc.Name) for i in IDS.values()]
    expect(len(names) == 14, str(names))
    installed = glob.glob(os.path.join(os.environ["APPDATA"], "Grasshopper", "Libraries", "*RhinoQgis*"))
    expect(not installed, f"must not install into the user's Grasshopper: {installed}")
    return {"components": names}


def create_link():
    source = QgsVectorLayer("Polygon?crs=EPSG:32635&field=name:string&field=height:integer", "buildings", "memory")
    rows = []
    for index, height in enumerate((6, 12, 24)):
        x = 500000 + index * 20
        new = QgsFeature(source.fields())
        new.setGeometry(QgsGeometry.fromWkt(
            f"Polygon (({x} 4500000, {x + 10} 4500000, {x + 10} 4500008, {x} 4500008, {x} 4500000))"))
        new.setAttributes([f"block {index}", height])
        rows.append(new)
    source.dataProvider().addFeatures(rows)
    QgsProject.instance().addMapLayer(source)
    path = os.path.join(WORK, f"gh-{int(time.time())}.gpkg")
    expect(control().create_link(path, QgsCoordinateReferenceSystem("EPSG:32635"), ORIGIN, [source],
                                 ["point", "line", "polygon"], new_keys="add"), str(control().state.issues))
    expect(control().push() is not None)
    commit_all()


def queries():
    document = ctx["queries"] = definition()
    info, layers, query = place(document, "info"), place(document, "layers", 0, 100), place(document, "query", 0, 200)
    give(query, 0, "buildings")
    give(query, 1, '"height" > 10')
    identity, values, listing = (place(document, "identity", 300, 0), place(document, "get", 300, 100),
                                 place(document, "list", 300, 200))
    wire(query, 0, identity, 0)
    wire(query, 0, values, 0)
    solve(document)
    expect(read(info, 0) == ["EPSG:32635"] and read(info, 3) == ["Meters"], f"{read(info, 0)} {messages(info)}")
    expect("buildings" in read(layers, 0) and "polygon" in read(layers, 1), str(read(layers, 0)))
    expect(len(read(query, 0)) == 2, f"{read(query, 0)} {messages(query)}")
    import Rhino.Geometry as rg

    shapes = raw(query, 1)
    expect(len(shapes) == 2 and all(isinstance(concrete(s), rg.Brep) for s in shapes), str(shapes))
    expect("name" in read(query, 2) and "24" in read(query, 3), str(read(query, 3)))
    expect(read(identity, 1) == ["in sync", "in sync"] and read(identity, 2) == ["both", "both"],
           f"{read(identity, 1)} {read(identity, 2)}")
    expect("12" in read(values, 1))
    expect("height" in read(listing, 1))
    give(query, 3, 1)
    solve(document)
    expect(len(read(query, 0)) == 1 and any("first 1" in m for m in messages(query)), str(messages(query)))
    give(query, 1, "height >>> 1")
    solve(document)
    expect(any("Invalid filter" in m for m in messages(query)), str(messages(query)))
    modified_all_saved()
    close_definition(document)


def add_features_previews_then_applies_once():
    import Rhino.Geometry as rg

    document = ctx["writer"] = definition()
    add = ctx["add"] = place(document, "add")
    give(add, 0, "rhino_points")
    give(add, 1, rg.Point3d(1, 2, 0), rg.Point3d(3, 4, 0), rg.Point3d(5, 6, 0))
    give(add, 2, "kind")
    give(add, 3, "tree")
    solve(document)
    expect(count("rhino_points") == 0, f"preview wrote features: {messages(add)}")
    expect(read(add, 1) == ["create 3, update 0, delete 0, unchanged 0"], f"{read(add, 1)} {messages(add)}")
    give(add, 5, True)
    solve(document, 2.0)
    expect(count("rhino_points") == 3, f"{count('rhino_points')} {messages(add)}")
    expect(layer("rhino_points").isModified(), "writes must wait in the edit buffer")
    ids = read(add, 0)
    expect(len(set(ids)) == 3 and all(ids), str(ids))
    ctx["ids"] = ids
    revision = link().qgis.revision("rhino_points")
    for _ in range(3):
        add.ExpireSolution(False)
        solve(document)
    expect(count("rhino_points") == 3 and link().qgis.revision("rhino_points") == revision,
           "solving again wrote again")
    expect(read(add, 1) == ["create 0, update 0, delete 0, unchanged 3"], str(read(add, 1)))
    expect(control().push() is not None)
    mirrored = [o for o in rhino_objects() if o.Attributes.GetUserString("kind") == "tree"]
    expect(len(mirrored) == 3, f"{len(mirrored)} objects in Rhino")
    commit_all()


def tracked_update_and_removal():
    import Rhino.Geometry as rg

    document, add, ids = ctx["writer"], ctx["add"], ctx["ids"]
    give(add, 1, rg.Point3d(1, 2, 0), rg.Point3d(30, 40, 0), rg.Point3d(5, 6, 0))
    solve(document, 2.0)
    expect(read(add, 0) == ids and count("rhino_points") == 3, f"{read(add, 0)} {messages(add)}")
    give(add, 1, rg.Point3d(1, 2, 0), rg.Point3d(30, 40, 0))
    solve(document, 2.0)
    expect(count("rhino_points") == 2 and read(add, 0) == ids[:2], f"{count('rhino_points')}")
    expect(control().push(True) is not None)  # the deletion is confirmed
    commit_all()
    expect(len([o for o in rhino_objects() if o.Attributes.GetUserString("kind") == "tree"]) == 2)


def manual_edits_are_not_silently_overwritten():
    document, add = ctx["writer"], ctx["add"]
    item = layer("rhino_points")
    target = next(f for f in features("rhino_points") if str(f["rq_uuid"]) == ctx["ids"][0])
    item.startEditing()
    item.changeAttributeValue(target.id(), item.fields().indexOf("kind"), "edited by hand")
    add.ExpireSolution(False)
    solve(document, 2.0)
    kinds = sorted(str(f["kind"]) for f in features("rhino_points"))
    expect(kinds == ["edited by hand", "tree"], f"overwritten without asking: {kinds}")
    expect(any("Apply again" in m for m in messages(add)), str(messages(add)))
    call_method(add, "ApplyAgain")
    wait(2.0)
    expect(sorted(str(f["kind"]) for f in features("rhino_points")) == ["tree", "tree"], "apply again")
    commit_all()


def tracking_survives_save_and_reopen():
    document = ctx["writer"]
    path = os.path.join(WORK, "tracked.gh")
    save_definition(document, path)
    close_definition(document)
    item = layer("rhino_points")
    target = features("rhino_points")[0]
    item.startEditing()
    item.changeAttributeValue(target.id(), item.fields().indexOf("kind"), "changed while closed")
    commit_all()
    from rhino_inside_qgis.host import grasshopper as bridge

    reopened = bridge.open_definition(path)
    wait(2.5)
    add = next(concrete(o) for o in reopened.Objects if concrete(o).GetType().Name == "AddFeatures")
    expect(count("rhino_points") == 2, f"reopening wrote: {count('rhino_points')}")
    expect(any(str(f["kind"]) == "changed while closed" for f in features("rhino_points")),
           "reopening overwrote an edit")
    expect(sorted(read(add, 0)) == sorted(ctx["ids"][:2]), f"tracking lost: {read(add, 0)}")
    ctx["writer"], ctx["add"] = reopened, add


def a_pasted_copy_cannot_take_over():
    document, add = ctx["writer"], ctx["add"]
    kind = gh().Kernel
    # what paste does: deserialize a copy of the objects, then give them new instance ids
    path = os.path.join(WORK, "clipboard.gh")
    save_definition(document, path)
    paste = kind.GH_DocumentIO()
    expect(paste.Open(path), "could not read the copy")
    paste.Document.MutateAllIds()
    clone = next(concrete(o) for o in paste.Document.Objects if concrete(o).GetType().Name == "AddFeatures")
    document.MergeDocument(paste.Document)
    expect(str(clone.InstanceGuid) != str(add.InstanceGuid), "ids not mutated")
    before = {str(f["rq_uuid"]) for f in features("rhino_points")}
    clone.ExpireSolution(False)
    solve(document, 2.5)
    after = {str(f["rq_uuid"]) for f in features("rhino_points")}
    expect(before <= after, "the copy removed the original's features")
    expect(not (set(read(clone, 0)) & before), f"the copy took over: {read(clone, 0)}")
    document.RemoveObject(clone, False)
    item = layer("rhino_points")
    if item.isEditable():
        item.rollBack()
    expect(count("rhino_points") == 2)
    modified_all_saved()
    close_definition(document)
    return {"created_by_copy": len(after - before)}


def attributes_and_commit():
    document = definition()
    query = place(document, "query")
    give(query, 0, "buildings")
    define, setter, commit = (place(document, "define", 0, 150), place(document, "set", 300, 0),
                              place(document, "commit", 300, 200))
    give(define, 0, "buildings")
    give(define, 1, "floors")
    give(define, 2, "integer")
    solve(document)
    expect(read(define, 0) == ["False"] and layer("buildings").fields().indexOf("floors") < 0, "preview defined")
    give(define, 3, True)
    solve(document, 2.0)
    expect(read(define, 0) == ["True"] and layer("buildings").fields().indexOf("floors") >= 0,
           f"{read(define, 0)} {messages(define)}")
    wire(query, 0, setter, 0)
    give(setter, 1, "floors")
    give(setter, 2, "3")
    solve(document)
    expect(not layer("buildings").isModified(), "set attribute preview wrote")
    give(setter, 3, True)
    solve(document, 2.0)
    expect([f["floors"] for f in features("buildings")] == [3, 3, 3], f"{messages(setter)}")
    expect(read(setter, 0) == ["3", "3", "3"], str(read(setter, 0)))
    expect(layer("buildings").isModified(), "nothing may be committed by writing")
    give(commit, 0, True)  # false at the first solve, true now: a real trigger
    solve(document, 2.0)
    expect(not layer("buildings").isModified(), f"commit did not save: {read(commit, 0)}")
    item = layer("buildings")
    item.startEditing()
    item.changeAttributeValue(features("buildings")[0].id(), item.fields().indexOf("name"), "unsaved")
    opened_true = place(document, "commit", 600, 200)
    give(opened_true, 0, True)  # like a definition saved with the button held
    solve(document, 2.0)
    expect(item.isModified(), "a component that starts as true must not save")
    document.RemoveObject(opened_true, False)
    item.rollBack()
    expect(read(commit, 0) == ["saved"], str(read(commit, 0)))
    modified_all_saved()
    close_definition(document)


def delete_and_large_deletion_guard():
    import Rhino.Geometry as rg

    document = definition()
    add = place(document, "add")
    give(add, 0, "rhino_lines")
    give(add, 1, *[rg.LineCurve(rg.Point3d(i, 0, 0), rg.Point3d(i, 5, 0)) for i in range(15)])
    give(add, 5, True)
    solve(document, 2.5)
    expect(count("rhino_lines") == 15, f"{count('rhino_lines')} {messages(add)}")
    deleter = place(document, "delete", 300, 0)
    give(deleter, 0, *read(add, 0)[:2])
    solve(document)
    expect(count("rhino_lines") == 15 and read(deleter, 0) == ["2"], "delete preview")
    give(deleter, 0, *read(add, 0))
    give(deleter, 1, True)
    solve(document, 2.0)
    expect(count("rhino_lines") == 15 and any("delete 15" in m for m in messages(deleter)),
           f"large deletion not guarded: {messages(deleter)}")
    set_field(deleter, "_allowLargeDelete", True)
    call_method(deleter, "ApplyAgain")
    wait(2.0)
    expect(count("rhino_lines") == 0, f"{count('rhino_lines')} {messages(deleter)}")
    document.RemoveObject(add, False)
    layer("rhino_lines").rollBack()
    modified_all_saved()
    close_definition(document)


def wrong_geometry_is_refused():
    import Rhino.Geometry as rg

    document = definition()
    add = place(document, "add")
    give(add, 0, "rhino_points")
    give(add, 1, rg.LineCurve(rg.Point3d(0, 0, 0), rg.Point3d(1, 1, 0)))
    give(add, 5, True)
    before = count("rhino_points")
    solve(document, 2.0)
    expect(count("rhino_points") == before and any("does not fit" in m for m in messages(add)), str(messages(add)))
    modified_all_saved()
    close_definition(document)


def coordinates_and_selection():
    import Rhino.Geometry as rg

    document = definition()
    to_model, to_map = place(document, "to_model"), place(document, "to_map", 250, 0)
    give(to_model, 0, rg.Point3d(500010, 4500020, 5))
    wire(to_model, 0, to_map, 0)
    query, select = place(document, "query", 0, 150), place(document, "select", 300, 150)
    give(query, 0, "buildings")
    give(query, 1, '"height" = 24')
    wire(query, 0, select, 0)
    solve(document)
    model = concrete(raw(to_model, 0)[0])
    back = concrete(raw(to_map, 0)[0])
    expect(abs(model.X - 10) < 1e-6 and abs(back.X - 500010) < 1e-6 and abs(back.Y - 4500020) < 1e-6,
           f"{model} {back}")
    layer("buildings").removeSelection()
    give(select, 2, True)
    solve(document, 2.0)
    expect([f["height"] for f in layer("buildings").selectedFeatures()] == [24], str(read(select, 0)))
    modified_all_saved()
    close_definition(document)


def update_on_change():
    document = definition()
    query = place(document, "query")
    give(query, 0, "buildings")
    solve(document)
    set_field(query, "_updateOnChange", True)
    query.ExpireSolution(False)
    solve(document)
    item = layer("buildings")
    item.startEditing()
    item.changeAttributeValue(features("buildings")[0].id(), item.fields().indexOf("name"), "renamed live")
    wait(3.0)
    expect("renamed live" in read(query, 3), f"did not update: {read(query, 3)[:6]}")
    set_field(query, "_updateOnChange", False)
    query.ExpireSolution(False)
    solve(document)
    item.changeAttributeValue(features("buildings")[0].id(), item.fields().indexOf("name"), "not watched")
    wait(2.5)
    expect("not watched" not in read(query, 3))
    item.rollBack()
    modified_all_saved()
    close_definition(document)


def qgis_toolbar_controls():
    menu = plugin().grasshopper_menu
    document = definition()
    place(document, "layers")
    from rhino_inside_qgis.host import grasshopper as bridge

    expect(bridge.recompute())
    bridge.set_solver(False)
    expect(not bridge.solver_enabled())
    bridge.set_solver(True)
    expect(bridge.solver_enabled())
    for mode in ("off", "wire", "shaded"):
        expect(bridge.set_preview(mode), mode)
    path = os.path.join(WORK, "scripts")
    os.makedirs(os.path.join(path, "Studies"), exist_ok=True)
    save_definition(document, os.path.join(path, "Studies", "layers.gh"))
    modified_all_saved()
    close_definition(document)
    plugin()._settings.set_script_folder(path)
    menu.fill_scripts()
    labels = [a.text() for a in menu.scripts.actions()]
    expect(labels == ["Studies"], str(labels))
    expect(menu.run_script(os.path.join(path, "Studies", "layers.gh")), str(control().state.issues[-2:]))
    wait(1.5)
    expect(bridge.active_document() is not None)
    modified_all_saved()
    return {"menu": [a.text() for a in menu.menu_.actions() if a.text()]}


def write_the_examples():
    """Three definitions, saved with Apply off, then reopened to prove they solve."""
    from rhino_inside_qgis.host import grasshopper as bridge

    folder = os.path.join(REPO, "examples")
    os.makedirs(folder, exist_ok=True)

    def flatten(parameter):
        parameter.DataMapping = gh().Kernel.GH_DataMapping.Flatten

    def example_extrude(document):
        note(document, "EXTRUDE FOOTPRINTS BY HEIGHT\n\n1  Layer: the polygon layer to read (change the name).\n"
             "2  Each feature's key 'height' (metres) is multiplied by the Scale slider and used as the extrusion "
             "length.\n3  Apply is OFF: Add Features only previews. Switch Apply on to put the solids into the layer "
             "that Add Features names.\n\nRe-running updates the same features, it never adds copies.", 0, -230)
        layer_name = text_panel(document, "buildings", "Layer", 0, 0)
        query = place(document, "query", 190, 0)
        wire_panel(layer_name, query, 0)
        height = place(document, "set", 440, 120)
        wire(query, 0, height, 0)
        give(height, 1, "height")
        scale = slider(document, "Scale", 0, 1, 10, 440, 230)
        times = place(document, "Multiplication", 650, 120)
        inp(times, 0).AddSource(out(height, 0))
        inp(times, 1).AddSource(scale)
        direction = place(document, "Unit Z", 840, 120)
        inp(direction, 0).AddSource(out(times, 0))
        extrude = place(document, "Extrude", 1000, 0)
        wire(query, 1, extrude, 0)
        flatten(inp(extrude, 0))
        wire(direction, 0, extrude, 1)
        apply = toggle(document, "Apply", 1000, 230)
        add = place(document, "add", 1230, 0)
        give(add, 0, "rhino_polygons")
        wire(extrude, 0, add, 1)
        flatten(inp(add, 1))
        wire(query, 0, add, 4)
        inp(add, 5).AddSource(apply)
        group(document, "1 Read", (70, 140, 220), layer_name, query, height)
        group(document, "2 Shape", (240, 170, 60), scale, times, direction, extrude)
        group(document, "3 Write", (90, 190, 110), apply, add)
        return add

    def example_points(document):
        note(document, "SPHERES FROM POINTS\n\nEvery point of the point layer gets a sphere of the Radius below, "
             "added to the polygon layer.\nApply is OFF: only a preview until you switch it on.\n\n"
             "The identity input (F) of Add Features links each sphere to the point it came from, so changing the "
             "radius later updates the same spheres.", 0, -230)
        layer_name = text_panel(document, "rhino_points", "Layer", 0, 0)
        query = place(document, "query", 190, 0)
        wire_panel(layer_name, query, 0)
        radius = slider(document, "Radius", 0.1, 2, 20, 420, 150)
        sphere = place(document, "Sphere", 650, 0)
        wire(query, 1, sphere, 0)
        flatten(inp(sphere, 0))
        inp(sphere, 1).AddSource(radius)
        apply = toggle(document, "Apply", 650, 150)
        add = place(document, "add", 900, 0)
        give(add, 0, "rhino_polygons")
        wire(sphere, 0, add, 1)
        flatten(inp(add, 1))
        wire(query, 0, add, 4)
        inp(add, 5).AddSource(apply)
        group(document, "1 Read", (70, 140, 220), layer_name, query)
        group(document, "2 Shape", (240, 170, 60), radius, sphere)
        group(document, "3 Write", (90, 190, 110), apply, add)
        return add

    def example_measure(document):
        note(document, "WRITE VOLUMES BACK\n\nMeasures the volume of every solid on the layer and writes it to the key "
             "'volume' of the same features.\nNothing is written until Apply is on. Check the Volumes panel first: "
             "it is the preview.\n\nRun example 1 first to have solids to measure.", 0, -230)
        layer_name = text_panel(document, "rhino_polygons", "Layer", 0, 0)
        query = place(document, "query", 190, 0)
        wire_panel(layer_name, query, 0)
        volume = place(document, "Volume", 430, 0)
        wire(query, 1, volume, 0)
        flatten(inp(volume, 0))
        key = text_panel(document, "volume", "Key", 430, 130)
        apply = toggle(document, "Apply", 430, 190)
        setter = place(document, "set", 700, 0)
        wire(query, 0, setter, 0)
        inp(setter, 1).AddSource(key)
        wire(volume, 0, setter, 2)
        inp(setter, 3).AddSource(apply)
        preview = text_panel(document, "", "Volumes", 700, 190, 200)
        preview.AddSource(out(volume, 0))
        group(document, "1 Read and measure", (70, 140, 220), layer_name, query, volume)
        group(document, "2 Write", (90, 190, 110), key, apply, setter, preview)
        return setter

    outcome = {}
    for name, build in (("1_extrude_footprints_by_height.gh", example_extrude),
                        ("2_spheres_from_points.gh", example_points),
                        ("3_write_volumes_back.gh", example_measure)):
        document = definition()
        build(document)
        solve(document, 1.5)
        path = os.path.join(folder, name)
        save_definition(document, path)
        modified_all_saved()
        close_definition(document)

    # run example 1 for real, then example 3 on what it made
    before = count("rhino_polygons")
    opened = bridge.open_definition(os.path.join(folder, "1_extrude_footprints_by_height.gh"))
    wait(2.0)
    add = next(concrete(o) for o in opened.Objects if concrete(o).GetType().Name == "AddFeatures")
    outcome["extrude_preview"] = read(add, 1)
    expect(count("rhino_polygons") == before, "an example must open in preview")
    switch_on(opened)
    solve(opened, 3.0)
    expect(count("rhino_polygons") == before + 3, f"{count('rhino_polygons')} report={read(add, 1)} toggles={[concrete(o).Value for o in opened.Objects if concrete(o).GetType().Name == 'GH_BooleanToggle']} "
           f"{[(str(concrete(o).Name), messages(concrete(o))) for o in opened.Objects if hasattr(concrete(o), 'Params')]}")
    modified_all_saved()
    close_definition(opened)
    commit_all()
    expect(control().push() is not None)
    commit_all()
    opened = bridge.open_definition(os.path.join(folder, "3_write_volumes_back.gh"))
    wait(2.0)
    setter = next(concrete(o) for o in opened.Objects if concrete(o).GetType().Name == "SetAttribute")
    switch_on(opened)
    solve(opened, 3.0)
    expect(layer("rhino_polygons").fields().indexOf("volume") >= 0, f"{messages(setter)}")
    volumes = sorted(float(f["volume"]) for f in features("rhino_polygons") if f["volume"] not in (None, ""))
    # footprints are 10 x 8 and the heights 6, 12 and 24
    expect([round(v) for v in volumes] == [480, 960, 1920], f"{volumes} {messages(setter)}")
    modified_all_saved()
    close_definition(opened)
    opened = bridge.open_definition(os.path.join(folder, "2_spheres_from_points.gh"))
    wait(2.0)
    add = next(concrete(o) for o in opened.Objects if concrete(o).GetType().Name == "AddFeatures")
    expect(read(add, 1) and read(add, 1)[0].startswith("create"), f"{read(add, 1)} {messages(add)}")
    outcome["spheres_preview"] = read(add, 1)
    modified_all_saved()
    close_definition(opened)
    outcome["volumes"] = volumes
    return outcome


def mark_saved():
    import Rhino

    modified_all_saved()
    Rhino.RhinoDoc.ActiveDoc.Modified = False


STEPS = [install_start_and_load_components, create_link, queries, add_features_previews_then_applies_once,
         tracked_update_and_removal, manual_edits_are_not_silently_overwritten, tracking_survives_save_and_reopen,
         a_pasted_copy_cannot_take_over, attributes_and_commit, delete_and_large_deletion_guard,
         wrong_geometry_is_refused, coordinates_and_selection, update_on_change, qgis_toolbar_controls,
         write_the_examples, mark_saved]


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
        if NAME in qgis.utils.plugins and control().state.issues:
            entry["error"] += "\nissues: " + "; ".join(i.message for i in control().state.issues[-4:])
    entry["state"] = "done"
    save()
    QTimer.singleShot(500, lambda: run_step(index + 1 if entry["ok"] else len(STEPS)))


def finish():
    try:
        if "Grasshopper" in sys.modules:
            modified_all_saved()
        if "Rhino" in sys.modules:
            import Rhino

            Rhino.RhinoDoc.ActiveDoc.Modified = False
        if NAME in qgis.utils.plugins:
            control().close_link()
        for item in QgsProject.instance().mapLayers().values():
            if isinstance(item, QgsVectorLayer) and item.isEditable():
                item.rollBack()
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
