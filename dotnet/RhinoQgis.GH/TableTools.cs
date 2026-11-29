using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Text.Json;
using Eto.Drawing;
using Eto.Forms;
using RhinoQgis;

namespace RhinoQgis.GH
{
    // What the Live Table window does beyond editing single cells: sorting, statistics,
    // setting many cells, new columns, the field calculator, and selection in QGIS.
    internal sealed partial class TableWindow
    {
        private int _sortColumn = -1;
        private bool _sortDescending;

        private Control Toolbar()
        {
            Button Make(string text, string tip, Action work)
            {
                var button = new Button { Text = text, ToolTip = tip };
                button.Click += (s, e) => work();
                return button;
            }

            return new StackLayout
            {
                Orientation = Orientation.Horizontal, Spacing = 4,
                Items =
                {
                    Make("ƒ Field calculator…", "Fill a column from a QGIS expression", Calculator),
                    Make("Set value…", "One value for all selected rows", SetOnSelected),
                    Make("New column…", "Add a key to the layer", NewColumn),
                    Make("Select in QGIS", "Select these rows on the map", () => SelectInQgis(false)),
                    Make("Zoom", "Select these rows and zoom to them", () => SelectInQgis(true)),
                    Make("Copy", "Copy the selected rows (or all) for a spreadsheet", Copy),
                },
            };
        }

        private List<Row> SelectedRows() => _grid.SelectedItems.OfType<Row>().ToList();

        private List<Row> ShownRows() => (_grid.DataStore?.OfType<Row>() ?? Enumerable.Empty<Row>()).ToList();

        // -- sorting and statistics ----------------------------------------------------
        private void SortBy(int gridColumn)
        {
            var column = gridColumn - 1;
            if (column < 0 || column >= _keys.Count) return;
            _sortDescending = _sortColumn == column && !_sortDescending;
            _sortColumn = column;
            Fill();
            _status.Text = Statistics(column);
        }

        private static bool IsNumber(string text, out double value) =>
            double.TryParse(text, NumberStyles.Float, CultureInfo.InvariantCulture, out value);

        private IEnumerable<Row> Sorted(IEnumerable<Row> rows)
        {
            if (_sortColumn < 0 || _sortColumn >= _keys.Count) return rows;
            var column = _sortColumn;
            // numbers by size, then texts; empty cells last
            var ordered = rows.OrderBy(r => r.Cells[column].Length == 0 ? 2 : IsNumber(r.Cells[column], out _) ? 0 : 1)
                .ThenBy(r => IsNumber(r.Cells[column], out var n) ? n : 0)
                .ThenBy(r => r.Cells[column], StringComparer.CurrentCultureIgnoreCase);
            return _sortDescending ? ordered.Reverse() : ordered;
        }

        private string Statistics(int column)
        {
            var rows = ShownRows();
            var filled = rows.Select(r => r.Cells[column]).Where(v => v.Length > 0).ToList();
            var text = $"{_keys[column]}: {filled.Count:N0} of {rows.Count:N0} filled, {filled.Distinct().Count():N0} different";
            var numbers = filled.Select(v => IsNumber(v, out var n) ? n : double.NaN).ToList();
            if (numbers.Count > 0 && numbers.All(n => !double.IsNaN(n)))
                text += $"   ·   min {numbers.Min():G6}   max {numbers.Max():G6}   mean {numbers.Average():G6}   sum {numbers.Sum():G8}";
            return text;
        }

        // -- many cells at once ---------------------------------------------------------
        /// <summary>Writes one value per row into a key, as one undo step in QGIS.</summary>
        private bool WriteColumn(IReadOnlyList<string> ids, string key, IReadOnlyList<string> values)
        {
            var problem = _owner.WriteCells(_layer, ids, key, values);
            if (problem.Length > 0)
            {
                _status.Text = "Not written: " + problem;
                return false;
            }
            _status.Text = $"Wrote {ids.Count:N0} value(s) to '{key}' in QGIS.";
            Application.Instance.AsyncInvoke(_owner.SolveAgain);
            return true;
        }

        private static bool Confirmed(Dialog<bool> dialog, DynamicLayout layout, params Button[] extra)
        {
            var ok = new Button { Text = "OK" };
            var cancel = new Button { Text = "Cancel" };
            ok.Click += (s, e) => dialog.Close(true);
            cancel.Click += (s, e) => dialog.Close(false);
            var buttons = new StackLayout { Orientation = Orientation.Horizontal, Spacing = 6 };
            foreach (var button in extra) buttons.Items.Add(button);
            buttons.Items.Add(new StackLayoutItem(null, true));
            buttons.Items.Add(ok);
            buttons.Items.Add(cancel);
            layout.AddRow(buttons);
            dialog.Content = layout;
            dialog.AbortButton = cancel;
            return dialog.ShowModal(Rhino.UI.RhinoEtoApp.MainWindow);
        }

        private static (Dialog<bool>, DynamicLayout) NewDialog(string title, int width = 420)
        {
            var dialog = new Dialog<bool> { Title = title, MinimumSize = new Size(width, 0), Padding = new Padding(12), Resizable = true };
            return (dialog, new DynamicLayout { Spacing = new Size(8, 8) });
        }

        private void SetOnSelected()
        {
            var rows = SelectedRows();
            if (rows.Count == 0 || _keys.Count == 0) { _status.Text = "Select one or more rows first."; return; }
            var (dialog, layout) = NewDialog($"Set a value on {rows.Count} row(s)");
            var column = new DropDown { DataStore = _keys.ToList(), SelectedIndex = Math.Max(0, _sortColumn) };
            var value = new TextBox { PlaceholderText = "empty removes the value" };
            layout.AddRow(new Label { Text = "Column" });
            layout.AddRow(column);
            layout.AddRow(new Label { Text = "Value" });
            layout.AddRow(value);
            if (!Confirmed(dialog, layout) || column.SelectedIndex < 0) return;
            WriteColumn(rows.Select(r => r.Id).ToList(), _keys[column.SelectedIndex], rows.Select(_ => value.Text ?? "").ToList());
        }

        private static readonly string[] Types = { "text", "integer", "real", "boolean", "date" };

        private bool DefineKey(string key, string type)
        {
            var reply = Bridge.Call("gh", new { call = "define_attribute", args = new { table = _layer, key, type, apply = true } });
            if (!reply.Ok) { _status.Text = reply.Error; return false; }
            var problems = reply.Data.GetProperty("result").GetProperty("problems").EnumerateArray()
                .Select(p => p.GetString()).ToList();
            if (problems.Count > 0) { _status.Text = string.Join(" ", problems); return false; }
            return true;
        }

        private void NewColumn()
        {
            if (_layer.Length == 0) return;
            var (dialog, layout) = NewDialog("New column");
            var name = new TextBox { PlaceholderText = "key name" };
            var type = new DropDown { DataStore = Types, SelectedIndex = 0 };
            layout.AddRow(new Label { Text = "Name" });
            layout.AddRow(name);
            layout.AddRow(new Label { Text = "Type" });
            layout.AddRow(type);
            if (!Confirmed(dialog, layout) || name.Text.Trim().Length == 0) return;
            if (!DefineKey(name.Text.Trim(), Types[type.SelectedIndex])) return;
            _status.Text = $"Column '{name.Text.Trim()}' added. Unsaved QGIS edits may need saving first.";
            Application.Instance.AsyncInvoke(_owner.SolveAgain);
        }

        // -- field calculator ------------------------------------------------------------
        private void Calculator()
        {
            if (_layer.Length == 0 || _ids.Count == 0) { _status.Text = "There are no rows to calculate."; return; }
            var (dialog, layout) = NewDialog("Field calculator", 520);
            const string fresh = "(new column…)";
            // values Rhino computes cannot be written
            var writable = _keys.Where(k => !k.StartsWith("@property:", StringComparison.Ordinal)).ToList();
            var target = new DropDown { DataStore = writable.Concat(new[] { fresh }).ToList() };
            target.SelectedIndex = Math.Max(0, _sortColumn >= 0 && _sortColumn < _keys.Count ? writable.IndexOf(_keys[_sortColumn]) : 0);
            var name = new TextBox { PlaceholderText = "name of the new column", Enabled = false };
            var type = new DropDown { DataStore = Types, SelectedIndex = 0, Enabled = false };
            target.SelectedIndexChanged += (s, e) => name.Enabled = type.Enabled = target.SelectedIndex == writable.Count;
            name.Enabled = type.Enabled = target.SelectedIndex == writable.Count;
            var expression = new TextArea { Height = 80, Font = Fonts.Monospace(10), Wrap = true };
            var fields = new DropDown { DataStore = _keys.ToList() };
            fields.SelectedIndexChanged += (s, e) =>
            {
                if (fields.SelectedIndex < 0) return;
                var text = expression.Text ?? "";
                var at = Math.Max(0, Math.Min(text.Length, expression.CaretIndex));
                var piece = $"\"{_keys[fields.SelectedIndex]}\"";
                if (at > 0 && !char.IsWhiteSpace(text[at - 1]) && text[at - 1] != '(') piece = " " + piece;
                expression.Text = text.Insert(at, piece);
                expression.CaretIndex = at + piece.Length;
                fields.SelectedIndex = -1;  // the same field can be inserted again
                expression.Focus();
            };
            var chosen = SelectedRows();
            var onlySelected = new CheckBox { Text = $"Only the {chosen.Count} selected row(s)", Enabled = chosen.Count > 0, Checked = chosen.Count > 1 };
            var preview = new Label { Wrap = WrapMode.Word };
            List<Row> Scope() => onlySelected.Checked == true && chosen.Count > 0 ? chosen : _rows;
            var test = new Button { Text = "Preview" };
            test.Click += (s, e) =>
            {
                var sample = Scope().Take(5).ToList();
                var (values, problem) = Evaluate(sample.Select(r => r.Id).ToList(), expression.Text);
                preview.Text = problem.Length > 0 ? problem : "First results:  " + string.Join("   |   ", values.Select(v => v.Length > 0 ? v : "(empty)"));
            };

            layout.AddRow(new Label { Text = "Put the result in" });
            layout.AddRow(target);
            layout.AddRow(name);
            layout.AddRow(type);
            layout.AddRow(new Label
            {
                Text = "QGIS expression. Examples:  \"floors\" * 3.2    upper(\"name\")    round($area, 1)    row_number",
                Wrap = WrapMode.Word,
            });
            layout.AddRow(new TableLayout { Rows = { new TableRow(new TableCell(new Label { Text = "Insert a field " }), new TableCell(fields, true)) } });
            layout.AddRow(expression);
            layout.AddRow(onlySelected);
            layout.AddRow(preview);
            if (!Confirmed(dialog, layout, test)) return;

            var rows = Scope().ToList();
            var (results, error) = Evaluate(rows.Select(r => r.Id).ToList(), expression.Text);
            if (error.Length > 0) { _status.Text = error; return; }
            string key;
            if (target.SelectedIndex == writable.Count)
            {
                key = name.Text.Trim();
                if (key.Length == 0) { _status.Text = "Give the new column a name."; return; }
                if (!DefineKey(key, Types[type.SelectedIndex])) return;
            }
            else key = writable[target.SelectedIndex];
            WriteColumn(rows.Select(r => r.Id).ToList(), key, results);
        }

        private (List<string> Values, string Problem) Evaluate(List<string> ids, string expression)
        {
            if (string.IsNullOrWhiteSpace(expression)) return (new List<string>(), "Type an expression.");
            var reply = Bridge.Call("gh", new { call = "calculate", args = new { table = _layer, uuids = ids, expression } });
            if (!reply.Ok) return (new List<string>(), reply.Error);
            return (reply.Data.GetProperty("result").GetProperty("values").EnumerateArray()
                .Select(v => v.ValueKind == JsonValueKind.Null ? "" : v.ToString()).ToList(), "");
        }

        // -- selection and clipboard -----------------------------------------------------
        private void SelectInQgis(bool zoom)
        {
            var rows = SelectedRows();
            if (rows.Count == 0) { _status.Text = "Select one or more rows first."; return; }
            var reply = Bridge.Call("gh", new { call = "select", args = new { uuids = rows.Select(r => r.Id).ToList(), zoom } });
            _status.Text = reply.Ok ? $"{rows.Count} feature(s) selected in QGIS." : reply.Error;
        }

        private void Copy()
        {
            var rows = SelectedRows();
            if (rows.Count == 0) rows = ShownRows();
            var lines = new[] { string.Join("\t", _keys) }.Concat(rows.Select(r =>
                string.Join("\t", r.Cells.Select(v => v.Replace('\t', ' ').Replace('\n', ' ')))));
            Clipboard.Instance.Text = string.Join("\r\n", lines);
            _status.Text = $"{rows.Count:N0} row(s) copied.";
        }
    }
}
