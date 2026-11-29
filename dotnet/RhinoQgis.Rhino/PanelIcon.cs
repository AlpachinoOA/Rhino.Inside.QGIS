using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;
using System.Runtime.InteropServices;

namespace RhinoQgis
{
    /// <summary>The icon of the docked panel's tab (two linked rings on QGIS green), drawn here
    /// so that no image file is needed. It is built as a real multi-size .ico: Rhino showed an
    /// empty tab for an icon made from a window handle.</summary>
    internal static class PanelIcon
    {
        private static readonly int[] Sizes = { 16, 24, 32, 48 };

        private static Bitmap Draw(int size)
        {
            var bitmap = new Bitmap(size, size, PixelFormat.Format32bppArgb);
            using var g = Graphics.FromImage(bitmap);
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.ScaleTransform(size / 32f, size / 32f);
            using var back = new SolidBrush(Color.FromArgb(88, 150, 50));
            g.FillEllipse(back, 0, 0, 31, 31);
            using var white = new Pen(Color.White, 3.2f);
            using var gold = new Pen(Color.FromArgb(240, 200, 90), 3.2f);
            g.DrawEllipse(white, 6, 10, 13, 13);
            g.DrawEllipse(gold, 13, 9, 13, 13);
            return bitmap;
        }

        /// <summary>One uncompressed 32-bit icon image: header, pixels bottom up, empty mask.</summary>
        private static byte[] Image(int size)
        {
            using var bitmap = Draw(size);
            var data = bitmap.LockBits(new Rectangle(0, 0, size, size), ImageLockMode.ReadOnly, PixelFormat.Format32bppArgb);
            var row = new byte[size * 4];
            var stream = new MemoryStream();
            var writer = new BinaryWriter(stream);
            writer.Write(40); writer.Write(size); writer.Write(size * 2); writer.Write((short)1); writer.Write((short)32);
            for (var i = 0; i < 6; i++) writer.Write(0);
            for (var y = size - 1; y >= 0; y--)
            {
                Marshal.Copy(data.Scan0 + y * data.Stride, row, 0, row.Length);
                writer.Write(row);
            }
            bitmap.UnlockBits(data);
            writer.Write(new byte[(size + 31) / 32 * 4 * size]);
            writer.Flush();
            return stream.ToArray();
        }

        public static Icon Make()
        {
            var images = new List<byte[]>();
            foreach (var size in Sizes) images.Add(Image(size));
            var stream = new MemoryStream();
            var writer = new BinaryWriter(stream);
            writer.Write((short)0); writer.Write((short)1); writer.Write((short)Sizes.Length);
            var offset = 6 + 16 * Sizes.Length;
            for (var i = 0; i < Sizes.Length; i++)
            {
                writer.Write((byte)Sizes[i]); writer.Write((byte)Sizes[i]); writer.Write((short)0);
                writer.Write((short)1); writer.Write((short)32); writer.Write(images[i].Length); writer.Write(offset);
                offset += images[i].Length;
            }
            foreach (var image in images) writer.Write(image);
            writer.Flush();
            stream.Position = 0;
            return new Icon(stream, 32, 32);
        }
    }
}
