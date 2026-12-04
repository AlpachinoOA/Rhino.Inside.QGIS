using System;
using System.Globalization;
using System.Linq;
using Rhino;
using Rhino.Commands;
using Rhino.DocObjects;
using Rhino.Input;
using Rhino.Input.Custom;
using RhinoQgis.Gis;

namespace RhinoQgis
{
    /// <summary>RQImportGis and RQExportGis: shapefiles, GeoJSON and GeoPackages in and out of Rhino, with no QGIS.</summary>
    [System.Runtime.InteropServices.Guid("4b9d7a21-3e56-4c0a-9d18-6a7c2f5e1b83")]
    public class ImportGisCommand : Command
    {
        public override string EnglishName => "RQImportGis";

        protected override Result RunCommand(RhinoDoc doc, RunMode mode)
        {
            string path;
            if (mode == RunMode.Scripted)
            {
                var get = new GetString();
                get.SetCommandPrompt("Map file to import (.shp, .geojson, .gpkg)");
                if (get.Get() != GetResult.String) return Result.Cancel;
                path = get.StringResult().Trim('"');
            }
            else
            {
                var dialog = new Eto.Forms.OpenFileDialog { Title = "Import a map file", MultiSelect = false };
                dialog.Filters.Add(new Eto.Forms.FileFilter("Map files (*.shp, *.geojson, *.json, *.gpkg)", ".shp", ".geojson", ".json", ".gpkg"));
                if (dialog.ShowDialog(Rhino.UI.RhinoEtoApp.MainWindow) != Eto.Forms.DialogResult.Ok) return Result.Cancel;
                path = dialog.FileName;
            }
            if (mode != RunMode.Scripted)   // a window asks for the coordinate systems and where Rhino's 0,0,0 lies
            {
                var message = GisRhino.TryImportAsk(doc, path, true, out var done);
                RhinoApp.WriteLine(message);
                return done ? Result.Success : Result.Failure;
            }
            var options = new GisRhino.ImportOptions();
            var crs = Prompt.Ask("Coordinate system Rhino's numbers use (empty: the file's own, or a UTM zone for longitude/latitude)", doc.Strings.GetValue(GisRhino.ModelCrsKey) ?? "");
            if (crs == null) return Result.Cancel;
            var origin = Prompt.Ask("Where Rhino's 0,0,0 lies in that system, as east,north[,up] (empty: a rounded centre of the data)", "");
            if (origin == null) return Result.Cancel;
            options.ModelCrs = crs;
            options.MakeActive = !GisProject.Get(doc).IsSet;   // the first import settles the document's coordinate system
            if (origin.Length > 0)
            {
                var numbers = origin.Split(new[] { ',', ';', ' ' }, StringSplitOptions.RemoveEmptyEntries).Select(v => double.TryParse(v, NumberStyles.Float, CultureInfo.InvariantCulture, out var n) ? n : double.NaN).ToArray();
                if (numbers.Length < 2 || numbers.Any(double.IsNaN)) { RhinoApp.WriteLine("The origin needs east and north as numbers, for example 500000,4500000."); return Result.Failure; }
                options.Origin = numbers;
            }
            try
            {
                var report = GisRhino.Import(doc, path, options);
                RhinoApp.WriteLine($"Imported {report.Objects} object(s). Rhino's 0,0,0 is at {string.Join(", ", report.Origin.Select(v => v.ToString("0.###", CultureInfo.InvariantCulture)))} in {report.ModelCrs}.");
                foreach (var note in report.Notes.Distinct()) RhinoApp.WriteLine(note);
                return Result.Success;
            }
            catch (Exception error) when (error is GisException || error is System.IO.IOException || error is FormatException)
            {
                RhinoApp.WriteLine("Could not import: " + error.Message);
                return Result.Failure;
            }
        }
    }

    internal static class Prompt
    {
        /// <summary>A line of text with a default; null when cancelled.</summary>
        public static string? Ask(string prompt, string current)
        {
            var get = new GetString();
            get.SetCommandPrompt(prompt);
            if (current.Length > 0) get.SetDefaultString(current);
            get.AcceptNothing(true);
            var result = get.Get();
            return result == GetResult.String ? get.StringResult().Trim() : result == GetResult.Nothing ? current : null;
        }
    }

    [System.Runtime.InteropServices.Guid("8e2c5f10-7a34-4d6b-b0c9-1f3a9d4e6c27")]
    public class ExportGisCommand : Command
    {
        public override string EnglishName => "RQExportGis";

        protected override Result RunCommand(RhinoDoc doc, RunMode mode)
        {
            var select = new GetObject();
            select.SetCommandPrompt("Objects to export (points, curves, flat surfaces and solids)");
            select.GroupSelect = true;
            select.SubObjectSelect = false;
            select.EnableClearObjectsOnEntry(false);
            select.GeometryFilter = Rhino.DocObjects.ObjectType.Point | Rhino.DocObjects.ObjectType.Curve | Rhino.DocObjects.ObjectType.Surface | Rhino.DocObjects.ObjectType.Brep | Rhino.DocObjects.ObjectType.Extrusion;
            if (select.GetMultiple(1, 0) != GetResult.Object) return Result.Cancel;
            var objects = select.Objects().Select(o => o.Object()).Where(o => o != null).Cast<RhinoObject>().ToList();
            string path;
            if (mode == RunMode.Scripted)
            {
                var get = new GetString();
                get.SetCommandPrompt("File to write (.shp, .geojson or .gpkg)");
                if (get.Get() != GetResult.String) return Result.Cancel;
                path = get.StringResult().Trim('"');
            }
            else
            {
                var dialog = new Eto.Forms.SaveFileDialog { Title = "Export a map file" };
                dialog.Filters.Add(new Eto.Forms.FileFilter("Shapefile (*.shp)", ".shp"));
                dialog.Filters.Add(new Eto.Forms.FileFilter("GeoJSON (*.geojson)", ".geojson"));
                dialog.Filters.Add(new Eto.Forms.FileFilter("GeoPackage (*.gpkg)", ".gpkg"));
                if (dialog.ShowDialog(Rhino.UI.RhinoEtoApp.MainWindow) != Eto.Forms.DialogResult.Ok) return Result.Cancel;
                path = dialog.FileName;
                if (string.IsNullOrEmpty(System.IO.Path.GetExtension(path))) path += dialog.CurrentFilter?.Extensions?.FirstOrDefault() ?? ".shp";
            }
            var options = new GisRhino.ExportOptions();
            var model = Prompt.Ask("Coordinate system Rhino's numbers use", doc.Strings.GetValue(GisRhino.ModelCrsKey) ?? "");
            if (model == null) return Result.Cancel;
            var file = Prompt.Ask("Coordinate system of the file to write (empty: the same)", "");
            if (file == null) return Result.Cancel;
            options.ModelCrs = model;
            options.FileCrs = file;
            try
            {
                var report = GisRhino.Export(doc, objects, path, options);
                RhinoApp.WriteLine($"Exported {report.Objects} object(s) to {string.Join(", ", report.Files)}.");
                foreach (var note in report.Notes.Distinct()) RhinoApp.WriteLine(note);
                return Result.Success;
            }
            catch (Exception error) when (error is GisException || error is System.IO.IOException)
            {
                RhinoApp.WriteLine("Could not export: " + error.Message);
                return Result.Failure;
            }
        }
    }
}
