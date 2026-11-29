"""QGIS plugin entry. Loading it must never start Rhino or touch .NET (R-01)."""
import logging
import os

from qgis.core import Qgis, QgsMapLayerType
from qgis.PyQt.QtCore import Qt, QTimer
from qgis.PyQt.QtWidgets import QAction, QFileDialog, QInputDialog

from . import logs
from .app.controller import Controller
from .core import versions
from .core.model import Issue, Severity
from .host import exit_guard
from .host import runtime_files
from .host.rhino_host import RhinoHost, runtime_root
from .link_factory import LinkFactory
from .rhino_panel_host import PanelHost, plugin_file
from .settings import Settings
from .ui_qgis.dock import RhinoDock, tr
from .ui_qgis.grasshopper_menu import GrasshopperMenu
from .ui_qgis.progress import Progress

MENU = "Rhino.Inside"
LIVE_TICK_MS = 100


class RhinoInsidePlugin:
    def __init__(self, iface):
        self.iface = iface
        self.controller = None
        self.dock = None
        self.rhino_panel = None
        self.actions = []
        self._toolbar = None
        self._unsubscribe = None
        self._live_timer = None
        self.panel_host = None
        self._plugin_loaded = False
        self._layer_actions = []
        self._versions_checked = False

    def initGui(self):
        log = logs.configure()
        window = self.iface.mainWindow()
        settings = Settings()
        host = RhinoHost(os.path.dirname(os.path.abspath(__file__)),
                         parent_hwnd=lambda: int(window.winId()), rhino_path_setting=settings.rhino_path)
        self.controller = Controller(host, LinkFactory())
        exit_guard.install(window, self.controller.unsaved_work)

        self._settings = settings
        self._plugin_dir = os.path.dirname(os.path.abspath(__file__))
        logging.getLogger(__package__).setLevel(settings.log_level())
        self.panel_host = PanelHost(self.controller, self._show_qgis, logs.log_path, self._versions)
        self.controller.progress = Progress(window, self._rhino_window)
        self.dock = RhinoDock(self.controller, host, settings, self.show_rhino_panel, self.iface, window,
                              actions=self)
        self.iface.addDockWidget(Qt.RightDockWidgetArea, self.dock)

        self._toolbar = self.iface.addToolBar(MENU)
        self._toolbar.setObjectName("RhinoInsideQgisToolbar")
        panel = self.dock.toggleViewAction()
        panel.setText(tr("Rhino.Inside panel"))
        self._toolbar.addAction(panel)
        self.iface.addPluginToMenu(MENU, panel)
        start = self._action(tr("Start Rhino"), self.dock.start_button.click)
        grasshopper = self._action(tr("Grasshopper"), self.controller.open_grasshopper)
        self.grasshopper_menu = GrasshopperMenu(self.controller, settings, self.controller.open_grasshopper)
        self._toolbar.addWidget(self.grasshopper_menu)

        def update(state):
            if state.is_running:
                self._connect_bridge()  # Grasshopper components and the Rhino panel use it
                self._report_untested_versions(state)
            start.setEnabled(state.can_start)
            grasshopper.setEnabled(state.is_running)

        self._unsubscribe = self.controller.subscribe(update)
        self._live_timer = QTimer(window)
        self._live_timer.timeout.connect(self._tick)
        self._live_timer.start(LIVE_TICK_MS)
        self._add_layer_actions()
        self._add_raster_actions()
        log.info("Plugin loaded")

    def _report_untested_versions(self, state):
        if self._versions_checked or not state.is_running:
            return
        self._versions_checked = True
        for note in versions.untested(Qgis.QGIS_VERSION, state.rhino_version):
            self.controller.report(Issue(Severity.WARNING, "W_UNTESTED_VERSION", note,
                                         f"Tested: {versions.TESTED_TEXT}."))

    def _connect_bridge(self):
        if self.panel_host is not None and self.panel_host._delegate is None:
            try:
                self.panel_host.connect()
            except Exception:
                logging.getLogger(__name__).exception("Could not publish the bridge")

    def _tick(self):
        if self.controller is not None:
            self.controller.tick()

    def _action(self, text, slot):
        action = QAction(text, self.iface.mainWindow())
        action.triggered.connect(lambda _checked=False: slot())
        self._toolbar.addAction(action)
        self.iface.addPluginToMenu(MENU, action)
        self.actions.append(action)
        return action

    # -- actions used by the interface -------------------------------------
    def _versions(self):
        state = self.controller.state
        return {"qgis": Qgis.QGIS_VERSION, "rhino": state.rhino_version}

    def _rhino_window(self):
        if not self.controller.state.is_running:
            return 0
        from Rhino import RhinoApp

        return RhinoApp.MainWindowHandle().ToInt64()

    def log_file(self):
        return logs.log_path()

    def export_diagnostics(self, path):
        self.panel_host.diagnostics(path)

    def show_in(self, side, uuid):
        link = self.controller.link
        if link is not None:
            (link.qgis if side == "qgis" else link.rhino).zoom_to({uuid})

    def load_rhino_plugin(self) -> bool:
        """Only when the user switched it on in Settings: it registers the plug-in with Rhino."""
        if not (self.controller.state.is_running and self._settings.use_rhino_plugin()):
            return False
        path = plugin_file(self._plugin_dir)
        try:
            if path is None:
                raise RuntimeError("The Rhino plug-in file is not part of this installation.")
            if os.path.normcase(path).startswith(os.path.normcase(self._plugin_dir) + os.sep):
                # Rhino remembers this path: use a fixed copy that upgrades do not delete
                folder = runtime_root("rhino")
                base = path[:-len(".rhp")]
                runtime_files.stage_stable([path, base + ".deps.json", base + ".runtimeconfig.json"], folder)
                path = os.path.join(folder, os.path.basename(path))
            self.panel_host.connect()
            if not self._plugin_loaded:
                self.panel_host.load_plugin(path)
                self._plugin_loaded = True
            return True
        except Exception as error:
            logging.getLogger(__name__).exception("Could not load the Rhino plug-in")
            self.controller.report(Issue(Severity.WARNING, "W_RHINO_PLUGIN", str(error),
                                         "The simple Rhino window is used instead."))
            return False

    # -- QGIS layer-tree actions --------------------------------------------
    def _add_layer_actions(self):
        def with_selection(action):
            link = self.controller.link
            layer = self.iface.activeLayer()
            if link is None or layer is None:
                return
            table = next((t for t, item in link.qgis.layers.items() if item == layer), None)
            if table is None:
                self.controller.report(Issue(Severity.INFO, "I_NOT_LINKED", "That layer is not part of the link."))
                return
            uuids = link.qgis.get_selection()
            if uuids:
                getattr(link.rhino, action)(uuids)
                self.panel_host_show_rhino()

        for text, action in ((tr("Select in Rhino"), "set_selection"), (tr("Zoom to selection in Rhino"), "zoom_to")):
            item = QAction(text, self.iface.mainWindow())
            item.triggered.connect(lambda _checked=False, name=action: with_selection(name))
            self.iface.addCustomActionForLayerType(item, MENU, QgsMapLayerType.VectorLayer, True)
            self._layer_actions.append(item)

    # -- rasters ---------------------------------------------------------------
    def _add_raster_actions(self):
        item = QAction(tr("Send to Rhino as a picture"), self.iface.mainWindow())
        item.triggered.connect(lambda _checked=False: self.send_raster_to_rhino())
        self.iface.addCustomActionForLayerType(item, MENU, QgsMapLayerType.RasterLayer, True)
        self._layer_actions.append(item)
        for text, slot in ((tr("Import shapefile…"), self.ask_import),
                           (tr("Rhino pictures to QGIS rasters"), self.pictures_to_qgis),
                           (tr("Rhino surfaces to elevation raster…"), self.ask_heights_to_qgis)):
            action = QAction(text, self.iface.mainWindow())
            action.triggered.connect(lambda _checked=False, work=slot: work())
            self.iface.addPluginToMenu(MENU, action)
            self.actions.append(action)

    def _tell(self, result):
        if result is not None:
            self.iface.messageBar().pushSuccess("Rhino.Inside.QGIS", result["report"])
        else:
            issues = self.controller.state.issues
            self.iface.messageBar().pushWarning("Rhino.Inside.QGIS",
                                                issues[-1].message if issues else tr("That did not work."))

    def ask_import(self):
        paths, _ = QFileDialog.getOpenFileNames(self.iface.mainWindow(), tr("Import shapefile"), "",
                                                tr("Shapefiles (*.shp)"))
        if paths:
            self._tell(self.controller.import_shapefiles(paths))

    def send_raster_to_rhino(self):
        layer = self.iface.activeLayer()
        if layer is not None:
            self._tell(self.controller.raster("to_rhino", name=layer.name()))

    def pictures_to_qgis(self):
        self._tell(self.controller.raster("pictures_to_qgis"))

    def ask_heights_to_qgis(self):
        spacing, accepted = QInputDialog.getDouble(
            self.iface.mainWindow(), tr("Elevation raster"),
            tr("Cell size in map units, for the surfaces selected in Rhino:"), 1.0, 0.001, 1e6, 3)
        if accepted:
            self._tell(self.controller.raster("heights_to_qgis", spacing=spacing))

    def panel_host_show_rhino(self):
        self.controller.show_rhino()

    def show_rhino_panel(self):
        if not self.controller.state.is_running:
            return
        if self.load_rhino_plugin():
            self.panel_host.open_panel()
            return
        if self.rhino_panel is None:
            from .ui_rhino.panel import RhinoPanel  # needs a running Rhino

            self.rhino_panel = RhinoPanel(self.controller, self._show_qgis)
        self.rhino_panel.show()

    def _show_qgis(self):
        window = self.iface.mainWindow()
        window.setWindowState((window.windowState() & ~Qt.WindowMinimized) | Qt.WindowActive)
        window.raise_()
        window.activateWindow()

    def unload(self):
        """Removes the interface. A running Rhino stays alive and is adopted on reload."""
        if self._live_timer is not None:
            self._live_timer.stop()
            self._live_timer = None
        if self.controller is not None:
            self.controller.close_link()  # disconnects layer signals
        for item in self._layer_actions:
            self.iface.removeCustomActionForLayerType(item)
        self._layer_actions = []
        if self.panel_host is not None:
            self.panel_host.disconnect()
            self.panel_host = None
        if self.controller is not None:
            self.controller.progress = None
        if self.rhino_panel is not None:
            self.rhino_panel.close()
            self.rhino_panel = None
        if self._unsubscribe is not None:
            self._unsubscribe()
        if self.dock is not None:
            self.iface.removePluginMenu(MENU, self.dock.toggleViewAction())
            self.dock.dispose()
            self.iface.removeDockWidget(self.dock)
            self.dock.deleteLater()
            self.dock = None
        for action in self.actions:
            self.iface.removePluginMenu(MENU, action)
        self.actions = []
        if self._toolbar is not None:
            self._toolbar.deleteLater()
            self._toolbar = None
        logs.close()
