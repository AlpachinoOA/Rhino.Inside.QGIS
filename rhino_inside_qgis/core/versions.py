"""Versions this build was tested with (V-22). Other versions are allowed but reported."""

TESTED_QGIS = ((3, 40),)
TESTED_RHINO = ((8, 32),)
TESTED_TEXT = "QGIS 3.40 LTR with Rhino 8.32 on Windows 11"


def major_minor(text: str):
    """(major, minor) of a version string such as '3.40.15-Bratislava', or None."""
    parts = str(text).split("-")[0].split(".")
    try:
        return int(parts[0]), int(parts[1])
    except (ValueError, IndexError):
        return None


def untested(qgis: str = "", rhino: str = ""):
    """Readable notes for versions outside the tested set; empty when all were tested."""
    notes = []
    for name, text, tested in (("QGIS", qgis, TESTED_QGIS), ("Rhino", rhino, TESTED_RHINO)):
        if text and major_minor(text) not in tested:
            notes.append(f"{name} {text} has not been tested with this version of the plugin.")
    return notes
