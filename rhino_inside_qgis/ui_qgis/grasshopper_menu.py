"""Grasshopper controls in QGIS (docs/09-GRASSHOPPER.md, QGIS toolbar)."""
import logging
import os

from qgis.PyQt.QtCore import QCoreApplication
from qgis.PyQt.QtWidgets import (QActionGroup, QFileDialog, QInputDialog, QMenu, QMessageBox,
                                 QToolButton)

from ..core.model import Issue, Severity
from ..host import grasshopper

log = logging.getLogger(__name__)


def tr(text):
    return QCoreApplication.translate("RhinoInsideQgis", text)


class GrasshopperMenu(QToolButton):
    """``open_grasshopper()`` opens Grasshopper with the components; returns success."""

    def __init__(self, controller, settings, open_grasshopper, parent=None):
        super().__init__(parent)
        self.setObjectName("grasshopperMenu")
        self.setText(tr("Grasshopper tools"))
        self.setPopupMode(QToolButton.InstantPopup)
        self._controller = controller
        self._settings = settings
        self._open = open_grasshopper
        self.menu_ = QMenu(self)
        self.setMenu(self.menu_)

        self.menu_.addAction(tr("Open Grasshopper"), lambda: self._open())
        self.menu_.addAction(tr("Recompute"), lambda: self._run("Recompute", grasshopper.recompute))
        self.solver = self.menu_.addAction(tr("Solver enabled"))
        self.solver.setCheckable(True)
        self.solver.setChecked(True)
        self.solver.triggered.connect(lambda on: self._run("Solver", lambda: grasshopper.set_solver(on)))
        preview = self.menu_.addMenu(tr("Preview"))
        group = QActionGroup(preview)
        for mode, text in (("off", tr("Off")), ("wire", tr("Wireframe")), ("shaded", tr("Shaded"))):
            action = preview.addAction(text)
            action.setCheckable(True)
            action.setChecked(mode == "shaded")
            group.addAction(action)
            action.triggered.connect(lambda _c=False, m=mode: self._run("Preview",
                                                                        lambda: grasshopper.set_preview(m)))
        self.menu_.addAction(tr("Bake selected to a layer\u2026"), self.ask_bake)
        self.menu_.addSeparator()
        self.scripts = self.menu_.addMenu(tr("Scripts"))
        self.scripts.aboutToShow.connect(self.fill_scripts)
        self.menu_.addAction(tr("Choose scripts folder…"), self.choose_folder)

    def ask_bake(self):
        link = self._controller.link
        if link is None:
            QMessageBox.information(self, tr("Bake"), tr("Open a link first."))
            return
        try:
            geometry, skipped = grasshopper.selected_geometry()
        except Exception:
            log.exception("Could not read the Grasshopper selection")
            geometry, skipped = [], 0
        if not geometry:
            QMessageBox.information(self, tr("Bake"), tr("Select components with geometry in Grasshopper first."))
            return
        tables = [layer.table for layer in link.layers]
        table, ok = QInputDialog.getItem(self, tr("Bake"), tr("Into layer:"), tables, 0, False)
        if not ok:
            return
        report = self._controller.bake(table, geometry)
        if report is None:
            return
        text = tr("{} shape(s) fit '{}'; {} do not; {} selected item(s) are not geometry.").format(
            report["fit"], table, report["rejected"], skipped)
        if report["reasons"]:
            text += "\n" + "\n".join(report["reasons"])
        if not report["fit"]:
            QMessageBox.information(self, tr("Bake"), text)
        elif QMessageBox.question(self, tr("Bake"), text + "\n\n" + tr("Add them to the layer?")) \
                == QMessageBox.Yes:
            self._controller.bake(table, geometry, True)

    def _run(self, name, action):
        """Rhino must be running; failures go to the Issues list."""
        if not self._controller.state.is_running:
            self._controller.report(Issue(Severity.WARNING, "W_NOT_RUNNING", f"{name} needs Rhino to be running.",
                                          "Start Rhino first."))
            return False
        try:
            return action() is not False
        except Exception as error:
            log.exception("%s failed", name)
            self._controller.report(Issue(Severity.ERROR, "E_GRASSHOPPER", f"{name} failed: {error}",
                                          "See the log file."))
            return False

    def choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self, tr("Folder of Grasshopper definitions"),
                                                  self._settings.script_folder())
        if folder:
            self._settings.set_script_folder(folder)

    def fill_scripts(self):
        """Lists definitions. Nothing runs until one is chosen."""
        self.scripts.clear()
        menus = {(): self.scripts}
        entries = grasshopper.scripts_in(self._settings.script_folder())
        if not entries:
            self.scripts.addAction(tr("No definitions: choose a folder")).setEnabled(False)
        for parts, path in entries:
            for depth in range(1, len(parts) + 1):
                if parts[:depth] not in menus:
                    menus[parts[:depth]] = menus[parts[:depth - 1]].addMenu(parts[depth - 1])
            name = os.path.splitext(os.path.basename(path))[0]
            menus[parts].addAction(name, lambda p=path: self.run_script(p))

    def run_script(self, path):
        if self._open():
            return self._run("Open definition", lambda: grasshopper.open_definition(path) is not None)
        return False
