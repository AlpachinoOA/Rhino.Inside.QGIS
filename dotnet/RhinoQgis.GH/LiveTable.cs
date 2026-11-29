using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json;
using Eto.Forms;
using Grasshopper.GUI;
using Grasshopper.GUI.Canvas;
using Grasshopper.Kernel;
using Grasshopper.Kernel.Attributes;
using RhinoQgis;

namespace RhinoQgis.GH
{
    /// <summary>The Attribute Table with a window: double-click the component and edit cells.
    /// Edits go to the QGIS edit buffer, from where the live link carries them to Rhino.</summary>
    public class LiveTable : AttributeTable
    {
        private TableWindow? _window;

        public LiveTable() : base("Live Table", "Live Table",
            "A linked layer as an attribute table: double-click the component. Edit cells, sort (click a header), "
            + "use the field calculator, set many rows at once, add columns and select on the map. What you type goes to QGIS "
            + "(and to Rhino while the link is live), and changes made there appear here. "
            + "The outputs are those of Attribute Table.", "Attributes") { }

        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b20");

        public override void CreateAttributes() => m_attributes = new OpensTable(this);

        protected override void SolveInstance(IGH_DataAccess data)
        {
            base.SolveInstance(data);
            Message = Message + "  ·  double-click";
            _window?.Show(LayerName, Ids, Keys, Columns);
        }

        /// <summary>Writes one cell. Returns a problem, or an empty string.</summary>
        internal string WriteCell(string layer, string id, string key, string value)
        {
            var reply = Bridge.Call("gh", new
            {
                call = "table_write",
                args = new
                {
                    table = layer, uuids = new[] { id }, keys = new[] { key }, columns = new[] { new[] { value } },
                    apply = true, component = InstanceGuid.ToString(), auto = false,
                },
            });
            if (!reply.Ok) return reply.Error;
            var result = reply.Data.GetProperty("result");
            return result.TryGetProperty("problems", out var problems)
                ? string.Join(" ", problems.EnumerateArray().Select(p => p.GetString()))
                : "";
        }

        /// <summary>Writes one key of many features in one step. Returns a problem or "".</summary>
        internal string WriteCells(string layer, IReadOnlyList<string> ids, string key, IReadOnlyList<string> values)
        {
            var reply = Bridge.Call("gh", new
            {
                call = "table_write",
                args = new
                {
                    table = layer, uuids = ids, keys = new[] { key }, columns = new[] { values },
                    apply = true, component = InstanceGuid.ToString(), auto = false,
                },
            });
            if (!reply.Ok) return reply.Error;
            var result = reply.Data.GetProperty("result");
            return result.TryGetProperty("problems", out var problems)
                ? string.Join(" ", problems.EnumerateArray().Select(p => p.GetString()))
                : "";
        }

        internal void SolveAgain() => ExpireSolution(true);

        public void OpenEditor()
        {
            if (_window == null)
            {
                _window = new TableWindow(this);
                _window.Closed += (s, e) => _window = null;
                _window.Owner = Rhino.UI.RhinoEtoApp.MainWindow;
                _window.Show();
            }
            _window.BringToFront();
            _window.Show(LayerName, Ids, Keys, Columns);
        }

        protected override void AppendAdditionalComponentMenuItems(System.Windows.Forms.ToolStripDropDown menu)
        {
            Menu_AppendItem(menu, "Open the table…", (s, e) => OpenEditor());
            base.AppendAdditionalComponentMenuItems(menu);
        }

        public override void RemovedFromDocument(GH_Document document)
        {
            _window?.Close();
            base.RemovedFromDocument(document);
        }

        private sealed class OpensTable : GH_ComponentAttributes
        {
            public OpensTable(LiveTable owner) : base(owner) { }

            public override GH_ObjectResponse RespondToMouseDoubleClick(GH_Canvas sender, GH_CanvasMouseEvent e)
            {
                if (!Bounds.Contains(e.CanvasLocation)) return base.RespondToMouseDoubleClick(sender, e);
                ((LiveTable)Owner).OpenEditor();
                return GH_ObjectResponse.Handled;
            }
        }
    }

    /// <summary>The editing window of one Live Table.</summary>
    internal sealed partial class TableWindow : Form
    {
        private readonly LiveTable _owner;
        private readonly GridView _grid = new GridView { AllowMultipleSelection = true, GridLines = GridLines.Both };
        private readonly TextBox _search = new TextBox { PlaceholderText = "Show rows containing…" };
        private readonly Label _status = new Label { Wrap = WrapMode.Word };
        private readonly UITimer _watch = new UITimer { Interval = 1.0 };

        private string _layer = "";
        private List<string> _ids = new List<string>();
        private List<string> _keys = new List<string>();
        private List<Row> _rows = new List<Row>();
        private bool _editing;
        private int _revision = -1;

        /// <summary>One grid row: the feature and the texts shown for it.</summary>
        private sealed class Row
        {
            public string Id = "";
            public string[] Cells = Array.Empty<string>();
            public string[] Stored = Array.Empty<string>();
        }

        public TableWindow(LiveTable owner)
        {
            _owner = owner;
            Title = "QGIS live table";
            ClientSize = new Eto.Drawing.Size(820, 480);
            Content = new TableLayout
            {
                Padding = new Eto.Drawing.Padding(8),
                Spacing = new Eto.Drawing.Size(6, 6),
                Rows = { Toolbar(), _search, new TableRow(_grid) { ScaleHeight = true }, _status },
            };
            _grid.ColumnHeaderClick += (s, e) => SortBy(_grid.Columns.IndexOf(e.Column));
            _search.TextChanged += (s, e) => Fill();
            _grid.CellEditing += (s, e) => _editing = true;
            _grid.CellEdited += (s, e) =>
            {
                _editing = false;
                if (e.Item is Row row) Save(row, e.Column);
            };
            _watch.Elapsed += (s, e) => CheckForChange();
            _watch.Start();
            Closed += (s, e) => _watch.Stop();
        }

        public void Show(string layer, IReadOnlyList<string> ids, IReadOnlyList<string> keys,
            IReadOnlyList<string[]> columns)
        {
            if (_editing) return;  // never replace the table under the cursor
            var rebuild = !keys.SequenceEqual(_keys) || _grid.Columns.Count == 0;
            _layer = layer;
            _keys = keys.ToList();
            _ids = ids.ToList();
            _rows = _ids.Select((id, r) =>
            {
                var cells = columns.Select(c => c[r]).ToArray();
                return new Row { Id = id, Cells = cells, Stored = (string[])cells.Clone() };
            }).ToList();
            if (rebuild) BuildColumns();
            Title = $"QGIS live table — {layer} ({_ids.Count:N0} features)";
            Fill();
        }

        private void BuildColumns()
        {
            _grid.Columns.Clear();
            _grid.Columns.Add(new GridColumn
            {
                HeaderText = "Feature", Width = 90, Editable = false,
                DataCell = new TextBoxCell { Binding = Binding.Delegate<Row, string>(r => r.Id.Substring(0, Math.Min(8, r.Id.Length))) },
            });
            for (var c = 0; c < _keys.Count; c++)
            {
                var column = c;
                _grid.Columns.Add(new GridColumn
                {
                    HeaderText = _keys[c], Width = 130, Editable = true,
                    DataCell = new TextBoxCell
                    {
                        Binding = Binding.Delegate<Row, string>(r => r.Cells[column], (r, v) => r.Cells[column] = v ?? ""),
                    },
                });
            }
        }

        private void Fill()
        {
            var needle = _search.Text?.Trim() ?? "";
            var shown = needle.Length == 0
                ? _rows
                : _rows.Where(r => r.Cells.Any(v => v.IndexOf(needle, StringComparison.OrdinalIgnoreCase) >= 0)).ToList();
            _grid.DataStore = Sorted(shown).Cast<object>().ToList();
            if (string.IsNullOrEmpty(_status.Text))
                _status.Text = "Double-click a cell to edit it. An empty cell removes the value. "
                               + "Edits are not saved in QGIS until you commit them there.";
        }

        private void Save(Row row, int gridColumn)
        {
            var column = gridColumn - 1;  // the first grid column is the feature
            if (column < 0 || column >= _keys.Count || row.Cells[column] == row.Stored[column]) return;
            var problem = _owner.WriteCell(_layer, row.Id, _keys[column], row.Cells[column]);
            if (problem.Length > 0)
            {
                row.Cells[column] = row.Stored[column];
                _status.Text = "Not written: " + problem;
                Fill();
                return;
            }
            row.Stored[column] = row.Cells[column];
            _status.Text = $"Written to QGIS: {_keys[column]} = {row.Cells[column]}";
            // solve after the grid has finished with this edit
            Application.Instance.AsyncInvoke(_owner.SolveAgain);
        }

        private void CheckForChange()
        {
            if (_editing || _layer.Length == 0) return;
            var reply = Bridge.Call("gh", new { call = "revision", args = new { table = _layer } });
            if (!reply.Ok) return;
            var now = reply.Data.GetProperty("result").GetProperty("revision").GetInt32();
            if (now == _revision) return;
            var first = _revision < 0;
            _revision = now;
            if (!first) _owner.SolveAgain();
        }
    }
}
