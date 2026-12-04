using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json;
using Eto.Drawing;
using Eto.Forms;

namespace RhinoQgis
{
    // The two key pages: "Objects" edits the key-values of what is selected, "Key list"
    // manages the keys of the link (docs/04-ATTRIBUTES.md).
    public partial class RqPanel
    {
        // -- Objects ----------------------------------------------------------------
        private readonly Label _objectInfo = Skin.Note("Select objects in Rhino to see their key-values.");
        private readonly TextBox _valueSearch = Skin.Input("search keys and values");
        private readonly RunList _values = new RunList(240) { Headers = new[] { "KEY", "VALUE" }, Widths = new[] { 0.42f, 0.58f } };
        private readonly TextBox _key = Skin.Input("key"), _value = Skin.Input("value, then Enter");
        private readonly List<(string Key, string Value, bool Varies)> _selected = new List<(string, string, bool)>();
        private List<(string Key, string Value, bool Varies)> _shownValues = new List<(string, string, bool)>();
        private bool _selectionDirty = true;
        private string _syncedAt = "";

        private Control ObjectPage()
        {
            _readAgain = Button("Read this large selection", RefreshSelection);
            _readAgain.Visible = false;
            _valueSearch.TextChanged += (s, e) => ShowValues();
            _values.SelectionChanged += (s, e) =>
            {
                var index = _values.SelectedIndex;
                if (index < 0 || index >= _shownValues.Count) return;
                _key.Text = _shownValues[index].Key;
                _value.Text = _shownValues[index].Varies ? "" : _shownValues[index].Value;
            };
            _values.Activated += (s, e) => { _value.Focus(); _value.SelectAll(); };
            _values.DeletePressed += (s, e) => Guard(() => SetValue(null));
            _value.KeyDown += (s, e) =>
            {
                if (e.Key != Keys.Enter) return;
                Guard(() => SetValue(_value.Text));
                e.Handled = true;
            };
            var save = new FlatBtn("Save value", true);
            save.Click += (s, e) => Guard(() => SetValue(_value.Text));
            var remove = Button("Remove key", () => SetValue(null));
            var rename = Button("Rename key…", RenameOnSelection);
            var copy = Button("Copy table", () =>
                Clipboard.Instance.Text = string.Join("\n", _selected.Select(v => $"{v.Key}\t{(v.Varies ? "" : v.Value)}")));
            var select = Button("Select in QGIS", () => Actions.Run("select_in_qgis", new { zoom = false }));
            var zoom = Button("Zoom in QGIS", () => Actions.Run("select_in_qgis", new { zoom = true }));
            var arcify = Button("Arcify selected polylines…", Arcify);
            _arcTolerance.Text = "10";
            Needs(save, remove, rename, copy, select, zoom, arcify);
            return PageOf(
                Skin.Header("Values of the selected objects"), _objectInfo, _readAgain, _valueSearch, _values,
                Skin.Note("Click a row to edit it. A new name in the key box adds a key to every selected object."),
                Skin.Side(_key, _value), save, Skin.Side(rename, remove, copy),
                Skin.Header("In QGIS"), Skin.Side(select, zoom),
                Skin.Header("Arcs"),
                Skin.Note("Turns segmented polylines back into true arcs. Corners stay corners."),
                Skin.Field("Largest deviation (mm)", _arcTolerance), arcify);
        }

        private void RefreshSelection()
        {
            var reply = Bridge.Call("selection");
            _selected.Clear();
            if (!reply.Ok) { _objectInfo.Text = reply.Error; ShowValues(); return; }
            var count = reply.Text("count");
            _objectInfo.Text = count == "0"
                ? "Select objects in Rhino to see their key-values."
                : $"{count} object(s) selected\n{reply.Text("info")}";
            foreach (var item in reply.Data.GetProperty("values").EnumerateArray())
                _selected.Add((Reply.TextOf(item, "key"), Reply.TextOf(item, "value"), item.GetProperty("varies").GetBoolean()));
            ShowValues();
        }

        private void ShowValues()
        {
            var needle = _valueSearch.Text?.Trim() ?? "";
            _shownValues = _selected.Where(v => needle.Length == 0
                || v.Key.IndexOf(needle, StringComparison.OrdinalIgnoreCase) >= 0
                || v.Value.IndexOf(needle, StringComparison.OrdinalIgnoreCase) >= 0).ToList();
            _values.Muted = new HashSet<int>(Enumerable.Range(0, _shownValues.Count).Where(i => _shownValues[i].Varies));
            _values.SetItems(_shownValues.Select(v => $"{v.Key}\t{(v.Varies ? "‹differs between objects›" : v.Value)}"));
        }

        private void SetValue(string? value)
        {
            var key = _key.Text.Trim();
            if (key.Length == 0) { Actions.Tell("Type a key name, or click a row."); return; }
            if (!Actions.Run("set_selection_text", new { key, value })) return;
            _key.Text = ""; _value.Text = "";   // ready for the next one
            RefreshSelection();
        }

        private void RenameOnSelection()
        {
            var old = _key.Text.Trim();
            if (_selected.All(v => v.Key != old)) { Actions.Tell("Click the row of the key to rename first."); return; }
            var name = new TextBox { Text = old };
            if (!Ask("Rename on the selected objects", "Each object keeps its own value.", ("New name", name))) return;
            if (name.Text.Trim().Length == 0 || name.Text.Trim() == old) return;
            if (Actions.Run("rename_selection_key", new { old, @new = name.Text.Trim() }))
            {
                _key.Text = name.Text.Trim();
                RefreshSelection();
            }
        }

        // -- Key list ----------------------------------------------------------------
        private readonly TextBox _keySearch = Skin.Input("search keys and layers");
        private readonly RunList _attributes = new RunList(260)
        {
            Headers = new[] { "KEY", "TYPE", "LAYER", "USED" }, Widths = new[] { 0.40f, 0.16f, 0.32f, 0.12f },
        };
        private readonly Label _pending = new Label { Font = Skin.Small, TextColor = Skin.Accent, Wrap = WrapMode.Word };
        private readonly Label _attributeInfo = Skin.Note();
        private readonly TextBox _newName = Skin.Input("key name");
        private readonly Pick _types = new Pick(), _layerChoice = new Pick(), _properties = new Pick();
        private readonly Pick _keyDirection = new Pick("Both ways", "Rhino to QGIS", "QGIS to Rhino", "Not synced");
        private static readonly string[] KeyDirections = { "both", "to_qgis", "to_rhino", "ignore" };
        private Control _editKey = null!;
        private FlatBtn _approve = null!, _approveAll = null!;
        private List<JsonElement> _rows = new List<JsonElement>();
        private List<JsonElement> _shownRows = new List<JsonElement>();

        /// <summary>The Objects tab: the values of the selected objects, then the list of every key in the link.</summary>
        private Control ObjectsAndKeysPage() => Group(ObjectPage(), KeysPage());

        private Control KeysPage()
        {
            _keySearch.TextChanged += (s, e) => ShowRows();
            _attributes.SelectionChanged += (s, e) => Guard(ShowAttribute);
            var add = Button("+ New key…", AddKey);
            _approveAll = Button("Approve all", ApproveAll);
            var more = Button("More ▾", () => { });
            more.Click += (s, e) =>
            {
                var menu = new ContextMenu(
                    Item("Show a Rhino property as a key…", ShowProperty),
                    Item("Export the key list (CSV)…", () => Export(false)),
                    Item("Export values (CSV)…", () => Export(true)),
                    Item("Refresh", RefreshAttributes));
                menu.Show(more);
            };
            var save = new FlatBtn("Save changes", true);
            save.Click += (s, e) => Guard(SaveKey);
            _approve = Button("Approve", () => Change("approve", row => new { attr_id = Id(row) }));
            var settings = Button("Settings…", KeySettings);
            var merge = Button("Merge into…", Merge);
            var delete = Button("Delete…", () => Change("delete", row => new { attr_id = Id(row), keep_data = false }));
            _editKey = new StackLayout
            {
                Orientation = Orientation.Vertical, Spacing = 4, HorizontalContentAlignment = HorizontalAlignment.Stretch,
                Visible = false,
                Items =
                {
                    Skin.Header("Selected key"), _attributeInfo,
                    Skin.Field("Name", _newName), Skin.Field("Type", _types), Skin.Field("Sync", _keyDirection),
                    save, _approve, Skin.Side(settings, merge, delete),
                },
            };
            Needs(add, _approveAll, more, save, _approve, settings, merge, delete);
            return PageOf(
                Skin.Header("Keys of the whole link"), Skin.Note("Settings for every key: its type, layer and sync direction."), Skin.Side(add, _approveAll, more), _pending, _keySearch, _attributes,
                _editKey);
        }

        private static MenuItem Item(string text, Action action)
        {
            var item = new ButtonMenuItem { Text = text };
            item.Click += (s, e) => Guard(action);
            return item;
        }

        private void RefreshAttributes()
        {
            var reply = Bridge.Call("attributes");
            if (!reply.Ok) { Actions.Tell(reply.Error); return; }
            _rows = reply.Data.GetProperty("rows").EnumerateArray().Select(r => r.Clone()).ToList();
            var waiting = _rows.Count(r => Reply.TextOf(r, "status") == "pending");
            _pending.Text = waiting == 0 ? "" : $"{waiting} new key(s) wait for your approval (shown in yellow).";
            _pending.Visible = waiting > 0;
            ShowRows();
            var layers = Bridge.Call("layers");
            if (layers.Ok)
                _layerChoice.SetOptions(layers.Data.GetProperty("layers").EnumerateArray().Select(l => Reply.TextOf(l, "table")));
        }

        private void ShowRows()
        {
            var chosen = SelectedKey() is JsonElement row ? Id(row) : "";
            var needle = _keySearch.Text?.Trim() ?? "";
            _shownRows = _rows.Where(r => needle.Length == 0
                || Reply.TextOf(r, "label").IndexOf(needle, StringComparison.OrdinalIgnoreCase) >= 0
                || Reply.TextOf(r, "table").IndexOf(needle, StringComparison.OrdinalIgnoreCase) >= 0).ToList();
            _attributes.Highlighted = Indices(r => Reply.TextOf(r, "status") == "pending");
            _attributes.Muted = Indices(r => Reply.TextOf(r, "direction") == "ignore");
            _attributes.SetItems(_shownRows.Select(r =>
                $"{Reply.TextOf(r, "label")}\t{Reply.TextOf(r, "type")}\t{Reply.TextOf(r, "table")}\t{Reply.TextOf(r, "count")}"));
            var again = _shownRows.FindIndex(r => Id(r) == chosen);
            if (again >= 0) _attributes.SelectRow(again); else ShowAttribute();
        }

        private HashSet<int> Indices(Func<JsonElement, bool> wanted) =>
            new HashSet<int>(Enumerable.Range(0, _shownRows.Count).Where(i => wanted(_shownRows[i])));

        private JsonElement? SelectedKey()
        {
            var index = _attributes.SelectedIndex;
            return index >= 0 && index < _shownRows.Count ? _shownRows[index] : (JsonElement?)null;
        }

        private void ShowAttribute()
        {
            var found = SelectedKey();
            _editKey.Visible = found != null;
            if (!(found is JsonElement row)) return;
            var samples = Reply.TextOf(row, "samples");
            var invalid = Reply.TextOf(row, "invalid");
            _attributeInfo.Text = (samples.Length > 0 ? $"Examples: {samples}" : "No values yet.")
                + (invalid != "0" && invalid.Length > 0 ? $"\n{invalid} value(s) do not fit the type." : "");
            _newName.Text = Reply.TextOf(row, "label");
            _types.SetSilently(Math.Max(0, _types.Options.ToList().IndexOf(Reply.TextOf(row, "type"))));
            _keyDirection.SetSilently(Math.Max(0, Array.IndexOf(KeyDirections, Reply.TextOf(row, "direction"))));
            _approve.Visible = Reply.TextOf(row, "status") == "pending";
        }

        private static string Id(JsonElement row) => Reply.TextOf(row, "attr_id");

        /// <summary>One button for what differs from the stored key: name, type and direction.</summary>
        private void SaveKey()
        {
            if (!(SelectedKey() is JsonElement row)) return;
            var id = Id(row);
            var changes = new List<(string Action, object Args)>();
            if (_types.Selected.Length > 0 && _types.Selected != Reply.TextOf(row, "type"))
                changes.Add(("retype", new { attr_id = id, type = _types.Selected }));
            if (KeyDirections[_keyDirection.Index] != Reply.TextOf(row, "direction"))
                changes.Add(("direction", new { attr_id = id, direction = KeyDirections[_keyDirection.Index] }));
            var name = _newName.Text.Trim();
            if (name.Length > 0 && name != Reply.TextOf(row, "label"))
                changes.Add(("rename", new { attr_id = id, new_key = name }));
            if (changes.Count == 0) { Actions.Tell("Nothing was changed."); return; }
            foreach (var change in changes)
                if (!Apply(change.Action, change.Args)) break;
        }

        private void Change(string action, Func<JsonElement, object> arguments)
        {
            if (SelectedKey() is JsonElement row) Apply(action, arguments(row));
            else Actions.Tell("Click a key in the list first.");
        }

        private void KeySettings()
        {
            if (!(SelectedKey() is JsonElement row)) return;
            var alias = new TextBox { Text = Reply.TextOf(row, "alias") };
            var unit = new TextBox { Text = Reply.TextOf(row, "unit") };
            var fallback = new TextBox { Text = Reply.TextOf(row, "default") };
            var allowed = new TextBox { Text = Reply.TextOf(row, "allowed").Replace("\n", "; "), PlaceholderText = "a; b; c" };
            var required = new CheckBox
            {
                Text = "A value is required",
                Checked = Reply.TextOf(row, "required").Equals("true", StringComparison.OrdinalIgnoreCase),
            };
            if (!Ask($"Settings of '{Reply.TextOf(row, "label")}'", "Used by QGIS forms and checks.",
                    ("Alias in QGIS", alias), ("Unit", unit), ("Default", fallback), ("Permitted values", allowed),
                    ("", required))) return;
            Apply("settings", new
            {
                attr_id = Id(row), alias = alias.Text.Trim(), unit = unit.Text.Trim(), required = required.Checked == true,
                @default = fallback.Text,
                allowed = string.Join("\n", allowed.Text.Split(';').Select(v => v.Trim()).Where(v => v.Length > 0)),
            });
        }

        private void Merge()
        {
            if (!(SelectedKey() is JsonElement row)) return;
            var others = _rows.Where(r => Reply.TextOf(r, "table") == Reply.TextOf(row, "table") && Id(r) != Id(row)).ToList();
            if (others.Count == 0) { Actions.Tell("This layer has no other key to merge into."); return; }
            var into = new DropDown { DataStore = others.Select(r => Reply.TextOf(r, "label")).ToList(), SelectedIndex = 0 };
            var winner = new DropDown { DataStore = new[] { "Keep the other key's value", "Keep this key's value" }, SelectedIndex = 0 };
            if (!Ask($"Merge '{Reply.TextOf(row, "label")}'", "Both become one key on every object.",
                    ("Merge into", into), ("When both have a value", winner))) return;
            Apply("merge", new
            {
                attr_id = Id(row), into = Id(others[into.SelectedIndex]), winner = winner.SelectedIndex == 0 ? "target" : "source",
            });
        }

        private DropDown LayerDropDown()
        {
            if (_layerChoice.Options.Count == 0) RefreshAttributes();
            var drop = new DropDown { DataStore = _layerChoice.Options.ToList() };
            if (_layerChoice.Options.Count > 0) drop.SelectedIndex = 0;
            return drop;
        }

        private static DropDown DropDownOf(Pick source)
        {
            var drop = new DropDown { DataStore = source.Options.ToList() };
            if (source.Options.Count > 0) drop.SelectedIndex = 0;
            return drop;
        }

        private void AddKey()
        {
            var layer = LayerDropDown();
            var name = new TextBox();
            var type = DropDownOf(_types);
            if (!Ask("New key", "The key is added to one layer.", ("Layer", layer), ("Name", name), ("Type", type))) return;
            if (name.Text.Trim().Length == 0 || layer.SelectedIndex < 0 || type.SelectedIndex < 0) return;
            Apply("add", new
            {
                table = _layerChoice.Options[layer.SelectedIndex], key = name.Text.Trim(), type = _types.Options[type.SelectedIndex],
            });
        }

        private void ShowProperty()
        {
            var layer = LayerDropDown();
            var property = DropDownOf(_properties);
            if (!Ask("Rhino property as a key", "For example the area or the volume of each object.",
                    ("Layer", layer), ("Property", property))) return;
            if (layer.SelectedIndex < 0 || property.SelectedIndex < 0) return;
            Apply("add_property", new
            {
                table = _layerChoice.Options[layer.SelectedIndex], name = _properties.Options[property.SelectedIndex],
            });
        }

        private bool Apply(string action, object args)
        {
            var preview = Bridge.Call("attribute_preview", new { action, args });
            if (!preview.Ok) { Actions.Tell(preview.Error); return false; }
            if (preview.Flag("blocked")) { Actions.Tell(preview.Text("text")); return false; }
            if (!Actions.Ask(preview.Text("text") + "\n\nA backup is made first. Continue?",
                    preview.Flag("destructive"))) return false;
            var done = Actions.Run("attribute_apply", new { action, args });
            RefreshAttributes();
            return done;
        }

        private void ApproveAll()
        {
            if (!Actions.Ask("Approve every waiting key? New keys become text fields.")) return;
            Actions.Run("approve_all");
            RefreshAttributes();
        }

        private void Export(bool values)
        {
            var path = Actions.AskSavePath("Export CSV", values ? "values.csv" : "attributes.csv", ".csv", "CSV");
            if (path != null) Actions.Run("export", new { path, values });
        }

        /// <summary>A small form with OK and Cancel. True when the user pressed OK.</summary>
        private static bool Ask(string title, string note, params (string Label, Control Control)[] fields)
        {
            var dialog = new Dialog<bool> { Title = title, MinimumSize = new Size(360, 0), Padding = new Padding(12) };
            var layout = new DynamicLayout { Spacing = new Size(8, 8) };
            layout.AddRow(new Label { Text = note, Wrap = WrapMode.Word });
            foreach (var (label, control) in fields)
                layout.AddRow(new TableLayout
                {
                    Spacing = new Size(8, 0),
                    Rows = { new TableRow(new TableCell(new Label { Text = label, Width = 140, VerticalAlignment = VerticalAlignment.Center }),
                                          new TableCell(control, true)) },
                });
            var ok = new Button { Text = "OK" };
            var cancel = new Button { Text = "Cancel" };
            ok.Click += (s, e) => dialog.Close(true);
            cancel.Click += (s, e) => dialog.Close(false);
            dialog.DefaultButton = ok;
            dialog.AbortButton = cancel;
            layout.AddRow(new StackLayout { Orientation = Orientation.Horizontal, Spacing = 8, Items = { null, ok, cancel } });
            dialog.Content = layout;
            return dialog.ShowModal(Rhino.UI.RhinoEtoApp.MainWindow);
        }
    }
}
