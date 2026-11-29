"""Changing how Rhino-owned shapes are drawn in QGIS. Display copies are derived
data: redrawing them is not an edit of either side. Needs QGIS and Rhino."""
from dataclasses import replace

from . import anchor, rebase
from .app.controller import HostError
from .core import linkstore
from .core.model import TEXT_KIND


def set_curve_accuracy(link, millimetres) -> int:
    """Stores the setting and redraws the linked curves. Returns how many were redrawn."""
    try:
        settings = replace(link.settings, curve_accuracy_mm=float(millimetres))
    except ValueError:
        raise HostError("E_DISPLAY", f"Choose 0 (automatic) or between {linkstore.MIN_CURVE_ACCURACY_MM} "
                                     "and 10,000 mm.")
    for layer in link.qgis.all_layers():
        if layer.isEditable() and layer.isModified():
            raise HostError("E_DISPLAY", f"Save or discard the edits in '{layer.name()}' first.")
    pending = link.preview()
    linked = set(link.state.baselines)
    if any(a.operation.uuid in linked for a in pending.actions) or any(c.uuid in linked for c in pending.conflicts):
        raise HostError("E_DISPLAY", "Push or pull until the linked objects match first.")
    previous = link.settings
    link._store_settings(settings)
    try:
        link.rhino.redraw_displays()
        before = {r.uuid: r for r in link.qgis.snapshot(linked) if r.payload}
        records = [r for r in link.rhino.snapshot(set(before)) if r.payload and r.geom_kind != TEXT_KIND
                   and r.geometry is not None and r.geometry.family == "line"] if before else []
        link.qgis.take_issues()
        anchor._write_qgis(link, records)
        rebase.accept_current(link, {r.uuid for r in records})
        link.rhino.take_issues()
    except Exception as error:
        link._store_settings(previous)
        link.rhino.redraw_displays()
        raise HostError("E_DISPLAY", f"The curves could not be redrawn: {error}")
    return len(records)
