using System;
using System.Collections.Generic;
using System.Linq;
using System.Windows.Forms;
using Eto.Forms;
using GH_IO.Serialization;
using Grasshopper;
using Grasshopper.Kernel;
using Grasshopper.Kernel.Data;
using Rhino.Geometry;

namespace RhinoQgis.GH
{
    // Components in this file never change anything.

    public class LinkInfo : QgisComponent
    {
        public LinkInfo() : base("Link Info", "Link", "Coordinate system, origin and units of the open link.", "Document") { }
        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b01");

        protected override void RegisterInputParams(GH_InputParamManager inputs) { }

        protected override void RegisterOutputParams(GH_OutputParamManager outputs)
        {
            outputs.AddTextParameter("CRS", "C", "Coordinate system of the link.", GH_ParamAccess.item);
            outputs.AddPointParameter("Origin", "O", "Map coordinates of the model origin.", GH_ParamAccess.item);
            outputs.AddNumberParameter("Scale", "S", "Model units per map unit.", GH_ParamAccess.item);
            outputs.AddTextParameter("Units", "U", "Model units.", GH_ParamAccess.item);
        }

        protected override void SolveInstance(IGH_DataAccess data)
        {
            if (!TryCall("info", null, out var info)) return;
            var origin = info.GetProperty("origin").EnumerateArray().Select(v => v.GetDouble()).ToArray();
            data.SetData(0, Text(info, "crs"));
            data.SetData(1, new Point3d(origin[0], origin[1], origin[2]));
            data.SetData(2, info.GetProperty("unitScale").GetDouble());
            data.SetData(3, Text(info, "units"));
        }
    }

    public class QueryLayers : QgisComponent
    {
        public QueryLayers() : base("Query Layers", "Layers", "The linked QGIS layers.", "Layers") { }
        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b02");

        protected override void RegisterInputParams(GH_InputParamManager inputs) { }

        protected override void RegisterOutputParams(GH_OutputParamManager outputs)
        {
            outputs.AddTextParameter("Layers", "L", "Layer names.", GH_ParamAccess.list);
            outputs.AddTextParameter("Holds", "H", "point, line or polygon.", GH_ParamAccess.list);
            outputs.AddIntegerParameter("Count", "N", "Features in each layer.", GH_ParamAccess.list);
        }

        protected override void SolveInstance(IGH_DataAccess data)
        {
            if (!TryCall("layers", null, out var result)) return;
            var layers = result.EnumerateArray().ToList();
            data.SetDataList(0, layers.Select(l => Text(l, "table")));
            data.SetDataList(1, layers.Select(l => Text(l, "family")));
            data.SetDataList(2, layers.Select(l => l.GetProperty("count").GetInt32()));
        }
    }

    /// <summary>A reading component that can solve again by itself when its layer changes.</summary>
    public abstract class WatchingComponent : QgisComponent
    {
        private bool _updateOnChange;
        private string _watched = "";
        private int _revision = -1;
        private UITimer? _timer;

        protected WatchingComponent(string name, string nickname, string description, string panel)
            : base(name, nickname, description, panel) { }

        /// <summary>Notes what the layer looks like now. Call while solving, before reading.</summary>
        protected void Follow(string layer)
        {
            _watched = layer;
            if (TryCall("revision", new { table = layer }, out var revision))
                _revision = revision.GetProperty("revision").GetInt32();
        }

        protected override void AppendAdditionalComponentMenuItems(ToolStripDropDown menu)
        {
            Menu_AppendItem(menu, "Update on change", (s, e) =>
            {
                _updateOnChange = !_updateOnChange;
                Watch();
                ExpireSolution(true);
            }, true, _updateOnChange);
        }

        protected void Watch()
        {
            if (!_updateOnChange) { _timer?.Stop(); return; }
            if (_timer == null)
            {
                _timer = new UITimer { Interval = 1.0 };
                _timer.Elapsed += (s, e) => CheckForChange();
            }
            _timer.Start();
        }

        protected bool IsLive => _updateOnChange;

        private void CheckForChange()
        {
            var document = OnPingDocument();
            if (document == null || !document.Enabled || _watched.Length == 0) return;
            var reply = Bridge.Call("gh", new { call = "revision", args = new { table = _watched } });
            if (!reply.Ok) return;
            if (reply.Data.GetProperty("result").GetProperty("revision").GetInt32() == _revision) return;
            QueryFeatures.AutomaticSolution = true;
            try { ExpireSolution(true); }
            finally { QueryFeatures.AutomaticSolution = false; }
        }

        public override void RemovedFromDocument(GH_Document document)
        {
            _timer?.Stop();
            base.RemovedFromDocument(document);
        }

        public override bool Write(GH_IWriter writer)
        {
            writer.SetBoolean("rq_update_on_change", _updateOnChange);
            return base.Write(writer);
        }

        public override bool Read(GH_IReader reader)
        {
            if (reader.ItemExists("rq_update_on_change")) _updateOnChange = reader.GetBoolean("rq_update_on_change");
            return base.Read(reader);
        }
    }

    public class QueryFeatures : WatchingComponent
    {
        /// <summary>True while a solution was started by "Update on change".</summary>
        internal static bool AutomaticSolution;

        public QueryFeatures() : base("Query Features", "Features",
            "Features of a linked layer with their geometry and key-values.", "Features") { }
        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b03");

        protected override void RegisterInputParams(GH_InputParamManager inputs)
        {
            inputs.AddTextParameter("Layer", "L", "Linked layer name.", GH_ParamAccess.item);
            inputs.AddTextParameter("Filter", "F", "QGIS expression, for example \"height\" > 10.", GH_ParamAccess.item, "");
            inputs.AddBooleanParameter("Selected", "S", "Only features selected in QGIS.", GH_ParamAccess.item, false);
            inputs.AddIntegerParameter("Limit", "N", "Largest number of features.", GH_ParamAccess.item, 1000);
        }

        protected override void RegisterOutputParams(GH_OutputParamManager outputs)
        {
            outputs.AddTextParameter("Features", "F", "Feature IDs.", GH_ParamAccess.list);
            outputs.AddGenericParameter("Geometry", "G", "One branch per feature.", GH_ParamAccess.tree);
            outputs.AddTextParameter("Keys", "K", "One branch per feature.", GH_ParamAccess.tree);
            outputs.AddTextParameter("Values", "V", "Matches Keys.", GH_ParamAccess.tree);
        }

        protected override void SolveInstance(IGH_DataAccess data)
        {
            string layer = "", filter = "";
            var selected = false;
            var limit = 1000;
            if (!data.GetData(0, ref layer)) return;
            data.GetData(1, ref filter);
            data.GetData(2, ref selected);
            data.GetData(3, ref limit);
            Follow(layer);
            if (!TryCall("features", new { table = layer, expression = filter, selected, limit }, out var result)) return;

            var ids = new List<string>();
            var geometry = new DataTree<object>();
            var keys = new DataTree<string>();
            var values = new DataTree<string>();
            var index = 0;
            foreach (var feature in result.GetProperty("features").EnumerateArray())
            {
                var path = new GH_Path(index++);
                ids.Add(Text(feature, "uuid"));
                geometry.EnsurePath(path);
                keys.EnsurePath(path);
                values.EnsurePath(path);
                foreach (var encoded in feature.GetProperty("geometry").EnumerateArray())
                {
                    var shape = Wire.Decode(encoded.GetString()!);
                    if (shape != null) geometry.Add(Wire.ToGoo(shape, Text(feature, "uuid"), feature.GetProperty("geometry").GetArrayLength() == 1), path);
                }
                foreach (var pair in feature.GetProperty("attributes").EnumerateObject())
                {
                    keys.Add(pair.Name, path);
                    values.Add(pair.Value.ToString(), path);
                }
            }
            if (result.GetProperty("truncated").GetBoolean())
                AddRuntimeMessage(GH_RuntimeMessageLevel.Warning, $"Only the first {limit} features are returned.");
            data.SetDataList(0, ids);
            data.SetDataTree(1, geometry);
            data.SetDataTree(2, keys);
            data.SetDataTree(3, values);
            Message = IsLive ? "live" : null;
            Watch();
        }
    }

    public class FeatureIdentity : QgisComponent
    {
        public FeatureIdentity() : base("Feature Identity", "Identity",
            "Layer, sync state and where each feature's shape can be edited.", "Features") { }
        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b04");

        protected override void RegisterInputParams(GH_InputParamManager inputs) =>
            inputs.AddTextParameter("Features", "F", "Feature IDs.", GH_ParamAccess.list);

        protected override void RegisterOutputParams(GH_OutputParamManager outputs)
        {
            outputs.AddTextParameter("Layer", "L", "Linked layer.", GH_ParamAccess.list);
            outputs.AddTextParameter("State", "S", "in sync, pending, conflict or missing.", GH_ParamAccess.list);
            outputs.AddTextParameter("Edit", "E", "both: editable in QGIS and Rhino. rhino: shape is edited in Rhino.", GH_ParamAccess.list);
        }

        protected override void SolveInstance(IGH_DataAccess data)
        {
            if (!TryCall("identify", new { uuids = InputList(data, 0) }, out var result)) return;
            var features = result.GetProperty("features").EnumerateArray().ToList();
            data.SetDataList(0, features.Select(f => Text(f, "table")));
            data.SetDataList(1, features.Select(f => f.GetProperty("found").GetBoolean() ? Text(f, "state") : "missing"));
            data.SetDataList(2, features.Select(f => Text(f, "shape")));
        }
    }

    public class GetAttributes : QgisComponent
    {
        public GetAttributes() : base("Get Attributes", "Attributes", "All key-values of features.", "Attributes") { }
        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b05");

        protected override void RegisterInputParams(GH_InputParamManager inputs) =>
            inputs.AddTextParameter("Features", "F", "Feature IDs.", GH_ParamAccess.list);

        protected override void RegisterOutputParams(GH_OutputParamManager outputs)
        {
            outputs.AddTextParameter("Keys", "K", "One branch per feature.", GH_ParamAccess.tree);
            outputs.AddTextParameter("Values", "V", "Matches Keys.", GH_ParamAccess.tree);
        }

        protected override void SolveInstance(IGH_DataAccess data)
        {
            if (!TryCall("attribute_values", new { uuids = InputList(data, 0) }, out var result)) return;
            var keys = new DataTree<string>();
            var values = new DataTree<string>();
            var index = 0;
            foreach (var feature in result.GetProperty("features").EnumerateArray())
            {
                var path = new GH_Path(index++);
                keys.EnsurePath(path);
                values.EnsurePath(path);
                foreach (var pair in feature.GetProperty("attributes").EnumerateObject())
                {
                    keys.Add(pair.Name, path);
                    values.Add(pair.Value.ToString(), path);
                }
            }
            data.SetDataTree(0, keys);
            data.SetDataTree(1, values);
        }
    }

    public class AttributeList : QgisComponent
    {
        public AttributeList() : base("Attribute List", "List", "The attribute list of the link.", "Attributes") { }
        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b06");

        protected override void RegisterInputParams(GH_InputParamManager inputs) { }

        protected override void RegisterOutputParams(GH_OutputParamManager outputs)
        {
            outputs.AddTextParameter("Layer", "L", "Layer of each entry.", GH_ParamAccess.list);
            outputs.AddTextParameter("Key", "K", "Rhino key.", GH_ParamAccess.list);
            outputs.AddTextParameter("Type", "T", "Attribute type.", GH_ParamAccess.list);
            outputs.AddTextParameter("Status", "S", "active, pending, orphaned or ignored.", GH_ParamAccess.list);
        }

        protected override void SolveInstance(IGH_DataAccess data)
        {
            if (!TryCall("attribute_list", null, out var result)) return;
            var rows = result.GetProperty("rows").EnumerateArray().ToList();
            data.SetDataList(0, rows.Select(r => Text(r, "table")));
            data.SetDataList(1, rows.Select(r => Text(r, "key")));
            data.SetDataList(2, rows.Select(r => Text(r, "type")));
            data.SetDataList(3, rows.Select(r => Text(r, "direction") == "ignore" ? "ignored" : Text(r, "status")));
        }
    }

    public abstract class ConvertPoints : QgisComponent
    {
        private readonly bool _toModel;
        protected override bool WorksAlone => true;

        protected ConvertPoints(string name, string nickname, string description, bool toModel)
            : base(name, nickname, description, "Coordinates") => _toModel = toModel;

        protected override void RegisterInputParams(GH_InputParamManager inputs) =>
            inputs.AddPointParameter("Points", "P", _toModel ? "Map coordinates." : "Model coordinates.", GH_ParamAccess.list);

        protected override void RegisterOutputParams(GH_OutputParamManager outputs) =>
            outputs.AddPointParameter("Points", "P", _toModel ? "Model coordinates." : "Map coordinates.", GH_ParamAccess.list);

        protected override void SolveInstance(IGH_DataAccess data)
        {
            var points = new List<Point3d>();
            data.GetDataList(0, points);
            if (!Bridge.Connected)
            {   // Rhino on its own: the document's coordinate system and origin place the model on the map
                var doc = Rhino.RhinoDoc.ActiveDoc;
                var project = RhinoQgis.GisProject.Get(doc);
                if (!project.IsSet) { AddRuntimeMessage(GH_RuntimeMessageLevel.Error, "This document has no coordinate system yet. Use Set Project CRS first."); return; }
                try
                {
                    using var crs = RhinoQgis.Gis.Crs.Parse(project.Crs);
                    var scale = crs.MetresPerUnit / RhinoQgis.GisProject.MetresPerRhinoUnit(doc);
                    var placement = new RhinoQgis.Gis.Placement { East = project.Origin[0], North = project.Origin[1], Up = project.Origin[2], Scale = scale, HeightScale = scale };
                    data.SetDataList(0, points.Select(p => { var r = new[] { p.X, p.Y, p.Z }; if (_toModel) placement.ToModel(r); else placement.ToMap(r); return new Point3d(r[0], r[1], r[2]); }).ToList());
                }
                catch (Exception error) { AddRuntimeMessage(GH_RuntimeMessageLevel.Error, error.Message); }
                return;
            }
            var arguments = new { points = points.Select(p => new[] { p.X, p.Y, p.Z }), to_model = _toModel };
            if (!TryCall("convert_points", arguments, out var result)) return;
            data.SetDataList(0, result.GetProperty("points").EnumerateArray().Select(p =>
                new Point3d(p[0].GetDouble(), p[1].GetDouble(), p[2].GetDouble())));
        }
    }

    public class MapToModel : ConvertPoints
    {
        public MapToModel() : base("Map to Model", "ToModel", "Map coordinates to model coordinates.", true) { }
        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b07");
    }

    public class ModelToMap : ConvertPoints
    {
        public ModelToMap() : base("Model to Map", "ToMap", "Model coordinates to map coordinates.", false) { }
        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b08");
    }
}
