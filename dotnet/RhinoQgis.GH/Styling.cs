using System;
using System.Collections.Generic;
using System.Drawing;
using System.Linq;
using System.Text.Json;
using Grasshopper.Kernel;

namespace RhinoQgis.GH
{
    /// <summary>Changes how a QGIS layer looks. While Apply is on, every change of an input
    /// shows in QGIS at once, so sliders and swatches work live. No data is changed, and the
    /// look is saved with the link file.</summary>
    public abstract class StyleComponent : QgisComponent
    {
        private string _applied = "";
        private string _report = "";

        protected StyleComponent(string name, string nickname, string description)
            : base(name, nickname, description
                + "\n\nWhile Apply is on, input changes show in QGIS at once. Inputs left empty are not changed. "
                + "Only the look changes, never the data.", "Style") { }

        protected static void Layer(GH_InputParamManager inputs) =>
            inputs.AddTextParameter("Layer", "L", "Linked layer name.", GH_ParamAccess.item);

        protected static void Apply(GH_InputParamManager inputs)
        {
            inputs.AddBooleanParameter("Apply", "A", "Style the layer while this is on.", GH_ParamAccess.item, false);
            for (var i = 1; i < inputs.ParamCount - 1; i++) inputs[i].Optional = true;
        }

        protected override void RegisterOutputParams(GH_OutputParamManager outputs) =>
            outputs.AddTextParameter("Report", "R", "What happened.", GH_ParamAccess.item);

        protected static string Rgba(Color c) => $"{c.R},{c.G},{c.B},{c.A}";

        protected static void Colour(IGH_DataAccess data, int input, string name, Dictionary<string, object> options)
        {
            var value = Color.Empty;
            if (data.GetData(input, ref value)) options[name] = Rgba(value);
        }

        protected static void Number(IGH_DataAccess data, int input, string name, Dictionary<string, object> options)
        {
            var value = 0.0;
            if (data.GetData(input, ref value)) options[name] = value;
        }

        protected static void Word(IGH_DataAccess data, int input, string name, Dictionary<string, object> options)
        {
            var value = "";
            if (data.GetData(input, ref value) && value.Length > 0) options[name] = value;
        }

        protected void Send(IGH_DataAccess data, int applyInput, string layer, string kind,
            Dictionary<string, object> options, Func<int, string> describe)
        {
            var apply = false;
            data.GetData(applyInput, ref apply);
            if (!apply)
            {
                _applied = "";
                Message = "off";
                data.SetData(0, "Switch Apply on to style the layer.");
                return;
            }
            var wanted = JsonSerializer.Serialize(new { layer, kind, options });
            if (wanted != _applied)
            {
                if (!TryCall("style", new { table = layer, kind, options }, out var result))
                {
                    _applied = "";
                    return;
                }
                _applied = wanted;
                var made = result.GetProperty("made");
                _report = describe(made.ValueKind == JsonValueKind.Number ? made.GetInt32() : 0);
            }
            Message = "applied";
            data.SetData(0, _report);
        }

        protected override void AppendAdditionalComponentMenuItems(System.Windows.Forms.ToolStripDropDown menu) =>
            Menu_AppendItem(menu, "Apply again (after data changed)", (s, e) => { _applied = ""; ExpireSolution(true); });
    }

    public class LayerStyle : StyleComponent
    {
        public LayerStyle() : base("Layer Style", "Style",
            "Fill, outline, line and point symbols of a layer, its opacity and visibility.") { }
        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b25");

        protected override void RegisterInputParams(GH_InputParamManager inputs)
        {
            Layer(inputs);
            inputs.AddColourParameter("Fill", "F", "Fill of polygons and points; the line colour if Outline is empty.", GH_ParamAccess.item);
            inputs.AddColourParameter("Outline", "O", "Outline colour; for lines, the line colour.", GH_ParamAccess.item);
            inputs.AddNumberParameter("Width", "W", "Line or outline width in millimetres.", GH_ParamAccess.item);
            inputs.AddTextParameter("Line type", "T", "solid, dash, dot, dash dot, no.", GH_ParamAccess.item);
            inputs.AddTextParameter("Hatch", "H", "Polygons: solid, no, horizontal, vertical, cross, b_diagonal, f_diagonal, diagonal_x, dense1.", GH_ParamAccess.item);
            inputs.AddNumberParameter("Point size", "S", "Points: size in millimetres.", GH_ParamAccess.item);
            inputs.AddTextParameter("Point shape", "P", "circle, square, diamond, triangle, pentagon, hexagon, star, cross.", GH_ParamAccess.item);
            inputs.AddNumberParameter("Opacity", "Op", "The whole layer, 0 to 1.", GH_ParamAccess.item);
            inputs.AddBooleanParameter("Visible", "V", "Show or hide the layer.", GH_ParamAccess.item);
            Apply(inputs);
        }

        protected override void SolveInstance(IGH_DataAccess data)
        {
            var layer = "";
            if (!data.GetData(0, ref layer)) return;
            var options = new Dictionary<string, object>();
            Colour(data, 1, "fill", options);
            Colour(data, 2, "outline", options);
            Number(data, 3, "width", options);
            Word(data, 4, "line_style", options);
            Word(data, 5, "pattern", options);
            Number(data, 6, "size", options);
            Word(data, 7, "marker", options);
            Number(data, 8, "opacity", options);
            var visible = true;
            if (data.GetData(9, ref visible)) options["visible"] = visible;
            Send(data, 10, layer, "symbol", options, _ => $"'{layer}' styled.");
        }
    }

    public class ColourByValue : StyleComponent
    {
        public ColourByValue() : base("Colour by Value", "By Value",
            "One colour for each value of a key, or a colour ramp over classes of a numeric key.") { }
        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b26");

        protected override void RegisterInputParams(GH_InputParamManager inputs)
        {
            Layer(inputs);
            inputs.AddTextParameter("Key", "K", "The key to colour by.", GH_ParamAccess.item);
            inputs.AddColourParameter("Colours", "C", "For values: used in turn. For classes: first and last are the ramp's ends.", GH_ParamAccess.list);
            inputs.AddIntegerParameter("Classes", "N", "0: a colour per value. More: that many equal steps of a number.", GH_ParamAccess.item, 0);
            Apply(inputs);
            inputs[1].Optional = false;
        }

        protected override void SolveInstance(IGH_DataAccess data)
        {
            string layer = "", key = "";
            if (!data.GetData(0, ref layer) || !data.GetData(1, ref key)) return;
            var colours = new List<Color>();
            data.GetDataList(2, colours);
            var classes = 0;
            data.GetData(3, ref classes);
            var options = new Dictionary<string, object>
            {
                ["field"] = key, ["colours"] = colours.Select(Rgba).ToList(), ["classes"] = classes,
            };
            Send(data, 4, layer, "by_value", options, made => $"'{layer}': {made} colour(s) by '{key}'.");
        }
    }

    public class ColourFromKey : StyleComponent
    {
        public ColourFromKey() : base("Colour From Key", "From Key",
            "Each element takes the colour written in one of its own keys, as '#ff8800' or '255,136,0'. "
            + "Write that key with Set Attribute or the Live Table to colour single elements.") { }
        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b27");

        protected override void RegisterInputParams(GH_InputParamManager inputs)
        {
            Layer(inputs);
            inputs.AddTextParameter("Key", "K", "The key that holds each element's colour.", GH_ParamAccess.item);
            Apply(inputs);
            inputs[1].Optional = false;
        }

        protected override void SolveInstance(IGH_DataAccess data)
        {
            string layer = "", key = "";
            if (!data.GetData(0, ref layer) || !data.GetData(1, ref key)) return;
            Send(data, 2, layer, "by_field", new Dictionary<string, object> { ["field"] = key },
                _ => $"'{layer}' takes its colours from '{key}'.");
        }
    }

    public class LayerLabels : StyleComponent
    {
        public LayerLabels() : base("Layer Labels", "Labels",
            "Labels on the QGIS map from a field name or any QGIS expression. Empty text switches them off.") { }
        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b28");

        protected override void RegisterInputParams(GH_InputParamManager inputs)
        {
            Layer(inputs);
            inputs.AddTextParameter("Text", "T", "A field name, or an expression such as \"name\" || ' ' || \"floors\".", GH_ParamAccess.item, "");
            inputs.AddNumberParameter("Size", "S", "Text size in points.", GH_ParamAccess.item);
            inputs.AddColourParameter("Colour", "C", "Text colour.", GH_ParamAccess.item);
            Apply(inputs);
        }

        protected override void SolveInstance(IGH_DataAccess data)
        {
            string layer = "", text = "";
            if (!data.GetData(0, ref layer)) return;
            data.GetData(1, ref text);
            var options = new Dictionary<string, object> { ["expression"] = text };
            Number(data, 2, "size", options);
            Colour(data, 3, "text_colour", options);
            Send(data, 4, layer, "labels", options, _ => text.Length > 0 ? $"'{layer}' labelled." : "Labels off.");
        }
    }

    public class Layer3DStyle : StyleComponent
    {
        public Layer3DStyle() : base("Layer 3D Style", "3D Style",
            "The layer's look in QGIS 3D map views: colour, extrusion height and offset.") { }
        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b29");

        protected override void RegisterInputParams(GH_InputParamManager inputs)
        {
            Layer(inputs);
            inputs.AddColourParameter("Colour", "C", "Surface colour.", GH_ParamAccess.item);
            inputs.AddTextParameter("Extrude", "H", "Height: a number, or an expression such as \"floors\" * 3.2.", GH_ParamAccess.item);
            inputs.AddNumberParameter("Offset", "O", "Raises the whole layer, in map units.", GH_ParamAccess.item);
            Apply(inputs);
        }

        protected override void SolveInstance(IGH_DataAccess data)
        {
            var layer = "";
            if (!data.GetData(0, ref layer)) return;
            var options = new Dictionary<string, object>();
            Colour(data, 1, "fill", options);
            Word(data, 2, "height", options);
            Number(data, 3, "offset", options);
            Send(data, 4, layer, "three_d", options, _ => $"3D look of '{layer}' set.");
        }
    }
}
