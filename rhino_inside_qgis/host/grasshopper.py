"""Grasshopper inside the hosted Rhino. Use only while Rhino is running.

The component library is loaded for the current session only, so nothing is
installed into the user's Grasshopper folders. This relies on a non-public
Grasshopper method (see docs/09); the installer can later install the file.
"""
import logging
import os

log = logging.getLogger(__name__)

LIBRARY = "RhinoQgis.GH.gha"
FIRST_COMPONENT = "5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b01"  # Link Info
PREVIEW = {"off": "Disabled", "wire": "Wireframe", "shaded": "Shaded"}
EXTENSIONS = (".gh", ".ghx")


def library_file(plugin_dir: str):
    for candidate in (os.path.join(plugin_dir, "grasshopper", LIBRARY),
                      os.path.join(os.path.dirname(plugin_dir), "dotnet", "bin", LIBRARY)):
        if os.path.isfile(candidate):
            return candidate
    return None


def scripts_in(folder: str):
    """(menu path parts, file path) for every definition below ``folder``."""
    found = []
    if folder and os.path.isdir(folder):
        for root, folders, files in os.walk(folder):
            folders.sort(key=str.lower)
            parts = os.path.relpath(root, folder)
            parts = () if parts == "." else tuple(parts.split(os.sep))
            found += [(parts, os.path.join(root, name)) for name in sorted(files, key=str.lower)
                      if name.lower().endswith(EXTENSIONS)]
    return found


def _api():
    import clr

    clr.AddReference("Grasshopper")
    import Grasshopper

    return Grasshopper


def components_loaded() -> bool:
    from System import Guid

    return _api().Instances.ComponentServer.EmitObjectProxy(Guid(FIRST_COMPONENT)) is not None


def load_components(path) -> None:
    """Grasshopper must already be open."""
    if components_loaded():
        return
    if path is None:
        raise RuntimeError("The Grasshopper component library is not part of this installation.")
    from System import Array, Object
    from System.Reflection import BindingFlags

    gh = _api()
    server = gh.Instances.ComponentServer
    method = server.GetType().GetMethod("LoadGHA", BindingFlags.NonPublic | BindingFlags.Instance)
    if method is None:
        raise RuntimeError("This Grasshopper version cannot load the components for one session. "
                           "Install them with the setup program.")
    method.Invoke(server, Array[Object]([gh.Kernel.GH_ExternalFile(path), False]))
    if not components_loaded():
        raise RuntimeError("Grasshopper did not load the QGIS components; see Grasshopper's loading errors.")
    try:
        gh.Kernel.GH_ComponentServer.UpdateRibbonUI()
    except Exception:
        log.warning("The Grasshopper ribbon could not be refreshed", exc_info=True)


def active_document():
    canvas = _api().Instances.ActiveCanvas
    return canvas.Document if canvas is not None else None


def recompute() -> bool:
    document = active_document()
    if document is None:
        return False
    document.NewSolution(True)
    return True


def solver_enabled() -> bool:
    return bool(_api().Kernel.GH_Document.EnableSolutions)


def set_solver(enabled: bool) -> None:
    _api().Kernel.GH_Document.EnableSolutions = bool(enabled)
    if enabled:
        recompute()


def set_preview(mode: str) -> bool:
    document = active_document()
    if document is None:
        return False
    kinds = _api().Kernel.GH_PreviewMode
    document.PreviewMode = getattr(kinds, PREVIEW[mode])
    document.ExpirePreview(True) if hasattr(document, "ExpirePreview") else None
    return True


def selected_geometry():
    """Geometry output by the components and parameters selected on the Grasshopper
    canvas, as RhinoCommon geometry. Returns (list, count of items that are not geometry)."""
    import Rhino.Geometry as rg

    document = active_document()
    if document is None:
        return [], 0
    found, skipped = [], 0
    for item in document.SelectedObjects():
        item = getattr(item, "__implementation__", item)
        parameters = []
        if hasattr(item, "Params"):
            parameters = list(item.Params.Output)
        elif hasattr(item, "VolatileData"):
            parameters = [item]
        for parameter in parameters:
            parameter = getattr(parameter, "__implementation__", parameter)
            for goo in parameter.VolatileData.AllData(True):
                goo = getattr(goo, "__implementation__", goo)
                value = goo.ScriptVariable() if hasattr(goo, "ScriptVariable") else None
                value = getattr(value, "__implementation__", value)
                geometry = _as_geometry(rg, value)
                if geometry is None:
                    skipped += 1
                else:
                    found.append(geometry)
    return found, skipped


def _as_geometry(rg, value):
    if isinstance(value, rg.Point3d):
        return rg.Point(value)
    if isinstance(value, rg.Line):
        return rg.LineCurve(value)
    if isinstance(value, (rg.Circle, rg.Arc)):
        return rg.ArcCurve(value)
    if isinstance(value, rg.Polyline):
        return rg.PolylineCurve(value)
    if isinstance(value, rg.Rectangle3d):
        return rg.PolylineCurve(value.ToPolyline())
    if isinstance(value, rg.Box):
        return value.ToBrep()
    if isinstance(value, rg.Sphere):
        return value.ToBrep()
    return value if isinstance(value, rg.GeometryBase) else None


def open_definition(path: str):
    """Opens a definition on the canvas. Definitions can run code: call only on a user's request."""
    gh = _api()
    reader = gh.Kernel.GH_DocumentIO()
    if not reader.Open(path):
        raise RuntimeError(f"Grasshopper could not open {os.path.basename(path)}.")
    document = reader.Document
    gh.Instances.DocumentServer.AddDocument(document)
    if gh.Instances.ActiveCanvas is not None:
        gh.Instances.ActiveCanvas.Document = document
    document.Enabled = True
    document.NewSolution(False)
    return document
