"""Link tab and the basic new-link dialog (docs/06-UI.md)."""
from qgis.PyQt.QtCore import QCoreApplication
from qgis.PyQt.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                                 QDoubleSpinBox, QFileDialog, QFormLayout, QGridLayout, QHBoxLayout, QLabel,
                                 QListWidget, QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)

from ..app.state import LinkStatus
from ..core.session import ConfirmationRequired
from .anchor_dialog import AnchorDialog
from .wizard import NewLinkDialog
from ..qgis_adapter import crs as vcrs
from .crs_widgets import CrsChoice


def tr(text):
    return QCoreApplication.translate("RhinoInsideQgis", text)


class ArcifyDialog(QDialog):
    """Which selection, and how far the arcs may stray from the polyline."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Arcify selection"))
        form = QFormLayout(self)
        intro = QLabel(tr("Turns runs of straight segments back into true arcs. Corners stay corners. "
                          "Only level (flat) arcs can be made."))
        intro.setWordWrap(True)
        form.addRow(intro)
        self.where = QComboBox()
        self.where.setObjectName("arcifyWhere")
        self.where.addItem(tr("Selected features in QGIS"), "qgis")
        self.where.addItem(tr("Selected polylines in Rhino"), "rhino")
        form.addRow(tr("Arcify:"), self.where)
        self.tolerance = QDoubleSpinBox()
        self.tolerance.setObjectName("arcifyTolerance")
        self.tolerance.setDecimals(1)
        self.tolerance.setRange(0.1, 100000.0)
        self.tolerance.setValue(10.0)
        self.tolerance.setSuffix(tr(" mm"))
        form.addRow(tr("Largest deviation:"), self.tolerance)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText(tr("Preview"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def values(self):
        return self.where.currentData(), self.tolerance.value() / 1000


class CoordinateDialog(QDialog):
    """Set (relabel) or change (reproject) the link's coordinate systems."""

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Coordinate system of the link"))
        layout = QVBoxLayout(self)
        form = QFormLayout()
        current = vcrs.from_text(settings.crs)
        self.choice = CrsChoice(current, vcrs.from_text(settings.vertical_crs))
        self.choice.add_to(form)
        self.mode = QComboBox()
        self.mode.setObjectName("crsMode")
        self.mode.addItem(tr("Change: reproject the coordinates"), "change")
        self.mode.addItem(tr("Set: only relabel; numbers stay as they are"), "set")
        form.addRow(tr("What to do:"), self.mode)
        layout.addLayout(form)
        label = QLabel(tr("Current: {}{}").format(
            current.horizontalCrs().authid() or current.authid() or current.description(),
            tr(", heights {}").format(vcrs.from_text(settings.vertical_crs).authid()) if settings.vertical_crs else ""))
        label.setWordWrap(True)
        layout.addWidget(label)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def request(self):
        up = self.choice.vertical_crs()
        return {"mode": self.mode.currentData(), "crs": vcrs.as_text(self.choice.horizontal.crs()),
                "vertical": vcrs.as_text(up), "height_unit": self.choice.height_unit()}


class LinkTab(QWidget):
    def __init__(self, controller, iface):
        super().__init__()
        self._controller = controller
        self._iface = iface
        layout = QVBoxLayout(self)
        grid = QGridLayout()
        specs = [("newLink", tr("New link…"), self.new_link), ("openLink", tr("Open link…"), self.open_link),
                 ("closeLink", tr("Close link"), controller.close_link), ("preview", tr("Preview"), controller.preview),
                 ("push", tr("Push to Rhino"), self.push), ("pull", tr("Pull from Rhino"), self.pull)]
        self.buttons = {}
        for index, (name, text, slot) in enumerate(specs):
            button = QPushButton(text)
            button.setObjectName(name)
            button.clicked.connect(lambda _checked=False, run=slot: run())
            grid.addWidget(button, index // 2, index % 2)
            self.buttons[name] = button
        layout.addLayout(grid)
        self.crs_button = QPushButton(tr("Coordinate system\u2026"))
        self.crs_button.setObjectName("coordinateSystem")
        self.crs_button.clicked.connect(lambda _checked=False: self.change_coordinates())
        self.anchor_button = QPushButton(tr("Place model on map\u2026"))
        self.anchor_button.setObjectName("anchorModel")
        self.anchor_button.clicked.connect(lambda _checked=False: self.place_model())
        place = QHBoxLayout()
        place.addWidget(self.crs_button)
        place.addWidget(self.anchor_button)
        self.arcify_button = QPushButton(tr("Arcify selection\u2026"))
        self.arcify_button.setObjectName("arcify")
        self.arcify_button.clicked.connect(lambda _checked=False: self.arcify())
        place.addWidget(self.arcify_button)
        layout.addLayout(place)
        self.saved_as_button = QPushButton(tr("Use this Rhino file for the link"))
        self.saved_as_button.setObjectName("useRhinoFile")
        self.saved_as_button.clicked.connect(lambda _checked=False: controller.use_this_rhino_file())
        self.saved_as_button.setVisible(False)
        layout.addWidget(self.saved_as_button)

        live = QHBoxLayout()
        self.live_button = QPushButton(tr("Go live"))
        self.live_button.setObjectName("goLive")
        self.live_button.clicked.connect(lambda _checked=False: self.toggle_live())
        self.direction = QComboBox()
        self.direction.setObjectName("liveDirection")
        for text, value in ((tr("Both directions"), "both"), (tr("QGIS to Rhino only"), "to_rhino"),
                            (tr("Rhino to QGIS only"), "to_qgis")):
            self.direction.addItem(text, value)
        self.direction.activated.connect(lambda _i: self._change_direction())
        self.selection_box = QCheckBox(tr("Sync selection"))
        self.selection_box.setChecked(True)
        self.selection_box.toggled.connect(controller.set_selection_sync)
        for widget in (self.live_button, self.direction, self.selection_box):
            live.addWidget(widget)
        layout.addLayout(live)

        layout.addWidget(QLabel(tr("Conflicts (neither side is changed until you choose):")))
        self.conflict_list = QListWidget()
        self.conflict_list.setObjectName("conflicts")
        self.conflict_list.setWordWrap(True)
        self.conflict_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        layout.addWidget(self.conflict_list)
        choices = QHBoxLayout()
        self.conflict_buttons = {}
        for choice, text in (("qgis", tr("Use QGIS")), ("rhino", tr("Use Rhino")), ("both", tr("Keep both"))):
            button = QPushButton(text)
            button.setObjectName(f"resolve_{choice}")
            button.clicked.connect(lambda _checked=False, pick=choice: self.resolve(pick))
            choices.addWidget(button)
            self.conflict_buttons[choice] = button
        find = QPushButton(tr("Find conflicts"))
        find.clicked.connect(lambda _checked=False: controller.refresh_conflicts())
        choices.addWidget(find)
        self.conflict_buttons["find"] = find
        layout.addLayout(choices)

        self.summary = QPlainTextEdit()
        self.summary.setObjectName("linkSummary")
        self.summary.setReadOnly(True)
        layout.addWidget(self.summary)
        hint = QLabel(tr("Pull writes into the QGIS edit buffer: save or discard the layer edits as usual."))
        hint.setWordWrap(True)
        layout.addWidget(hint)

    def new_link(self):
        dialog = NewLinkDialog(self, self._controller)
        while dialog.exec_() == QDialog.Accepted:
            values = dialog.values()
            if not values["path"]:
                QMessageBox.warning(self, tr("New link"), tr("Choose a file name for the new GeoPackage."))
                continue
            if self._controller.create_link(**values):
                return
            state = self._controller.state
            QMessageBox.warning(self, tr("New link"), state.issues[-1].message if state.issues else tr("Failed."))

    def open_link(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("Open link GeoPackage"), "", "GeoPackage (*.gpkg)")
        if not path:
            return
        self._controller.open_link(path)
        offer = self._controller.link_offer()
        if offer and QMessageBox.question(self, tr("Open link"), offer[0]) == QMessageBox.Yes:
            run = {"match_units": self._controller.match_units_and_open, "adopt_qgis": self._controller.start_over_from_qgis}[offer[1]]
            run()

    def push(self):
        self._transfer(self._controller.push)

    def pull(self):
        self._transfer(self._controller.pull)

    def _transfer(self, action):
        try:
            action()
        except ConfirmationRequired as request:
            answer = QMessageBox.warning(self, tr("Confirm deletion"),
                                         "\n".join(request.reasons) + "\n\n" + tr("Continue and delete?"),
                                         QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer == QMessageBox.Yes:
                action(confirmed=True)

    def change_coordinates(self):
        link = self._controller.link
        if link is None:
            return
        dialog = CoordinateDialog(link.settings, self)
        while dialog.exec_() == QDialog.Accepted:
            request = dialog.request()
            plan = self._controller.preview_coordinates(**request)
            if plan is None:
                self._show_last_problem()
                continue
            note = ""
            if request["mode"] == "change":
                note = vcrs.transformation_note(vcrs.from_text(link.settings.crs),
                                                vcrs.combine(vcrs.from_text(request["crs"]), vcrs.from_text(request["vertical"])))
            if QMessageBox.question(self, tr("Coordinate system"), plan.text() + ("\n\n" + note if note else "") + "\n\n" + tr("Continue?"),
                                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                continue
            if not self._controller.change_coordinates(**request):
                self._show_last_problem()
            return

    def arcify(self):
        if self._controller.link is None:
            return
        dialog = ArcifyDialog(self)
        if dialog.exec_() != QDialog.Accepted:
            return
        where, tolerance = dialog.values()
        report = self._controller.arcify(where, tolerance)
        if report is None:
            return self._show_last_problem()
        if not report.changed:
            QMessageBox.information(self, tr("Arcify"), report.text())
            return
        if QMessageBox.question(self, tr("Arcify"), report.text() + "\n\n" + tr("Apply? Undo reverses it."),
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        done = self._controller.arcify(where, tolerance, True)
        if done is None:
            self._show_last_problem()
        elif done.problems:
            QMessageBox.warning(self, tr("Arcify"), done.text())

    def place_model(self):
        if self._controller.link is None:
            return
        self.anchor_dialog = AnchorDialog(self._controller, self._iface, self)
        self.anchor_dialog.show()

    def _show_last_problem(self):
        issues = self._controller.state.issues
        if issues:
            QMessageBox.warning(self, tr("Coordinate system"), issues[-1].message)

    def toggle_live(self, confirmed=False):
        if self._controller.state.link is LinkStatus.LIVE:
            self._controller.set_live(False)
            return
        plan = self._controller.preview()
        if plan is None:
            return
        if not plan.is_empty and not confirmed:
            question = (self._controller.state.link_summary + "\n\n"
                        + tr("These changes are applied first, then changes sync automatically. Continue?"))
            if QMessageBox.question(self, tr("Go live"), question) != QMessageBox.Yes:
                return
        self._controller.set_live(True, self.direction.currentData(), not plan.is_empty)

    def _change_direction(self):
        if self._controller.state.link is LinkStatus.LIVE:
            self._controller.set_live(True, self.direction.currentData())

    def resolve(self, choice):
        pairs = self._controller.state.conflicts
        chosen = [pairs[i.row()][0] for i in self.conflict_list.selectedIndexes() if i.row() < len(pairs)]
        if not chosen:
            QMessageBox.information(self, tr("Conflicts"), tr("Select one or more conflicts first."))
            return
        for conflict in chosen:
            if not self._controller.resolve_conflict(conflict, choice):
                break

    def render(self, state):
        running, linked = state.is_running, bool(state.link_name)
        for name in ("newLink", "openLink"):
            self.buttons[name].setEnabled(running)
        for name in ("closeLink", "preview", "push", "pull"):
            self.buttons[name].setEnabled(running and linked)
        self.live_button.setText(tr("Pause") if state.link is LinkStatus.LIVE else tr("Go live"))
        self.saved_as_button.setVisible(any(issue.code == "W_SAVED_AS" for issue in state.issues))
        for widget in (self.crs_button, self.anchor_button, self.arcify_button, self.live_button, self.direction, self.selection_box,
                       *self.conflict_buttons.values()):
            widget.setEnabled(running and linked)
        texts = [text for _, text in state.conflicts]
        if texts != [self.conflict_list.item(i).text() for i in range(self.conflict_list.count())]:
            self.conflict_list.clear()
            self.conflict_list.addItems(texts)
        issues = [f"• {i.message}" for i in state.issues[-50:]]
        self.summary.setPlainText("\n".join([state.link_summary] + ([""] + issues if issues else [])))
