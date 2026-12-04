using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using Microsoft.Data.Sqlite;

namespace RhinoQgis.Gis
{
    /// <summary>The EPSG coordinate systems PROJ knows, searchable by number or words. Read from proj.db, which sits next to
    /// SharpProj.dll; nothing is loaded until the first search.</summary>
    public static class CrsCatalog
    {
        public sealed class Entry
        {
            public int Code;
            public string Name = "";
            public bool Geographic;
            public string Text => "EPSG:" + Code.ToString(CultureInfo.InvariantCulture);
            public override string ToString() => $"{Code}   {Name}{(Geographic ? "  (longitude/latitude)" : "")}";
        }

        private static bool _ready;

        private static SqliteConnection Open()
        {
            if (!_ready) { SQLitePCL.Batteries_V2.Init(); _ready = true; }
            var folder = Path.GetDirectoryName(typeof(SharpProj.CoordinateReferenceSystem).Assembly.Location) ?? "";
            var path = Path.Combine(folder, "proj.db");
            if (!File.Exists(path)) throw new GisException("The coordinate system list (proj.db) was not found next to the plug-in.");
            var connection = new SqliteConnection(new SqliteConnectionStringBuilder { DataSource = path, Mode = SqliteOpenMode.ReadOnly, Pooling = false }.ToString());
            connection.Open();
            return connection;
        }

        /// <summary>Systems whose name contains every word, or whose number starts with the text. Projected ones (lengths) and,
        /// when asked, longitude/latitude ones. Empty when nothing matches or the list cannot be read.</summary>
        public static List<Entry> Search(string text, bool includeGeographic, int max = 40)
        {
            var words = (text ?? "").Replace("EPSG:", "", StringComparison.OrdinalIgnoreCase).Split(new[] { ' ', ',', ';' }, StringSplitOptions.RemoveEmptyEntries);
            var found = new List<Entry>();
            if (words.Length == 0) return found;
            try
            {
                using var connection = Open();
                foreach (var kind in includeGeographic ? new[] { "projected_crs", "geodetic_crs" } : new[] { "projected_crs" })
                {
                    using var command = connection.CreateCommand();
                    var clauses = new List<string>();
                    for (var i = 0; i < words.Length; i++)
                    {
                        clauses.Add($"(name like @w{i} or code like @c{i})");
                        command.Parameters.AddWithValue("@w" + i, "%" + words[i] + "%");
                        command.Parameters.AddWithValue("@c" + i, words[i] + "%");
                    }
                    command.CommandText = $"select code, name from {kind} where auth_name = 'EPSG' and deprecated = 0 "
                        + (kind == "geodetic_crs" ? "and type = 'geographic 2D' " : "")
                        + "and " + string.Join(" and ", clauses) + " order by (case when cast(code as text) = @first then 0 else 1 end), length(name), name limit " + max;
                    command.Parameters.AddWithValue("@first", words[0]);
                    using var reader = command.ExecuteReader();
                    while (reader.Read())
                        if (int.TryParse(reader.GetString(0), out var code)) found.Add(new Entry { Code = code, Name = reader.GetString(1), Geographic = kind == "geodetic_crs" });
                }
            }
            catch (Exception error) when (error is SqliteException || error is GisException || error is IOException) { return new List<Entry>(); }
            return found.OrderBy(e => e.Code.ToString(CultureInfo.InvariantCulture) == words[0] ? 0 : 1).ThenBy(e => e.Name.Length).Take(max).ToList();
        }

        /// <summary>The name of "EPSG:code", or empty when it is not in the list.</summary>
        public static string NameOf(string text)
        {
            var t = (text ?? "").Trim();
            if (!t.StartsWith("EPSG:", StringComparison.OrdinalIgnoreCase) || !int.TryParse(t.Substring(5), out var code)) return "";
            var match = Search(code.ToString(CultureInfo.InvariantCulture), true, 5).FirstOrDefault(e => e.Code == code);
            return match?.Name ?? "";
        }
    }
}
