using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.Json;
using Grasshopper.Kernel;
using Grasshopper.Kernel.Data;
using Grasshopper.Kernel.Types;
using Rhino.Geometry;

namespace RhinoQgis.GH
{
    public class RasterToRhino : TriggeredComponent
    {
        public RasterToRhino() : base("Raster to Rhino", "Raster Picture",
            "Places a QGIS raster in the Rhino model as a picture at its true position, as QGIS draws it.",
            "Rasters") { }
        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b21");

        protected override void RegisterInputParams(GH_InputParamManager inputs)
        {
            inputs.AddTextParameter("Raster", "R", "Name of a QGIS raster layer.", GH_ParamAccess.item);
            inputs.AddBooleanParameter("Run", "Go", "Acts when this turns true.", GH_ParamAccess.item, false);
        }

        protected override void RegisterOutputParams(GH_OutputParamManager outputs) =>
            outputs.AddTextParameter("Report", "R", "What happened.", GH_ParamAccess.item);

        protected override void SolveInstance(IGH_DataAccess data)
        {
            var name = "";
            if (!data.GetData(0, ref name)) return;
            Trigger(data, 1, 0, () => new { name }, "raster_to_rhino", result => Text(result, "report"));
        }
    }

    public class GeometryToRaster : TriggeredComponent
    {
        public GeometryToRaster() : base("Geometry to Raster", "To Raster",
            "Makes an elevation raster in QGIS from surfaces and meshes: the highest height in each cell.",
            "Rasters") { }
        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b22");

        protected override void RegisterInputParams(GH_InputParamManager inputs)
        {
            inputs.AddGeometryParameter("Geometry", "G", "Surfaces, solids and meshes, in model coordinates.",
                GH_ParamAccess.list);
            inputs.AddNumberParameter("Cell size", "S", "In map units.", GH_ParamAccess.item, 1.0);
            inputs.AddTextParameter("Name", "N", "Name of the new raster layer.", GH_ParamAccess.item,
                "grasshopper_heights");
            inputs.AddBooleanParameter("Run", "Go", "Acts when this turns true.", GH_ParamAccess.item, false);
        }

        protected override void RegisterOutputParams(GH_OutputParamManager outputs) =>
            outputs.AddTextParameter("Report", "R", "What happened.", GH_ParamAccess.item);

        protected override void SolveInstance(IGH_DataAccess data)
        {
            var shapes = new List<GeometryBase>();
            var spacing = 1.0;
            var name = "grasshopper_heights";
            if (!data.GetDataList(0, shapes)) return;
            data.GetData(1, ref spacing);
            data.GetData(2, ref name);
            Trigger(data, 3, 0,
                () => new { geometry = shapes.Where(s => s != null).Select(Wire.Encode).ToList(), spacing, name },
                "raster_from_geometry", result => Text(result, "report"));
        }
    }

    /// <summary>Reads a shapefile (geometry and values come out at once) and, on demand,
    /// imports it: into the open link, or as plain Rhino objects when no link is open.</summary>
    public class ImportShapefile : TriggeredComponent
    {
        private string _read = "";
        private GH_Structure<IGH_Goo> _geometry = new GH_Structure<IGH_Goo>();
        private GH_Structure<GH_String> _values = new GH_Structure<GH_String>();
        private List<string> _keys = new List<string>();
        private List<string> _problems = new List<string>();

        public ImportShapefile() : base("Shapefile", "SHP",
            "Reads a .shp file: its shapes and attribute values come out here, placed in model coordinates. "
            + "Switch Import on to also bring it in: into the open link as a new layer, or, without a link, "
            + "as Rhino objects with the values as key-value pairs. The file is only read.", "Layers") { }
        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b23");

        protected override void RegisterInputParams(GH_InputParamManager inputs)
        {
            inputs.AddTextParameter("File", "F", "Full path of the .shp file.", GH_ParamAccess.item);
            inputs.AddBooleanParameter("Import", "I", "Imports when this turns true. Each time brings in a new copy.",
                GH_ParamAccess.item, false);
        }

        protected override void RegisterOutputParams(GH_OutputParamManager outputs)
        {
            outputs.AddGenericParameter("Geometry", "G", "One branch per feature.", GH_ParamAccess.tree);
            outputs.AddTextParameter("Keys", "K", "The attribute names.", GH_ParamAccess.list);
            outputs.AddTextParameter("Values", "V", "One branch per feature, matching Keys. Empty: no value.",
                GH_ParamAccess.tree);
            outputs.AddTextParameter("Problems", "P", "Features that could not be read, and why.", GH_ParamAccess.list);
            outputs.AddTextParameter("Report", "R", "Outcome of the last import.", GH_ParamAccess.item);
        }

        protected override void AppendAdditionalComponentMenuItems(System.Windows.Forms.ToolStripDropDown menu) =>
            Menu_AppendItem(menu, "Read the file again", (s, e) => { _read = ""; ExpireSolution(true); });

        protected override void SolveInstance(IGH_DataAccess data)
        {
            var path = "";
            if (!data.GetData(0, ref path)) return;
            path = path.Trim().Trim('"');
            var stamp = File.Exists(path) ? path + File.GetLastWriteTimeUtc(path).Ticks : path;
            if (stamp != _read)
            {
                _read = "";
                _geometry = new GH_Structure<IGH_Goo>();
                _values = new GH_Structure<GH_String>();
                _keys = new List<string>();
                _problems = new List<string>();
                if (TryCall("read_shapefile", new { path }, out var result))
                {
                    _read = stamp;
                    _keys = Strings(result.GetProperty("keys"));
                    _problems = Strings(result.GetProperty("problems"));
                    var number = 0;
                    foreach (var feature in result.GetProperty("features").EnumerateArray())
                    {
                        var branch = new GH_Path(number++);
                        foreach (var blob in feature.GetProperty("geometry").EnumerateArray())
                        {
                            var shape = Wire.Decode(blob.GetString()!);
                            if (shape != null) _geometry.Append((IGH_Goo)Wire.ToGoo(shape), branch);
                        }
                        _values.AppendRange(feature.GetProperty("values").EnumerateArray()
                            .Select(v => new GH_String(v.ValueKind == JsonValueKind.Null ? "" : v.GetString())), branch);
                    }
                }
            }
            if (_problems.Count > 0)
                AddRuntimeMessage(GH_RuntimeMessageLevel.Warning,
                    $"{_problems.Count} feature(s) or field(s) could not be read; see the Problems output.");
            data.SetDataTree(0, _geometry);
            data.SetDataList(1, _keys);
            data.SetDataTree(2, _values);
            data.SetDataList(3, _problems);
            Message = _read.Length > 0 ? $"{_values.PathCount} features" : "";
            Trigger(data, 1, 4, () => new { path }, "import_shapefile", result => Text(result, "report"));
        }
    }
}
