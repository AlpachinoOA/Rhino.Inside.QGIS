"""The JSON interface the Rhino plugin uses (docs/06-UI.md, D-09).

Only text crosses the boundary, so the Rhino side could move to another process.
Every call returns {"ok": bool, ...}; nothing raises into .NET.
"""
import base64
import json
import logging

from ..core import compact
from . import suggestions
from ..core.session import ConfirmationRequired
from ..core.schema import PROPERTIES
from ..core.types import TYPES

log = logging.getLogger(__name__)
PROTOCOL = 1
GH_CALLS = frozenset((
    "info", "layers", "features", "identify", "attribute_values", "attribute_list", "revision",
    "convert_points", "write", "delete", "set_attribute", "define_attribute", "commit", "select",
    "table_read", "table_write", "add_layer", "map_extent", "styles", "filter_features", "raster_sample",
    "terrain", "convert_crs", "preview_changes", "raster_to_rhino", "raster_from_geometry", "import_shapefile", "read_shapefile", "calculate", "style", "selected_features", "referenced"))


def state_data(state) -> dict:
    return {
        "rhino": state.rhino_text, "running": state.is_running, "link": state.link_text,
        "status": state.link.value, "linked": bool(state.link_name), "summary": state.link_summary,
        "direction": state.live_direction, "selectionSync": state.selection_sync,
        "conflicts": [text for _, text in state.conflicts],
        "issues": [{"severity": i.severity.value, "code": i.code, "message": i.message,
                    "action": i.suggested_action, "uuid": i.uuid or "",
                    "fixes": [{"label": label, "key": key} for label, key in suggestions.fixes(i.code)]}
                   for i in state.issues[-100:]],
    }


class Bridge:
    """``host`` supplies the actions that need real applications: show_qgis(),
    select_in_qgis(uuids, zoom), selection() -> dict, set_selection_text(key, value),
    selected_uuids(), diagnostics(path)."""

    def __init__(self, controller, host):
        self._controller = controller
        self._host = host

    def handle(self, command: str, arguments: str = "") -> str:
        try:
            handler = getattr(self, "_cmd_" + command, None)
            if handler is None:
                raise ValueError(f"unknown command '{command}'")
            args = json.loads(arguments) if arguments else {}
            result = handler(**args) or {}
            result.setdefault("ok", True)
        except ConfirmationRequired as request:
            result = {"ok": False, "confirm": " ".join(request.reasons)}
        except Exception as error:  # an exception must not cross into .NET
            log.exception("Bridge command '%s' failed", command)
            result = {"ok": False, "error": str(error)}
        return json.dumps(result, ensure_ascii=False)

    def _outcome(self, done) -> dict:
        if done not in (None, False):
            return {"ok": True}
        issues = self._controller.state.issues
        return {"ok": False, "error": issues[-1].message if issues else "The action failed."}

    # -- state and link ------------------------------------------------------
    def _cmd_hello(self):
        return {"protocol": PROTOCOL, "types": list(TYPES), "properties": list(PROPERTIES)}

    def _cmd_state(self):
        data = state_data(self._controller.state)
        data["changes"] = getattr(self._controller, "changes", 0)
        data["savedAs"] = getattr(self._controller, "saved_as_path", lambda: "")()
        return {"state": data}

    def _cmd_crs_search(self, text=""):
        return {"results": self._controller.search_crs(text)}

    def _cmd_quick_options(self):
        found = self._controller.quick_link_options()
        if found is None:
            return self._outcome(None)
        return {"options": found}

    def _cmd_quick_link(self, request):
        return self._outcome(self._controller.quick_link(**request))

    def _cmd_open_link(self, path):
        reply = self._outcome(self._controller.open_link(path))
        offer = self._controller.link_offer()
        if offer:   # a decision the person should make: switch units, or bring QGIS's features into this model
            reply["offer"], reply["offer_command"] = offer
        return reply

    def _cmd_match_units(self):
        return self._outcome(self._controller.match_units_and_open())

    def _cmd_adopt_qgis(self):
        return self._outcome(self._controller.start_over_from_qgis())

    def _cmd_end_link(self):
        return self._outcome(self._controller.end_link())

    def _cmd_close_link(self):
        self._controller.close_link()

    def _cmd_preview(self):
        plan = self._controller.preview()
        if plan is None:
            return self._outcome(None)
        return {"empty": plan.is_empty, "summary": self._controller.state.link_summary}

    def _cmd_push(self, confirmed=False):
        return self._outcome(self._controller.push(confirmed))

    def _cmd_pull(self, confirmed=False):
        return self._outcome(self._controller.pull(confirmed))

    def _cmd_live(self, on, direction="", confirmed=False):
        return self._outcome(self._controller.set_live(on, direction, bool(confirmed)))

    def _cmd_selection_sync(self, on):
        self._controller.set_selection_sync(bool(on))

    # -- conflicts and issues --------------------------------------------------
    def _cmd_find_conflicts(self):
        self._controller.refresh_conflicts()

    def _cmd_resolve(self, index, choice, text=""):
        """``text`` guards against the list having changed since it was shown."""
        conflicts = self._controller.state.conflicts
        if not 0 <= index < len(conflicts) or (text and conflicts[index][1] != text):
            return {"ok": False, "error": "The conflict list changed. Look again."}
        return self._outcome(self._controller.resolve_conflict(conflicts[index][0], choice))

    def _cmd_resolve_many(self, items, choice):
        """``items``: [{"index", "text"}] as shown. All are checked before any is changed."""
        conflicts = self._controller.state.conflicts
        chosen = []
        for item in items:
            index = item.get("index", -1)
            if not 0 <= index < len(conflicts) or conflicts[index][1] != item.get("text"):
                return {"ok": False, "error": "The conflict list changed. Look again."}
            chosen.append(conflicts[index][0])
        done = 0
        for conflict in chosen:
            if not self._controller.resolve_conflict(conflict, choice):
                result = self._outcome(None)
                result["error"] = f"{done} of {len(chosen)} resolved. {result.get('error', '')}"
                return result
            done += 1
        return {"resolved": done}

    def _cmd_history(self, limit=100):
        return {"rows": [{"at": a, "action": b, "applied": c, "conflicts": d, "problems": e}
                         for a, b, c, d, e in self._controller.history(limit)]}

    def _cmd_clear_issues(self):
        self._controller.clear_issues()

    def _cmd_dismiss_issues(self, codes):
        self._controller.dismiss_issues(codes)

    def _cmd_diagnostics(self, path):
        self._host.diagnostics(path)

    # -- attribute list --------------------------------------------------------
    def _cmd_attributes(self):
        rows = self._controller.attribute_rows()
        return {"rows": [dict(vars(row)) for row in rows]}

    def _cmd_attribute_preview(self, action, args):
        change = self._controller.attribute_preview(action, **args)
        if change is None:
            return self._outcome(None)
        return {"text": change.text(), "blocked": bool(change.problems), "destructive": change.destructive}

    def _cmd_attribute_apply(self, action, args):
        return self._outcome(self._controller.attribute_apply(action, **args))

    def _cmd_approve_all(self):
        return {"count": self._controller.approve_all_attributes()}

    def _cmd_export(self, path, values=False):
        return self._outcome(self._controller.export_attributes(path, values=values))

    # -- layers and selected objects ---------------------------------------------
    def _cmd_layers(self):
        link = self._controller.link
        if link is None:
            return {"layers": []}
        settings = link.settings

        def count(table):
            try:
                return link.qgis.layers[table].featureCount()
            except (AttributeError, KeyError, RuntimeError):
                return -1

        return {"layers": [{"table": l.table, "family": l.family,
                            "rhinoPath": compact.LABEL if l.rhino_path == compact.ANY else l.rhino_path,
                            "count": count(l.table),
                            "direction": settings.layer_directions.get(l.table, "both")} for l in link.layers],
                "crs": settings.crs, "verticalCrs": settings.vertical_crs, "origin": list(settings.origin),
                "rotation": settings.rotation, "units": settings.rhino_units, "display": settings.proxy_mode,
                "quality": settings.quality, "autoSave": settings.auto_commit, "downsamplePictures": settings.downsample_pictures,
                "curveAccuracy": settings.curve_accuracy_mm, "curves": settings.curves, "allLayers": settings.all_layers}

    # -- link settings and the layers it covers ------------------------------------
    def _cmd_use_this_file(self):
        return self._outcome(self._controller.use_this_rhino_file())

    def _cmd_auto_save(self, on):
        return self._outcome(self._controller.set_auto_commit(bool(on)))

    def _cmd_downsample_pictures(self, on):
        return self._outcome(self._controller.set_downsample_pictures(bool(on)))

    def _cmd_layer_direction(self, table, direction):
        return self._outcome(self._controller.set_layer_direction(table, direction))

    def _cmd_curve_accuracy(self, millimetres):
        return self._outcome(self._controller.set_curve_accuracy(float(millimetres)))

    def _cmd_add_layer(self, family, rhino_path=""):
        return self._outcome(self._controller.add_linked_layer(family, rhino_path.strip()))

    def _cmd_move_layer(self, old_path, new_path):
        return self._outcome(self._controller.move_rhino_layer(old_path, new_path.strip()))

    def _cmd_unlink_layer(self, rhino_path):
        return self._outcome(self._controller.unlink_rhino_layer(rhino_path))

    def _cmd_send_new_fields(self):
        return {"count": self._controller.send_new_fields()}

    # -- anchor ---------------------------------------------------------------
    def _cmd_anchor_preview(self, request):
        plan = self._controller.preview_anchor(**request)
        if plan is None:
            return self._outcome(None)
        return {"text": plan.text()}

    def _cmd_anchor_apply(self, request):
        return self._outcome(self._controller.move_anchor(**request))

    def _cmd_earth_anchor(self):
        found = self._controller.rhino_earth_anchor()
        if found is None:
            issues = self._controller.state.issues
            if issues and issues[-1].severity.value == "error":
                return self._outcome(None)
            return {"found": False}
        return {"found": True, "model_point": list(found["model_point"]), "map_point": list(found["map_point"]),
                "rotation": found["rotation"]}

    def _cmd_selection(self):
        return self._host.selection()

    def _cmd_set_selection_text(self, key, value=None):
        return {"changed": self._host.set_selection_text(key, value)}

    def _cmd_rename_selection_key(self, old, new):
        return {"changed": self._host.rename_selection_text(old, new)}

    # -- Grasshopper -------------------------------------------------------------
    def _cmd_gh(self, call, args=None):
        """Dispatches to GhService; only the names listed here can be called."""
        if call not in GH_CALLS:
            raise ValueError(f"unknown Grasshopper call '{call}'")
        if call in ("raster_to_rhino", "raster_from_geometry"):
            return {"result": self._gh_raster(call, dict(args or {}))}
        if call == "read_shapefile":
            return {"result": self._cmd_read_shapefile(**dict(args or {}))}
        if call == "import_shapefile":
            return {"result": self._cmd_import_shapefile(**dict(args or {}))}
        if call == "add_layer" and (args or {}).get("apply"):
            result = self._controller.grasshopper().add_layer(**args)
            if result["applied"]:
                self._controller.layers_changed(f"'{result['table']}' was added from Grasshopper.")
            return {"result": result}
        result = getattr(self._controller.grasshopper(), call)(**(args or {}))
        return {"result": result}

    def _cmd_read_shapefile(self, path, limit=20000):
        """For Grasshopper: each feature's shapes in the stored form, and its values."""
        reading = self._controller.read_shapefile(path, int(limit))
        features = [{"geometry": [base64.b64encode(self._controller.rhino_encode(p.geometry)).decode("ascii")
                                  for p in feature.pieces],
                     "values": [feature.values.get(key) for key in reading.keys]}
                    for feature in reading.features]
        return {"keys": reading.keys, "features": features, "problems": reading.problems, "notes": reading.notes}

    def _cmd_import_shapefile(self, path):
        result = self._controller.import_into_rhino([path])
        if result is None:
            issues = self._controller.state.issues
            raise ValueError(issues[-1].message if issues else "The shapefile could not be imported.")
        return result

    def _gh_raster(self, call, args):
        self._controller.grasshopper()  # refuses without a running Rhino and an open link
        if call == "raster_to_rhino":
            result = self._controller.raster("to_rhino", name=args["name"])
        else:
            blobs = [base64.b64decode(text) for text in args["geometry"]]
            result = self._controller.raster("heights_to_qgis", spacing=args["spacing"], name=args["name"],
                                             shapes=self._controller.link.rhino.geometry_from(blobs))
        if result is None:
            issues = self._controller.state.issues
            raise ValueError(issues[-1].message if issues else "The raster could not be made.")
        return result

    def _cmd_arcify(self, tolerance, apply=False, where="rhino"):
        report = self._controller.arcify(where, tolerance, apply)
        if report is None:
            return self._outcome(None)
        return {"text": report.text(), "changed": report.changed, "applied": report.applied}

    def _cmd_show_qgis(self):
        self._host.show_qgis()

    def _cmd_select_in_qgis(self, zoom=False):
        uuids = self._host.selected_uuids()
        if not uuids:
            return {"ok": False, "error": "No linked object is selected."}
        self._host.select_in_qgis(uuids, bool(zoom))
        return {"count": len(uuids)}
