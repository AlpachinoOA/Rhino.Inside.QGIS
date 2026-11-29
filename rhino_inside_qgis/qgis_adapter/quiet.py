"""Holding the QGIS map still while many layers change."""
from contextlib import contextmanager


@contextmanager
def quiet_map():
    """The QGIS map redraws for every layer that is added, changed or saved. With
    hundreds of layers, stopping and restarting that drawing is what takes the time."""
    from qgis.utils import iface

    canvas = iface.mapCanvas() if iface is not None else None
    if canvas is None or canvas.isFrozen():
        yield
        return
    canvas.stopRendering()
    canvas.freeze(True)
    try:
        yield
    finally:
        canvas.freeze(False)
        canvas.refresh()
