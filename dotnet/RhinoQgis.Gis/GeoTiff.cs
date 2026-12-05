using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Security;
using System.Text;

namespace RhinoQgis.Gis
{
    /// <summary>Writes a georeferenced RGBA picture as a GeoTIFF: the pixels, and where they are on the map, to the last digit
    /// the numbers allow. The placement is a full affine matrix (ModelTransformation), so a picture that is turned lands
    /// turned. The coordinate system is the EPSG key when it has a number; otherwise its definition is written beside the
    /// file (a .aux.xml, which QGIS and GDAL read).</summary>
    public static class GeoTiff
    {
        /// <param name="rgba">Pixels row by row from the top, four bytes each: red, green, blue, alpha.</param>
        /// <param name="topLeft">Map position of the outer corner of the top left pixel (east, north).</param>
        /// <param name="acrossPerPixel">Map step along one pixel to the right (east, north).</param>
        /// <param name="downPerPixel">Map step along one pixel down (east, north).</param>
        public static void Write(string path, int width, int height, byte[] rgba, double[] topLeft, double[] acrossPerPixel, double[] downPerPixel, Crs crs) =>
            Write(path, width, height, rgba, topLeft, acrossPerPixel, downPerPixel, crs.Epsg, crs.Epsg <= 0 ? crs.Wkt1() : null);

        /// <summary>The same with the coordinate system given as its number, or as its definition when it has no number (so a thread
        /// that has no coordinate system object can write it).</summary>
        public static void Write(string path, int width, int height, byte[] rgba, double[] topLeft, double[] acrossPerPixel, double[] downPerPixel, int epsg, string? wkt1)
        {
            if (width <= 0 || height <= 0 || rgba.Length != width * height * 4) throw new GisException("The picture has no pixels.");
            if ((long)width * height * 4 > 1_800_000_000L) throw new GisException("The picture is too large for a GeoTIFF file (over 1.8 GB of pixels).");
            var rowsPerStrip = Math.Max(1, Math.Min(height, (1 << 20) / (width * 4)));
            var strips = new List<byte[]>();
            for (var row = 0; row < height; row += rowsPerStrip)
            {
                var rows = Math.Min(rowsPerStrip, height - row);
                using var packed = new MemoryStream();
                using (var zip = new ZLibStream(packed, CompressionLevel.Fastest, true)) zip.Write(rgba, row * width * 4, rows * width * 4);
                strips.Add(packed.ToArray());
            }

            // layout: header (8) | strips | out-of-line values | the directory
            using var file = new FileStream(path, FileMode.Create, FileAccess.Write);
            using var w = new BinaryWriter(file);
            w.Write((ushort)0x4949); w.Write((ushort)42); w.Write(0u);        // little endian; directory offset filled in at the end
            var stripOffsets = new uint[strips.Count];
            for (var i = 0; i < strips.Count; i++) { stripOffsets[i] = (uint)file.Position; w.Write(strips[i]); if ((file.Position & 1) == 1) w.Write((byte)0); }

            uint Place(Action write) { var at = (uint)file.Position; write(); if ((file.Position & 1) == 1) w.Write((byte)0); return at; }
            var bits = Place(() => { for (var i = 0; i < 4; i++) w.Write((ushort)8); });
            var offsets = strips.Count > 1 ? Place(() => { foreach (var o in stripOffsets) w.Write(o); }) : stripOffsets[0];
            var counts = strips.Count > 1 ? Place(() => { foreach (var s in strips) w.Write((uint)s.Length); }) : (uint)strips[0].Length;
            var matrix = new double[]
            {
                acrossPerPixel[0], downPerPixel[0], 0, topLeft[0],
                acrossPerPixel[1], downPerPixel[1], 0, topLeft[1],
                0, 0, 0, 0,
                0, 0, 0, 1,
            };
            var transformation = Place(() => { foreach (var v in matrix) w.Write(v); });
            var keys = new List<ushort> { 1, 1, 0, 0 };                      // version 1.1.0, key count below
            void Key(ushort id, ushort value) { keys.AddRange(new ushort[] { id, 0, 1, value }); }
            Key(1024, 1);                                                    // GTModelType: projected
            Key(1025, 1);                                                    // GTRasterType: pixels are areas
            Key(3072, (ushort)(epsg > 0 && epsg < 32767 ? epsg : 32767));    // ProjectedCSType: the EPSG number, or user defined
            keys[3] = (ushort)((keys.Count - 4) / 4);
            var keyDirectory = Place(() => { foreach (var k in keys) w.Write(k); });

            var entries = new List<(ushort Tag, ushort Type, uint Count, uint Value)>
            {
                (256, 4, 1, (uint)width), (257, 4, 1, (uint)height), (258, 3, 4, bits), (259, 3, 1, 8), (262, 3, 1, 2),
                (273, 4, (uint)strips.Count, offsets), (277, 3, 1, 4), (278, 4, 1, (uint)rowsPerStrip), (279, 4, (uint)strips.Count, counts),
                (284, 3, 1, 1), (338, 3, 1, 2), (34264, 12, 16, transformation), (34735, 3, (uint)keys.Count, keyDirectory),
            };
            var directory = (uint)file.Position;
            w.Write((ushort)entries.Count);
            foreach (var (tag, type, count, value) in entries)
            {
                w.Write(tag); w.Write(type); w.Write(count);
                if (type == 3 && count == 1) { w.Write((ushort)value); w.Write((ushort)0); } else w.Write(value);
            }
            w.Write(0u);
            file.Position = 4; w.Write(directory);
            w.Flush();

            if (epsg <= 0 && wkt1 != null)
            {   // no EPSG number: the definition goes beside the file, where GDAL and QGIS look for it
                var text = "<PAMDataset><SRS>" + SecurityElement.Escape(wkt1) + "</SRS></PAMDataset>";
                File.WriteAllText(path + ".aux.xml", text, new UTF8Encoding(false));
            }
        }
    }
}
