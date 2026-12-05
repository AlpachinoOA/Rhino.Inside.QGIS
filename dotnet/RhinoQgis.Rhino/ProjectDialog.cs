using System;
using System.Globalization;
using System.Linq;
using Eto.Drawing;
using Eto.Forms;
using Rhino;
using Rhino.Commands;
using RhinoQgis.Gis;

namespace RhinoQgis
{
    /// <summary>RQProjectCrs: the document's coordinate system (an EPSG code) and where Rhino's 0,0,0 lies in it, tied to
    /// Rhino's Earth Anchor Point. Set once; map files, CAD files and Grasshopper then use it.</summary>
    [System.Runtime.InteropServices.Guid("c3a91d5e-2b74-4f08-8e6a-5d0b7c9f1a42")]
    public class ProjectCrsCommand : Rhino.Commands.Command
    {
        public override string EnglishName => "RQProjectCrs";

        protected override Result RunCommand(RhinoDoc doc, RunMode mode)
        {
            try
            {
                var now = GisProject.Get(doc);
                if (mode == RunMode.Scripted)
                {
                    var crs = Prompt.Ask("Coordinate system (EPSG code) of this document", now.Crs);
                    if (crs == null || crs.Length == 0) return Result.Cancel;
                    var text = Prompt.Ask("Where Rhino's 0,0,0 lies, as east,north[,up]", string.Join(",", now.Origin.Select(v => v.ToString("R", CultureInfo.InvariantCulture))));
                    var origin = GisProject.ParseOrigin(text);
                    if (origin == null) { RhinoApp.WriteLine("The origin needs east and north as numbers."); return Result.Failure; }
                    RhinoApp.WriteLine(GisProject.Set(doc, crs, origin, true));
                    return Result.Success;
                }
                var dialog = new ProjectCrsDialog(doc);
                if (!dialog.ShowModal(Rhino.UI.RhinoEtoApp.MainWindow)) return Result.Cancel;
                RhinoApp.WriteLine(GisProject.Set(doc, dialog.Crs, dialog.Origin, dialog.WriteAnchor));
                return Result.Success;
            }
            catch (GisException error)
            {
                RhinoApp.WriteLine("Could not set the coordinate system: " + error.Message);
                return Result.Failure;
            }
        }
    }

    internal sealed class ProjectCrsDialog : Dialog<bool>
    {
        private readonly RhinoDoc _doc;
        private readonly CrsPicker _crs = new CrsPicker(false);
        private readonly TextBox _east = new TextBox(), _north = new TextBox(), _up = new TextBox();
        private readonly Label _info = new Label { Wrap = WrapMode.Word }, _problem = new Label { TextColor = Colors.Firebrick, Wrap = WrapMode.Word };
        private readonly Button _ok = new Button { Text = "Set" };
        public string Crs => _crs.Text.Trim();
        public double[] Origin => new[] { Num(_east), Num(_north), Num(_up) };
        public bool WriteAnchor => true;   // the Earth Anchor Point always follows the coordinate system

        private static double Num(TextBox box) => double.TryParse((box.Text ?? "").Trim(), NumberStyles.Float, CultureInfo.InvariantCulture, out var v) ? v : double.NaN;

        public ProjectCrsDialog(RhinoDoc doc, string? suggestedCrs = null, double[]? suggestedOrigin = null, string? suggestedNote = null)
        {
            _doc = doc;
            Title = "Coordinate system of this document";
            Padding = new Padding(14);
            var now = GisProject.Get(doc);
            _crs.Text = now.Crs;
            _east.Text = now.Origin[0].ToString("R", CultureInfo.InvariantCulture);
            _north.Text = now.Origin[1].ToString("R", CultureInfo.InvariantCulture);
            _up.Text = now.Origin[2].ToString("R", CultureInfo.InvariantCulture);
            var fromQgis = new Label { Wrap = WrapMode.Word, TextColor = Colors.Gray };
            if (!now.IsSet && !string.IsNullOrEmpty(suggestedCrs))
            {   // nothing is set yet: start from what QGIS suggests, and say so; it stays editable
                _crs.Text = suggestedCrs!;
                if (suggestedOrigin != null && suggestedOrigin.Length >= 3)
                {
                    _east.Text = suggestedOrigin[0].ToString("R", CultureInfo.InvariantCulture);
                    _north.Text = suggestedOrigin[1].ToString("R", CultureInfo.InvariantCulture);
                    _up.Text = suggestedOrigin[2].ToString("R", CultureInfo.InvariantCulture);
                }
                fromQgis.Text = "Filled in from QGIS: " + suggestedNote + ". Check it; you can change anything.";
            }
            var suggestion = GisProject.FromAnchor(doc);
            var fromAnchor = new Button { Text = "From the Earth Anchor Point", Enabled = suggestion != null };
            fromAnchor.Click += (s, e) =>
            {
                var found = GisProject.FromAnchor(doc);
                if (found == null) return;
                _crs.Text = found.Crs; _east.Text = found.Origin[0].ToString("R", CultureInfo.InvariantCulture);
                _north.Text = found.Origin[1].ToString("R", CultureInfo.InvariantCulture); _up.Text = found.Origin[2].ToString("R", CultureInfo.InvariantCulture);
            };
            var cancel = new Button { Text = "Cancel" };
            cancel.Click += (s, e) => Close(false);
            _ok.Click += (s, e) => { if (Check()) Close(true); };
            _crs.TextChanged += (s, e) => Check();
            foreach (var box in new[] { _east, _north, _up }) box.TextChanged += (s, e) => Check();
            DefaultButton = _ok; AbortButton = cancel;
            var layout = new DynamicLayout { Spacing = new Size(8, 8) };
            layout.AddRow(new Label { Text = "Coordinate system of this document (the numbers Rhino's model uses)", Wrap = WrapMode.Word });
            layout.AddRow(_crs);
            layout.AddRow(fromQgis);
            layout.AddRow(new Label { Text = "Where Rhino's 0,0,0 lies in that system (east, north, up)" });
            layout.AddRow(new TableLayout(new TableRow(_east, _north, _up)) { Spacing = new Size(6, 0) });
            layout.AddRow(new TableLayout(new TableRow(new TableCell(null, true), fromAnchor)) { Spacing = new Size(6, 0) });
            layout.AddRow(new Label { Text = "Rhino's Earth Anchor Point is set to match.", TextColor = Colors.Gray });
            layout.AddRow(_info);
            layout.AddRow(_problem);
            var buttons = new TableLayout(new TableRow(new TableCell(null, true), cancel, _ok)) { Spacing = new Size(8, 0) };
            DialogShell.Apply(this, layout, buttons, 600, 560);
            Check();
        }

        private bool Check()
        {
            _problem.Text = ""; _info.Text = "";
            var o = Origin;
            if (Crs.Length == 0) { _problem.Text = "Give a coordinate system, for example EPSG:32635."; _ok.Enabled = false; return false; }
            if (o.Any(double.IsNaN)) { _problem.Text = "The origin needs numbers for east, north and up."; _ok.Enabled = false; return false; }
            try
            {
                using var crs = Gis.Crs.Parse(Crs);
                if (crs.IsGeographic) { _problem.Text = "Rhino needs a projected coordinate system, with lengths. Choose one such as EPSG:32635."; _ok.Enabled = false; return false; }
                using var geographic = Gis.Crs.Parse("EPSG:4326");
                var at = Gis.Crs.Move(new[] { o[0], o[1], o[2] }, crs, geographic);
                _info.Text = $"{crs.Name}. Rhino's 0,0,0 is at latitude {at[1].ToString("0.######", CultureInfo.InvariantCulture)}, longitude {at[0].ToString("0.######", CultureInfo.InvariantCulture)}. "
                    + $"One Rhino unit ({_doc.ModelUnitSystem.ToString().ToLowerInvariant()}) is {(GisProject.MetresPerRhinoUnit(_doc) / crs.MetresPerUnit).ToString("0.######", CultureInfo.InvariantCulture)} unit(s) of that system.";
                _ok.Enabled = true;
                return true;
            }
            catch (GisException error) { _problem.Text = error.Message; _ok.Enabled = false; return false; }
        }
    }
}
