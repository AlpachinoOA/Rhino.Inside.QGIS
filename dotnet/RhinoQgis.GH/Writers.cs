using System;
using System.Collections.Generic;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Windows.Forms;
using GH_IO.Serialization;
using Grasshopper.Kernel;
using Grasshopper.Kernel.Data;
using Grasshopper.Kernel.Types;

namespace RhinoQgis.GH
{
    // Writing rules (docs/09-GRASSHOPPER.md): preview unless Apply is true; never write during
    // a solution; unchanged inputs are applied once; nothing is committed except by Commit.

    public abstract class WritingComponent : QgisComponent
    {
        /// <summary>Hash of the inputs that were last applied. Unchanged inputs are not applied
        /// again, so reopening a definition cannot overwrite edits made since.</summary>
        protected string Attempted = "";
        private JsonElement? _lastResult;
        private bool _scheduled;

        private const string HowWritingWorks =
            "\n\nApply writes into QGIS as an ordinary, undoable edit that is not yet saved in the file. "
            + "To save: right-click and tick 'Save after writing', use 'Save QGIS Edits', or switch on "
            + "auto-save in the link.";
        private bool _saveAfter;

        protected WritingComponent(string name, string nickname, string description, string panel)
            : base(name, nickname, description + HowWritingWorks, panel) { }

        public override bool AppendMenuItems(System.Windows.Forms.ToolStripDropDown menu)
        {
            var shown = base.AppendMenuItems(menu);
            Menu_AppendSeparator(menu);
            Menu_AppendItem(menu, "Save after writing", (s, e) =>
            {
                _saveAfter = !_saveAfter;
                Attempted = "";
                ExpireSolution(true);
            }, true, _saveAfter);
            return shown;
        }

        protected static string Hash(object arguments)
        {
            using var sha = SHA256.Create();
            return Convert.ToBase64String(sha.ComputeHash(Encoding.UTF8.GetBytes(JsonSerializer.Serialize(arguments))));
        }

        /// <summary>Previews now. When asked and needed, applies after this solution has finished
        /// and solves once more to show the outcome.</summary>
        protected JsonElement? Run(string inputs, bool apply, Func<bool, object> arguments, string call,
            Func<JsonElement, int> changes, Action<JsonElement>? applied = null)
        {
            if (!TryCall(call, arguments(false), out var preview)) return null;
            var pending = changes(preview);
            ShowProblems(preview);
            var hasProblems = preview.TryGetProperty("problems", out var found) && found.GetArrayLength() > 0;

            if (!apply)
            {
                _lastResult = null;
                Attempted = "";  // switching Apply off and on again is a new request
                Message = pending > 0 ? $"preview: {pending}" : "preview";
                return preview;
            }
            if (inputs == Attempted)
            {
                if (_lastResult.HasValue) ShowProblems(_lastResult.Value);
                if (pending > 0 && !hasProblems)
                    AddRuntimeMessage(GH_RuntimeMessageLevel.Warning,
                        "QGIS differs from what was applied (changed elsewhere?). Use 'Apply again' in the menu.");
                Message = pending > 0 ? $"differs: {pending}" : "applied";
                return preview;
            }
            if (pending == 0 || hasProblems)
            {
                Message = hasProblems ? "blocked" : "applied";
                if (!hasProblems) Attempted = inputs;
                return preview;
            }
            var document = OnPingDocument();
            if (document != null && !_scheduled)
            {
                _scheduled = true;
                var automatic = QueryFeatures.AutomaticSolution;
                document.ScheduleSolution(20, _ =>
                {
                    _scheduled = false;
                    Automatic = automatic;
                    // a failed attempt is remembered too: it must not repeat by itself
                    Attempted = inputs;
                    var reply = Bridge.Call("gh", new { call, args = arguments(true) });
                    if (reply.Ok)
                    {
                        _lastResult = reply.Data.GetProperty("result").Clone();
                        applied?.Invoke(_lastResult.Value);
                        if (_saveAfter)
                        {
                            var saved = Bridge.Call("gh", new { call = "commit", args = new { } });
                            var failures = saved.Ok
                                ? Strings(saved.Data.GetProperty("result").GetProperty("problems"))
                                : new List<string> { saved.Error };
                            if (failures.Count > 0)
                                _lastResult = JsonSerializer.SerializeToElement(new { problems = failures });
                        }
                    }
                    else _lastResult = JsonSerializer.SerializeToElement(new { problems = new[] { reply.Error } });
                    Automatic = false;
                    ExpireSolution(false);
                });
            }
            Message = "applying";
            return preview;
        }

        protected bool Automatic { get; private set; }

        protected void ApplyAgain()
        {
            Attempted = "";
            ExpireSolution(true);
        }

        public override bool Write(GH_IWriter writer)
        {
            writer.SetString("rq_attempted", Attempted);
            writer.SetBoolean("rq_save_after", _saveAfter);
            return base.Write(writer);
        }

        public override bool Read(GH_IReader reader)
        {
            if (reader.ItemExists("rq_attempted")) Attempted = reader.GetString("rq_attempted");
            if (reader.ItemExists("rq_save_after")) _saveAfter = reader.GetBoolean("rq_save_after");
            return base.Read(reader);
        }
    }

    public class AddFeatures : WritingComponent
    {
        private string _state = "";
        private string _owner = "";
        private string _mode = "update";
        private bool _allowLargeDelete;

        public AddFeatures() : base("Add Features", "Add",
            "Creates and updates features in a linked layer. Tracked: solving again updates the same features.",
            "Features") { }
        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b09");

        protected override void RegisterInputParams(GH_InputParamManager inputs)
        {
            inputs.AddTextParameter("Layer", "L", "Linked layer name.", GH_ParamAccess.item);
            inputs.AddGeometryParameter("Geometry", "G", "One feature per item.", GH_ParamAccess.list);
            inputs.AddTextParameter("Keys", "K", "Attribute keys.", GH_ParamAccess.list);
            inputs.AddTextParameter("Values", "V", "One branch per feature, matching Keys. One branch applies to all.",
                GH_ParamAccess.tree);
            inputs.AddTextParameter("Track", "T", "Optional stable key per item, so reordering keeps features.",
                GH_ParamAccess.list);
            inputs.AddBooleanParameter("Apply", "A", "False previews only.", GH_ParamAccess.item, false);
            for (var index = 2; index <= 4; index++) inputs[index].Optional = true;
            inputs[1].Optional = true;
        }

        protected override void RegisterOutputParams(GH_OutputParamManager outputs)
        {
            outputs.AddTextParameter("Features", "F", "Feature IDs, aligned with Geometry.", GH_ParamAccess.list);
            outputs.AddTextParameter("Report", "R", "What is or would be changed.", GH_ParamAccess.item);
        }

        protected override void SolveInstance(IGH_DataAccess data)
        {
            var layer = "";
            var apply = false;
            var geometry = new List<IGH_GeometricGoo>();
            if (!data.GetData(0, ref layer)) return;
            data.GetDataList(1, geometry);
            var keys = InputList(data, 2);
            data.GetDataTree(3, out GH_Structure<GH_String> values);
            var track = InputList(data, 4);
            data.GetData(5, ref apply);

            // a copied component gets a new instance id and must not take over the original's features
            if (_owner != InstanceGuid.ToString())
            {
                if (_owner.Length > 0) { _state = ""; Attempted = ""; }
                _owner = InstanceGuid.ToString();
            }
            if (track.Count > 0 && track.Count != geometry.Count)
            {
                AddRuntimeMessage(GH_RuntimeMessageLevel.Error, "Track needs one key per geometry.");
                return;
            }
            var items = new List<object>();
            for (var index = 0; index < geometry.Count; index++)
            {
                var shape = geometry[index] == null ? null : GH_Convert.ToGeometryBase(geometry[index]);
                if (shape == null)
                {
                    AddRuntimeMessage(GH_RuntimeMessageLevel.Error, $"Geometry {index} is empty or not supported.");
                    return;
                }
                var attributes = new SortedDictionary<string, string?>(StringComparer.Ordinal);
                if (keys.Count > 0 && values.PathCount > 0)
                {
                    var branch = values.Branches[values.PathCount == 1 ? 0 : Math.Min(index, values.PathCount - 1)];
                    if (branch.Count != keys.Count || (values.PathCount != 1 && values.PathCount != geometry.Count))
                    {
                        AddRuntimeMessage(GH_RuntimeMessageLevel.Error,
                            "Values needs one value per key, in one branch or one branch per geometry.");
                        return;
                    }
                    for (var k = 0; k < keys.Count; k++) attributes[keys[k]] = branch[k]?.Value;
                }
                items.Add(new
                {
                    slot = track.Count > 0 ? "k:" + track[index] : "i:" + index,
                    geometry = new[] { Wire.Encode(shape) },
                    attributes,
                });
            }
            var inputs = Hash(new { layer, items, _mode });
            var component = InstanceGuid.ToString();
            object? saved = _state.Length > 0 ? JsonDocument.Parse(_state).RootElement : (object?)null;

            var result = Run(inputs, apply, doApply => new
            {
                component, table = layer, items, state = saved, mode = _mode, apply = doApply,
                allow_large_delete = _allowLargeDelete, auto = Automatic,
            }, "write", r => r.GetProperty("changes").GetInt32(), outcome =>
            {
                if (outcome.GetProperty("applied").GetBoolean()) _state = outcome.GetProperty("state").GetRawText();
                _allowLargeDelete = false;
            });
            if (result == null) return;
            var counts = result.Value.GetProperty("counts");
            data.SetDataList(0, Strings(result.Value.GetProperty("ids")));
            data.SetData(1, $"create {counts.GetProperty("create")}, update {counts.GetProperty("update")}, " +
                            $"delete {counts.GetProperty("delete")}, unchanged {counts.GetProperty("unchanged")}");
        }

        private List<string> TrackedIds()
        {
            if (_state.Length == 0) return new List<string>();
            var state = JsonDocument.Parse(_state).RootElement;
            return state.TryGetProperty("slots", out var slots)
                ? slots.EnumerateObject().Select(p => p.Value.GetString()!).ToList()
                : new List<string>();
        }

        protected override void AppendAdditionalComponentMenuItems(ToolStripDropDown menu)
        {
            foreach (var (mode, label) in new[] { ("update", "Tracking: Update"), ("replace", "Tracking: Replace"),
                                                  ("disabled", "Tracking: Disabled (may duplicate)") })
                Menu_AppendItem(menu, label, (s, e) => { _mode = mode; ExpireSolution(true); }, true, _mode == mode);
            Menu_AppendSeparator(menu);
            Menu_AppendItem(menu, "Apply again", (s, e) => ApplyAgain());
            Menu_AppendItem(menu, "Highlight tracked features",
                (s, e) => Bridge.Call("gh", new { call = "select", args = new { uuids = TrackedIds(), zoom = true } }));
            Menu_AppendItem(menu, "Release tracked features (keep them)", (s, e) => Release());
            Menu_AppendItem(menu, "Delete tracked features", (s, e) =>
            {
                Bridge.Call("gh", new { call = "delete", args = new { uuids = TrackedIds(), apply = true, allow_large_delete = true } });
                Release();
            });
            Menu_AppendItem(menu, "Allow one large deletion", (s, e) => { _allowLargeDelete = true; ApplyAgain(); });
        }

        /// <summary>Stops tracking. The current inputs stay "applied", so nothing is recreated by itself.</summary>
        internal void Release()
        {
            _state = "";
            ExpireSolution(true);
        }

        public override bool Write(GH_IWriter writer)
        {
            writer.SetString("rq_state", _state);
            writer.SetString("rq_owner", _owner);
            writer.SetString("rq_mode", _mode);
            return base.Write(writer);
        }

        public override bool Read(GH_IReader reader)
        {
            if (reader.ItemExists("rq_state")) _state = reader.GetString("rq_state");
            if (reader.ItemExists("rq_owner")) _owner = reader.GetString("rq_owner");
            if (reader.ItemExists("rq_mode")) _mode = reader.GetString("rq_mode");
            return base.Read(reader);
        }
    }

    public class DeleteFeatures : WritingComponent
    {
        private bool _allowLargeDelete;

        public DeleteFeatures() : base("Delete Features", "Delete", "Deletes features in the QGIS edit buffer.", "Features") { }
        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b0a");

        protected override void RegisterInputParams(GH_InputParamManager inputs)
        {
            inputs.AddTextParameter("Features", "F", "Feature IDs.", GH_ParamAccess.list);
            inputs.AddBooleanParameter("Apply", "A", "False previews only.", GH_ParamAccess.item, false);
        }

        protected override void RegisterOutputParams(GH_OutputParamManager outputs) =>
            outputs.AddIntegerParameter("Count", "N", "Features that would be, or are still to be, deleted.", GH_ParamAccess.item);

        protected override void SolveInstance(IGH_DataAccess data)
        {
            var ids = InputList(data, 0);
            var apply = false;
            data.GetData(1, ref apply);
            var result = Run(Hash(ids), apply,
                doApply => new { uuids = ids, apply = doApply, allow_large_delete = _allowLargeDelete },
                "delete", r => r.GetProperty("count").GetInt32(), _ => _allowLargeDelete = false);
            if (result != null) data.SetData(0, result.Value.GetProperty("count").GetInt32());
        }

        protected override void AppendAdditionalComponentMenuItems(ToolStripDropDown menu)
        {
            Menu_AppendItem(menu, "Apply again", (s, e) => ApplyAgain());
            Menu_AppendItem(menu, "Allow one large deletion", (s, e) => { _allowLargeDelete = true; ApplyAgain(); });
        }
    }

    public class SetAttribute : WritingComponent
    {
        public SetAttribute() : base("Set Attribute", "Set",
            "Reads one key of features and optionally writes it.", "Attributes") { }
        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b0b");

        protected override void RegisterInputParams(GH_InputParamManager inputs)
        {
            inputs.AddTextParameter("Features", "F", "Feature IDs.", GH_ParamAccess.list);
            inputs.AddTextParameter("Key", "K", "Attribute key.", GH_ParamAccess.item);
            inputs.AddTextParameter("Values", "V", "One value, or one per feature. Leave empty to only read.", GH_ParamAccess.list);
            inputs.AddBooleanParameter("Apply", "A", "False previews only.", GH_ParamAccess.item, false);
            inputs[2].Optional = true;
        }

        protected override void RegisterOutputParams(GH_OutputParamManager outputs) =>
            outputs.AddTextParameter("Values", "V", "Current values.", GH_ParamAccess.list);

        protected override void SolveInstance(IGH_DataAccess data)
        {
            var ids = InputList(data, 0);
            var key = "";
            if (!data.GetData(1, ref key)) return;
            var values = InputList(data, 2);
            var apply = false;
            data.GetData(3, ref apply);
            var result = Run(Hash(new { ids, key, values }), apply && values.Count > 0,
                doApply => new { uuids = ids, key, values, apply = doApply },
                "set_attribute", r => r.GetProperty("changes").GetInt32());
            if (result != null) data.SetDataList(0, Strings(result.Value.GetProperty("values")));
        }

        protected override void AppendAdditionalComponentMenuItems(ToolStripDropDown menu) =>
            Menu_AppendItem(menu, "Apply again", (s, e) => ApplyAgain());
    }

    public class DefineAttribute : WritingComponent
    {
        public DefineAttribute() : base("Define Attribute", "Define",
            "Adds a typed key to the attribute list. Saves the layer's new field at once, so the layer must have no unsaved edits.",
            "Attributes") { }
        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b0c");

        protected override void RegisterInputParams(GH_InputParamManager inputs)
        {
            inputs.AddTextParameter("Layer", "L", "Linked layer name.", GH_ParamAccess.item);
            inputs.AddTextParameter("Key", "K", "Attribute key.", GH_ParamAccess.item);
            inputs.AddTextParameter("Type", "T", "text, integer, int64, real, bool, date, datetime or json.", GH_ParamAccess.item, "text");
            inputs.AddBooleanParameter("Apply", "A", "False previews only.", GH_ParamAccess.item, false);
        }

        protected override void RegisterOutputParams(GH_OutputParamManager outputs) =>
            outputs.AddBooleanParameter("Defined", "D", "Whether the key is in the list.", GH_ParamAccess.item);

        protected override void SolveInstance(IGH_DataAccess data)
        {
            string layer = "", key = "", type = "text";
            if (!data.GetData(0, ref layer) || !data.GetData(1, ref key)) return;
            data.GetData(2, ref type);
            var apply = false;
            data.GetData(3, ref apply);
            var result = Run(Hash(new { layer, key, type }), apply,
                doApply => new { table = layer, key, type, apply = doApply },
                "define_attribute", r => r.GetProperty("exists").GetBoolean() ? 0 : 1);
            if (result != null) data.SetData(0, result.Value.GetProperty("exists").GetBoolean());
        }
    }

    /// <summary>Acts only when its input changes from false to true.</summary>
    public abstract class TriggeredComponent : QgisComponent
    {
        private bool _was = true;  // a definition saved with true must not act when opened
        private string _report = "";

        protected TriggeredComponent(string name, string nickname, string description, string panel)
            : base(name, nickname, description, panel) { }

        protected void Trigger(IGH_DataAccess data, int input, int output, Func<object> arguments, string call,
            Func<JsonElement, string> describe)
        {
            var run = false;
            data.GetData(input, ref run);
            var rising = run && !_was;
            _was = run;
            var document = OnPingDocument();
            if (rising && document != null)
            {
                var captured = arguments();
                document.ScheduleSolution(20, _ =>
                {
                    var reply = Bridge.Call("gh", new { call, args = captured });
                    _report = reply.Ok ? describe(reply.Data.GetProperty("result")) : reply.Error;
                    ExpireSolution(false);
                });
            }
            data.SetData(output, _report);
        }
    }

    public class Commit : TriggeredComponent
    {
        public Commit() : base("Save QGIS Edits", "Save",
            "Saves into the link file everything waiting in QGIS's edit buffers of the linked layers, like "
            + "'Save layer edits' in QGIS. Components that write have Apply: that puts changes into QGIS; this "
            + "keeps them. Not needed when auto-save is on or a writer has 'Save after writing' ticked.", "Sync") { }
        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b0d");

        protected override void RegisterInputParams(GH_InputParamManager inputs) =>
            inputs.AddBooleanParameter("Run", "R", "Saves when this turns from false to true (use a Button).", GH_ParamAccess.item, false);

        protected override void RegisterOutputParams(GH_OutputParamManager outputs) =>
            outputs.AddTextParameter("Report", "R", "Outcome of the last save.", GH_ParamAccess.item);

        protected override void SolveInstance(IGH_DataAccess data) =>
            Trigger(data, 0, 0, () => new { }, "commit", result =>
            {
                var problems = Strings(result.GetProperty("problems"));
                return problems.Count == 0 ? "saved" : string.Join("; ", problems);
            });
    }

    public class SelectFeatures : TriggeredComponent
    {
        public SelectFeatures() : base("Select in QGIS", "Select", "Selects features in QGIS. Changes no data.", "Features") { }
        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b0e");

        protected override void RegisterInputParams(GH_InputParamManager inputs)
        {
            inputs.AddTextParameter("Features", "F", "Feature IDs.", GH_ParamAccess.list);
            inputs.AddBooleanParameter("Zoom", "Z", "Also zoom the map.", GH_ParamAccess.item, false);
            inputs.AddBooleanParameter("Run", "R", "Acts when this turns from false to true.", GH_ParamAccess.item, false);
        }

        protected override void RegisterOutputParams(GH_OutputParamManager outputs) =>
            outputs.AddTextParameter("Report", "R", "Outcome.", GH_ParamAccess.item);

        protected override void SolveInstance(IGH_DataAccess data)
        {
            var ids = InputList(data, 0);
            var zoom = false;
            data.GetData(1, ref zoom);
            Trigger(data, 2, 0, () => new { uuids = ids, zoom }, "select",
                result => $"selected {result.GetProperty("count")}");
        }
    }
}
