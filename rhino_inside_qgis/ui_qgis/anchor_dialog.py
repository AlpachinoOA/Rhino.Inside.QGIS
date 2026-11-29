"""Place the Rhino model on the map: pick a point in Rhino, say where it belongs.
Not modal, so that the user can pan the map and work in Rhino while it is open."""
from qgis.core import QgsCoordinateTransform, QgsProject
from qgis.gui import QgsMapToolEmitPoint
from qgis.PyQt.QtCore import QCoreApplication, Qt
from qgis.PyQt.QtWidgets import (QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QGridLayout, QGroupBox,
                                 QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout)

from ..qgis_adapter import crs as vcrs


def tr(text):
    return QCoreApplication.translate("RhinoInsideQgis", text)


def _box(name, limit=1e12):
    box = QDoubleSpinBox()
    box.setObjectName(name)
    box.setRange(-limit, limit)
    box.setDecimals(6)
    box.setGroupSeparatorShown(False)
    return box


class PointRow:
    """Three (or two) number boxes."""

    def __init__(self, name, count=3):
        self.boxes = [_box(f"{name}{axis}") for axis in "XYZ"[:count]]

    def add_to(self, grid, line, label, *buttons):
        grid.addWidget(QLabel(label), line, 0)
        for column, box in enumerate(self.boxes):
            grid.addWidget(box, line, column + 1)
        extra = QHBoxLayout()
        for button in buttons:
            extra.addWidget(button)
        grid.addLayout(extra, line, 4)

    def value(self):
        return tuple(box.value() for box in self.boxes)

    def set(self, values):
        for box, value in zip(self.boxes, values):
            box.setValue(value)


class AnchorDialog(QDialog):
    def __init__(self, controller, iface, parent=None):
        super().__init__(parent or iface.mainWindow())
        self._controller = controller
        self._iface = iface
        self._tool = None
        self.setObjectName("anchorDialog")
        self.setWindowTitle(tr("Place the Rhino model on the map"))
        settings = controller.link.settings
        layout = QVBoxLayout(self)
        intro = QLabel(tr("Choose a point of your Rhino model, for example a building corner at ground "
                          "level, and enter where it really is. The model may be drawn anywhere."))
        intro.setWordWrap(True)
        layout.addWidget(intro)

        grid = QGridLayout()
        for column, title in enumerate(("X / East", "Y / North", "Z / Height")):
            grid.addWidget(QLabel(tr(title)), 0, column + 1)
        self.model_point, self.map_point = PointRow("model"), PointRow("map")
        self.model_point.add_to(grid, 1, tr("Point in Rhino:"), self._button(
            "pickRhino", tr("Pick in Rhino"), lambda: self.pick_rhino(self.model_point)))
        self.map_point.add_to(grid, 2, tr("Belongs at (map):"), self._button(
            "pickMap", tr("Pick on map"), lambda: self.pick_map(self.map_point)))
        layout.addLayout(grid)
        # by default: where 0,0,0 is now
        self.map_point.set(settings.origin)

        turn = QHBoxLayout()
        turn.addWidget(QLabel(tr("Turn on the map (degrees, counter-clockwise):")))
        self.rotation = _box("rotation", 360)
        self.rotation.setValue(settings.rotation)
        turn.addWidget(self.rotation)
        layout.addLayout(turn)

        self.two_points = QGroupBox(tr("Work out the turn from a second point instead"))
        self.two_points.setObjectName("twoPoints")
        self.two_points.setCheckable(True)
        self.two_points.setChecked(False)
        second = QGridLayout(self.two_points)
        self.second_model, self.second_map = PointRow("secondModel"), PointRow("secondMap", 2)
        self.second_model.add_to(second, 0, tr("Second point in Rhino:"), self._button(
            "pickRhino2", tr("Pick in Rhino"), lambda: self.pick_rhino(self.second_model)))
        self.second_map.add_to(second, 1, tr("Belongs at (map):"), self._button(
            "pickMap2", tr("Pick on map"), lambda: self.pick_map(self.second_map)))
        self.two_points.toggled.connect(lambda on: self.rotation.setEnabled(not on))
        layout.addWidget(self.two_points)

        self.keep = QComboBox()
        self.keep.setObjectName("anchorKeep")
        self.keep.addItem(tr("Move the project on the map (the Rhino model stays as drawn)"), "model")
        self.keep.addItem(tr("Move the Rhino model (map positions stay)"), "map")
        layout.addWidget(QLabel(tr("For objects that are already linked:")))
        layout.addWidget(self.keep)

        buttons = QHBoxLayout()
        buttons.addWidget(self._button("earthAnchor", tr("From Rhino's Earth anchor"), self.from_earth_anchor))
        buttons.addStretch()
        buttons.addWidget(self._button("anchorApply", tr("Preview and apply\u2026"), self.apply))
        buttons.addWidget(self._button("anchorClose", tr("Close"), self.close))
        layout.addLayout(buttons)

    def _button(self, name, text, slot):
        button = QPushButton(text)
        button.setObjectName(name)
        button.setAutoDefault(False)
        button.clicked.connect(lambda _checked=False: slot())
        return button

    def request(self):
        two = self.two_points.isChecked()
        return {"model_point": self.model_point.value(), "map_point": self.map_point.value(),
                "rotation": self.rotation.value(),
                "second_model": self.second_model.value() if two else None,
                "second_map": self.second_map.value() if two else None, "keep": self.keep.currentData()}

    # -- picking ---------------------------------------------------------------
    def pick_rhino(self, row):
        self._controller.show_rhino()
        found = self._controller.pick_rhino_point(tr("Pick the point to place on the map (QGIS is waiting)"))
        if found is not None:
            row.set(found)
        self.raise_()
        self.activateWindow()

    def pick_map(self, row):
        canvas = self._iface.mapCanvas()
        previous = canvas.mapTool()
        tool = self._tool = QgsMapToolEmitPoint(canvas)

        def clicked(point, _button):
            snapped = canvas.snappingUtils().snapToMap(point)
            if snapped.isValid():
                point = snapped.point()
            link_crs = vcrs.horizontal(vcrs.from_text(self._controller.link.settings.crs))
            change = QgsCoordinateTransform(canvas.mapSettings().destinationCrs(), link_crs,
                                            QgsProject.instance())
            found = change.transform(point)
            row.boxes[0].setValue(found.x())
            row.boxes[1].setValue(found.y())
            canvas.unsetMapTool(tool)
            if previous is not None:
                canvas.setMapTool(previous)
            self.show()

        tool.canvasClicked.connect(clicked)
        canvas.setMapTool(tool)
        self.hide()
        self._iface.messageBar().pushInfo("Rhino.Inside",
                                          tr("Click the map position (snapping is used). Type the height."))

    def from_earth_anchor(self):
        found = self._controller.rhino_earth_anchor()
        if found is None:
            QMessageBox.information(self, self.windowTitle(), tr(
                "This Rhino file has no Earth anchor (set one with the EarthAnchorPoint command)."))
            return
        self.model_point.set(found["model_point"])
        self.map_point.set(found["map_point"])
        self.two_points.setChecked(False)
        self.rotation.setValue(found["rotation"])

    def apply(self, confirmed=False):
        request = self.request()
        plan = self._controller.preview_anchor(**request)
        if plan is None:
            return self._problem()
        if not confirmed and QMessageBox.question(
                self, self.windowTitle(), plan.text() + "\n\n" + tr("Continue?"),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return False
        if not self._controller.move_anchor(**request):
            return self._problem()
        self.accept()
        return True

    def _problem(self):
        issues = self._controller.state.issues
        if issues:
            QMessageBox.warning(self, self.windowTitle(), issues[-1].message)
        return False
