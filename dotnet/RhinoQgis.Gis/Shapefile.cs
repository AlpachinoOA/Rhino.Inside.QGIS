using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;

namespace RhinoQgis.Gis
{
    /// <summary>Esri shapefile: .shp, .shx and .dbf (and .prj, .cpg). Written by hand, so nothing else is needed.</summary>
    public static class Shapefile
    {
        public static Table Read(string path)
        {
            Encoding.RegisterProvider(CodePagesEncodingProvider.Instance);
            var basePath = System.IO.Path.ChangeExtension(path, null);
            var table = new Table { Name = System.IO.Path.GetFileNameWithoutExtension(path) };
            var shapes = ReadShapes(File.ReadAllBytes(basePath + ".shp"), table);
            var dbf = File.Exists(basePath + ".dbf") ? ReadDbf(basePath, table) : null;
            table.Fields = dbf?.Fields ?? Array.Empty<string>();
            var skipped = 0;
            for (var i = 0; i < shapes.Count; i++)
            {
                if (shapes[i] == null) { skipped++; continue; }
                var row = dbf != null && i < dbf.Rows.Count ? dbf.Rows[i] : null;
                if (row == null && dbf != null) continue;   // a deleted record
                table.Features.Add(new Feature { Shape = shapes[i], Values = row ?? new string[table.Fields.Length] });
            }
            if (skipped > 0) table.Notes.Add($"{skipped} record(s) without a shape were left out.");
            if (File.Exists(basePath + ".prj")) table.Crs = File.ReadAllText(basePath + ".prj").Trim();
            return table;
        }

        private static List<Shape?> ReadShapes(byte[] b, Table table)
        {
            if (b.Length < 100 || BE(b, 0) != 9994) throw new GisException("This is not a shapefile.");
            var list = new List<Shape?>();
            var fileType = BitConverter.ToInt32(b, 32);
            table.Kind = Family(fileType);
            table.HasZ = fileType / 10 == 1 || fileType == 15 || fileType == 11 || fileType == 13 || fileType == 18;
            for (var p = 100; p + 8 <= b.Length;)
            {
                var length = BE(b, p + 4) * 2;
                var at = p + 8;
                p = at + length;
                if (at + 4 > b.Length) break;
                var type = BitConverter.ToInt32(b, at);
                list.Add(type == 0 ? null : One(b, at, type));
            }
            return list;
        }

        private static Kind Family(int type)
        {
            switch (type)
            {
                case 1: case 11: case 21: case 8: case 18: case 28: return Kind.Point;
                case 3: case 13: case 23: return Kind.Line;
                case 5: case 15: case 25: return Kind.Polygon;
                default: throw new GisException("This kind of shapefile (" + type + ") is not supported.");
            }
        }

        private static Shape One(byte[] b, int at, int type)
        {
            var kind = Family(type);
            var z = type == 11 || type == 13 || type == 15 || type == 18;
            var m = type >= 20 || z;
            var shape = new Shape(kind);
            double D(int o) => BitConverter.ToDouble(b, o);
            if (type == 1 || type == 11 || type == 21)
            {
                shape.Parts.Add(new List<double[]> { new[] { D(at + 4), D(at + 12), z ? D(at + 20) : 0.0 } });
                return shape;
            }
            var n = type == 8 || type == 18 || type == 28 ? BitConverter.ToInt32(b, at + 36) : BitConverter.ToInt32(b, at + 40);
            if (kind == Kind.Point)
            {
                var start = at + 40;
                var zs = start + n * 16 + 16;
                for (var i = 0; i < n; i++)
                    shape.Parts.Add(new List<double[]> { new[] { D(start + i * 16), D(start + i * 16 + 8), z ? D(zs + i * 8) : 0.0 } });
                return shape;
            }
            var parts = BitConverter.ToInt32(b, at + 36);
            var points = n;
            var partAt = at + 44;
            var xy = partAt + parts * 4;
            var zAt = xy + points * 16 + 16;
            var starts = new int[parts + 1];
            for (var i = 0; i < parts; i++) starts[i] = BitConverter.ToInt32(b, partAt + i * 4);
            starts[parts] = points;
            var rings = new List<double[]>();
            for (var i = 0; i < parts; i++)
            {
                var count = starts[i + 1] - starts[i];
                var ring = new double[count * 3];
                for (var k = 0; k < count; k++)
                {
                    var index = starts[i] + k;
                    ring[k * 3] = D(xy + index * 16); ring[k * 3 + 1] = D(xy + index * 16 + 8);
                    ring[k * 3 + 2] = z ? D(zAt + index * 8) : 0.0;
                }
                rings.Add(ring);
            }
            if (kind == Kind.Line) { foreach (var ring in rings) shape.Parts.Add(new List<double[]> { ring }); return shape; }
            // polygons: a clockwise ring is an outer one, the counter-clockwise rings inside it are its holes
            var outers = new List<List<double[]>>();
            var holes = new List<double[]>();
            foreach (var ring in rings) { if (Area(ring) <= 0) outers.Add(new List<double[]> { ring }); else holes.Add(ring); }
            if (outers.Count == 0) { foreach (var ring in holes) outers.Add(new List<double[]> { ring }); holes.Clear(); }   // wrongly wound: treat as outer rings
            foreach (var hole in holes)
            {
                var owner = outers.FirstOrDefault(o => Inside(o[0], hole[0], hole[1])) ?? outers[outers.Count - 1];
                owner.Add(hole);
            }
            shape.Parts.AddRange(outers);
            return shape;
        }

        /// <summary>Signed area (shoelace): positive counter-clockwise.</summary>
        internal static double Area(double[] ring)
        {
            double a = 0;
            for (var i = 0; i + 5 < ring.Length; i += 3) a += ring[i] * ring[i + 4] - ring[i + 3] * ring[i + 1];
            return a / 2;
        }

        internal static bool Inside(double[] ring, double x, double y)
        {
            var inside = false;
            for (int i = 0, j = ring.Length - 3; i < ring.Length; j = i, i += 3)
                if ((ring[i + 1] > y) != (ring[j + 1] > y) && x < (ring[j] - ring[i]) * (y - ring[i + 1]) / (ring[j + 1] - ring[i + 1]) + ring[i])
                    inside = !inside;
            return inside;
        }

        private static int BE(byte[] b, int at) => (b[at] << 24) | (b[at + 1] << 16) | (b[at + 2] << 8) | b[at + 3];

        private sealed class Dbf { public string[] Fields = Array.Empty<string>(); public List<string[]?> Rows = new List<string[]?>(); }

        private static Dbf ReadDbf(string basePath, Table table)
        {
            var b = File.ReadAllBytes(basePath + ".dbf");
            var encoding = Encoding.GetEncoding(1252);
            var cpg = File.Exists(basePath + ".cpg") ? File.ReadAllText(basePath + ".cpg").Trim() : "";
            if (cpg.StartsWith("UTF", StringComparison.OrdinalIgnoreCase)) encoding = new UTF8Encoding(false, false);
            else if (cpg.Length > 0 && int.TryParse(new string(cpg.Where(char.IsDigit).ToArray()), out var page)) { try { encoding = Encoding.GetEncoding(page); } catch (ArgumentException) { } }
            var records = BitConverter.ToInt32(b, 4);
            var headerSize = BitConverter.ToUInt16(b, 8);
            var recordSize = BitConverter.ToUInt16(b, 10);
            var names = new List<string>(); var types = new List<char>(); var lengths = new List<int>(); var places = new List<int>();
            for (var p = 32; p < headerSize - 1 && b[p] != 0x0D; p += 32)
            {
                names.Add(encoding.GetString(b, p, 11).Split('\0')[0].Trim());
                types.Add((char)b[p + 11]);
                lengths.Add(b[p + 16]);
                places.Add(b[p + 17]);
            }
            var dbf = new Dbf { Fields = names.ToArray() };
            for (var r = 0; r < records; r++)
            {
                var at = headerSize + r * recordSize;
                if (at + recordSize > b.Length) break;
                if (b[at] == '*') { dbf.Rows.Add(null); continue; }
                var row = new string[names.Count];
                var offset = at + 1;
                for (var f = 0; f < names.Count; f++)
                {
                    var text = encoding.GetString(b, offset, lengths[f]).Trim('\0', ' ');
                    offset += lengths[f];
                    // fixed-width numbers carry padding zeros ("12.750000000000000"): keep the number, not the padding
                    if ((types[f] == 'N' || types[f] == 'F') && text.Length > 0 && double.TryParse(text, System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out var number) && !double.IsNaN(number) && !double.IsInfinity(number))
                        text = places[f] == 0 && Math.Abs(number) < 1e15 && number == Math.Floor(number) ? ((long)number).ToString(System.Globalization.CultureInfo.InvariantCulture) : Text.Invariant(number);
                    row[f] = types[f] == 'D' && text.Length == 8 ? text.Substring(0, 4) + "-" + text.Substring(4, 2) + "-" + text.Substring(6, 2)
                        : types[f] == 'L' ? (text == "T" || text == "t" || text == "Y" || text == "y" ? "true" : text.Length == 0 || text == "?" ? "" : "false")
                        : text;
                }
                dbf.Rows.Add(row);
            }
            return dbf;
        }

        // -- writing ------------------------------------------------------------------------------------

        public static void Write(string path, Table table, string crsWkt)
        {
            var basePath = System.IO.Path.ChangeExtension(path, null);
            var withZ = table.HasZ;
            var multipoint = table.Kind == Kind.Point && table.Features.Any(f => f.Shape != null && f.Shape.Parts.Count > 1);
            var type = table.Kind == Kind.Point ? (multipoint ? (withZ ? 18 : 8) : (withZ ? 11 : 1)) : table.Kind == Kind.Line ? (withZ ? 13 : 3) : (withZ ? 15 : 5);
            var features = table.Features.Where(f => f.Shape != null).ToList();
            var content = new List<byte[]>();
            double[] min = { double.MaxValue, double.MaxValue, double.MaxValue }, max = { double.MinValue, double.MinValue, double.MinValue };
            foreach (var feature in features)
            {
                var bytes = Record(feature.Shape!, type, multipoint, withZ, min, max);
                content.Add(bytes);
            }
            if (features.Count == 0) { min = new double[3]; max = new double[3]; }
            var shp = new List<byte>(); var shx = new List<byte>();
            var length = 100;
            foreach (var bytes in content) length += 8 + bytes.Length;
            var header = Header(length / 2, type, min, max);
            shp.AddRange(header);
            shx.AddRange(Header((100 + 8 * content.Count) / 2, type, min, max));
            var offset = 100;
            for (var i = 0; i < content.Count; i++)
            {
                shp.AddRange(BEBytes(i + 1)); shp.AddRange(BEBytes(content[i].Length / 2)); shp.AddRange(content[i]);
                shx.AddRange(BEBytes(offset / 2)); shx.AddRange(BEBytes(content[i].Length / 2));
                offset += 8 + content[i].Length;
            }
            File.WriteAllBytes(basePath + ".shp", shp.ToArray());
            File.WriteAllBytes(basePath + ".shx", shx.ToArray());
            WriteDbf(basePath, table, features, table.Notes);
            if (crsWkt.Length > 0) File.WriteAllText(basePath + ".prj", crsWkt, new UTF8Encoding(false));
            File.WriteAllText(basePath + ".cpg", "UTF-8");
        }

        private static byte[] BEBytes(int v) => new[] { (byte)(v >> 24), (byte)(v >> 16), (byte)(v >> 8), (byte)v };

        private static byte[] Header(int words, int type, double[] min, double[] max)
        {
            var h = new byte[100];
            Array.Copy(BEBytes(9994), 0, h, 0, 4);
            Array.Copy(BEBytes(words), 0, h, 24, 4);
            BitConverter.GetBytes(1000).CopyTo(h, 28);
            BitConverter.GetBytes(type).CopyTo(h, 32);
            var box = new[] { min[0], min[1], max[0], max[1], min[2], max[2], 0.0, 0.0 };
            for (var i = 0; i < 8; i++) BitConverter.GetBytes(box[i]).CopyTo(h, 36 + i * 8);
            return h;
        }

        private static byte[] Record(Shape shape, int type, bool multipoint, bool z, double[] min, double[] max)
        {
            using var s = new MemoryStream(); using var w = new BinaryWriter(s);
            void Track(double x, double y, double zz) { min[0] = Math.Min(min[0], x); min[1] = Math.Min(min[1], y); min[2] = Math.Min(min[2], zz); max[0] = Math.Max(max[0], x); max[1] = Math.Max(max[1], y); max[2] = Math.Max(max[2], zz); }
            w.Write(type);
            if (shape.Kind == Kind.Point && !multipoint)
            {
                var p = shape.Parts[0][0]; w.Write(p[0]); w.Write(p[1]); if (z) { w.Write(p[2]); w.Write(0.0); } Track(p[0], p[1], p[2]);
                return s.ToArray();
            }
            var rings = new List<double[]>();
            if (shape.Kind == Kind.Point) foreach (var part in shape.Parts) rings.Add(part[0]);
            else if (shape.Kind == Kind.Line) foreach (var part in shape.Parts) rings.Add(part[0]);
            else foreach (var part in shape.Parts) for (var r = 0; r < part.Count; r++)
                {
                    var ring = part[r];
                    var clockwise = Area(ring) <= 0;
                    if (clockwise != (r == 0)) ring = Reverse(ring);   // outer rings clockwise, holes counter-clockwise
                    rings.Add(ring);
                }
            var total = rings.Sum(r => r.Length / 3);
            double bx0 = double.MaxValue, by0 = double.MaxValue, bx1 = double.MinValue, by1 = double.MinValue, z0 = double.MaxValue, z1 = double.MinValue;
            foreach (var ring in rings) for (var i = 0; i < ring.Length; i += 3) { bx0 = Math.Min(bx0, ring[i]); by0 = Math.Min(by0, ring[i + 1]); bx1 = Math.Max(bx1, ring[i]); by1 = Math.Max(by1, ring[i + 1]); z0 = Math.Min(z0, ring[i + 2]); z1 = Math.Max(z1, ring[i + 2]); Track(ring[i], ring[i + 1], ring[i + 2]); }
            w.Write(bx0); w.Write(by0); w.Write(bx1); w.Write(by1);
            if (shape.Kind == Kind.Point) w.Write(total); else { w.Write(rings.Count); w.Write(total); }
            if (shape.Kind != Kind.Point) { var at = 0; foreach (var ring in rings) { w.Write(at); at += ring.Length / 3; } }
            foreach (var ring in rings) for (var i = 0; i < ring.Length; i += 3) { w.Write(ring[i]); w.Write(ring[i + 1]); }
            if (z) { w.Write(z0); w.Write(z1); foreach (var ring in rings) for (var i = 0; i < ring.Length; i += 3) w.Write(ring[i + 2]); }
            return s.ToArray();
        }

        private static double[] Reverse(double[] ring)
        {
            var result = new double[ring.Length];
            for (var i = 0; i < ring.Length; i += 3) Array.Copy(ring, ring.Length - 3 - i, result, i, 3);
            return result;
        }

        private static void WriteDbf(string basePath, Table table, List<Feature> features, List<string> notes)
        {
            var names = Text.Unique(table.Fields.Select(n => new string(n.Select(c => c < 128 ? c : '_').ToArray())), 10, notes);
            var kinds = new string[names.Length]; var widths = new int[names.Length]; var decimals = new int[names.Length];
            for (var f = 0; f < names.Length; f++)
            {
                var values = features.Select(x => f < x.Values.Length ? x.Values[f] ?? "" : "").ToList();
                kinds[f] = Text.KindOf(values);
                if (kinds[f] == "integer" && values.Any(v => v.Length > 18)) kinds[f] = "text";
                if (kinds[f] == "real") { widths[f] = 30; decimals[f] = values.Max(v => { var dot = v.IndexOf('.'); return dot < 0 ? 0 : Math.Min(15, v.Length - dot - 1); }); if (values.Any(v => v.Length > 30)) kinds[f] = "text"; }
                if (kinds[f] == "integer") widths[f] = 19;
                if (kinds[f] == "text")
                {
                    var longest = values.Count == 0 ? 1 : values.Max(v => Encoding.UTF8.GetByteCount(v));
                    widths[f] = Math.Max(1, Math.Min(254, longest));
                    if (longest > 254) notes.Add($"Values of key '{table.Fields[f]}' longer than 254 bytes were cut: a shapefile cannot hold more.");
                }
            }
            var recordSize = 1 + widths.Sum();
            var headerSize = 32 + 32 * names.Length + 1;
            using var s = new MemoryStream(); using var w = new BinaryWriter(s);
            w.Write((byte)3); w.Write((byte)126); w.Write((byte)1); w.Write((byte)1);
            w.Write(features.Count); w.Write((ushort)headerSize); w.Write((ushort)recordSize);
            w.Write(new byte[20]);
            for (var f = 0; f < names.Length; f++)
            {
                var name = new byte[11]; Encoding.ASCII.GetBytes(names[f].Length > 10 ? names[f].Substring(0, 10) : names[f]).CopyTo(name, 0);
                w.Write(name); w.Write((byte)(kinds[f] == "text" ? 'C' : 'N')); w.Write(0); w.Write((byte)widths[f]); w.Write((byte)decimals[f]); w.Write(new byte[14]);
            }
            w.Write((byte)0x0D);
            foreach (var feature in features)
            {
                w.Write((byte)' ');
                for (var f = 0; f < names.Length; f++)
                {
                    var value = f < feature.Values.Length ? feature.Values[f] ?? "" : "";
                    byte[] bytes;
                    if (kinds[f] == "text")
                    {
                        bytes = Encoding.UTF8.GetBytes(value);
                        if (bytes.Length > widths[f]) { var cut = widths[f]; while (cut > 0 && (bytes[cut] & 0xC0) == 0x80) cut--; bytes = bytes.Take(cut).ToArray(); }   // never in the middle of a letter
                        w.Write(bytes); w.Write(Enumerable.Repeat((byte)' ', widths[f] - bytes.Length).ToArray());
                    }
                    else
                    {
                        bytes = Encoding.ASCII.GetBytes(value.PadLeft(widths[f]));
                        w.Write(bytes);
                    }
                }
            }
            w.Write((byte)0x1A);
            File.WriteAllBytes(basePath + ".dbf", s.ToArray());
        }
    }
}
