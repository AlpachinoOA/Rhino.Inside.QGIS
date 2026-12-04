"""Choosing a horizontal system, a vertical system and the unit of heights."""
from qgis.core import QgsCoordinateReferenceSystem
from qgis.gui import QgsCoordinateReferenceSystemProxyModel, QgsProjectionSelectionWidget
from qgis.PyQt.QtCore import QCoreApplication
from qgis.PyQt.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QLabel, QWidget

from ..core import heights
from ..qgis_adapter import crs as vcrs


def tr(text):
    return QCoreApplication.translate("RhinoInsideQgis", text)


class CrsChoice:
    def __init__(self, crs, vertical=None):
        self.horizontal = QgsProjectionSelectionWidget()
        self.horizontal.setObjectName("horizontalCrs")
        self.horizontal.setCrs(vcrs.horizontal(crs))
        up = vertical if vertical is not None and vertical.isValid() else crs.verticalCrs()
        self.use_vertical = QCheckBox(tr("Heights have a vertical CRS"))
        self.use_vertical.setObjectName("useVerticalCrs")
        self.vertical = QgsProjectionSelectionWidget()
        self.vertical.setObjectName("verticalCrs")
        self.vertical.setFilters(QgsCoordinateReferenceSystemProxyModel.FilterVertical)
        self.row = QWidget()
        layout = QHBoxLayout(self.row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.use_vertical)
        layout.addWidget(self.vertical, 1)
        self.unit = QComboBox()
        self.unit.setObjectName("heightUnit")
        for text, value in ((tr("Same as the map unit"), ""), (tr("Metres"), "metres"), (tr("Feet"), "feet"),
                            (tr("US survey feet"), "us_survey_feet")):
            self.unit.addItem(text, value)
        self.suggest = QComboBox()
        self.suggest.setObjectName("heightSuggestions")
        self.suggest.addItem(tr("Common height systems\u2026"), "")
        for code, name, where in heights.SUGGESTIONS:
            known = QgsCoordinateReferenceSystem(code)
            if known.isValid() and known.hasVerticalAxis():
                self.suggest.addItem(f"{name} \u2013 {where} ({code})", code)
        self.suggest.activated.connect(self._suggested)
        self.meaning = QLabel()
        self.meaning.setObjectName("heightMeaning")
        self.meaning.setWordWrap(True)
        self.use_vertical.toggled.connect(self._sync)
        self.vertical.crsChanged.connect(self._sync)
        self.unit.currentIndexChanged.connect(self._sync)
        if up.isValid():
            self.vertical.setCrs(up)
            self.use_vertical.setChecked(True)
        self._sync()

    def _sync(self, *_):
        on = self.use_vertical.isChecked()
        self.vertical.setEnabled(on)
        self.unit.setEnabled(not on)  # a vertical system brings its own unit
        self.suggest.setEnabled(True)
        crs = self.vertical.crs()
        self.meaning.setText(tr(heights.meaning(crs.description() or crs.authid(), "") if on and crs.isValid()
                                else heights.meaning("", self.unit.currentText() if self.unit.currentData() else "")))

    def _suggested(self, index):
        code = self.suggest.itemData(index)
        if code:
            self.vertical.setCrs(QgsCoordinateReferenceSystem(code))
            self.use_vertical.setChecked(True)
        self.suggest.setCurrentIndex(0)

    def add_to(self, form):
        form.addRow(tr("Projected CRS:"), self.horizontal)
        form.addRow(tr("Vertical:"), self.row)
        form.addRow("", self.suggest)
        form.addRow(tr("Z means:"), self.meaning)
        form.addRow(tr("Height unit:"), self.unit)

    def vertical_crs(self):
        return self.vertical.crs() if self.use_vertical.isChecked() else QgsCoordinateReferenceSystem()

    def height_unit(self):
        return "" if self.use_vertical.isChecked() else self.unit.currentData()
