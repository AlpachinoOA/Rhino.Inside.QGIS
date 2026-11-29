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
    /// Tabs: Sync, Place (anchor and arcs), Object, Keys (attribute list), Layers, Review
    /// (conflicts and issues).</summary>
    [Guid("6b1f0a6e-2b3d-4d0e-9a6c-0f7a4c9b51d2")]
    public class RqPanel : Panel
    {
        private static readonly CultureInfo Inv = CultureInfo.InvariantCulture;
        private const int SyncTab = 0, PlaceTab = 1, ObjectTab = 2, KeysTab = 3, LayersTab = 4, ReviewTab = 5;
        private const int AutomaticSelectionLimit = 200;

        private readonly NavBar _nav = new NavBar("Sync", "Place", "Object", "Keys", "Layers", "Review");
        private readonly Panel _host = new Panel { BackgroundColor = Skin.Bg };
        private readonly Control[] _pages;
        private Control? _current;
        private readonly List<Control> _needsLink = new List<Control>();

        // header and Sync
        private readonly Label _title = new Label { Text = "QGIS LINK", Font = Skin.Title, TextColor = Colors.White };
        private readonly Label _linkName = Skin.Note();
        private readonly Label _rhino = new Label { Font = Skin.Small };
        private readonly Label _link = new Label { Font = Skin.Small };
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
        private readonly Seg _twoPoints = new Seg("Type the turn", "Two points");
        private readonly Seg _keep = new Seg("Move on map", "Move model");
        private Control _secondGroup = null!, _turnRow = null!;
        private bool _anchorFilled;
        private readonly TextBox _arcTolerance = Skin.Input("mm");

        // Object
        private readonly Label _objectInfo = Skin.Value("Select objects in Rhino.");
        private readonly RunList _values = new RunList(170);
        private readonly TextBox _key = Skin.Input("key"), _value = Skin.Input("value");
        private readonly List<(string Key, string Value, bool Varies)> _selected = new List<(string, string, bool)>();
        private bool _selectionDirty = true;

        // Keys
        private readonly RunList _attributes = new RunList(190) { Multi = false };
        private readonly Label _attributeInfo = Skin.Note();
        private readonly TextBox _newName = Skin.Input("key name");
        private readonly Pick _types = new Pick(), _layerChoice = new Pick(), _properties = new Pick();
        private readonly Pick _keyDirection = new Pick("Both ways", "Rhino to QGIS", "QGIS to Rhino", "Not synced");
        private static readonly string[] KeyDirections = { "both", "to_qgis", "to_rhino", "ignore" };
        private readonly Pick _mergeInto = new Pick();
        private readonly Seg _mergeWinner = new Seg("Keep target's", "Keep this one's");
        private readonly TextBox _alias = Skin.Input("alias"), _unit = Skin.Input("unit"),
            _default = Skin.Input("default"), _allowed = Skin.Input("permitted values, separated by ;");
        private readonly Seg _required = new Seg("Optional", "Required");
        private List<JsonElement> _rows = new List<JsonElement>();
        private List<JsonElement> _mergeRows = new List<JsonElement>();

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
        private List<JsonElement> _layerRows = new List<JsonElement>();

        // Review
        private readonly RunList _conflicts = new RunList(120) { Multi = true };
        private readonly RunList _issues = new RunList(150);
        private readonly Label _issueDetail = Skin.Value();
        private List<JsonElement> _issueRows = new List<JsonElement>();

        private readonly UITimer _timer = new UITimer { Interval = 0.7 };
        private string _shownState = "";
        private bool _updating;

        public RqPanel(uint documentSerialNumber)
        {
            BackgroundColor = Skin.Bg;
            MinimumSize = new Size(330, 460);
            _pages = new[] { SyncPage(), PlacePage(), ObjectPage(), KeysPage(), LayersPage(), ReviewPage() };
            _nav.Changed += (s, e) => Guard(() => ShowPage(_nav.Index));
            var header = new TableLayout
            {
                Spacing = new Size(6, 0),
                Rows = { new TableRow(new TableCell(_title, true), new TableCell(_linkName, false)) },
            };
            var status = new StackLayout
            {
                Orientation = Orientation.Vertical, Spacing = 1, Items = { _rhino, _link },
            };
            var root = new DynamicLayout { Padding = new Padding(10, 8, 10, 6), Spacing = new Size(4, 6) };
            root.AddRow(header);
            root.AddRow(status);
            root.AddRow(_nav);
            root.Add(_host, yscale: true);
            Content = root;
            ShowPage(SyncTab);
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
            var push = Button("Push from QGIS", () => Actions.Transfer("push"));
            var pull = Button("Pull to QGIS", () => Actions.Transfer("pull"));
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
                Skin.Field("Direction", _direction),
                Skin.Field("Mirror selection", _selectionSync),
                Skin.Header("By hand"), preview, Skin.Side(push, pull), fields,
                Card(_summary), _useFile,
                Skin.Header("Link file"),
                Skin.Side(Button("Open link…", Actions.OpenLink), close),
                Skin.Side(Button("Show QGIS", () => Actions.Run("show_qgis")), history));
        }

        private Control PlacePage()
        {
            _keep.SetSilently(0);
            _twoPoints.Changed += (s, e) =>
            {
                _secondGroup.Visible = _twoPoints.Index == 1;
                _turnRow.Visible = _twoPoints.Index == 0;
            };
            _turnRow = Skin.Field("Turn (counter-clockwise)", _rotation);
            _secondGroup = Group(Skin.Note("A second point works out the turn."),
                Points("Second point in Rhino", _model2, Button("Pick in Rhino", () => Pick3(_model2))),
                Points("…belongs at (map)", _map2));
            _secondGroup.Visible = false;
            var earth = Button("From Rhino's Earth anchor", ReadEarthAnchor);
            var apply = new FlatBtn("Preview and place…", true);
            apply.Click += (s, e) => Guard(PlaceModel);
            var arcify = Button("Arcify selected polylines…", Arcify);
            _arcTolerance.Text = "10";
            Needs(earth, apply, arcify);
            return PageOf(
                Skin.Header("Place the model on the map"),
                Skin.Note("Pick a point you know, for example a corner at ground level, and enter where it really is. " +
                          "The model may be drawn anywhere."),
                _anchorNow,
                Points("Point in Rhino", _model, Button("Pick in Rhino", () => Pick3(_model))),
                Points("…belongs at (east, north, height)", _map),
                Skin.Field("Rotation from", _twoPoints), _turnRow, _secondGroup,
                Skin.Field("Linked objects", _keep,
                    "Move on map: the Rhino model stays as drawn. Move model: map positions stay."),
                earth, apply,
                Skin.Header("Arcs"),
                Skin.Note("Turns segmented polylines back into true arcs. Corners stay corners."),
                Skin.Field("Largest deviation (mm)", _arcTolerance), arcify);
        }

        private Control ObjectPage()
        {
            _readAgain = Button("Read this large selection", RefreshSelection);
            _readAgain.Visible = false;
            _values.SelectionChanged += (s, e) =>
            {
                var index = _values.SelectedIndex;
                if (index < 0 || index >= _selected.Count) return;
                _key.Text = _selected[index].Key;
                _value.Text = _selected[index].Varies ? "" : _selected[index].Value;
            };
            var set = Button("Set on selection", () => SetValue(_value.Text));
            var remove = Button("Remove", () => SetValue(null));
            var select = Button("Select in QGIS", () => Actions.Run("select_in_qgis", new { zoom = false }));
            var zoom = Button("Zoom in QGIS", () => Actions.Run("select_in_qgis", new { zoom = true }));
            return PageOf(
                Skin.Header("Selected objects"), _objectInfo, _values,
                Skin.Side(_key, _value), Skin.Side(set, remove),
                _readAgain,
                Skin.Header("In QGIS"), Skin.Side(select, zoom));
        }

        private Control KeysPage()
        {
            _attributes.SelectionChanged += (s, e) => Guard(ShowAttribute);
            var refresh = Button("Refresh list", RefreshAttributes);
            var approve = Button("Approve", () => Change("approve", null));
            var all = Button("Approve all", ApproveAll);
            var rename = Button("Rename", () => Change("rename", row => new { attr_id = Id(row), new_key = _newName.Text }));
            var delete = Button("Delete…", () => Change("delete", row => new { attr_id = Id(row), keep_data = false }));
            var retype = Button("Change type", () => Change("retype", row => new { attr_id = Id(row), type = _types.Selected }));
            var direction = Button("Set direction", () => Change("direction", row =>
                new { attr_id = Id(row), direction = KeyDirections[_keyDirection.Index] }));
            var merge = Button("Merge into", Merge);
            var settings = Button("Save settings", () => Change("settings", row => new
            {
                attr_id = Id(row), alias = _alias.Text.Trim(), unit = _unit.Text.Trim(),
                required = _required.Index == 1, @default = _default.Text,
                allowed = string.Join("\n", _allowed.Text.Split(';').Select(v => v.Trim()).Where(v => v.Length > 0)),
            }));
            var add = Button("Add key", AddKey);
            var property = Button("Show property", () =>
            {
                if (_layerChoice.Selected.Length == 0) { Actions.Tell("Refresh the list first."); return; }
                Apply("add_property", new { table = _layerChoice.Selected, name = _properties.Selected });
            });
            Needs(refresh, approve, all, rename, delete, retype, direction, merge, settings, add, property);
            return PageOf(
                Skin.Header("Attribute list"), refresh, _attributes, _attributeInfo,
                Skin.Side(approve, all, delete),
                Skin.Header("Selected key"),
                Skin.Side(_newName, rename), Skin.Side(_types, retype), Skin.Side(_keyDirection, direction),
                Skin.Side(_mergeInto, merge), Skin.Field("When both have a value", _mergeWinner),
                Skin.Header("Settings of the selected key"),
                Skin.Side(_alias, _unit), _required, _default, _allowed, settings,
                Skin.Header("Add to a layer"),
                Skin.Field("Layer", _layerChoice),
                Skin.Side(Skin.Note("New key: type its name above"), add),
                Skin.Side(_properties, property),
                Skin.Header("Export"),
                Skin.Side(Button("List…", () => Export(false)), Button("Values…", () => Export(true))));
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
            var import = Button("Import shapefile\u2026", ImportShapefile);
            Needs(refresh, import, _layerDirection, _autoSave, move, unlink, add, accuracy);
            return PageOf(
                Skin.Header("Linked layers"), _layers, _layerList, refresh, import,
                Skin.Field("Direction", _layerDirection),
                Skin.Header("Change the link"),
                _layerPath, Skin.Side(move, unlink), Skin.Side(_newFamily, add),
                Skin.Header("Display and saving"),
                Skin.Field("Curve accuracy (mm)", Skin.Side(_accuracy, accuracy),
                    "How far the QGIS copy of a NURBS curve may stray from the true curve."),
                Skin.Field("Auto-save in QGIS", _autoSave, "Your own unsaved edits are never saved for you."));
        }

        private Control ReviewPage()
        {
            _issues.SelectionChanged += (s, e) =>
            {
                var index = _issues.SelectedIndex;
                _issueDetail.Text = index >= 0 && index < _issueRows.Count
                    ? $"{Reply.TextOf(_issueRows[index], "message")}\n{Reply.TextOf(_issueRows[index], "action")}" : "";
            };
            return PageOf(
                Skin.Header("Conflicts"),
                Skin.Note("Neither side changes until you choose. Ctrl-click selects several."),
                _conflicts,
                Button("Find conflicts", () => Actions.Run("find_conflicts")),
                Skin.Side(Button("Use QGIS", () => Resolve("qgis")), Button("Use Rhino", () => Resolve("rhino")),
                    Button("Keep both", () => Resolve("both"))),
                Skin.Header("Issues"), _issues, Card(_issueDetail),
                Skin.Side(Button("Clear", () => Actions.Run("clear_issues")),
                    Button("Export diagnostics…", Actions.ExportDiagnostics)));
        }

        // -- state ------------------------------------------------------------------
        private void Tick()
        {
            RefreshState();
            if (_selectionDirty && _nav.Index == ObjectTab && Visible)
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
            var reply = Bridge.Call("state");
            var raw = reply.Data.GetRawText();
            if (raw == _shownState) return;
            _shownState = raw;
            _updating = true;
            try
            {
                if (!reply.Ok)
                {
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
            using var dialog = new OpenFileDialog { Title = "Import a shapefile into the link" };
            dialog.Filters.Add(new FileFilter("Shapefile", ".shp"));
            if (dialog.ShowDialog(Rhino.UI.RhinoEtoApp.MainWindow) != DialogResult.Ok) return;
            var reply = Bridge.Call("import_shapefile", new { path = dialog.FileName });
            Actions.Tell(reply.Ok ? Reply.TextOf(reply.Data, "report") : reply.Error);
            RefreshLayers();
        }

        private void ShowPage(int index)
        {
            _nav.Index = index;
            _current = _pages[index];
            _host.Content = new Scrollable { Content = _current, Border = BorderType.None, BackgroundColor = Skin.Bg, ExpandContentWidth = true };
            ResizePage();
            if (!Bridge.Connected) return;
            if (index == PlaceTab && !_anchorFilled) FillAnchor();
            if (index == KeysTab && _rows.Count == 0 && Linked()) RefreshAttributes();
            if (index == LayersTab && Linked()) RefreshLayers();
            if (index == ObjectTab) _selectionDirty = true;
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

        // -- Object -------------------------------------------------------------------
        private void RefreshSelection()
        {
            var reply = Bridge.Call("selection");
            _selected.Clear();
            if (!reply.Ok) { _objectInfo.Text = reply.Error; _values.SetItems(new string[0]); return; }
            _objectInfo.Text = $"{reply.Text("count")} object(s) selected\n{reply.Text("info")}";
            foreach (var item in reply.Data.GetProperty("values").EnumerateArray())
                _selected.Add((Reply.TextOf(item, "key"), Reply.TextOf(item, "value"), item.GetProperty("varies").GetBoolean()));
            _values.SetItems(_selected.Select(v => $"{v.Key} = {(v.Varies ? "*varies*" : v.Value)}"));
        }

        private void SetValue(string? value)
        {
            if (_key.Text.Length == 0) return;
            if (Actions.Run("set_selection_text", new { key = _key.Text, value })) RefreshSelection();
        }

        // -- Keys ---------------------------------------------------------------------
        private void RefreshAttributes()
        {
            var reply = Bridge.Call("attributes");
            if (!reply.Ok) { Actions.Tell(reply.Error); return; }
            _rows = reply.Data.GetProperty("rows").EnumerateArray().Select(r => r.Clone()).ToList();
            _attributes.SetItems(_rows.Select(row =>
            {
                var status = Reply.TextOf(row, "direction") == "ignore" ? "ignored" : Reply.TextOf(row, "status");
                return $"{Reply.TextOf(row, "label")}  ({Reply.TextOf(row, "table")}, {Reply.TextOf(row, "type")}, " +
                       $"{status}, {Reply.TextOf(row, "count")} obj.)";
            }));
            var layers = Bridge.Call("layers");
            if (layers.Ok)
                _layerChoice.SetOptions(layers.Data.GetProperty("layers").EnumerateArray().Select(l => Reply.TextOf(l, "table")));
        }

        private void ShowAttribute()
        {
            var index = _attributes.SelectedIndex;
            if (index < 0 || index >= _rows.Count) { _attributeInfo.Text = ""; return; }
            var row = _rows[index];
            _attributeInfo.Text = $"Examples: {Reply.TextOf(row, "samples")}\nDistinct {Reply.TextOf(row, "distinct")}, " +
                $"invalid {Reply.TextOf(row, "invalid")}, suggested {Reply.TextOf(row, "suggested")}. {Reply.TextOf(row, "description")}";
            _types.SetSilently(Math.Max(0, _types.Options.ToList().IndexOf(Reply.TextOf(row, "type"))));
            _keyDirection.SetSilently(Math.Max(0, Array.IndexOf(KeyDirections, Reply.TextOf(row, "direction"))));
            _alias.Text = Reply.TextOf(row, "alias");
            _unit.Text = Reply.TextOf(row, "unit");
            _default.Text = Reply.TextOf(row, "default");
            _allowed.Text = Reply.TextOf(row, "allowed").Replace("\n", "; ");
            _required.SetSilently(Reply.TextOf(row, "required").Equals("true", StringComparison.OrdinalIgnoreCase) ? 1 : 0);
            _mergeRows = _rows.Where(r => Reply.TextOf(r, "table") == Reply.TextOf(row, "table") && Id(r) != Id(row)).ToList();
            _mergeInto.SetOptions(_mergeRows.Select(r => Reply.TextOf(r, "label")));
        }

        private static string Id(JsonElement row) => Reply.TextOf(row, "attr_id");

        private void Change(string action, Func<JsonElement, object>? arguments)
        {
            var index = _attributes.SelectedIndex;
            if (index < 0 || index >= _rows.Count) { Actions.Tell("Select an attribute first."); return; }
            var row = _rows[index];
            Apply(action, arguments == null ? new { attr_id = Id(row) } : arguments(row));
        }

        private void Merge()
        {
            var target = _mergeInto.Index;
            if (target < 0 || target >= _mergeRows.Count) { Actions.Tell("Select a key, then the key to merge it into."); return; }
            var into = Id(_mergeRows[target]);
            Change("merge", row => new { attr_id = Id(row), into, winner = _mergeWinner.Index == 0 ? "target" : "source" });
        }

        private void AddKey()
        {
            if (_layerChoice.Selected.Length == 0 || _newName.Text.Length == 0)
            {
                Actions.Tell("Refresh the list, then choose a layer and type a key name.");
                return;
            }
            Apply("add", new { table = _layerChoice.Selected, key = _newName.Text, type = _types.Selected });
        }

        private void Apply(string action, object args)
        {
            var preview = Bridge.Call("attribute_preview", new { action, args });
            if (!preview.Ok) { Actions.Tell(preview.Error); return; }
            if (preview.Flag("blocked")) { Actions.Tell(preview.Text("text")); return; }
            if (!Actions.Ask(preview.Text("text") + "\n\nA backup is made first. Continue?",
                    preview.Flag("destructive"))) return;
            Actions.Run("attribute_apply", new { action, args });
            RefreshAttributes();
        }

        private void ApproveAll()
        {
            if (!Actions.Ask("Approve every pending attribute? New keys become text fields.")) return;
            Actions.Run("approve_all");
            RefreshAttributes();
        }

        private void Export(bool values)
        {
            var path = Actions.AskSavePath("Export CSV", values ? "values.csv" : "attributes.csv", ".csv", "CSV");
            if (path != null) Actions.Run("export", new { path, values });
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
