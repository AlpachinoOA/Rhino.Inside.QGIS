using System.Drawing;
using System.Drawing.Drawing2D;

namespace RhinoQgis
{
    /// <summary>The icon of the docked panel's tab, drawn here so that no image file is needed:
    /// two linked rings on QGIS green.</summary>
    internal static class PanelIcon
    {
        public static Icon Make()
        {
            using var bitmap = new Bitmap(32, 32);
            using (var g = Graphics.FromImage(bitmap))
            {
                g.SmoothingMode = SmoothingMode.AntiAlias;
                using var back = new SolidBrush(Color.FromArgb(88, 150, 50));
                g.FillEllipse(back, 0, 0, 31, 31);
                using var white = new Pen(Color.White, 3f);
                using var gold = new Pen(Color.FromArgb(240, 200, 90), 3f);
                g.DrawEllipse(white, 6, 10, 13, 13);
                g.DrawEllipse(gold, 13, 9, 13, 13);
            }
            return Icon.FromHandle(bitmap.GetHicon());
        }
    }
}
