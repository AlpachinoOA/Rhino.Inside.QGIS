"""Rhino window pages: key-values of the selection, and the attribute list.

Import only while Rhino is running. Every .NET event handler catches its own
exceptions and is kept referenced in ``handlers``.
"""
import logging

import Eto.Drawing as drawing
import Eto.Forms as forms

log = logging.getLogger(__name__)
VARIES = "*varies*"


def _button(handlers, text, action):
    button = forms.Button()
    button.Text = text

    def clicked(sender, args):
        try:
            action()
        except Exception:
            log.exception("'%s' failed", text)

    button.Click += clicked
    handlers.append(clicked)
    return button


def _page(title, rows, stretch_index):
    layout = forms.DynamicLayout()
    layout.Padding = drawing.Padding(8)
    layout.Spacing = drawing.Size(6, 6)
    for index, row in enumerate(rows):
        if isinstance(row, tuple):
            line = forms.StackLayout()
            line.Orientation = forms.Orientation.Horizontal
            line.Spacing = 6
            for control in row:
                line.Items.Add(forms.StackLayoutItem(control))
            layout.AddRow(line)
        elif index == stretch_index:
            layout.Add(row, True, True)
        else:
            layout.AddRow(row)
    page = forms.TabPage()
    page.Text = title
    page.Content = layout
    return page


class SelectionPage:
    """Key-value editor for the selected Rhino objects (R-41)."""

    def __init__(self, rhino_side, handlers):
        """``rhino_side()`` returns the open link's Rhino adapter, or None."""
        self._side = rhino_side
        self.keys = []
        self.info = forms.Label()
        self.list = forms.ListBox()
        self.key = forms.TextBox()
        self.key.PlaceholderText = "key"
        self.key.Width = 130
        self.value = forms.TextBox()
        self.value.PlaceholderText = "value"
        self.value.Width = 160

        def picked(sender, args):
            try:
                index = self.list.SelectedIndex
                if 0 <= index < len(self.keys):
                    key, value = self.keys[index]
                    self.key.Text = key
                    self.value.Text = "" if value is None else value
            except Exception:
                log.exception("Selecting a key failed")

        self.list.SelectedIndexChanged += picked
        handlers.append(picked)
        self.page = _page("Selection", [
            _button(handlers, "Read selection", self.refresh), self.info, self.list, (self.key, self.value),
            (_button(handlers, "Set on selection", self.set_value),
             _button(handlers, "Remove from selection", self.remove_value))], stretch_index=2)

    def refresh(self):
        side = self._side()
        if side is None:
            self.info.Text = "Open a link first."
            return
        count, shared = side.selection_text()
        self.keys = list(shared.items())
        self.list.Items.Clear()
        for key, value in self.keys:
            self.list.Items.Add(f"{key} = {VARIES if value is None else value}")
        self.info.Text = f"{count} object(s) selected"

    def set_value(self):
        self._write(self.value.Text)

    def remove_value(self):
        self._write(None)

    def _write(self, value):
        side = self._side()
        if side is None or not self.key.Text:
            return
        changed = side.set_selection_text(self.key.Text, value)
        self.refresh()
        self.info.Text = f"Changed {changed} object(s). Pull to send the change to QGIS."


class ConflictPage:
    """Conflicts, resolvable from Rhino (R-34)."""

    def __init__(self, controller, handlers):
        self._controller = controller
        self._pairs = ()
        self.list = forms.ListBox()
        self.page = _page("Conflicts", [
            _button(handlers, "Find conflicts", controller.refresh_conflicts), self.list,
            (_button(handlers, "Use QGIS", lambda: self.resolve("qgis")),
             _button(handlers, "Use Rhino", lambda: self.resolve("rhino")),
             _button(handlers, "Keep both", lambda: self.resolve("both")))], stretch_index=1)

    def render(self, state):
        if state.conflicts == self._pairs:
            return
        self._pairs = state.conflicts
        self.list.Items.Clear()
        for _, text in self._pairs:
            self.list.Items.Add(text)
        self.page.Text = f"Conflicts ({len(self._pairs)})" if self._pairs else "Conflicts"

    def resolve(self, choice):
        index = self.list.SelectedIndex
        if 0 <= index < len(self._pairs):
            self._controller.resolve_conflict(self._pairs[index][0], choice)


class ListPage:
    """The attribute list with approve, rename and delete (R-21, R-22)."""

    def __init__(self, controller, owner, handlers):
        self._controller = controller
        self._owner = owner
        self.rows = []
        self.list = forms.ListBox()
        self.new_name = forms.TextBox()
        self.new_name.PlaceholderText = "new key name"
        self.new_name.Width = 160
        self.page = _page("Attributes", [
            _button(handlers, "Refresh list", self.refresh), self.list,
            (_button(handlers, "Approve", self.approve), _button(handlers, "Approve all", self.approve_all),
             _button(handlers, "Ignore / sync", self.toggle_ignore)),
            (self.new_name, _button(handlers, "Rename", self.rename), _button(handlers, "Delete", self.delete))],
            stretch_index=1)

    def refresh(self):
        self.rows = self._controller.attribute_rows()
        self.list.Items.Clear()
        for row in self.rows:
            status = "ignored" if row.direction == "ignore" else row.status
            self.list.Items.Add(f"{row.key}  ({row.table}, {row.type}, {status}, {row.count} obj.)")

    def _selected(self):
        index = self.list.SelectedIndex
        return self.rows[index] if 0 <= index < len(self.rows) else None

    def _confirm(self, text, default_no=False):
        default = forms.MessageBoxDefaultButton.No if default_no else forms.MessageBoxDefaultButton.Yes
        answer = forms.MessageBox.Show(self._owner(), text, "Attributes", forms.MessageBoxButtons.YesNo,
                                       forms.MessageBoxType.Question, default)
        return answer == forms.DialogResult.Yes

    def run(self, action, **args):
        change = self._controller.attribute_preview(action, **args)
        if change is None:
            return False
        if change.problems:
            forms.MessageBox.Show(self._owner(), change.text(), "Attributes")
            return False
        if not self._confirm(change.text() + "\n\nA backup is made first. Continue?", change.destructive):
            return False
        done = self._controller.attribute_apply(action, **args)
        self.refresh()
        return done

    def approve(self):
        row = self._selected()
        if row:
            self.run("approve", attr_id=row.attr_id)

    def approve_all(self):
        if self._confirm("Approve every pending attribute? New keys become text fields."):
            self._controller.approve_all_attributes()
            self.refresh()

    def toggle_ignore(self):
        row = self._selected()
        if row:
            self.run("ignore", attr_id=row.attr_id, ignored=row.direction != "ignore")

    def rename(self):
        row = self._selected()
        if row and self.new_name.Text:
            self.run("rename", attr_id=row.attr_id, new_key=self.new_name.Text)

    def delete(self):
        row = self._selected()
        if row:
            self.run("delete", attr_id=row.attr_id, keep_data=False)
