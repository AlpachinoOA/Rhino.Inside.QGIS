"""Bake: geometry selected in Grasshopper becomes new features of a linked layer
(docs/09-GRASSHOPPER.md, QGIS toolbar). Previewed before anything is written."""
import base64


def bake(service, rhino, table, geometry, apply=False):
    """``service`` is the GhService; ``rhino.encode(geometry)`` gives the stored form.
    Shapes that do not fit the layer are counted, not written. Returns a dict."""
    items, rejected = [], []
    for index, shape in enumerate(geometry):
        blob = base64.b64encode(rhino.encode(shape)).decode("ascii")
        item = {"slot": f"bake:{index}", "geometry": [blob], "attributes": {}}
        try:
            service.write("bake", table, [item], mode="disabled", apply=False)
        except ValueError as error:
            rejected.append(str(error))
            continue
        items.append(item)
    result = {"fit": len(items), "rejected": len(rejected), "reasons": sorted({r.split(": ", 1)[-1]
                                                                                for r in rejected})[:3],
              "applied": False, "problems": []}
    if apply and items:
        done = service.write("bake", table, items, mode="disabled", apply=True)
        result["applied"], result["problems"] = done["applied"], done["problems"]
    return result
