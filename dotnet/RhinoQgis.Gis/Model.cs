using System;
using System.Collections.Generic;
using System.Linq;

namespace RhinoQgis.Gis
{
    public enum Kind { Point, Line, Polygon }

    /// <summary>A shape as plain numbers: parts, each with rings; a ring is x,y,z,x,y,z... A point is a part with one
    /// ring of one point; a line is a part with one ring; a polygon part has its outer ring first, then holes
    /// (every ring closed: first point = last point).</summary>
    public sealed class Shape
    {
        public Kind Kind;
        public readonly List<List<double[]>> Parts = new List<List<double[]>>();
        public Shape(Kind kind) { Kind = kind; }

        public int PointCount => Parts.Sum(p => p.Sum(r => r.Length / 3));

        public static Shape Point(double x, double y, double z)
        {
            var shape = new Shape(Kind.Point);
            shape.Parts.Add(new List<double[]> { new[] { x, y, z } });
            return shape;
        }
    }

    public sealed class Feature
    {
        public Shape? Shape;
        public string[] Values = Array.Empty<string>();
    }

    /// <summary>One layer of a file: its kind, its coordinate system, its columns and its features.</summary>
    public sealed class Table
    {
        public string Name = "";
        public string Crs = "";          // "EPSG:32635" or well-known text; empty when the file does not say
        public Kind Kind;
        public bool HasZ = true;
        public string[] Fields = Array.Empty<string>();
        public readonly List<Feature> Features = new List<Feature>();
        public readonly List<string> Notes = new List<string>();   // what could not be carried over, in words
    }

    public sealed class GisException : Exception
    {
        public GisException(string message) : base(message) { }
    }

    internal static class Text
    {
        public static string Invariant(double value) => value.ToString("R", System.Globalization.CultureInfo.InvariantCulture);

        /// <summary>Column names that a format accepts: unique, within the length, never empty.</summary>
        public static string[] Unique(IEnumerable<string> names, int maxLength, List<string> notes)
        {
            var used = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            var result = new List<string>();
            foreach (var original in names)
            {
                var name = new string((original.Length == 0 ? "field" : original).Select(c => char.IsLetterOrDigit(c) || c == '_' ? c : '_').ToArray());
                if (maxLength > 0 && name.Length > maxLength) name = name.Substring(0, maxLength);
                var candidate = name;
                for (var n = 1; !used.Add(candidate); n++)
                {
                    var tail = "_" + n;
                    candidate = (maxLength > 0 && name.Length + tail.Length > maxLength ? name.Substring(0, maxLength - tail.Length) : name) + tail;
                }
                if (candidate != original) notes.Add($"Key '{original}' is called '{candidate}' in the file.");
                result.Add(candidate);
            }
            return result.ToArray();
        }

        /// <summary>"integer", "real" or "text" for a column of values (empty values do not count).</summary>
        public static string KindOf(IEnumerable<string> values)
        {
            var integer = true; var real = true; var any = false;
            foreach (var value in values)
            {
                if (value.Length == 0) continue;
                any = true;
                if (integer && !(long.TryParse(value, System.Globalization.NumberStyles.AllowLeadingSign, System.Globalization.CultureInfo.InvariantCulture, out var l) && l.ToString(System.Globalization.CultureInfo.InvariantCulture) == value)) integer = false;
                if (real && !(double.TryParse(value, System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out var d) && !double.IsNaN(d) && !double.IsInfinity(d) && Invariant(d) == value)) real = false;
                if (!integer && !real) break;
            }
            return !any ? "text" : integer ? "integer" : real ? "real" : "text";
        }
    }
}
