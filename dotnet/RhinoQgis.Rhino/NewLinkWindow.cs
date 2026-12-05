using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Text.Json;
using Eto.Drawing;
using Eto.Forms;

namespace RhinoQgis
{
    /// <summary>One window for a new link: everything is filled in, the user checks it and
    /// presses Create. It only collects values; QGIS checks them and does the work.</summary>
    public class NewLinkWindow : Dialog<bool>
    {
        private static readonly CultureInfo Inv = CultureInfo.InvariantCulture;
        private readonly TextBox _path = Skin.Input("link file (.gpkg)");
        private readonly TextBox _crs = Skin.Input("type a number or name, e.g. 32635 or TUREF TM30");
        private readonly RunList _matches = new RunList(102);
        private readonly Label _crsDetails = Skin.Note();
        private List<JsonElement> _found = new List<JsonElement>();
        private readonly UITimer _typing = new UITimer { Interval = 0.3 };
        private bool _picking;
        private readonly TextBox[] _origin = { Skin.Input("East"), Skin.Input("North"), Skin.Input("Height") };
        private readonly List<(string Path, CheckBox Box)> _layers = new List<(string, CheckBox)>();
        private readonly Seg _drawing = new Seg("No", "Yes");
        private readonly Seg _live = new Seg("No", "Yes");
        private readonly Seg _autoSave = new Seg("No", "Yes");
        private readonly Seg _compact = new Seg("Off", "On");
        // past this many Rhino layers, one QGIS layer each makes linking and QGIS slow
        private const int ManyLayers = 50;

        public NewLinkWindow(JsonElement options)
        {
            Title = "New link to QGIS";
            BackgroundColor = Skin.Bg;
            ClientSize = new Size(480, 780);
            Resizable = true;
            _path.Text = Reply.TextOf(options, "path");
            _crs.Text = Reply.TextOf(options, "crs");
            var origin = options.GetProperty("origin").EnumerateArray().Select(v => v.GetDouble()).ToArray();
            for (var i = 0; i < 3; i++) _origin[i].Text = origin[i].ToString("0.###", Inv);

            var list = new StackLayout { Orientation = Orientation.Vertical, Spacing = 3, Padding = new Padding(6) };
            foreach (var layer in options.GetProperty("layers").EnumerateArray())
            {
                var path = Reply.TextOf(layer, "path");
                var kinds = string.Join(", ", layer.GetProperty("families").EnumerateArray().Select(f => f.GetString() + "s"));
                // the checkbox's own text ignores the text colour, so a label carries the name
                var box = new CheckBox { Checked = true };
                var name = new Label
                {
                    Text = $"{path}   ({Reply.TextOf(layer, "count")} object(s): {kinds})",
                    TextColor = Skin.Ink, Font = Skin.Small, VerticalAlignment = VerticalAlignment.Center,
                };
                name.MouseDown += (s, e) => box.Checked = box.Checked != true;
                _layers.Add((path, box));
                list.Items.Add(new StackLayout { Orientation = Orientation.Horizontal, Spacing = 6, Items = { box, name } });
            }
            if (_layers.Count == 0)
            {
                list.Items.Add(Skin.Note("The model is empty. Empty QGIS:: layers are made for you to draw on."));
                _drawing.SetSilently(1);
            }
            _live.SetSilently(1);
            if (_layers.Count > ManyLayers) _compact.SetSilently(1);   // many layers make linking and QGIS slow: decided for the user, and said below
            _autoSave.SetSilently(1);

            // suggestions follow the typing, after a short pause
            _typing.Elapsed += (s, e) => { _typing.Stop(); Search(); };
            _crs.TextChanged += (s, e) => { if (!_picking) { _typing.Stop(); _typing.Start(); } };
            _matches.SelectionChanged += (s, e) => Choose(_matches.SelectedIndex);
            var fixedSystem = Reply.TextOf(options, "crsNote").StartsWith("from this Rhino document", StringComparison.Ordinal);
            Shown += (s, e) => { if (!fixedSystem) Search(); };
            Closed += (s, e) => _typing.Stop();

            var browse = new FlatBtn("\u2026") { Width = 30 };
            browse.Click += (s, e) =>
            {
                using var dialog = new SaveFileDialog { Title = "New link file" };
                dialog.Filters.Add(new FileFilter("GeoPackage", ".gpkg"));
                if (dialog.ShowDialog(this) == DialogResult.Ok)
                    _path.Text = dialog.FileName.EndsWith(".gpkg", StringComparison.OrdinalIgnoreCase)
                        ? dialog.FileName : dialog.FileName + ".gpkg";
            };
            var create = new FlatBtn("Create link", true);
            create.Click += (s, e) =>
            {
                if (_path.Text.Trim().Length == 0) { Actions.Tell("Choose where to save the link file."); return; }
                if (_crs.Text.Trim().Length == 0) { Actions.Tell("Type the EPSG code of your coordinate system."); return; }
                if (Values() == null) { Actions.Tell("East, north and height must be numbers."); return; }
                Close(true);
            };
            var cancel = new FlatBtn("Cancel");
            cancel.Click += (s, e) => Close(false);

            var pathRow = new TableLayout
            {
                Spacing = new Size(4, 0),
                Rows = { new TableRow(new TableCell(_path, true), new TableCell(browse, false)) },
            };
            var layout = new DynamicLayout { Padding = new Padding(14, 8, 14, 12), Spacing = new Size(4, 4) };
            layout.AddRow(Skin.Header("Link file"));
            layout.AddRow(pathRow);
            layout.AddRow(Skin.Header("Coordinate system"));
            if (fixedSystem)
            {   // set once for the document: used here, changed on the Map tab
                layout.AddRow(Skin.Note($"Using {_crs.Text.Trim()}. Rhino's 0,0,0 is at {_origin[0].Text}, {_origin[1].Text}, {_origin[2].Text} (units: {Reply.TextOf(options, "units")}). " +
                                        "This is the coordinate system of this Rhino document. Change it on the Map tab."));
            }
            else
            {
                var crsNote = Reply.TextOf(options, "crsNote");
                var originNote = Reply.TextOf(options, "originNote");
                var summary = Skin.Note();
                void Summarise()
                {
                    var name = _crs.Text.Trim().Length > 0 ? " (" + Reply.TextOf(options, "units") + ")" : "";
                    summary.Text = _crs.Text.Trim().Length == 0
                        ? "No coordinate system could be chosen for you: pick one below."
                        : $"Map coordinate system: {_crs.Text.Trim()}{name}\n  chosen from {crsNote}\n" +
                          $"Rhino's 0,0,0 is at east {_origin[0].Text}, north {_origin[1].Text}, height {_origin[2].Text} on the map (map = Rhino + these)\n  chosen from {originNote}";
                }
                Summarise();
                var adjust = new StackLayout { Orientation = Orientation.Vertical, Spacing = 4, HorizontalContentAlignment = HorizontalAlignment.Stretch };
                adjust.Items.Add(_crs);
                adjust.Items.Add(_matches);
                adjust.Items.Add(_crsDetails);
                adjust.Items.Add(Skin.Header("Where is Rhino's 0,0,0 on the map?"));
                adjust.Items.Add(Skin.Side(_origin[0], _origin[1], _origin[2]));
                var same = new FlatBtn("Make Rhino's numbers the same as the map's");
                same.Click += (s, e) => { foreach (var box in _origin) box.Text = "0"; };
                adjust.Items.Add(Skin.Note("Rhino's x, y = map east, north minus these numbers. The map's own numbers can be many kilometres from 0, " +
                                           "where Rhino draws less well: a point near your site keeps them small. To read the same numbers in both programs, use the button."));
                adjust.Items.Add(Skin.Side(same));
                adjust.Items.Add(Skin.Note("The model may be drawn anywhere: place it exactly later on the Map tab."));
                adjust.Visible = _crs.Text.Trim().Length == 0;
                var change = new FlatBtn(adjust.Visible ? "Hide" : "Change…");
                change.Click += (s, e) => { adjust.Visible = !adjust.Visible; change.Text = adjust.Visible ? "Hide" : "Change…"; };
                _crs.TextChanged += (s, e) => Summarise();
                foreach (var box in _origin) box.TextChanged += (s, e) => Summarise();
                layout.AddRow(summary);
                // the choice people ask for most is shown, not hidden: read the same numbers in both programs, or keep Rhino's numbers small
                var numbers = new Seg("Same as the map", "Small, near the site");
                var nearSite = _origin.Select(b => b.Text).ToArray();
                var settingNumbers = false;
                void ShowNumbers() { settingNumbers = true; numbers.SetSilently(_origin.All(b => double.TryParse(b.Text.Trim().Replace(',', '.'), NumberStyles.Float, Inv, out var v) && v == 0) ? 0 : 1); settingNumbers = false; }
                ShowNumbers();
                numbers.Changed += (s, e) =>
                {
                    if (settingNumbers) return;
                    if (numbers.Index == 0) { nearSite = _origin.Select(b => b.Text).ToArray(); foreach (var box in _origin) box.Text = "0"; }
                    else for (var i = 0; i < 3; i++) _origin[i].Text = nearSite[i];
                };
                foreach (var box in _origin) box.TextChanged += (s, e) => ShowNumbers();
                layout.AddRow(Skin.Field("Rhino's numbers", numbers,
                    "Same as the map: Rhino's x, y are the east, north you read in QGIS (they can be large, where Rhino draws less precisely). Small: measured from a point near your site."));
                layout.AddRow(Skin.Side(change));
                layout.AddRow(adjust);
            }
            layout.AddRow(Skin.Header("QGIS layers"));
            layout.AddRow(Skin.Field("Compact mode", _compact,
                "At most three QGIS layers (points, lines, polygons) instead of one per Rhino layer. Each feature keeps its Rhino layer name; the QGIS legend shows and hides Rhino layers."));
            layout.AddRow(Skin.Note(_layers.Count > ManyLayers
                ? $"This model has {_layers.Count} layers, so compact mode is switched on for you: it links much faster. Switch it off above if you want one QGIS layer per Rhino layer."
                : "Compact mode: three QGIS layers in all, whatever the number of Rhino layers."));
            layout.AddRow(Skin.Header("Rhino layers to link"));
            layout.Add(new Scrollable { Content = list, Border = BorderType.None, BackgroundColor = Skin.Card }, yscale: true);
            var more = new StackLayout { Orientation = Orientation.Vertical, Spacing = 4, HorizontalContentAlignment = HorizontalAlignment.Stretch, Visible = false };
            more.Items.Add(Skin.Field("Also add empty QGIS:: drawing layers", _drawing));
            more.Items.Add(Skin.Field("Go live afterwards", _live));
            more.Items.Add(Skin.Field("Save in QGIS automatically", _autoSave));
            var options2 = new FlatBtn("Change…");
            options2.Click += (s, e) => { more.Visible = !more.Visible; options2.Text = more.Visible ? "Hide" : "Change…"; };
            layout.AddRow(Skin.Note("After creating: the link goes live (changes follow both ways) and QGIS saves what the link writes."
                                    + (_layers.Count == 0 ? " Empty QGIS:: layers are added for you to draw on." : "")));
            layout.AddRow(Skin.Side(options2));
            layout.AddRow(more);
            layout.AddRow(Skin.Side(cancel, create));
            Content = layout;
        }

        private void Search()
        {
            // a filled-in code stays; the list then shows that system and its details
            var reply = Bridge.Call("crs_search", new { text = _crs.Text.Trim() });
            if (!reply.Ok) return;
            _found = reply.Data.GetProperty("results").EnumerateArray().Select(r => r.Clone()).ToList();
            _matches.SetItems(_found.Select(r =>
                (Reply.TextOf(r, "here").Equals("true", StringComparison.OrdinalIgnoreCase) ? "\u25cf " : "    ") +
                $"{Reply.TextOf(r, "code")}   {Reply.TextOf(r, "name")}"));
            var typed = _crs.Text.Trim();
            var exact = _found.FindIndex(r => Reply.TextOf(r, "code").Equals(typed, StringComparison.OrdinalIgnoreCase));
            _crsDetails.Text = exact >= 0 ? Reply.TextOf(_found[exact], "details")
                : _found.Count > 0 ? "Click a system to use it. \u25cf = made for the area on your QGIS map."
                : "No projected system matches. Try a number (32635) or words (UTM 35N).";
        }

        private void Choose(int index)
        {
            if (index < 0 || index >= _found.Count) return;
            _picking = true;
            _crs.Text = Reply.TextOf(_found[index], "code");
            _picking = false;
            _crsDetails.Text = Reply.TextOf(_found[index], "details");
        }

        private double[]? Values()
        {
            var values = new double[3];
            for (var i = 0; i < 3; i++)
                if (!double.TryParse(_origin[i].Text.Trim().Replace(',', '.'), NumberStyles.Float, Inv, out values[i]))
                    return null;
            return values;
        }

        /// <summary>The values as the QGIS side expects them.</summary>
        public object Request() => new
        {
            path = _path.Text.Trim(), crs = _crs.Text.Trim(), origin = Values() ?? new double[] { 0, 0, 0 },
            layers = _layers.Where(l => l.Box.Checked == true).Select(l => l.Path).ToArray(),
            compact = _compact.Index == 1, drawing_layers = _drawing.Index == 1, go_live = _live.Index == 1, auto_save = _autoSave.Index == 1,
        };

        /// <summary>For automated tests, which cannot press buttons in a modal window.</summary>
        public static string ProbeRequest(string options)
        {
            using var document = JsonDocument.Parse(options);
            return JsonSerializer.Serialize(new NewLinkWindow(document.RootElement.Clone()).Request());
        }
    }
}
