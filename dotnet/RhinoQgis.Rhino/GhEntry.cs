using System;
using System.Collections.Generic;
using System.Linq;
using Rhino;
using Rhino.DocObjects;

namespace RhinoQgis
{
    /// <summary>Plain-typed doors for the Grasshopper components (a separate assembly, which calls these by name).
    /// Each returns the notes; the first entry is the count of objects or the files written.</summary>
    public static class GhEntry
    {
        public static List<string> ImportFile(string path, string fileCrs)
        {
            var doc = RhinoDoc.ActiveDoc;
            var project = GisProject.Get(doc);
            var report = GisRhino.Import(doc, path, new GisRhino.ImportOptions
            {
                FileCrs = fileCrs ?? "", ModelCrs = project.Crs, Origin = project.IsSet ? project.Origin : null,
                MakeActive = !project.IsSet, Replace = true,
            });
            doc.Views.Redraw();
            var result = new List<string> { report.Objects.ToString() };
            result.AddRange(report.Notes);
            return result;
        }

        /// <summary>Files first (prefixed "file:"), then notes.</summary>
        public static List<string> ExportObjects(string path, List<Guid> ids, string fileCrs)
        {
            var doc = RhinoDoc.ActiveDoc;
            var objects = ids.Count > 0
                ? ids.Select(id => doc.Objects.FindId(id)).Where(o => o != null).Cast<RhinoObject>().ToList()
                : doc.Objects.GetSelectedObjects(false, false).ToList();
            if (objects.Count == 0) throw new InvalidOperationException("No objects: give ids or select some in Rhino.");
            var report = GisRhino.Export(doc, objects, path, new GisRhino.ExportOptions { FileCrs = fileCrs ?? "" });
            return report.Files.Select(f => "file:" + f).Concat(report.Notes).ToList();
        }

        private static bool _watching, _dirty = true;

        /// <summary>True once after any picture was added, changed, moved, turned, scaled or deleted (and at first), so that a live link
        /// writes pictures again only when it must.</summary>
        public static bool PicturesDirty()
        {
            if (!_watching)
            {
                _watching = true;
                void Mark(RhinoObject? o) { if (o != null && o.IsPictureFrame) _dirty = true; }
                RhinoDoc.AddRhinoObject += (s, e) => Mark(e.TheObject);
                RhinoDoc.DeleteRhinoObject += (s, e) => Mark(e.TheObject);
                RhinoDoc.UndeleteRhinoObject += (s, e) => Mark(e.TheObject);
                RhinoDoc.ModifyObjectAttributes += (s, e) => Mark(e.RhinoObject);
                RhinoDoc.ReplaceRhinoObject += (s, e) => { Mark(e.OldRhinoObject); Mark(e.NewRhinoObject); };
            }
            if (GisRhino.TakeBackgroundDone()) _dirty = true;
            var was = _dirty;
            _dirty = false;
            return was;
        }

        /// <summary>For a live link: the document's pictures as GeoTIFF files in the folder (files prefixed "file:", then notes).</summary>
        public static List<string> PicturesForLink(string folder, string crs, double[] origin, bool downsample) =>
            GisRhino.WritePicturesForLink(RhinoDoc.ActiveDoc, folder, crs, origin, downsample);
    }
}