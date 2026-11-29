"""The attribute list in QGIS (docs/06-UI.md). All changes are previewed first."""
from qgis.PyQt.QtCore import QCoreApplication, Qt
from qgis.PyQt.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                                 QFormLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMenu,
                                 QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QTableWidget,
                                 QTableWidgetItem, QVBoxLayout, QWidget)

from ..core.schema import DIRECTIONS, PROPERTIES, plain_key
from ..core.types import TYPES


def tr(text):
    return QCoreApplication.translate("RhinoInsideQgis", text)


COLUMNS = (("label", "Key"), ("table", "Layer"), ("type", "Type"), ("state", "Status"), ("count", "Objects"), ("direction", "Direction"),
           ("invalid", "Invalid"), ("samples", "Examples"), ("field", "Field"), ("distinct", "Distinct"))


DIRECTION_NAMES = {"both": "Both ways", "to_qgis": "Rhino → QGIS", "to_rhino": "QGIS → Rhino",
                   "ignore": "Not synced"}


def state_text(row):
    if row.direction == "ignore":
        return tr("ignored")
    if row.status == "pending":
        return tr("pending (new field)") if row.field else tr("pending (new key)")
    return tr(row.status)


class AttributesTab(QWidget):
    def __init__(self, controller):
        super().__init__()
        self._controller = controller
        self.rows = []
        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText(tr("Filter by key or layer"))
        self.filter_edit.textChanged.connect(lambda _t: self._fill())
        top.addWidget(self.filter_edit)
        top.addWidget(self._button("refreshAttributes", tr("Refresh"), self.refresh))
        layout.addLayout(top)

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setObjectName("attributeTable")
        self.table.setHorizontalHeaderLabels([tr(title) for _, title in COLUMNS])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSortingEnabled(True)
        layout.addWidget(self.table)

        # a few menus instead of a wall of buttons; the key's menu also opens on right-click
        row = QHBoxLayout()
        self.buttons, self.actions_by_name = {}, {}
        self.key_menu = QMenu(self)
        menus = (
            ("addMenu", tr("Add"), QMenu(self), (("addAttribute", tr("New key…"), self.ask_add),
                                                 ("addProperty", tr("Rhino property…"), self.ask_property))),
            ("keyMenu", tr("Selected key"), self.key_menu, (
                ("approve", tr("Approve…"), self.ask_approve), ("rename", tr("Rename…"), self.ask_rename),
                ("retype", tr("Change type…"), self.ask_retype), ("direction", tr("Direction…"), self.ask_direction),
                ("ignore", tr("Ignore / sync"), self.toggle_ignore), ("merge", tr("Merge keys…"), self.ask_merge),
                ("settings", tr("Settings…"), self.ask_settings), ("delete", tr("Delete…"), self.ask_delete))),
            ("exportMenu", tr("Export"), QMenu(self), (
                ("exportList", tr("The attribute list…"), self.ask_export_list),
                ("exportValues", tr("Values…"), self.ask_export_values))))
        for name, text, menu, entries in menus:
            for entry, label, slot in entries:
                action = menu.addAction(label)
                action.setObjectName(entry)
                action.triggered.connect(lambda _checked=False, work=slot: work())
                self.actions_by_name[entry] = action
            button = QPushButton(text)
            button.setObjectName(name)
            button.setMenu(menu)
            row.addWidget(button)
            self.buttons[name] = button
        self.buttons["approveAll"] = self._button("approveAll", tr("Approve all"), self.approve_all)
        row.insertWidget(2, self.buttons["approveAll"])
        layout.addLayout(row)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._open_key_menu)

        policy = QHBoxLayout()
        policy.addWidget(QLabel(tr("New keys and fields:")))
        self.policy = QComboBox()
        self.policy.setObjectName("newKeyPolicy")
        self.policy.addItem(tr("Ask me first"), "ask")
        self.policy.addItem(tr("Add automatically as text"), "add")
        self.policy.activated.connect(lambda _i: controller.set_new_key_policy(self.policy.currentData()))
        policy.addWidget(self.policy)
        layout.addLayout(policy)
        self._link_name = ""

    def _open_key_menu(self, position):
        item = self.table.itemAt(position)
        if item is not None and self.buttons["keyMenu"].isEnabled():
            self.table.setCurrentItem(item)
            self.key_menu.popup(self.table.viewport().mapToGlobal(position))

    def _button(self, name, text, slot):
        button = QPushButton(text)
        button.setObjectName(name)
        button.clicked.connect(lambda _checked=False: slot())
        return button

    # -- display -------------------------------------------------------------
    def render(self, state):
        linked = state.is_running and bool(state.link_name)
        for widget in list(self.buttons.values()) + [self.policy, self.table]:
            widget.setEnabled(linked)
        if state.link_name != self._link_name:  # another link: the old list is meaningless
            self._link_name = state.link_name
            self.rows = []
            self._fill()
            if linked:
                self.policy.setCurrentIndex(self.policy.findData(self._controller.link.settings.new_keys))

    def refresh(self):
        self.rows = self._controller.attribute_rows()
        self._fill()

    def _fill(self):
        needle = self.filter_edit.text().lower()
        shown = [r for r in self.rows if needle in r.label.lower() or needle in r.table.lower()]
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(shown))
        for line, row in enumerate(shown):
            for column, (name, _) in enumerate(COLUMNS):
                value = (state_text(row) if name == "state"
                         else tr(DIRECTION_NAMES[row.direction]) if name == "direction" else getattr(row, name))
                item = QTableWidgetItem()
                item.setData(Qt.DisplayRole, value)
                item.setData(Qt.UserRole, row.attr_id)
                self.table.setItem(line, column, item)
        self.table.setSortingEnabled(True)

    def selected(self):
        item = self.table.currentItem()
        found = next((r for r in self.rows if item and r.attr_id == item.data(Qt.UserRole)), None)
        if found is None:
            QMessageBox.information(self, tr("Attributes"), tr("Select an attribute first."))
        return found

    # -- actions -------------------------------------------------------------
    def run(self, action, **args):
        """Preview, confirm, apply, refresh."""
        change = self._controller.attribute_preview(action, **args)
        if change is None:
            self._show_failure()
            return False
        if change.problems:
            QMessageBox.warning(self, tr("Attributes"), change.text())
            return False
        buttons = QMessageBox.Yes | QMessageBox.No
        default = QMessageBox.No if change.destructive else QMessageBox.Yes
        text = change.text() + "\n\n" + tr("A backup of the link file is made first. Continue?")
        if QMessageBox.question(self, tr("Confirm change"), text, buttons, default) != QMessageBox.Yes:
            return False
        done = self._controller.attribute_apply(action, **args)
        if not done:
            self._show_failure()
        self.refresh()
        return done

    def _show_failure(self):
        issues = self._controller.state.issues
        if issues:
            QMessageBox.warning(self, tr("Attributes"), issues[-1].message)

    def _ask_type(self, title, current):
        value, ok = QInputDialog.getItem(self, title, tr("Type:"), list(TYPES), list(TYPES).index(current), False)
        return value if ok else None

    def ask_add(self):
        tables = [layer.table for layer in self._controller.link.layers]
        table, ok = QInputDialog.getItem(self, tr("Add attribute"), tr("Layer:"), tables, 0, False)
        if not ok:
            return
        key, ok = QInputDialog.getText(self, tr("Add attribute"), tr("Key:"))
        if ok:
            kind = self._ask_type(tr("Add attribute"), "text")
            if kind:
                self.run("add", table=table, key=key, type=kind)

    def ask_approve(self):
        row = self.selected()
        if row:
            kind = self._ask_type(tr("Approve (suggested type is selected)"),
                                  row.type if row.field else row.suggested)
            if kind:
                self.run("approve", attr_id=row.attr_id, type=kind)

    def approve_all(self):
        pending = sum(r.status == "pending" for r in self._controller.attribute_rows())
        if not pending:
            QMessageBox.information(self, tr("Attributes"), tr("Nothing is waiting for approval."))
            return
        question = tr("Approve {} pending attribute(s)? New keys become text fields.").format(pending)
        if QMessageBox.question(self, tr("Approve all"), question) == QMessageBox.Yes:
            self._controller.approve_all_attributes()
            self.refresh()

    def ask_rename(self):
        row = self.selected()
        if row:
            name, ok = QInputDialog.getText(self, tr("Rename attribute"), tr("New key:"), text=plain_key(row.key))
            if ok:
                self.run("rename", attr_id=row.attr_id, new_key=name)

    def ask_retype(self):
        row = self.selected()
        if row:
            kind = self._ask_type(tr("Change type"), row.type)
            if kind and kind != row.type:
                self.run("retype", attr_id=row.attr_id, type=kind)

    def toggle_ignore(self):
        row = self.selected()
        if row:
            self.run("ignore", attr_id=row.attr_id, ignored=row.direction != "ignore")

    def ask_delete(self):
        row = self.selected()
        if not row:
            return
        choices = [tr("Stop syncing, keep the data"), tr("Delete the values on both sides")]
        choice, ok = QInputDialog.getItem(self, tr("Delete attribute"), tr("What should happen?"), choices, 0, False)
        if ok:
            self.run("delete", attr_id=row.attr_id, keep_data=choice == choices[0])

    def ask_property(self):
        tables = [layer.table for layer in self._controller.link.layers]
        table, ok = QInputDialog.getItem(self, tr("Rhino property"), tr("Layer:"), tables, 0, False)
        if not ok:
            return
        labels = [name if writable else tr("{} (display only)").format(name)
                  for name, (_, writable) in PROPERTIES.items()]
        chosen, ok = QInputDialog.getItem(self, tr("Rhino property"), tr("Property:"), labels, 0, False)
        if ok:
            self.run("add_property", table=table, name=chosen.split(" ")[0])

    def ask_direction(self):
        row = self.selected()
        if row:
            names = [tr(DIRECTION_NAMES[d]) for d in DIRECTIONS]
            chosen, ok = QInputDialog.getItem(self, tr("Sync direction"), tr("Direction:"), names,
                                              DIRECTIONS.index(row.direction), False)
            if ok and DIRECTIONS[names.index(chosen)] != row.direction:
                self.run("direction", attr_id=row.attr_id, direction=DIRECTIONS[names.index(chosen)])

    def ask_merge(self):
        row = self.selected()
        if not row:
            return
        others = [r for r in self.rows if r.table == row.table and r.attr_id != row.attr_id]
        if not others:
            QMessageBox.information(self, tr("Merge keys"), tr("This layer has no other key."))
            return
        labels = [r.label for r in others]
        chosen, ok = QInputDialog.getItem(self, tr("Merge keys"),
                                          tr("Move the values of '{}' into:").format(row.label), labels, 0, False)
        if not ok:
            return
        winners = [tr("Keep the value of '{}'").format(chosen), tr("Keep the value of '{}'").format(row.label)]
        winner, ok = QInputDialog.getItem(self, tr("Merge keys"), tr("When an object has both values:"), winners,
                                          0, False)
        if ok:
            self.run("merge", attr_id=row.attr_id, into=others[labels.index(chosen)].attr_id,
                     winner="target" if winner == winners[0] else "source")

    def ask_settings(self):
        row = self.selected()
        if row:
            dialog = SettingsDialog(row, self)
            if dialog.exec_() == QDialog.Accepted:
                changed = {k: v for k, v in dialog.values().items() if v != getattr(row, k)}
                if changed:
                    self.run("settings", attr_id=row.attr_id, **changed)

    def _ask_export(self, values):
        path, _ = QFileDialog.getSaveFileName(self, tr("Export CSV"), "", "CSV (*.csv)")
        if path:
            if not self._controller.export_attributes(path if path.lower().endswith(".csv") else path + ".csv",
                                                      values=values):
                self._show_failure()

    def ask_export_list(self):
        self._ask_export(False)

    def ask_export_values(self):
        self._ask_export(True)


class SettingsDialog(QDialog):
    """How one key is shown and checked in QGIS (R-21)."""

    def __init__(self, row, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Settings of '{}'").format(row.label))
        form = QFormLayout(self)
        self.alias = QLineEdit(row.alias)
        self.description = QLineEdit(row.description)
        self.unit = QLineEdit(row.unit)
        self.required = QCheckBox(tr("A value is required"))
        self.required.setChecked(row.required)
        self.default = QLineEdit(row.default)
        self.allowed = QPlainTextEdit(row.allowed)
        self.allowed.setPlaceholderText(tr("One per line. Leave empty to allow any value."))
        self.order = QSpinBox()
        self.order.setRange(-10000, 10000)
        self.order.setValue(row.order)
        for label, widget in ((tr("Alias in QGIS"), self.alias), (tr("Description"), self.description),
                              (tr("Unit"), self.unit), ("", self.required),
                              (tr("Default for new features"), self.default),
                              (tr("Permitted values"), self.allowed), (tr("Position in the list"), self.order)):
            form.addRow(label, widget)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def values(self):
        lines = [line.strip() for line in self.allowed.toPlainText().splitlines() if line.strip()]
        return {"alias": self.alias.text().strip(), "description": self.description.text().strip(),
                "unit": self.unit.text().strip(), "required": self.required.isChecked(),
                "default": self.default.text(), "allowed": "\n".join(lines), "order": self.order.value()}
