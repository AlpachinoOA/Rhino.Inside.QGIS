"""Key-values beyond object user text: geometry user text, object properties, and
layer and document user text (docs/04-ATTRIBUTES.md). Import only while Rhino runs."""
import Rhino.Geometry as rg

from ..core.model import DOCUMENT_TARGET, LAYER_TARGET
from ..core.schema import GEOMETRY_PREFIX, SCOPE_PREFIXES

POWERS = {"length": 1, "area": 2, "volume": 3}


def reserved(key: str) -> bool:
    # rhinoqgis. : the document's own coordinate system and origin (the Rhino plug-in and Grasshopper write them): not data to sync
    return key.lower().startswith(("rq_", "rhinoqgis.") + SCOPE_PREFIXES)


def _strings(holder):
    found = holder.GetUserStrings()
    return {str(key): str(found[key]) for key in found.AllKeys} if found is not None else {}


def geometry_text(geometry):
    """{scoped key: value} of the geometry's own user text."""
    if not geometry.UserStringCount:
        return {}
    return {GEOMETRY_PREFIX + k: v for k, v in _strings(geometry).items() if not k.lower().startswith("rq_")}


def set_geometry_text(geometry, changes):
    """``changes``: {scoped key: value or None}; other keys are left alone."""
    for key, value in changes.items():
        if key.startswith(GEOMETRY_PREFIX):
            geometry.SetUserString(key[len(GEOMETRY_PREFIX):], value)


def _measure(geometry, name):
    if name == "length":
        return geometry.GetLength() if isinstance(geometry, rg.Curve) else None
    shape = geometry.ToBrep() if isinstance(geometry, rg.Extrusion) else geometry
    if isinstance(shape, rg.SubD):
        shape = shape.ToBrep()
    if name == "area":
        if isinstance(shape, rg.Curve) and not (shape.IsClosed and shape.IsPlanar()):
            return None
        if not isinstance(shape, (rg.Curve, rg.Brep, rg.Mesh, rg.Hatch)):
            return None
        result = rg.AreaMassProperties.Compute(shape)
        return result.Area if result is not None else None
    solid = (isinstance(shape, rg.Brep) and shape.IsSolid) or (isinstance(shape, rg.Mesh) and shape.IsClosed)
    if not solid:
        return None
    result = rg.VolumeMassProperties.Compute(shape)
    return abs(result.Volume) if result is not None else None


def property_value(document, obj, name, metres_per_model_unit):
    """The property as text, or None when the object has no such value."""
    attributes = obj.Attributes
    if name == "name":
        return str(attributes.Name) if attributes.Name else None
    if name == "layer":
        return str(document.Layers[attributes.LayerIndex].FullPath)
    if name == "color":
        color = attributes.DrawColor(document)
        return f"#{color.R:02x}{color.G:02x}{color.B:02x}"
    if name == "material":
        material = obj.GetMaterial(True)
        return str(material.Name) if material is not None and material.Name else None
    if name == "linetype":
        index = document.Linetypes.LinetypeIndexForObject(obj)
        found = document.Linetypes[index] if index >= 0 else document.Linetypes.CurrentLinetype
        return str(found.Name) if found is not None and found.Name else None
    if name == "visible":
        shown = not obj.IsHidden and document.Layers[attributes.LayerIndex].IsVisible
        return "true" if shown else "false"
    if name == "locked":
        return "true" if obj.IsLocked or document.Layers[attributes.LayerIndex].IsLocked else "false"
    if name in POWERS:  # reported in metres, square metres and cubic metres
        value = _measure(obj.Geometry, name)
        return None if value is None else repr(round(value * metres_per_model_unit ** POWERS[name], 6))
    return None


def read_text(document, target):
    if target == DOCUMENT_TARGET:
        strings = document.Strings
        result = {}
        for index in range(strings.Count):
            key = str(strings.GetKey(index))
            value = strings.GetValue(index)
            if value and not reserved(key):
                result[key] = str(value)
        return result
    index = document.Layers.FindByFullPath(target[len(LAYER_TARGET):], -1)
    if index < 0:
        return {}
    return {k: v for k, v in _strings(document.Layers[index]).items() if not reserved(k)}


def write_text(document, target, changes, ensure_layer):
    """False when Rhino refuses a key."""
    if any(reserved(key) for key in changes):
        return False
    if target == DOCUMENT_TARGET:
        for key, value in changes.items():
            if value is None or value == "":
                document.Strings.Delete(key)
            else:
                document.Strings.SetString(key, value)
        return True
    layer = document.Layers[ensure_layer(document, target[len(LAYER_TARGET):])]
    return all([layer.SetUserString(key, value or None) or not value for key, value in changes.items()])
