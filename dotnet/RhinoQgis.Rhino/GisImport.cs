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
    public static partial class GisRhino
    {
        /// <summary>A file that has been read but not yet placed.</summary>
        public sealed class Prepared
        {
            public string Path = "";
            public List<Table> Tables = new List<Table>();
            public string FileCrs = "";
            public double[] Bounds = new double[4];   // min x, min y, max x, max y, in the file's own system
            public int Features;
            public readonly List<string> Notes = new List<string>();
        }

        /// <summary>Where a file would land with the given settings: nothing is changed to find out.</summary>
        public sealed class Plan
        {
            public string FileCrs = "", ModelCrs = "", Unit = "", Warning = "", Problem = "";
            public double[] Origin = new double[3];
            public double[] Centre = new double[2];   // the data's centre, in Rhino units from Rhino's 0,0
            public double[] Size = new double[2];     // the data's width and depth, in Rhino units
            public bool Converts;
        }

        public static Prepared Prepare(string path)
        {
            var tables = Exchange.Read(path);
            if (tables.Count == 0 || tables.All(t => t.Features.Count == 0)) throw new GisException("The file holds no shapes.");
            var prepared = new Prepared { Path = path, Tables = tables, FileCrs = tables[0].Crs };
            double x0 = double.MaxValue, y0 = double.MaxValue, x1 = double.MinValue, y1 = double.MinValue;
            foreach (var table in tables)
            {
                prepared.Notes.AddRange(table.Notes);
                foreach (var feature in table.Features)
                {
                    if (feature.Shape == null) continue;
                    prepared.Features++;
                    foreach (var part in feature.Shape.Parts)
                        foreach (var ring in part)
                            for (var i = 0; i < ring.Length; i += 3) { x0 = Math.Min(x0, ring[i]); x1 = Math.Max(x1, ring[i]); y0 = Math.Min(y0, ring[i + 1]); y1 = Math.Max(y1, ring[i + 1]); }
                }
            }
            prepared.Bounds = new[] { x0, y0, x1, y1 };
            return prepared;
        }

        public static Plan MakePlan(RhinoDoc doc, Prepared prepared, ImportOptions options)
        {
            var plan = new Plan { Unit = doc.ModelUnitSystem.ToString() };
            try
            {
                var fileText = options.FileCrs.Length > 0 ? options.FileCrs : prepared.FileCrs;
                if (fileText.Length == 0) { plan.Problem = "The file does not say which coordinate system it uses. Give it, for example EPSG:32635."; return plan; }
                plan.FileCrs = fileText;
                using var from = Crs.Parse(fileText);
                // the four corners and the middle, moved the way the data will be
                var b = prepared.Bounds;
                var sample = new Table { Kind = Kind.Line, HasZ = false };
                var shape = new Shape(Kind.Line);
                shape.Parts.Add(new List<double[]> { new[] { b[0], b[1], 0, b[2], b[1], 0, b[2], b[3], 0, b[0], b[3], 0, (b[0] + b[2]) / 2, (b[1] + b[3]) / 2, 0 } });
                sample.Features.Add(new Feature { Shape = shape });
                var modelText = options.ModelCrs.Length > 0 ? options.ModelCrs : from.IsGeographic ? UtmFor(new[] { sample }) : fileText;
                using var model = Crs.Parse(modelText);
                if (model.IsGeographic) { plan.Problem = "Rhino needs a projected coordinate system, with lengths. Choose one such as EPSG:32635."; return plan; }
                plan.ModelCrs = modelText;
                if (!from.SameAs(model)) { Crs.Convert(new[] { sample }, from, model); plan.Converts = true; }
                var ring = shape.Parts[0][0];
                var scale = model.MetresPerUnit / MetresPerRhinoUnit(doc);
                var placement = Placement.Around(new[] { sample }, scale);
                if (options.Origin != null) { placement.East = options.Origin[0]; placement.North = options.Origin[1]; placement.Up = options.Origin.Length > 2 ? options.Origin[2] : 0; }
                plan.Origin = new[] { placement.East, placement.North, placement.Up };
                double minx = Math.Min(Math.Min(ring[0], ring[3]), Math.Min(ring[6], ring[9])), maxx = Math.Max(Math.Max(ring[0], ring[3]), Math.Max(ring[6], ring[9]));
                double miny = Math.Min(Math.Min(ring[1], ring[4]), Math.Min(ring[7], ring[10])), maxy = Math.Max(Math.Max(ring[1], ring[4]), Math.Max(ring[7], ring[10]));
                plan.Centre = new[] { (ring[12] - placement.East) * scale, (ring[13] - placement.North) * scale };
                plan.Size = new[] { (maxx - minx) * scale, (maxy - miny) * scale };
                var farMetres = Math.Max(Math.Abs(plan.Centre[0]), Math.Abs(plan.Centre[1])) * MetresPerRhinoUnit(doc);
                if (farMetres > 20000) plan.Warning = "The data lies more than 20 km from Rhino's 0,0. Rhino models badly that far out: set the origin near the data.";
                else if (Math.Max(plan.Size[0], plan.Size[1]) * MetresPerRhinoUnit(doc) > 200000) plan.Warning = "The data spans more than 200 km: check that the coordinate system of the file is right.";
            }
            catch (GisException error) { plan.Problem = error.Message; }
            return plan;
        }

        private static int Clear(RhinoDoc doc, int layerIndex)
        {
            var found = doc.Objects.FindByLayer(doc.Layers[layerIndex]);
            if (found == null || found.Length == 0) return 0;
            doc.Objects.Delete(found.Select(o => o.Id), true);
            return found.Length;
        }

        /// <summary>The import for File > Import and the panel: a window asks which coordinate systems and where; it is skipped
        /// when RQ_NO_DIALOGS is set (tests, batch work). A separate method, so that the map-file library loads only when used.</summary>
        [System.Runtime.CompilerServices.MethodImpl(System.Runtime.CompilerServices.MethodImplOptions.NoInlining)]
        public static string TryImportAsk(RhinoDoc doc, string path, bool ask, out bool ok)
        {
            try
            {
                var prepared = Prepare(path);
                var options = Remembered(doc);
                options.MakeActive = !GisProject.Get(doc).IsSet;
                if (ask && Environment.GetEnvironmentVariable("RQ_NO_DIALOGS") != "1")
                {
                    var dialog = new GisImportDialog(doc, prepared);
                    if (!dialog.ShowModal(Rhino.UI.RhinoEtoApp.MainWindow)) { ok = true; return "Import cancelled."; }
                    options = dialog.Options;
                }
                var report = Run(doc, prepared, options);
                ok = true;
                return $"Imported {report.Objects} object(s). Rhino's 0,0,0 is at {string.Join(", ", report.Origin.Select(v => v.ToString("0.###", CultureInfo.InvariantCulture)))} in {report.ModelCrs}."
                    + (report.Notes.Count > 0 ? Environment.NewLine + string.Join(Environment.NewLine, report.Notes.Distinct()) : "");
            }
            catch (Exception error) when (error is GisException || error is System.IO.IOException || error is FormatException || error is UnauthorizedAccessException)
            {
                ok = false;
                return "Could not import " + System.IO.Path.GetFileName(path) + ": " + error.Message;
            }
        }

        private static ImportOptions Remembered(RhinoDoc doc)
        {
            var options = new ImportOptions { ModelCrs = doc.Strings.GetValue(ModelCrsKey) ?? "" };
            if (options.ModelCrs.Length > 0) options.Origin = ParseOrigin(doc.Strings.GetValue(OriginKey));
            return options;
        }

        internal static ImportOptions RememberedOptions(RhinoDoc doc) => Remembered(doc);
    }

    /// <summary>"Import a map file": the file's coordinate system, the one Rhino's numbers use and where Rhino's 0,0,0 lies,
    /// with a live check of where the data will land.</summary>
    internal sealed class GisImportDialog : Dialog<bool>
    {
        private readonly RhinoDoc _doc;
        private readonly GisRhino.Prepared _prepared;
        private readonly CrsPicker _fileCrs = new CrsPicker(true), _modelCrs = new CrsPicker(false, "Empty: the same as the file. Or type a number or words, for example 32635");
        private readonly TextBox _east = new TextBox(), _north = new TextBox(), _up = new TextBox();
        private readonly CheckBox _replace = new CheckBox { Text = "Replace what an earlier import put on the same layers" };
        private readonly ProjectCrs _project;   // the document's own system: when set, it is not asked again here
        private readonly Label _summary = new Label { Wrap = WrapMode.Word }, _warning = new Label { TextColor = Colors.Firebrick, Wrap = WrapMode.Word };
        private readonly Button _ok = new Button { Text = "Import" };
        private bool _setting;
        public GisRhino.ImportOptions Options { get; private set; } = new GisRhino.ImportOptions();

        public GisImportDialog(RhinoDoc doc, GisRhino.Prepared prepared)
        {
            _doc = doc; _prepared = prepared; _project = GisProject.Get(doc);
            Title = "Import " + System.IO.Path.GetFileName(prepared.Path);
            Padding = new Padding(14);
            Resizable = false;
            MinimumSize = new Size(560, 0);
            var remembered = GisRhino.RememberedOptions(doc);
            _fileCrs.Text = prepared.FileCrs;
            _modelCrs.Text = remembered.ModelCrs;
            if (remembered.Origin != null) { _east.Text = Fmt(remembered.Origin[0]); _north.Text = Fmt(remembered.Origin[1]); _up.Text = Fmt(remembered.Origin.Length > 2 ? remembered.Origin[2] : 0); }
            // never on by itself: it deletes objects. The label says how many are there now.
            var there = prepared.Tables.Sum(t => { var i = doc.Layers.FindByFullPath("GIS::" + t.Name, -1); return i < 0 ? 0 : doc.Objects.FindByLayer(doc.Layers[i])?.Length ?? 0; });
            _replace.Text = there > 0 ? $"Replace the {there:N0} object(s) now on these layers (to redo a placement)" : _replace.Text;
            _replace.Enabled = there > 0;
            _replace.Checked = false;
            _fileCrs.TextChanged += (s, e) => Refresh();
            _modelCrs.TextChanged += (s, e) => Refresh();
            foreach (var box in new[] { _east, _north, _up }) box.TextChanged += (s, e) => Refresh();
            var centre = new Button { Text = "Centre on the data" };
            centre.Click += (s, e) => { _setting = true; _east.Text = ""; _north.Text = ""; _up.Text = ""; _setting = false; Refresh(true); };
            var cancel = new Button { Text = "Cancel" };
            cancel.Click += (s, e) => Close(false);
            _ok.Click += (s, e) => { if (Refresh()) Close(true); };
            DefaultButton = _ok; AbortButton = cancel;
            var layers = string.Join(", ", prepared.Tables.Select(t => t.Name));
            var layout = new DynamicLayout { Spacing = new Size(8, 8) };
            layout.AddRow(new Label { Text = $"{prepared.Features:N0} shape(s) on {prepared.Tables.Count} layer(s): {layers}", Wrap = WrapMode.Word });
            layout.AddRow(new Label { Text = "Coordinate system of the file" });
            layout.AddRow(_fileCrs);
            if (_project.IsSet)
            {   // set once for the document (RQProjectCrs or the panel's Map tab): shown here, not asked again
                layout.AddRow(new Label { Text = $"Rhino's document uses {_project.Crs}; its 0,0,0 is at {_project.Origin[0]:0.###}, {_project.Origin[1]:0.###}, {_project.Origin[2]:0.###}. The data is converted to it. (Change it with RQProjectCrs.)", Wrap = WrapMode.Word, TextColor = Colors.Gray });
            }
            else
            {
                layout.AddRow(new Label { Text = "This document has no coordinate system yet. Choose the one Rhino's numbers will use; it becomes the document's, and Rhino's Earth Anchor Point is set to match." , Wrap = WrapMode.Word });
                layout.AddRow(_modelCrs);
                layout.AddRow(new Label { Text = "Where Rhino's 0,0,0 lies in that system (east, north, up)" });
                layout.AddRow(new TableLayout(new TableRow(_east, _north, _up, centre)) { Spacing = new Size(6, 0) });
            }
            layout.AddRow(_replace);
            layout.AddRow(_summary);
            layout.AddRow(_warning);
            layout.AddRow(new TableLayout(new TableRow(new TableCell(null, true), cancel, _ok)) { Spacing = new Size(8, 0) });
            Content = layout;
            Refresh(true);
        }

        private static string Fmt(double v) => v.ToString("R", CultureInfo.InvariantCulture);

        private static double? Number(string text) => double.TryParse((text ?? "").Trim(), NumberStyles.Float, CultureInfo.InvariantCulture, out var v) ? v : (double?)null;

        /// <summary>Reads the boxes, shows where the data would land; true when the settings can be imported.</summary>
        private bool Refresh(bool fill = false)
        {
            if (_setting) return false;
            var options = new GisRhino.ImportOptions { FileCrs = _fileCrs.Text.Trim(), ModelCrs = _project.IsSet ? _project.Crs : _modelCrs.Text.Trim(), Replace = _replace.Checked == true, MakeActive = !_project.IsSet };
            var e = _project.IsSet ? _project.Origin[0] : Number(_east.Text); var n = _project.IsSet ? _project.Origin[1] : Number(_north.Text); var u = _project.IsSet ? _project.Origin[2] : Number(_up.Text);
            var halfWritten = new[] { _east.Text, _north.Text }.Any(t => (t ?? "").Trim().Length > 0) && (e == null || n == null);
            if (e != null && n != null) options.Origin = new[] { e.Value, n.Value, u ?? 0.0 };
            var plan = GisRhino.MakePlan(_doc, _prepared, options);
            if (plan.Problem.Length > 0 || halfWritten)
            {
                _summary.Text = plan.Problem.Length > 0 ? plan.Problem : "The origin needs numbers for east and north.";
                _summary.TextColor = Colors.Firebrick; _warning.Text = ""; _ok.Enabled = false;
                return false;
            }
            if (fill) { _setting = true; _east.Text = Fmt(plan.Origin[0]); _north.Text = Fmt(plan.Origin[1]); _up.Text = Fmt(plan.Origin[2]); _setting = false; options.Origin = plan.Origin; }
            options.ModelCrs = plan.ModelCrs;
            Options = options;
            var c = plan.Centre; var s = plan.Size;
            _summary.TextColor = Colors.Black;
            _summary.Text = (plan.Converts ? $"Converted from {plan.FileCrs} to {plan.ModelCrs}. " : $"Kept in {plan.ModelCrs}. ")
                + $"The data is about {s[0]:0.##} by {s[1]:0.##} {plan.Unit.ToLowerInvariant()} and its centre lands {c[0]:0.##} east and {c[1]:0.##} north of Rhino's 0,0.";
            _warning.Text = plan.Warning;
            _ok.Enabled = true;
            return true;
        }
    }
}
