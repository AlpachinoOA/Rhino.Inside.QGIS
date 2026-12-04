using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json;
using Eto.Forms;
using GH_IO.Serialization;
using Grasshopper.GUI;
using Grasshopper.GUI.Canvas;
using Grasshopper.Kernel;
using Grasshopper.Kernel.Attributes;
using Grasshopper.Kernel.Data;
using Grasshopper.Kernel.Types;
using RhinoQgis;

namespace RhinoQgis.GH
{
    /// <summary>Keeps hold of chosen QGIS objects, the way a Geometry parameter keeps hold of
    /// Rhino objects: pick them on the map (or in Rhino), and the definition remembers them.</summary>
    public class QgisReference : QgisComponent
    {
        private List<string> _referenced = new List<string>();
        private List<string> _layers = new List<string>();
        private bool _follow = true;
        private string _seen = "";
        private UITimer? _timer;

        public QgisReference() : base("QGIS Reference", "Reference",
            "References chosen QGIS objects and keeps them in the definition. Select features in QGIS (any linked "
            + "layer), then double-click the component. The right-click menu can also take the objects selected in "
            + "Rhino, add to the reference, or select the referenced objects again. Their shapes and values follow "
            + "edits made in QGIS and Rhino.", "Features") { }

        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b2a");

        public override void CreateAttributes() => m_attributes = new PicksOnDoubleClick(this);

        protected override void RegisterInputParams(GH_InputParamManager inputs) { }

        protected override void RegisterOutputParams(GH_OutputParamManager outputs)
        {
            outputs.AddTextParameter("Features", "F", "Feature IDs, for the other QGIS components.", GH_ParamAccess.list);
            outputs.AddGenericParameter("Geometry", "G", "One branch per feature.", GH_ParamAccess.tree);
            outputs.AddTextParameter("Layers", "L", "The layer of each feature.", GH_ParamAccess.list);
            outputs.AddTextParameter("Keys", "K", "One branch per feature.", GH_ParamAccess.tree);
            outputs.AddTextParameter("Values", "V", "One branch per feature, matching Keys.", GH_ParamAccess.tree);
        }

        /// <summary>Takes the selection of QGIS or Rhino; ``add`` keeps what is referenced.
        /// Returns a problem, or an empty string.</summary>
        public string Take(string side, bool add)
        {
            var reply = Bridge.Call("gh", new { call = "selected_features", args = new { side } });
            if (!reply.Ok) return reply.Error;
            var chosen = Strings(reply.Data.GetProperty("result").GetProperty("uuids"));
            if (chosen.Count == 0)
                return side == "rhino" ? "No linked object is selected in Rhino." : "Nothing is selected on a linked QGIS layer.";
            RecordUndoEvent("Reference QGIS objects");
            _referenced = (add ? _referenced.Concat(chosen) : chosen).Distinct().ToList();
            ExpireSolution(true);
            return "";
        }

        private void Pick(string side, bool add)
        {
            var problem = Take(side, add);
            if (problem.Length == 0) return;
            Rhino.RhinoApp.WriteLine(problem);
            MessageBox.Show(Rhino.UI.RhinoEtoApp.MainWindow, problem, "QGIS Reference");
        }

        protected override void AppendAdditionalComponentMenuItems(System.Windows.Forms.ToolStripDropDown menu)
        {
            Menu_AppendItem(menu, "Reference the QGIS selection", (s, e) => Pick("qgis", false));
            Menu_AppendItem(menu, "Add the QGIS selection", (s, e) => Pick("qgis", true));
            Menu_AppendItem(menu, "Reference the Rhino selection", (s, e) => Pick("rhino", false));
            Menu_AppendItem(menu, "Add the Rhino selection", (s, e) => Pick("rhino", true));
            Menu_AppendSeparator(menu);
            Menu_AppendItem(menu, "Select the referenced objects in QGIS",
                (s, e) => Bridge.Call("gh", new { call = "select", args = new { uuids = _referenced, zoom = true } }),
                _referenced.Count > 0);
            Menu_AppendItem(menu, "Follow changes", (s, e) => { _follow = !_follow; ExpireSolution(true); }, true, _follow);
            Menu_AppendItem(menu, "Clear the reference", (s, e) =>
            {
                RecordUndoEvent("Clear QGIS reference");
                _referenced.Clear();
                ExpireSolution(true);
            }, _referenced.Count > 0);
        }

        protected override void SolveInstance(IGH_DataAccess data)
        {
            if (_referenced.Count == 0)
            {
                _timer?.Stop();
                Message = "double-click to pick";
                AddRuntimeMessage(GH_RuntimeMessageLevel.Remark,
                    "Select features in QGIS, then double-click this component.");
                return;
            }
            if (!TryCall("referenced", new { uuids = _referenced }, out var result)) return;
            var geometry = new GH_Structure<IGH_Goo>();
            GH_Structure<GH_String> keys = new GH_Structure<GH_String>(), values = new GH_Structure<GH_String>();
            var ids = new List<string>();
            _layers = new List<string>();
            var number = 0;
            foreach (var feature in result.GetProperty("features").EnumerateArray())
            {
                var branch = new GH_Path(number++);
                ids.Add(Text(feature, "uuid"));
                _layers.Add(Text(feature, "table"));
                geometry.EnsurePath(branch);
                foreach (var blob in feature.GetProperty("geometry").EnumerateArray())
                {
                    var shape = Wire.Decode(blob.GetString()!);
                    if (shape != null) geometry.Append((IGH_Goo)Wire.ToGoo(shape, Text(feature, "uuid"), feature.GetProperty("geometry").GetArrayLength() == 1), branch);
                }
                keys.EnsurePath(branch);
                values.EnsurePath(branch);
                foreach (var pair in feature.GetProperty("attributes").EnumerateObject())
                {
                    keys.Append(new GH_String(pair.Name), branch);
                    values.Append(new GH_String(pair.Value.ValueKind == JsonValueKind.Null ? "" : pair.Value.ToString()), branch);
                }
            }
            var missing = result.GetProperty("missing").GetInt32();
            if (missing > 0)
                AddRuntimeMessage(GH_RuntimeMessageLevel.Warning, $"{missing} referenced object(s) no longer exist.");
            data.SetDataList(0, ids);
            data.SetDataTree(1, geometry);
            data.SetDataList(2, _layers);
            data.SetDataTree(3, keys);
            data.SetDataTree(4, values);
            Message = $"{ids.Count} referenced";
            Watch();
        }

        /// <summary>A number that changes whenever a referenced layer does.</summary>
        private string Revisions() => string.Join(",", _layers.Distinct().Select(layer =>
        {
            var reply = Bridge.Call("gh", new { call = "revision", args = new { table = layer } });
            return reply.Ok ? reply.Data.GetProperty("result").GetProperty("revision").ToString() : "?";
        }));

        private void Watch()
        {
            if (!_follow) { _timer?.Stop(); return; }
            _seen = Revisions();
            if (_timer == null)
            {
                _timer = new UITimer { Interval = 1.0 };
                _timer.Elapsed += (s, e) =>
                {
                    var document = OnPingDocument();
                    if (document != null && document.Enabled && Revisions() != _seen) ExpireSolution(true);
                };
            }
            _timer.Start();
        }

        public override void RemovedFromDocument(GH_Document document)
        {
            _timer?.Stop();
            base.RemovedFromDocument(document);
        }

        public override bool Write(GH_IWriter writer)
        {
            writer.SetString("rq_references", string.Join(";", _referenced));
            writer.SetBoolean("rq_follow", _follow);
            return base.Write(writer);
        }

        public override bool Read(GH_IReader reader)
        {
            if (reader.ItemExists("rq_references"))
                _referenced = reader.GetString("rq_references").Split(new[] { ';' }, StringSplitOptions.RemoveEmptyEntries).ToList();
            if (reader.ItemExists("rq_follow")) _follow = reader.GetBoolean("rq_follow");
            return base.Read(reader);
        }

        private sealed class PicksOnDoubleClick : GH_ComponentAttributes
        {
            public PicksOnDoubleClick(QgisReference owner) : base(owner) { }

            public override GH_ObjectResponse RespondToMouseDoubleClick(GH_Canvas sender, GH_CanvasMouseEvent e)
            {
                if (!Bounds.Contains(e.CanvasLocation)) return base.RespondToMouseDoubleClick(sender, e);
                ((QgisReference)Owner).Pick("qgis", false);
                return GH_ObjectResponse.Handled;
            }
        }
    }
}
