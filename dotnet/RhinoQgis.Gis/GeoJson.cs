using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.Json;

namespace RhinoQgis.Gis
{
    /// <summary>GeoJSON: one table per kind of shape found (a file may mix points, lines and polygons).</summary>
    public static class GeoJson
    {
        public static List<Table> Read(string path)
        {
            using var document = JsonDocument.Parse(File.ReadAllBytes(path), new JsonDocumentOptions { AllowTrailingCommas = true, CommentHandling = JsonCommentHandling.Skip });
            var root = document.RootElement;
            var crs = "EPSG:4326";   // GeoJSON's own rule
            if (root.TryGetProperty("crs", out var named) && named.TryGetProperty("properties", out var props) && props.TryGetProperty("name", out var name))
                crs = Authority(name.GetString() ?? "") ?? crs;
            var features = new List<JsonElement>();
            switch (root.GetProperty("type").GetString())
            {
                case "FeatureCollection": features.AddRange(root.GetProperty("features").EnumerateArray()); break;
                case "Feature": features.Add(root); break;
                default: features.Add(JsonDocument.Parse("{\"geometry\":" + root.GetRawText() + "}").RootElement.Clone()); break;
            }
            var keys = new List<string>();
            var seen = new HashSet<string>();
            foreach (var f in features)
                if (f.TryGetProperty("properties", out var p) && p.ValueKind == JsonValueKind.Object)
                    foreach (var property in p.EnumerateObject()) if (seen.Add(property.Name)) keys.Add(property.Name);
            var tables = new Dictionary<Kind, Table>();
            var skipped = 0;
            foreach (var f in features)
            {
                if (!f.TryGetProperty("geometry", out var g) || g.ValueKind != JsonValueKind.Object) { skipped++; continue; }
                var shape = Geometry(g);
                if (shape == null) { skipped++; continue; }
                if (!tables.TryGetValue(shape.Kind, out var table))
                    tables[shape.Kind] = table = new Table { Name = System.IO.Path.GetFileNameWithoutExtension(path) + (tables.Count > 0 ? "_" + shape.Kind.ToString().ToLowerInvariant() : ""), Kind = shape.Kind, Crs = crs, Fields = keys.ToArray(), HasZ = false };
                var values = new string[keys.Count];
                if (f.TryGetProperty("properties", out var props2) && props2.ValueKind == JsonValueKind.Object)
                    for (var i = 0; i < keys.Count; i++)
                        if (props2.TryGetProperty(keys[i], out var v)) values[i] = v.ValueKind == JsonValueKind.Null ? "" : v.ValueKind == JsonValueKind.String ? v.GetString() ?? "" : v.ValueKind == JsonValueKind.True ? "true" : v.ValueKind == JsonValueKind.False ? "false" : v.GetRawText();
                for (var i = 0; i < values.Length; i++) values[i] ??= "";
                table.Features.Add(new Feature { Shape = shape, Values = values });
                if (shape.Parts.Any(part => part.Any(r => Has3d(r)))) table.HasZ = true;
            }
            if (skipped > 0) foreach (var t in tables.Values) t.Notes.Add($"{skipped} feature(s) without a usable shape were left out.");
            return tables.Values.ToList();
        }

        private static bool Has3d(double[] ring) { for (var i = 2; i < ring.Length; i += 3) if (ring[i] != 0) return true; return false; }

        private static string? Authority(string name)
        {
            var upper = name.ToUpperInvariant();
            var at = upper.LastIndexOf("EPSG");
            if (at < 0) return upper.Contains("CRS84") ? "EPSG:4326" : null;
            var digits = new string(upper.Substring(at + 4).SkipWhile(c => !char.IsDigit(c)).TakeWhile(char.IsDigit).ToArray());
            return digits.Length > 0 ? "EPSG:" + digits : null;
        }

        private static double[] Position(JsonElement e)
        {
            var n = e.GetArrayLength();
            if (n < 2) throw new GisException("A position needs two numbers.");
            return new[] { e[0].GetDouble(), e[1].GetDouble(), n > 2 ? e[2].GetDouble() : 0.0 };
        }

        private static double[] Path(JsonElement e)
        {
            var result = new double[e.GetArrayLength() * 3];
            var i = 0;
            foreach (var p in e.EnumerateArray()) { var q = Position(p); result[i++] = q[0]; result[i++] = q[1]; result[i++] = q[2]; }
            return result;
        }

        private static Shape? Geometry(JsonElement g)
        {
            var type = g.GetProperty("type").GetString();
            if (type == "GeometryCollection") throw new GisException("A GeometryCollection is not supported.");
            if (!g.TryGetProperty("coordinates", out var c) || c.ValueKind != JsonValueKind.Array || c.GetArrayLength() == 0) return null;
            Shape shape;
            switch (type)
            {
                case "Point": shape = new Shape(Kind.Point); shape.Parts.Add(new List<double[]> { Position(c) }); break;
                case "MultiPoint": shape = new Shape(Kind.Point); foreach (var p in c.EnumerateArray()) shape.Parts.Add(new List<double[]> { Position(p) }); break;
                case "LineString": shape = new Shape(Kind.Line); shape.Parts.Add(new List<double[]> { Path(c) }); break;
                case "MultiLineString": shape = new Shape(Kind.Line); foreach (var l in c.EnumerateArray()) shape.Parts.Add(new List<double[]> { Path(l) }); break;
                case "Polygon": shape = new Shape(Kind.Polygon); shape.Parts.Add(c.EnumerateArray().Select(Path).ToList()); break;
                case "MultiPolygon": shape = new Shape(Kind.Polygon); foreach (var poly in c.EnumerateArray()) shape.Parts.Add(poly.EnumerateArray().Select(Path).ToList()); break;
                default: throw new GisException("Unknown GeoJSON geometry '" + type + "'.");
            }
            return shape;
        }

        public static void Write(string path, Table table, bool writeCrs)
        {
            var sb = new StringBuilder();
            sb.Append("{\"type\":\"FeatureCollection\"");
            if (writeCrs && table.Crs.StartsWith("EPSG:") && table.Crs != "EPSG:4326")
                sb.Append(",\"crs\":{\"type\":\"name\",\"properties\":{\"name\":\"urn:ogc:def:crs:EPSG::" + table.Crs.Substring(5) + "\"}}");
            sb.Append(",\"features\":[\n");
            var kinds = table.Fields.Select((_, f) => Text.KindOf(table.Features.Select(x => f < x.Values.Length ? x.Values[f] ?? "" : ""))).ToArray();
            var first = true;
            foreach (var feature in table.Features.Where(x => x.Shape != null))
            {
                if (!first) sb.Append(",\n");
                first = false;
                sb.Append("{\"type\":\"Feature\",\"geometry\":");
                Shape(sb, feature.Shape!, table.HasZ);
                sb.Append(",\"properties\":{");
                for (var f = 0; f < table.Fields.Length; f++)
                {
                    if (f > 0) sb.Append(',');
                    var value = f < feature.Values.Length ? feature.Values[f] ?? "" : "";
                    sb.Append(JsonSerializer.Serialize(table.Fields[f])).Append(':');
                    if (value.Length == 0) sb.Append("null");
                    else if (kinds[f] == "integer" || kinds[f] == "real") sb.Append(value);
                    else sb.Append(JsonSerializer.Serialize(value));
                }
                sb.Append("}}");
            }
            sb.Append("\n]}\n");
            File.WriteAllText(path, sb.ToString(), new UTF8Encoding(false));
        }

        private static void Pos(StringBuilder sb, double[] a, int i, bool z)
        {
            sb.Append('[').Append(Text.Invariant(a[i])).Append(',').Append(Text.Invariant(a[i + 1]));
            if (z) sb.Append(',').Append(Text.Invariant(a[i + 2]));
            sb.Append(']');
        }

        private static void Path(StringBuilder sb, double[] ring, bool z)
        {
            sb.Append('[');
            for (var i = 0; i < ring.Length; i += 3) { if (i > 0) sb.Append(','); Pos(sb, ring, i, z); }
            sb.Append(']');
        }

        private static void Shape(StringBuilder sb, Shape shape, bool z)
        {
            var multi = shape.Parts.Count > 1;
            string name = shape.Kind == Kind.Point ? "Point" : shape.Kind == Kind.Line ? "LineString" : "Polygon";
            sb.Append("{\"type\":\"").Append(multi ? "Multi" + name : name).Append("\",\"coordinates\":");
            if (multi) sb.Append('[');
            for (var p = 0; p < shape.Parts.Count; p++)
            {
                if (p > 0) sb.Append(',');
                var part = shape.Parts[p];
                if (shape.Kind == Kind.Point) Pos(sb, part[0], 0, z);
                else if (shape.Kind == Kind.Line) Path(sb, part[0], z);
                else { sb.Append('['); for (var r = 0; r < part.Count; r++) { if (r > 0) sb.Append(','); Path(sb, part[r], z); } sb.Append(']'); }
            }
            if (multi) sb.Append(']');
            sb.Append('}');
        }
    }
}
