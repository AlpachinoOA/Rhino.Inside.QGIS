"""What a height means: common vertical systems to choose from, and the words that say what Z is.

The numbers are EPSG codes of vertical systems. The window offers only those that QGIS in use knows
and treats as vertical, so a code that a QGIS version lacks is simply not listed.
"""

# (code, what it is, where it is used)
SUGGESTIONS = (
    ("EPSG:5703", "NAVD88 height (metres)", "United States, Canada"),
    ("EPSG:6360", "NAVD88 height (US survey feet)", "United States"),
    ("EPSG:5702", "NGVD29 height (US survey feet)", "United States, older data"),
    ("EPSG:5701", "ODN height (metres)", "Great Britain"),
    ("EPSG:5621", "EVRF2007 height (metres)", "Europe"),
    ("EPSG:7837", "DHHN2016 height (metres)", "Germany"),
    ("EPSG:5705", "Baltic 1977 height (metres)", "Eastern Europe, Finland"),
    ("EPSG:5710", "Oostende height (metres)", "Belgium"),
    ("EPSG:5773", "EGM96 geoid height (metres)", "worldwide, GPS-derived"),
    ("EPSG:3855", "EGM2008 geoid height (metres)", "worldwide, GPS-derived"),
    ("EPSG:5714", "Mean sea level height (metres)", "when only 'sea level' is known"),
)


def meaning(vertical_name: str, unit: str) -> str:
    """One line that says what Z is, for the window and the panel."""
    if vertical_name:
        return f"Heights are {vertical_name}."
    if unit:
        return f"Heights are measured in {unit}; which level they start from is not recorded."
    return "Heights are in the map's unit; which level they start from is not recorded."
