"""Layers, Issues and Settings tabs (docs/06-UI.md)."""
import logging
import os

from qgis.core import QgsMapLayerType, QgsProject
from qgis.PyQt.QtCore import QCoreApplication, Qt, QTimer, QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog,
                                 QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QMessageBox, QPushButton, QTableWidget,
                                 QTableWidgetItem, QVBoxLayout, QWidget)

from ..app.state import LinkStatus
from ..app import updater
from ..core import compact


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
        layout.addWidget(_button("rasterToRhino", tr("Send a raster to Rhino…"), self.ask_raster))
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
        self.by_height = QCheckBox(tr("Draw by height (higher objects on top, as in a top view)"))
        self.by_height.setObjectName("drawByHeight")
        self.by_height.setToolTip(tr("Features are drawn from low to high, and the linked layers are put in order "
                                     "of their height at each push or pull. Layers you rearrange yourself stay."))
        self.by_height.clicked.connect(controller.set_draw_by_height)
        layout.addWidget(self.every_layer)
        layout.addWidget(self.by_height)
        self.auto_save = QCheckBox(tr("Auto-save what a sync writes into QGIS"))
        self.auto_save.setObjectName("autoSave")
        self.auto_save.setToolTip(tr("Layers with your own unsaved edits are never saved for you."))
        self.auto_save.clicked.connect(controller.set_auto_commit)
        layout.addWidget(self.auto_save)
        self.downsample = QCheckBox(tr("Make large pictures smaller in QGIS"))
        self.downsample.setObjectName("downsamplePictures")
        self.downsample.setToolTip(tr("Rhino's pictures wider or taller than 4096 pixels are shown in QGIS at 4096 pixels. Rhino is not changed. "
                                      "Very large pictures are always prepared in the background."))
        self.downsample.clicked.connect(controller.set_downsample_pictures)
        layout.addWidget(self.downsample)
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

    def ask_raster(self):
        """An image layer of the QGIS project becomes a picture in Rhino, exactly placed. Sent when asked, not kept in step."""
        names = [layer.name() for layer in QgsProject.instance().mapLayers().values()
                 if layer.type() == QgsMapLayerType.RasterLayer and "_pictures" not in layer.source()]
        if not names:
            QMessageBox.information(self, tr("Raster"), tr("The QGIS project has no raster layer to send."))
            return
        name, ok = QInputDialog.getItem(self, tr("Send a raster to Rhino"),
                                        tr("The raster appears in Rhino as a picture at its true position."),
                                        sorted(set(names)), 0, False)
        if not ok:
            return
        done = self._controller.raster("to_rhino", name=name)
        if done is not None:
            QMessageBox.information(self, tr("Raster"), done["report"])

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
            where = compact.LABEL if info.rhino_path == compact.ANY else info.rhino_path
            rows.append((info.table, info.family, where, count, ""))
        _fill(self.table, rows)
        self.auto_save.setChecked(settings.auto_commit)
        self.downsample.setChecked(settings.downsample_pictures)
        self.every_layer.setChecked(settings.all_layers)
        self.by_height.setChecked(settings.draw_by_height)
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


class SolveDialog(QDialog):
    """The problems, one row per kind, each with what can be done about it (app/suggestions.py)."""

    def __init__(self, controller, issues, fixes, parent=None):
        super().__init__(parent)
        from ..app import suggestions

        self.setWindowTitle(tr("Solve problems"))
        self.setObjectName("solveDialog")
        layout = QVBoxLayout(self)
        groups = {}
        for issue in issues:
            groups.setdefault(issue.code, []).append(issue)
        shown = 0
        for code, found in groups.items():
            options = [(label, key) for label, key in suggestions.fixes(code) if key == "dismiss" or key in fixes]
            if not options:
                continue
            shown += 1
            box = QGroupBox(f"{found[-1].severity.value}: {found[-1].message}" + (f"  (×{len(found)})" if len(found) > 1 else ""))
            row = QVBoxLayout(box)
            if found[-1].suggested_action:
                note = QLabel(found[-1].suggested_action)
                note.setWordWrap(True)
                row.addWidget(note)
            buttons = QHBoxLayout()
            for label, key in options:
                button = QPushButton(tr(label))
                button.setObjectName("solve_" + key)
                if key == "dismiss":
                    button.clicked.connect(lambda _c=False, c=code, b=box: self._dismiss(controller, c, b))
                else:
                    button.clicked.connect(lambda _c=False, go=fixes[key]: (self.close(), go()))
                buttons.addWidget(button)
            row.addLayout(buttons)
            layout.addWidget(box)
        self.empty = QLabel(tr("Nothing here can be mended with a button. Select a problem to read what to do."))
        self.empty.setVisible(shown == 0)
        layout.addWidget(self.empty)
        close = QPushButton(tr("Close"))
        close.clicked.connect(self.close)
        layout.addWidget(close)
        self.resize(560, 120 + 110 * shown)

    def _dismiss(self, controller, code, box):
        controller.dismiss_issues({code})
        box.setVisible(False)


class IssuesTab(QWidget):
    def __init__(self, controller, export_diagnostics, show_in, fixes=None):
        """``show_in(side, uuid)`` selects and zooms in "qgis" or "rhino". ``fixes`` maps a suggestion key
        (app/suggestions.py) to the function that does it."""
        super().__init__()
        self._fixes = fixes or {}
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
                 ("history", tr("Sync history…"), self.show_history),
                 ("solve", tr("Solve…"), self.solve))
        self.buttons = {}
        for index, (name, text, slot) in enumerate(specs):
            self.buttons[name] = _button(name, text, slot)
            grid.addWidget(self.buttons[name], index // 3, index % 3)
        layout.addLayout(grid)
        self.suggest_box = QGroupBox(tr("Suggested"))
        self.suggest_row = QHBoxLayout(self.suggest_box)
        self.suggest_box.setVisible(False)
        layout.addWidget(self.suggest_box)
        self.table.itemSelectionChanged.connect(self.show_suggestions)

    def solve(self):
        """One window with every kind of problem and the buttons that mend it."""
        self.solve_dialog = SolveDialog(self._controller, self._issues, self._fixes, self)
        self.solve_dialog.show()

    def show_suggestions(self):
        """Buttons that mend the selected problem."""
        from ..app import suggestions

        while self.suggest_row.count():
            item = self.suggest_row.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        line = self.table.currentRow()
        ordered = list(reversed(self._issues))
        found = suggestions.fixes(ordered[line].code) if 0 <= line < len(ordered) else []
        for label, key in found:
            run = self._fixes.get(key)
            if run is None:
                continue
            button = QPushButton(tr(label))
            button.setObjectName("fix_" + key)
            button.clicked.connect(lambda _checked=False, go=run: go())
            self.suggest_row.addWidget(button)
        self.suggest_box.setVisible(self.suggest_row.count() > 0)

    def render(self, state):
        if state.issues == self._issues:
            return
        self._issues = state.issues
        _fill(self.table, [(i.severity.value, i.message, i.suggested_action, i.code)
                           for i in reversed(state.issues)])
        self.show_suggestions()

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


class _Background:
    """Runs one function in a thread and hands its result back on the interface thread."""

    def __init__(self, work, done):
        import threading

        self._outcome = None
        self._timer = QTimer()
        self._timer.setInterval(200)
        self._timer.timeout.connect(lambda: self._poll(done))

        def run():
            try:
                self._outcome = (True, work())
            except Exception as error:  # reported by the caller
                self._outcome = (False, error)

        threading.Thread(target=run, daemon=True).start()
        self._timer.start()

    def _poll(self, done):
        if self._outcome is not None:
            self._timer.stop()
            done(*self._outcome)


class SettingsTab(QWidget):
    def __init__(self, controller, settings, log_file, host=None):
        super().__init__()
        self._settings, self._host = settings, host
        self._release, self._ready, self._busy, self._jobs = None, "", False, []
        self._announce = False
        layout = QVBoxLayout(self)

        def section(title):
            box = QGroupBox(title)
            inner = QVBoxLayout(box)
            layout.addWidget(box)
            return inner

        drawing = section(tr("In QGIS"))
        self.top_view = QCheckBox(tr("Draw higher objects on top of lower ones (like a top view)"))
        self.top_view.setObjectName("drawByHeightDefault")
        self.top_view.setToolTip(tr("On for new links, and for the open link when you change it here. "
                                    "Each link can also be set on the Layers tab."))
        self.top_view.setChecked(settings.draw_by_height())
        drawing.addWidget(self.top_view)

        def top_view_changed(on):
            settings.set_draw_by_height(on)
            controller.draw_by_height_default = on
            if controller.state.link is not LinkStatus.NONE:
                controller.set_draw_by_height(on)

        self.top_view.clicked.connect(top_view_changed)

        live = section(tr("Live sync"))
        form = QFormLayout()
        self.settle = QDoubleSpinBox()
        self.settle.setObjectName("settleSeconds")
        self.settle.setRange(0.1, 10.0)
        self.settle.setSingleStep(0.1)
        self.settle.setSuffix(tr(" s"))
        self.settle.setValue(settings.settle_seconds())
        self.settle.setToolTip(tr("How long Rhino and QGIS stay quiet before a change is carried over. "
                                  "Lower is quicker; higher groups many small edits into one."))
        form.addRow(tr("Wait for quiet:"), self.settle)
        live.addLayout(form)

        def settle_changed(value):
            settings.set_settle_seconds(value)
            controller.set_settle_seconds(value)

        self.settle.valueChanged.connect(settle_changed)
        controller.set_settle_seconds(self.settle.value())

        if host is not None:
            self._build_updates(section(tr("Updates")))

        trouble = section(tr("If something goes wrong"))
        form = QFormLayout()
        self.level = QComboBox()
        self.level.setObjectName("logLevel")
        self.level.addItems(["INFO", "DEBUG", "WARNING"])
        self.level.setCurrentText(settings.log_level())
        form.addRow(tr("Log detail:"), self.level)
        trouble.addLayout(form)

        def level_changed(name):
            settings.set_log_level(name)
            logging.getLogger("rhino_inside_qgis").setLevel(name)

        self.level.currentTextChanged.connect(level_changed)
        trouble.addWidget(_button("openLogs", tr("Open log folder"), lambda: QDesktopServices.openUrl(
            QUrl.fromLocalFile(os.path.dirname(log_file())))))
        layout.addStretch()

    # -- updates -----------------------------------------------------------------
    def _build_updates(self, layout):
        checker = self._host.update_checker()
        self.version_label = QLabel(tr("Version {0}").format(checker.current or "?"))
        self.version_label.setObjectName("versionLabel")
        layout.addWidget(self.version_label)
        self.update_button = QPushButton(tr("Update available"))
        self.update_button.setObjectName("updateAvailable")
        self.update_button.setStyleSheet("QPushButton { background: #43812f; color: white; font-weight: 600; padding: 6px 12px; }"
                                         "QPushButton:disabled { background: #9aa59d; }")
        self.update_button.clicked.connect(lambda _c=False: self._update_clicked())
        self.update_button.hide()
        layout.addWidget(self.update_button)
        self.update_status = QLabel("")
        self.update_status.setObjectName("updateStatus")
        self.update_status.setWordWrap(True)
        layout.addWidget(self.update_status)
        row = QHBoxLayout()
        self.check_button = _button("checkUpdates", tr("Check for updates"), lambda: self.check_now(True))
        self.auto_updates = QCheckBox(tr("Check once a day (asks github.com; sends nothing about you)"))
        self.auto_updates.setObjectName("autoUpdates")
        self.auto_updates.setChecked(self._settings.check_updates())
        self.auto_updates.toggled.connect(self._settings.set_check_updates)
        row.addWidget(self.check_button)
        row.addWidget(self.auto_updates, 1)
        layout.addLayout(row)
        if checker.release is not None:
            self._offer(checker.release)
        # a few seconds after start, so that opening QGIS is never slowed down
        QTimer.singleShot(5000, self._automatic_check)

    def _automatic_check(self):
        if self._settings.check_updates() and self._host.update_checker().due():
            self.check_now(False)

    def check_now(self, announce):
        checker = self._host.update_checker()
        if self._busy or checker.running:
            if announce:  # the automatic look is still under way: say what it finds
                self._announce = True
                self.update_status.setText(tr("Looking for a newer version\u2026"))
            return
        self._busy = True
        self.check_button.setEnabled(False)
        if announce:
            self.update_status.setText(tr("Looking for a newer version\u2026"))

        def done(ok, result):
            self._busy = False
            self.check_button.setEnabled(True)
            say = announce or self._announce
            self._announce = False
            if ok and result is not None:
                self._offer(result)
            elif say:
                self.update_status.setText(tr("You have the newest version, or GitHub cannot be reached right now."))

        self._jobs.append(_Background(checker.run, done))

    def _offer(self, release):
        self._release = release
        self.update_button.setText(tr("Update available: {0}").format(release.version))
        self.update_button.setEnabled(True)
        self.update_button.show()
        first = next((line.strip() for line in release.notes.splitlines() if line.strip()), "")
        self.update_status.setText(first[:200])

    def _update_clicked(self):
        release = self._release
        if release is None or self._busy:
            return
        if not self._ready:
            size = release.size / (1024 * 1024)
            ask = QMessageBox.question(self, tr("Update"), tr(
                "Version {0} will be downloaded ({1:.1f} MB) and checked against GitHub's checksum.\n\n"
                "QGIS and Rhino have to close for it to be installed. Continue?").format(release.version, size))
            if ask != QMessageBox.Yes:
                return
            self._busy = True
            self.update_button.setEnabled(False)
            progress = {"done": 0}

            def work():
                return updater.download(release, progress=lambda done, total: progress.update(done=done))

            ticker = QTimer(self)
            ticker.timeout.connect(lambda: self.update_status.setText(
                tr("Downloading {0:.1f} of {1:.1f} MB\u2026").format(progress["done"] / 1048576, release.size / 1048576)))
            ticker.start(300)

            def done(ok, result):
                ticker.stop()
                self._busy = False
                self.update_button.setEnabled(True)
                if not ok:
                    self.update_status.setText(str(result))
                    return
                self._ready = result
                self.update_status.setText(tr("Downloaded and checked. Click again to install."))
                self._install()

            self._jobs.append(_Background(work, done))
            return
        self._install()

    def _install(self):
        ask = QMessageBox.question(self, tr("Update"), tr(
            "Setup will start and wait until QGIS and Rhino have closed. QGIS closes now and asks about unsaved "
            "work first. Install the update?"))
        if ask != QMessageBox.Yes:
            self.update_status.setText(tr("Downloaded and checked. Click the button when you want to install."))
            return
        try:
            updater.launch_setup(self._ready, os.getpid())
        except OSError as error:
            self.update_status.setText(tr("Could not start setup: {0}").format(error))
            return
        self.update_status.setText(tr("Setup is waiting for QGIS and Rhino to close."))
        self._host.close_qgis()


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
