using System.Collections.Generic;
using System.Linq;
using Eto.Forms;

namespace RhinoQgis
{
    /// <summary>Actions shared by the panel and the RQ commands, including their questions.</summary>
    internal static class Actions
    {
        private const string Title = "QGIS Link";

        public static void Tell(string message) => MessageBox.Show(message, Title);

        public static bool Ask(string message, bool defaultNo = false) =>
            MessageBox.Show(message, Title, MessageBoxButtons.YesNo, MessageBoxType.Question,
                defaultNo ? MessageBoxDefaultButton.No : MessageBoxDefaultButton.Yes) == DialogResult.Yes;

        /// <summary>Runs a bridge command and shows why it failed, if it did.</summary>
        public static bool Run(string command, object? arguments = null)
        {
            var reply = Bridge.Call(command, arguments);
            if (!reply.Ok) Tell(reply.Error);
            return reply.Ok;
        }

        /// <summary>Push or pull. A mass deletion is confirmed before it happens.</summary>
        public static bool Transfer(string command)
        {
            var reply = Bridge.Call(command, new { confirmed = false });
            if (reply.Confirm.Length > 0)
            {
                if (!Ask(reply.Confirm + "\n\nContinue and delete?", defaultNo: true)) return false;
                reply = Bridge.Call(command, new { confirmed = true });
            }
            if (!reply.Ok) Tell(reply.Error);
            return reply.Ok;
        }

        public static void ToggleLive()
        {
            var state = Bridge.Call("state");
            if (!state.Ok) { Tell(state.Error); return; }
            var live = Reply.TextOf(state.Data.GetProperty("state"), "status") == "live";
            var agreed = false;
            if (!live)
            {
                var preview = Bridge.Call("preview");
                if (!preview.Ok) { Tell(preview.Error); return; }
                if (!preview.Flag("empty") && !Ask(preview.Text("summary") +
                        "\n\nThese changes are applied first, then changes sync automatically. Continue?")) return;
                agreed = !preview.Flag("empty");   // the first comparison applies what was shown instead of pausing again
            }
            Run("live", new { on = !live, confirmed = agreed });
        }

        /// <summary>Any map file: a shapefile joins the open QGIS link (its features become a linked layer);
        /// anything else, and a shapefile with no QGIS, becomes Rhino objects with their values as user text,
        /// with no QGIS needed.</summary>
        public static bool ImportMapFile()
        {
            using var dialog = new OpenFileDialog { Title = "Import a map file" };
            dialog.Filters.Add(new FileFilter("Map files (*.shp, *.geojson, *.json, *.gpkg)", ".shp", ".geojson", ".json", ".gpkg"));
            dialog.Filters.Add(new FileFilter("Shapefile (*.shp)", ".shp"));
            dialog.Filters.Add(new FileFilter("GeoJSON (*.geojson, *.json)", ".geojson", ".json"));
            dialog.Filters.Add(new FileFilter("GeoPackage (*.gpkg)", ".gpkg"));
            if (dialog.ShowDialog(Rhino.UI.RhinoEtoApp.MainWindow) != DialogResult.Ok) return false;
            return ImportFile(dialog.FileName, Rhino.RhinoDoc.ActiveDoc);
        }

        public static bool ImportFile(string path, Rhino.RhinoDoc doc)
        {
            if (path.EndsWith(".shp", System.StringComparison.OrdinalIgnoreCase) && Bridge.Connected)
            {
                var reply = Bridge.Call("import_shapefile", new { path });
                var text = reply.Ok ? Reply.TextOf(reply.Data, "report") : reply.Error;
                Rhino.RhinoApp.WriteLine(text);
                // problems must be seen, not only written to the command line
                if (!reply.Ok || text.Contains("problem") || text.Contains("not imported")) Tell(text);
                return reply.Ok;
            }
            var message = GisRhino.TryImportAsk(doc, path, true, out var ok);
            Rhino.RhinoApp.WriteLine(message);
            if (!ok) Tell(message);
            return ok;
        }

        public static bool ImportShapefile() => ImportMapFile();

        /// <summary>The panel's "QGIS" button. With Rhino opened from QGIS it brings that QGIS forward. Rhino on its own
        /// starts QGIS, with the selected objects written to a map file and loaded in it when there are any.
        /// (A Rhino on its own cannot be linked live: for that, start Rhino from QGIS.)</summary>
        public static void OpenQgis()
        {
            if (Bridge.Connected) { Run("show_qgis"); return; }
            var script = QgisLauncher.Find();
            if (script == null) { Tell("QGIS was not found. Install QGIS 3.40 first."); return; }
            var doc = Rhino.RhinoDoc.ActiveDoc;
            var selected = doc.Objects.GetSelectedObjects(false, false).ToList();
            var files = new List<string>();
            if (selected.Count > 0)
            {
                var crs = doc.Strings.GetValue(GisRhino.ModelCrsKey) ?? "";
                if (crs.Length == 0)
                {
                    Rhino.UI.Dialogs.ShowEditBox("Open in QGIS", "Which coordinate system do Rhino's numbers use? For example EPSG:32635", "", false, out crs);
                    crs = (crs ?? "").Trim();
                    if (crs.Length == 0) return;
                }
                var path = AskSavePath("Save the selected objects for QGIS", System.IO.Path.GetFileNameWithoutExtension(doc.Name ?? "") is { Length: > 0 } n ? n + "-for-qgis.gpkg" : "for-qgis.gpkg", ".gpkg", "GeoPackage");
                if (path == null) return;
                var message = GisRhino.TryExport(doc, selected, path, crs, files, out var ok);
                Rhino.RhinoApp.WriteLine(message);
                if (!ok) { Tell(message); return; }
            }
            QgisLauncher.Start(script, files);
            Rhino.RhinoApp.WriteLine(files.Count > 0 ? "QGIS is starting with your objects loaded." : "QGIS is starting.");
        }

        public static void OpenLink()
        {
            using var dialog = new OpenFileDialog { Title = "Open a link GeoPackage" };
            dialog.Filters.Add(new FileFilter("GeoPackage", ".gpkg"));
            if (dialog.ShowDialog(Rhino.UI.RhinoEtoApp.MainWindow) != DialogResult.Ok) return;
            var reply = Bridge.Call("open_link", new { path = dialog.FileName });
            var offer = reply.Text("offer");
            if (offer.Length > 0) { if (Ask(offer)) Run(reply.Text("offer_command")); }   // switch the units, or bring QGIS's features into this model
            else if (!reply.Ok) Tell(reply.Error);
        }

        public static string? AskSavePath(string title, string name, string extension, string label)
        {
            using var dialog = new SaveFileDialog { Title = title, FileName = name };
            dialog.Filters.Add(new FileFilter(label, extension));
            if (dialog.ShowDialog(Rhino.UI.RhinoEtoApp.MainWindow) != DialogResult.Ok) return null;
            var path = dialog.FileName;
            return path.EndsWith(extension, System.StringComparison.OrdinalIgnoreCase) ? path : path + extension;
        }

        public static void ExportDiagnostics()
        {
            var path = AskSavePath("Export diagnostics", "rhino-inside-diagnostics.zip", ".zip", "ZIP");
            if (path != null) Run("diagnostics", new { path });
        }
    }
}
