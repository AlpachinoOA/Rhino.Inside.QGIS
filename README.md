<div align="center">

# Rhino.Inside.QGIS

**Rhino 8 and Grasshopper with QGIS: a live two-way link, and map files, coordinate systems and CAD files handled in Rhino on its own.**

Draw in Rhino and it is on the map, with its attributes. Edit in QGIS and Rhino follows.

Free and open source · Windows · QGIS 3.40 LTR · Rhino 8.12+

[Install](#install) · [Quick start](#quick-start) · [Comparison](#how-it-compares) · [Grasshopper](#grasshopper) · [User guide](docs/USER-GUIDE.md) · [FAQ](#faq)

![The QGIS Link panel docked in Rhino: sync, object keys and the key list](docs/images/rhino-panel.png)

</div>

> [!NOTE]
> **Version 0.3.0, a test release.** Checked by automated tests in real QGIS and Rhino 8.32; hands-on use has been limited. Keep backups. What is not finished or not tested is listed in [OPEN-ENDS](OPEN-ENDS.md).

## Why

Design happens in Rhino. Site data, analysis and mapping happen in GIS. Moving between them by exporting files loses attributes and precision, and is out of date a minute later. This project gives you three ways to work, all sharing one coordinate system per document:

| Way of working | What it is | Needs QGIS? |
|---|---|---|
| **Live link** | Rhino runs inside QGIS. Every linked object is one QGIS feature; edits travel both ways. | Yes: start Rhino from QGIS |
| **Map files in Rhino** | `RQImportGis` / `RQExportGis` (shapefile, GeoJSON, GeoPackage), `RQImportCad` / `RQExportCad` (DWG, DXF). Converted by PROJ, placed by the document's EPSG and Earth Anchor Point. | No |
| **Grasshopper** | 37 components: query and edit linked layers, style them in QGIS, set and read the document's coordinate system. | Most do; the *Coordinates* group does not |

## New in 0.3.0

- **Document coordinate system:** one EPSG code and origin per document, tied to Rhino's **Earth Anchor Point** (`RQProjectCrs`, the panel's Place tab, two Grasshopper components). New links start from it; a link's system becomes the document's.
- **Map files without QGIS:** shapefile, GeoJSON and GeoPackage in and out, with an import window that shows where the data will land and warns when it lands far out. Opens in Rhino's own File > Import and the panel.
- **DWG and DXF** placed by the same system, in and out. **Reproject layers** from the panel.
- **Exact positions:** points, lines and flat faces land in QGIS within a nanometre of Rhino (six unit and coordinate-system cases in the tests, one with no EPSG code). Round edges of flat faces are true arcs. Heights have their own vertical-system picker.
- **Updates, installer and speed:** an in-app **Update available** button (files checked against GitHub's SHA-256), Rhino 8.12 and newer, safer installs on other PCs, and a test runner that finishes the full suite in about 15 minutes.

## How it compares

Other tools solve neighbouring problems well. This table states what each is for, as documented in December 2026; check their pages for current detail ([Speckle QGIS docs](https://docs.speckle.systems/legacy/user/qgis), [Heron](https://food4rhino.com/en/app/heron)).

| | **Rhino.Inside.QGIS** | **Speckle** (connectors for QGIS, Rhino, Grasshopper) | **Heron** (Grasshopper add-on) |
|---|---|---|---|
| **Idea** | One QGIS feature per Rhino object, live, on one computer | A platform: send and receive versions through a Speckle server, between apps and people | Bring GIS data into Rhino with GDAL |
| **Rhino ⇄ QGIS** | Live, both directions | Send / receive snapshots | None (no QGIS) |
| **Account or server** | None (internet only for the optional update check) | Speckle account and server (cloud or self-hosted) | None |
| **Edit in QGIS, see it in Rhino** | Yes: attributes always; shape for points, lines, arcs, flat polygons | By receiving a new version | No |
| **Attributes** | Rhino key-values ↔ fields, both ways, with conflict review | Properties travel with the objects | GIS attributes become key-values on import |
| **Exact Rhino geometry** | Stored in every feature, beside a GIS shape | Converted when sent to QGIS layers | Imported as Rhino geometry; no round trip |
| **Coordinates** | EPSG + origin + Earth Anchor Point per document; PROJ; checked to a nanometre | Reprojects to the project CRS; offsets keep data near Rhino's origin | Earth Anchor Point; GDAL |
| **Files with no QGIS** | Shapefile, GeoJSON, GeoPackage, DWG, DXF in and out | Through the platform | Many vector formats in; shapefile, GeoJSON, KML, GML out |
| **Web data, tiles, OSM** | Not built in (QGIS has them) | Not its focus | A strength |
| **Version history, sharing, web viewer** | No | A strength | No |
| **Grasshopper** | Query, write, style, coordinate components | Send / receive components | Import and processing components |
| **Platform and licence** | Windows only; GPL-3.0, free | Open-source connectors; hosted service | Free; Windows and macOS |

Use this project when Rhino and QGIS run on one machine and you want them to stay in step with exact coordinates. Use Speckle to share versions across people and programs, and Heron when you mainly need GIS data inside Grasshopper (including OSM and web services). They can work side by side.

## Install

**You need:** Windows 10 or 11 (64-bit), [QGIS 3.40 LTR](https://qgis.org/download/), Rhino 8.12 or newer with your own licence (tested with 8.32 only), and the .NET 8 Desktop Runtime. This project contains no Rhino files.

1. Download `RhinoInsideQGIS-Setup-0.3.0.exe` from the [latest release](../../releases/latest), or [build it](#build-from-source).
2. Close QGIS and Rhino, then run it. No administrator rights are needed.

<div align="center"><img src="docs/images/setup.png" alt="The setup window: welcome, components and finish" width="900"></div>

The setup program is not code-signed, so Windows may warn you. It installs for your account only and has an uninstaller. Setup and QGIS's Settings tab can tell you when a newer release exists (nothing about you is sent).

## Quick start

**With QGIS (live link)**
1. In QGIS open the **Rhino.Inside** panel and press **Start Rhino**.
2. In Rhino's **QGIS Link** panel press **New link from this model** (it starts from the document's coordinate system if one is set).
3. Draw: objects and their key-values appear in QGIS. Edit a value in QGIS and watch it change in Rhino.

**Rhino on its own (no QGIS)**
1. Type `RQProjectCrs`: choose the EPSG code and where Rhino's 0,0,0 lies, and tick *Also set the Earth Anchor Point*.
2. Use **File > Import** (or `RQImportGis`, `RQImportCad`) and check the window: file system, Rhino's system, origin, and the line saying where the data lands.
3. Export with `RQExportGis` or `RQExportCad`. **Open QGIS** in the panel starts QGIS with your selection loaded.

**In Grasshopper**: place **QGIS Samples** and right-click it: each example is built on your canvas, with a real layer name filled in, steps in coloured groups and an explanation. **Project CRS** and **Set Project CRS** work without QGIS.

### What syncs, and who may edit it

| Object | In QGIS you can |
|---|---|
| Points, lines, polylines, arcs, level planar polygons | edit attributes **and** shape |
| Surfaces, Breps, meshes, SubD, free-form curves, blocks and other Rhino types | edit attributes; the shape is edited in Rhino |

Details: [geometry](docs/03-GEOMETRY.md), [attributes](docs/04-ATTRIBUTES.md).

## Coordinates and accuracy

- One **active coordinate system** per document, kept in the file and tied to the Earth Anchor Point (latitude, longitude and the direction of true north, so grid convergence is right). When it is not set you are asked each time.
- Positions are exact to about **0.5 nm** at a northing of 4,500 km, which is half the spacing of the numbers a computer stores. Tested against QGIS's own reader and PROJ results for metres, millimetres, centimetres, inches, international and US survey feet, and a local system with no EPSG code. Heights are checked the same way.
- Curved surfaces reach QGIS as small flat pieces whose vertices lie on the surface; flat faces with round edges keep true arcs. The exact geometry stays in the feature.

## Speed

Measured on one development PC with a 165 MB building model (about 2,300 linked objects on 264 Rhino layers), in compact mode:

| | First working version | Now |
|---|---|---|
| New link | about 12 min | **about 53 s** |
| Redraw of all surfaces in 2D | 16.5 s | **1.4 s** |
| Peak memory | 5.3 GB | about 2 GB |
| Link file | 241 MB | 75 MB |

Map files: 50,000 points came in or went out in under a second for each of the three formats. Your times depend on the model and computer. Features that load only when used (PROJ, SQLite) do not slow Rhino's start.

## Grasshopper

| Group | Components |
|---|---|
| Layers | Query Layers, Add Layer, Layer Style Info, Shapefile |
| Features | Query Features, **QGIS Reference**, Feature Identity, Add / Delete / Filter Features, Select in QGIS |
| Attributes | **Live Table** (edit, sort, field calculator), Attribute Table, Write Attribute Table, Get / Set / Define Attribute, Attribute List |
| Style | Layer Style, Colour by Value, Colour From Key, Layer Labels, Layer 3D Style |
| Rasters | Raster to Rhino, Geometry to Raster, DEM to Mesh, Raster Sample |
| Coordinates | **Project CRS**, **Set Project CRS**, Map to Model, Model to Map, Convert Coordinates, Link Info, Active Extent |
| Saving | Preview Changes, Save QGIS Edits |

Writing components preview until **Apply** is on. Geometry from QGIS Reference and Query Features carries the Rhino object's id, and keys are Rhino's own user text, so plug-ins such as Elefront see them.

## How it works

Rhino is hosted inside the QGIS process ([Rhino.Inside](https://www.rhino3d.com/inside/)). Each linked object is **one feature with two forms**: the exact Rhino geometry in a field, and a GIS shape made from it for display, selection and analysis. Sync compares both sides with what they looked like at the last sync, so changes travel the right way and conflicts are shown instead of overwritten. The map-file commands are a separate .NET library (readers and writers written for this project, PROJ and SQLite), loaded only when used. More: [overview](docs/00-OVERVIEW.md), [architecture](docs/02-ARCHITECTURE.md), [sync](docs/05-SYNC.md).

## FAQ

<details>
<summary><b>Why are my NURBS curves and surfaces shown as segments or faces?</b></summary>

QGIS 3.40 draws and processes points, straight segments and circular arcs; a plugin cannot add a geometry type that its drawing, snapping, analysis and file formats understand. So the exact geometry is kept inside the feature and QGIS gets a close copy. Arcs and circles stay true curves, and curve accuracy is set in millimetres. QGIS 4.0 adds a NURBS curve class; this plugin targets 3.40.
</details>

<details>
<summary><b>Can I share the GeoPackage with someone without Rhino?</b></summary>

Yes. They see ordinary layers with attributes, styles and 3D; the stored Rhino geometry is ignored. Save your QGIS edits first.
</details>

<details>
<summary><b>Can Rhino on its own be linked live to QGIS?</b></summary>

No: the live link needs Rhino started from QGIS. A Rhino on its own can still import and export map files and CAD files, and its panel's **Open QGIS** button starts QGIS with your selection.
</details>

<details>
<summary><b>My model is far from 0,0 and Rhino looks glitchy.</b></summary>

Set the origin near your site (`RQProjectCrs`, or *Place model on map* for a link): Rhino's 0,0 moves to the site and coordinates stay exact. The import window warns when data lands more than 20 km out.
</details>

More: [troubleshooting](docs/USER-GUIDE.md#troubleshooting).

## Known limits

- Windows only. One link and one Rhino document at a time. QGIS 3.40 LTR; Rhino 8.32 is the only version run so far.
- Rhino opened on .NET Framework skips the Rhino plugin, the map-file commands and the Grasshopper components (the QGIS link is not affected).
- Rhino shares QGIS's thread, so long operations pause both (a live edit paused both for about 0.4 s on a 14,400-object model).
- Solids are exported to map files as their footprint; meshes, SubDs and blocks are not exported (reported).
- DWG and DXF were tested with an ASCII DXF only.

The full list: [OPEN-ENDS](OPEN-ENDS.md) and the [user guide](docs/USER-GUIDE.md#known-limits).

## Build from source

Needs QGIS 3.40, Rhino 8 and the .NET SDK 9. The .NET projects compile against McNeel's `RhinoCommon` and `Grasshopper` 8.12 packages, `SharpProj.Core` and SQLite packages; `dotnet/nuget.config` blocks downloads, so fetch them once by adding `--source https://api.nuget.org/v3/index.json` to the first build. Bundled Python packages go in `vendor/site` ([versions](tools/requirements.txt)).

```powershell
dotnet build dotnet/RhinoQgis.Rhino/RhinoQgis.Rhino.csproj -c Release
dotnet build dotnet/RhinoQgis.GH/RhinoQgis.GH.csproj -c Release
python tools/build_zip.py
python tools/build_installer.py
```

### Tests

```powershell
python tools/run_tests.py          # unit and installer tests, then the quick QGIS + Rhino suites, three at a time
python tools/run_tests.py --all    # every suite (about 15 minutes)
```

Each suite starts its own QGIS and Rhino; close yours first. `python -m unittest discover -s tests/unit -t .` runs only the unit tests. A guard test fails if any model or map data, personal folder path or private e-mail address reaches the repository.

## Project layout

| Folder | Contents |
|---|---|
| `rhino_inside_qgis/` | the QGIS plugin: `core/` (plain Python), `qgis_adapter/`, `rhino_adapter/`, `app/`, `ui_qgis/` |
| `dotnet/` | the Rhino plug-in and commands, the Grasshopper components, and the map-file library (C#) |
| `installer/`, `tools/` | the setup program, build scripts and the test runner |
| `docs/` | specifications and the [user guide](docs/USER-GUIDE.md) |
| `tests/` | unit and end-to-end tests |

**Documents:** [open ends](OPEN-ENDS.md) · [overview](docs/00-OVERVIEW.md) · [requirements](docs/01-REQUIREMENTS.md) · [architecture](docs/02-ARCHITECTURE.md) · [geometry](docs/03-GEOMETRY.md) · [attributes](docs/04-ATTRIBUTES.md) · [sync](docs/05-SYNC.md) · [interfaces](docs/06-UI.md) · [Grasshopper](docs/09-GRASSHOPPER.md) · [installer](docs/10-INSTALLER.md) · [licensing](docs/11-LICENSING.md)

## Contributing

Bug reports and ideas are welcome as issues. Say what you clicked, what you expected and what happened; *Issues → Export diagnostics* makes a report without your geometry or attribute values. For code, keep `core/` free of QGIS and Rhino imports and add a test.

## Licence

Free and open source under [GPL-3.0](LICENSE). Third-party parts are in [THIRD_PARTY_NOTICES](THIRD_PARTY_NOTICES.md); see also [licensing](docs/11-LICENSING.md). Rhino and Grasshopper are products of Robert McNeel & Associates, QGIS of QGIS.org, Speckle of Speckle Systems and Heron of its author; this project is independent and not affiliated with any of them.
