"""Runs inside QGIS desktop via --code: M1 spike, basemap check, then a normal quit.

Paths come from environment variables set by m1_run_cycles.py.
"""
import json
import os
import runpy
import sys
import traceback

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import QTimer
from qgis.utils import iface

SPIKE = os.environ["RQ_SPIKE"]
OUT = os.environ["RQ_CYCLE_OUT"]
state = {"load_passed": False, "basemap": None, "quit_signal": False, "core_disposed": None}


def save():
    with open(OUT, "w", encoding="utf-8") as handle:
        json.dump(state, handle, indent=2)


def basemap_check():
    """Fetch and render one OpenStreetMap view through QGIS networking."""
    from qgis.core import (QgsBlockingNetworkRequest, QgsMapRendererSequentialJob,
                           QgsMapSettings, QgsRasterLayer, QgsRectangle)
    from qgis.PyQt.QtCore import QSize, QUrl
    from qgis.PyQt.QtNetwork import QNetworkRequest

    request = QgsBlockingNetworkRequest()
    error = request.get(QNetworkRequest(QUrl("https://tile.openstreetmap.org/2/2/1.png")))
    layer = QgsRasterLayer("type=xyz&url=https://tile.openstreetmap.org/{z}/{x}/{y}.png&zmin=0&zmax=19",
                           "osm", "wms")
    settings = QgsMapSettings()
    settings.setLayers([layer])
    settings.setDestinationCrs(layer.crs())
    settings.setExtent(QgsRectangle(3150000, 4950000, 3300000, 5100000))
    settings.setOutputSize(QSize(256, 256))
    job = QgsMapRendererSequentialJob(settings)
    job.start()
    job.waitForFinished()
    image = job.renderedImage()
    colors = {image.pixel(x, y) for x in range(0, 256, 4) for y in range(0, 256, 4)}
    return {"https_ok": error == QgsBlockingNetworkRequest.NoError,
            "https_bytes": len(request.reply().content()),
            "layer_valid": layer.isValid(), "distinct_colors": len(colors)}


def on_quit():
    # connected after the spike's dispose slot, so it observes the result
    state["quit_signal"] = True
    state["core_disposed"] = getattr(sys, "_rq_core", None) is None
    save()


def run():
    try:
        result = runpy.run_path(SPIKE, run_name="__main__")
        state["load_passed"] = bool(result.get("result"))
        if os.environ.get("RQ_BASEMAP") == "1":
            state["basemap"] = basemap_check()
    except BaseException:
        state["error"] = traceback.format_exc()
    finally:
        QgsApplication.instance().aboutToQuit.connect(on_quit)
        save()
        QTimer.singleShot(2000, iface.actionExit().trigger)


QTimer.singleShot(2000, run)
