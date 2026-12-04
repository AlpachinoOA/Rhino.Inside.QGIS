using System;
using System.Drawing;
using Grasshopper.Kernel;
using Rhino;
using Rhino.Geometry;
using RhinoQgis.Gis;

namespace RhinoQgis.GH
{
    /// <summary>The document's coordinate system and Earth Anchor Point, with no QGIS and no link needed.</summary>
    public class ProjectCrsInfo : GH_Component
    {
        public ProjectCrsInfo() : base("Project CRS", "CRS",
            "The coordinate system (EPSG code) of this Rhino document, where Rhino's 0,0,0 lies in it, and the latitude and longitude of that point "
            + "(Rhino's Earth Anchor Point). Set it with Set Project CRS or the RQProjectCrs command.", "QGIS", "Coordinates") { }

        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b30");
        protected override Bitmap Icon => Icons.For(Name, SubCategory);

        protected override void RegisterInputParams(GH_InputParamManager inputs) { }

        protected override void RegisterOutputParams(GH_OutputParamManager outputs)
        {
            outputs.AddTextParameter("CRS", "C", "The coordinate system, empty when none was set.", GH_ParamAccess.item);
            outputs.AddPointParameter("Origin", "O", "East, north and up of Rhino's 0,0,0 in that system.", GH_ParamAccess.item);
            outputs.AddNumberParameter("Latitude", "Lat", "Latitude of Rhino's 0,0,0 (Earth Anchor Point), 0 when unknown.", GH_ParamAccess.item);
            outputs.AddNumberParameter("Longitude", "Lon", "Longitude of Rhino's 0,0,0 (Earth Anchor Point), 0 when unknown.", GH_ParamAccess.item);
            outputs.AddNumberParameter("Elevation", "Z", "Elevation of Rhino's 0,0,0 (Earth Anchor Point).", GH_ParamAccess.item);
            outputs.AddBooleanParameter("Set", "S", "True when the document has a coordinate system.", GH_ParamAccess.item);
        }

        protected override void SolveInstance(IGH_DataAccess data)
        {
            var project = GisProject.Get(RhinoDoc.ActiveDoc);
            data.SetData(0, project.Crs);
            data.SetData(1, new Point3d(project.Origin[0], project.Origin[1], project.Origin[2]));
            data.SetData(2, project.Latitude);
            data.SetData(3, project.Longitude);
            data.SetData(4, project.Elevation);
            data.SetData(5, project.IsSet);
            if (!project.IsSet) AddRuntimeMessage(GH_RuntimeMessageLevel.Remark, "This document has no coordinate system yet. Use Set Project CRS, or type RQProjectCrs in Rhino.");
        }
    }

    public class SetProjectCrs : GH_Component
    {
        public SetProjectCrs() : base("Set Project CRS", "Set CRS",
            "Sets the coordinate system (EPSG code) of this Rhino document and where Rhino's 0,0,0 lies in it, and optionally Rhino's Earth Anchor Point. "
            + "Give the origin as east, north, up, or as latitude and longitude. Nothing changes until Apply is on.", "QGIS", "Coordinates") { }

        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b31");
        protected override Bitmap Icon => Icons.For(Name, SubCategory);

        protected override void RegisterInputParams(GH_InputParamManager inputs)
        {
            inputs.AddTextParameter("CRS", "C", "An EPSG code such as EPSG:32635, or a definition.", GH_ParamAccess.item);
            inputs.AddPointParameter("Origin", "O", "East, north and up of Rhino's 0,0,0 in that system.", GH_ParamAccess.item);
            inputs.AddNumberParameter("Latitude", "Lat", "Instead of Origin: latitude of Rhino's 0,0,0.", GH_ParamAccess.item);
            inputs.AddNumberParameter("Longitude", "Lon", "Instead of Origin: longitude of Rhino's 0,0,0.", GH_ParamAccess.item);
            inputs.AddBooleanParameter("Anchor", "A", "Also set Rhino's Earth Anchor Point (latitude, longitude and true north).", GH_ParamAccess.item, true);
            inputs.AddBooleanParameter("Apply", "Apply", "False only shows what would be set.", GH_ParamAccess.item, false);
            inputs[1].Optional = true; inputs[2].Optional = true; inputs[3].Optional = true;
        }

        protected override void RegisterOutputParams(GH_OutputParamManager outputs)
        {
            outputs.AddTextParameter("Report", "R", "What was set, or would be.", GH_ParamAccess.item);
            outputs.AddPointParameter("Origin", "O", "East, north and up that were used.", GH_ParamAccess.item);
        }

        protected override void SolveInstance(IGH_DataAccess data)
        {
            string crs = ""; var origin = Point3d.Unset; double lat = double.NaN, lon = double.NaN; bool anchor = true, apply = false;
            if (!data.GetData(0, ref crs) || crs.Trim().Length == 0) { AddRuntimeMessage(GH_RuntimeMessageLevel.Warning, "Give a coordinate system, for example EPSG:32635."); return; }
            var haveOrigin = data.GetData(1, ref origin) && origin.IsValid;
            var haveLat = data.GetData(2, ref lat) & data.GetData(3, ref lon);
            data.GetData(4, ref anchor); data.GetData(5, ref apply);
            try
            {
                double[] numbers;
                if (haveOrigin) numbers = new[] { origin.X, origin.Y, origin.Z };
                else if (haveLat)
                {
                    using var target = Crs.Parse(crs.Trim());
                    using var geographic = Crs.Parse("EPSG:4326");
                    numbers = Crs.Move(new[] { lon, lat, 0.0 }, geographic, target);
                }
                else { AddRuntimeMessage(GH_RuntimeMessageLevel.Warning, "Give an origin (east, north, up) or a latitude and longitude."); return; }
                data.SetData(1, new Point3d(numbers[0], numbers[1], numbers[2]));
                var doc = RhinoDoc.ActiveDoc;
                if (!apply) { data.SetData(0, $"Would set {crs.Trim()} with Rhino's 0,0,0 at {numbers[0]:0.###}, {numbers[1]:0.###}, {numbers[2]:0.###}. Switch Apply on."); return; }
                var now = GisProject.Get(doc);
                var same = string.Equals(now.Crs, crs.Trim(), StringComparison.OrdinalIgnoreCase) && Math.Abs(now.Origin[0] - numbers[0]) < 1e-9 && Math.Abs(now.Origin[1] - numbers[1]) < 1e-9 && Math.Abs(now.Origin[2] - numbers[2]) < 1e-9;
                data.SetData(0, same ? "Already set." : GisProject.Set(doc, crs, numbers, anchor));
            }
            catch (GisException error) { AddRuntimeMessage(GH_RuntimeMessageLevel.Error, error.Message); }
        }
    }
}
