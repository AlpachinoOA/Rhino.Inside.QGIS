using System.Runtime.InteropServices;
using Rhino;
using Rhino.Commands;
using Rhino.PlugIns;
using Rhino.UI;

// the plug-in identity that Rhino records
[assembly: Guid("d2c4b7a1-5e90-4c3e-8f21-9a6b1d7e40c8")]

namespace RhinoQgis
{
    /// <summary>A file import plug-in, so that Rhino's Import command offers shapefiles. It
    /// also registers the panel; commands work as in any plug-in.</summary>
    public class RqPlugin : FileImportPlugIn
    {
        public override PlugInLoadTime LoadTime => PlugInLoadTime.WhenNeeded;

        protected override LoadReturnCode OnLoad(ref string errorMessage)
        {
            Panels.RegisterPanel(this, typeof(RqPanel), "QGIS Link", PanelIcon.Make());
            return LoadReturnCode.Success;
        }

        protected override Rhino.PlugIns.FileTypeList AddFileTypes(Rhino.FileIO.FileReadOptions options)
        {
            var types = new Rhino.PlugIns.FileTypeList();
            types.AddFileType("ESRI Shapefile (*.shp)", "shp");
            return types;
        }

        protected override bool ReadFile(string filename, int index, RhinoDoc doc, Rhino.FileIO.FileReadOptions options)
        {
            if (!Bridge.Connected)
            {
                RhinoApp.WriteLine("Importing a shapefile needs QGIS: open Rhino from the QGIS Rhino.Inside panel.");
                return false;
            }
            var reply = Bridge.Call("import_shapefile", new { path = filename });
            var report = reply.Ok ? Reply.TextOf(reply.Data, "report") : reply.Error;
            RhinoApp.WriteLine(report);
            // problems must be seen, not only written to the command line
            if (!reply.Ok || report.Contains("problem") || report.Contains("not imported")) Actions.Tell(report);
            return reply.Ok;
        }
    }

    public abstract class RqCommand : Command
    {
        protected override Result RunCommand(RhinoDoc doc, RunMode mode)
        {
            if (!Bridge.Connected)
            {
                RhinoApp.WriteLine("QGIS is not connected. Start Rhino from the QGIS Rhino.Inside panel.");
                return Result.Failure;
            }
            return Execute();
        }

        protected abstract Result Execute();

        protected static Result Done(bool ok) => ok ? Result.Success : Result.Failure;
    }

    public class RQPanel : RqCommand
    {
        public override string EnglishName => "RQPanel";
        protected override Result RunCommand(RhinoDoc doc, RunMode mode)
        {
            Panels.OpenPanel(typeof(RqPanel).GUID);  // useful even when QGIS is not connected
            return Result.Success;
        }
        protected override Result Execute() => Result.Success;
    }

    public class RQPush : RqCommand
    {
        public override string EnglishName => "RQPush";
        protected override Result Execute() => Done(Actions.Transfer("push"));
    }

    public class RQPull : RqCommand
    {
        public override string EnglishName => "RQPull";
        protected override Result Execute() => Done(Actions.Transfer("pull"));
    }

    public class RQPause : RqCommand
    {
        public override string EnglishName => "RQPause";
        protected override Result Execute() { Actions.ToggleLive(); return Result.Success; }
    }

    public class RQSelectInQgis : RqCommand
    {
        public override string EnglishName => "RQSelectInQgis";
        protected override Result Execute() => Done(Actions.Run("select_in_qgis", new { zoom = false }));
    }

    public class RQZoomQgis : RqCommand
    {
        public override string EnglishName => "RQZoomQgis";
        protected override Result Execute() => Done(Actions.Run("select_in_qgis", new { zoom = true }));
    }

    public class RQLink : RqCommand
    {
        public override string EnglishName => "RQLink";
        protected override Result Execute() { Actions.OpenLink(); return Result.Success; }
    }

    public class RQUnlink : RqCommand
    {
        public override string EnglishName => "RQUnlink";
        // closing keeps all data on both sides
        protected override Result Execute() => Done(Actions.Run("close_link"));
    }

    public class RQImportShp : RqCommand
    {
        public override string EnglishName => "RQImportShp";
        protected override Result Execute() => Done(Actions.ImportShapefile());
    }

    public class RQDiagnostics : RqCommand
    {
        public override string EnglishName => "RQDiagnostics";
        protected override Result Execute() { Actions.ExportDiagnostics(); return Result.Success; }
    }
}
