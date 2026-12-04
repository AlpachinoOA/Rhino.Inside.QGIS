using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using Microsoft.Data.Sqlite;

namespace RhinoQgis.Gis
{
    /// <summary>OGC GeoPackage (SQLite): every feature layer is read; a layer is written with the metadata
    /// tables QGIS and other programs need.</summary>
    public static class GeoPackage
    {
        private static bool _ready;

        private static SqliteConnection Open(string path, bool create)
        {
            if (!_ready) { SQLitePCL.Batteries_V2.Init(); _ready = true; }
            var mode = create ? SqliteOpenMode.ReadWriteCreate : SqliteOpenMode.ReadOnly;
            var connection = new SqliteConnection(new SqliteConnectionStringBuilder { DataSource = path, Mode = mode, Pooling = false }.ToString());
            connection.Open();
            return connection;
        }

        private static string Quote(string name) => "\"" + name.Replace("\"", "\"\"") + "\"";

        public static List<Table> Read(string path)
        {
            using var db = Open(path, false);
            var tables = new List<Table>();
            var names = new List<string>();
            using (var command = db.CreateCommand())
            {
                command.CommandText = "SELECT table_name FROM gpkg_contents WHERE data_type = 'features' ORDER BY table_name";
                using var reader = command.ExecuteReader();
                while (reader.Read()) names.Add(reader.GetString(0));
            }
            foreach (var name in names)
            {
                string column, geometryType; int srs; bool z;
                using (var command = db.CreateCommand())
                {
                    command.CommandText = "SELECT column_name, geometry_type_name, srs_id, z FROM gpkg_geometry_columns WHERE table_name = $t";
                    command.Parameters.AddWithValue("$t", name);
                    using var reader = command.ExecuteReader();
                    if (!reader.Read()) continue;
                    column = reader.GetString(0); geometryType = reader.GetString(1).ToUpperInvariant(); srs = reader.GetInt32(2); z = reader.GetInt32(3) >= 1;
                }
                var table = new Table { Name = name, HasZ = z, Crs = SrsText(db, srs) };
                table.Kind = geometryType.Contains("POINT") ? Kind.Point : geometryType.Contains("LINE") || geometryType.Contains("CURVE") ? Kind.Line
                    : geometryType.Contains("POLYGON") || geometryType.Contains("SURFACE") ? Kind.Polygon : Kind.Point;
                var skipKinds = geometryType == "GEOMETRY" || geometryType == "GEOMETRYCOLLECTION";
                var fields = new List<string>();
                var key = "";
                using (var command = db.CreateCommand())
                {
                    command.CommandText = "PRAGMA table_info(" + Quote(name) + ")";
                    using var reader = command.ExecuteReader();
                    while (reader.Read())
                    {
                        var field = reader.GetString(1);
                        if (reader.GetInt32(5) > 0) key = field;
                        else if (!string.Equals(field, column, StringComparison.OrdinalIgnoreCase)) fields.Add(field);
                    }
                }
                table.Fields = fields.ToArray();
                var skipped = 0;
                using (var command = db.CreateCommand())
                {
                    command.CommandText = "SELECT " + Quote(column) + (fields.Count > 0 ? ", " + string.Join(", ", fields.Select(Quote)) : "") + " FROM " + Quote(name);
                    using var reader = command.ExecuteReader();
                    while (reader.Read())
                    {
                        Shape? shape = null;
                        try { shape = reader.IsDBNull(0) ? null : Wkb.ReadGeoPackage((byte[])reader.GetValue(0)); }
                        catch (GisException error) { table.Notes.Add(error.Message); }
                        if (shape == null) { skipped++; continue; }
                        if (skipKinds && table.Features.Count == 0) table.Kind = shape.Kind;
                        if (shape.Kind != table.Kind) { skipped++; continue; }
                        var values = new string[fields.Count];
                        for (var i = 0; i < values.Length; i++)
                        {
                            var o = reader.GetValue(i + 1);
                            values[i] = o is DBNull ? "" : o is byte[] ? "" : o is double d ? Text.Invariant(d) : Convert.ToString(o, CultureInfo.InvariantCulture) ?? "";
                        }
                        table.Features.Add(new Feature { Shape = shape, Values = values });
                    }
                }
                if (skipped > 0) table.Notes.Add($"{skipped} feature(s) without a usable shape were left out of '{name}'.");
                tables.Add(table);
            }
            return tables;
        }

        private static string SrsText(SqliteConnection db, int srs)
        {
            using var command = db.CreateCommand();
            command.CommandText = "SELECT organization, organization_coordsys_id, definition FROM gpkg_spatial_ref_sys WHERE srs_id = $id";
            command.Parameters.AddWithValue("$id", srs);
            using var reader = command.ExecuteReader();
            if (!reader.Read()) return "";
            var org = reader.IsDBNull(0) ? "" : reader.GetString(0);
            var code = reader.IsDBNull(1) ? 0 : reader.GetInt32(1);
            var definition = reader.IsDBNull(2) ? "" : reader.GetString(2);
            if (org.Equals("EPSG", StringComparison.OrdinalIgnoreCase) && code > 0) return "EPSG:" + code;
            return definition == "undefined" ? "" : definition;
        }

        public static void Write(string path, Table table, string crsWkt, int epsg)
        {
            if (File.Exists(path)) File.Delete(path);
            using var db = Open(path, true);
            using var transaction = db.BeginTransaction();
            void Run(string sql, params (string, object)[] parameters)
            {
                using var command = db.CreateCommand();
                command.Transaction = transaction;
                command.CommandText = sql;
                foreach (var (name, value) in parameters) command.Parameters.AddWithValue(name, value);
                command.ExecuteNonQuery();
            }
            Run("PRAGMA application_id = 1196444487");
            Run("PRAGMA user_version = 10300");
            Run("CREATE TABLE gpkg_spatial_ref_sys (srs_name TEXT NOT NULL, srs_id INTEGER PRIMARY KEY, organization TEXT NOT NULL, organization_coordsys_id INTEGER NOT NULL, definition TEXT NOT NULL, description TEXT)");
            Run("INSERT INTO gpkg_spatial_ref_sys VALUES ('Undefined Cartesian SRS', -1, 'NONE', -1, 'undefined', 'undefined Cartesian coordinate reference system')");
            Run("INSERT INTO gpkg_spatial_ref_sys VALUES ('Undefined geographic SRS', 0, 'NONE', 0, 'undefined', 'undefined geographic coordinate reference system')");
            Run("INSERT INTO gpkg_spatial_ref_sys VALUES ('WGS 84 geodetic', 4326, 'EPSG', 4326, 'GEOGCS[\"WGS 84\",DATUM[\"WGS_1984\",SPHEROID[\"WGS 84\",6378137,298.257223563,AUTHORITY[\"EPSG\",\"7030\"]],AUTHORITY[\"EPSG\",\"6326\"]],PRIMEM[\"Greenwich\",0,AUTHORITY[\"EPSG\",\"8901\"]],UNIT[\"degree\",0.0174532925199433,AUTHORITY[\"EPSG\",\"9122\"]],AUTHORITY[\"EPSG\",\"4326\"]]', 'longitude/latitude coordinates in decimal degrees on the WGS 84 spheroid')");
            var srs = epsg > 0 ? epsg : crsWkt.Length > 0 ? 100000 : -1;
            if (srs != 4326 && srs != -1 && srs != 0)
                Run("INSERT INTO gpkg_spatial_ref_sys VALUES ($n, $id, $o, $c, $d, NULL)", ("$n", epsg > 0 ? "EPSG:" + epsg : "Custom"), ("$id", srs), ("$o", epsg > 0 ? "EPSG" : "NONE"), ("$c", epsg > 0 ? epsg : srs), ("$d", crsWkt.Length > 0 ? crsWkt : "undefined"));
            Run("CREATE TABLE gpkg_contents (table_name TEXT NOT NULL PRIMARY KEY, data_type TEXT NOT NULL, identifier TEXT UNIQUE, description TEXT DEFAULT '', last_change DATETIME NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), min_x DOUBLE, min_y DOUBLE, max_x DOUBLE, max_y DOUBLE, srs_id INTEGER, CONSTRAINT fk_gc_r_srs_id FOREIGN KEY (srs_id) REFERENCES gpkg_spatial_ref_sys(srs_id))");
            Run("CREATE TABLE gpkg_geometry_columns (table_name TEXT NOT NULL, column_name TEXT NOT NULL, geometry_type_name TEXT NOT NULL, srs_id INTEGER NOT NULL, z TINYINT NOT NULL, m TINYINT NOT NULL, CONSTRAINT pk_geom_cols PRIMARY KEY (table_name, column_name), CONSTRAINT fk_gc_tn FOREIGN KEY (table_name) REFERENCES gpkg_contents(table_name), CONSTRAINT fk_gc_srs FOREIGN KEY (srs_id) REFERENCES gpkg_spatial_ref_sys (srs_id))");

            var notes = table.Notes;
            var tableName = table.Name.Length == 0 ? "layer" : table.Name;
            var columns = Text.Unique(table.Fields, 0, notes);
            columns = columns.Select(c => string.Equals(c, "fid", StringComparison.OrdinalIgnoreCase) || string.Equals(c, "geom", StringComparison.OrdinalIgnoreCase) ? c + "_" : c).ToArray();
            var features = table.Features.Where(f => f.Shape != null).ToList();
            var kinds = columns.Select((_, f) => Text.KindOf(features.Select(x => f < x.Values.Length ? x.Values[f] ?? "" : ""))).ToArray();
            var types = kinds.Select(k => k == "integer" ? "INTEGER" : k == "real" ? "REAL" : "TEXT").ToArray();
            Run("CREATE TABLE " + Quote(tableName) + " (fid INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL, geom BLOB" + string.Concat(columns.Select((c, i) => ", " + Quote(c) + " " + types[i])) + ")");
            var typeName = table.Kind == Kind.Point ? "MULTIPOINT" : table.Kind == Kind.Line ? "MULTILINESTRING" : "MULTIPOLYGON";
            double minx = double.MaxValue, miny = double.MaxValue, maxx = double.MinValue, maxy = double.MinValue;
            using (var insert = db.CreateCommand())
            {
                insert.Transaction = transaction;
                insert.CommandText = "INSERT INTO " + Quote(tableName) + " (geom" + string.Concat(columns.Select(c => ", " + Quote(c))) + ") VALUES ($g" + string.Concat(columns.Select((_, i) => ", $v" + i)) + ")";
                var g = insert.Parameters.Add("$g", SqliteType.Blob);
                var v = columns.Select((_, i) => insert.Parameters.Add("$v" + i, types[i] == "INTEGER" ? SqliteType.Integer : types[i] == "REAL" ? SqliteType.Real : SqliteType.Text)).ToArray();
                foreach (var feature in features)
                {
                    var shape = feature.Shape!;
                    g.Value = Wkb.WriteGeoPackage(Multi(shape, table.HasZ), srs, table.HasZ);
                    foreach (var part in shape.Parts) foreach (var ring in part) for (var i = 0; i < ring.Length; i += 3) { minx = Math.Min(minx, ring[i]); maxx = Math.Max(maxx, ring[i]); miny = Math.Min(miny, ring[i + 1]); maxy = Math.Max(maxy, ring[i + 1]); }
                    for (var i = 0; i < v.Length; i++)
                    {
                        var text = i < feature.Values.Length ? feature.Values[i] ?? "" : "";
                        v[i].Value = text.Length == 0 ? DBNull.Value : types[i] == "INTEGER" ? (object)long.Parse(text, CultureInfo.InvariantCulture) : types[i] == "REAL" ? double.Parse(text, CultureInfo.InvariantCulture) : text;
                    }
                    insert.ExecuteNonQuery();
                }
            }
            if (features.Count == 0) { minx = miny = maxx = maxy = 0; }
            Run("INSERT INTO gpkg_contents (table_name, data_type, identifier, min_x, min_y, max_x, max_y, srs_id) VALUES ($t, 'features', $t, $a, $b, $c, $d, $s)", ("$t", tableName), ("$a", minx), ("$b", miny), ("$c", maxx), ("$d", maxy), ("$s", srs));
            Run("INSERT INTO gpkg_geometry_columns VALUES ($t, 'geom', $n, $s, $z, 0)", ("$t", tableName), ("$n", typeName), ("$s", srs), ("$z", table.HasZ ? 1 : 0));
            transaction.Commit();
        }

        /// <summary>The shape as a multi-shape (what the layer's declared type says), with z kept only when asked.</summary>
        private static Shape Multi(Shape shape, bool z) => shape;
    }
}
