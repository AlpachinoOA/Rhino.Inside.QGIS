<div align="center">

# Rhino.Inside.QGIS

**Rhino 8 and Grasshopper inside QGIS, linked live in both directions.**

Draw in Rhino and it is on the map, with its attributes. Edit in QGIS and Rhino follows.

Free and open source · Windows · QGIS 3.40 LTR · Rhino 8

[Install](#install) · [Quick start](#quick-start) · [Grasshopper](#grasshopper) · [User guide](docs/USER-GUIDE.md) · [FAQ](#faq)

![The QGIS Link panel docked in Rhino: sync, object keys and the key list](docs/images/rhino-panel.png)

</div>

> [!NOTE]
> **Version 0.2.1, a test release.** The full test run in real QGIS and Rhino is not finished for this build (see the release notes), and it has had limited hands-on use. Keep backups of your work.

## Why

Design happens in Rhino. Site data, analysis and mapping happen in GIS. Moving between them by exporting files loses attributes, loses precision, and is out of date a minute later. Here both run in one program and share one set of objects.

## What is new in 0.2.1

- Rhino set to run on .NET Framework no longer shows "Error loading RhinoQgis.Rhino.rhp" (the plugin is for .NET 7 and newer, which the QGIS link always uses, and Rhino now skips it instead of failing).
- Setup no longer stops with "Access to the path ... is denied" when another program is still reading the files it has just unpacked.
- **Rhino 8.12 and newer** can install it. Only Rhino 8.32 has been tested; older releases should work but have not been run.

## What was new in 0.2.0

- **Compact mode** for big models: three QGIS layers instead of hundreds.
- **Much faster:** flat faces are single polygons, so large models import, draw and select far quicker.
- Deleting keys and fields syncs both ways; shapefile and raster exchange; QGIS Reference, a Live Table with a field calculator and QGIS styling in Grasshopper.
- One docked Rhino panel and a new setup window.

## Speed

Measured on one development PC with a 165 MB building model (about 2,300 linked objects on 264 Rhino layers), compact mode:

| | Before the speed work | 0.2.0 |
|---|---|---|
| New link | about 12 min | **about 50 s** |
| Redraw of all surfaces in 2D | 16.5 s | **1.5 s** |
| Peak memory | 5.3 GB | about 2 GB |
| Link file | 241 MB | 71 MB |

"Before" is the first version that could link the model (time and memory), and the first compact-mode build (redraw and file size). Your times depend on the model and the computer.

## What you get

| | |
|---|---|
| 🔁 **Live two-way link** | Points, curves, arcs, surfaces, Breps, meshes, SubD, blocks and more. Keys added, changed or deleted on one side show on the other. |
| 🗃️ **Compact mode** | Models with hundreds of Rhino layers become three QGIS layers, with a legend entry per Rhino layer. |
| ⬆️ **Top view that makes sense** | The QGIS map draws higher things on top, within each layer and between layers. |
| 📍 **Correct placement** | Any projected coordinate system, with an anchor that keeps your model near 0,0. QGIS coordinates were measured within 0.0001 mm up to 1,000 km out. |
| 🧱 **Nothing flattened away** | The exact Rhino geometry is stored with every feature, next to a shape QGIS can draw, query and analyse. |
| 🗂️ **An ordinary GeoPackage** | Open it in any QGIS project: layers, styles and 3D come along. |
| 🪟 **Panels on both sides** | A QGIS dock, and a docked Rhino panel with a key/value table, key list, layers and conflict review. |
| 📥 **Data in and out** | Shapefiles into the link or straight into Rhino with attributes as key-values. Rasters as placed pictures or elevation grids. |
| 🦗 **Grasshopper** | 35 components, an editable table with a field calculator, QGIS layer styling, and built-in examples. |

## Install

**You need:** Windows 10 or 11 (64-bit), [QGIS 3.40 LTR](https://qgis.org/download/), Rhino 8.12 or newer with your own Rhino licence (tested with 8.32 only), and the .NET 8 Desktop Runtime. This project contains no Rhino files.

1. Download `RhinoInsideQGIS-Setup-0.2.1.exe` from the [latest release](../../releases/latest), or [build it from source](#build-from-source).
2. Close QGIS and Rhino, then run it. No administrator rights are needed.

<div align="center"><img src="docs/images/setup.png" alt="The setup window: welcome, components and finish" width="900"></div>

The setup program is not code-signed yet, so Windows may warn you before it runs. It installs for your account only and comes with an uninstaller.

## Quick start

1. In QGIS, open the **Rhino.Inside** panel and press **Start Rhino**.
2. In Rhino's **QGIS Link** panel, press **New link from this model**. Choose a coordinate system and where the model's 0,0 is.
3. Draw. Objects and their key-values appear in QGIS while the link is live.
4. Edit a value in the QGIS attribute table and watch it change in Rhino.

### What syncs, and who may edit it

| Object | In QGIS you can |
|---|---|
| Points, lines, polylines, arcs, level planar polygons | edit attributes **and** shape |
| Surfaces, Breps, meshes, SubD, free-form curves, blocks and other Rhino types | edit attributes; the shape is edited in Rhino |

Details for every type: [geometry](docs/03-GEOMETRY.md) and [attributes](docs/04-ATTRIBUTES.md).

## Grasshopper

Open Grasshopper **from QGIS**, then place **QGIS Samples** and right-click it: each example is built on your canvas with an explanation.

| Group | Components |
|---|---|
| Layers | Query Layers, Add Layer, Layer Style Info, Shapefile |
| Features | Query Features, **QGIS Reference** (keeps hold of objects you pick), Feature Identity, Add Features, Delete Features, Filter Features, Select in QGIS |
| Attributes | **Live Table** (edit, sort, field calculator), Attribute Table, Write Attribute Table, Get Attributes, Set Attribute, Define Attribute, Attribute List |
| Style | Layer Style, Colour by Value, Colour From Key, Layer Labels, Layer 3D Style |
| Rasters | Raster to Rhino, Geometry to Raster, DEM to Mesh, Raster Sample |
| Coordinates and document | Map to Model, Model to Map, Convert Coordinates, Link Info, Active Extent |
| Saving | Preview Changes, Save QGIS Edits |

Components that write show a preview until **Apply** is on. Apply puts changes into QGIS; *Save after writing* or *Save QGIS Edits* keeps them in the file.

## How it works

Rhino is hosted inside the QGIS process ([Rhino.Inside](https://www.rhino3d.com/inside/)). Each linked object is **one QGIS feature with two forms**:

- the **exact Rhino geometry**, stored in a field, which rebuilds the object in Rhino;
- a **GIS shape** made from it (point, line or polygon with heights), used for display, selection and spatial analysis.

Sync compares both sides with what they looked like at the last sync, so changes travel the right way and real conflicts are shown to you instead of being overwritten. More: [overview](docs/00-OVERVIEW.md), [architecture](docs/02-ARCHITECTURE.md), [sync](docs/05-SYNC.md).

## FAQ

<details>
<summary><b>Why are my NURBS curves and surfaces shown as segments or faces?</b></summary>

QGIS 3.40 draws and processes geometry made of points, straight segments and circular arcs. A plugin cannot add a new geometry type that QGIS's drawing, snapping, analysis and file formats understand; those types are built into QGIS itself. So the exact NURBS geometry is kept inside the feature, untouched, and QGIS gets a copy that follows it closely. Arcs and circles stay true curves, and the curve accuracy can be set in millimetres.

A bundled NURBS evaluator could draw smoother pictures, but the rest of QGIS would still see segments. QGIS 4.0 adds a NURBS **curve** class ([QgsNurbsCurve](https://api.qgis.org/api/classQgsNurbsCurve.html)). This plugin targets 3.40 and does not use it yet, we have not confirmed that such curves survive saving to a GeoPackage, and the documentation read does not mention NURBS surfaces.
</details>

<details>
<summary><b>Can I share the GeoPackage with someone without Rhino?</b></summary>

Yes. They see ordinary layers with attributes, styles and 3D. The stored Rhino geometry is simply ignored. Save your QGIS edits first.
</details>

<details>
<summary><b>My model is far from 0,0 and Rhino looks glitchy.</b></summary>

Use **Place model on map** and keep the map positions: Rhino's 0,0 moves to your site, and coordinates stay exact.
</details>

More in the [troubleshooting section](docs/USER-GUIDE.md#troubleshooting).

## Known limits

- Windows only. One link and one Rhino document at a time.
- Rhino opened on its own on .NET Framework (Rhino's `SetDotNetRuntime` option) does not load the Rhino plugin or the Grasshopper components; switch it to .NET Core to use the panel there. The link started from QGIS is not affected.
- Delete and the common Ctrl shortcuts work in Rhino's viewports; other keyboard shortcuts may not, and wheel scrolling in Rhino panels can fail at times.
- Rhino runs on the same thread as QGIS, so long operations pause both. On a 14,400-object model a live edit paused both for about 0.4 s.
- Without compact mode, a model with hundreds of Rhino layers is slow to link: each becomes its own QGIS layer.
- The cause of one QGIS crash seen during hands-on use is still unknown.
- Importing shapefiles through Rhino needs Rhino to be opened from QGIS.

Current figures and the full list: [user guide](docs/USER-GUIDE.md#known-limits) and [requirement status](docs/13-TRACEABILITY.md).

## Build from source

Needs QGIS 3.40, Rhino 8 and the .NET SDK 9. The .NET projects compile against McNeel's `RhinoCommon` and `Grasshopper` 8.12 packages and the .NET 7 targeting packs; `dotnet/nuget.config` blocks downloads, so fetch them once by adding `--source https://api.nuget.org/v3/index.json` to the first build. The bundled Python packages go in `vendor/site` ([versions](tools/requirements.txt)). Run in order:

```powershell
dotnet build dotnet/RhinoQgis.Rhino/RhinoQgis.Rhino.csproj -c Release
```
```powershell
dotnet build dotnet/RhinoQgis.GH/RhinoQgis.GH.csproj -c Release
```
```powershell
python tools/build_zip.py
```
```powershell
python tools/build_installer.py
```

### Tests

```powershell
python -m unittest discover -s tests/unit -t .
```

The suites in `tests/e2e` drive a real QGIS with Rhino inside it, one per run, with QGIS closed beforehand:

```powershell
python spikes/m1_run_cycles.py 1 C:\temp\rq-test-profile g26
```

## Project layout

| Folder | Contents |
|---|---|
| `rhino_inside_qgis/` | the QGIS plugin: `core/` (sync logic, plain Python), `qgis_adapter/`, `rhino_adapter/`, `app/`, `ui_qgis/` |
| `dotnet/` | the Rhino panel plug-in and the Grasshopper components (C#) |
| `installer/`, `tools/` | the setup program and build scripts |
| `docs/` | specifications and the [user guide](docs/USER-GUIDE.md) |
| `tests/` | unit and end-to-end tests |

**Documents:** [overview](docs/00-OVERVIEW.md) · [requirements](docs/01-REQUIREMENTS.md) · [architecture](docs/02-ARCHITECTURE.md) · [geometry](docs/03-GEOMETRY.md) · [attributes](docs/04-ATTRIBUTES.md) · [sync](docs/05-SYNC.md) · [interfaces](docs/06-UI.md) · [milestones](docs/07-MILESTONES.md) · [verification](docs/08-VERIFICATION.md) · [Grasshopper](docs/09-GRASSHOPPER.md) · [installer](docs/10-INSTALLER.md) · [licensing](docs/11-LICENSING.md) · [status](docs/13-TRACEABILITY.md)

## Contributing

Bug reports and ideas are welcome as issues. Say what you clicked, what you expected and what happened; *Issues → Export diagnostics* makes a report without your geometry or attribute values. For code, keep `core/` free of QGIS and Rhino imports and add a test.

## Licence

Free and open source under [GPL-3.0](LICENSE). Third-party parts are listed in [THIRD_PARTY_NOTICES](THIRD_PARTY_NOTICES.md); more in [licensing](docs/11-LICENSING.md).

Rhino and Grasshopper are products of Robert McNeel & Associates. QGIS is a project of QGIS.org. This project is independent and not affiliated with either.
