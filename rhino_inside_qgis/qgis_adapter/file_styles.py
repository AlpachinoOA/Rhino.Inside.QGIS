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


def has(path, table) -> bool:
    """Whether the file holds a default style for the layer."""
    try:
        with closing(sqlite3.connect(path, timeout=10)) as db:
            return bool(db.execute("select 1 from layer_styles where f_table_name=? and useAsDefault=1",
                                   (table,)).fetchone())
    except sqlite3.Error:
        return False


def store_all(path, layers, report=None) -> None:
    """``layers``: {table: layer}. Saving hundreds of styles one by one took minutes:
    QGIS saves one, which makes its table, and the rest are written in one transaction."""
    from qgis.PyQt.QtXml import QDomDocument

    try:
        wanted = [(table, layer) for table, layer in layers.items() if not _someone_elses(path, table)]
        if not wanted:
            return
        first_table, first_layer = wanted[0]
        if not store(path, first_table, first_layer) or len(wanted) == 1:
            return
        rows = []
        for number, (table, layer) in enumerate(wanted[1:]):
            if report is not None and number % 20 == 0:
                report("Storing the layer styles", number, len(wanted))
            document = QDomDocument("qgis")
            layer.exportNamedStyle(document)
            rows.append((table, document.toString()))
        with closing(sqlite3.connect(path, timeout=30)) as db, db:
            columns = [row[1] for row in db.execute("pragma table_info(layer_styles)")]
            pattern = db.execute("select * from layer_styles where f_table_name=? and useAsDefault=1",
                                 (first_table,)).fetchone()
            template = dict(zip(columns, pattern))
            insert = (f"insert into layer_styles ({','.join(columns)}) "
                      f"values ({','.join('?' * len(columns))})")
            for table, style in rows:
                db.execute("delete from layer_styles where f_table_name=? and description=?", (table, OURS))
                row = dict(template, id=None, f_table_name=table, styleName=table, styleQML=style, styleSLD="")
                db.execute(insert, [row[name] for name in columns])
    except Exception:  # the link works without it
        log.warning("The layer styles were not stored in the file", exc_info=True)
