using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;

namespace RhinoQgis.Gis
{
    /// <summary>Where Rhino's 0,0,0 lies in the model's coordinate system, and how many Rhino units make one
    /// unit of that system: the same rule as a link, rhino = (map - origin) x scale.</summary>
    public sealed class Placement
    {
        public double East, North, Up;
        public double Scale = 1.0;      // Rhino units per unit of the model coordinate system (horizontal)
        public double HeightScale = 1.0;

        public void ToModel(double[] ring)
        {
            for (var i = 0; i < ring.Length; i += 3)
            {
                ring[i] = (ring[i] - East) * Scale; ring[i + 1] = (ring[i + 1] - North) * Scale; ring[i + 2] = (ring[i + 2] - Up) * HeightScale;
            }
        }

        public void ToMap(double[] ring)
        {
            for (var i = 0; i < ring.Length; i += 3)
            {
                ring[i] = ring[i] / Scale + East; ring[i + 1] = ring[i + 1] / Scale + North; ring[i + 2] = ring[i + 2] / HeightScale + Up;
            }
        }

        public void Apply(IEnumerable<Table> tables, bool toModel)
        {
            foreach (var table in tables) foreach (var feature in table.Features)
                    if (feature.Shape != null) foreach (var part in feature.Shape.Parts) foreach (var ring in part) { if (toModel) ToModel(ring); else ToMap(ring); }
        }

        /// <summary>A rounded centre of the data, so that the origin is easy to read and keep.</summary>
        public static Placement Around(IEnumerable<Table> tables, double scale)
        {
            double x0 = double.MaxValue, y0 = double.MaxValue, x1 = double.MinValue, y1 = double.MinValue; var any = false;
            foreach (var table in tables) foreach (var feature in table.Features) if (feature.Shape != null)
                        foreach (var part in feature.Shape.Parts) foreach (var ring in part)
                                for (var i = 0; i < ring.Length; i += 3) { any = true; x0 = Math.Min(x0, ring[i]); x1 = Math.Max(x1, ring[i]); y0 = Math.Min(y0, ring[i + 1]); y1 = Math.Max(y1, ring[i + 1]); }
            if (!any) return new Placement { Scale = scale, HeightScale = scale };
            var step = Math.Abs(x1) + Math.Abs(y1) > 1000 ? 100.0 : 1.0;   // whole hundreds for projected metres, whole units for small numbers
            return new Placement { East = Math.Round((x0 + x1) / 2 / step) * step, North = Math.Round((y0 + y1) / 2 / step) * step, Scale = scale, HeightScale = scale };
        }
    }

    public static class Exchange
    {
        public static readonly string[] Extensions = { ".shp", ".geojson", ".json", ".gpkg" };

        public static bool Supports(string path) => Extensions.Contains(Path.GetExtension(path).ToLowerInvariant());

        public static List<Table> Read(string path)
        {
            switch (Path.GetExtension(path).ToLowerInvariant())
            {
                case ".shp": return new List<Table> { Shapefile.Read(path) };
                case ".geojson": case ".json": return GeoJson.Read(path);
                case ".gpkg": return GeoPackage.Read(path);
                default: throw new GisException("Rhino can read .shp, .geojson, .json and .gpkg files, not '" + Path.GetExtension(path) + "'.");
            }
        }

        /// <summary>Writes the tables to files: one file for GeoPackage; for the other formats, one per table
        /// (named after it when there is more than one). Returns the files written.</summary>
        public static List<string> Write(string path, IList<Table> tables, Crs? crs)
        {
            var written = new List<string>();
            var wkt = crs?.Wkt1() ?? "";
            var extension = Path.GetExtension(path).ToLowerInvariant();
            foreach (var table in tables) table.Crs = crs?.Text ?? table.Crs;
            if (extension == ".gpkg")
            {
                // one file can hold every layer: written one after the other into a copy of the first
                var first = tables[0];
                GeoPackage.Write(path, first, wkt, crs?.Epsg ?? 0);
                written.Add(path);
                if (tables.Count > 1) throw new GisException("A GeoPackage is written one layer at a time here; write the other layers to other files.");
                return written;
            }
            foreach (var table in tables)
            {
                var target = tables.Count == 1 ? path : Path.Combine(Path.GetDirectoryName(path) ?? "", Path.GetFileNameWithoutExtension(path) + "_" + table.Name + extension);
                if (extension == ".shp") Shapefile.Write(target, table, wkt);
                else if (extension == ".geojson" || extension == ".json") GeoJson.Write(target, table, crs != null);
                else throw new GisException("Rhino can write .shp, .geojson and .gpkg files, not '" + extension + "'.");
                written.Add(target);
            }
            return written;
        }
    }
}
