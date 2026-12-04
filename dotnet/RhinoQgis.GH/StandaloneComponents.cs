using System;
using System.Collections.Generic;
using System.Drawing;
using System.Linq;
using Grasshopper.Kernel;
using Rhino;
using Rhino.DocObjects;

namespace RhinoQgis.GH
{
    internal static class Plugin
    {
        /// <summary>Calls the Rhino plug-in (which holds the map-file code) by name.</summary>
        public static T Call<T>(string method, params object[] arguments)
        {
            var assembly = AppDomain.CurrentDomain.GetAssemblies().FirstOrDefault(a => a.GetName().Name == "RhinoQgis.Rhino")
                ?? throw new InvalidOperationException("The Rhino.Inside QGIS plug-in is not loaded in this Rhino.");
            var type = assembly.GetType("RhinoQgis.GhEntry")!;
            return (T)type.GetMethod(method)!.Invoke(null, arguments)!;
        }
    }

    /// <summary>Reads a map file (SHP, GeoJSON, GeoPackage, ...) into the document, with no QGIS needed. Always visible.</summary>
    public class ImportMapFile : GH_Component
    {
        public ImportMapFile() : base("Import Map File", "Import Map",
            "Reads a map file (Shapefile, GeoJSON, GeoPackage) into this Rhino document, on layers under GIS. "
            + "A document without a coordinate system takes the file's. Nothing happens until Run is on.", "QGIS", "Files") { }

        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b40");
        protected override Bitmap Icon => Icons.For(Name, SubCategory);

        protected override void RegisterInputParams(GH_InputParamManager inputs)
        {
            inputs.AddTextParameter("File", "F", "Path of the map file.", GH_ParamAccess.item);
            inputs.AddTextParameter("File CRS", "C", "Only when the file does not say, for example EPSG:32635.", GH_ParamAccess.item, "");
            inputs.AddBooleanParameter("Run", "Run", "Import when true (a button works well).", GH_ParamAccess.item, false);
            inputs[1].Optional = true;
        }

        protected override void RegisterOutputParams(GH_OutputParamManager outputs)
        {
            outputs.AddIntegerParameter("Objects", "N", "How many Rhino objects were added.", GH_ParamAccess.item);
            outputs.AddTextParameter("Notes", "Notes", "What was converted or skipped.", GH_ParamAccess.list);
        }

        protected override void SolveInstance(IGH_DataAccess data)
        {
            string path = "", crs = ""; var run = false;
            if (!data.GetData(0, ref path)) return;
            data.GetData(1, ref crs); data.GetData(2, ref run);
            if (!run) { AddRuntimeMessage(GH_RuntimeMessageLevel.Remark, "Turn Run on to import."); return; }
            try
            {
                var notes = Plugin.Call<System.Collections.Generic.List<string>>("ImportFile", path, crs ?? "");
                data.SetData(0, int.TryParse(notes.FirstOrDefault(), out var n) ? n : 0);
                data.SetDataList(1, notes.Skip(1));
            }
            catch (Exception error) { AddRuntimeMessage(GH_RuntimeMessageLevel.Error, (error as System.Reflection.TargetInvocationException)?.InnerException?.Message ?? error.Message); }
        }
    }

    /// <summary>Writes Rhino objects to a map file, with no QGIS needed. Always visible.</summary>
    public class ExportMapFile : GH_Component
    {
        public ExportMapFile() : base("Export Map File", "Export Map",
            "Writes Rhino objects (by id; empty: the selected ones) to a map file: .gpkg, .geojson or .shp. Every kind of shape is covered; "
            + "pictures go beside it as GeoTIFF. Needs the document's coordinate system. Nothing happens until Run is on.", "QGIS", "Files") { }

        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b41");
        protected override Bitmap Icon => Icons.For(Name, SubCategory);

        protected override void RegisterInputParams(GH_InputParamManager inputs)
        {
            inputs.AddTextParameter("File", "F", "Where to write; the ending (.gpkg, .geojson, .shp) chooses the format.", GH_ParamAccess.item);
            inputs.AddGenericParameter("Objects", "O", "Rhino objects (referenced geometry, or ids). Empty: the selected objects.", GH_ParamAccess.list);
            inputs.AddTextParameter("File CRS", "C", "Coordinate system of the file. Empty: the document's.", GH_ParamAccess.item, "");
            inputs.AddBooleanParameter("Run", "Run", "Export when true (a button works well).", GH_ParamAccess.item, false);
            inputs[1].Optional = true; inputs[2].Optional = true;
        }

        protected override void RegisterOutputParams(GH_OutputParamManager outputs)
        {
            outputs.AddTextParameter("Files", "F", "The files written.", GH_ParamAccess.list);
            outputs.AddTextParameter("Notes", "Notes", "What was converted or skipped.", GH_ParamAccess.list);
        }

        protected override void SolveInstance(IGH_DataAccess data)
        {
            string path = "", crs = ""; var run = false; var picked = new List<object>();
            if (!data.GetData(0, ref path)) return;
            data.GetDataList(1, picked);
            var ids = picked.Select(o => o is Grasshopper.Kernel.Types.IGH_GeometricGoo g && g.ReferenceID != Guid.Empty ? g.ReferenceID : o is Grasshopper.Kernel.Types.GH_Guid gg ? gg.Value : Guid.TryParse(o?.ToString(), out var parsed) ? parsed : Guid.Empty).Where(g => g != Guid.Empty).ToList(); data.GetData(2, ref crs); data.GetData(3, ref run);
            if (!run) { AddRuntimeMessage(GH_RuntimeMessageLevel.Remark, "Turn Run on to export."); return; }
            try
            {
                var notes = Plugin.Call<System.Collections.Generic.List<string>>("ExportObjects", path, ids, crs ?? "");
                data.SetDataList(0, notes.Where(x => x.StartsWith("file:")).Select(x => x.Substring(5)));
                data.SetDataList(1, notes.Where(x => !x.StartsWith("file:")));
            }
            catch (Exception error) { AddRuntimeMessage(GH_RuntimeMessageLevel.Error, (error as System.Reflection.TargetInvocationException)?.InnerException?.Message ?? error.Message); }
        }
    }
}
