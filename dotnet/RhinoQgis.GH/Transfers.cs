using System;
using System.Collections.Generic;
using System.Linq;
using Grasshopper.Kernel;
using Rhino.Geometry;

namespace RhinoQgis.GH
{
    public class RasterToRhino : TriggeredComponent
    {
        public RasterToRhino() : base("Raster to Rhino", "Raster Picture",
            "Places a QGIS raster in the Rhino model as a picture at its true position, as QGIS draws it.",
            "Rasters") { }
        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b21");

        protected override void RegisterInputParams(GH_InputParamManager inputs)
        {
            inputs.AddTextParameter("Raster", "R", "Name of a QGIS raster layer.", GH_ParamAccess.item);
            inputs.AddBooleanParameter("Run", "Go", "Acts when this turns true.", GH_ParamAccess.item, false);
        }

        protected override void RegisterOutputParams(GH_OutputParamManager outputs) =>
            outputs.AddTextParameter("Report", "R", "What happened.", GH_ParamAccess.item);

        protected override void SolveInstance(IGH_DataAccess data)
        {
            var name = "";
            if (!data.GetData(0, ref name)) return;
            Trigger(data, 1, 0, () => new { name }, "raster_to_rhino", result => Text(result, "report"));
        }
    }

    public class GeometryToRaster : TriggeredComponent
    {
        public GeometryToRaster() : base("Geometry to Raster", "To Raster",
            "Makes an elevation raster in QGIS from surfaces and meshes: the highest height in each cell.",
            "Rasters") { }
        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b22");

        protected override void RegisterInputParams(GH_InputParamManager inputs)
        {
            inputs.AddGeometryParameter("Geometry", "G", "Surfaces, solids and meshes, in model coordinates.",
                GH_ParamAccess.list);
            inputs.AddNumberParameter("Cell size", "S", "In map units.", GH_ParamAccess.item, 1.0);
            inputs.AddTextParameter("Name", "N", "Name of the new raster layer.", GH_ParamAccess.item,
                "grasshopper_heights");
            inputs.AddBooleanParameter("Run", "Go", "Acts when this turns true.", GH_ParamAccess.item, false);
        }

        protected override void RegisterOutputParams(GH_OutputParamManager outputs) =>
            outputs.AddTextParameter("Report", "R", "What happened.", GH_ParamAccess.item);

        protected override void SolveInstance(IGH_DataAccess data)
        {
            var shapes = new List<GeometryBase>();
            var spacing = 1.0;
            var name = "grasshopper_heights";
            if (!data.GetDataList(0, shapes)) return;
            data.GetData(1, ref spacing);
            data.GetData(2, ref name);
            Trigger(data, 3, 0,
                () => new { geometry = shapes.Where(s => s != null).Select(Wire.Encode).ToList(), spacing, name },
                "raster_from_geometry", result => Text(result, "report"));
        }
    }

    public class ImportShapefile : TriggeredComponent
    {
        public ImportShapefile() : base("Import Shapefile", "Import SHP",
            "Copies a .shp file into the link as a new layer, converted to the link's coordinate system, "
            + "and sends it to Rhino. The file is only read.", "Layers") { }
        public override Guid ComponentGuid => new Guid("5a1e0001-7c4d-4b8a-9f10-2d6e8c3a4b23");

        protected override void RegisterInputParams(GH_InputParamManager inputs)
        {
            inputs.AddTextParameter("File", "F", "Full path of the .shp file.", GH_ParamAccess.item);
            inputs.AddBooleanParameter("Run", "Go", "Acts when this turns true. Each run imports a new copy.",
                GH_ParamAccess.item, false);
        }

        protected override void RegisterOutputParams(GH_OutputParamManager outputs) =>
            outputs.AddTextParameter("Report", "R", "What happened.", GH_ParamAccess.item);

        protected override void SolveInstance(IGH_DataAccess data)
        {
            var path = "";
            if (!data.GetData(0, ref path)) return;
            Trigger(data, 1, 0, () => new { path }, "import_shapefile", result => Text(result, "report"));
        }
    }
}
