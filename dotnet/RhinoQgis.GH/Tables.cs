using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json;
using System.Windows.Forms;
using Grasshopper;
using Grasshopper.Kernel;
using Grasshopper.Kernel.Data;
using Grasshopper.Kernel.Types;

namespace RhinoQgis.GH
{
    // Dense attribute lists as columns: no geometry crosses, and after the first read only
    // changed rows do (docs/09-GRASSHOPPER.md, Attribute tables).

    public class AttributeTable : WatchingComponent
    {
        private string _token = "";
        private string _layer = "";
        private List<string> _ids = new List<string>();
        private List<string> _keys = new List<string>();
        private List<string[]> _columns = new List<string[]>();
        private Dictionary<string, int> _rows = new Dictionary<string, int>();
        private bool _truncated;

        protected string LayerName => _layer;
        protected IReadOnlyList<string> Ids => _ids;
        protected IReadOnlyList<string> Keys => _keys;
        protected IReadOnlyList<string[]> Columns => _columns;

        protected AttributeTable(string name, string nickname, string description, string panel)
            : base(name, nickname, description, panel) { }

        public AttributeTable() : base("Attribute Table", "Table",
            "The values of a linked layer, one branch per key. Fast for long attribute lists: only chosen keys, "
            + "no geometry, and after the first read only what changed.", "Attributes") { }
        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b0f");

        protected override void RegisterInputParams(GH_InputParamManager inputs)
        {
            inputs.AddTextParameter("Layer", "L", "Linked layer name.", GH_ParamAccess.item);
            inputs.AddTextParameter("Keys", "K", "Keys to read. Empty reads every synced key.", GH_ParamAccess.list);
            inputs.AddTextParameter("Filter", "Q", "QGIS expression. Empty reads every feature.", GH_ParamAccess.item, "");
            inputs.AddBooleanParameter("Selected", "S", "Only features selected in QGIS.", GH_ParamAccess.item, false);
            inputs.AddIntegerParameter("Limit", "N", "Largest number of features.", GH_ParamAccess.item, 100000);
            inputs[1].Optional = true;
        }

        protected override void RegisterOutputParams(GH_OutputParamManager outputs)
        {
            outputs.AddTextParameter("Features", "F", "Feature IDs, one per row.", GH_ParamAccess.list);
            outputs.AddTextParameter("Keys", "K", "One per column.", GH_ParamAccess.list);
            outputs.AddTextParameter("Values", "V", "Branch {k}: the values of key k, in row order. Empty: no value.",
                GH_ParamAccess.tree);
            outputs.AddTextParameter("Changed", "C", "Feature IDs whose values changed since the last solution.",
                GH_ParamAccess.list);
        }

        protected override void SolveInstance(IGH_DataAccess data)
        {
            string layer = "", filter = "";
            var keys = new List<string>();
            var selected = false;
            var limit = 100000;
            if (!data.GetData(0, ref layer)) return;
            _layer = layer;
            data.GetDataList(1, keys);
            data.GetData(2, ref filter);
            data.GetData(3, ref selected);
            data.GetData(4, ref limit);
            Follow(layer);
            if (!TryCall("table_read", new { table = layer, keys, expression = filter, selected, limit, token = _token },
                    out var result))
            {
                _token = "";
                return;
            }
            var changed = new List<string>();
            _token = Text(result, "token");
            if (!result.TryGetProperty("unchanged", out _))
            {
                var ids = Strings(result.GetProperty("ids"));
                var columns = result.GetProperty("columns").EnumerateArray()
                    .Select(c => c.EnumerateArray()
                        .Select(v => v.ValueKind == JsonValueKind.Null ? "" : v.GetString()!).ToArray())
                    .ToList();
                if (result.GetProperty("delta").GetBoolean())
                {
                    for (var i = 0; i < ids.Count; i++)
                    {
                        if (!_rows.TryGetValue(ids[i], out var row)) continue;
                        for (var c = 0; c < columns.Count; c++) _columns[c][row] = columns[c][i];
                        changed.Add(ids[i]);
                    }
                }
                else
                {
                    _ids = ids;
                    _keys = Strings(result.GetProperty("keys"));
                    _columns = columns;
                    _rows = new Dictionary<string, int>();
                    for (var i = 0; i < _ids.Count; i++) _rows[_ids[i]] = i;
                    _truncated = result.GetProperty("truncated").GetBoolean();
                    changed.AddRange(_ids);
                }
            }
            var tree = new GH_Structure<GH_String>();
            for (var c = 0; c < _columns.Count; c++)
                tree.AppendRange(_columns[c].Select(v => new GH_String(v)), new GH_Path(c));
            if (_truncated)
                AddRuntimeMessage(GH_RuntimeMessageLevel.Warning, $"Only the first {limit} features are returned.");
            data.SetDataList(0, _ids);
            data.SetDataList(1, _keys);
            data.SetDataTree(2, tree);
            data.SetDataList(3, changed);
            Message = $"{_ids.Count} × {_keys.Count}" + (IsLive ? " live" : "");
            Watch();
        }
    }

    public class WriteAttributeTable : WritingComponent
    {
        public WriteAttributeTable() : base("Write Attribute Table", "Write Table",
            "Writes columns of values to features. Only cells that differ are written, as one undo step in the "
            + "QGIS edit buffer; the sync carries them to Rhino.", "Attributes") { }
        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b10");

        protected override void RegisterInputParams(GH_InputParamManager inputs)
        {
            inputs.AddTextParameter("Layer", "L", "Linked layer name.", GH_ParamAccess.item);
            inputs.AddTextParameter("Features", "F", "Feature IDs, one per row.", GH_ParamAccess.list);
            inputs.AddTextParameter("Keys", "K", "One per column. A new key is added by the link's policy.",
                GH_ParamAccess.list);
            inputs.AddTextParameter("Values", "V", "One branch per key, one value per feature (or one for all). "
                + "Empty removes the value.", GH_ParamAccess.tree);
            inputs.AddBooleanParameter("Apply", "A", "False previews only.", GH_ParamAccess.item, false);
        }

        protected override void RegisterOutputParams(GH_OutputParamManager outputs) =>
            outputs.AddIntegerParameter("Changes", "N", "Cells that differ from QGIS.", GH_ParamAccess.item);

        protected override void SolveInstance(IGH_DataAccess data)
        {
            var layer = "";
            if (!data.GetData(0, ref layer)) return;
            var ids = InputList(data, 1);
            var keys = InputList(data, 2);
            if (!data.GetDataTree(3, out GH_Structure<GH_String> tree)) return;
            var apply = false;
            data.GetData(4, ref apply);
            var columns = tree.Branches.Select(b => b.Select(v => v?.Value ?? "").ToList()).ToList();
            var component = InstanceGuid.ToString();
            var result = Run(Hash(new { layer, ids, keys, columns }), apply,
                doApply => new { table = layer, uuids = ids, keys, columns, apply = doApply, component, auto = Automatic },
                "table_write", r => r.GetProperty("changes").GetInt32());
            if (result != null) data.SetData(0, result.Value.GetProperty("changes").GetInt32());
        }

        protected override void AppendAdditionalComponentMenuItems(ToolStripDropDown menu) =>
            Menu_AppendItem(menu, "Apply again", (s, e) => ApplyAgain());
    }
}
