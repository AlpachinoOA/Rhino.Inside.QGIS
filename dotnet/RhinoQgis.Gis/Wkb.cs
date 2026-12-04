using System;
using System.Collections.Generic;
using System.IO;

namespace RhinoQgis.Gis
{
    /// <summary>Well-known binary, as GeoPackage and databases store shapes. Curves (arcs) are read as many short
    /// straight pieces, 5 degrees apart, through the given middle points.</summary>
    public static class Wkb
    {
        public static Shape? Read(byte[] data, int offset = 0)
        {
            var reader = new Reader(data, offset);
            return reader.Geometry();
        }

        /// <summary>A GeoPackage geometry blob: a small header, then well-known binary. Null when it is empty.</summary>
        public static Shape? ReadGeoPackage(byte[] blob)
        {
            if (blob.Length < 8 || blob[0] != 0x47 || blob[1] != 0x50) throw new GisException("Not a GeoPackage geometry.");
            var flags = blob[3];
            if ((flags & 0x10) != 0) return null;
            var envelope = (flags >> 1) & 7;
            var size = envelope switch { 0 => 0, 1 => 32, 2 => 48, 3 => 48, 4 => 64, _ => throw new GisException("Unknown envelope in a GeoPackage geometry.") };
            return Read(blob, 8 + size);
        }

        public static byte[] WriteGeoPackage(Shape shape, int srsId, bool z = true)
        {
            using var stream = new MemoryStream();
            using var writer = new BinaryWriter(stream);
            writer.Write((byte)0x47); writer.Write((byte)0x50); writer.Write((byte)0); writer.Write((byte)1);  // little endian, no envelope
            writer.Write(srsId);
            Write(writer, shape, z);
            writer.Flush();
            return stream.ToArray();
        }

        public static byte[] Write(Shape shape, bool z = true)
        {
            using var stream = new MemoryStream();
            using var writer = new BinaryWriter(stream);
            Write(writer, shape, z);
            writer.Flush();
            return stream.ToArray();
        }

        private static void Write(BinaryWriter w, Shape shape, bool z)
        {
            var multi = shape.Parts.Count != 1;
            switch (shape.Kind)
            {
                case Kind.Point:
                    if (!multi) { Header(w, (z ? 1000 : 0) + 1); Point(w, shape.Parts[0][0], 0, z); return; }
                    Header(w, (z ? 1000 : 0) + 4); w.Write(shape.Parts.Count);
                    foreach (var part in shape.Parts) { Header(w, (z ? 1000 : 0) + 1); Point(w, part[0], 0, z); }
                    return;
                case Kind.Line:
                    if (!multi) { Header(w, (z ? 1000 : 0) + 2); Path(w, shape.Parts[0][0], z); return; }
                    Header(w, (z ? 1000 : 0) + 5); w.Write(shape.Parts.Count);
                    foreach (var part in shape.Parts) { Header(w, (z ? 1000 : 0) + 2); Path(w, part[0], z); }
                    return;
                default:
                    if (!multi) { Polygon(w, shape.Parts[0], z); return; }
                    Header(w, (z ? 1000 : 0) + 6); w.Write(shape.Parts.Count);
                    foreach (var part in shape.Parts) Polygon(w, part, z);
                    return;
            }
        }

        private static void Header(BinaryWriter w, int type) { w.Write((byte)1); w.Write(type); }
        private static void Point(BinaryWriter w, double[] p, int at, bool z) { w.Write(p[at]); w.Write(p[at + 1]); if (z) w.Write(p[at + 2]); }
        private static void Path(BinaryWriter w, double[] ring, bool z) { w.Write(ring.Length / 3); for (var i = 0; i < ring.Length; i += 3) Point(w, ring, i, z); }
        private static void Polygon(BinaryWriter w, List<double[]> rings, bool z) { Header(w, (z ? 1000 : 0) + 3); w.Write(rings.Count); foreach (var ring in rings) Path(w, ring, z); }

        private sealed class Reader
        {
            private readonly byte[] _b;
            private int _p;
            private bool _little;

            public Reader(byte[] data, int offset) { _b = data; _p = offset; }

            private uint U32() { var v = _little ? BitConverter.ToUInt32(_b, _p) : BitConverter.ToUInt32(new[] { _b[_p + 3], _b[_p + 2], _b[_p + 1], _b[_p] }, 0); _p += 4; return v; }
            private double F64()
            {
                double v;
                if (_little) v = BitConverter.ToDouble(_b, _p);
                else { var t = new byte[8]; for (var i = 0; i < 8; i++) t[i] = _b[_p + 7 - i]; v = BitConverter.ToDouble(t, 0); }
                _p += 8;
                return v;
            }

            private (uint type, bool z, bool m) Prefix()
            {
                _little = _b[_p++] == 1;
                var t = U32();
                bool z, m;
                if ((t & 0xE0000000) != 0)   // extended: flags in the top bits
                {
                    z = (t & 0x80000000) != 0; m = (t & 0x40000000) != 0;
                    if ((t & 0x20000000) != 0) _p += 4;   // an srid, not needed here
                    t &= 0xFFFF;
                }
                else { var band = t / 1000; z = band == 1 || band == 3; m = band == 2 || band == 3; t %= 1000; }
                return (t, z, m);
            }

            private double[] Points(int count, bool z, bool m)
            {
                var ring = new double[count * 3];
                for (var i = 0; i < count; i++)
                {
                    ring[i * 3] = F64(); ring[i * 3 + 1] = F64();
                    ring[i * 3 + 2] = z ? F64() : 0.0;
                    if (m) F64();
                }
                return ring;
            }

            /// <summary>One curve of any kind as a flat path.</summary>
            private double[] Curve(uint type, bool z, bool m)
            {
                switch (type)
                {
                    case 2: return Points((int)U32(), z, m);
                    case 8: return Arcs(Points((int)U32(), z, m));
                    case 9:
                        var path = new List<double>();
                        for (var n = U32(); n > 0; n--)
                        {
                            var (t, zz, mm) = Prefix();
                            var piece = Curve(t, zz, mm);
                            var skip = path.Count == 0 ? 0 : 3;   // a piece starts where the last one ended
                            for (var i = skip; i < piece.Length; i++) path.Add(piece[i]);
                        }
                        return path.ToArray();
                    default: throw new GisException("A curve type that is not supported (" + type + ").");
                }
            }

            public Shape? Geometry()
            {
                var (type, z, m) = Prefix();
                switch (type)
                {
                    case 1: { var s = new Shape(Kind.Point); s.Parts.Add(new List<double[]> { Points(1, z, m) }); return IsEmptyPoint(s) ? null : s; }
                    case 2: case 8: case 9: { var s = new Shape(Kind.Line); s.Parts.Add(new List<double[]> { Curve(type, z, m) }); return s; }
                    case 3: case 10: { var s = new Shape(Kind.Polygon); s.Parts.Add(Rings(type == 10, z, m)); return s; }
                    case 4: case 5: case 11: case 6: case 12:
                    {
                        var kind = type == 4 ? Kind.Point : type == 6 || type == 12 ? Kind.Polygon : Kind.Line;
                        var s = new Shape(kind);
                        for (var n = U32(); n > 0; n--)
                        {
                            var inner = Geometry();
                            if (inner == null) continue;
                            if (inner.Kind != kind) throw new GisException("A collection that mixes kinds of shape.");
                            s.Parts.AddRange(inner.Parts);
                        }
                        return s.Parts.Count == 0 ? null : s;
                    }
                    default: throw new GisException("A geometry type that is not supported (" + type + ").");
                }
            }

            private static bool IsEmptyPoint(Shape s) => double.IsNaN(s.Parts[0][0][0]);

            private List<double[]> Rings(bool curved, bool z, bool m)
            {
                var rings = new List<double[]>();
                for (var n = U32(); n > 0; n--)
                {
                    if (!curved) { rings.Add(Points((int)U32(), z, m)); continue; }
                    var (t, zz, mm) = Prefix();
                    rings.Add(Curve(t, zz, mm));
                }
                return rings;
            }
        }

        /// <summary>Points of a circular string (start, middle, end, middle, end ...) as many short pieces.</summary>
        private static double[] Arcs(double[] points)
        {
            var result = new List<double> { points[0], points[1], points[2] };
            for (var i = 0; i + 8 < points.Length; i += 6)
            {
                Arc(points, i, result);
            }
            return result.ToArray();
        }

        private static void Arc(double[] p, int i, List<double> into)
        {
            double ax = p[i], ay = p[i + 1], bx = p[i + 3], by = p[i + 4], cx = p[i + 6], cy = p[i + 7];
            var d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by));
            if (Math.Abs(d) < 1e-12)  // a straight line
            {
                into.Add(bx); into.Add(by); into.Add(p[i + 5]);
                into.Add(cx); into.Add(cy); into.Add(p[i + 8]);
                return;
            }
            var ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / d;
            var uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / d;
            var r = Math.Sqrt((ax - ux) * (ax - ux) + (ay - uy) * (ay - uy));
            double A(double x, double y) => Math.Atan2(y - uy, x - ux);
            double a0 = A(ax, ay), a1 = A(bx, by), a2 = A(cx, cy);
            // the way round that passes through the middle point
            double Sweep(double from, double to, bool positive) { var s = to - from; if (positive) { while (s <= 0) s += 2 * Math.PI; } else { while (s >= 0) s -= 2 * Math.PI; } return s; }
            var positive1 = (bx - ax) * (cy - by) - (by - ay) * (cx - bx) > 0;   // counter-clockwise through the middle point
            var s1 = Sweep(a0, a1, positive1); var s2 = Sweep(a1, a2, positive1);
            void Run(double from, double sweep, double z0, double z1, double lx, double ly, double lz)
            {
                var steps = Math.Max(1, (int)Math.Ceiling(Math.Abs(sweep) / (Math.PI / 36)));
                for (var k = 1; k < steps; k++)
                {
                    var a = from + sweep * k / steps;
                    into.Add(ux + r * Math.Cos(a)); into.Add(uy + r * Math.Sin(a)); into.Add(z0 + (z1 - z0) * k / steps);
                }
                into.Add(lx); into.Add(ly); into.Add(lz);
            }
            Run(a0, s1, p[i + 2], p[i + 5], bx, by, p[i + 5]);
            Run(a1, s2, p[i + 5], p[i + 8], cx, cy, p[i + 8]);
        }
    }
}
