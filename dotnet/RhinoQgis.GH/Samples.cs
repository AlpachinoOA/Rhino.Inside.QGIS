using System;
using System.Collections.Generic;
using System.Drawing;
using System.Linq;
using System.Windows.Forms;
using Grasshopper;
using Grasshopper.Kernel;
using Grasshopper.Kernel.Special;
using Grasshopper.Kernel.Parameters;
using RhinoQgis;

namespace RhinoQgis.GH
{
    /// <summary>No inputs or outputs: right-click it to place a working example, with its
    /// explanation, on the canvas. The examples are built from the components themselves,
    /// so they always match the installed version.</summary>
    public class QgisSamples : QgisComponent
    {
        public QgisSamples() : base("QGIS Samples", "Samples",
            "Right-click for examples by topic. Each one is placed below this component with an explanation. "
            + "Nothing is written to QGIS until you switch an example's toggle on.", "Help") { }

        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b24");

        protected override void RegisterInputParams(GH_InputParamManager inputs) { }
        protected override void RegisterOutputParams(GH_OutputParamManager outputs) { }
        protected override void SolveInstance(IGH_DataAccess data) => Message = "right-click for samples";

        protected override void AppendAdditionalComponentMenuItems(ToolStripDropDown menu)
        {
            foreach (var chapter in Sample.All.GroupBy(s => s.Chapter))
            {
                var heading = Menu_AppendItem(menu, chapter.Key);
                foreach (var sample in chapter)
                {
                    var chosen = sample;
                    var item = Menu_AppendItem(heading.DropDown, chosen.Title, (s, e) => Place(chosen));
                    item.ToolTipText = chosen.Help;
                }
            }
        }

        /// <summary>Puts one sample on this component's canvas, as one undo step.</summary>
        public void Place(Sample sample)
        {
            var document = OnPingDocument();
            if (document == null) return;
            // below everything already there, so that samples never lie on top of each other
            var lowest = document.Objects.Where(o => o.Attributes != null)
                .Select(o => o.Attributes.Bounds.Bottom).DefaultIfEmpty(Attributes.Pivot.Y).Max();
            var canvas = new SampleCanvas(document, new PointF(Attributes.Pivot.X, lowest + 70));
            canvas.Note(sample.Title.ToUpperInvariant() + "\n\n" + sample.Help, 0, 0, 340, 190);
            sample.Build(canvas);
            canvas.Finish(sample.Title);
            document.ScheduleSolution(20);
        }

        /// <summary>For tests: places the sample with this title and reports what it made.</summary>
        public int PlaceByTitle(string title)
        {
            var before = OnPingDocument()?.ObjectCount ?? 0;
            Place(Sample.All.Single(s => s.Title == title));
            return (OnPingDocument()?.ObjectCount ?? 0) - before;
        }

        public static List<string> Titles() => Sample.All.Select(s => s.Title).ToList();
    }

    /// <summary>Places and wires objects relative to a sample's top left corner.</summary>
    public sealed class SampleCanvas
    {
        private readonly GH_Document _document;
        private readonly PointF _origin;
        private readonly List<IGH_DocumentObject> _made = new List<IGH_DocumentObject>();

        internal SampleCanvas(GH_Document document, PointF origin)
        {
            _document = document;
            _origin = origin;
        }

        private T Add<T>(T item, float x, float y) where T : IGH_DocumentObject
        {
            if (item.Attributes == null) item.CreateAttributes();
            item.Attributes!.Pivot = new PointF(_origin.X + x, _origin.Y + y);
            _document.AddObject(item, false);
            item.Attributes.ExpireLayout();
            _made.Add(item);
            return item;
        }

        /// <summary>A panel with explanation text.</summary>
        public GH_Panel Note(string text, float x, float y, float width, float height)
        {
            var panel = Panel(text, "Read me", x, y, width, height);
            panel.Properties.Colour = Color.FromArgb(255, 214, 236, 214);
            return panel;
        }

        /// <summary>A panel feeding an input. Several lines are several list items.</summary>
        public GH_Panel Panel(string text, string name, float x, float y, float width = 150, float height = 44)
        {
            var panel = new GH_Panel { NickName = name };
            panel.CreateAttributes();
            panel.UserText = text;
            panel.Properties.Multiline = name == "Read me";
            Add(panel, x, y);
            panel.Attributes.Bounds = new RectangleF(_origin.X + x, _origin.Y + y, width, height);
            return panel;
        }

        /// <summary>An output panel showing what arrives.</summary>
        public GH_Panel Show(IGH_Param source, string name, float x, float y)
        {
            var panel = Panel("", name, x, y, 230, 110);
            panel.AddSource(source);
            return panel;
        }

        public GH_ColourSwatch Swatch(string name, Color colour, float x, float y)
        {
            var swatch = Add(new GH_ColourSwatch { NickName = name }, x, y);
            swatch.SwatchColour = colour;
            return swatch;
        }

        public GH_BooleanToggle Toggle(string name, float x, float y) =>
            Add(new GH_BooleanToggle { NickName = name, Value = false }, x, y);

        public IGH_Component Component<T>(float x, float y) where T : GH_Component, new() => Add(new T(), x, y);

        /// <summary>The first linked layer that holds one of these kinds (empty: any), or "".</summary>
        public static string FirstLayer(params string[] families)
        {
            try
            {
                var reply = Bridge.Call("gh", new { call = "layers", args = new { } });
                if (!reply.Ok) return "";
                foreach (var layer in reply.Data.GetProperty("result").EnumerateArray())
                {
                    var family = layer.GetProperty("family").GetString() ?? "";
                    if (families.Length == 0 || families.Contains(family)) return layer.GetProperty("table").GetString() ?? "";
                }
            }
            catch (Exception) { }
            return "";
        }

        /// <summary>A layer-name panel already holding the name of a linked layer, so the sample works at once.</summary>
        public GH_Panel LayerPanel(float x, float y, params string[] families)
        {
            var name = FirstLayer(families);
            return Panel(name.Length > 0 ? name : "Type a layer name here", "Layer", x, y);
        }

        /// <summary>A key-name panel holding the first key the chosen layer really has (else a hint).</summary>
        public GH_Panel KeyPanel(string title, float x, float y, GH_Panel layer)
        {
            var found = "";
            try
            {
                var reply = Bridge.Call("gh", new { call = "attribute_list", args = new { } });
                if (reply.Ok)
                    foreach (var row in reply.Data.GetProperty("result").GetProperty("rows").EnumerateArray())
                    {
                        var key = row.GetProperty("key").GetString() ?? "";
                        if (row.GetProperty("table").GetString() == layer.UserText && row.GetProperty("status").GetString() == "active"
                            && key.Length > 0 && !key.StartsWith("rq_")) { found = key; break; }
                    }
            }
            catch (Exception) { }
            return Panel(found.Length > 0 ? found : "name_of_a_key", title, x, y);
        }

        public GH_NumberSlider Slider(string name, double low, double value, double high, float x, float y)
        {
            var slider = new GH_NumberSlider { NickName = name };
            slider.CreateAttributes();
            slider.SetInitCode(string.Format(System.Globalization.CultureInfo.InvariantCulture, "{0} < {1} < {2}", low, value, high));
            Add(slider, x, y);
            slider.Attributes.Bounds = new RectangleF(_origin.X + x, _origin.Y + y, 180, 20);
            return slider;
        }

        /// <summary>A component that ships with Grasshopper, by name; null when this Grasshopper has none.</summary>
        public IGH_Component? Native(string name, float x, float y)
        {
            var proxy = Instances.ComponentServer.ObjectProxies.FirstOrDefault(p =>
                p.Desc.Name == name && p.Kind == GH_ObjectType.CompiledObject && !p.Obsolete);
            return proxy?.CreateInstance() is IGH_Component made ? Add(made, x, y) : null;
        }

        /// <summary>A coloured box around parts of a sample, named for the step they stand for.</summary>
        public void Step(string name, Color colour, params IGH_DocumentObject?[] parts)
        {
            var members = parts.Where(p => p != null).Select(p => p!).ToList();
            if (members.Count == 0) return;
            var group = new GH_Group { NickName = name, Colour = colour };
            group.CreateAttributes();
            foreach (var item in members) group.AddObject(item.InstanceGuid);
            _document.AddObject(group, false);
            _made.Add(group);
        }

        public static readonly Color Read = Color.FromArgb(70, 70, 140, 220), Change = Color.FromArgb(70, 240, 170, 60),
            Write = Color.FromArgb(70, 90, 190, 110);

        public static IGH_Param In(IGH_Component component, int index) => component.Params.Input[index];
        public static IGH_Param Out(IGH_Component component, int index) => component.Params.Output[index];

        public static void Wire(IGH_Param from, IGH_Component to, int input) => In(to, input).AddSource(from);

        internal void Finish(string title)
        {
            var group = new GH_Group { NickName = title, Colour = Color.FromArgb(60, 88, 150, 60) };
            group.CreateAttributes();
            foreach (var item in _made) group.AddObject(item.InstanceGuid);
            _document.AddObject(group, false);
            _made.Add(group);
            _document.UndoUtil.RecordAddObjectEvent("QGIS sample", _made);
        }
    }

    /// <summary>One example: where it is listed, what it explains and how it is built.</summary>
    public sealed class Sample
    {
        public string Chapter = "", Title = "", Help = "";
        public Action<SampleCanvas> Build = _ => { };

        private static Sample Of(string chapter, string title, string help, Action<SampleCanvas> build) =>
            new Sample { Chapter = chapter, Title = title, Help = help, Build = build };

        private const string LayerHint = "Type a layer name here";

        public static readonly IReadOnlyList<Sample> All = new List<Sample>
        {
            Of("1 · Start here", "What is linked",
                "Link Info shows the coordinate system and where Rhino's 0,0,0 lies on the map. Query Layers lists "
                + "the linked layers: copy one of these names into the other examples.\n\nStart Grasshopper from QGIS, "
                + "with a link open.", c =>
                {
                    var info = c.Component<LinkInfo>(430, 40);
                    var layers = c.Component<QueryLayers>(430, 190);
                    c.Show(SampleCanvas.Out(info, 0), "Coordinate system", 560, 0);
                    c.Show(SampleCanvas.Out(layers, 0), "Layers", 560, 150);
                    c.Step("1 What the link is", SampleCanvas.Read, info, layers);
                    // a Rhino position, moved to the map and back: the same two components the geometry uses
                    var x = c.Slider("X", -500, 0, 500, 370, 320);
                    var y = c.Slider("Y", -500, 0, 500, 370, 345);
                    var z = c.Slider("Z", -50, 0, 50, 370, 370);
                    var point = c.Native("Construct Point", 600, 330);
                    var toMap = c.Component<ModelToMap>(800, 340);
                    if (point != null)
                    {
                        SampleCanvas.Wire(x, point, 0);
                        SampleCanvas.Wire(y, point, 1);
                        SampleCanvas.Wire(z, point, 2);
                        SampleCanvas.Wire(SampleCanvas.Out(point, 0), toMap, 0);
                        c.Show(SampleCanvas.Out(toMap, 0), "Map position", 980, 320);
                    }
                    c.Step("2 A Rhino position on the map", SampleCanvas.Change, x, y, z, point, toMap);
                }),
            Of("1 · Start here", "Features and their values",
                "Query Features reads shapes and key-values of one layer. Put a layer name in the panel. "
                + "Right-click the component and tick 'Update on change' to follow edits made in QGIS or Rhino.", c =>
                {
                    var name = c.LayerPanel(370, 60);
                    var query = c.Component<QueryFeatures>(610, 80);
                    SampleCanvas.Wire(name, query, 0);
                    c.Show(SampleCanvas.Out(query, 2), "Keys", 760, 40);
                    c.Show(SampleCanvas.Out(query, 3), "Values", 760, 170);
                    c.Step("Read a layer", SampleCanvas.Read, name, query);
                }),
            Of("1 · Start here", "Reference QGIS objects",
                "1  Select features on the map, on any linked layer.\n2  Double-click QGIS Reference: the definition "
                + "now keeps hold of them, also after saving it.\nIts shapes (G), layers, keys and values follow your "
                + "edits. Right-click it to add more, to take the Rhino selection instead, or to select them again.", c =>
                {
                    var reference = c.Component<QgisReference>(450, 90);
                    c.Show(SampleCanvas.Out(reference, 2), "Layers", 600, 20);
                    c.Show(SampleCanvas.Out(reference, 4), "Values", 600, 150);
                }),
            Of("2 · Attributes", "Edit values in a table",
                "Type a layer name, then double-click Live Table. Edit any cell: the value goes to QGIS, and to Rhino "
                + "while the link is live. Changes made in QGIS (also by the field calculator) appear in the table.",
                c =>
                {
                    var name = c.LayerPanel(370, 60);
                    var table = c.Component<LiveTable>(620, 90);
                    SampleCanvas.Wire(name, table, 0);
                }),
            Of("2 · Attributes", "Calculate and write back",
                "Reads one key, lets you change the values with any Grasshopper components between the two, and "
                + "writes them to another key. Only changed cells are written, and only while Apply is on.\n\n"
                + "1 Layer name  2 Key to read  3 Key to write  4 Switch Apply on.", c =>
                {
                    var name = c.LayerPanel(370, 40);
                    var read = c.KeyPanel("Read key", 370, 100, name);
                    var write = c.Panel("result", "Write key", 370, 160);
                    var table = c.Component<AttributeTable>(620, 90);
                    SampleCanvas.Wire(name, table, 0);
                    SampleCanvas.Wire(read, table, 1);
                    var apply = c.Toggle("Apply", 1010, 260);
                    var writer = c.Component<WriteAttributeTable>(1160, 120);
                    SampleCanvas.Wire(name, writer, 0);
                    SampleCanvas.Wire(SampleCanvas.Out(table, 0), writer, 1);
                    SampleCanvas.Wire(write, writer, 2);
                    // the middle step: any components will do. Here every value is multiplied by a factor.
                    var factor = c.Slider("Factor", 0, 3.2, 10, 780, 230);
                    var times = c.Native("Multiplication", 800, 140);
                    if (times != null)
                    {
                        SampleCanvas.Wire(SampleCanvas.Out(table, 2), times, 0);
                        SampleCanvas.Wire(factor, times, 1);
                        SampleCanvas.Wire(SampleCanvas.Out(times, 0), writer, 3);
                        c.Show(SampleCanvas.Out(times, 0), "New values", 960, 20);
                    }
                    else SampleCanvas.Wire(SampleCanvas.Out(table, 2), writer, 3);
                    SampleCanvas.Wire(apply, writer, 4);
                    c.Step("1 Read", SampleCanvas.Read, name, read, table);
                    c.Step("2 Change", SampleCanvas.Change, factor, times);
                    c.Step("3 Write", SampleCanvas.Write, write, apply, writer);
                }),
            Of("2 · Attributes", "Field calculator",
                "Double-click Live Table, then press 'Field calculator'.\n"
                + "Choose where the result goes (or a new column), type a QGIS expression such as \"floors\" * 3.2, "
                + "press Preview to check it, then OK. Select rows first to calculate only those.", c =>
                {
                    var name = c.LayerPanel(370, 60);
                    var table = c.Component<LiveTable>(620, 90);
                    SampleCanvas.Wire(name, table, 0);
                }),
            Of("6 · Styling in QGIS", "Colours, lines and points of a layer",
                "1  Type a layer name.\n2  Switch Apply on.\n3  Change the colour swatches or the width: QGIS follows "
                + "at once. Add sliders or panels to the other inputs (line type, hatch, point shape, opacity). "
                + "Only the look changes, never the data.", c =>
                {
                    var name = c.LayerPanel(370, 40);
                    var fill = c.Swatch("Fill", System.Drawing.Color.FromArgb(200, 240, 160, 60), 400, 100);
                    var line = c.Swatch("Outline", System.Drawing.Color.FromArgb(255, 90, 50, 20), 400, 135);
                    var width = c.Panel("0.4", "Width", 370, 170);
                    var apply = c.Toggle("Apply", 400, 240);
                    var style = c.Component<LayerStyle>(650, 140);
                    SampleCanvas.Wire(name, style, 0);
                    SampleCanvas.Wire(fill, style, 1);
                    SampleCanvas.Wire(line, style, 2);
                    SampleCanvas.Wire(width, style, 3);
                    SampleCanvas.Wire(apply, style, 10);
                    c.Show(SampleCanvas.Out(style, 0), "Report", 800, 100);
                }),
            Of("6 · Styling in QGIS", "Colour a layer by its values",
                "Type a layer and a key. With Classes 0 every value gets its own colour; give a number such as 5 to "
                + "shade a numeric key in steps. Switch Apply on. Labels and 3D height work the same way with the two "
                + "components below.", c =>
                {
                    var name = c.LayerPanel(370, 40);
                    var key = c.KeyPanel("Key", 370, 100, name);
                    var classes = c.Panel("0", "Classes", 370, 160);
                    var apply = c.Toggle("Apply", 400, 230);
                    var colour = c.Component<ColourByValue>(640, 90);
                    SampleCanvas.Wire(name, colour, 0);
                    SampleCanvas.Wire(key, colour, 1);
                    SampleCanvas.Wire(classes, colour, 3);
                    SampleCanvas.Wire(apply, colour, 4);
                    var labels = c.Component<LayerLabels>(640, 210);
                    SampleCanvas.Wire(name, labels, 0);
                    SampleCanvas.Wire(key, labels, 1);
                    var extrude = c.Component<Layer3DStyle>(640, 320);
                    SampleCanvas.Wire(name, extrude, 0);
                }),
            Of("3 · Geometry", "Add geometry to a layer",
                "Connect points, curves or surfaces to G (right-click G, Set Multiple Geometries). Type the name of "
                + "a linked layer that holds that kind of shape, then switch Apply on. Re-running updates the same "
                + "features instead of adding copies.", c =>
                {
                    var name = c.LayerPanel(370, 40, "point");
                    var apply = c.Toggle("Apply", 400, 160);
                    var spacing = c.Slider("Spacing", 1, 10, 100, 370, 260);
                    var count = c.Slider("Count", 1, 5, 30, 370, 285);
                    var series = c.Native("Series", 620, 250);
                    var point = c.Native("Construct Point", 800, 250);
                    var add = c.Component<AddFeatures>(1000, 100);
                    SampleCanvas.Wire(name, add, 0);
                    SampleCanvas.Wire(apply, add, 5);
                    if (series != null && point != null)
                    {
                        SampleCanvas.Wire(spacing, series, 1);
                        SampleCanvas.Wire(count, series, 2);
                        SampleCanvas.Wire(SampleCanvas.Out(series, 0), point, 0);
                        SampleCanvas.Wire(SampleCanvas.Out(point, 0), add, 1);
                    }
                    c.Show(SampleCanvas.Out(add, 1), "Report", 1160, 60);
                    c.Step("1 Make points", SampleCanvas.Change, spacing, count, series, point);
                    c.Step("2 Add to the layer", SampleCanvas.Write, name, apply, add);
                }),
            Of("3 · Geometry", "Filter and select",
                "Reads a layer, keeps the features inside the area QGIS shows, and selects them in QGIS when Run "
                + "turns on.", c =>
                {
                    var name = c.LayerPanel(370, 40);
                    var query = c.Component<QueryFeatures>(580, 60);
                    SampleCanvas.Wire(name, query, 0);
                    var extent = c.Component<ActiveExtent>(580, 190);
                    var filter = c.Component<FilterFeatures>(760, 110);
                    SampleCanvas.Wire(SampleCanvas.Out(query, 0), filter, 0);
                    SampleCanvas.Wire(SampleCanvas.Out(extent, 0), filter, 1);
                    var run = c.Toggle("Run", 780, 220);
                    var select = c.Component<SelectFeatures>(940, 140);
                    SampleCanvas.Wire(SampleCanvas.Out(filter, 0), select, 0);
                    SampleCanvas.Wire(run, select, 2);
                }),
            Of("4 · Terrain and rasters", "Terrain mesh from a DEM",
                "Builds a mesh of the ground under the area QGIS shows. Type the name of a QGIS elevation raster and "
                + "a spacing in map units. Zoom QGIS in first: a smaller area or a larger spacing is faster.", c =>
                {
                    var raster = c.Panel("name of the DEM", "Raster", 370, 40);
                    var spacing = c.Panel("5", "Spacing", 370, 100);
                    var extent = c.Component<ActiveExtent>(400, 180);
                    var terrain = c.Component<DemToMesh>(620, 110);
                    SampleCanvas.Wire(raster, terrain, 0);
                    SampleCanvas.Wire(SampleCanvas.Out(extent, 0), terrain, 1);
                    SampleCanvas.Wire(spacing, terrain, 2);
                }),
            Of("4 · Terrain and rasters", "A QGIS raster as a picture",
                "Places an aerial photo or any other QGIS raster under the model, exactly where it belongs. "
                + "Type the raster's name and switch Run on. Running again replaces the picture.", c =>
                {
                    var raster = c.Panel("name of the raster", "Raster", 370, 40);
                    var run = c.Toggle("Run", 400, 110);
                    var place = c.Component<RasterToRhino>(620, 80);
                    SampleCanvas.Wire(raster, place, 0);
                    SampleCanvas.Wire(run, place, 1);
                    c.Show(SampleCanvas.Out(place, 0), "Report", 780, 40);
                }),
            Of("4 · Terrain and rasters", "Surfaces to an elevation raster",
                "Turns Rhino surfaces or meshes into a height raster in QGIS. Set G to your geometry (right-click, "
                + "Set Multiple Geometries), choose a cell size, switch Run on.", c =>
                {
                    var size = c.Panel("1", "Cell size", 370, 60);
                    var run = c.Toggle("Run", 400, 150);
                    var make = c.Component<GeometryToRaster>(620, 100);
                    SampleCanvas.Wire(size, make, 1);
                    SampleCanvas.Wire(run, make, 3);
                    c.Show(SampleCanvas.Out(make, 0), "Report", 780, 60);
                }),
            Of("5 · Files", "Read or import a shapefile",
                "1  Paste the full path of a .shp file into the File panel. Its shapes (G), attribute names (K) and "
                + "values (V, one branch per feature) come out at once; nothing is changed yet.\n"
                + "2  Switch Import on to bring it in. With a link open it becomes a linked layer; without one, "
                + "Rhino objects with the values as key-value pairs.", c =>
                {
                    var path = c.Panel("C:\\path\\to\\file.shp", "File", 370, 50, 220);
                    var run = c.Toggle("Import", 400, 120);
                    var load = c.Component<ImportShapefile>(660, 90);
                    SampleCanvas.Wire(path, load, 0);
                    SampleCanvas.Wire(run, load, 1);
                    c.Show(SampleCanvas.Out(load, 1), "Keys", 820, 20);
                    c.Show(SampleCanvas.Out(load, 2), "Values", 820, 140);
                    c.Show(SampleCanvas.Out(load, 4), "Report", 820, 260);
                }),
            Of("5 · Files", "Preview and save QGIS edits",
                "Writing has two steps, as in QGIS itself.\n"
                + "Apply (on the writing components) puts changes INTO QGIS. You see them and can undo them, but they "
                + "are not in the file yet.\n"
                + "Save QGIS Edits KEEPS them: switch Run on. (Or tick 'Save after writing' on a writer.)\n"
                + "Preview Changes shows what is still waiting to travel between QGIS and Rhino.", c =>
                {
                    var preview = c.Component<PreviewChanges>(430, 50);
                    c.Show(SampleCanvas.Out(preview, 0), "Waiting", 580, 0);
                    var run = c.Toggle("Run", 430, 180);
                    var commit = c.Component<Commit>(620, 180);
                    SampleCanvas.Wire(run, commit, 0);
                    c.Show(SampleCanvas.Out(commit, 0), "Report", 780, 150);
                }),
        };
    }
}
