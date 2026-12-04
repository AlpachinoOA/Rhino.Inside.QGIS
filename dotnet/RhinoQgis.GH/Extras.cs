using System;
using System.Collections.Generic;
using System.Drawing;
using System.Linq;
using System.Text.Json;
using System.Windows.Forms;
using Grasshopper.Kernel;
using Grasshopper.Kernel.Types;
using Rhino.Geometry;

namespace RhinoQgis.GH
{
    // Layers, the QGIS map view, terrain, coordinates and the change preview
    // (docs/09-GRASSHOPPER.md, Components).

    internal static class Json
    {
        public static Point3d Point(JsonElement triple)
        {
            var v = triple.EnumerateArray().Select(n => n.GetDouble()).ToArray();
            return new Point3d(v[0], v[1], v[2]);
        }

        public static double[] Triple(Point3d p) => new[] { p.X, p.Y, p.Z };

        /// <summary>The plan corners of a curve's bounding box.</summary>
        public static double[][] Corners(Curve curve)
        {
            var box = curve.GetBoundingBox(true);
            return new[] { Triple(box.Min), Triple(box.Max) };
        }
    }

    public class AddLayer : WritingComponent
    {
        public AddLayer() : base("Add Layer", "Add Layer",
            "A new, empty linked layer in QGIS. Does nothing if the layer already exists.", "Layers") { }
        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b11");

        protected override void RegisterInputParams(GH_InputParamManager inputs)
        {
            inputs.AddTextParameter("Name", "N", "QGIS layer name.", GH_ParamAccess.item);
            inputs.AddTextParameter("Holds", "H", "points, lines or polygons.", GH_ParamAccess.item, "lines");
            inputs.AddTextParameter("Rhino Layer", "R", "Rhino layer path. Empty: QGIS::name.", GH_ParamAccess.item, "");
            inputs.AddBooleanParameter("Apply", "A", "False previews only.", GH_ParamAccess.item, false);
        }

        protected override void RegisterOutputParams(GH_OutputParamManager outputs) =>
            outputs.AddTextParameter("Layer", "L", "The layer's name, once it exists.", GH_ParamAccess.item);

        protected override void SolveInstance(IGH_DataAccess data)
        {
            string name = "", holds = "lines", path = "";
            var apply = false;
            if (!data.GetData(0, ref name)) return;
            data.GetData(1, ref holds);
            data.GetData(2, ref path);
            data.GetData(3, ref apply);
            var result = Run(Hash(new { name, holds, path }), apply,
                doApply => new { name, family = holds, rhino_path = path, apply = doApply },
                "add_layer", r => r.GetProperty("exists").GetBoolean() ? 0 : 1);
            if (result != null && result.Value.GetProperty("exists").GetBoolean())
                data.SetData(0, Text(result.Value, "table"));
        }
    }

    public class ActiveExtent : QgisComponent
    {
        public ActiveExtent() : base("Active Extent", "Extent",
            "What the QGIS map shows, as a rectangle in the model. Recompute to read it again.", "Document") { }
        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b12");

        protected override void RegisterInputParams(GH_InputParamManager inputs) { }

        protected override void RegisterOutputParams(GH_OutputParamManager outputs) =>
            outputs.AddCurveParameter("Rectangle", "R", "The map view's outline.", GH_ParamAccess.item);

        protected override void SolveInstance(IGH_DataAccess data)
        {
            if (!TryCall("map_extent", null, out var result)) return;
            var corners = result.GetProperty("corners").EnumerateArray().Select(Json.Point).ToList();
            corners.Add(corners[0]);
            data.SetData(0, new PolylineCurve(corners));
        }

        protected override void AppendAdditionalComponentMenuItems(ToolStripDropDown menu) =>
            Menu_AppendItem(menu, "Read the map view again", (s, e) => ExpireSolution(true));
    }

    public class LayerStyleInfo : QgisComponent
    {
        public LayerStyleInfo() : base("Layer Style Info", "Style",
            "The colour QGIS draws each feature with.", "Layers") { }
        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b13");

        protected override void RegisterInputParams(GH_InputParamManager inputs) =>
            inputs.AddTextParameter("Features", "F", "Feature IDs.", GH_ParamAccess.list);

        protected override void RegisterOutputParams(GH_OutputParamManager outputs) =>
            outputs.AddColourParameter("Colours", "C", "One per feature; transparent when it has no symbol.",
                GH_ParamAccess.list);

        protected override void SolveInstance(IGH_DataAccess data)
        {
            var ids = InputList(data, 0);
            if (!TryCall("styles", new { uuids = ids }, out var result)) return;
            data.SetDataList(0, Strings(result.GetProperty("colors")).Select(c =>
                string.IsNullOrEmpty(c) ? Color.Transparent : ColorTranslator.FromHtml(c)));
        }
    }

    public class FilterFeatures : QgisComponent
    {
        public FilterFeatures() : base("Filter Features", "Filter",
            "Splits features by a plan rectangle and by geometry kind.", "Features") { }
        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b14");

        protected override void RegisterInputParams(GH_InputParamManager inputs)
        {
            inputs.AddTextParameter("Features", "F", "Feature IDs.", GH_ParamAccess.list);
            inputs.AddCurveParameter("Within", "R", "Optional: keep features whose box touches this curve's box.",
                GH_ParamAccess.item);
            inputs.AddTextParameter("Kinds", "K", "Optional: point, line, polygon.", GH_ParamAccess.list);
            inputs[1].Optional = inputs[2].Optional = true;
        }

        protected override void RegisterOutputParams(GH_OutputParamManager outputs)
        {
            outputs.AddTextParameter("Matching", "M", "Features that match.", GH_ParamAccess.list);
            outputs.AddTextParameter("Rest", "X", "The others.", GH_ParamAccess.list);
        }

        protected override void SolveInstance(IGH_DataAccess data)
        {
            var ids = InputList(data, 0);
            Curve? within = null;
            data.GetData(1, ref within);
            var kinds = InputList(data, 2);
            var corners = within == null ? null : Json.Corners(within);
            if (!TryCall("filter_features", new { uuids = ids, corners, kinds }, out var result)) return;
            data.SetDataList(0, Strings(result.GetProperty("matching")));
            data.SetDataList(1, Strings(result.GetProperty("rest")));
        }
    }

    public class ConvertCoordinates : QgisComponent
    {
        public ConvertCoordinates() : base("Convert Coordinates", "Convert CRS",
            "Converts map coordinates between coordinate systems with QGIS, heights included when both have "
            + "vertical systems.", "Coordinates") { }
        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b15");
        protected override bool WorksAlone => true;

        protected override void RegisterInputParams(GH_InputParamManager inputs)
        {
            inputs.AddPointParameter("Points", "P", "Map coordinates (east, north, height).", GH_ParamAccess.list);
            inputs.AddTextParameter("From", "F", "For example EPSG:4326, or EPSG:32635+5703. Empty: the link's.",
                GH_ParamAccess.item, "");
            inputs.AddTextParameter("To", "T", "Empty: the link's.", GH_ParamAccess.item, "");
        }

        protected override void RegisterOutputParams(GH_OutputParamManager outputs) =>
            outputs.AddPointParameter("Points", "P", "Map coordinates in the target system.", GH_ParamAccess.list);

        protected override void SolveInstance(IGH_DataAccess data)
        {
            var points = new List<Point3d>();
            string source = "", target = "";
            if (!data.GetDataList(0, points)) return;
            data.GetData(1, ref source);
            data.GetData(2, ref target);
            if (!Bridge.Connected)
            {   // Rhino on its own: PROJ converts, the systems default to the document's
                var project = RhinoQgis.GisProject.Get(Rhino.RhinoDoc.ActiveDoc);
                if (string.IsNullOrWhiteSpace(source)) source = project.Crs;
                if (string.IsNullOrWhiteSpace(target)) target = project.Crs;
                if (source.Length == 0 || target.Length == 0) { AddRuntimeMessage(GH_RuntimeMessageLevel.Error, "Give From and To, or set the document's coordinate system first."); return; }
                try
                {
                    using var from = RhinoQgis.Gis.Crs.Parse(source); using var to = RhinoQgis.Gis.Crs.Parse(target);
                    data.SetDataList(0, points.Select(p => { var q = RhinoQgis.Gis.Crs.Move(Json.Triple(p), from, to); return new Point3d(q[0], q[1], q[2]); }).ToList());
                }
                catch (Exception error) { AddRuntimeMessage(GH_RuntimeMessageLevel.Error, error.Message); }
                return;
            }
            if (!TryCall("convert_crs", new { points = points.Select(Json.Triple).ToList(), source, target },
                    out var result)) return;
            foreach (var note in result.GetProperty("notes").EnumerateArray())
                AddRuntimeMessage(GH_RuntimeMessageLevel.Warning, note.GetString());
            data.SetDataList(0, result.GetProperty("points").EnumerateArray().Select(Json.Point));
        }
    }

    public class RasterSample : QgisComponent
    {
        public RasterSample() : base("Raster Sample", "Sample",
            "The value of a QGIS raster under model points (nearest cell).", "Terrain") { }
        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b16");

        protected override void RegisterInputParams(GH_InputParamManager inputs)
        {
            inputs.AddTextParameter("Raster", "R", "QGIS raster layer name.", GH_ParamAccess.item);
            inputs.AddPointParameter("Points", "P", "Model points.", GH_ParamAccess.list);
            inputs.AddIntegerParameter("Band", "B", "Raster band.", GH_ParamAccess.item, 1);
            inputs.AddNumberParameter("Metres per value", "M", "For heights: 1 for metres, 0.3048 for feet.",
                GH_ParamAccess.item, 1.0);
        }

        protected override void RegisterOutputParams(GH_OutputParamManager outputs)
        {
            outputs.AddNumberParameter("Values", "V", "Raw raster values; empty where there is none.", GH_ParamAccess.list);
            outputs.AddPointParameter("Points", "P", "The points moved to those heights.", GH_ParamAccess.list);
        }

        protected override void SolveInstance(IGH_DataAccess data)
        {
            var raster = "";
            var points = new List<Point3d>();
            var band = 1;
            var factor = 1.0;
            if (!data.GetData(0, ref raster) || !data.GetDataList(1, points)) return;
            data.GetData(2, ref band);
            data.GetData(3, ref factor);
            if (!TryCall("raster_sample", new { name = raster, points = points.Select(Json.Triple).ToList(), band, metres_per_value = factor },
                    out var result)) return;
            data.SetDataList(0, result.GetProperty("values").EnumerateArray()
                .Select(v => v.ValueKind == JsonValueKind.Null ? null : new GH_Number(v.GetDouble())));
            data.SetDataList(1, result.GetProperty("points").EnumerateArray()
                .Select(v => v.ValueKind == JsonValueKind.Null ? null : new GH_Point(Json.Point(v))));
        }
    }

    public class DemToMesh : QgisComponent
    {
        public DemToMesh() : base("DEM to Mesh", "Terrain",
            "A terrain mesh from a QGIS elevation raster over a rectangle.", "Terrain") { }
        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b17");

        protected override void RegisterInputParams(GH_InputParamManager inputs)
        {
            inputs.AddTextParameter("Raster", "R", "QGIS elevation raster name.", GH_ParamAccess.item);
            inputs.AddCurveParameter("Area", "A", "The mesh covers this curve's plan box (see Active Extent).",
                GH_ParamAccess.item);
            inputs.AddNumberParameter("Spacing", "S", "Distance between mesh points, in model units.", GH_ParamAccess.item);
            inputs.AddIntegerParameter("Band", "B", "Raster band.", GH_ParamAccess.item, 1);
            inputs.AddNumberParameter("Metres per value", "M", "1 for metres, 0.3048 for feet.", GH_ParamAccess.item, 1.0);
        }

        protected override void RegisterOutputParams(GH_OutputParamManager outputs) =>
            outputs.AddMeshParameter("Mesh", "M", "The terrain. No-data cells are left open.", GH_ParamAccess.item);

        protected override void SolveInstance(IGH_DataAccess data)
        {
            var raster = "";
            Curve? area = null;
            double spacing = 0, factor = 1.0;
            var band = 1;
            if (!data.GetData(0, ref raster) || !data.GetData(1, ref area) || !data.GetData(2, ref spacing) || area == null) return;
            data.GetData(3, ref band);
            data.GetData(4, ref factor);
            if (!TryCall("terrain", new { name = raster, corners = Json.Corners(area), spacing, band, metres_per_value = factor },
                    out var result)) return;
            var columns = result.GetProperty("columns").GetInt32();
            var rows = result.GetProperty("rows").GetInt32();
            var mesh = new Mesh();
            mesh.Vertices.UseDoublePrecisionVertices = true;
            var index = new List<int>(columns * rows);
            foreach (var point in result.GetProperty("points").EnumerateArray())
                index.Add(point.ValueKind == JsonValueKind.Null ? -1 : mesh.Vertices.Add(Json.Point(point)));
            for (var r = 0; r + 1 < rows; r++)
                for (var c = 0; c + 1 < columns; c++)
                {
                    var corners = new[] { index[r * columns + c], index[r * columns + c + 1],
                        index[(r + 1) * columns + c + 1], index[(r + 1) * columns + c] }.Where(i => i >= 0).ToArray();
                    if (corners.Length == 4) mesh.Faces.AddFace(corners[0], corners[1], corners[2], corners[3]);
                    else if (corners.Length == 3) mesh.Faces.AddFace(corners[0], corners[1], corners[2]);
                }
            mesh.Normals.ComputeNormals();
            if (mesh.Faces.Count == 0)
            {
                AddRuntimeMessage(GH_RuntimeMessageLevel.Warning, "The raster has no values in this area.");
                return;
            }
            data.SetData(0, mesh);
        }
    }

    public class PreviewChanges : QgisComponent
    {
        public PreviewChanges() : base("Preview Changes", "Preview",
            "What the next push or pull would change. Reads only.", "Sync") { }
        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b18");

        protected override void RegisterInputParams(GH_InputParamManager inputs)
        {
            inputs.AddBooleanParameter("Refresh", "R", "Any change of this input reads again.", GH_ParamAccess.item, false);
        }

        protected override void RegisterOutputParams(GH_OutputParamManager outputs)
        {
            outputs.AddTextParameter("Summary", "S", "Counts of changes.", GH_ParamAccess.list);
            outputs.AddTextParameter("Features", "F", "Feature IDs with pending changes (up to 500).", GH_ParamAccess.list);
            outputs.AddTextParameter("Changes", "C", "What happens to each, and where.", GH_ParamAccess.list);
        }

        protected override void SolveInstance(IGH_DataAccess data)
        {
            if (!TryCall("preview_changes", new { }, out var result)) return;
            var summary = result.GetProperty("summary").EnumerateObject().Select(p => $"{p.Name}: {p.Value}").ToList();
            var conflicts = result.GetProperty("conflicts").GetInt32();
            if (conflicts > 0) summary.Add($"conflicts: {conflicts}");
            if (summary.Count == 0) summary.Add("Both sides match.");
            var actions = result.GetProperty("actions").EnumerateArray().ToList();
            data.SetDataList(0, summary);
            data.SetDataList(1, actions.Select(a => Text(a, "uuid")));
            data.SetDataList(2, actions.Select(a => $"{Text(a, "kind")} in {Text(a, "to")}"));
        }

        protected override void AppendAdditionalComponentMenuItems(ToolStripDropDown menu) =>
            Menu_AppendItem(menu, "Read again", (s, e) => ExpireSolution(true));
    }
}
