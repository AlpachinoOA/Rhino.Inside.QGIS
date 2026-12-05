"""Buttons that mend a problem, the same in the QGIS dock and in Rhino's panel.

``fixes(code)`` gives (label, key) pairs; each interface runs the key with its own means. Only actions that are safe to offer
(they preview, or ask first) are listed here.
"""

LIVE_BACK = [("Go live (review first)", "go_live"), ("Preview the changes", "preview"),
             ("Apply QGIS \u2192 Rhino", "push"), ("Apply Rhino \u2192 QGIS", "pull")]

FIXES = {
    "W_LIVE_PAUSED": LIVE_BACK,
    "E_LIVE": LIVE_BACK,
    "W_NOT_RUNNING": [("Start Rhino", "start_rhino")],
    "W_SAVED_AS": [("Use this Rhino file for the link", "use_file")],
}


def fixes(code):
    return list(FIXES.get(code, ()))
