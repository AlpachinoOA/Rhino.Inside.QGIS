"""Connects the compiled Rhino plug-in to the controller.

The two sides share only a ``Func<string, string, string>`` stored as AppDomain
data, so they stay connected even if .NET loads them in separate contexts.
"""
import logging
import os

from .app import diagnostics
from .app.bridge import Bridge

log = logging.getLogger(__name__)
BRIDGE_KEY = "RhinoQgis.Bridge"
PANEL_GUID = "6b1f0a6e-2b3d-4d0e-9a6c-0f7a4c9b51d2"  # RqPanel in dotnet/RhinoQgis.Rhino
PLUGIN_GUID = "d2c4b7a1-5e90-4c3e-8f21-9a6b1d7e40c8"  # the plug-in itself, Plugin.cs


def installed_package() -> str:
    """The folder of the Rhino package the setup program installs, or ""."""
    folder = os.path.join(os.environ.get("APPDATA", ""), "McNeel", "Rhinoceros", "packages", "8.0",
                          "rhino-inside-qgis")
    return folder if os.path.isfile(os.path.join(folder, "manifest.txt")) else ""


class PanelHost:
    """The actions of the Rhino interface that need the real applications."""

    def __init__(self, controller, show_qgis, log_file, versions):
        self._controller = controller
        self._show_qgis = show_qgis
        self._log_file = log_file
        self._versions = versions
        self.bridge = Bridge(controller, self)
        self._delegate = None

    # -- Bridge host ---------------------------------------------------------
    def show_qgis(self):
        self._show_qgis()

    def _rhino(self):
        link = self._controller.link
        if link is None:
            raise RuntimeError("Open a link first.")
        return link.rhino

    def selected_uuids(self):
        return self._rhino().get_selection()

    def select_in_qgis(self, uuids, zoom):
        qgis_side = self._controller.link.qgis
        (qgis_side.zoom_to if zoom else qgis_side.set_selection)(uuids)

    def selection(self):
        rhino = self._rhino()
        count, shared = rhino.selection_text()
        result = {"count": count, "values": [{"key": k, "value": v, "varies": v is None}
                                             for k, v in shared.items()], "info": ""}
        uuids = rhino.get_selection()
        if count:
            # keys of the selected objects' layers, also those without a value yet
            link = self._controller.link
            paths = rhino.selected_layer_paths()
            known = set(shared)
            for info in link.layers:
                if info.rhino_path not in paths and info.rhino_path != "*":
                    continue
                for item in link.state.schema.for_table(info.table):
                    if item.status == "active" and item.direction != "ignore" and not item.key.startswith("@") \
                            and item.key not in known:
                        known.add(item.key)
                        result["values"].append({"key": item.key, "value": "", "varies": False})
        if len(uuids) == 1:
            result["info"] = self.describe(next(iter(uuids)))
        elif count:
            result["info"] = f"{len(uuids)} linked object(s) among {count} selected"
        return result

    def rename_selection_text(self, old, new):
        return self._rhino().rename_selection_text(old, new)

    def describe(self, uuid) -> str:
        """Sync state, kind, class and QGIS layer of one linked object."""
        link = self._controller.link
        record, mirrored, plan = link.describe_one(uuid)
        if record is None:
            return "Not linked."
        kind = "edit the shape in Rhino" if record.payload else "editable in QGIS and Rhino"
        if mirrored is None:
            status, layer = "not in QGIS yet", "-"
        else:
            status = "conflict" if plan.conflicts else "pending" if plan.actions else "in sync"
            layer = link.table_of(mirrored)
        return f"{record.geom_kind}: {status}\nQGIS layer: {layer}\n{kind}\nID: {uuid}"

    def set_selection_text(self, key, value):
        return self._rhino().set_selection_text(key, value)

    def diagnostics(self, path):
        diagnostics.export(path, self._controller, self._log_file(), self._versions())

    # -- .NET ------------------------------------------------------------------
    def connect(self):
        """Publishes the bridge. Needs a running Rhino."""
        from System import AppDomain, Func, String

        self._delegate = Func[String, String, String](self.bridge.handle)
        AppDomain.CurrentDomain.SetData(BRIDGE_KEY, self._delegate)

    def disconnect(self):
        if self._delegate is not None:
            from System import AppDomain

            AppDomain.CurrentDomain.SetData(BRIDGE_KEY, None)
            self._delegate = None

    def load_plugin(self):
        """Loads the plug-in Rhino already knows: the one setup installed."""
        import Rhino
        from System import Guid

        if not Rhino.PlugIns.PlugIn.LoadPlugIn(Guid(PLUGIN_GUID)) and not self._load_from_package():
            raise RuntimeError("The Rhino panel could not be loaded: " + (
                "the installed package did not load." if installed_package()
                else "the Rhino plug-in is not installed."))

    def _load_from_package(self):
        """Rhino registers a new package's plug-in only after its first start, so on the very first
        run it does not know the plug-in yet: load the installed file itself, which registers it."""
        import Rhino

        folder = installed_package()
        for version in sorted(os.listdir(folder), reverse=True) if folder else ():
            path = os.path.join(folder, version, "net7.0", "RhinoQgis.Rhino.rhp")
            if os.path.isfile(path):
                try:
                    result = Rhino.PlugIns.PlugIn.LoadPlugIn(path)
                    return bool(result[0] if isinstance(result, tuple) else result)
                except Exception:
                    log.exception("Could not load %s", path)
                return False
        return False

    def open_panel(self):
        import Rhino
        from System import Guid

        Rhino.UI.Panels.OpenPanel(Guid(PANEL_GUID))
