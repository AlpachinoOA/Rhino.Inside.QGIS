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
    /// <summary>The coordinate system of a Rhino document: an EPSG code (or other definition) and where Rhino's 0,0,0 lies in
    /// it, kept in the document and tied to Rhino's Earth Anchor Point. Map files, DWG and DXF files and Grasshopper all use
    /// it, so everything lands in one place and can be reprojected. Shared by the Rhino plug-in and the Grasshopper components.</summary>
    public sealed class ProjectCrs
    {
        public string Crs = "";
        public double[] Origin = new double[3];       // east, north, up of Rhino's 0,0,0 in Crs
        public double Latitude, Longitude, Elevation; // of Rhino's 0,0,0, when known
        public bool HasAnchor;
        public bool IsSet => Crs.Length > 0;
    }

    public static class GisProject
    {
        public const string CrsKey = "RhinoQgis.Gis.ModelCrs", OriginKey = "RhinoQgis.Gis.Origin";

        public static double MetresPerRhinoUnit(RhinoDoc doc) => RhinoMath.UnitScale(doc.ModelUnitSystem, UnitSystem.Meters);

        public static double[]? ParseOrigin(string? text)
        {
            if (string.IsNullOrWhiteSpace(text)) return null;
            var parts = text.Split(',');
            if (parts.Length < 2) return null;
            var values = parts.Select(p => double.TryParse(p, NumberStyles.Float, CultureInfo.InvariantCulture, out var v) ? v : double.NaN).ToArray();
            return values.Any(v => double.IsNaN(v) || double.IsInfinity(v)) ? null : values.Length == 2 ? new[] { values[0], values[1], 0.0 } : values;
        }

        /// <summary>An Earth Anchor Point with real numbers: a latitude within 90 degrees and a longitude within 180.</summary>
        private static bool Sane(EarthAnchorPoint a) => Crs.Sane(a.EarthBasepointLatitude) && Crs.Sane(a.EarthBasepointLongitude) && Math.Abs(a.EarthBasepointLatitude) <= 90 && Math.Abs(a.EarthBasepointLongitude) <= 180;

        /// <summary>What the document says now. An Earth Anchor Point that someone else set is reported, not used.</summary>
        public static ProjectCrs Get(RhinoDoc doc)
        {
            var project = new ProjectCrs { Crs = (doc.Strings.GetValue(CrsKey) ?? "").Trim() };
            var origin = ParseOrigin(doc.Strings.GetValue(OriginKey));
            if (origin != null && project.Crs.Length > 0) project.Origin = origin;
            var anchor = doc.EarthAnchorPoint;
            if (anchor != null && (anchor.EarthBasepointLatitude != 0 || anchor.EarthBasepointLongitude != 0) && Sane(anchor))
            {
                project.HasAnchor = true;
                project.Latitude = anchor.EarthBasepointLatitude; project.Longitude = anchor.EarthBasepointLongitude; project.Elevation = anchor.EarthBasepointElevation;
            }
            return project;
        }

        /// <summary>A suggestion from Rhino's own Earth Anchor Point: the UTM zone of its latitude and longitude, and where
        /// Rhino's 0,0,0 then lies in it. Null when the document has no Earth Anchor Point.</summary>
        public static ProjectCrs? FromAnchor(RhinoDoc doc)
        {
            var anchor = doc.EarthAnchorPoint;
            if (anchor == null || (anchor.EarthBasepointLatitude == 0 && anchor.EarthBasepointLongitude == 0) || !Sane(anchor)) return null;
            double lat = anchor.EarthBasepointLatitude, lon = anchor.EarthBasepointLongitude;
            var zone = Math.Min(60, Math.Max(1, (int)Math.Floor((lon + 180) / 6) + 1));
            var text = "EPSG:" + ((lat >= 0 ? 32600 : 32700) + zone);
            using var utm = Crs.Parse(text);
            using var geographic = Crs.Parse("EPSG:4326");
            var map = Crs.Move(new[] { lon, lat, 0.0 }, geographic, utm);
            // the anchor lies at the model base point, which need not be Rhino's 0,0,0
            var scale = utm.MetresPerUnit / MetresPerRhinoUnit(doc);
            var b = anchor.ModelBasePoint;
            return new ProjectCrs
            {
                Crs = text, Origin = new[] { map[0] - b.X / scale, map[1] - b.Y / scale, anchor.EarthBasepointElevation - b.Z / scale },
                Latitude = lat, Longitude = lon, Elevation = anchor.EarthBasepointElevation, HasAnchor = true,
            };
        }

        /// <summary>Makes this the document's coordinate system and, when asked, writes Rhino's Earth Anchor Point from it
        /// (latitude and longitude of Rhino's 0,0,0, and the direction of true north in the model). Returns what was done.</summary>
        public static string Set(RhinoDoc doc, string crsText, double[] origin, bool writeAnchor)
        {
            crsText = (crsText ?? "").Trim();
            if (crsText.Length == 0) throw new GisException("Give the coordinate system, for example EPSG:32635.");
            if (origin == null || origin.Length < 2) throw new GisException("The origin needs east and north.");
            var up = origin.Length > 2 ? origin[2] : 0.0;
            using var crs = Crs.Parse(crsText);
            if (crs.IsGeographic) throw new GisException("Rhino needs a projected coordinate system, with lengths. Choose one such as EPSG:32635.");
            if (origin.Any(v => !Crs.Sane(v))) throw new GisException("The origin needs real numbers for east, north and up.");
            using (var geographicCheck = Crs.Parse("EPSG:4326"))
            {
                var check = Crs.Move(new[] { origin[0], origin[1], up }, crs, geographicCheck);
                if (!Crs.Sane(check[0]) || !Crs.Sane(check[1]) || Math.Abs(check[1]) > 90 || Math.Abs(check[0]) > 180)
                    throw new GisException($"The point {origin[0].ToString("0.###", CultureInfo.InvariantCulture)}, {origin[1].ToString("0.###", CultureInfo.InvariantCulture)} is outside the area where {crsText} is defined. Choose an origin inside it.");
            }
            doc.Strings.SetString(CrsKey, crsText);
            doc.Strings.SetString(OriginKey, string.Join(",", new[] { origin[0], origin[1], up }.Select(v => v.ToString("R", CultureInfo.InvariantCulture))));
            var message = $"Coordinate system {crsText}; Rhino's 0,0,0 is at {origin[0].ToString("0.###", CultureInfo.InvariantCulture)}, {origin[1].ToString("0.###", CultureInfo.InvariantCulture)}, {up.ToString("0.###", CultureInfo.InvariantCulture)}.";
            if (!writeAnchor) return message;
            using var geographic = Crs.Parse("EPSG:4326");
            var at = Crs.Move(new[] { origin[0], origin[1], up }, crs, geographic);
            // true north in the model: a step north along the meridian, back in the projected system
            var north = Crs.Move(new[] { at[0], at[1] + 0.001, 0.0 }, geographic, crs);
            var direction = new Vector3d(north[0] - origin[0], north[1] - origin[1], 0);
            if (direction.IsTiny()) direction = Vector3d.YAxis;
            direction.Unitize();
            var anchor = doc.EarthAnchorPoint ?? new EarthAnchorPoint();
            anchor.EarthBasepointLatitude = at[1];
            anchor.EarthBasepointLongitude = at[0];
            anchor.EarthBasepointElevation = up;
            anchor.EarthBasepointElevationZero = up == 0 ? BasepointZero.GroundLevel : BasepointZero.MeanSeaLevel;
            anchor.ModelBasePoint = Point3d.Origin;
            anchor.ModelNorth = direction;
            anchor.ModelEast = new Vector3d(direction.Y, -direction.X, 0);
            doc.EarthAnchorPoint = anchor;
            var convergence = Math.Atan2(direction.X, direction.Y) * 180 / Math.PI;
            return message + $" Earth Anchor Point set to latitude {at[1].ToString("0.######", CultureInfo.InvariantCulture)}, longitude {at[0].ToString("0.######", CultureInfo.InvariantCulture)}; true north lies {convergence.ToString("0.####", CultureInfo.InvariantCulture)} degrees from the grid north of the model.";
        }
    }
}
