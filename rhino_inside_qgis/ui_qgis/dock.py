"""QGIS side panel, Session tab (docs/06-UI.md). Holds no logic beyond display."""
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QCoreApplication, Qt, QTimer
from qgis.PyQt.QtWidgets import (QDockWidget, QFileDialog, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout,
                                 QLabel, QLineEdit, QListWidget, QPushButton, QTabWidget, QToolButton,
                                 QVBoxLayout, QWidget)

from .attributes_tab import AttributesTab
from .link_tab import LinkTab
from .more_tabs import IssuesTab, LayersTab, SettingsTab


def tr(text):
    return QCoreApplication.translate("RhinoInsideQgis", text)


class RhinoDock(QDockWidget):
    def __init__(self, controller, host, settings, show_rhino_panel, iface, parent=None, actions=None):
        """``actions`` supplies export_diagnostics(path), show_in(side, uuid), log_file() and
        load_rhino_plugin()."""
        super().__init__(tr("Rhino.Inside"), parent)
        self.setObjectName("RhinoInsideQgisDock")
        self._controller = controller
        self._iface = iface
        self._host = host
        self._settings = settings
        self._show_rhino_panel = show_rhino_panel

        body = QWidget()
        outer = QVBoxLayout(body)
        header = QFormLayout()
        self.rhino_label = QLabel()
        self.rhino_label.setObjectName("rhinoStatus")
        self.link_label = QLabel()
        self.link_label.setObjectName("linkStatus")
        header.addRow(tr("Rhino:"), self.rhino_label)
        header.addRow(tr("Link:"), self.link_label)
        outer.addLayout(header)
        self.next_label = QLabel()
        self.next_label.setObjectName("nextStep")
        self.next_label.setWordWrap(True)
        self.next_label.setStyleSheet("QLabel { background: #eef5ea; border: 1px solid #c9dcc0; border-radius: 4px; padding: 6px; }")
        outer.addWidget(self.next_label)

        tabs = QTabWidget()
        tabs.addTab(self._session_tab(), tr("Session"))
        self.link_tab = LinkTab(controller, iface)
        tabs.addTab(self.link_tab, tr("Link"))
        self.attributes_tab = AttributesTab(controller)
        tabs.addTab(self.attributes_tab, tr("Keys"))
        self.layers_tab = LayersTab(controller)
        tabs.addTab(self.layers_tab, tr("Layers"))
        self.issues_tab = IssuesTab(controller, actions.export_diagnostics, actions.show_in, {
            "go_live": self.link_tab.toggle_live, "preview": controller.preview, "push": self.link_tab.push,
            "pull": self.link_tab.pull, "use_file": controller.use_this_rhino_file, "start_rhino": controller.start_rhino,
            "place_model": self.link_tab.place_model, "match_units": controller.match_units_and_open,
            "adopt_qgis": controller.start_over_from_qgis})
        tabs.addTab(self.issues_tab, tr("Problems"))
        self.settings_tab = SettingsTab(controller, settings, actions.log_file, actions)
        tabs.addTab(self.settings_tab, tr("Settings"))
        self.tabs = tabs
        outer.addWidget(tabs)
        self.setWidget(body)
        self._offered_fields = ""
        self._fields_prompt = None
        self._unsubscribe = controller.subscribe(self.render)
        self.refresh_checks()

    def _show_rhino_and_panel(self):
        self._controller.show_rhino()
        self._show_rhino_panel()

    def _session_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)

        actions = QGridLayout()
        self.start_button = self._button(tr("Start Rhino"), self._start, "startRhino")
        # one button: the Rhino window together with its Rhino.Inside panel
        self.show_button = self._button(tr("Show Rhino"), self._show_rhino_and_panel, "showRhino")
        self.grasshopper_button = self._button(tr("Grasshopper"), self._controller.open_grasshopper,
                                               "openGrasshopper")
        actions.addWidget(self.start_button, 0, 0, 1, 2)
        actions.addWidget(self.show_button, 1, 0)
        actions.addWidget(self.grasshopper_button, 1, 1)
        layout.addLayout(actions)

        self.error_label = QLabel()
        self.error_label.setObjectName("errorText")
        self.error_label.setWordWrap(True)
        self.error_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.error_label)

        location = QGroupBox(tr("Rhino System folder"))
        row = QHBoxLayout(location)
        self.path_edit = QLineEdit(self._settings.rhino_path())
        self.path_edit.setObjectName("rhinoPath")
        self.path_edit.setPlaceholderText(tr("Detected automatically"))
        self.path_edit.editingFinished.connect(self._save_path)
        browse = QToolButton()
        browse.setText("…")
        browse.setToolTip(tr("Choose the Rhino System folder"))
        browse.clicked.connect(self._browse)
        row.addWidget(self.path_edit)
        row.addWidget(browse)
        layout.addWidget(location)

        checks = QGroupBox(tr("System checks"))
        column = QVBoxLayout(checks)
        self.check_list = QListWidget()
        self.check_list.setObjectName("checks")
        self.check_list.setWordWrap(True)
        column.addWidget(self.check_list)
        column.addWidget(self._button(tr("Check again"), self.refresh_checks, "checkAgain"))
        layout.addWidget(checks)
        return page

    def _button(self, text, slot, name):
        button = QPushButton(text)
        button.setObjectName(name)
        button.clicked.connect(lambda _checked=False: slot())
        return button

    def _start(self):
        self._save_path()
        self.start_button.setEnabled(False)
        self.rhino_label.setText(tr("Starting…"))
        # let the label repaint: starting Rhino blocks the main thread for a few seconds
        QTimer.singleShot(50, self._start_now)

    def _start_now(self):
        if self._controller.start_rhino():
            self._show_rhino_panel()
        self.refresh_checks()

    def _save_path(self):
        self._settings.set_rhino_path(self.path_edit.text().strip())

    def _browse(self):
        folder = QFileDialog.getExistingDirectory(self, tr("Rhino System folder"), self.path_edit.text())
        if folder:
            self.path_edit.setText(folder)
            self._save_path()
            self.refresh_checks()

    def refresh_checks(self):
        self.check_list.clear()
        for check in self._host.preflight():
            mark = tr("OK") if check.ok else tr("Problem")
            hint = "" if check.ok else f"\n{check.suggested_action}"
            self.check_list.addItem(f"{mark}: {check.name} — {check.detail}{hint}")

    def _offer_new_fields(self, state):
        """A one-click way to send fields made in QGIS, for example by the field calculator."""
        message = next((i.message for i in state.issues if i.code == "I_NEW_FIELDS"), "")
        if message == self._offered_fields:
            return
        self._offered_fields = message
        if not message:
            return
        bar = self._iface.messageBar()
        widget = bar.createMessage("Rhino.Inside", message)
        button = QPushButton(tr("Send to Rhino"))
        button.setObjectName("sendNewFields")
        self._fields_prompt = widget
        # a method of the dock, not a closure: the prompt can be destroyed during the call
        button.clicked.connect(self._send_new_fields)
        widget.layout().addWidget(button)
        bar.pushWidget(widget)

    def _send_new_fields(self, _checked=False):
        # leave the click handler before anything changes the interface
        QTimer.singleShot(0, self._send_now)

    def _send_now(self):
        self._controller.send_new_fields()
        widget, self._fields_prompt = self._fields_prompt, None
        if widget is not None and not sip.isdeleted(widget):
            self._iface.messageBar().popWidget(widget)

    def render(self, state):
        self._offer_new_fields(state)
        self.rhino_label.setText(state.rhino_text)
        self.link_label.setText(state.link_text)
        self.next_label.setText(tr(state.next_step))
        self.link_tab.render(state)
        self.attributes_tab.render(state)
        self.layers_tab.render(state)
        self.issues_tab.render(state)
        count = len(state.issues)
        self.tabs.setTabText(self.tabs.indexOf(self.issues_tab),
                             tr("Problems") + (f" ({count})" if count else ""))
        self.start_button.setEnabled(state.can_start)
        for button in (self.show_button, self.grasshopper_button):
            button.setEnabled(state.is_running)
        self.path_edit.setEnabled(state.can_start)
        message = state.error_message
        if state.issues:
            latest = state.issues[-1]
            message = f"{latest.message}\n{latest.suggested_action}".strip()
        self.error_label.setText(message)
        self.error_label.setVisible(bool(message))

    def dispose(self):
        self._unsubscribe()
