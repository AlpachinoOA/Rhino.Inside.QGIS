"""Buttons that mend a problem, the same in the QGIS dock and in Rhino's panel.

``fixes(code)`` gives (label, key) pairs; each interface runs the key with its own means. Only actions that are safe to offer
(they preview, or ask first) are listed here. "dismiss" removes the problem from the list; it changes nothing else.
"""

LIVE_BACK = [("Go live (review first)", "go_live"), ("Preview the changes", "preview"),
             ("Apply QGIS → Rhino", "push"), ("Apply Rhino → QGIS", "pull")]

FIXES = {
    "W_LIVE_PAUSED": LIVE_BACK,
    "E_LIVE": LIVE_BACK,
    "W_NOT_RUNNING": [("Start Rhino", "start_rhino")],
    "W_SAVED_AS": [("Use this Rhino file for the link", "use_file")],
    "E_LINK_UNITS": [("Switch the model to the link's units and open", "match_units")],
    "W_MODEL_MISMATCH": [("Bring the QGIS features into this model", "adopt_qgis")],
    "W_FAR_FROM_ORIGIN": [("Place the model on the map…", "place_model")],
}
# a note that only informs, or a warning that needs nothing from you, can be dismissed
DISMISSIBLE_PREFIXES = ("I_", "W_FAR_FROM_ORIGIN", "W_PROXY_EDITED", "W_SKIPPED_FEATURES", "W_UNTESTED_VERSION", "W_LIVE_PAUSED")


def fixes(code):
    found = list(FIXES.get(code, ()))
    if code.startswith(DISMISSIBLE_PREFIXES):
        found.append(("Dismiss", "dismiss"))
    return found
