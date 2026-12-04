"""The new Grasshopper parts: every sample, the icons and the Live Table.

Run through spikes/m1_run_cycles.py with suite g20 and a NEW profile folder.
"""
import os

exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())


def concrete(value):
    return getattr(value, "__implementation__", value)


def start():
    import clr
    import Rhino.Geometry as rg

    doc().Layers.SetCurrentLayerIndex(rhino_layer("Work"), True)
    for number in range(5):
        doc().Objects.AddPoint(rg.Point3d(number, 0, 0))
    options = control().quick_link_options()
    expect(control().quick_link(os.path.join(WORK, f"gh-{time.time_ns()}.gpkg"), "EPSG:32635", [500000, 4500000, 0],
                                [l["path"] for l in options["layers"]], go_live=True),
           str(control().state.issues[-3:]))
    clr.AddReference("Grasshopper")
    import Grasshopper

    expect(control().open_grasshopper(), str(control().state.issues[-2:]))
    wait(3.0)
    document = Grasshopper.Kernel.GH_Document()
    Grasshopper.Instances.DocumentServer.AddDocument(document)
    Grasshopper.Instances.ActiveCanvas.Document = document
    document.Enabled = True
    ctx["gh"] = document


def emit(number):
    import Grasshopper
    from System import Guid
    from System.Drawing import PointF

    made = Grasshopper.Instances.ComponentServer.EmitObject(Guid(f"5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b{number}"))
    expect(made is not None, f"component {number} is not registered")
    made = concrete(made)
    made.CreateAttributes()
    made.Attributes.Pivot = PointF(100.0, 100.0)
    ctx["gh"].AddObject(made, False)
    return made


def every_component_has_its_own_icon():
    import Grasshopper
    from System.IO import MemoryStream
    from System.Drawing.Imaging import ImageFormat

    numbers = [f"{n:02x}" for n in range(1, 0x2b)]
    seen = {}
    for number in numbers:
        proxy = Grasshopper.Instances.ComponentServer.EmitObjectProxy(
            __import__("System").Guid(f"5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b{number}"))
        if proxy is None:
            continue
        made = concrete(proxy.CreateInstance())
        icon = made.Icon_24x24
        expect(icon is not None and icon.Width == 24, f"{made.Name} has no icon")
        stream = MemoryStream()
        icon.Save(stream, ImageFormat.Png)
        seen.setdefault(bytes(stream.ToArray()), []).append(str(made.Name))
    same = [names for names in seen.values() if len(names) > 1]
    expect(not same and len(seen) >= 34, f"{len(seen)} icons, shared: {same}")
    return {"components": len(seen)}


def every_sample_places_and_wires():
    import Grasshopper
    from System import Array, Object

    samples = emit("24")
    kind = samples.GetType()
    titles = [str(t) for t in kind.GetMethod("Titles").Invoke(None, Array[Object]([]))]
    expect(len(titles) >= 10, str(titles))
    place = kind.GetMethod("PlaceByTitle")
    report_ = {}
    for title in titles:
        before = ctx["gh"].ObjectCount
        made = int(place.Invoke(samples, Array[Object]([title])))
        expect(made >= 3 and ctx["gh"].ObjectCount == before + made, f"{title}: {made}")
        wait(0.4)
        report_[title] = made
    ctx["gh"].NewSolution(True)
    wait(1.0)
    errors = []
    wired = 0
    for item in list(ctx["gh"].Objects):
        item = concrete(item)
        if not hasattr(item, "Params"):
            continue
        wired += sum(concrete(p).SourceCount for p in item.Params.Input)
        for message in item.RuntimeMessages(Grasshopper.Kernel.GH_RuntimeMessageLevel.Error):
            # the examples start with placeholder names: only those complaints are expected
            text = str(message)
            if not any(part in text for part in ("not a linked layer", "No single raster", "name of", ".shp", "spacing is larger", "has no field", "not a linked", "has no synced key")):
                errors.append(f"{item.Name}: {text}")
    expect(not errors, str(errors[:5]))
    expect(wired >= 25, f"only {wired} wires")
    # nothing a sample places may change data by itself
    expect(sum(layer(t).featureCount() for t in link().qgis.layers) == 5)
    expect(not [t for t in link().qgis.layers if layer(t).isEditable() and layer(t).isModified()])
    return {"samples": report_, "wires": wired}


def the_live_table_reads_and_writes():
    import Grasshopper
    from System import Array, Object
    from System.Reflection import BindingFlags

    ctx["gh"] = Grasshopper.Kernel.GH_Document()
    Grasshopper.Instances.DocumentServer.AddDocument(ctx["gh"])
    Grasshopper.Instances.ActiveCanvas.Document = ctx["gh"]
    ctx["gh"].Enabled = True
    obj = objects()[0]
    attributes = obj.Attributes.Duplicate()
    attributes.SetUserString("use", "house")
    doc().Objects.ModifyAttributes(obj, attributes, True)
    wait(2.0)
    table_name = next(t for t in link().qgis.layers if layer(t).featureCount() == 5)
    component = emit("20")
    parameter = concrete(component.Params.Input[0])
    parameter.AddPersistentData(Grasshopper.Kernel.Types.GH_String(table_name))
    ctx["gh"].NewSolution(True)

    def read(index):
        return [str(v) for v in concrete(component.Params.Output[index]).VolatileData.AllData(True)]

    ids, keys, values = read(0), read(1), read(2)
    expect(len(ids) == 5 and "use" in keys and "house" in values, f"{ids} {keys} {values}")
    flags = BindingFlags.NonPublic | BindingFlags.Instance
    kind = component.GetType()
    kind.GetMethod("OpenEditor").Invoke(component, Array[Object]([]))
    wait(1.0)
    row = values.index("house") if len(keys) == 1 else read(0).index(ids[0])
    write = kind.GetMethod("WriteCell", flags)
    target = ids[values.index("house") - keys.index("use") * 5]
    problem = str(write.Invoke(component, Array[Object]([table_name, target, "use", "school"])))
    expect(problem == "", problem)
    for _ in range(100):
        if doc().Objects.FindId(obj.Id) and any(o.Attributes.GetUserString("use") == "school" for o in objects()):
            break
        wait(0.1)
    expect(any(o.Attributes.GetUserString("use") == "school" for o in objects()), "the cell did not reach Rhino")
    # a change made in Rhino comes back into the table
    changed = next(o for o in objects() if o.Attributes.GetUserString("use") == "school")
    attributes = changed.Attributes.Duplicate()
    attributes.SetUserString("use", "library")
    doc().Objects.ModifyAttributes(changed, attributes, True)
    for _ in range(100):
        if "library" in read(2):
            break
        wait(0.1)
    expect("library" in read(2), f"the open table did not follow: {read(2)}")
    window = kind.GetField("_window", flags).GetValue(component)
    expect(window is not None, "the window closed")
    concrete(window).Close()
    problem = str(write.Invoke(component, Array[Object]([table_name, "not-a-feature", "use", "x"])))
    return {"keys": keys, "unknown feature": problem}


def a_reference_keeps_chosen_objects():
    import Grasshopper
    from System import Array, Object

    ctx["gh"] = Grasshopper.Kernel.GH_Document()
    Grasshopper.Instances.DocumentServer.AddDocument(ctx["gh"])
    Grasshopper.Instances.ActiveCanvas.Document = ctx["gh"]
    ctx["gh"].Enabled = True
    component = emit("2a")
    take = component.GetType().GetMethod("Take")

    def read(index):
        return [str(v) for v in concrete(component.Params.Output[index]).VolatileData.AllData(True)]

    for table in link().qgis.layers:
        layer(table).removeSelection()
    doc().Objects.UnselectAll()
    problem = str(take.Invoke(component, Array[Object](["qgis", False])))
    expect("Nothing is selected" in problem, problem)
    table = next(t for t in link().qgis.layers if layer(t).featureCount() == 5)
    ids = [f.id() for f in layer(table).getFeatures()]
    layer(table).selectByIds(ids[:2])
    expect(str(take.Invoke(component, Array[Object](["qgis", False]))) == "")
    wait(1.0)
    first = read(0)
    expect(len(first) == 2 and set(read(2)) == {table} and len(read(1)) == 2, f"{first} {read(2)} {read(1)}")
    # it keeps them when the selection changes, and takes more from Rhino
    layer(table).removeSelection()
    wait(1.5)
    expect(sorted(read(0)) == sorted(first), "the reference followed the selection")
    other = [o for o in objects() if o.Attributes.GetUserString("rq_uuid") not in first][0]
    doc().Objects.UnselectAll()
    other.Select(True)
    expect(str(take.Invoke(component, Array[Object](["rhino", True]))) == "")
    wait(1.0)
    expect(len(read(0)) == 3, str(read(0)))
    # an edit in Rhino reaches the referenced values
    attributes = other.Attributes.Duplicate()
    attributes.SetUserString("use", "referenced")
    doc().Objects.ModifyAttributes(other, attributes, True)
    for _ in range(80):
        if "referenced" in read(4):
            break
        wait(0.1)
    expect("referenced" in read(4), str(read(4)))
    return {"referenced": len(read(0))}


def install():
    install_and_start()


run([install, start, every_component_has_its_own_icon, every_sample_places_and_wires,
     the_live_table_reads_and_writes, a_reference_keeps_chosen_objects])
