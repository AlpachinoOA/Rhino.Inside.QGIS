"""Layer styles stored inside the link file, so that the GeoPackage looks the same,
3D view included, when it is opened in another project or on another computer."""
import logging
import sqlite3
from contextlib import closing

log = logging.getLogger(__name__)

OURS = "Rhino.Inside.QGIS"


def _someone_elses(path, table) -> bool:
    """Whether the file already holds a default style for the layer that the user saved."""
    with closing(sqlite3.connect(path, timeout=10)) as db:
        if not db.execute("select 1 from sqlite_master where name='layer_styles'").fetchone():
            return False
        rows = db.execute("select description from layer_styles where f_table_name=? and useAsDefault=1",
                          (table,)).fetchall()
    return any(description != OURS for (description,) in rows)


def store(path, table, layer) -> bool:
    """Saves the layer's current look as the file's default for it. A default the user
    saved stays."""
    try:
        if _someone_elses(path, table):
            return False
        save = getattr(layer, "saveStyleToDatabaseV2", None)
        if save is not None:
            outcome = save(table, OURS, True, "")
            message = outcome[1] if isinstance(outcome, tuple) else ""
        else:
            message = layer.saveStyleToDatabase(table, OURS, True, "")
        if message:
            log.warning("The style of %s was not stored in the file: %s", table, message)
        return not message
    except Exception:  # the link works without it
        log.warning("The style of %s was not stored in the file", table, exc_info=True)
        return False
