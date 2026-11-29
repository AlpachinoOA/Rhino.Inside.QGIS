"""Block instances. Each stored instance carries its definition (and nested ones),
so that it can be rebuilt in a Rhino document that has never seen the block.
"""
import json

import Rhino
import Rhino.Geometry as rg
from Rhino.FileIO import SerializationOptions
from System.Collections.Generic import List

from ..core.payload import Packer, PayloadError
from .canonical import _Digest, native_hash

FORMAT = "rhino-block-zlib/1"
MAX_DEPTH = 16
MAX_MEMBERS = 10_000


def _definition(document, identity):
    found = document.InstanceDefinitions.FindId(identity)
    if found is None:
        raise PayloadError("the block definition is missing")
    return found


def _matrix(xform):
    return [getattr(xform, f"M{row}{column}") for row in range(4) for column in range(4)]


def _transform(values):
    xform = rg.Transform.Identity
    for index, value in enumerate(values):
        setattr(xform, f"M{index // 4}{index % 4}", float(value))
    if not xform.IsValid:
        raise PayloadError("the block transform is invalid")
    return xform


def _text_of(attributes):
    strings = attributes.GetUserStrings()
    return {str(key): str(strings[key]) for key in strings.AllKeys}


def _members(document, definition, depth):
    if depth > MAX_DEPTH:
        raise PayloadError("blocks are nested too deeply")
    objects = list(definition.GetObjects())
    if len(objects) > MAX_MEMBERS:
        raise PayloadError("the block has too many members")
    for obj in objects:
        yield obj.Geometry, _text_of(obj.Attributes)


def describe(document, geometry, depth=0) -> dict:
    """A plain description of an instance: its definition tree and transform."""
    definition = _definition(document, geometry.ParentIdefId)
    options = SerializationOptions()
    options.WriteUserData = True
    members = []
    for member, text in _members(document, definition, depth):
        if isinstance(member, rg.InstanceReferenceGeometry):
            members.append({"block": describe(document, member, depth + 1), "text": text})
        else:
            members.append({"geometry": member.ToJSON(options), "text": text})
    return {"name": str(definition.Name), "members": members, "xform": _matrix(geometry.Xform)}


def _hash_into(digest, document, geometry, tolerance, depth):
    _hash_body(digest, document, geometry, tolerance, depth)
    _hash_place(digest, geometry)


def _hash_body(digest, document, geometry, tolerance, depth):
    definition = _definition(document, geometry.ParentIdefId)
    digest.text("block", definition.Name)
    for member, text in _members(document, definition, depth):
        digest.text("member", json.dumps(text, sort_keys=True, ensure_ascii=False))
        if isinstance(member, rg.InstanceReferenceGeometry):
            _hash_into(digest, document, member, tolerance, depth + 1)
        else:
            digest.text(native_hash(member, tolerance))


def _hash_place(digest, geometry):
    values = _matrix(geometry.Xform)
    digest.numbers(values[3], values[7], values[11])  # the translation, a length
    digest.ratios(*(v for i, v in enumerate(values) if i not in (3, 7, 11)))


def instance_hash(document, geometry, tolerance) -> str:
    """Covers the definition's content, so editing a block changes all its instances."""
    digest = _Digest(tolerance)
    _hash_into(digest, document, geometry, tolerance, 0)
    return digest.result()


def pack_text(document, geometry) -> str:
    return json.dumps({"rq_block": 1, "instance": describe(document, geometry)}, ensure_ascii=False)


class _Recorder(_Digest):
    """Collects the bytes a digest would be fed, so that they can be fed again."""

    def __init__(self, tolerance):
        super().__init__(tolerance)
        self.parts = []

    def text(self, *values):
        self.parts.append(("|".join(str(v) for v in values) + ";").encode("utf-8"))


class _Known:
    def __init__(self, stamp):
        self.stamp = stamp
        self.body = {}  # tolerance -> bytes of the definition's part of the change hash
        self.packer = None
        self.display = None


class Definitions:
    """What was worked out about each block definition. A model may hold thousands of
    copies of a few blocks, and everything but the position is the same for all copies.

    A definition's stamp is its name and the runtime serial numbers of its members:
    editing a block replaces them, so stale results are noticed without relying on
    events. ``new_read`` makes the next use of each definition check its stamp again."""

    def __init__(self):
        self._known = {}
        self._checked = {}

    def new_read(self):
        self._checked = {}

    def clear(self):
        self._known, self._checked = {}, {}

    def stamp(self, document, identity, depth=0):
        found = self._checked.get(identity)
        if found is None:
            if depth > MAX_DEPTH:
                raise PayloadError("blocks are nested too deeply")
            definition = _definition(document, identity)
            parts = [str(definition.Name)]
            for obj in definition.GetObjects():
                parts.append(int(obj.RuntimeSerialNumber))
                if isinstance(obj.Geometry, rg.InstanceReferenceGeometry):
                    parts.append(self.stamp(document, obj.Geometry.ParentIdefId, depth + 1))
            found = self._checked[identity] = hash(tuple(parts))
        return found

    def of(self, document, identity) -> _Known:
        stamp = self.stamp(document, identity)
        key = str(identity)
        found = self._known.get(key)
        if found is None or found.stamp != stamp:
            found = self._known[key] = _Known(stamp)
        return found

    # -- change detection ---------------------------------------------------
    def hash(self, document, geometry, tolerance) -> str:
        """Equal to instance_hash, with the definition's part computed once."""
        known = self.of(document, geometry.ParentIdefId)
        body = known.body.get(tolerance)
        if body is None:
            recorder = _Recorder(tolerance)
            _hash_body(recorder, document, geometry, tolerance, 0)
            body = known.body[tolerance] = b"".join(recorder.parts)
        digest = _Digest(tolerance)
        digest.raw(body)
        _hash_place(digest, geometry)
        return digest.result()

    # -- the stored form ----------------------------------------------------
    def serialize(self, document, geometry) -> bytes:
        """Equal to payload.pack(pack_text(...))."""
        known = self.of(document, geometry.ParentIdefId)
        if known.packer is None:
            text = pack_text(document, geometry)
            cut = text.rindex('"xform": ') + len('"xform": ')
            known.packer = Packer(text[:cut])
        return known.packer.pack(json.dumps(_matrix(geometry.Xform)) + "}}")



def family(document, identity, depth=0) -> str:
    """The kind of QGIS layer that can show this block: surfaces count before curves,
    curves before points."""
    found = "point"
    for obj in _definition(document, identity).GetObjects():
        shape = obj.Geometry
        if isinstance(shape, rg.InstanceReferenceGeometry):
            inner = family(document, shape.ParentIdefId, depth + 1) if depth < MAX_DEPTH else "point"
        elif isinstance(shape, (rg.Brep, rg.Extrusion, rg.Mesh, rg.SubD, rg.Hatch)):
            inner = "polygon"
        elif isinstance(shape, rg.Curve):
            inner = "line"
        else:
            continue
        if inner == "polygon":
            return inner
        if inner == "line":
            found = inner
    return found


def insertion_point(geometry):
    point = rg.Point3d(0, 0, 0)
    point.Transform(geometry.Xform)
    return point


def _build_definition(document, description, depth):
    """Returns the id of a definition with exactly this content, reusing or adding one."""
    if depth > MAX_DEPTH or len(description["members"]) > MAX_MEMBERS:
        raise PayloadError("the block is too large or deeply nested")
    geometry, attributes = List[rg.GeometryBase](), List[Rhino.DocObjects.ObjectAttributes]()
    for member in description["members"]:
        if "block" in member:
            child = member["block"]
            shape = rg.InstanceReferenceGeometry(_build_definition(document, child, depth + 1),
                                                 _transform(child["xform"]))
        else:
            shape = Rhino.Runtime.CommonObject.FromJSON(str(member["geometry"]))
            if not isinstance(shape, rg.GeometryBase) or not shape.IsValid:
                raise PayloadError("a block member is not valid geometry")
        item = Rhino.DocObjects.ObjectAttributes()
        for key, value in member.get("text", {}).items():
            item.SetUserString(str(key), str(value))
        geometry.Add(shape)
        attributes.Add(item)
    wanted = _content_key(document, [(g, _text_of(a)) for g, a in zip(geometry, attributes)])
    base = str(description["name"])[:200] or "block"
    name, number = base, 2
    while True:
        existing = document.InstanceDefinitions.Find(name)
        if existing is None or existing.IsDeleted:
            break
        if _content_key(document, [(o.Geometry, _text_of(o.Attributes)) for o in existing.GetObjects()]) == wanted:
            return existing.Id
        name, number = f"{base} ({number})", number + 1  # never redefine the user's block
    index = document.InstanceDefinitions.Add(name, "", rg.Point3d.Origin, geometry, attributes)
    if index < 0:
        raise PayloadError("Rhino could not create the block definition")
    return document.InstanceDefinitions[index].Id


def _content_key(document, members) -> str:
    from .native import change_tolerance

    tolerance = change_tolerance(document)
    digest = _Digest(tolerance)
    for shape, text in members:
        digest.text(json.dumps(text, sort_keys=True, ensure_ascii=False))
        if isinstance(shape, rg.InstanceReferenceGeometry):
            digest.text("nested", _definition(document, shape.ParentIdefId).Id)
            digest.ratios(*_matrix(shape.Xform))
        else:
            digest.text(native_hash(shape, tolerance))
    return digest.result()


def build(document, text: str):
    """An InstanceReferenceGeometry ready to be added to ``document``."""
    try:
        data = json.loads(text)
        description = data["instance"]
        return rg.InstanceReferenceGeometry(_build_definition(document, description, 0),
                                            _transform(description["xform"]))
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
        raise PayloadError(f"the stored block is damaged: {error}")
