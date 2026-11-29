"""Class B objects (docs/03-GEOMETRY.md): which types are supported, and how
their native form is stored and rebuilt."""
import Rhino
import Rhino.Geometry as rg
from Rhino.FileIO import SerializationOptions

from ..core import payload
from ..core.hashing import CHANGE_TOLERANCE_METRES
from . import blocks
from .canonical import native_hash

SUPPORTED = (rg.Curve, rg.Brep, rg.Extrusion, rg.Mesh, rg.SubD, rg.PointCloud, rg.Hatch, rg.TextDot,
             rg.TextEntity, rg.Point, rg.Leader, rg.LinearDimension, rg.AngularDimension,
             rg.RadialDimension, rg.InstanceReferenceGeometry)
SKIP_REASONS = {
    "OrdinateDimension": "ordinate dimensions are not supported",
    "Centermark": "centre marks are not supported",
    "Light": "lights are not geometry", "ClippingPlaneSurface": "clipping planes are not linked",
    "DetailView": "layout details are not linked", "MorphControl": "morph controls are not supported",
}
HASH_PREFIX = "B:"


def skip_reason(geometry) -> str:
    """Empty when the object can be linked."""
    name = geometry.GetType().Name
    if name in SKIP_REASONS:
        return SKIP_REASONS[name]
    return "" if isinstance(geometry, SUPPORTED) else f"{name} objects are not supported"


def change_tolerance(document) -> float:
    """In model units. Not the modelling tolerance: an edit smaller than that is still an edit."""
    return CHANGE_TOLERANCE_METRES / Rhino.RhinoMath.UnitScale(document.ModelUnitSystem, Rhino.UnitSystem.Meters)


def change_hash(geometry, tolerance, document=None) -> str:
    if isinstance(geometry, rg.InstanceReferenceGeometry):
        return HASH_PREFIX + blocks.instance_hash(document, geometry, tolerance)
    return HASH_PREFIX + native_hash(geometry, tolerance)


def _without_display_meshes(geometry):
    """Cached display meshes are most of a stored solid and Rhino rebuilds them. Setting
    them to None fails, an empty mesh works: verified to display like a new solid."""
    if not isinstance(geometry, rg.Brep):
        return geometry
    copy = geometry.DuplicateBrep()
    for face in copy.Faces:
        for kind in (rg.MeshType.Render, rg.MeshType.Analysis):
            face.SetMesh(kind, rg.Mesh())
    return copy


def format_of(geometry) -> str:
    return blocks.FORMAT if isinstance(geometry, rg.InstanceReferenceGeometry) else payload.FORMAT


def format_of_blob(blob) -> str:
    """Which of the two stored forms this is."""
    head = payload.unpack(blob, payload.FORMAT)[:20]
    return blocks.FORMAT if head.startswith('{"rq_block"') else payload.FORMAT


def serialize(geometry, document=None) -> bytes:
    if isinstance(geometry, rg.InstanceReferenceGeometry):
        return payload.pack(blocks.pack_text(document, geometry))
    options = SerializationOptions()
    options.WriteUserData = True  # keeps user text stored on the geometry
    return payload.pack(_without_display_meshes(geometry).ToJSON(options))


def deserialize(blob, form=None, document=None):
    """``document`` is required for blocks, whose definitions are created in it."""
    form = form or format_of_blob(blob)
    text = payload.unpack(blob, payload.FORMAT if form == blocks.FORMAT else form)
    if form == blocks.FORMAT:
        try:
            return blocks.build(document, text)
        except payload.PayloadError:
            raise
        except Exception as error:
            raise payload.PayloadError(f"the stored block could not be built: {type(error).__name__}")
    try:
        geometry = Rhino.Runtime.CommonObject.FromJSON(text)
    except Exception as error:  # any .NET parsing failure means the data is bad
        raise payload.PayloadError(f"the stored geometry could not be read: {type(error).__name__}")
    if not isinstance(geometry, rg.GeometryBase) or skip_reason(geometry) or not geometry.IsValid:
        raise payload.PayloadError("the stored data is not valid, supported Rhino geometry")
    return geometry
