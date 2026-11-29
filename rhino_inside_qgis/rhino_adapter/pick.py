"""Picking points in the Rhino window, and Rhino's own Earth anchor. Import only while
Rhino is running."""
import Rhino


def pick_point(prompt: str):
    """The picked point, with Rhino's object snaps, or None when cancelled."""
    result, point = Rhino.Input.RhinoGet.GetPoint(prompt, False)
    if result != Rhino.Commands.Result.Success:
        return None
    return (point.X, point.Y, point.Z)


def earth_anchor():
    """None when the document has no Earth location, else its model point, latitude,
    longitude, elevation in metres and the model direction of true north."""
    anchor = Rhino.RhinoDoc.ActiveDoc.EarthAnchorPoint
    if not anchor.EarthLocationIsSet():
        return None
    base, north = anchor.ModelBasePoint, anchor.ModelNorth
    return {"model_point": (base.X, base.Y, base.Z), "latitude": anchor.EarthBasepointLatitude,
            "longitude": anchor.EarthBasepointLongitude, "elevation": anchor.EarthBasepointElevation,
            "north": (north.X, north.Y)}
