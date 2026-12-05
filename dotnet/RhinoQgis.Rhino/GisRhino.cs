using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using Rhino;
using Rhino.DocObjects;
using Rhino.Geometry;
using RhinoQgis.Gis;

namespace RhinoQgis
{
    /// <summary>Brings GIS files into Rhino and takes Rhino objects out to GIS files, with no QGIS and no link.
    /// Nothing here runs until a command asks for it, so opening Rhino is not slowed down.</summary>
    public static partial class GisRhino
    {
        public const string ModelCrsKey = GisProject.CrsKey, OriginKey = GisProject.OriginKey;

        public sealed class ImportOptions
        {
            public string ModelCrs = "";        // what Rhino's numbers mean; empty: the file's own system (a UTM zone for longitude/latitude)
            public double[]? Origin;            // the model system's position of Rhino's 0,0,0; null: a rounded centre of the data
            public string FileCrs = "";         // when the file does not say
            public string LayerRoot = "GIS";
            public bool MakeActive;             // set the document's coordinate system and Earth Anchor Point from this import
            public bool Replace;                // delete what is on the same layers first, so that an import can be redone
        }

        public sealed class ExportOptions
        {
            public string FileCrs = "";         // the system of the file to write; empty: the model's own
            public string ModelCrs = "";        // what Rhino's numbers mean; empty: what this document remembers
            public double[]? Origin;            // null: what this document remembers, else 0,0,0
            public bool ClosedCurvesAsPolygons = true;
        }

        public sealed class Report
        {
            public int Objects;
            public readonly List<string> Files = new List<string>();
            public readonly List<string> Notes = new List<string>();
            public string ModelCrs = "";
            public double[] Origin = new double[3];
        }

        private static double MetresPerRhinoUnit(RhinoDoc doc) => RhinoMath.UnitScale(doc.ModelUnitSystem, UnitSystem.Meters);

        private static string UtmFor(IEnumerable<Table> tables)
        {
            double x = 0, y = 0; var n = 0;
            foreach (var t in tables) foreach (var f in t.Features) if (f.Shape != null) foreach (var p in f.Shape.Parts) foreach (var r in p) { x += r[0]; y += r[1]; n++; break; }
            if (n == 0) return "EPSG:3857";
            x /= n; y /= n;
            var zone = (int)Math.Floor((x + 180) / 6) + 1;
            return "EPSG:" + ((y >= 0 ? 32600 : 32700) + Math.Min(60, Math.Max(1, zone)));
        }

        // ------------------------------------------------------------------------------------ import

        public static Report Import(RhinoDoc doc, string path, ImportOptions options) => Run(doc, Prepare(path), options);

        /// <summary>Places a file that was read (and perhaps looked at in the import window) into the document.</summary>
        public static Report Run(RhinoDoc doc, Prepared prepared, ImportOptions options)
        {
            var report = new Report();
            var tables = prepared.Tables;
            report.Notes.AddRange(prepared.Notes);
            var fileCrs = options.FileCrs.Length > 0 ? options.FileCrs : prepared.FileCrs;
            if (fileCrs.Length == 0) throw new GisException("The file does not say which coordinate system it uses. Give it (for example EPSG:32635).");
            using var from = Crs.Parse(fileCrs);
            var modelText = options.ModelCrs.Length > 0 ? options.ModelCrs : from.IsGeographic ? UtmFor(tables) : fileCrs;
            using var model = Crs.Parse(modelText);
            if (model.IsGeographic) throw new GisException("Rhino needs a projected coordinate system, with lengths. Choose one such as EPSG:32635.");
            if (!from.SameAs(model)) { Crs.Convert(tables, from, model); report.Notes.Add($"Coordinates were converted from {fileCrs} to {modelText}."); }
            var scale = model.MetresPerUnit / MetresPerRhinoUnit(doc);
            var placement = Placement.Around(tables, scale);
            if (options.Origin != null) { placement.East = options.Origin[0]; placement.North = options.Origin[1]; placement.Up = options.Origin.Length > 2 ? options.Origin[2] : 0; }
            placement.Apply(tables, true);
            report.ModelCrs = modelText;
            report.Origin = new[] { placement.East, placement.North, placement.Up };

            var tolerance = doc.ModelAbsoluteTolerance;
            var undo = doc.BeginUndoRecord("Import GIS file");
            try
            {
                foreach (var table in tables)
                {
                    var layerIndex = Layer(doc, options.LayerRoot + "::" + (table.Name.Length > 0 ? table.Name : "layer"));
                    if (options.Replace)
                    {
                        var removed = Clear(doc, layerIndex);
                        if (removed > 0) report.Notes.Add($"Replaced {removed} object(s) from an earlier import on layer {table.Name}.");
                    }
                    foreach (var feature in table.Features)
                    {
                        if (feature.Shape == null) continue;
                        var attributes = new ObjectAttributes { LayerIndex = layerIndex };
                        for (var i = 0; i < table.Fields.Length && i < feature.Values.Length; i++)
                            if (!string.IsNullOrEmpty(feature.Values[i])) attributes.SetUserString(table.Fields[i], feature.Values[i]);
                        report.Objects += Add(doc, feature.Shape, attributes, tolerance, report.Notes);
                    }
                }
            }
            finally { doc.EndUndoRecord(undo); }
            if (options.MakeActive) report.Notes.Add(GisProject.Set(doc, modelText, report.Origin, true));
            doc.Views.Redraw();
            return report;
        }

        private static int Layer(RhinoDoc doc, string path)
        {
            var existing = doc.Layers.FindByFullPath(path, -1);
            if (existing >= 0) return existing;
            var parentId = Guid.Empty; var current = "";
            foreach (var name in path.Split(new[] { "::" }, StringSplitOptions.RemoveEmptyEntries))
            {
                current = current.Length == 0 ? name : current + "::" + name;
                var index = doc.Layers.FindByFullPath(current, -1);
                if (index < 0)
                {
                    var layer = new Layer { Name = name };
                    if (parentId != Guid.Empty) layer.ParentLayerId = parentId;
                    index = doc.Layers.Add(layer);
                }
                parentId = doc.Layers[index].Id;
            }
            return doc.Layers.FindByFullPath(path, -1);
        }

        /// <summary>For "Open in QGIS" from Rhino on its own: the selected objects become map files (one per kind
        /// of shape) in the coordinate system the document remembers, and their paths come back.
        /// A separate method, so that the map-file library is loaded only when it is really used.</summary>
        [System.Runtime.CompilerServices.MethodImpl(System.Runtime.CompilerServices.MethodImplOptions.NoInlining)]
        public static string TryExport(RhinoDoc doc, IEnumerable<RhinoObject> objects, string path, string modelCrs, List<string> files, out bool ok)
        {
            try
            {
                var report = Export(doc, objects, path, new ExportOptions { ModelCrs = modelCrs });
                files.AddRange(report.Files);
                ok = true;
                return $"Wrote {report.Objects} object(s) to {string.Join(", ", report.Files)}." + (report.Notes.Count > 0 ? "\n" + string.Join("\n", report.Notes.Distinct()) : "");
            }
            catch (Exception error) when (error is GisException || error is System.IO.IOException || error is UnauthorizedAccessException)
            {
                ok = false;
                return "Could not write the map file: " + error.Message;
            }
        }

        private static Point3d P(double[] r, int i) => new Point3d(r[i], r[i + 1], r[i + 2]);

        private static PolylineCurve Line(double[] ring)
        {
            var polyline = new Polyline(ring.Length / 3);
            for (var i = 0; i < ring.Length; i += 3) polyline.Add(P(ring, i));
            return new PolylineCurve(polyline);
        }

        private static int Add(RhinoDoc doc, Shape shape, ObjectAttributes attributes, double tolerance, List<string> notes)
        {
            var made = 0;
            foreach (var part in shape.Parts)
            {
                switch (shape.Kind)
                {
                    case Kind.Point:
                        doc.Objects.AddPoint(P(part[0], 0), attributes); made++;
                        break;
                    case Kind.Line:
                        if (part[0].Length >= 6) { doc.Objects.AddCurve(Line(part[0]), attributes); made++; }
                        break;
                    default:
                        var curves = part.Where(r => r.Length >= 12).Select(Line).ToList();
                        if (curves.Count == 0) break;
                        var breps = Brep.CreatePlanarBreps(curves, Math.Max(tolerance, 1e-9));
                        if (breps != null && breps.Length > 0) { foreach (var brep in breps) { doc.Objects.AddBrep(brep, attributes); made++; } }
                        else
                        {
                            foreach (var curve in curves) { doc.Objects.AddCurve(curve, attributes); made++; }
                            notes.Add("A polygon that is not flat was added as closed curves.");
                        }
                        break;
                }
            }
            return made;
        }

        // ------------------------------------------------------------------------------------ export

        public static Report Export(RhinoDoc doc, IEnumerable<RhinoObject> objects, string path, ExportOptions options)
        {
            var report = new Report();
            var modelText = options.ModelCrs.Length > 0 ? options.ModelCrs : doc.Strings.GetValue(ModelCrsKey) ?? "";
            if (modelText.Length == 0) throw new GisException("This document does not remember a coordinate system. Give the one Rhino's numbers are in (for example EPSG:32635).");
            var origin = options.Origin ?? ParseOrigin(doc.Strings.GetValue(OriginKey)) ?? new double[3];
            using var model = Crs.Parse(modelText);
            if (model.IsGeographic) throw new GisException("Rhino's numbers need a projected coordinate system, with lengths.");
            var placement = new Placement { East = origin[0], North = origin[1], Up = origin.Length > 2 ? origin[2] : 0, Scale = model.MetresPerUnit / MetresPerRhinoUnit(doc) };
            placement.HeightScale = placement.Scale;
            var tolerance = Math.Max(doc.ModelAbsoluteTolerance, 1e-9);

            var tables = new Dictionary<Kind, Table>();
            var rows = new List<(Table table, Feature feature, Dictionary<string, string> pairs)>();
            var skipped = new Dictionary<string, int>();
            var pictures = new List<RhinoObject>();
            foreach (var obj in objects)
            {
                if (obj.IsPictureFrame) { pictures.Add(obj); continue; }   // pictures go out as GeoTIFF files, not as polygons
                var shapes = new List<Shape>();
                foreach (var part in Expand(doc, obj.Geometry, Transform.Identity, 0, report.Notes))
                    { var made = Shapes(part, tolerance, options.ClosedCurvesAsPolygons, report.Notes); if (made != null) shapes.AddRange(made); }
                if (shapes.Count == 0) { var name = obj.Geometry.ObjectType.ToString(); skipped[name] = skipped.TryGetValue(name, out var c) ? c + 1 : 1; continue; }
                foreach (var shape in shapes)
                {
                    if (!tables.TryGetValue(shape.Kind, out var table)) tables[shape.Kind] = table = new Table { Name = shape.Kind == Kind.Point ? "points" : shape.Kind == Kind.Line ? "lines" : "polygons", Kind = shape.Kind };
                    var keys = obj.Attributes.GetUserStrings();
                    var feature = new Feature { Shape = shape };
                    var pairs = keys.AllKeys.Where(k => !k.StartsWith("rq_")).ToDictionary(k => k, k => keys[k] ?? "");
                    if (obj.Geometry is AnnotationBase written && !pairs.ContainsKey("text")) pairs["text"] = written.PlainText ?? "";
                    rows.Add((table, feature, pairs));
                    table.Features.Add(feature);
                }
                report.Objects++;
            }
            // every key seen on a table's objects becomes a column of it
            foreach (var table in tables.Values)
            {
                var mine = rows.Where(r => r.table == table).ToList();
                var keys = mine.SelectMany(r => r.pairs.Keys).Distinct().ToArray();
                table.Fields = keys;
                foreach (var (_, feature, pairs) in mine) feature.Values = keys.Select(k => pairs.TryGetValue(k, out var v) ? v : "").ToArray();
            }
            foreach (var pair in skipped) report.Notes.Add($"{pair.Value} {pair.Key} object(s) were left out: that kind of object has no map shape.");
            if (tables.Count == 0 && pictures.Count == 0) throw new GisException("None of the objects has a shape that can be written to a map file.");

            var list = tables.Values.ToList();
            if (list.Count > 0)
            {
                placement.Apply(list, false);
                // heights are written whenever any is not zero on the map: decided after the origin height is added
                foreach (var t in list) t.HasZ = t.Features.Any(f => f.Shape!.Parts.Any(p => p.Any(r => Enumerable.Range(0, r.Length / 3).Any(i => Math.Abs(r[i * 3 + 2]) > 0))));
                var fileText = options.FileCrs.Length > 0 ? options.FileCrs : modelText;
                Crs? file = null;
                try
                {
                    if (!string.Equals(fileText, modelText, StringComparison.OrdinalIgnoreCase)) { file = Crs.Parse(fileText); Crs.Convert(list, model, file); report.Notes.Add($"Coordinates were converted from {modelText} to {fileText}."); }
                    var target = file ?? model;
                    foreach (var t in list) report.Notes.AddRange(t.Notes);
                    if (System.IO.Path.GetExtension(path).Equals(".gpkg", StringComparison.OrdinalIgnoreCase) && list.Count > 1)
                    {   // a GeoPackage holds one layer per call here: one file per kind
                        foreach (var t in list) report.Files.AddRange(Exchange.Write(System.IO.Path.Combine(System.IO.Path.GetDirectoryName(path) ?? "", System.IO.Path.GetFileNameWithoutExtension(path) + "_" + t.Name + ".gpkg"), new[] { t }, target));
                    }
                    else report.Files.AddRange(Exchange.Write(path, list, target));
                    foreach (var t in list) report.Notes.AddRange(t.Notes.Where(n => !report.Notes.Contains(n)));
                }
                finally { file?.Dispose(); }
            }
            if (pictures.Count > 0) WritePictures(doc, pictures, placement, model, path, report);
            report.ModelCrs = modelText; report.Origin = origin;
            return report;
        }

        /// <summary>Each picture (a level one, turned or not) as a GeoTIFF beside the map file, in the document's coordinate system, placed from
        /// its corners with the same numbers as everything else, so it lands exactly where Rhino's picture is.</summary>
        private static void WritePictures(RhinoDoc doc, List<RhinoObject> pictures, Placement placement, Crs model, string path, Report report, bool stable = false, bool downsample = false)
        {
            var folder = System.IO.Path.GetDirectoryName(path) ?? "";
            var stem = System.IO.Path.GetFileNameWithoutExtension(path);
            var used = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (var obj in pictures)
            {
                var name = string.IsNullOrWhiteSpace(obj.Attributes.Name) ? "picture" : obj.Attributes.Name;
                var file = PictureFile(obj);
                if (file == null) { report.Notes.Add($"Picture '{name}' was left out: its image file was not found."); continue; }
                if (!(obj.Geometry is Brep brep) || brep.Faces.Count != 1) { report.Notes.Add($"Picture '{name}' was left out: only a picture made as one surface can be written."); continue; }
                var face = brep.Faces[0];
                Interval u = face.Domain(0), v = face.Domain(1);
                Point3d topLeft = face.PointAt(u.T0, v.T1), topRight = face.PointAt(u.T1, v.T1), bottomLeft = face.PointAt(u.T0, v.T0);
                var level = Math.Max(topLeft.DistanceTo(topRight), topLeft.DistanceTo(bottomLeft)) * 1e-6 + doc.ModelAbsoluteTolerance;
                if (Math.Abs(topLeft.Z - topRight.Z) > level || Math.Abs(topLeft.Z - bottomLeft.Z) > level)
                { report.Notes.Add($"Picture '{name}' was left out: it is tilted, and a map picture must lie level."); continue; }
                try
                {
                    double[] Map(Point3d p) { var q = new[] { p.X, p.Y, p.Z }; placement.ToMap(q); return q; }
                    double[] a = Map(topLeft), b = Map(topRight), c = Map(bottomLeft);
                    int srcW, srcH;
                    using (var header = System.Drawing.Image.FromFile(file)) { srcW = header.Width; srcH = header.Height; }
                    // a link keeps one file per picture, named by its id, and writes it again only when the picture, its image or the placement changed
                    var target = stable ? System.IO.Path.Combine(folder, stem + "_" + SafeName(name) + "_" + obj.Id.ToString("N").Substring(0, 8) + ".tif")
                                        : System.IO.Path.Combine(folder, stem + "_" + SafeName(name) + ".tif");
                    if (!stable) for (var n = 2; !used.Add(target); n++) target = System.IO.Path.Combine(folder, stem + "_" + SafeName(name) + "_" + n + ".tif");
                    var signature = string.Join("|", new[] { a[0], a[1], b[0], b[1], c[0], c[1], srcW, srcH }.Select(v => Convert.ToString(v, CultureInfo.InvariantCulture)))
                        + "|" + file + "|" + System.IO.File.GetLastWriteTimeUtc(file).Ticks + "|" + model.Text + "|" + (downsample ? "small" : "full");
                    if (stable && System.IO.File.Exists(target) && WrittenAs(target, signature)) { report.Files.Add(target); continue; }
                    if (stable && (long)srcW * srcH > BackgroundPixels)
                    {   // a really large picture is prepared on another thread, so Rhino and QGIS stay responsive; the old file is shown until the new one is ready
                        if (StartBackground(target, signature, file, a, b, c, model.Epsg, model.Epsg <= 0 ? model.Wkt1() : null, downsample))
                            report.Notes.Add($"Picture '{name}' is large: it is prepared in the background and changes in QGIS when it is ready.");
                        if (System.IO.File.Exists(target)) report.Files.Add(target);
                        continue;
                    }
                    var made = Render(file, a, b, c, stable, downsample);
                    GeoTiff.Write(target, made.Width, made.Height, made.Rgba, made.Top, made.Across, made.Down, model);
                    lock (WrittenLock) Written[target] = signature;
                    report.Files.Add(target);
                    report.Objects++;
                }
                catch (Exception error) when (error is ArgumentException || error is System.IO.IOException || error is OutOfMemoryException)
                { report.Notes.Add($"Picture '{name}' was left out: its image could not be read ({error.Message})."); }
            }
            report.Notes.Add($"Pictures are written as GeoTIFF files in {model.Text} (the document's coordinate system), placed exactly where they lie in Rhino.");
        }

        /// <summary>The pixels of a picture and where they lie on the map. A turned picture of a live link is resampled onto the north-up grid
        /// (transparent corners): every map program draws that one the same way, while a rotated GeoTIFF is drawn badly by some. Its place
        /// stays exact. With <paramref name="downsample"/> a picture over 4096 pixels a side is made smaller for QGIS. Uses no Rhino document.</summary>
        private sealed class Rendered { public int Width, Height; public byte[] Rgba = null!; public double[] Top = null!, Across = null!, Down = null!; }

        private const int DownsampleSide = 4096;
        private const long BackgroundPixels = 16_000_000;      // beyond this many pixels a live link writes the picture on another thread

        private static Rendered Render(string file, double[] a, double[] b, double[] c, bool stable, bool downsample)
        {
            var turned = Math.Abs(b[1] - a[1]) > 1e-9 * (Math.Abs(b[0] - a[0]) + 1) || Math.Abs(c[0] - a[0]) > 1e-9 * (Math.Abs(c[1] - a[1]) + 1);
            double[] outTop = { a[0], a[1] }, outAcross = null!, outDown = null!;
            int width, height; byte[] rgba;
            using (var bitmap = new System.Drawing.Bitmap(file))
            {
                var source = bitmap;
                System.Drawing.Bitmap? warped = null;
                try
                {
                    if (stable && turned)
                    {
                        double d(double[] p, double[] q) => Math.Sqrt((p[0] - q[0]) * (p[0] - q[0]) + (p[1] - q[1]) * (p[1] - q[1]));
                        var corners = new[] { a, b, c, new[] { b[0] + c[0] - a[0], b[1] + c[1] - a[1] } };
                        double minX = corners.Min(q => q[0]), maxX = corners.Max(q => q[0]), minY = corners.Min(q => q[1]), maxY = corners.Max(q => q[1]);
                        var pixel = Math.Min(d(a, b) / bitmap.Width, d(a, c) / bitmap.Height);      // the picture's own resolution
                        pixel = Math.Max(pixel, Math.Max(maxX - minX, maxY - minY) / DownsampleSide);       // never more than 4096 pixels a side
                        var ow = Math.Max(1, (int)Math.Ceiling((maxX - minX) / pixel)); var oh = Math.Max(1, (int)Math.Ceiling((maxY - minY) / pixel));
                        warped = new System.Drawing.Bitmap(ow, oh, System.Drawing.Imaging.PixelFormat.Format32bppArgb);
                        using (var g = System.Drawing.Graphics.FromImage(warped))
                        {
                            g.Clear(System.Drawing.Color.Transparent);
                            g.InterpolationMode = System.Drawing.Drawing2D.InterpolationMode.HighQualityBicubic;
                            g.PixelOffsetMode = System.Drawing.Drawing2D.PixelOffsetMode.Half;
                            g.CompositingMode = System.Drawing.Drawing2D.CompositingMode.SourceCopy;
                            float w = bitmap.Width, h = bitmap.Height;
                            g.Transform = new System.Drawing.Drawing2D.Matrix(
                                (float)((b[0] - a[0]) / (w * pixel)), (float)(-(b[1] - a[1]) / (w * pixel)),
                                (float)((c[0] - a[0]) / (h * pixel)), (float)(-(c[1] - a[1]) / (h * pixel)),
                                (float)((a[0] - minX) / pixel), (float)((maxY - a[1]) / pixel));
                            g.DrawImage(bitmap, new System.Drawing.RectangleF(0, 0, w, h));
                        }
                        source = warped;
                        outTop = new[] { minX, maxY }; outAcross = new[] { pixel, 0.0 }; outDown = new[] { 0.0, -pixel };
                    }
                    else if (stable && downsample && Math.Max(bitmap.Width, bitmap.Height) > DownsampleSide)
                    {
                        var k = (double)DownsampleSide / Math.Max(bitmap.Width, bitmap.Height);
                        warped = new System.Drawing.Bitmap(Math.Max(1, (int)Math.Round(bitmap.Width * k)), Math.Max(1, (int)Math.Round(bitmap.Height * k)), System.Drawing.Imaging.PixelFormat.Format32bppArgb);
                        using (var g = System.Drawing.Graphics.FromImage(warped))
                        {
                            g.InterpolationMode = System.Drawing.Drawing2D.InterpolationMode.HighQualityBicubic;
                            g.PixelOffsetMode = System.Drawing.Drawing2D.PixelOffsetMode.Half;
                            g.CompositingMode = System.Drawing.Drawing2D.CompositingMode.SourceCopy;
                            g.DrawImage(bitmap, new System.Drawing.Rectangle(0, 0, warped.Width, warped.Height), 0, 0, bitmap.Width, bitmap.Height, System.Drawing.GraphicsUnit.Pixel);
                        }
                        source = warped;
                    }
                    width = source.Width; height = source.Height;
                    var data = source.LockBits(new System.Drawing.Rectangle(0, 0, width, height), System.Drawing.Imaging.ImageLockMode.ReadOnly, System.Drawing.Imaging.PixelFormat.Format32bppArgb);
                    try
                    {
                        var bgra = new byte[Math.Abs(data.Stride) * height];
                        System.Runtime.InteropServices.Marshal.Copy(data.Scan0, bgra, 0, bgra.Length);
                        rgba = new byte[width * height * 4];
                        for (var row = 0; row < height; row++)
                            for (var col = 0; col < width; col++)
                            {
                                var from = row * data.Stride + col * 4; var to = (row * width + col) * 4;
                                rgba[to] = bgra[from + 2]; rgba[to + 1] = bgra[from + 1]; rgba[to + 2] = bgra[from]; rgba[to + 3] = bgra[from + 3];
                            }
                    }
                    finally { source.UnlockBits(data); }
                }
                finally { warped?.Dispose(); }
            }
            outAcross ??= new[] { (b[0] - a[0]) / width, (b[1] - a[1]) / width };
            outDown ??= new[] { (c[0] - a[0]) / height, (c[1] - a[1]) / height };
            return new Rendered { Width = width, Height = height, Rgba = rgba, Top = outTop, Across = outAcross, Down = outDown };
        }

        private static readonly object WrittenLock = new object();
        private static readonly HashSet<string> Running = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        private static readonly Dictionary<string, string> Failed = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        private static int _backgroundDone;

        private static bool WrittenAs(string target, string signature) { lock (WrittenLock) return Written.TryGetValue(target, out var before) && before == signature; }

        /// <summary>True once after a picture written on another thread is ready (so the link looks at its pictures again).</summary>
        internal static bool TakeBackgroundDone() => System.Threading.Interlocked.Exchange(ref _backgroundDone, 0) == 1;

        /// <summary>Writes one large picture on another thread: to a temporary file first, so QGIS never reads half a file. One run per picture;
        /// a newer state of the same picture waits for the next look. False when nothing was started.</summary>
        private static bool StartBackground(string target, string signature, string file, double[] a, double[] b, double[] c, int epsg, string? wkt, bool downsample)
        {
            lock (WrittenLock)
            {
                if (Running.Contains(target)) return false;
                if (Failed.TryGetValue(target, out var bad) && bad == signature) return false;      // it failed once; not again until something changes
                Running.Add(target);
            }
            System.Threading.Tasks.Task.Run(() =>
            {
                var temp = target + ".part";
                try
                {
                    var made = Render(file, a, b, c, true, downsample);
                    GeoTiff.Write(temp, made.Width, made.Height, made.Rgba, made.Top, made.Across, made.Down, epsg, wkt);
                    System.IO.File.Copy(temp, target, true);
                    if (System.IO.File.Exists(temp + ".aux.xml")) System.IO.File.Copy(temp + ".aux.xml", target + ".aux.xml", true);
                    lock (WrittenLock) Written[target] = signature;
                }
                catch (Exception) { lock (WrittenLock) Failed[target] = signature; }      // a background thread has no caller to tell; the picture just stays as it was
                finally
                {
                    try { System.IO.File.Delete(temp); System.IO.File.Delete(temp + ".aux.xml"); } catch (System.IO.IOException) { }
                    lock (WrittenLock) Running.Remove(target);
                    System.Threading.Interlocked.Exchange(ref _backgroundDone, 1);
                }
            });
            return true;
        }

        private static readonly Dictionary<string, string> Written = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);

        /// <summary>For a live link: every picture of the document as a GeoTIFF in the folder, placed exactly where it lies in Rhino
        /// (the link's coordinate system and origin). Files first (prefixed "file:"), then notes.</summary>
        public static List<string> WritePicturesForLink(RhinoDoc doc, string folder, string crsText, double[] origin, bool downsample = false)
        {
            var pictures = doc.Objects.Where(o => o.IsPictureFrame && !o.IsDeleted && !o.IsHidden && string.IsNullOrEmpty(o.Attributes.GetUserString("rq_raster"))).ToList();
            var result = new List<string>();
            if (pictures.Count == 0) return result;
            using var model = Crs.Parse(crsText);
            var scale = model.MetresPerUnit / MetresPerRhinoUnit(doc);
            var placement = new Placement { East = origin[0], North = origin[1], Up = origin.Length > 2 ? origin[2] : 0, Scale = scale, HeightScale = scale };
            System.IO.Directory.CreateDirectory(folder);
            var report = new Report();
            WritePictures(doc, pictures, placement, model, System.IO.Path.Combine(folder, "picture.x"), report, true, downsample);
            result.AddRange(report.Files.Select(f => "file:" + f));
            result.AddRange(report.Notes.Where(n => n.StartsWith("Picture")));
            return result;
        }

        private static string SafeName(string name)
        {
            var bad = System.IO.Path.GetInvalidFileNameChars();
            var clean = new string(name.Select(ch => bad.Contains(ch) || ch == ' ' ? '_' : ch).ToArray());
            return clean.Length == 0 ? "picture" : clean;
        }

        private static string? PictureFile(RhinoObject obj)
        {
            var material = obj.GetMaterial(true);
            if (material == null) return null;
            foreach (var texture in material.GetTextures() ?? new Rhino.DocObjects.Texture[0])
            {
                var path = texture.FileReference?.FullPath ?? "";
                if (path.Length > 0 && System.IO.File.Exists(path)) return path;
            }
            return null;
        }

        private static double[]? ParseOrigin(string? text) => GisProject.ParseOrigin(text);

        private static double[] Flat(Polyline polyline, bool close)
        {
            var points = polyline.ToList();
            if (close && points.Count > 0 && points[0].DistanceTo(points[points.Count - 1]) > 0) points.Add(points[0]);
            var flat = new double[points.Count * 3];
            for (var i = 0; i < points.Count; i++) { flat[i * 3] = points[i].X; flat[i * 3 + 1] = points[i].Y; flat[i * 3 + 2] = points[i].Z; }
            return flat;
        }

        private static Polyline? Trace(Curve curve, double tolerance, List<string> notes)
        {
            if (curve.TryGetPolyline(out var exact)) return exact;
            var approximated = curve.ToPolyline(0, 0, 0.1, 0, 0, tolerance, 0, 0, true);
            if (approximated == null || !approximated.TryGetPolyline(out var polyline)) return null;
            var note = $"Curves that are not straight were cut into short straight pieces within {tolerance.ToString("G3", CultureInfo.InvariantCulture)} model units.";
            if (!notes.Contains(note)) notes.Add(note);
            return polyline;
        }

        /// <summary>Blocks opened into their geometry, placed where they sit in the model; other geometry as it is.</summary>
        private static IEnumerable<GeometryBase> Expand(RhinoDoc doc, GeometryBase geometry, Transform place, int depth, List<string> notes)
        {
            if (geometry is InstanceReferenceGeometry reference)
            {
                var definition = doc.InstanceDefinitions.FindId(reference.ParentIdefId);
                if (definition == null || depth > 16) yield break;
                var note = "Blocks were opened: each of their objects is written with the block's attributes.";
                if (!notes.Contains(note)) notes.Add(note);
                foreach (var inner in definition.GetObjects())
                    foreach (var part in Expand(doc, inner.Geometry, place * reference.Xform, depth + 1, notes)) yield return part;
                yield break;
            }
            var copy = geometry is Extrusion extrusion ? extrusion.ToBrep() : geometry.Duplicate();
            if (copy == null) yield break;
            if (!place.IsIdentity && !copy.Transform(place)) yield break;
            yield return copy;
        }

        /// <summary>One polygon per mesh face, with the heights the mesh has.</summary>
        private static void AddMeshFaces(Shape shape, Mesh mesh)
        {
            for (var i = 0; i < mesh.Faces.Count; i++)
            {
                var f = mesh.Faces[i];
                var corners = f.IsQuad ? new[] { f.A, f.B, f.C, f.D } : new[] { f.A, f.B, f.C };
                var ring = new double[(corners.Length + 1) * 3];
                for (var k = 0; k <= corners.Length; k++) { var v = mesh.Vertices[corners[k % corners.Length]]; ring[k * 3] = v.X; ring[k * 3 + 1] = v.Y; ring[k * 3 + 2] = v.Z; }
                shape.Parts.Add(new List<double[]> { ring });
            }
        }

        private static Shape? MeshShape(Mesh mesh, List<string> notes)
        {
            var shape = new Shape(Kind.Polygon);
            AddMeshFaces(shape, mesh);
            var note = "Meshes and SubDs are written as one 3D polygon per mesh face.";
            if (shape.Parts.Count > 0 && !notes.Contains(note)) notes.Add(note);
            return shape.Parts.Count == 0 ? null : shape;
        }

        /// <summary>The map shapes of one Rhino geometry, or null when it has none.</summary>
        private static List<Shape>? Shapes(GeometryBase geometry, double tolerance, bool closedAsPolygons, List<string> notes)
        {
            switch (geometry)
            {
                case Rhino.Geometry.Point point: return new List<Shape> { Shape.Point(point.Location.X, point.Location.Y, point.Location.Z) };
                case Curve curve:
                {
                    var polyline = Trace(curve, tolerance, notes);
                    if (polyline == null || polyline.Count < 2) return null;
                    if (closedAsPolygons && curve.IsClosed && curve.IsPlanar(tolerance) && polyline.Count >= 4)
                    {
                        var polygon = new Shape(Kind.Polygon); polygon.Parts.Add(new List<double[]> { Flat(polyline, true) });
                        return new List<Shape> { polygon };
                    }
                    var line = new Shape(Kind.Line); line.Parts.Add(new List<double[]> { Flat(polyline, false) });
                    return new List<Shape> { line };
                }
                case Extrusion extrusion: return Shapes(extrusion.ToBrep(), tolerance, closedAsPolygons, notes);
                case Mesh mesh: { var made = MeshShape(mesh, notes); return made == null ? null : new List<Shape> { made }; }
                case SubD subd: { var mesh = Mesh.CreateFromSubD(subd, 3); if (mesh == null) return null; var made = MeshShape(mesh, notes); return made == null ? null : new List<Shape> { made }; }
                case Surface surface: { var brep = surface.ToBrep(); return brep == null ? null : Shapes(brep, tolerance, closedAsPolygons, notes); }
                case TextDot dot: return new List<Shape> { Shape.Point(dot.Point.X, dot.Point.Y, dot.Point.Z) };
                case PointCloud cloud: return cloud.GetPoints().Select(p => Shape.Point(p.X, p.Y, p.Z)).ToList();
                case Hatch hatch:
                {
                    var shape = new Shape(Kind.Polygon);
                    var rings = new List<double[]>();
                    foreach (var curve in (hatch.Get3dCurves(true) ?? new Curve[0]).Concat(hatch.Get3dCurves(false) ?? new Curve[0]))
                    {
                        var polyline = Trace(curve, tolerance, notes);
                        if (polyline != null && polyline.Count >= 4) rings.Add(Flat(polyline, true));
                    }
                    if (rings.Count == 0) return null;
                    shape.Parts.Add(rings);
                    return new List<Shape> { shape };
                }
                case Brep brep:
                {
                    var shape = new Shape(Kind.Polygon);
                    var curved = false;
                    foreach (var face in brep.Faces)
                    {
                        if (face.IsPlanar(tolerance))
                        {   // exact outline and holes
                            var rings = new List<double[]>();
                            foreach (var loop in face.Loops.OrderBy(l => l.LoopType == BrepLoopType.Outer ? 0 : 1))
                            {
                                if (loop.LoopType != BrepLoopType.Outer && loop.LoopType != BrepLoopType.Inner) continue;
                                var loopCurve = loop.To3dCurve();
                                var polyline = loopCurve == null ? null : Trace(loopCurve, tolerance, notes);
                                if (polyline != null && polyline.Count >= 4) rings.Add(Flat(polyline, true));
                            }
                            if (rings.Count > 0) shape.Parts.Add(rings);
                        }
                        else
                        {   // curved: small flat pieces whose corners lie on the surface
                            using var piece = face.DuplicateFace(false);
                            var meshes = piece == null ? null : Mesh.CreateFromBrep(piece, MeshingParameters.QualityRenderMesh);
                            if (meshes != null) foreach (var mesh in meshes) { AddMeshFaces(shape, mesh); curved = true; }
                        }
                    }
                    if (curved) { var note = "Curved faces are written as small flat 3D polygons whose corners lie on the surface."; if (!notes.Contains(note)) notes.Add(note); }
                    return shape.Parts.Count == 0 ? null : new List<Shape> { shape };
                }
                case Leader leader:
                {
                    var points = leader.Points3D;
                    if (points == null || points.Length < 2) return null;
                    var line = new Shape(Kind.Line);
                    var flat = new double[points.Length * 3];
                    for (var i = 0; i < points.Length; i++) { flat[i * 3] = points[i].X; flat[i * 3 + 1] = points[i].Y; flat[i * 3 + 2] = points[i].Z; }
                    line.Parts.Add(new List<double[]> { flat });
                    return new List<Shape> { line };
                }
                case AnnotationBase annotation:
                {   // text and dimensions: a point where they are, with their text in a "text" field
                    var at = annotation.Plane.Origin;
                    var note = "Text and dimensions are written as a point with their text in the field 'text'.";
                    if (!notes.Contains(note)) notes.Add(note);
                    return new List<Shape> { Shape.Point(at.X, at.Y, at.Z) };
                }
                default: return null;
            }
        }
    }
}
