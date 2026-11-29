"""Gap closing, M5: blocks, leaders, dimensions, centroid display, layer type moves.

Run through spikes/m1_run_cycles.py with suite g1 and a NEW profile folder.
"""
import os

exec(open(os.path.join(os.environ["RQ_REPO"], "tests", "e2e", "harness.py"), encoding="utf-8").read())


def add_block(name, members, xform, text):
    import Rhino
    import Rhino.Geometry as rg
    from System.Collections.Generic import List

    geometry, attributes = List[rg.GeometryBase](), List[Rhino.DocObjects.ObjectAttributes]()
    for shape in members:
        geometry.Add(shape)
        attributes.Add(Rhino.DocObjects.ObjectAttributes())
    existing = doc().InstanceDefinitions.Find(name)
    index = existing.Index if existing is not None and not existing.IsDeleted else \
        doc().InstanceDefinitions.Add(name, "", rg.Point3d.Origin, geometry, attributes)
    if text is None:
        return doc().InstanceDefinitions[index].Id
    return doc().Objects.AddInstanceObject(index, xform, attributes_on("QGIS::rhino_points", tag=text))


def annotations():
    import Rhino.Geometry as rg
    from System.Collections.Generic import List

    points = List[rg.Point2d]()
    for x, y in ((0, 0), (5, 5), (10, 5)):
        points.Add(rg.Point2d(x, y))
    made = {
        "leader": doc().Objects.AddLeader("note İ", rg.Plane.WorldXY, points.ToArray(),
                                          attributes_on("QGIS::rhino_lines", tag="leader")),
        "linear": doc().Objects.AddLinearDimension(
            rg.LinearDimension(rg.Plane.WorldXY, rg.Point2d(0, 20), rg.Point2d(10, 20), rg.Point2d(5, 23)),
            attributes_on("QGIS::rhino_points", tag="linear")),
        "angular": doc().Objects.Add(rg.AngularDimension(rg.Arc(rg.Circle(5), 1.2), 2.0),
                                     attributes_on("QGIS::rhino_points", tag="angular")),
        "radial": doc().Objects.Add(rg.RadialDimension.Create(
            doc().DimStyles.Current, rg.AnnotationType.Radius, rg.Plane.WorldXY, rg.Point3d(0, 0, 0),
            rg.Point3d(5, 0, 0), rg.Point3d(8, 2, 0)), attributes_on("QGIS::rhino_points", tag="radial")),
    }
    return made


def blocks_and_annotations_round_trip():
    import sqlite3
    from contextlib import closing

    import Rhino.Geometry as rg
    from rhino_inside_qgis.rhino_adapter.native import change_hash

    new_link("blocks")
    inner = add_block("rq inner", [rg.LineCurve(rg.Point3d(0, 0, 0), rg.Point3d(1, 0, 0))], None, None)
    outer_members = [rg.Point(rg.Point3d(0, 0, 0)),
                     rg.InstanceReferenceGeometry(inner, rg.Transform.Translation(2, 0, 0))]
    add_block("rq outer", outer_members, rg.Transform.Translation(40, 50, 0), "block A")
    add_block("rq outer", outer_members, rg.Transform.Translation(60, 50, 0), "block B")
    annotations()
    tags = ["block A", "block B", "leader", "linear", "angular", "radial"]
    result = transfer("pull")
    expect(result.applied == 6 and not problems(result), f"{result.applied} {problems(result)}")
    commit_all()
    settled("after pull")
    table, block = feature_by("tag", "block A")
    point = block.geometry().vertexAt(0)
    expect(table == "rhino_points" and abs(point.x() - 500040) < 1e-6 and abs(point.y() - 4500050) < 1e-6,
           f"{table} {point}")
    expect(feature_by("tag", "leader")[0] == "rhino_lines")
    tolerance = doc().ModelAbsoluteTolerance
    hashes = {t: change_hash(one(tag=t).Geometry, tolerance, doc()) for t in tags}
    texts = {t: one(tag=t).Geometry.PlainText for t in tags[2:3]}  # the leader; dimension text is drawn later

    # rebuild into a document that has never seen the blocks
    control().close_link()
    clear_rhino()
    for name in ("rq outer", "rq inner"):
        found = doc().InstanceDefinitions.Find(name)
        expect(doc().InstanceDefinitions.Delete(found.Index, True, True), f"could not remove {name}")
    with closing(sqlite3.connect(ctx["path"])) as db, db:
        db.execute("delete from rq_baseline")
    expect(control().open_link(ctx["path"]), str(control().state.issues[-3:]))
    result = transfer("push")
    expect(result.applied == 6 and not problems(result), f"{result.applied} {problems(result)}")
    commit_all()
    wrong = {t: "change hash differs" for t in tags
             if change_hash(one(tag=t).Geometry, tolerance, doc()) != hashes[t]}
    shown = {t: (text, one(tag=t).Geometry.PlainText) for t, text in texts.items()}
    expect(not wrong and shown["leader"][0] == shown["leader"][1], f"{wrong} texts before/after: {shown}")
    expect(one(tag="block A").InstanceDefinition.Id == one(tag="block B").InstanceDefinition.Id,
           "the definition was created twice")
    definition = one(tag="block A").InstanceDefinition
    nested = [o for o in definition.GetObjects() if isinstance(o.Geometry, rg.InstanceReferenceGeometry)]
    expect(definition.Name == "rq outer" and len(nested) == 1, f"{definition.Name} {len(nested)}")
    settled("after rebuild")
    return {"dimension_text_before_after": shown}


def editing_a_block_updates_every_instance():
    import Rhino.Geometry as rg
    from System.Collections.Generic import List
    import Rhino

    definition = one(tag="block A").InstanceDefinition
    geometry, attributes = List[rg.GeometryBase](), List[Rhino.DocObjects.ObjectAttributes]()
    geometry.Add(rg.LineCurve(rg.Point3d(0, 0, 0), rg.Point3d(0, 7, 0)))
    attributes.Add(Rhino.DocObjects.ObjectAttributes())
    expect(doc().InstanceDefinitions.ModifyGeometry(definition.Index, geometry, attributes), "redefine failed")
    plan = control().preview()
    expect(plan.counts() == {"update_geometry in qgis": 2}, str(plan.counts()))
    transfer("pull")
    commit_all()
    settled("after block edit")
    moved = one(tag="block B")
    doc().Objects.Transform(moved, rg.Transform.Translation(5, 0, 0), True)
    transfer("pull")
    commit_all()
    expect(abs(feature_by("tag", "block B")[1].geometry().vertexAt(0).x() - 500065) < 1e-6)
    settled("after moving an instance")


def unlisted_types_are_still_reported():
    import Rhino.Geometry as rg

    light = rg.Light.CreateSunLight if False else None
    sun = rg.Light()
    sun.Location = rg.Point3d(1, 1, 1)
    doc().Lights.Add(sun)
    clip = doc().Objects.AddClippingPlane(rg.Plane.WorldXY, 5, 5, __import__("System").Array[__import__("System").Guid]([doc().Views.ActiveView.ActiveViewportID]),
                                          attributes_on("QGIS::rhino_points", tag="clip"))
    result = transfer("pull")
    messages = [i.message for i in result.issues if i.code == "W_RHINO_GEOMETRY"]
    expect(any("clipping planes" in m for m in messages), str(messages))
    commit_all()
    doc().Objects.Delete(clip, True)


def centroid_display():
    import Rhino.Geometry as rg

    new_link("centroid", proxy_mode="centroid")
    box = rg.Box(rg.BoundingBox(rg.Point3d(10, 20, 0), rg.Point3d(20, 40, 8))).ToBrep()
    doc().Objects.AddBrep(box, attributes_on("QGIS::rhino_points", tag="tower"))
    result = transfer("pull")
    expect(result.applied == 1 and not problems(result), str(problems(result)))
    commit_all()
    table, item = feature_by("tag", "tower")
    point = item.geometry().vertexAt(0)
    expect(table == "rhino_points" and abs(point.x() - 500015) < 1e-6 and abs(point.z() - 4) < 1e-6,
           f"{table} {point}")
    settled("centroid")


def a_shape_that_changes_kind_moves_to_another_layer():
    import Rhino.Geometry as rg
    from System import Guid

    source = memory_layer("roads", "LineString?crs=EPSG:32635&field=tag:string",
                          [("LineString (500000 4500000, 500010 4500000)", ["road"])])
    new_link("moves", [source], [])
    transfer("push")
    commit_all()
    uuid = str(feature_by("tag", "road")[1]["rq_uuid"])
    expect(sorted(link().qgis.layers) == ["roads"])

    def replace_with(add):
        old = one(tag="road")
        attributes = old.Attributes.Duplicate()
        doc().Objects.Delete(old, True)
        attributes.ObjectId = Guid.Empty
        add(attributes)

    solid = rg.Box(rg.BoundingBox(rg.Point3d(0, 0, 0), rg.Point3d(5, 5, 5))).ToBrep()
    replace_with(lambda a: doc().Objects.AddBrep(solid, a))
    set_text(one(tag="road"), state="now solid")
    result = transfer("pull")
    expect(not problems(result), str(problems(result)))
    commit_all()
    table, item = feature_by("tag", "road")
    expect(table != "roads" and str(item["rq_uuid"]) == uuid, f"{table} {item['rq_uuid']}")
    expect(layer("roads").featureCount() == 0 and item["state"] == "now solid", f"{item.attributes()}")
    expect(len(link().layers) == 2, str(link().layers))
    settled("after moving to a new layer")
    # reopen: the new layer is part of the link
    control().close_link()
    expect(control().open_link(ctx["path"]), str(control().state.issues[-3:]))
    settled("reopened")
    line = rg.LineCurve(rg.Point3d(0, 0, 0), rg.Point3d(30, 0, 0))
    replace_with(lambda a: doc().Objects.AddCurve(line, a))
    transfer("pull")
    commit_all()
    table, item = feature_by("tag", "road")
    expect(table == "roads" and str(item["rq_uuid"]) == uuid, table)
    expect(layer(table).featureCount() == 1)
    settled("moved back")


def new_kinds_drawn_on_one_layer_get_their_own_qgis_layer():
    import Rhino.Geometry as rg

    solid = rg.Sphere(rg.Point3d(0, 50, 0), 3).ToBrep()
    path = link().layers[0].rhino_path
    doc().Objects.AddBrep(solid, attributes_on(path, tag="ball"))
    result = transfer("pull")
    expect(not problems(result), str(problems(result)))
    commit_all()
    table, _ = feature_by("tag", "ball")
    expect(table != "roads", table)
    settled("new kind")


run([install_and_start, blocks_and_annotations_round_trip, editing_a_block_updates_every_instance,
     unlisted_types_are_still_reported, centroid_display, a_shape_that_changes_kind_moves_to_another_layer,
     new_kinds_drawn_on_one_layer_get_their_own_qgis_layer])
