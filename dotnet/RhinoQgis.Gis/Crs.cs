using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.RegularExpressions;
using SharpProj;
using SharpProj.Proj;

namespace RhinoQgis.Gis
{
    /// <summary>A coordinate system and the conversion between two of them, by PROJ (the same engine QGIS uses),
    /// so the numbers match QGIS's. Loaded only when a conversion is asked for.</summary>
    public sealed class Crs : IDisposable
    {
        private static ProjContext? _context;
        private readonly CoordinateReferenceSystem _native;

        public string Text { get; }
        public bool IsGeographic { get; }
        /// <summary>Metres in one unit of the horizontal axes (1 for metres, 0.3048 for feet), 0 for angles.</summary>
        public double MetresPerUnit { get; }
        public string Name => _native.Name ?? Text;

        private static ProjContext Context()
        {
            if (_context == null)
            {
                // proj.db sits next to SharpProj.dll, where it looks first. No environment variable is set: inside
                // QGIS that would change where QGIS itself finds its own PROJ data.
                _context = new ProjContext();
            }
            return _context;
        }

        private Crs(string text, CoordinateReferenceSystem native)
        {
            Text = text;
            _native = native;
            IsGeographic = native.Type == ProjType.GeographicCrs || native.Type == ProjType.Geographic2DCrs || native.Type == ProjType.Geographic3DCrs;
            var wkt = native.AsWellKnownText(new WktOptions { WktType = WktType.WKT2_2019, SingleLine = true }) ?? "";
            var unit = Regex.Match(wkt, @"LENGTHUNIT\[""[^""]*"",\s*([0-9.eE+-]+)");
            MetresPerUnit = IsGeographic ? 0 : unit.Success ? double.Parse(unit.Groups[1].Value, System.Globalization.CultureInfo.InvariantCulture) : 1.0;
        }

        /// <summary>"EPSG:32635", "ESRI:102100", well-known text (also from a .prj file), or a PROJ string.</summary>
        public static Crs Parse(string text)
        {
            text = (text ?? "").Trim();
            if (text.Length == 0) throw new GisException("No coordinate system was given.");
            CoordinateReferenceSystem native;
            try
            {
                if (text.StartsWith("EPSG:", StringComparison.OrdinalIgnoreCase) && int.TryParse(text.Substring(5), out var code))
                    native = CoordinateReferenceSystem.CreateFromEpsg(code, Context());
                else if (text.Contains("[") || text.StartsWith("{"))
                    native = CoordinateReferenceSystem.CreateFromWellKnownText(text, Context());
                else
                    native = CoordinateReferenceSystem.Create(text, Context());
            }
            catch (Exception error)
            {
                throw new GisException("The coordinate system '" + (text.Length > 60 ? text.Substring(0, 60) + "..." : text) + "' is not known: " + error.Message);
            }
            return new Crs(text, native);
        }

        /// <summary>Well-known text for a file that stores it (a .prj, a GeoPackage definition).</summary>
        public string Wkt1() => _native.AsWellKnownText(new WktOptions { WktType = WktType.WKT1_GDAL, SingleLine = false }) ?? "";

        /// <summary>The EPSG number when this system is one, else 0.</summary>
        public int Epsg => Text.StartsWith("EPSG:", StringComparison.OrdinalIgnoreCase) && int.TryParse(Text.Substring(5), out var n) ? n : 0;

        public bool SameAs(Crs other) => Text.Equals(other.Text, StringComparison.OrdinalIgnoreCase) || _native.IsEquivalentTo(other._native);

        /// <summary>Moves every point of the tables from one system to another, in place. East and north always come first.</summary>
        public static void Convert(IEnumerable<Table> tables, Crs from, Crs to)
        {
            if (from.SameAs(to)) return;
            // copies: the transform takes ownership of what it is made from and disposes it with itself
            using var transform = CoordinateTransform.Create(from._native.Clone().WithNormalizedAxis(), to._native.Clone().WithNormalizedAxis());
            Move(tables, transform);
        }

        private static void Move(IEnumerable<Table> tables, CoordinateTransform transform)
        {
            foreach (var table in tables)
                foreach (var feature in table.Features)
                {
                    if (feature.Shape == null) continue;
                    foreach (var part in feature.Shape.Parts)
                        foreach (var ring in part)
                            for (var i = 0; i < ring.Length; i += 3)
                            {
                                var moved = transform.Apply(new PPoint(ring[i], ring[i + 1], ring[i + 2]));
                                if (!Sane(moved.X) || !Sane(moved.Y)) throw new GisException("Some coordinates cannot be converted: they lie outside the area where this coordinate system is defined. Check the coordinate system and the origin.");
                                ring[i] = moved.X; ring[i + 1] = moved.Y; ring[i + 2] = double.IsNaN(moved.Z) || double.IsInfinity(moved.Z) ? ring[i + 2] : moved.Z;
                            }
                }
        }

        /// <summary>False for infinity, not-a-number and the huge sentinel PROJ returns when a point cannot be converted.</summary>
        public static bool Sane(double value) => !double.IsNaN(value) && !double.IsInfinity(value) && Math.Abs(value) < 1e12;

        /// <summary>One point from one system to another (east/north or longitude/latitude first, then the height).</summary>
        public static double[] Move(double[] xyz, Crs from, Crs to)
        {
            var table = new Table { Kind = Kind.Point };
            var shape = Shape.Point(xyz[0], xyz[1], xyz.Length > 2 ? xyz[2] : 0.0);
            table.Features.Add(new Feature { Shape = shape });
            Convert(new[] { table }, from, to);
            return shape.Parts[0][0];
        }

        public void Dispose() => _native.Dispose();
    }
}
