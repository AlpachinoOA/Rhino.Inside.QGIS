using System;
using System.Collections.Concurrent;
using System.Drawing;
using System.Drawing.Drawing2D;

namespace RhinoQgis.GH
{
    /// <summary>The 24 x 24 icons, drawn here so that no image files are needed. The colour
    /// tells the group; the white symbol tells the component.</summary>
    internal static class Icons
    {
        private static readonly ConcurrentDictionary<string, Bitmap> Made = new ConcurrentDictionary<string, Bitmap>();

        private static Color GroupColour(string panel) => panel switch
        {
            "Document" => Color.FromArgb(84, 110, 122),
            "Layers" => Color.FromArgb(46, 125, 50),
            "Features" => Color.FromArgb(21, 101, 192),
            "Attributes" => Color.FromArgb(198, 108, 0),
            "Coordinates" => Color.FromArgb(106, 27, 154),
            "Rasters" => Color.FromArgb(0, 121, 107),
            "Sync" => Color.FromArgb(183, 28, 28),
            "Style" => Color.FromArgb(173, 20, 87),
            "Help" => Color.FromArgb(88, 150, 50),
            _ => Color.FromArgb(69, 90, 100),
        };

        public static Bitmap For(string component, string panel) =>
            Made.GetOrAdd(component, name => Draw(name, GroupColour(panel)));

        private static Bitmap Draw(string name, Color colour)
        {
            var bitmap = new Bitmap(24, 24);
            using var g = Graphics.FromImage(bitmap);
            g.SmoothingMode = SmoothingMode.AntiAlias;
            using (var back = new SolidBrush(colour))
            using (var shape = Rounded(new Rectangle(1, 1, 22, 22), 5))
                g.FillPath(back, shape);
            using var pen = new Pen(Color.White, 1.8f) { LineJoin = LineJoin.Round, StartCap = LineCap.Round, EndCap = LineCap.Round };
            using var white = new SolidBrush(Color.White);
            Symbol(g, name, pen, white);
            return bitmap;
        }

        private static GraphicsPath Rounded(Rectangle r, int radius)
        {
            var path = new GraphicsPath();
            var d = radius * 2;
            path.AddArc(r.X, r.Y, d, d, 180, 90);
            path.AddArc(r.Right - d, r.Y, d, d, 270, 90);
            path.AddArc(r.Right - d, r.Bottom - d, d, d, 0, 90);
            path.AddArc(r.X, r.Bottom - d, d, d, 90, 90);
            path.CloseFigure();
            return path;
        }

        private static void Lines(Graphics g, Pen pen, params float[] xy)
        {
            var points = new PointF[xy.Length / 2];
            for (var i = 0; i < points.Length; i++) points[i] = new PointF(xy[2 * i], xy[2 * i + 1]);
            g.DrawLines(pen, points);
        }

        private static void Table(Graphics g, Pen pen)
        {
            g.DrawRectangle(pen, 5, 6, 14, 12);
            Lines(g, pen, 5, 10, 19, 10);
            Lines(g, pen, 11, 6, 11, 18);
        }

        private static void Arrow(Graphics g, Pen pen, float x1, float y1, float x2, float y2)
        {
            g.DrawLine(pen, x1, y1, x2, y2);
            var angle = Math.Atan2(y2 - y1, x2 - x1);
            foreach (var side in new[] { 2.5, -2.5 })
                g.DrawLine(pen, x2, y2, x2 + (float)(4 * Math.Cos(angle + side)), y2 + (float)(4 * Math.Sin(angle + side)));
        }

        private static void Plus(Graphics g, Pen pen, float x, float y, float r)
        {
            g.DrawLine(pen, x - r, y, x + r, y);
            g.DrawLine(pen, x, y - r, x, y + r);
        }

        private static void Mountain(Graphics g, Pen pen) => Lines(g, pen, 4, 18, 10, 8, 13, 13, 15, 10, 20, 18, 4, 18);

        private static void Stack(Graphics g, Pen pen)
        {
            foreach (var y in new[] { 7f, 11.5f, 16f })
                Lines(g, pen, 5, y, 12, y - 3, 19, y, 12, y + 3, 5, y);
        }

        private static void Symbol(Graphics g, string name, Pen pen, Brush white)
        {
            using var big = new Font("Segoe UI", 11f, FontStyle.Bold, GraphicsUnit.Pixel);
            switch (name)
            {
                case "Link Info":
                    g.FillEllipse(white, 10.5f, 5, 3, 3);
                    Lines(g, pen, 12, 11, 12, 18);
                    break;
                case "Query Layers": Stack(g, pen); break;
                case "Project CRS":
                    g.DrawEllipse(pen, 5, 5, 14, 14);
                    g.DrawEllipse(pen, 9, 5, 6, 14);
                    g.DrawLine(pen, 5, 12, 19, 12);
                    g.FillEllipse(Brushes.Gold, 15, 14, 5, 5);
                    break;
                case "Set Project CRS":
                    g.DrawEllipse(pen, 4, 5, 14, 14);
                    g.DrawEllipse(pen, 8, 5, 6, 14);
                    g.DrawLine(pen, 4, 12, 18, 12);
                    g.DrawLine(pen, 18, 3, 18, 9);
                    g.DrawLine(pen, 15, 6, 21, 6);
                    break;
                case "Add Layer":
                    Lines(g, pen, 4, 13, 10, 10, 16, 13, 10, 16, 4, 13);
                    Plus(g, pen, 17, 7, 3);
                    break;
                case "Shapefile":
                    Lines(g, pen, 5, 14, 5, 19, 19, 19, 19, 14);
                    Arrow(g, pen, 12, 4, 12, 15);
                    break;
                case "Query Features":
                    g.DrawEllipse(pen, 5, 5, 10, 10);
                    g.DrawLine(pen, 13.5f, 13.5f, 19, 19);
                    break;
                case "Feature Identity":
                    g.DrawRectangle(pen, 4, 7, 16, 11);
                    g.FillEllipse(white, 6.5f, 10, 4, 4);
                    Lines(g, pen, 13, 11, 18, 11);
                    Lines(g, pen, 13, 15, 18, 15);
                    break;
                case "Add Features":
                    g.DrawPolygon(pen, new[] { new PointF(4, 17), new PointF(8, 8), new PointF(13, 15) });
                    Plus(g, pen, 17, 8, 3.5f);
                    break;
                case "Delete Features":
                    g.DrawLine(pen, 7, 7, 17, 17);
                    g.DrawLine(pen, 17, 7, 7, 17);
                    break;
                case "Select in QGIS":
                    g.FillPolygon(white, new[] { new PointF(7, 4), new PointF(18, 13), new PointF(12.5f, 13.5f), new PointF(15, 19), new PointF(12, 20), new PointF(10, 14.5f), new PointF(7, 18) });
                    break;
                case "Filter Features":
                    Lines(g, pen, 5, 6, 19, 6, 14, 12, 14, 19, 10, 17, 10, 12, 5, 6);
                    break;
                case "Layer Style Info":
                    g.FillEllipse(white, 5, 5, 6, 6);
                    g.DrawEllipse(pen, 13, 6, 5, 5);
                    g.DrawRectangle(pen, 6, 14, 5, 5);
                    g.FillRectangle(white, 13, 14, 6, 6);
                    break;
                case "Get Attributes":
                    Table(g, pen);
                    break;
                case "Attribute List":
                    foreach (var y in new[] { 7, 12, 17 })
                    {
                        g.FillEllipse(white, 4.5f, y - 1.5f, 3, 3);
                        g.DrawLine(pen, 10, y, 19, y);
                    }
                    break;
                case "Set Attribute":
                    Lines(g, pen, 6, 18, 7, 14, 16, 5, 19, 8, 10, 17, 6, 18);
                    break;
                case "Define Attribute":
                    g.DrawString("a=", big, white, 4, 5);
                    Plus(g, pen, 17, 17, 3);
                    break;
                case "Attribute Table":
                    Table(g, pen);
                    Arrow(g, pen, 12, 21, 20, 21);
                    break;
                case "Write Attribute Table":
                    Table(g, pen);
                    Arrow(g, pen, 20, 21, 12, 21);
                    break;
                case "Live Table":
                    Table(g, pen);
                    g.FillEllipse(Brushes.Gold, 15, 2.5f, 7, 7);
                    break;
                case "Map to Model":
                    g.DrawEllipse(pen, 3.5f, 8, 8, 8);
                    Arrow(g, pen, 13, 12, 20, 12);
                    break;
                case "Model to Map":
                    g.DrawEllipse(pen, 12.5f, 8, 8, 8);
                    Arrow(g, pen, 4, 12, 11, 12);
                    break;
                case "Convert Coordinates":
                    g.DrawEllipse(pen, 5, 5, 14, 14);
                    g.DrawEllipse(pen, 9, 5, 6, 14);
                    g.DrawLine(pen, 5, 12, 19, 12);
                    break;
                case "Active Extent":
                    foreach (var corner in new[] { new[] { 5f, 9f, 5f, 5f, 9f, 5f }, new[] { 15f, 5f, 19f, 5f, 19f, 9f }, new[] { 19f, 15f, 19f, 19f, 15f, 19f }, new[] { 9f, 19f, 5f, 19f, 5f, 15f } })
                        Lines(g, pen, corner);
                    break;
                case "Raster Sample":
                    for (var i = 0; i < 4; i++) g.DrawRectangle(pen, 5 + 7 * (i % 2), 5 + 7 * (i / 2), 7, 7);
                    g.FillEllipse(Brushes.Gold, 13, 13, 6, 6);
                    break;
                case "DEM to Mesh":
                    Mountain(g, pen);
                    g.DrawLine(pen, 10, 8, 13, 18);
                    break;
                case "Raster to Rhino":
                    g.DrawRectangle(pen, 4, 5, 16, 14);
                    Lines(g, pen, 5, 17, 10, 11, 13, 14, 16, 12, 19, 16);
                    g.FillEllipse(white, 14, 7, 3.5f, 3.5f);
                    break;
                case "Geometry to Raster":
                    Mountain(g, pen);
                    Arrow(g, pen, 18, 3, 18, 9);
                    break;
                case "Preview Changes":
                    g.DrawBezier(pen, 3, 12, 8, 4, 16, 4, 21, 12);
                    g.DrawBezier(pen, 3, 12, 8, 20, 16, 20, 21, 12);
                    g.FillEllipse(white, 9.5f, 9.5f, 5, 5);
                    break;
                case "Save QGIS Edits":
                    using (var thick = (Pen)pen.Clone())
                    {
                        thick.Width = 2.8f;
                        Lines(g, thick, 5, 13, 10, 18, 19, 6);
                    }
                    break;
                case "Layer Style":
                    g.FillEllipse(white, 4, 4, 9, 9);
                    g.DrawRectangle(pen, 11, 11, 8, 8);
                    break;
                case "Colour by Value":
                    g.FillRectangle(Brushes.Gold, 5, 6, 4, 12);
                    g.FillRectangle(Brushes.White, 10, 10, 4, 8);
                    g.FillRectangle(Brushes.LightSkyBlue, 15, 4, 4, 14);
                    break;
                case "Colour From Key":
                    g.FillEllipse(Brushes.Gold, 4, 5, 7, 7);
                    g.FillEllipse(Brushes.LightSkyBlue, 13, 8, 7, 7);
                    g.FillEllipse(Brushes.LightGreen, 7, 13, 7, 7);
                    break;
                case "Layer Labels":
                    Lines(g, pen, 4, 7, 14, 7, 20, 12, 14, 17, 4, 17, 4, 7);
                    g.FillEllipse(white, 13.5f, 10.5f, 3, 3);
                    break;
                case "Layer 3D Style":
                    Lines(g, pen, 5, 9, 12, 5, 19, 9, 12, 13, 5, 9);
                    Lines(g, pen, 5, 9, 5, 16, 12, 20, 19, 16, 19, 9);
                    g.DrawLine(pen, 12, 13, 12, 20);
                    break;
                case "QGIS Reference":
                    g.DrawEllipse(pen, 6, 6, 12, 12);
                    g.FillEllipse(Brushes.Gold, 10, 10, 4, 4);
                    foreach (var tick in new[] { new[] { 12f, 3f, 12f, 8f }, new[] { 12f, 16f, 12f, 21f }, new[] { 3f, 12f, 8f, 12f }, new[] { 16f, 12f, 21f, 12f } })
                        Lines(g, pen, tick);
                    break;
                case "QGIS Samples":
                    g.DrawString("?", new Font("Segoe UI", 17f, FontStyle.Bold, GraphicsUnit.Pixel), white, 6, 1);
                    break;
                default:
                    g.DrawString(name.Substring(0, Math.Min(2, name.Length)), big, white, 4, 5);
                    break;
            }
        }
    }
}
