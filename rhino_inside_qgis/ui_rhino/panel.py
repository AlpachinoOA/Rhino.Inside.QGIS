"""Rhino-side status window in Eto (delivery stage 1 of docs/06-UI.md).

Import only while Rhino is running.
"""
import logging

import clr

clr.AddReference("Eto")

import Eto.Drawing as drawing  # noqa: E402
import Eto.Forms as forms  # noqa: E402
from Rhino.UI import RhinoEtoApp  # noqa: E402

from ..core.session import ConfirmationRequired  # noqa: E402
from ..app.state import LinkStatus  # noqa: E402
from .attributes_pages import ConflictPage, ListPage, SelectionPage  # noqa: E402

log = logging.getLogger(__name__)


class RhinoPanel:
    """A modeless window owned by Rhino, rendering the shared controller state."""

    def __init__(self, controller, show_qgis):
        self._controller = controller
        self._show_qgis = show_qgis
        self._form = None
        self._unsubscribe = None
        self._handlers = []  # keep .NET delegates alive

    @property
    def is_open(self):
        return self._form is not None

    @property
    def status_text(self):
        return self._rhino.Text if self._form is not None else ""

    def show(self):
        if self._form is not None:
            self._form.BringToFront()
            return
        form = forms.Form()
        form.Title = "Rhino.Inside.QGIS"
        form.Owner = RhinoEtoApp.MainWindow
        form.ClientSize = drawing.Size(420, 420)

        self._rhino = forms.Label()
        self._link = forms.Label()
        self._message = forms.Label()
        self._message.Wrap = forms.WrapMode.Word
        back = forms.Button()
        back.Text = "Show QGIS"
        preview = forms.Button()
        preview.Text = "Preview changes"
        push = forms.Button()
        push.Text = "Push from QGIS"
        pull = forms.Button()
        pull.Text = "Pull to QGIS"

        def on_back(sender, args):
            try:
                self._show_qgis()
            except Exception:
                log.exception("Show QGIS failed")

        def on_closed(sender, args):
            self._detach()

        def on_preview(sender, args):
            self._controller.preview()

        def on_push(sender, args):
            self._transfer(self._controller.push)

        def on_pull(sender, args):
            self._transfer(self._controller.pull)

        live = forms.Button()
        live.Text = "Go live"

        def on_live(sender, args):
            try:
                self.toggle_live()
            except Exception:
                log.exception("Switching the live link failed")

        live.Click += on_live
        self._live_button = live
        back.Click += on_back
        preview.Click += on_preview
        push.Click += on_push
        pull.Click += on_pull
        form.Closed += on_closed
        self._handlers = [on_back, on_closed, on_preview, on_push, on_pull, on_live]
        self._link_buttons = (preview, push, pull, live)

        layout = forms.DynamicLayout()
        layout.Padding = drawing.Padding(8)
        layout.Spacing = drawing.Size(6, 6)
        for control in (self._rhino, self._link, self._message, live, preview, push, pull, back):
            layout.AddRow(control)
        layout.AddRow(None)
        link_page = forms.TabPage()
        link_page.Text = "Link"
        link_page.Content = layout

        def rhino_side():
            return self._controller.link.rhino if self._controller.link is not None else None

        self.selection_page = SelectionPage(rhino_side, self._handlers)
        self.list_page = ListPage(self._controller, lambda: self._form, self._handlers)
        self.conflict_page = ConflictPage(self._controller, self._handlers)
        tabs = forms.TabControl()
        for page in (link_page, self.selection_page.page, self.list_page.page, self.conflict_page.page):
            tabs.Pages.Add(page)
        form.Content = tabs
        self._form = form
        self._unsubscribe = self._controller.subscribe(self.render)
        form.Show()

    def render(self, state):
        if self._form is None:
            return
        self._rhino.Text = f"Rhino: {state.rhino_text}"
        self._link.Text = f"Link: {state.link_text}"
        lines = [state.link_summary]
        if state.issues:
            lines.append(f"{len(state.issues)} issue(s). Latest: {state.issues[-1].message}")
        self._message.Text = "\n".join(line for line in lines if line)
        for button in self._link_buttons:
            button.Enabled = bool(state.link_name)
        self._live_button.Text = "Pause" if state.link is LinkStatus.LIVE else "Go live"
        self.conflict_page.render(state)

    def toggle_live(self, confirmed=False):
        if self._controller.state.link is LinkStatus.LIVE:
            self._controller.set_live(False)
            return
        plan = self._controller.preview()
        if plan is None:
            return
        if not plan.is_empty and not confirmed:
            answer = forms.MessageBox.Show(
                self._form, self._controller.state.link_summary
                + "\n\nThese changes are applied first, then changes sync automatically. Continue?",
                "Go live", forms.MessageBoxButtons.YesNo, forms.MessageBoxType.Question,
                forms.MessageBoxDefaultButton.Yes)
            if answer != forms.DialogResult.Yes:
                return
        self._controller.set_live(True)

    def _transfer(self, action):
        """Runs push or pull, asking in Rhino before anything is mass-deleted."""
        try:
            try:
                action()
            except ConfirmationRequired as request:
                answer = forms.MessageBox.Show(
                    self._form, "\n".join(request.reasons) + "\n\nContinue and delete?", "Confirm deletion",
                    forms.MessageBoxButtons.YesNo, forms.MessageBoxType.Warning, forms.MessageBoxDefaultButton.No)
                if answer == forms.DialogResult.Yes:
                    action(confirmed=True)
        except Exception:  # never let an exception cross into .NET
            log.exception("Sync from the Rhino panel failed")

    def _detach(self):
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        self._form = None

    def close(self):
        form = self._form
        self._detach()
        if form is not None:
            form.Close()
