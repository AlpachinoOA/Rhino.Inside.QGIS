"""Layers, Issues and Settings tabs (docs/06-UI.md)."""
import logging
import os

from qgis.core import QgsApplication, QgsMapLayerType, QgsProject
from qgis.PyQt.QtCore import QCoreApplication, Qt, QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog,
                                 QFormLayout, QGridLayout, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QMessageBox, QPushButton, QTableWidget,
                                 QTableWidgetItem, QVBoxLayout, QWidget)


def tr(text):
    return QCoreApplication.translate("RhinoInsideQgis", text)


def _button(name, text, slot):
    button = QPushButton(text)
    button.setObjectName(name)
    button.clicked.connect(lambda _checked=False: slot())
    return button


def _table(name, headers):
    table = QTableWidget(0, len(headers))
    table.setObjectName(name)
    table.setHorizontalHeaderLabels(headers)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
    return table


def _fill(table, rows):
    table.setRowCount(len(rows))
    for line, values in enumerate(rows):
        for column, value in enumerate(values):
            item = QTableWidgetItem(str(value))
            item.setToolTip(str(value))
            table.setItem(line, column, item)


class LayersTab(QWidget):
    def __init__(self, controller):
        super().__init__()
        self._controller = controller
        layout = QVBoxLayout(self)
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.info)
        self.table = _table("linkedLayers", [tr("QGIS layer"), tr("Holds"), tr("Rhino layer"), tr("Features"),
                                             tr("Direction")])
        layout.addWidget(self.table)
        layout.addWidget(_button("refreshLayers", tr("Refresh"), self.refresh))
        layout.addWidget(_button("importShapefile", tr("Import shapefile\u2026"), self.ask_import))
        changes = QHBoxLayout()
        for name, text, slot in (("addLinkedLayer", tr("Add layer\u2026"), self.ask_add),
                                 ("moveRhinoLayer", tr("Change Rhino layer\u2026"), self.ask_move),
                                 ("unlinkLayer", tr("Unlink\u2026"), self.ask_unlink)):
            changes.addWidget(_button(name, text, slot))
        layout.addLayout(changes)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("Curve display accuracy:")))
        self.accuracy = QDoubleSpinBox()
        self.accuracy.setObjectName("curveAccuracy")
        self.accuracy.setDecimals(2)
        self.accuracy.setRange(0.0, 10000.0)
        self.accuracy.setSuffix(tr(" mm"))
        self.accuracy.setSpecialValueText(tr("Automatic"))
        self.accuracy.setToolTip(tr("How far the QGIS copy of a Rhino curve may stray from the true curve. "
                                    "Smaller values add points."))
        row.addWidget(self.accuracy)
        row.addWidget(_button("applyAccuracy", tr("Apply"), self.apply_accuracy))
        layout.addLayout(row)
        self.every_layer = QCheckBox(tr("Sync everything drawn in Rhino, on any layer"))
        self.every_layer.setObjectName("allLayers")
        self.every_layer.clicked.connect(controller.set_all_layers)
        layout.addWidget(self.every_layer)
        self.auto_save = QCheckBox(tr("Auto-save what a sync writes into QGIS"))
        self.auto_save.setObjectName("autoSave")
        self.auto_save.setToolTip(tr("Layers with your own unsaved edits are never saved for you."))
        self.auto_save.clicked.connect(controller.set_auto_commit)
        layout.addWidget(self.auto_save)
        self._name = None

    # -- which layers are linked ------------------------------------------------
    def selected_path(self):
        link = self._controller.link
        row = self.table.currentRow()
        if link is None or not 0 <= row < len(link.layers):
            QMessageBox.information(self, tr("Layers"), tr("Select a linked layer first."))
            return ""
        return link.layers[row].rhino_path

    def _done(self, ok):
        if not ok:
            issues = self._controller.state.issues
            if issues:
                QMessageBox.warning(self, tr("Layers"), issues[-1].message)
        self.refresh()
        return ok

    def ask_import(self):
        paths, _ = QFileDialog.getOpenFileNames(self, tr("Import shapefile"), "", tr("Shapefiles (*.shp)"))
        if paths:
            done = self._controller.import_shapefiles(paths)
            if done is not None:
                QMessageBox.information(self, tr("Import shapefile"), done["report"])
            self.refresh()

    def ask_add(self):
        link = self._controller.link
        if link is None:
            return
        used = {layer.id() for layer in link.qgis.all_layers()}
        copies = [layer for layer in QgsProject.instance().mapLayers().values()
                  if layer.type() == QgsMapLayerType.VectorLayer and layer.isSpatial() and layer.id() not in used]
        empty = [(tr("New empty layer for Rhino points"), "point"), (tr("New empty layer for Rhino lines"), "line"),
                 (tr("New empty layer for Rhino polygons"), "polygon")]
        labels = [text for text, _ in empty] + [tr("Copy of: {}").format(layer.name()) for layer in copies]
        chosen, ok = QInputDialog.getItem(self, tr("Add layer"), tr("Add:"), labels, 0, False)
        if not ok:
            return
        index = labels.index(chosen)
        path, ok = QInputDialog.getText(self, tr("Add layer"),
                                        tr("Rhino layer (leave empty for QGIS::name):"))
        if ok:
            family = empty[index][1] if index < len(empty) else ""
            source = copies[index - len(empty)] if index >= len(empty) else None
            self._done(self._controller.add_linked_layer(family, path.strip(), source))

    def ask_move(self):
        old = self.selected_path()
        if old:
            new, ok = QInputDialog.getText(self, tr("Change Rhino layer"),
                                           tr("Move the linked objects of '{}' to:").format(old), text=old)
            if ok and new.strip() != old:
                self._done(self._controller.move_rhino_layer(old, new.strip()))

    def ask_unlink(self):
        path = self.selected_path()
        if path and QMessageBox.question(
                self, tr("Unlink"), tr("Stop syncing '{}' and its QGIS layers? Both sides keep their objects.")
                .format(path), QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            self._done(self._controller.unlink_rhino_layer(path))

    def apply_accuracy(self):
        if self._controller.link is None:
            return
        if not self._controller.set_curve_accuracy(self.accuracy.value()):
            issues = self._controller.state.issues
            if issues:
                QMessageBox.warning(self, tr("Curve display"), issues[-1].message)
        self.refresh()

    def refresh(self):
        link = self._controller.link
        if link is None:
            self.info.setText(tr("No link is open."))
            self.table.setRowCount(0)
            return
        settings = link.settings
        self.info.setText(tr("CRS {} • origin {} • Rhino units {} • display {} ({})").format(
            settings.crs, ", ".join(f"{v:g}" for v in settings.origin), settings.rhino_units,
            settings.proxy_mode, settings.quality))
        rows = []
        for info in link.layers:
            try:
                count = link.qgis.layers[info.table].featureCount()
            except RuntimeError:
                count = tr("layer removed")
            rows.append((info.table, info.family, info.rhino_path, count, ""))
        _fill(self.table, rows)
        self.auto_save.setChecked(settings.auto_commit)
        self.every_layer.setChecked(settings.all_layers)
        self.accuracy.setValue(settings.curve_accuracy_mm)
        for line, info in enumerate(link.layers):
            box = QComboBox()
            box.setObjectName(f"direction_{info.table}")
            for value, text in (("both", tr("Both ways")), ("to_qgis", tr("Rhino → QGIS")),
                                ("to_rhino", tr("QGIS → Rhino")), ("off", tr("Not synced"))):
                box.addItem(text, value)
            box.setCurrentIndex(box.findData(settings.layer_directions.get(info.table, "both")))
            box.activated.connect(lambda _i, table=info.table, combo=box:
                                  self._controller.set_layer_direction(table, combo.currentData()))
            self.table.setCellWidget(line, 4, box)

    def render(self, state):
        if (state.link_name, state.link_summary) != self._name:
            self._name = (state.link_name, state.link_summary)
            self.refresh()


class IssuesTab(QWidget):
    def __init__(self, controller, export_diagnostics, show_in):
        """``show_in(side, uuid)`` selects and zooms in "qgis" or "rhino"."""
        super().__init__()
        self._controller = controller
        self._export = export_diagnostics
        self._show_in = show_in
        self._issues = ()
        layout = QVBoxLayout(self)
        self.table = _table("issues", [tr("Severity"), tr("Problem"), tr("What to do"), tr("Code")])
        layout.addWidget(self.table)
        grid = QGridLayout()
        specs = (("showInQgis", tr("Show in QGIS"), lambda: self.show_selected("qgis")),
                 ("showInRhino", tr("Show in Rhino"), lambda: self.show_selected("rhino")),
                 ("copyIssues", tr("Copy all"), self.copy), ("clearIssues", tr("Clear"), controller.clear_issues),
                 ("diagnostics", tr("Export diagnostics…"), self.ask_export),
                 ("history", tr("Sync history…"), self.show_history))
        self.buttons = {}
        for index, (name, text, slot) in enumerate(specs):
            self.buttons[name] = _button(name, text, slot)
            grid.addWidget(self.buttons[name], index // 3, index % 3)
        layout.addLayout(grid)

    def render(self, state):
        if state.issues == self._issues:
            return
        self._issues = state.issues
        _fill(self.table, [(i.severity.value, i.message, i.suggested_action, i.code)
                           for i in reversed(state.issues)])

    def show_history(self):
        self.history_dialog = HistoryDialog(self._controller.history(), self)
        self.history_dialog.show()

    def show_selected(self, side):
        line = self.table.currentRow()
        ordered = list(reversed(self._issues))
        if 0 <= line < len(ordered) and ordered[line].uuid:
            self._show_in(side, ordered[line].uuid)

    def text(self):
        return "\n".join(f"{i.severity.value}\t{i.code}\t{i.message}\t{i.suggested_action}" for i in self._issues)

    def copy(self):
        QApplication.clipboard().setText(self.text())

    def ask_export(self):
        path, _ = QFileDialog.getSaveFileName(self, tr("Export diagnostics"), "rhino-inside-diagnostics.zip",
                                              "ZIP (*.zip)")
        if path:
            self._export(path)


class SettingsTab(QWidget):
    def __init__(self, controller, settings, log_file, load_rhino_plugin):
        super().__init__()
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.settle = QDoubleSpinBox()
        self.settle.setObjectName("settleSeconds")
        self.settle.setRange(0.1, 10.0)
        self.settle.setSingleStep(0.1)
        self.settle.setSuffix(tr(" s"))
        self.settle.setValue(settings.settle_seconds())
        form.addRow(tr("Live sync waits for quiet:"), self.settle)
        self.level = QComboBox()
        self.level.setObjectName("logLevel")
        self.level.addItems(["INFO", "DEBUG", "WARNING"])
        self.level.setCurrentText(settings.log_level())
        form.addRow(tr("Log detail:"), self.level)
        layout.addLayout(form)

        def settle_changed(value):
            settings.set_settle_seconds(value)
            controller.set_settle_seconds(value)

        def level_changed(name):
            settings.set_log_level(name)
            logging.getLogger("rhino_inside_qgis").setLevel(name)

        self.settle.valueChanged.connect(settle_changed)
        self.level.currentTextChanged.connect(level_changed)
        controller.set_settle_seconds(self.settle.value())

        self.rhino_panel = QCheckBox(tr("Use the dockable Rhino panel and RQ commands"))
        self.rhino_panel.setObjectName("useRhinoPlugin")
        self.rhino_panel.setChecked(settings.use_rhino_plugin())
        layout.addWidget(self.rhino_panel)
        note = QLabel(tr("This registers the Rhino.Inside.QGIS plug-in in your Rhino installation. Rhino remembers "
                         "it until you remove it in Rhino's Plug-ins options. Without it, a simple window is used."))
        note.setWordWrap(True)
        layout.addWidget(note)

        def plugin_toggled(on):
            settings.set_use_rhino_plugin(on)
            if on:
                load_rhino_plugin()

        self.rhino_panel.toggled.connect(plugin_toggled)
        layout.addWidget(_button("openLogs", tr("Open log folder"), lambda: QDesktopServices.openUrl(
            QUrl.fromLocalFile(os.path.dirname(log_file())))))
        layout.addStretch()


class HistoryDialog(QDialog):
    """What each sync did: counts only (docs/06-UI.md)."""

    def __init__(self, rows, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Sync history"))
        self.resize(620, 420)
        layout = QVBoxLayout(self)
        self.table = _table("syncHistory", [tr("Time"), tr("Action"), tr("Changes"), tr("Conflicts"),
                                            tr("Problems")])
        layout.addWidget(self.table)
        _fill(self.table, rows)
        self.table.resizeColumnsToContents()
