using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Text;
using System.Text.Json;
using Grasshopper;
using Grasshopper.Kernel;
using Grasshopper.Kernel.Data;
using Grasshopper.Kernel.Types;
using Rhino.FileIO;
using Rhino.Geometry;
using Rhino.Runtime;

namespace RhinoQgis.GH
{
    public class QgisInfo : GH_AssemblyInfo
    {
        public override string Name => "Rhino.Inside QGIS";
        public override System.Drawing.Bitmap Icon => Icons.For("QGIS Samples", "Help");
        public override string Description => "Read and write the QGIS layers of the open link.";
        public override Guid Id => new Guid("0b7c5d2e-93a1-4f6a-8d4e-1c2f9a7b5e30");
        public override string AuthorName => "Rhino.Inside.QGIS developers";
        public override string Version => "0.3.0";
    }

    /// <summary>Geometry in the bridge's form: zlib-compressed Rhino JSON, base64.</summary>
    internal static class Wire
    {
        public static string Encode(GeometryBase geometry)
        {
            var options = new SerializationOptions { WriteUserData = true };
            var bytes = Encoding.UTF8.GetBytes(geometry.ToJSON(options));
            using var packed = new MemoryStream();
            using (var zip = new ZLibStream(packed, CompressionLevel.Optimal, leaveOpen: true))
                zip.Write(bytes, 0, bytes.Length);
            return Convert.ToBase64String(packed.ToArray());
        }

        public static GeometryBase? Decode(string text)
        {
            using var packed = new MemoryStream(Convert.FromBase64String(text));
            using var zip = new ZLibStream(packed, CompressionMode.Decompress);
            using var reader = new StreamReader(zip, Encoding.UTF8);
            return CommonObject.FromJSON(reader.ReadToEnd()) as GeometryBase;
        }

        /// <summary>The Grasshopper form of a shape. When it stands for one object that exists in the Rhino
        /// document, the goo carries that object's id (as a Geometry parameter does for referenced Rhino
        /// objects), so plug-ins that read a Rhino object's attributes from its id, such as Elefront,
        /// find the object and its user text.</summary>
        public static object ToGoo(GeometryBase geometry, string? objectId, bool onlyShape = true)
        {
            var goo = ToGoo(geometry);
            if (onlyShape && objectId != null && Guid.TryParse(objectId, out var id) && goo is IGH_GeometricGoo geometric
                && Rhino.RhinoDoc.ActiveDoc?.Objects.FindId(id) != null)
                geometric.ReferenceID = id;
            return goo;
        }

        public static object ToGoo(GeometryBase geometry) => geometry switch
        {
            Rhino.Geometry.Point point => new GH_Point(point.Location),
            Curve curve => new GH_Curve(curve),
            Brep brep => new GH_Brep(brep),
            Mesh mesh => new GH_Mesh(mesh),
            SubD subd => new GH_SubD(subd),
            _ => new GH_ObjectWrapper(geometry),
        };
    }

    public abstract class QgisComponent : GH_Component
    {
        protected QgisComponent(string name, string nickname, string description, string panel)
            : base(name, nickname, description, "QGIS", panel) { }

        protected override System.Drawing.Bitmap Icon => Icons.For(Name, SubCategory);

        /// <summary>True for components that also work in a Rhino that QGIS did not start.</summary>
        protected virtual bool WorksAlone => false;

        /// <summary>In a Rhino on its own only the components that need no link show in the toolbar and in the search.</summary>
        public override GH_Exposure Exposure => Bridge.Connected || WorksAlone ? GH_Exposure.primary : GH_Exposure.hidden;

        /// <summary>Calls the QGIS side. Problems become component messages.</summary>
        protected bool TryCall(string call, object? arguments, out JsonElement result)
        {
            result = default;
            var reply = Bridge.Call("gh", new { call, args = arguments ?? new { } });
            if (!reply.Ok)
            {
                AddRuntimeMessage(Bridge.Connected ? GH_RuntimeMessageLevel.Error : GH_RuntimeMessageLevel.Warning,
                    Bridge.Connected ? reply.Error : "QGIS is not connected.");
                return false;
            }
            result = reply.Data.GetProperty("result");
            return true;
        }

        protected static List<string> Strings(JsonElement array) =>
            array.EnumerateArray().Select(v => v.ValueKind == JsonValueKind.Null ? null! : v.ToString()).ToList();

        protected static string Text(JsonElement element, string name) => Reply.TextOf(element, name);

        protected void ShowProblems(JsonElement result)
        {
            if (!result.TryGetProperty("problems", out var problems)) return;
            foreach (var problem in problems.EnumerateArray())
                AddRuntimeMessage(GH_RuntimeMessageLevel.Error, problem.GetString());
        }

        protected List<string> InputList(IGH_DataAccess data, int index)
        {
            var values = new List<string>();
            data.GetDataList(index, values);
            return values;
        }
    }
}
