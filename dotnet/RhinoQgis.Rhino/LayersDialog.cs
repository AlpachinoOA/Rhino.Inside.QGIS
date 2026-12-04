using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using Eto.Drawing;
using Eto.Forms;
using Rhino;
using RhinoQgis.Gis;

namespace RhinoQgis
{
    /// <summary>"Reproject layers": which layers, and which coordinate system (and zero point) their numbers are in now.
    /// They are moved into the document's coordinate system.</summary>
    internal sealed class LayersDialog : Dialog<bool>
    {
        private readonly List<(CheckBox box, int index)> _layers = new List<(CheckBox, int)>();
        private readonly CrsPicker _crs = new CrsPicker(false);
        private readonly TextBox _east = new TextBox { Text = "0" }, _north = new TextBox { Text = "0" }, _up = new TextBox { Text = "0" };
        private readonly Label _problem = new Label { TextColor = Colors.Firebrick, Wrap = WrapMode.Word };
        private readonly Button _ok = new Button { Text = "Reproject" };
        public List<int> Chosen => _layers.Where(l => l.box.Checked == true).Select(l => l.index).ToList();
        public Frame Result { get; private set; } = new Frame();

        public LayersDialog(RhinoDoc doc, ProjectCrs project)
        {
            Title = "Reproject layers into " + project.Crs; Padding = new Padding(14); Resizable = false; MinimumSize = new Size(540, 0);
            _crs.Text = project.Crs;
            var selected = new HashSet<int>(doc.Objects.GetSelectedObjects(false, false).Select(o => o.Attributes.LayerIndex));
            var list = new StackLayout { Spacing = 2 };
            foreach (var layer in doc.Layers.Where(l => !l.IsDeleted))
            {
                var count = doc.Objects.FindByLayer(layer)?.Length ?? 0;
                if (count == 0) continue;
                var box = new CheckBox { Text = $"{layer.FullPath}  ({count})", Checked = selected.Contains(layer.Index) };
                box.CheckedChanged += (s, e) => Check();
                _layers.Add((box, layer.Index));
                list.Items.Add(box);
            }
            _crs.TextChanged += (s, e) => Check();
            foreach (var box in new[] { _east, _north, _up }) box.TextChanged += (s, e) => Check();
            var cancel = new Button { Text = "Cancel" };
            cancel.Click += (s, e) => Close(false);
            _ok.Click += (s, e) => { if (Check()) Close(true); };
            DefaultButton = _ok; AbortButton = cancel;
            var layout = new DynamicLayout { Spacing = new Size(8, 8) };
            layout.AddRow(new Label { Text = "Layers to move (selected objects' layers are ticked)" });
            layout.AddRow(new Scrollable { Content = list, Size = new Size(500, 150), Border = BorderType.Line });
            layout.AddRow(new Label { Text = "Coordinate system these layers' numbers are in now", Wrap = WrapMode.Word });
            layout.AddRow(_crs);
            layout.AddRow(new Label { Text = "The point they are measured from, in that system (east, north, up); 0, 0, 0 for map coordinates" });
            layout.AddRow(new TableLayout(new TableRow(_east, _north, _up)) { Spacing = new Size(6, 0) });
            layout.AddRow(_problem);
            layout.AddRow(new TableLayout(new TableRow(new TableCell(null, true), cancel, _ok)) { Spacing = new Size(8, 0) });
            Content = layout;
            Check();
        }

        private static double Num(TextBox b) => double.TryParse((b.Text ?? "").Trim(), NumberStyles.Float, CultureInfo.InvariantCulture, out var v) ? v : double.NaN;

        private bool Check()
        {
            _problem.Text = "";
            var o = new[] { Num(_east), Num(_north), Num(_up) };
            if (Chosen.Count == 0) { _problem.Text = "Tick at least one layer."; _ok.Enabled = false; return false; }
            if (_crs.Text.Trim().Length == 0 || o.Any(double.IsNaN)) { _problem.Text = "Give the coordinate system and numbers for the origin."; _ok.Enabled = false; return false; }
            try { using var crs = Crs.Parse(_crs.Text.Trim()); if (crs.IsGeographic) { _problem.Text = "A projected coordinate system is needed."; _ok.Enabled = false; return false; } }
            catch (GisException error) { _problem.Text = error.Message; _ok.Enabled = false; return false; }
            Result = new Frame { Crs = _crs.Text.Trim(), Origin = o };
            _ok.Enabled = true;
            return true;
        }
    }
}
