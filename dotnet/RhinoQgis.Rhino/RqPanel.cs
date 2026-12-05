using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text.Json;
using Eto.Drawing;
using Eto.Forms;
using Rhino;

namespace RhinoQgis
{
    /// <summary>The dockable panel (docs/06-UI.md). It only displays and forwards.
    /// Tabs: Link, Map (document system and placement), Objects (selected values and the key list), Layers, Problems
    /// (conflicts and issues).</summary>
    [Guid("6b1f0a6e-2b3d-4d0e-9a6c-0f7a4c9b51d2")]
    public partial class RqPanel : Panel
    {
        private static readonly CultureInfo Inv = CultureInfo.InvariantCulture;
        private const int SyncTab = 0, PlaceTab = 1, ObjectTab = 2, KeysTab = 2, LayersTab = 3, ReviewTab = 4, AloneTab = 5;   // the key list is part of the Objects tab
        private const int AutomaticSelectionLimit = 200;

        private readonly NavBar _nav = new NavBar("Link", "Map", "Objects", "Layers", "Problems");
        private readonly Panel _host = new Panel { BackgroundColor = Skin.Bg };
        private readonly Control[] _pages;
        private Control? _current;
        private readonly List<Control> _needsLink = new List<Control>();

        // header and Sync
        private readonly Label _title = new Label { Text = "QGIS LINK", Font = Skin.Title, TextColor = Colors.White };
        private readonly Label _linkName = Skin.Note();
        private readonly Label _rhino = new Label { Font = Skin.Small };
        private readonly Label _link = new Label { Font = Skin.Small };
        private readonly Label _epsg = new Label { Font = Skin.Small };
        private readonly Label _projectNote = Skin.Value();
        private readonly Label _summary = Skin.Value();
        private readonly FlatBtn _live = new FlatBtn("Go live", true);
        private readonly Pick _direction = new Pick("Both directions", "QGIS to Rhino only", "Rhino to QGIS only");
        private static readonly string[] Directions = { "both", "to_rhino", "to_qgis" };
        private readonly Seg _selectionSync = new Seg("Off", "On");
        private FlatBtn _readAgain = null!;
        private readonly FlatBtn _useFile = new FlatBtn("Use this Rhino file for the link", true) { Visible = false };
        private readonly FlatBtn _newLink = new FlatBtn("New link from this model\u2026", true) { Visible = false };
        private Control _start = null!;

        // Place: anchor and arcify
        private readonly Label _anchorNow = Skin.Note();
        private readonly TextBox[] _model = Triple(), _map = Triple(), _model2 = Triple();
        private readonly TextBox[] _map2 = { Skin.Input("East"), Skin.Input("North") };
        private readonly TextBox _rotation = Skin.Input("degrees");
        private readonly Seg _twoPoints = new Seg("An angle", "A second point");
        private readonly Seg _keep = new Seg("Move on map", "Move model");
        private Control _secondGroup = null!, _turnRow = null!;
        private bool _anchorFilled;
        private readonly TextBox _arcTolerance = Skin.Input("mm");

        // Layers
        private readonly Label _layers = Skin.Note("No link is open.");
        private readonly RunList _layerList = new RunList(130);
        private readonly Pick _layerDirection = new Pick("Both ways", "Rhino to QGIS", "QGIS to Rhino", "Not synced");
        private static readonly string[] LayerDirections = { "both", "to_qgis", "to_rhino", "off" };
        private readonly Pick _newFamily = new Pick("Points", "Lines", "Polygons");
        private static readonly string[] Families = { "point", "line", "polygon" };
        private readonly TextBox _layerPath = Skin.Input("Rhino layer, e.g. Site::Roads");
        private readonly TextBox _accuracy = Skin.Input("mm, 0 = automatic");
        private readonly Seg _autoSave = new Seg("Off", "On");
        private readonly Seg _downsample = new Seg("Off", "On");
        private List<JsonElement> _layerRows = new List<JsonElement>();

        // Review
        private readonly RunList _conflicts = new RunList(120) { Multi = true };
        private readonly RunList _issues = new RunList(150);
        private readonly Label _issueDetail = Skin.Value();
        private List<JsonElement> _issueRows = new List<JsonElement>();

        private readonly UITimer _timer = new UITimer { Interval = 0.7 };
        private string _shownState = "";
        private bool _updating;
        private bool _alone, _modeKnown;                 // Rhino not started from QGIS: fewer tabs, only what works
        private int[] _tabPages = { 0, 1, 2, 3, 4 };   // which page each tab shows
        private Control _positionGroup = null!;
        // what QGIS suggests for a document that has no coordinate system yet (its project system, or the UTM zone under its map)
        private string _hintCrs = "", _hintNote = "";
        private double[] _hintOrigin = new double[3];
        private FlatBtn _useQgis = null!;

        public RqPanel(uint documentSerialNumber)
        {
            BackgroundColor = Skin.Bg;
            MinimumSize = new Size(330, 460);
            _pages = new[] { SyncPage(), PlacePage(), ObjectsAndKeysPage(), LayersPage(), ReviewPage(), AlonePage() };
            _nav.Changed += (s, e) => Guard(() => ShowPage(_nav.Index));
            var header = new TableLayout
            {
                Spacing = new Size(6, 0),
                Rows = { new TableRow(new TableCell(_title, true), new TableCell(_linkName, false)) },
            };
            var status = new StackLayout
            {
                Orientation = Orientation.Vertical, Spacing = 1, Items = { _rhino, _link, _epsg },
            };
            _epsg.Cursor = Cursors.Pointer;   // the document's coordinate system lives on the Map tab: a click goes there
            _epsg.MouseDown += (s, e) => Guard(() => ShowPage(PlaceTab));
            var root = new DynamicLayout { Padding = new Padding(10, 8, 10, 6), Spacing = new Size(4, 6) };
            root.AddRow(header);
            root.AddRow(status);
            root.AddRow(_nav);
            root.Add(_host, yscale: true);
            Content = root;
            ApplyMode();
            _host.SizeChanged += (s, e) => ResizePage();
            _timer.Elapsed += (s, e) => Guard(Tick);
            Load += (s, e) => { _timer.Start(); RhinoDoc.SelectObjects += OnSelect; RhinoDoc.DeselectObjects += OnSelect; RhinoDoc.DeselectAllObjects += OnDeselectAll; Guard(Tick); };
            UnLoad += (s, e) => { _timer.Stop(); RhinoDoc.SelectObjects -= OnSelect; RhinoDoc.DeselectObjects -= OnSelect; RhinoDoc.DeselectAllObjects -= OnDeselectAll; };
        }

        // -- pages ----------------------------------------------------------------
        private Control SyncPage()
        {
            _live.Click += (s, e) => Guard(Actions.ToggleLive);
            _direction.Changed += (s, e) =>
            {
                if (!_updating && _live.Text == "Pause")
                    Guard(() => Actions.Run("live", new { on = true, direction = Directions[_direction.Index] }));
            };
            _selectionSync.Changed += (s, e) =>
            {
                if (!_updating) Guard(() => Actions.Run("selection_sync", new { on = _selectionSync.Index == 1 }));
            };
            _useFile.Click += (s, e) => Guard(() => Actions.Run("use_this_file"));
            var preview = Button("Preview", () =>
            {
                var reply = Bridge.Call("preview");
                Actions.Tell(reply.Ok ? reply.Text("summary") : reply.Error);
            });
            var push = Button("QGIS → Rhino", () => Actions.Transfer("push"));
            var pull = Button("Rhino → QGIS", () => Actions.Transfer("pull"));
            var close = Button("Close link", () => Actions.Run("close_link"));
            var history = Button("Sync history", ShowHistory);
            var fields = Button("Send new QGIS fields", () => Actions.Run("send_new_fields"));
            Needs(_live, _direction, _selectionSync, preview, push, pull, close, history, fields);
            _newLink.Click += (s, e) => Guard(NewLink);
            _start = Group(Skin.Header("Start here"),
                Skin.Note("Links this model to QGIS in one step: your Rhino layers stay as they are."));
            _start.Visible = false;
            return PageOf(
                _start, _newLink,
                Skin.Header("Live link"), _live,
                Skin.Field("Live direction", _direction),
                Skin.Field("Mirror selection", _selectionSync),
                Skin.Header("Sync once"), preview, Skin.Side(push, pull), fields,
                Card(_summary), _useFile,
                Skin.Header("Link file"),
                Skin.Side(Button("Open link…", Actions.OpenLink), close),
                Skin.Side(Button("Open QGIS", Actions.OpenQgis), history));
        }

        private Control PlacePage()
        {
            _keep.SetSilently(0);
            _twoPoints.Changed += (s, e) =>
            {
                _secondGroup.Visible = _twoPoints.Index == 1;
                _turnRow.Visible = _twoPoints.Index == 0;
            };
            _turnRow = Skin.Field("Angle (degrees, counter-clockwise)", _rotation);
            _secondGroup = Group(Skin.Note("The angle is worked out from a second point whose map coordinates you know."),
                Points("Second point in Rhino", _model2, Button("Pick in Rhino", () => Pick3(_model2))),
                Points("Its map coordinates (east, north)", _map2));
            _secondGroup.Visible = false;
            var earth = Button("Use the Earth Anchor Point", ReadEarthAnchor);
            var sameNumbers = Button("Use the map's numbers in Rhino", () => Guard(UseMapNumbers));
            var apply = new FlatBtn("Preview and place…", true);
            apply.Click += (s, e) => Guard(PlaceModel);
            Needs(earth, apply, sameNumbers);
            return PageOf(
                Skin.Header("Coordinate system of this document"),
                Skin.Note("Map files, CAD files and Grasshopper use it. Set it once; QGIS links start from it."),
                Card(_projectNote),
                _useQgis = Button("Use what QGIS suggests", UseQgisSuggestion),
                Skin.Side(Button("Change…", ChangeProject), Button("Reproject layers…", ReprojectLayers)),
                _positionGroup = Group(
                    Skin.Header("Read the same numbers as QGIS"),
                    Skin.Note("Makes Rhino's x, y the east, north you see in QGIS. Linked objects keep their place on the map: Rhino shows you a preview first."),
                    sameNumbers,
                    Skin.Header("Position the model on the map"),
                    Skin.Note("Pick a point in Rhino whose map coordinates you know, for example a surveyed corner, and type those coordinates. " +
                              "The model may be drawn anywhere."),
                    _anchorNow,
                    Points("Point in Rhino", _model, Button("Pick in Rhino", () => Pick3(_model))),
                    Points("Its map coordinates (east, north, height)", _map),
                    Skin.Field("Rotate the model by", _twoPoints), _turnRow, _secondGroup,
                    Skin.Field("Linked objects", _keep,
                        "Move on map: the Rhino model stays as drawn. Move model: map positions stay."),
                    earth, apply));
        }

        /// <summary>Rhino on its own: what works without QGIS.</summary>
        private Control AlonePage()
        {
            static void Run(string command) => Rhino.RhinoApp.RunScript("_" + command, true);
            return PageOf(
                Skin.Header("Rhino on its own"),
                Skin.Note("This Rhino was not started from QGIS, so the live link is not available here. You can still bring map and CAD files in and out, " +
                          "and set the coordinate system of this document (Map tab). For the live link, open QGIS, press Start Rhino in its Rhino.Inside panel, " +
                          "and work in that Rhino."),
                Skin.Header("Map files"),
                Skin.Note("Shapefile, GeoJSON and GeoPackage."),
                Button("Import map file\u2026", () => Actions.ImportMapFile()),
                Button("Export selected objects\u2026", () => Run("RQExportGis")),
                Skin.Header("CAD files"),
                Skin.Note("DWG and DXF, placed by this document's coordinate system."),
                Button("Import DWG / DXF\u2026", () => Run("RQImportCad")),
                Button("Export DWG / DXF\u2026", () => Run("RQExportCad")));
        }

        /// <summary>Rhino started from QGIS has the whole panel; Rhino on its own has the two tabs that work. Checked on every tick, as the link may come up after the panel.</summary>
        private void ApplyMode()
        {
            var alone = !Bridge.Connected;
            if (_modeKnown && alone == _alone) return;
            _modeKnown = true; _alone = alone;
            _nav.SetTabs(alone ? new[] { "Files", "Map" } : new[] { "Link", "Map", "Objects", "Layers", "Problems" });
            _tabPages = alone ? new[] { AloneTab, PlaceTab } : new[] { 0, 1, 2, 3, 4 };
            _positionGroup.Visible = !alone;
            if (!alone) FetchHint();
            ShowPage(0);
        }

        /// <summary>The document's coordinate system, shown in the header and on the Map tab. Cheap: it reads the document.</summary>
        private void RefreshProject()
        {
            var doc = Rhino.RhinoDoc.ActiveDoc;
            if (doc == null) return;
            var p = GisProject.Get(doc);
            _epsg.Text = p.IsSet ? $"Coordinates: {p.Crs} (click to change)" : "Coordinates: not set (click to set)";
            _epsg.TextColor = p.IsSet ? Skin.Good : Skin.Muted;
            _useQgis.Visible = !p.IsSet && _hintCrs.Length > 0;
            if (!p.IsSet && _hintCrs.Length > 0) _epsg.Text = $"Coordinates: not set, QGIS suggests {_hintCrs} (click)";
            _projectNote.Text = !p.IsSet ? (_hintCrs.Length > 0
                    ? $"Not set yet. Recommended from QGIS: {_hintCrs}, {_hintNote}. Press the button to use it, or Change… to pick another."
                    : "Not set yet. Choose it now, or when a map file or CAD file comes in.")
                : $"{p.Crs}. Rhino's 0,0,0 is at {p.Origin[0]:0.###}, {p.Origin[1]:0.###}, {p.Origin[2]:0.###}."
                  + (p.HasAnchor ? $" Earth Anchor Point: latitude {p.Latitude:0.######}, longitude {p.Longitude:0.######}." : " The Earth Anchor Point is not set.");
        }

        /// <summary>Asks QGIS what to suggest while the document has no system (only then, and only while linked or running from QGIS).</summary>
        private void FetchHint()
        {
            var doc = Rhino.RhinoDoc.ActiveDoc;
            _hintCrs = "";
            if (doc == null || GisProject.Get(doc).IsSet || !Bridge.Connected) return;
            var reply = Bridge.Call("quick_options");
            if (!reply.Ok || !reply.Data.TryGetProperty("options", out var options) || Reply.TextOf(options, "crs").Length == 0) return;
            _hintCrs = Reply.TextOf(options, "crs");
            _hintOrigin = options.GetProperty("origin").EnumerateArray().Select(v => v.GetDouble()).ToArray();
            _hintNote = Reply.TextOf(options, "crsNote") + "; Rhino's 0,0,0: " + Reply.TextOf(options, "originNote");
        }

        private void UseQgisSuggestion()
        {
            var doc = Rhino.RhinoDoc.ActiveDoc;
            try
            {
                FetchHint();
                if (_hintCrs.Length == 0) { Actions.Tell("QGIS has no suggestion yet. Use Change… to choose one."); return; }
                Rhino.RhinoApp.WriteLine(GisProject.Set(doc, _hintCrs, _hintOrigin, true));
                _hintCrs = "";
                RefreshProject();
            }
            catch (RhinoQgis.Gis.GisException error) { Actions.Tell(error.Message); }
        }

        private void ChangeProject()
        {
            var doc = Rhino.RhinoDoc.ActiveDoc;
            try
            {
                ProjectCrsDialog dialog;
                var known = GisProject.Get(doc);
                var hint = !known.IsSet && Bridge.Connected ? Bridge.Call("quick_options") : Reply.Failed("");
                if (hint.Ok && hint.Data.TryGetProperty("options", out var options) && Reply.TextOf(options, "crs").Length > 0)
                    dialog = new ProjectCrsDialog(doc, Reply.TextOf(options, "crs"),
                        options.GetProperty("origin").EnumerateArray().Select(v => v.GetDouble()).ToArray(),
                        Reply.TextOf(options, "crsNote") + "; Rhino's 0,0,0: " + Reply.TextOf(options, "originNote"));
                else dialog = new ProjectCrsDialog(doc);
                if (!dialog.ShowModal(Rhino.UI.RhinoEtoApp.MainWindow)) return;
                Rhino.RhinoApp.WriteLine(GisProject.Set(doc, dialog.Crs, dialog.Origin, dialog.WriteAnchor));
                RefreshProject();
            }
            catch (RhinoQgis.Gis.GisException error) { Actions.Tell(error.Message); }
        }

        /// <summary>The chosen Rhino layers that an open link syncs with QGIS (empty when there is no link).</summary>
        private static List<string> LinkedAmong(Rhino.RhinoDoc doc, IEnumerable<int> chosen)
        {
            var found = new List<string>();
            var reply = Bridge.Call("layers");
            if (!reply.Ok || !reply.Data.TryGetProperty("crs", out _)) return found;
            var everything = reply.Flag("allLayers");
            var linked = reply.Data.GetProperty("layers").EnumerateArray().Select(r => Reply.TextOf(r, "rhinoPath")).ToList();
            foreach (var index in chosen)
            {
                var path = doc.Layers[index].FullPath;
                if (everything || linked.Any(l => l == path || path.StartsWith(l + "::") || l.StartsWith("(compact"))) found.Add(path);
            }
            return found;
        }

        private void ReprojectLayers()
        {
            var doc = Rhino.RhinoDoc.ActiveDoc;
            try
            {
                var project = GisProject.Get(doc);
                if (!project.IsSet) { Actions.Tell("Set the coordinate system of this document first (Change…)."); return; }
                var dialog = new LayersDialog(doc, project);
                if (!dialog.ShowModal(Rhino.UI.RhinoEtoApp.MainWindow)) return;
                if (LinkedAmong(doc, dialog.Chosen) is { Count: > 0 } linked && !Actions.Ask(
                        "These layers are linked to QGIS: " + string.Join(", ", linked) + ".\n\nMoving them here moves their copies in QGIS too, so they lose the coordinates they have there. " +
                        "Objects that came from QGIS are already placed by the link's zero point; this command is for objects that came from somewhere else (a CAD file, a model made in other numbers).\n\nMove them anyway?", defaultNo: true))
                    return;
                var objects = Reprojection.OnLayers(doc, dialog.Chosen);
                var message = Reprojection.Move(doc, objects, dialog.Result, new Frame { Crs = project.Crs, Origin = project.Origin });
                Rhino.RhinoApp.WriteLine(message);
                Actions.Tell(message);
            }
            catch (RhinoQgis.Gis.GisException error) { Actions.Tell(error.Message); }
        }

        private Control LayersPage()
        {
            _layerList.SelectionChanged += (s, e) => Guard(() =>
            {
                var row = SelectedLayer(false);
                if (row == null) return;
                _layerDirection.SetSilently(Math.Max(0, Array.IndexOf(LayerDirections, Reply.TextOf(row.Value, "direction"))));
                _layerPath.Text = Reply.TextOf(row.Value, "rhinoPath");
            });
            _layerDirection.Changed += (s, e) =>
            {
                if (_updating) return;
                Guard(() =>
                {
                    var row = SelectedLayer(true);
                    if (row == null) return;
                    Actions.Run("layer_direction", new { table = Reply.TextOf(row.Value, "table"), direction = LayerDirections[_layerDirection.Index] });
                    RefreshLayers();
                });
            };
            _autoSave.Changed += (s, e) => { if (!_updating) Guard(() => Actions.Run("auto_save", new { on = _autoSave.Index == 1 })); };
            _downsample.Changed += (s, e) => { if (!_updating) Guard(() => Actions.Run("downsample_pictures", new { on = _downsample.Index == 1 })); };
            var move = Button("Move to this path", () => LayerChange("move_layer", row =>
                new { old_path = Reply.TextOf(row, "rhinoPath"), new_path = _layerPath.Text }));
            var unlink = Button("Unlink…", () =>
            {
                var row = SelectedLayer(true);
                if (row == null) return;
                var path = Reply.TextOf(row.Value, "rhinoPath");
                if (!Actions.Ask($"Stop syncing '{path}' and its QGIS layers? Both sides keep their objects.", true)) return;
                Actions.Run("unlink_layer", new { rhino_path = path });
                RefreshLayers();
            });
            var add = Button("Add empty layer", () =>
            {
                Actions.Run("add_layer", new { family = Families[_newFamily.Index], rhino_path = _layerPath.Text });
                RefreshLayers();
            });
            var accuracy = Button("Apply", () =>
            {
                if (!Number(_accuracy, out var millimetres)) { Actions.Tell("Type a number of millimetres, or 0."); return; }
                Actions.Run("curve_accuracy", new { millimetres });
                RefreshLayers();
            });
            var refresh = Button("Refresh", RefreshLayers);
            Needs(refresh, _layerDirection, _autoSave, _downsample, move, unlink, add, accuracy);
            return PageOf(
                Skin.Header("Linked layers"), _layers, _layerList, refresh,
                Skin.Field("Direction of this layer", _layerDirection),
                Skin.Header("Change the link"),
                Button("Import map file…", ImportShapefile),
                _layerPath, Skin.Side(move, unlink), Skin.Side(_newFamily, add),
                Skin.Header("Display and saving"),
                Skin.Field("Curve accuracy (mm)", Skin.Side(_accuracy, accuracy),
                    "How far the QGIS copy of a NURBS curve may stray from the true curve."),
                Skin.Field("Auto-save in QGIS", _autoSave, "Your own unsaved edits are never saved for you."),
                Skin.Field("Smaller pictures in QGIS", _downsample, "Pictures over 4096 pixels a side are shown in QGIS at 4096. Rhino is not changed."));
        }

        private readonly StackLayout _fixes = new StackLayout { Orientation = Orientation.Vertical, Spacing = 4, HorizontalContentAlignment = HorizontalAlignment.Stretch, Visible = false };

        /// <summary>Buttons that mend the selected problem (the same list the QGIS dock offers, from app/suggestions.py).</summary>
        private void ShowFixes(JsonElement? issue)
        {
            _fixes.Items.Clear();
            if (issue != null && issue.Value.TryGetProperty("fixes", out var list) && list.GetArrayLength() > 0)
            {
                _fixes.Items.Add(Skin.Header("Suggested"));
                foreach (var fix in list.EnumerateArray())
                {
                    var key = Reply.TextOf(fix, "key");
                    _fixes.Items.Add(Button(Reply.TextOf(fix, "label"), () => RunFix(key)));
                }
            }
            _fixes.Visible = _fixes.Items.Count > 1;
        }

        private void RunFix(string key)
        {
            switch (key)
            {
                case "go_live": Actions.ToggleLive(); break;
                case "preview": { var reply = Bridge.Call("preview"); Actions.Tell(reply.Ok ? reply.Text("summary") : reply.Error); break; }
                case "push": Actions.Transfer("push"); break;
                case "pull": Actions.Transfer("pull"); break;
                case "use_file": Actions.Run("use_this_file"); break;
                case "place_model": ShowPage(PlaceTab); break;
                case "match_units": Actions.Run("match_units"); break;
                case "adopt_qgis": Actions.Run("adopt_qgis"); break;
            }
        }

        /// <summary>One window with every kind of problem and the buttons that mend it (the same list as the QGIS dock).</summary>
        private void Solve()
        {
            var dialog = new Dialog { Title = "Solve problems", Resizable = true, ClientSize = new Size(520, 420), BackgroundColor = Skin.Bg, Padding = new Padding(12) };
            var stack = new StackLayout { Orientation = Orientation.Vertical, Spacing = 8, HorizontalContentAlignment = HorizontalAlignment.Stretch };
            var shown = 0;
            foreach (var group in _issueRows.GroupBy(i => Reply.TextOf(i, "code")))
            {
                var last = group.Last();
                if (!last.TryGetProperty("fixes", out var fixes) || fixes.GetArrayLength() == 0) continue;
                shown++;
                var code = group.Key;
                var count = group.Count();
                var card = new StackLayout { Orientation = Orientation.Vertical, Spacing = 4, HorizontalContentAlignment = HorizontalAlignment.Stretch };
                card.Items.Add(Skin.Header(Reply.TextOf(last, "severity") + (count > 1 ? $" (\u00d7{count})" : "")));
                card.Items.Add(Skin.Note(Reply.TextOf(last, "message") + "@N" + Reply.TextOf(last, "action")));
                var row = new StackLayout { Orientation = Orientation.Horizontal, Spacing = 6 };
                foreach (var fix in fixes.EnumerateArray())
                {
                    var key = Reply.TextOf(fix, "key");
                    var button = Button(Reply.TextOf(fix, "label"), () =>
                    {
                        if (key == "dismiss") { Bridge.Call("dismiss_issues", new { codes = new[] { code } }); card.Visible = false; }
                        else { dialog.Close(); RunFix(key); }
                    });
                    row.Items.Add(button);
                }
                card.Items.Add(row);
                stack.Items.Add(card);
            }
            if (shown == 0) stack.Items.Add(Skin.Note("Nothing here can be mended with a button. Select a problem to read what to do."));
            var close = new FlatBtn("Close");
            close.Click += (s, e) => dialog.Close();
            dialog.Content = new TableLayout
            {
                Spacing = new Size(0, 8),
                Rows = { new TableRow(new Scrollable { Content = stack, Border = BorderType.None, ExpandContentWidth = true }) { ScaleHeight = true }, new TableRow(close) },
            };
            dialog.ShowModal(Rhino.UI.RhinoEtoApp.MainWindow);
        }

        private Control ReviewPage()
        {
            _issues.SelectionChanged += (s, e) =>
            {
                var index = _issues.SelectedIndex;
                _issueDetail.Text = index >= 0 && index < _issueRows.Count
                    ? $"{Reply.TextOf(_issueRows[index], "message")}\n{Reply.TextOf(_issueRows[index], "action")}" : "";
                ShowFixes(index >= 0 && index < _issueRows.Count ? _issueRows[index] : (JsonElement?)null);
            };
            return PageOf(
                Skin.Header("Conflicts"),
                Skin.Note("Neither side changes until you choose. Ctrl-click selects several."),
                _conflicts,
                Button("Find conflicts", () => Actions.Run("find_conflicts")),
                Skin.Side(Button("Use QGIS", () => Resolve("qgis")), Button("Use Rhino", () => Resolve("rhino")),
                    Button("Keep both", () => Resolve("both"))),
                Skin.Header("Issues"), _issues, Card(_issueDetail),
                _fixes,
                Button("Solve…", Solve),
                Skin.Side(Button("Clear", () => Actions.Run("clear_issues")),
                    Button("Export diagnostics…", Actions.ExportDiagnostics)));
        }

        // -- state ------------------------------------------------------------------
        private void Tick()
        {
            ApplyMode();
            RefreshState();
            if (!_alone && _selectionDirty && _nav.Index == ObjectTab && Visible)
            {
                _selectionDirty = false;
                var count = RhinoDoc.ActiveDoc?.Objects.GetSelectedObjects(false, false).Count() ?? 0;
                _readAgain.Visible = count > AutomaticSelectionLimit;
                if (count <= AutomaticSelectionLimit) RefreshSelection();
                else _objectInfo.Text = $"{count} objects selected. Press 'Read selection again' to list their keys.";
            }
        }

        private void OnSelect(object? sender, Rhino.DocObjects.RhinoObjectSelectionEventArgs e) => _selectionDirty = true;

        private void OnDeselectAll(object? sender, Rhino.DocObjects.RhinoDeselectAllObjectsEventArgs e) => _selectionDirty = true;

        private void RefreshState()
        {
            RefreshProject();
            var reply = Bridge.Call("state");
            var raw = reply.Data.GetRawText();
            if (raw == _shownState) return;
            _shownState = raw;
            _updating = true;
            try
            {
                if (!reply.Ok)
                {
                    if (_alone)
                    {
                        Dot(_rhino, "Rhino on its own: not started from QGIS", Skin.Muted);
                        _link.Text = "The live link needs Rhino started from QGIS"; _link.TextColor = Skin.Muted;
                        _summary.Text = _linkName.Text = "";
                        return;
                    }
                    Dot(_rhino, reply.Error, Skin.Bad);
                    _link.Text = _summary.Text = _linkName.Text = "";
                    foreach (var control in _needsLink) control.Enabled = false;
                    _newLink.Visible = _start.Visible = false;
                    return;
                }
                var state = reply.Data.GetProperty("state");
                var running = state.GetProperty("running").GetBoolean();
                var status = Reply.TextOf(state, "status");
                var linked = state.GetProperty("linked").GetBoolean();
                Dot(_rhino, "Rhino: " + Reply.TextOf(state, "rhino"), running ? Skin.Good : Skin.Bad);
                Dot(_link, "Link: " + Reply.TextOf(state, "link"),
                    status == "live" ? Skin.Accent : linked ? Skin.Good : Skin.Muted);
                _linkName.Text = linked ? (status == "live" ? "live" : status == "paused" ? "paused" : "manual") : "not linked";
                _summary.Text = Reply.TextOf(state, "summary");
                _live.Text = status == "live" ? "Pause" : "Go live";
                _direction.SetSilently(Math.Max(0, Array.IndexOf(Directions, Reply.TextOf(state, "direction"))));
                _selectionSync.SetSilently(state.GetProperty("selectionSync").GetBoolean() ? 1 : 0);
                _useFile.Visible = Reply.TextOf(state, "savedAs").Length > 0;
                foreach (var control in _needsLink) control.Enabled = linked;
                _newLink.Visible = _start.Visible = running && !linked;
                if (!linked) _anchorFilled = false;

                // after a sync or a change of the link, shown keys and values may be old
                var synced = Reply.TextOf(state, "changes") + "|" + linked;
                if (synced != _syncedAt)
                {
                    _syncedAt = synced;
                    _selectionDirty = true;
                    if (linked && _nav.Index == KeysTab) RefreshAttributes();
                    if (linked && _nav.Index == LayersTab) RefreshLayers();
                }

                var conflicts = state.GetProperty("conflicts").EnumerateArray().Select(c => c.GetString()!).ToList();
                _conflicts.SetItems(conflicts);

                _issueRows = state.GetProperty("issues").EnumerateArray().Reverse().Select(i => i.Clone()).ToList();
                _issues.SetItems(_issueRows.Select(i => $"{Reply.TextOf(i, "severity")}: {Reply.TextOf(i, "message")}"));
                if (_issueRows.Count == 0) _issueDetail.Text = "";
                _nav.SetBadge(ReviewTab, conflicts.Count + _issueRows.Count(i => Reply.TextOf(i, "severity") != "info"));

                if (_types.Options.Count == 0)
                {
                    var hello = Bridge.Call("hello");
                    if (hello.Ok)
                    {
                        _types.SetOptions(hello.Data.GetProperty("types").EnumerateArray().Select(v => v.GetString()!));
                        _properties.SetOptions(hello.Data.GetProperty("properties").EnumerateArray().Select(v => v.GetString()!));
                    }
                }
            }
            finally { _updating = false; }
        }

        private void ImportShapefile()
        {
            Actions.ImportShapefile();
            if (Linked()) RefreshLayers();
        }

        private void ShowPage(int index)
        {
            _nav.Index = index;
            var page = _tabPages[Math.Min(index, _tabPages.Length - 1)];
            _current = _pages[page];
            _host.Content = new Scrollable { Content = _current, Border = BorderType.None, BackgroundColor = Skin.Bg, ExpandContentWidth = true };
            ResizePage();
            if (!Bridge.Connected) return;
            if (page == PlaceTab && !_anchorFilled) FillAnchor();
            if (page == PlaceTab) { FetchHint(); RefreshProject(); }
            if (page == KeysTab && Linked()) RefreshAttributes();
            if (page == LayersTab && Linked()) RefreshLayers();
            if (page == ObjectTab) _selectionDirty = true;
        }

        private void ResizePage()
        {
            if (_current != null && _host.Width > 0) _current.Width = Math.Max(280, _host.Width - 26);
        }

        private static bool Linked()
        {
            var reply = Bridge.Call("state");
            return reply.Ok && reply.Data.GetProperty("state").GetProperty("linked").GetBoolean();
        }

        // -- Sync ---------------------------------------------------------------------
        private void NewLink()
        {
            var reply = Bridge.Call("quick_options");
            if (!reply.Ok) { Actions.Tell(reply.Error); return; }
            var window = new NewLinkWindow(reply.Data.GetProperty("options").Clone());
            if (!window.ShowModal(Rhino.UI.RhinoEtoApp.MainWindow)) return;
            var done = Bridge.Call("quick_link", new { request = window.Request() });
            if (!done.Ok) { Actions.Tell(done.Error); return; }
            _rows.Clear();
            _anchorFilled = false;
        }

        private void ShowHistory()
        {
            var reply = Bridge.Call("history", new { limit = 40 });
            if (!reply.Ok) { Actions.Tell(reply.Error); return; }
            var lines = reply.Data.GetProperty("rows").EnumerateArray().Select(r =>
                $"{Reply.TextOf(r, "at")}  {Reply.TextOf(r, "action")}: {Reply.TextOf(r, "applied")} change(s), " +
                $"{Reply.TextOf(r, "conflicts")} conflict(s), {Reply.TextOf(r, "problems")} problem(s)").ToList();
            Actions.Tell(lines.Count > 0 ? string.Join("\n", lines) : "Nothing has been synced yet.");
        }

        // -- Place ----------------------------------------------------------------------
        private void FillAnchor()
        {
            var reply = Bridge.Call("layers");
            if (!reply.Ok || !reply.Data.TryGetProperty("origin", out var origin)) { _anchorNow.Text = "No link is open."; return; }
            var at = origin.EnumerateArray().Select(v => v.GetDouble()).ToArray();
            var rotation = reply.Data.GetProperty("rotation").GetDouble();
            _anchorNow.Text = string.Format(Inv, "Now: Rhino 0,0,0 is at {0:F3}, {1:F3}, height {2:F3}; turned {3:F4}°.",
                at[0], at[1], at[2], rotation);
            for (var i = 0; i < 3; i++) { Put(_model[i], 0); Put(_map[i], at[i]); }
            Put(_rotation, rotation);
            _anchorFilled = true;
        }

        private void Pick3(TextBox[] boxes)
        {
            var result = Rhino.Input.RhinoGet.GetPoint("Pick the point to place on the map", false, out var point);
            if (result != Rhino.Commands.Result.Success) return;
            Put(boxes[0], point.X);
            Put(boxes[1], point.Y);
            Put(boxes[2], point.Z);
        }

        private void ReadEarthAnchor()
        {
            var reply = Bridge.Call("earth_anchor");
            if (!reply.Ok) { Actions.Tell(reply.Error); return; }
            if (!reply.Flag("found")) { Actions.Tell("This Rhino file has no Earth anchor (set one with EarthAnchorPoint)."); return; }
            var model = reply.Data.GetProperty("model_point").EnumerateArray().Select(v => v.GetDouble()).ToArray();
            var map = reply.Data.GetProperty("map_point").EnumerateArray().Select(v => v.GetDouble()).ToArray();
            for (var i = 0; i < 3; i++) { Put(_model[i], model[i]); Put(_map[i], map[i]); }
            _twoPoints.Index = 0;
            Put(_rotation, reply.Data.GetProperty("rotation").GetDouble());
        }

        /// <summary>Rhino's 0,0,0 becomes the map's 0,0,0, so that the numbers are the same in both programs; the objects stay where they are on the map.</summary>
        private void UseMapNumbers()
        {
            foreach (var box in _model.Concat(_map)) box.Text = "0";
            _twoPoints.SetSilently(0);
            _rotation.Text = "0";
            _keep.SetSilently(1);
            PlaceModel();
        }

        private void PlaceModel()
        {
            var two = _twoPoints.Index == 1;
            if (!Numbers(_model, out var model) || !Numbers(_map, out var map)) { Actions.Tell("Fill in both points with numbers."); return; }
            double rotation = 0;
            double[]? second = null, secondMap = null;
            if (two)
            {
                if (!Numbers(_model2, out var m2) || !Numbers(_map2, out var g2)) { Actions.Tell("Fill in the second point too."); return; }
                second = m2;
                secondMap = g2;
            }
            else if (!Number(_rotation, out rotation)) { Actions.Tell("Type the turn in degrees (0 for none)."); return; }
            var request = new
            {
                model_point = model, map_point = map, rotation, second_model = second, second_map = secondMap,
                keep = _keep.Index == 0 ? "model" : "map",
            };
            var preview = Bridge.Call("anchor_preview", new { request });
            if (!preview.Ok) { Actions.Tell(preview.Error); return; }
            if (!Actions.Ask(preview.Text("text") + "\n\nContinue?", true)) return;
            if (Actions.Run("anchor_apply", new { request })) { _anchorFilled = false; FillAnchor(); }
        }

        private void Arcify()
        {
            if (!Number(_arcTolerance, out var millimetres) || millimetres <= 0) { Actions.Tell("Type the largest deviation in millimetres."); return; }
            var tolerance = millimetres / 1000.0;
            var preview = Bridge.Call("arcify", new { tolerance, apply = false });
            if (!preview.Ok) { Actions.Tell(preview.Error); return; }
            if (preview.Text("changed") == "0") { Actions.Tell(preview.Text("text")); return; }
            if (!Actions.Ask(preview.Text("text") + "\n\nApply? Undo reverses it.", true)) return;
            var done = Bridge.Call("arcify", new { tolerance, apply = true });
            Actions.Tell(done.Ok ? done.Text("text") : done.Error);
        }

        // -- Layers --------------------------------------------------------------------
        private void RefreshLayers()
        {
            var reply = Bridge.Call("layers");
            if (!reply.Ok) { _layers.Text = reply.Error; return; }
            _layerRows = reply.Data.GetProperty("layers").EnumerateArray().Select(r => r.Clone()).ToList();
            _layerList.SetItems(_layerRows.Select(l =>
                $"{Reply.TextOf(l, "rhinoPath")}  ↔  {Reply.TextOf(l, "table")} ({Reply.TextOf(l, "family")}, " +
                $"{Reply.TextOf(l, "count")})"));
            if (!reply.Data.TryGetProperty("crs", out _)) { _layers.Text = "No link is open."; return; }
            _layers.Text = $"CRS {Short(reply.Text("crs"))}, units {reply.Text("units")}, display {reply.Text("display")} " +
                           $"({reply.Text("quality")})";
            var wasUpdating = _updating;
            _updating = true;
            _autoSave.SetSilently(reply.Flag("autoSave") ? 1 : 0);
            _downsample.SetSilently(reply.Flag("downsamplePictures") ? 1 : 0);
            _accuracy.Text = reply.Data.GetProperty("curveAccuracy").GetDouble().ToString("0.###", Inv);
            _updating = wasUpdating;
        }

        private JsonElement? SelectedLayer(bool complain)
        {
            var index = _layerList.SelectedIndex;
            if (index >= 0 && index < _layerRows.Count) return _layerRows[index];
            if (complain) Actions.Tell("Select a linked layer first.");
            return null;
        }

        private void LayerChange(string command, Func<JsonElement, object> arguments)
        {
            var row = SelectedLayer(true);
            if (row == null) return;
            Actions.Run(command, arguments(row.Value));
            RefreshLayers();
        }

        // -- Review ----------------------------------------------------------------------
        private void Resolve(string choice)
        {
            var rows = _conflicts.SelectedRows;
            if (rows.Count == 0) { Actions.Tell("Select a conflict first."); return; }
            var items = rows.Where(i => i < _conflicts.Items.Count).Select(i => new { index = i, text = _conflicts.Items[i] }).ToArray();
            if (items.Length > 1 && !Actions.Ask($"Apply this choice to {items.Length} conflicts?", true)) return;
            Actions.Run("resolve_many", new { items, choice });
        }

        // -- test hooks: automated tests drive the panel through these --------------------
        /// <summary>The text of every button on every tab.</summary>
        public string[] ProbeButtons() => _pages.SelectMany(Walk).OfType<FlatBtn>().Select(b => b.Text).Distinct().ToArray();

        /// <summary>Shows a tab, as a click on it would.</summary>
        public void ProbeTab(int index) => ShowPage(index);

        private static IEnumerable<Control> Walk(Control control)
        {
            yield return control;
            var children = new List<Control>();
            if (control is Panel panel && panel.Content != null) children.Add(panel.Content);
            else if (control is StackLayout stack) children.AddRange(stack.Items.Where(i => i.Control != null).Select(i => i.Control));
            else if (control is Container container) children.AddRange(container.Controls);
            foreach (var child in children)
                foreach (var found in Walk(child))
                    yield return found;
        }

        // -- helpers -------------------------------------------------------------------
        private static void Guard(Action action)
        {
            try { action(); }
            catch (Exception error) { RhinoApp.WriteLine("QGIS Link: " + error.Message); }
        }

        private static FlatBtn Button(string text, Action action)
        {
            var button = new FlatBtn(text);
            button.Click += (s, e) => Guard(action);
            return button;
        }

        private void Needs(params Control[] controls) => _needsLink.AddRange(controls);

        private static Control Card(Control content) => new Panel { Content = content, BackgroundColor = Skin.Card, Padding = new Padding(8) };

        private static Control Group(params Control[] items)
        {
            var stack = new StackLayout { Orientation = Orientation.Vertical, Spacing = 4, HorizontalContentAlignment = HorizontalAlignment.Stretch };
            foreach (var item in items) stack.Items.Add(item);
            return stack;
        }

        private static Control PageOf(params Control[] items)
        {
            var layout = new DynamicLayout { Padding = new Padding(2, 0, 6, 12), Spacing = new Size(4, 4) };
            foreach (var item in items) layout.AddRow(item);
            layout.Add(null);
            return layout;
        }

        private static Control Points(string label, TextBox[] boxes, Control? button = null)
        {
            var title = new Label { Text = label, Font = Skin.Body, TextColor = Skin.Muted };
            var row = Skin.Side(boxes.Cast<Control>().ToArray());
            return button == null ? Group(title, row) : Group(title, row, button);
        }

        private static TextBox[] Triple() => new[] { Skin.Input("X / East"), Skin.Input("Y / North"), Skin.Input("Z / Height") };

        private static void Dot(Label label, string text, Color colour)
        {
            label.Text = text;
            label.TextColor = colour;
        }

        private static void Put(TextBox box, double value) => box.Text = value.ToString("0.######", Inv);

        private static bool Number(TextBox box, out double value) =>
            double.TryParse(box.Text.Trim().Replace(',', '.'), NumberStyles.Float, Inv, out value);

        private static bool Numbers(TextBox[] boxes, out double[] values)
        {
            values = new double[boxes.Length];
            for (var i = 0; i < boxes.Length; i++)
                if (!Number(boxes[i], out values[i])) return false;
            return true;
        }

        private static string Short(string text) => text.Length > 40 ? text.Substring(0, 40) + "…" : text;
    }
}
