"""New link, step by step (docs/06-UI.md)."""
from qgis.core import QgsCoordinateTransform, QgsMapLayerType, QgsProject, QgsRectangle
from qgis.PyQt.QtCore import QCoreApplication, Qt
from qgis.PyQt.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout,
                                 QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
                                 QRadioButton, QToolButton, QVBoxLayout, QWizard, QWizardPage)

from ..core.transform import suggested_origin
from ..qgis_adapter import adopt as adoption
from ..qgis_adapter import crs as vcrs
from .crs_widgets import CrsChoice

FILE, LAYERS, COORDINATES, DISPLAY, CHECK = range(5)


def tr(text):
    return QCoreApplication.translate("RhinoInsideQgis", text)


def _vector_layers():
    return sorted((layer for layer in QgsProject.instance().mapLayers().values()
                   if layer.type() == QgsMapLayerType.VectorLayer and layer.isSpatial()),
                  key=lambda layer: layer.name().lower())


def _note(text):
    label = QLabel(text)
    label.setWordWrap(True)
    return label


class _Page(QWizardPage):
    def __init__(self, title, subtitle="", check=None, enter=None):
        super().__init__()
        self.setTitle(title)
        self.setSubTitle(subtitle)
        self._check, self._enter = check, enter
        self.body = QVBoxLayout(self)

    def initializePage(self):
        if self._enter:
            self._enter()

    def validatePage(self):
        problem = self._check() if self._check else ""
        if problem:
            QMessageBox.warning(self, tr("New link"), problem)
        return not problem


class NewLinkDialog(QWizard):
    def __init__(self, parent=None, controller=None):
        super().__init__(parent)
        self.controller = controller
        self.setWindowTitle(tr("New Rhino link"))
        self.setWizardStyle(QWizard.ModernStyle)
        self.setOption(QWizard.NoBackButtonOnStartPage, True)
        self.resize(560, 560)
        for number, page in enumerate((self._file_page(), self._layer_page(), self._coordinate_page(),
                                       self._display_page(), self._check_page())):
            self.setPage(number, page)

    # -- pages -----------------------------------------------------------------
    def _file_page(self):
        page = _Page(tr("Link file"), tr("A link lives in one GeoPackage."), self.file_problem)
        self.new_file = QRadioButton(tr("Make a new GeoPackage (your layers are copied, originals untouched)"))
        self.new_file.setObjectName("newFile")
        self.new_file.setChecked(True)
        self.in_place = QRadioButton(tr("Use an existing GeoPackage and link its layers where they are"))
        self.in_place.setObjectName("inPlace")
        for box in (self.new_file, self.in_place):
            page.body.addWidget(box)
        row = QHBoxLayout()
        self.path_edit = QLineEdit()
        self.path_edit.setObjectName("linkPath")
        browse = QToolButton()
        browse.setText("…")
        browse.clicked.connect(self._browse)
        row.addWidget(self.path_edit)
        row.addWidget(browse)
        page.body.addLayout(row)
        page.body.addWidget(_note(tr("In place: the chosen layers get a few rq_ fields. A copy of the file is "
                                     "saved first.")))
        return page

    def _layer_page(self):
        page = _Page(tr("Layers"), tr("What Rhino should see."), self.layer_problem, self.fill_adopt_list)
        self.adopt_label = QLabel(tr("Link in place (grey ones cannot be; hover to see why):"))
        self.adopt_list = QListWidget()
        self.adopt_list.setObjectName("adoptLayers")
        page.body.addWidget(self.adopt_label)
        page.body.addWidget(self.adopt_list)
        page.body.addWidget(QLabel(tr("Copy these layers into the link:")))
        self.layer_list = QListWidget()
        self.layer_list.setObjectName("copyLayers")
        for layer in _vector_layers():
            self.layer_list.addItem(self._item(layer))
        page.body.addWidget(self.layer_list)
        page.body.addWidget(QLabel(tr("Also create empty layers for objects drawn in Rhino:")))
        row = QHBoxLayout()
        self.families = {}
        for family, text in (("point", tr("Points")), ("line", tr("Lines")), ("polygon", tr("Polygons"))):
            box = QCheckBox(text)
            row.addWidget(box)
            self.families[family] = box
        page.body.addLayout(row)
        self.all_layers = QCheckBox(tr("Sync everything drawn in Rhino, on any layer (adds QGIS layers as needed)"))
        self.all_layers.setObjectName("wizardAllLayers")
        self.all_layers.setChecked(True)
        page.body.addWidget(self.all_layers)
        return page

    def _coordinate_page(self):
        page = _Page(tr("Coordinates"), tr("Where Rhino's 0,0,0 is on the map."), self.coordinate_problem,
                     self.enter_coordinates)
        form = QFormLayout()
        self.crs_choice = CrsChoice(QgsProject.instance().crs(), QgsProject.instance().verticalCrs())
        self.crs = self.crs_choice.horizontal
        self.crs_choice.add_to(form)
        self.origin = []
        row = QHBoxLayout()
        for axis in "XYZ":
            box = QDoubleSpinBox()
            box.setRange(-1e9, 1e9)
            box.setDecimals(3)
            box.setPrefix(f"{axis} ")
            row.addWidget(box)
            self.origin.append(box)
        form.addRow(tr("Rhino origin (map):"), row)
        settled = self.controller.document_system() if getattr(self, "controller", None) is not None else None
        if settled is not None:  # the Rhino document already has a coordinate system: start from it
            self.crs.setCrs(vcrs.from_text(settled[0]))
            for box, value in zip(self.origin, settled[1]):
                box.setValue(value)
        suggest = QPushButton(tr("Suggest origin from the chosen layers"))
        suggest.clicked.connect(self.suggest_origin)
        form.addRow("", suggest)
        if settled is not None:  # set once for the document: used here, changed in Rhino's panel (Place tab)
            for widget in (self.crs, *self.origin, suggest):
                widget.setEnabled(False)
            form.addRow("", _note(tr("This is the coordinate system of the Rhino document. Change it in Rhino's panel, on the Place tab.")))
        page.body.addLayout(form)
        page.body.addWidget(_note(tr("Already drawn near 0,0,0, or turned to project north? Choose any origin "
                                     "now and use Place model on map after the link is made.")))
        return page

    def _display_page(self):
        page = _Page(tr("Display and keys"), tr("These can be left as they are."))
        form = QFormLayout()
        self.proxy_mode = QComboBox()
        self.proxy_mode.addItem(tr("3D faces"), "surface")
        self.proxy_mode.addItem(tr("2D footprint (outline)"), "footprint")
        self.proxy_mode.addItem(tr("Centre point (very heavy models)"), "centroid")
        form.addRow(tr("Surfaces and solids show as:"), self.proxy_mode)
        self.quality = QComboBox()
        for text, value in ((tr("Draft"), "draft"), (tr("Standard"), "standard"), (tr("Fine"), "fine")):
            self.quality.addItem(text, value)
        self.quality.setCurrentIndex(1)
        form.addRow(tr("Display quality:"), self.quality)
        self.compact = QCheckBox(tr("Compact: one QGIS layer per kind of shape (much faster with many layers)"))
        self.compact.setObjectName("wizardCompact")
        self.compact.setToolTip(tr("At most three QGIS layers (points, lines, polygons). Each feature keeps its "
                                   "Rhino layer name in a column; the legend shows and hides Rhino layers."))
        form.addRow(self.compact)
        self.new_keys = QComboBox()
        self.new_keys.setObjectName("wizardNewKeys")
        self.new_keys.addItem(tr("Add them automatically"), "add")
        self.new_keys.addItem(tr("Ask me first"), "ask")
        form.addRow(tr("New Rhino keys and QGIS fields:"), self.new_keys)
        page.body.addLayout(form)
        return page

    def _check_page(self):
        page = _Page(tr("Check and create"), tr("Nothing is sent to Rhino until you push."), enter=self.describe)
        self.summary = _note("")
        self.summary.setObjectName("wizardSummary")
        self.summary.setTextInteractionFlags(Qt.TextSelectableByMouse)
        page.body.addWidget(self.summary)
        return page

    # -- behaviour ---------------------------------------------------------------
    def _item(self, layer, reason=""):
        item = QListWidgetItem(layer.name())
        item.setData(Qt.UserRole, layer.id())
        item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
        item.setCheckState(Qt.Unchecked)
        if reason:
            item.setFlags(item.flags() & ~Qt.ItemIsEnabled)
            item.setToolTip(reason)
            item.setText(f"{layer.name()} — {reason}")
        return item

    def _browse(self):
        if self.in_place.isChecked():
            path, _ = QFileDialog.getOpenFileName(self, tr("GeoPackage to link"), "", "GeoPackage (*.gpkg)")
        else:
            path, _ = QFileDialog.getSaveFileName(self, tr("New link GeoPackage"), "", "GeoPackage (*.gpkg)")
        if path:
            self.path_edit.setText(path if path.lower().endswith(".gpkg") else path + ".gpkg")

    def path(self):
        return self.path_edit.text().strip()

    def file_problem(self):
        return "" if self.path() else tr("Choose the GeoPackage file.")

    def fill_adopt_list(self):
        wanted = self.in_place.isChecked()
        self.adopt_label.setVisible(wanted)
        self.adopt_list.setVisible(wanted)
        checked = {layer.id() for layer in self.adopted()}
        self.adopt_list.clear()
        if not wanted:
            return
        for layer in _vector_layers():
            file = adoption.source_of(layer)[0]
            if file and adoption.same_file(file, self.path()):
                item = self._item(layer, adoption.why_not(layer, self.path()))
                if layer.id() in checked:
                    item.setCheckState(Qt.Checked)
                self.adopt_list.addItem(item)
        if not self.adopt_list.count():
            self.adopt_list.addItem(QListWidgetItem(tr("Add this file's layers to the QGIS project first.")))

    def _checked(self, widget):
        project = QgsProject.instance()
        items = (widget.item(i) for i in range(widget.count()))
        return [project.mapLayer(i.data(Qt.UserRole)) for i in items if i.data(Qt.UserRole)
                and i.checkState() == Qt.Checked]

    def adopted(self):
        return self._checked(self.adopt_list) if self.in_place.isChecked() else []

    def sources(self):
        taken = {layer.id() for layer in self.adopted()}
        return [layer for layer in self._checked(self.layer_list) if layer.id() not in taken]

    def layer_problem(self):
        if self.adopted() or self.sources() or any(box.isChecked() for box in self.families.values()):
            return ""
        return tr("Choose at least one layer.")

    def enter_coordinates(self):
        adopted = self.adopted()
        self.crs.setEnabled(not adopted)
        if adopted:  # layers linked in place keep their coordinate system
            self.crs.setCrs(vcrs.horizontal(adopted[0].crs()))
        if all(box.value() == 0 for box in self.origin):
            self.suggest_origin()

    def coordinate_problem(self):
        flat = self.crs.crs()
        if not flat.isValid() or flat.isGeographic():
            return tr("Choose a projected coordinate system (in metres or feet, not degrees).")
        for layer in self.adopted():
            reason = adoption.why_not(layer, self.path(), flat)
            if reason:
                return f"{layer.name()}: {reason}"
        return ""

    def suggest_origin(self):
        target, extent = self.crs.crs(), QgsRectangle()
        extent.setMinimal()
        for layer in self.adopted() + self.sources():
            if layer.featureCount() == 0:
                continue
            transform = QgsCoordinateTransform(layer.crs(), target, QgsProject.instance())
            extent.combineExtentWith(transform.transformBoundingBox(layer.extent()))
        if extent.isEmpty() and not extent.isFinite():
            return
        if extent.xMinimum() <= extent.xMaximum():
            values = suggested_origin(extent.xMinimum(), extent.yMinimum(), extent.xMaximum(), extent.yMaximum())
            for box, value in zip(self.origin, values):
                box.setValue(value)

    def describe(self):
        values = self.values()
        names = lambda layers: ", ".join(layer.name() for layer in layers) or tr("none")
        lines = [tr("File: {}").format(values["path"]),
                 tr("Linked in place: {}").format(names(values["adopt"])),
                 tr("Copied: {}").format(names(values["sources"])),
                 tr("Empty Rhino layers: {}").format(", ".join(values["rhino_layers"]) or tr("none")),
                 tr("Coordinate system: {}").format(values["crs"].authid() or values["crs"].description()),
                 tr("Rhino 0,0,0 is at {}").format(", ".join(f"{v:.3f}" for v in values["origin"])),
                 tr("The link uses the open Rhino document and its units.")]
        self.summary.setText("\n\n".join(lines))

    def values(self):
        return {"path": self.path(), "crs": self.crs.crs(),
                "origin": tuple(box.value() for box in self.origin), "sources": self.sources(),
                "rhino_layers": [f for f, box in self.families.items() if box.isChecked()],
                "proxy_mode": self.proxy_mode.currentData(), "quality": self.quality.currentData(),
                "vertical": self.crs_choice.vertical_crs(), "height_unit": self.crs_choice.height_unit(),
                "new_keys": self.new_keys.currentData(), "adopt": self.adopted(),
                "compact": self.compact.isChecked(),
                "all_layers": self.all_layers.isChecked()}
