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
            if (!live)
            {
                var preview = Bridge.Call("preview");
                if (!preview.Ok) { Tell(preview.Error); return; }
                if (!preview.Flag("empty") && !Ask(preview.Text("summary") +
                        "\n\nThese changes are applied first, then changes sync automatically. Continue?")) return;
            }
            Run("live", new { on = !live });
        }

        /// <summary>With a link open the file joins it; without one its features become
        /// Rhino objects carrying their values as user text.</summary>
        public static bool ImportShapefile()
        {
            using var dialog = new OpenFileDialog { Title = "Import a shapefile" };
            dialog.Filters.Add(new FileFilter("Shapefile", ".shp"));
            if (dialog.ShowDialog(Rhino.UI.RhinoEtoApp.MainWindow) != DialogResult.Ok) return false;
            var reply = Bridge.Call("import_shapefile", new { path = dialog.FileName });
            var text = reply.Ok ? Reply.TextOf(reply.Data, "report") : reply.Error;
            Rhino.RhinoApp.WriteLine(text);
            Tell(text);
            return reply.Ok;
        }

        public static void OpenLink()
        {
            using var dialog = new OpenFileDialog { Title = "Open a link GeoPackage" };
            dialog.Filters.Add(new FileFilter("GeoPackage", ".gpkg"));
            if (dialog.ShowDialog(Rhino.UI.RhinoEtoApp.MainWindow) == DialogResult.Ok)
                Run("open_link", new { path = dialog.FileName });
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
