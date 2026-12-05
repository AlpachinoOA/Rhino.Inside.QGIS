"""Link metadata kept in non-spatial ``rq_`` tables inside the GeoPackage.

Only these metadata tables are touched with sqlite3. Features are always written
through QGIS and its edit buffer.
"""
import json
import os
import sqlite3
from contextlib import closing
from dataclasses import asdict, dataclass, field
from typing import Mapping, Dict, List, Tuple

from .compact import ANY
from . import validate
from .reconcile import Baseline, SideBaseline
from .schema import Registry
from .transform import LinkFrame

SCHEMA_VERSION = 2  # 2 added the attribute list (rq_schema)
NEW_KEY_POLICIES = ("ask", "add")
PROXY_MODES = ("surface", "footprint", "centroid")
QUALITIES = ("draft", "standard", "fine")
MIN_CURVE_ACCURACY_MM = 0.01
LAYER_DIRECTIONS = ("both", "to_qgis", "to_rhino", "off")


class LinkStoreError(Exception):
    pass


@dataclass(frozen=True)
class LinkSettings:
    link_id: str
    crs: str
    origin: Tuple[float, float, float]
    unit_scale: float  # Rhino units per CRS unit
    rhino_units: str
    tolerance: float  # change-detection tolerance in CRS units
    proxy_mode: str = "surface"  # surface | footprint
    quality: str = "standard"  # draft | standard | fine
    new_keys: str = "ask"  # what to do with new keys and fields: ask | add
    adopt_fields: bool = False  # set by migration: existing fields join the list as active
    vertical_crs: str = ""  # the vertical system of heights, if any
    z_unit_scale: float = 0.0  # Rhino units per height unit; 0 = same as unit_scale (older links)
    rotation: float = 0.0  # degrees, counter-clockwise: how the model is turned on the map
    rhino_file: str = ""  # the .3dm the link was last used with
    # sync objects on every Rhino layer, adding QGIS layers as needed
    all_layers: bool = False
    curves: bool = False  # layers can hold true arcs (links made since curves exist)
    # how far a curve's display copy may stray from the curve; 0 = by the quality setting
    curve_accuracy_mm: float = 0.0
    auto_commit: bool = False  # save what a sync writes into QGIS
    downsample_pictures: bool = False  # QGIS gets large Rhino pictures made smaller (4096 pixels a side)
    draw_by_height: bool = False  # QGIS draws higher things on top (new links switch it on)
    compact_paths: list = field(default_factory=list)  # Rhino layers of a compact link
    layer_directions: Mapping[str, str] = field(default_factory=dict)  # table -> restricted direction

    def __post_init__(self):
        # settings can come from someone else's file: an absurd value must not be used
        validate.identifier(self.link_id, "link id")
        validate.text(self.crs, "coordinate system")
        validate.text(self.rhino_units, "units", 100)
        if len(self.origin) != 3:
            raise ValueError("origin must have three numbers")
        for value in self.origin:
            validate.number(value, "origin")
        validate.number(self.unit_scale, "unit scale", low=0, high=1e12)
        validate.number(self.tolerance, "tolerance", low=0, high=1.0)
        validate.text(self.vertical_crs, "vertical coordinate system", empty=True)
        validate.text(self.rhino_file, "Rhino file", empty=True)
        validate.number(self.curve_accuracy_mm, "curve accuracy")
        if self.curve_accuracy_mm != 0 and not MIN_CURVE_ACCURACY_MM <= self.curve_accuracy_mm <= 10_000:
            raise ValueError("the curve accuracy is out of range")
        if not isinstance(self.all_layers, bool):
            raise ValueError("invalid layer setting")
        if not isinstance(self.curves, bool):
            raise ValueError("invalid curve setting")
        if not isinstance(self.downsample_pictures, bool):
            raise ValueError("invalid picture setting")
        if not isinstance(self.auto_commit, bool) or not isinstance(self.layer_directions, dict):
            raise ValueError("invalid sync settings")
        for table, direction in self.layer_directions.items():
            validate.table_name(table)
            if direction not in LAYER_DIRECTIONS:
                raise ValueError("unknown layer direction")
        validate.number(self.rotation, "rotation")
        if abs(self.rotation) > 360:
            raise ValueError("rotation is out of range")
        if self.z_unit_scale != 0:
            validate.number(self.z_unit_scale, "height scale", low=0, high=1e12)
        if not isinstance(self.adopt_fields, bool):
            raise ValueError("invalid migration flag")
        if self.proxy_mode not in PROXY_MODES or self.quality not in QUALITIES:
            raise ValueError("unknown proxy mode or quality")
        if not isinstance(self.compact_paths, list):
            raise ValueError("compact_paths must be a list")
        for path in self.compact_paths:
            validate.rhino_path(path)
        if self.new_keys not in NEW_KEY_POLICIES:
            raise ValueError("unknown policy for new keys")

    @property
    def frame(self) -> LinkFrame:
        return LinkFrame(tuple(self.origin), self.unit_scale, self.z_unit_scale or None, self.rotation)


@dataclass(frozen=True)
class LinkedLayer:
    table: str
    family: str
    rhino_path: str

    def __post_init__(self):
        validate.table_name(self.table)
        validate.family(self.family)
        if self.rhino_path != ANY:  # a compact layer: each feature names its own
            validate.rhino_path(self.rhino_path)


@dataclass
class LinkState:
    baselines: Dict[str, Baseline] = field(default_factory=dict)
    object_ids: Dict[str, List[str]] = field(default_factory=dict)  # Rhino ids at last sync
    feature_ids: Dict[str, int] = field(default_factory=dict)  # QGIS fids at last sync
    schema: Registry = field(default_factory=Registry)
    # what the file already holds, so that a save writes only what changed:
    # uuid -> (baseline, object ids, feature id)
    written: Dict[str, tuple] = field(default_factory=dict)


def _connect(path):
    return sqlite3.connect(path, timeout=10)


def backup(path: str, suffix: str = ".bak") -> str:
    """A consistent copy made through SQLite, safe while the file is open elsewhere."""
    target, number = path + suffix, 2
    while os.path.exists(target):
        target, number = f"{path}{suffix}{number}", number + 1
    with closing(_connect(path)) as source, closing(sqlite3.connect(target)) as copy:
        source.backup(copy)
    return target


# a GeoPackage data type of our own: GDAL, and so QGIS, then does not offer these as layers
INTERNAL_DATA_TYPE = "rhinoqgis-internal"


def hide_internal_tables(db) -> None:
    """Lists the link's own tables in gpkg_contents under our data type. Without this,
    opening the file shows them as broken layers."""
    if not db.execute("select 1 from sqlite_master where name='gpkg_contents'").fetchone():
        return
    names = db.execute("select name from sqlite_master where type='table' and name like 'rq!_%' "
                       "escape '!'").fetchall()
    db.executemany("insert or ignore into gpkg_contents (table_name, data_type, identifier) values (?, ?, ?)",
                   [(name, INTERNAL_DATA_TYPE, name) for (name,) in names])


def _create_schema_table(db):
    db.execute("create table if not exists rq_schema (attr_id text primary key, data text not null)")


def _migrate(path: str) -> None:
    """Forward-only, after a backup."""
    with closing(_connect(path)) as db:
        try:
            version, text = db.execute("select schema_version, settings from rq_link").fetchone()
        except (sqlite3.Error, TypeError):
            return  # not a link: load() explains
    if version != 1:
        return
    try:
        backup(path, ".v1.bak")
        with closing(_connect(path)) as db, db:
            data = json.loads(text)
            data["adopt_fields"] = True
            _create_schema_table(db)
            db.execute("update rq_link set schema_version=2, settings=?", (json.dumps(data),))
    except (ValueError, TypeError, RecursionError, sqlite3.Error, OSError) as error:
        raise LinkStoreError(f"This older link could not be upgraded: {error}")


def save_settings(path: str, settings: LinkSettings) -> None:
    with closing(_connect(path)) as db, db:
        db.execute("update rq_link set settings=?", (json.dumps(asdict(settings)),))


def add_layer(path: str, info: "LinkedLayer") -> None:
    with closing(_connect(path)) as db, db:
        db.execute("insert into rq_layers values (?, ?, ?)", (info.table, info.family, info.rhino_path))


def create(path: str, settings: LinkSettings, layers: List[LinkedLayer], schema: Registry = None) -> None:
    with closing(_connect(path)) as db, db:
        if db.execute("select 1 from sqlite_master where name='rq_link'").fetchone():
            raise LinkStoreError("This GeoPackage already contains a link.")
        db.execute("create table rq_link (schema_version integer not null, settings text not null)")
        db.execute("create table rq_layers (table_name text primary key, family text, rhino_path text)")
        db.execute("create table rq_baseline (uuid text primary key, data text not null)")
        _create_schema_table(db)
        db.executemany("insert into rq_schema values (?, ?)", _schema_rows(schema or Registry()))
        db.execute("insert into rq_link values (?, ?)", (SCHEMA_VERSION, json.dumps(asdict(settings))))
        db.executemany("insert into rq_layers values (?, ?, ?)",
                       [(l.table, l.family, l.rhino_path) for l in layers])
        hide_internal_tables(db)


def _schema_rows(schema):
    return [(row["attr_id"], json.dumps(row)) for row in schema.to_rows()]


def load(path: str):
    """Returns (settings, layers, state)."""
    _migrate(path)
    with closing(_connect(path)) as db:
        try:
            version, text = db.execute("select schema_version, settings from rq_link").fetchone()
        except (sqlite3.Error, TypeError):
            raise LinkStoreError("This GeoPackage is not a link: it has no Rhino.Inside link settings. If it holds map data, bring it in with 'Import map file' or make a New link with it.")
        if version != SCHEMA_VERSION:
            raise LinkStoreError(f"Link schema {version} is not supported by this plugin version.")
        try:
            data = json.loads(text)
            data["origin"] = tuple(data["origin"])
            settings = LinkSettings(**data)
            settings.frame  # validates numbers from an untrusted file
            layers = [LinkedLayer(*row) for row in db.execute(
                "select table_name, family, rhino_path from rq_layers order by table_name")]
            if len(layers) > validate.MAX_LAYERS or len({l.table.lower() for l in layers}) != len(layers):
                raise ValueError("too many or repeated layers")
            state = LinkState()
            for uuid, blob in db.execute("select uuid, data from rq_baseline"):
                validate.text(uuid, "identity", 64)
                item = json.loads(blob)
                sides = [SideBaseline(**item[side]) for side in ("qgis", "rhino")]
                for side in sides:
                    validate.text(side.geom_hash, "geometry hash", validate.MAX_TEXT * 100)
                    validate.hashes(side.attr_hashes)
                state.baselines[uuid] = Baseline(*sides)
                state.object_ids[uuid] = [validate.text(i, "object id", 64) for i in item.get("object_ids", [])]
                if item.get("fid") is not None:
                    state.feature_ids[uuid] = int(item["fid"])
            state.schema = Registry.from_rows(
                json.loads(blob) for _, blob in db.execute("select attr_id, data from rq_schema"))
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError, OverflowError,
                sqlite3.Error) as error:
            raise LinkStoreError(f"The link data is damaged: {error}")
    return settings, layers, state


HISTORY_KEPT = 500


def set_layers(path: str, layers: List["LinkedLayer"]) -> None:
    with closing(_connect(path)) as db, db:
        db.execute("delete from rq_layers")
        db.executemany("insert into rq_layers values (?, ?, ?)",
                       [(l.table, l.family, l.rhino_path) for l in layers])


def add_history(path: str, at: str, action: str, applied: int, conflicts: int, problems: int) -> None:
    """Counts only: the history never holds object data."""
    with closing(_connect(path)) as db, db:
        db.execute("create table if not exists rq_history (at text, action text, applied integer, "
                   "conflicts integer, problems integer)")
        db.execute("insert into rq_history values (?, ?, ?, ?, ?)", (at, action, applied, conflicts, problems))
        hide_internal_tables(db)
        db.execute("delete from rq_history where rowid <= (select max(rowid) from rq_history) - ?",
                   (HISTORY_KEPT,))


def history(path: str, limit: int = HISTORY_KEPT) -> List[tuple]:
    """Newest first: (time, action, applied, conflicts, problems)."""
    with closing(_connect(path)) as db:
        if not db.execute("select 1 from sqlite_master where name='rq_history'").fetchone():
            return []
        rows = db.execute("select at, action, applied, conflicts, problems from rq_history "
                          "order by rowid desc limit ?", (limit,)).fetchall()
    return [(str(a)[:40], str(b)[:200], int(c or 0), int(d or 0), int(e or 0)) for a, b, c, d, e in rows]


def mark_open(path: str) -> bool:
    """Notes that a session is using the link. True when the last one never closed it."""
    with closing(_connect(path)) as db, db:
        db.execute("create table if not exists rq_session (open integer not null)")
        row = db.execute("select open from rq_session").fetchone()
        db.execute("delete from rq_session")
        db.execute("insert into rq_session values (1)")
        hide_internal_tables(db)  # also repairs links made by earlier versions
    return bool(row and row[0])


def mark_closed(path: str) -> None:
    with closing(_connect(path)) as db, db:
        db.execute("update rq_session set open=0")


def save_state(path: str, state: LinkState) -> None:
    """Writes the baselines that changed since the last save, and the attribute list."""
    rows, current = [], {}
    for uuid, baseline in state.baselines.items():
        entry = (baseline, tuple(state.object_ids.get(uuid, ())), state.feature_ids.get(uuid))
        current[uuid] = entry
        old = state.written.get(uuid)
        if old is not None and old[0] is entry[0] and old[1:] == entry[1:]:
            continue
        rows.append((uuid, json.dumps({
            "qgis": {"geom_hash": baseline.qgis.geom_hash, "attr_hashes": dict(baseline.qgis.attr_hashes)},
            "rhino": {"geom_hash": baseline.rhino.geom_hash, "attr_hashes": dict(baseline.rhino.attr_hashes)},
            "object_ids": state.object_ids.get(uuid, []),
            "fid": state.feature_ids.get(uuid)})))
    with closing(_connect(path)) as db, db:  # one transaction
        if not state.written:
            db.execute("delete from rq_baseline")
        gone = [(uuid,) for uuid in set(state.written) - set(current)]
        db.executemany("delete from rq_baseline where uuid=?", gone + [(row[0],) for row in rows])
        db.executemany("insert into rq_baseline values (?, ?)", rows)
        db.execute("delete from rq_schema")
        db.executemany("insert into rq_schema values (?, ?)", _schema_rows(state.schema))
    state.written = current  # only after the transaction succeeded
