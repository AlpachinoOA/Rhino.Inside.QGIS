using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using Eto.Drawing;
using Eto.Forms;
using Rhino;
using Rhino.Commands;
using Rhino.DocObjects;
using Rhino.Geometry;
using Rhino.Input.Custom;
using RhinoQgis.Gis;

namespace RhinoQgis
{
    /// <summary>A coordinate frame: numbers in a coordinate system, measured from a point of it (east, north, up of the
    /// zero). The document's frame is its coordinate system and origin; a CAD file in absolute map coordinates has a zero origin.</summary>
    public sealed class Frame
    {
        public string Crs = "";
        public double[] Origin = new double[3];
    }

    public static class Reprojection
    {
        /// <summary>Moves objects from one frame to another: exactly for their points, by a fitted rotation, scale and shift for
        /// the rest (everything is one rigid-and-uniform-scale move, so shapes keep their form). Returns what was done,
        /// including the largest error at the corners of the objects' box.</summary>
        [System.Runtime.CompilerServices.MethodImpl(System.Runtime.CompilerServices.MethodImplOptions.NoInlining)]
        public static string Move(RhinoDoc doc, IList<RhinoObject> objects, Frame from, Frame to)
        {
            if (objects.Count == 0) return "Nothing to move.";
            using var source = Crs.Parse(from.Crs);
            using var target = Crs.Parse(to.Crs);
            if (source.IsGeographic || target.IsGeographic) throw new GisException("Both coordinate systems must be projected, with lengths.");
            var metres = GisProject.MetresPerRhinoUnit(doc);
            double scaleFrom = source.MetresPerUnit / metres, scaleTo = target.MetresPerUnit / metres;
            var same = source.SameAs(target);
            var box = BoundingBox.Empty;
            foreach (var o in objects) box.Union(o.Geometry.GetBoundingBox(true));
            Point3d Exact(Point3d p)
            {
                var map = new[] { from.Origin[0] + p.X / scaleFrom, from.Origin[1] + p.Y / scaleFrom, from.Origin[2] + p.Z / scaleFrom };
                var there = same ? map : Crs.Move(map, source, target);
                return new Point3d((there[0] - to.Origin[0]) * scaleTo, (there[1] - to.Origin[1]) * scaleTo, (there[2] - to.Origin[2]) * scaleTo);
            }
            var centre = box.Center;
            var step = 100.0 / metres;   // 100 metres, to find the rotation and scale
            var q0 = Exact(centre); var q1 = Exact(centre + new Vector3d(step, 0, 0));
            var v = q1 - q0;
            var angle = Math.Atan2(v.Y, v.X);
            var scale = v.Length / step;
            var move = Transform.Translation(new Vector3d(q0.X, q0.Y, q0.Z)) * Transform.Rotation(angle, Vector3d.ZAxis, Point3d.Origin)
                * Transform.Scale(Point3d.Origin, scale) * Transform.Translation(-new Vector3d(centre.X, centre.Y, centre.Z));
            var worst = 0.0;
            foreach (var corner in box.GetCorners())
            {
                var moved = corner; moved.Transform(move);
                worst = Math.Max(worst, moved.DistanceTo(Exact(corner)));
            }
            var undo = doc.BeginUndoRecord("Reproject objects");
            try { foreach (var o in objects) doc.Objects.Transform(o.Id, move, true); }
            finally { doc.EndUndoRecord(undo); }
            doc.Views.Redraw();
            return $"Moved {objects.Count} object(s) from {from.Crs} to {to.Crs}"
                + (same && from.Origin.SequenceEqual(to.Origin) ? "." : $" (largest error {(worst * metres).ToString("0.####", CultureInfo.InvariantCulture)} m).");
        }

        /// <summary>The objects on these layers (and their sublayers).</summary>
        public static List<RhinoObject> OnLayers(RhinoDoc doc, IEnumerable<int> layerIndices)
        {
            var found = new List<RhinoObject>();
            foreach (var index in layerIndices.Distinct())
            {
                var objects = doc.Objects.FindByLayer(doc.Layers[index]);
                if (objects != null) found.AddRange(objects);
            }
            return found;
        }
    }

    /// <summary>The coordinate system a CAD file's numbers are in, and the point they are measured from (empty origin = absolute).</summary>
    internal sealed class FrameDialog : Dialog<bool>
    {
        private readonly CrsPicker _crs = new CrsPicker(false);
        private readonly TextBox _east = new TextBox { Text = "0" }, _north = new TextBox { Text = "0" }, _up = new TextBox { Text = "0" };
        private readonly Label _problem = new Label { TextColor = Colors.Firebrick, Wrap = WrapMode.Word };
        private readonly Button _ok = new Button { Text = "OK" };
        public Frame Result { get; private set; } = new Frame();

        public FrameDialog(string title, string intro, string crs, string okText = "OK")
        {
            Title = title; Padding = new Padding(14); Resizable = false; MinimumSize = new Size(520, 0);
            _crs.Text = crs; _ok.Text = okText;
            var cancel = new Button { Text = "Cancel" };
            cancel.Click += (s, e) => Close(false);
            _ok.Click += (s, e) => { if (Check()) Close(true); };
            _crs.TextChanged += (s, e) => Check();
            foreach (var box in new[] { _east, _north, _up }) box.TextChanged += (s, e) => Check();
            DefaultButton = _ok; AbortButton = cancel;
            var layout = new DynamicLayout { Spacing = new Size(8, 8) };
            layout.AddRow(new Label { Text = intro, Wrap = WrapMode.Word });
            layout.AddRow(new Label { Text = "Coordinate system of the file's numbers" });
            layout.AddRow(_crs);
            layout.AddRow(new Label { Text = "The point the numbers are measured from, in that system (east, north, up). 0, 0, 0 means they are map coordinates." });
            layout.AddRow(new TableLayout(new TableRow(_east, _north, _up)) { Spacing = new Size(6, 0) });
            layout.AddRow(_problem);
            layout.AddRow(new TableLayout(new TableRow(new TableCell(null, true), cancel, _ok)) { Spacing = new Size(8, 0) });
            Content = layout;
            Check();
        }

        private static double Num(TextBox b) => double.TryParse((b.Text ?? "").Trim(), NumberStyles.Float, CultureInfo.InvariantCulture, out var v) ? v : double.NaN;

        private bool Check()
        {
            _problem.Text = "";
            var o = new[] { Num(_east), Num(_north), Num(_up) };
            if (_crs.Text.Trim().Length == 0) { _problem.Text = "Give a coordinate system, for example EPSG:32635."; _ok.Enabled = false; return false; }
            if (o.Any(double.IsNaN)) { _problem.Text = "The origin needs numbers."; _ok.Enabled = false; return false; }
            try
            {
                using var crs = Gis.Crs.Parse(_crs.Text.Trim());
                if (crs.IsGeographic) { _problem.Text = "A projected coordinate system is needed, with lengths."; _ok.Enabled = false; return false; }
            }
            catch (GisException error) { _problem.Text = error.Message; _ok.Enabled = false; return false; }
            Result = new Frame { Crs = _crs.Text.Trim(), Origin = o };
            _ok.Enabled = true;
            return true;
        }
    }

    /// <summary>RQImportCad: a DWG or DXF file comes in through Rhino's own importer and is then placed by the document's
    /// coordinate system, so that it lands where the map files do.</summary>
    [System.Runtime.InteropServices.Guid("e7b24c09-5d1a-4a63-9c38-0f6d2b8a5e17")]
    public class ImportCadCommand : Rhino.Commands.Command
    {
        public override string EnglishName => "RQImportCad";

        protected override Result RunCommand(RhinoDoc doc, RunMode mode)
        {
            string path;
            if (mode == RunMode.Scripted)
            {
                var get = new GetString();
                get.SetCommandPrompt("CAD file to import (.dwg or .dxf)");
                if (get.Get() != Rhino.Input.GetResult.String) return Result.Cancel;
                path = get.StringResult().Trim('"');
            }
            else
            {
                var dialog = new Eto.Forms.OpenFileDialog { Title = "Import a CAD file", MultiSelect = false };
                dialog.Filters.Add(new Eto.Forms.FileFilter("CAD files (*.dwg, *.dxf)", ".dwg", ".dxf"));
                if (dialog.ShowDialog(Rhino.UI.RhinoEtoApp.MainWindow) != Eto.Forms.DialogResult.Ok) return Result.Cancel;
                path = dialog.FileName;
            }
            try
            {
                var project = GisProject.Get(doc);
                if (!project.IsSet)
                {
                    if (mode == RunMode.Scripted) { RhinoApp.WriteLine("This document has no coordinate system yet: run RQProjectCrs first."); return Result.Failure; }
                    var ask = new ProjectCrsDialog(doc);   // not settled yet: ask now
                    if (!ask.ShowModal(Rhino.UI.RhinoEtoApp.MainWindow)) return Result.Cancel;
                    RhinoApp.WriteLine(GisProject.Set(doc, ask.Crs, ask.Origin, ask.WriteAnchor));
                    project = GisProject.Get(doc);
                }
                Frame file;
                if (mode == RunMode.Scripted)
                {
                    var text = Prompt.Ask("Coordinate system the CAD file's numbers are in (empty: the document's, " + project.Crs + ")", "");
                    if (text == null) return Result.Cancel;
                    file = new Frame { Crs = text.Length == 0 ? project.Crs : text };
                }
                else
                {
                    var dialog = new FrameDialog("Place the CAD file", "The file keeps its own numbers; they are moved into this document's coordinate system (" + project.Crs + ").", project.Crs, "Import");
                    if (!dialog.ShowModal(Rhino.UI.RhinoEtoApp.MainWindow)) return Result.Cancel;
                    file = dialog.Result;
                }
                var before = new HashSet<Guid>(doc.Objects.GetObjectList(ObjectType.AnyObject).Select(o => o.Id));
                if (!doc.Import(path)) { RhinoApp.WriteLine("Rhino could not import the file."); return Result.Failure; }
                var added = doc.Objects.GetObjectList(ObjectType.AnyObject).Where(o => !before.Contains(o.Id)).ToList();
                if (added.Count == 0) { RhinoApp.WriteLine("The file brought in no objects."); return Result.Nothing; }
                RhinoApp.WriteLine(Reprojection.Move(doc, added, file, new Frame { Crs = project.Crs, Origin = project.Origin }));
                return Result.Success;
            }
            catch (GisException error)
            {
                RhinoApp.WriteLine("Could not place the CAD file: " + error.Message);
                return Result.Failure;
            }
        }
    }

    /// <summary>RQExportCad: the selected objects are written to a DWG or DXF in map coordinates (or another coordinate system).</summary>
    [System.Runtime.InteropServices.Guid("2f6d8b13-9c47-4e5a-a1d0-7b3c5e8f4a29")]
    public class ExportCadCommand : Rhino.Commands.Command
    {
        public override string EnglishName => "RQExportCad";

        protected override Result RunCommand(RhinoDoc doc, RunMode mode)
        {
            var select = new GetObject();
            select.SetCommandPrompt("Objects to export to a CAD file");
            select.GroupSelect = true;
            select.SubObjectSelect = false;
            if (select.GetMultiple(1, 0) != Rhino.Input.GetResult.Object) return Result.Cancel;
            var objects = select.Objects().Select(o => o.Object()).Where(o => o != null).Cast<RhinoObject>().ToList();
            string path;
            if (mode == RunMode.Scripted)
            {
                var get = new GetString();
                get.SetCommandPrompt("File to write (.dwg or .dxf)");
                if (get.Get() != Rhino.Input.GetResult.String) return Result.Cancel;
                path = get.StringResult().Trim('"');
            }
            else
            {
                var dialog = new Eto.Forms.SaveFileDialog { Title = "Export a CAD file" };
                dialog.Filters.Add(new Eto.Forms.FileFilter("DWG (*.dwg)", ".dwg"));
                dialog.Filters.Add(new Eto.Forms.FileFilter("DXF (*.dxf)", ".dxf"));
                if (dialog.ShowDialog(Rhino.UI.RhinoEtoApp.MainWindow) != Eto.Forms.DialogResult.Ok) return Result.Cancel;
                path = dialog.FileName;
                if (string.IsNullOrEmpty(System.IO.Path.GetExtension(path))) path += dialog.CurrentFilter?.Extensions?.FirstOrDefault() ?? ".dwg";
            }
            try
            {
                var project = GisProject.Get(doc);
                if (!project.IsSet) { RhinoApp.WriteLine("This document has no coordinate system yet: run RQProjectCrs first."); return Result.Failure; }
                Frame file;
                if (mode == RunMode.Scripted)
                {
                    var text = Prompt.Ask("Coordinate system for the file's numbers (empty: the document's, " + project.Crs + ")", "");
                    if (text == null) return Result.Cancel;
                    file = new Frame { Crs = text.Length == 0 ? project.Crs : text };
                }
                else
                {
                    var dialog = new FrameDialog("Export to a CAD file", "The objects are written in map coordinates of this system, so that other programs place them correctly.", project.Crs, "Export");
                    if (!dialog.ShowModal(Rhino.UI.RhinoEtoApp.MainWindow)) return Result.Cancel;
                    file = dialog.Result;
                }
                // copies are moved to the file's frame and written; the document itself is not changed
                var copies = new List<Guid>();
                foreach (var o in objects) { var id = doc.Objects.Add(o.Geometry.Duplicate(), o.Attributes); if (id != Guid.Empty) copies.Add(id); }
                var message = "";
                try
                {
                    var added = copies.Select(id => doc.Objects.FindId(id)).Where(o => o != null).Cast<RhinoObject>().ToList();
                    message = Reprojection.Move(doc, added, new Frame { Crs = project.Crs, Origin = project.Origin }, file);
                    doc.Objects.UnselectAll();
                    foreach (var o in added) doc.Objects.Select(o.Id);
                    if (!doc.ExportSelected(path)) { RhinoApp.WriteLine("Rhino could not write the file."); return Result.Failure; }
                }
                finally
                {
                    doc.Objects.Delete(copies, true);
                    doc.Objects.UnselectAll();
                    foreach (var o in objects) doc.Objects.Select(o.Id);
                    doc.Views.Redraw();
                }
                RhinoApp.WriteLine("Exported " + objects.Count + " object(s) to " + path + ". " + message);
                return Result.Success;
            }
            catch (GisException error)
            {
                RhinoApp.WriteLine("Could not export: " + error.Message);
                return Result.Failure;
            }
        }
    }
}
