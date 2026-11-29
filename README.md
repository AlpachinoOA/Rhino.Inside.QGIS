# Rhino.Inside.QGIS

**Rhino 8 and Grasshopper running inside QGIS, with a live two-way link.** Draw in Rhino and it appears on the map with its attributes; edit in QGIS and Rhino follows. Windows only.

> **Status: test build 0.1.0.** Checked by automated tests; broad hands-on testing is still to come, and it is [not release-ready](docs/13-TRACEABILITY.md#release-blockers). Keep backups.

![The QGIS Link panel docked in Rhino](docs/images/rhino-panel.png)

## What it does
- **Live link:** Rhino geometry (points, curves, arcs, surfaces, Breps, meshes, SubD, blocks and more) and its key-value attributes, both ways, stored in an ordinary GeoPackage. 3D styling and layer looks travel with the file.
- **Placed correctly:** any projected coordinate system, with an anchor that keeps the Rhino model near 0,0. QGIS coordinates were measured within 0.0001 mm up to 1,000 km out.
- **In Rhino:** a docked panel to sync, place the model, edit object keys as a table, manage the key list, and review conflicts.
- **Data in and out:** shapefile import (also without a link: each attribute becomes a Rhino key-value), rasters as positioned pictures or elevation rasters.
- **Grasshopper:** components to read and write layers, a **Live Table** with a field calculator, shapefile and raster tools, **styling of QGIS layers** (fill, lines, points, colour by value, labels, 3D), and a **QGIS Samples** component with explained examples.

## Requirements
Windows 10/11 (64-bit), QGIS 3.40 LTR, Rhino 8 (your own licence), .NET 8 Desktop Runtime. No Rhino files are part of this project.

## Install and start
1. Close QGIS and Rhino and run `RhinoInsideQGIS-Setup-<version>.exe` (build it as below).

   ![Setup](docs/images/setup.png)
2. In QGIS open the **Rhino.Inside** panel and press **Start Rhino**.
3. In the **QGIS Link** panel in Rhino press **New link from this model**, or create the link in QGIS.

The [user guide](docs/USER-GUIDE.md) covers everything else.

## Build from source
Needs QGIS 3.40, Rhino 8 and the .NET 8 SDK. The bundled Python packages go in `vendor/site` ([versions](spikes/requirements-m1.txt)).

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

## Tests
```powershell
python -m unittest discover -s tests/unit -t .
```
End-to-end suites (`tests/e2e`) drive a real QGIS with a hosted Rhino, one suite per run: `python spikes/m1_run_cycles.py 1 <new-empty-folder> g22`. Close QGIS first.

## Licence
See [LICENSE](LICENSE). Third-party parts: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Rhino and Grasshopper are products of Robert McNeel & Associates; QGIS is a project of QGIS.org. This project is not affiliated with either.

## Documents

| Document | Contents |
|---|---|
| [01 Requirements](docs/01-REQUIREMENTS.md) | Scope, requirements, non-goals |
| [02 Architecture](docs/02-ARCHITECTURE.md) | Hosting, bridge, modules, interfaces |
| [03 Geometry](docs/03-GEOMETRY.md) | Dual representation and per-type matrix |
| [04 Attributes](docs/04-ATTRIBUTES.md) | Key-value model and attribute list |
| [05 Sync](docs/05-SYNC.md) | Storage schema, identity, events, conflicts |
| [06 UI](docs/06-UI.md) | QGIS dock and Rhino panel |
| [07 Milestones](docs/07-MILESTONES.md) | Build order, acceptance tests, progress |
| [08 Verification](docs/08-VERIFICATION.md) | Assumptions to prove, risks, fallbacks |
| [09 Grasshopper](docs/09-GRASSHOPPER.md) | Components, tracking, attribute tables, Rhino.Inside.Revit patterns |
| [10 Installer](docs/10-INSTALLER.md) | Final setup `.exe` (later) |
| [11 Licensing](docs/11-LICENSING.md) | Sellability, GPL and McNeel terms |
| [12 Market](docs/12-MARKET.md) | Alternatives, demand, validation |
| [13 Traceability](docs/13-TRACEABILITY.md) | Status of every requirement, release blockers |
| [User guide](docs/USER-GUIDE.md) | Using the plugin, troubleshooting |
| [Third-party notices](THIRD_PARTY_NOTICES.md) | Dependency licenses |

## The core idea

QGIS has no native Brep or SubD geometry, and it cannot represent general NURBS surfaces. Converting these to GIS geometry loses information. So every linked object has two representations on **one QGIS feature**:

1. **Native payload:** the exact Rhino geometry, serialized into a field. It rebuilds the object in Rhino.
2. **GIS proxy:** an ordinary QGIS geometry (point, line or polygon, with Z) for display, selection, labelling and spatial analysis.

Simple types (points, polylines, planar polygons) can be edited from either side. Complex types are **edited in Rhino**; QGIS shows the proxy and can edit the attributes. See [03](docs/03-GEOMETRY.md).

## Decisions

| ID | Decision | Reason | Revisit if |
|---|---|---|---|
| D-01 | Host Rhino in the QGIS process: CPython → pythonnet → .NET 8 → RhinoCommon | Revit-like experience | M1 or M2 fails (use fallback F-1) |
| D-02 | Write our own host loader based on `rhinoinside` | The stock package starts Rhino without a window | The package gains a UI option |
| D-03 | Native payload plus proxy on the same feature | Both share QGIS edit buffer, undo and commit | Payload size is unworkable (V-12) |
| D-04 | GeoPackage is the supported linked store | Local file, BLOB fields, Z geometry, long field names | Another provider is requested |
| D-05 | Our own UUID is the identity | QGIS feature IDs can change on commit; Rhino IDs can change on copy or import | never |
| D-06 | Sync logic is pure Python, behind adapters | Testable without QGIS or Rhino; transport can be swapped | never |
| D-07 | QGIS writes go through the edit buffer | User keeps undo and commit control | never |
| D-08 | Projected CRS plus a stored local origin | Precision and correct units | Earth-anchor mode is added |
| D-09 | QGIS UI in PyQt; Rhino UI in Eto, then a small C# plugin for docking | Early UI without a build step | V-08 shows a plugin is needed from the start |
| D-10 | Grasshopper components in C#, going through the controller | Custom types, tracking, and one set of write rules | V-23 fails |
| D-11 | Ship a setup `.exe` last | Package only a working product | never |

## Glossary

| Term | Meaning |
|---|---|
| Link | A saved connection between one GeoPackage and one Rhino document, with its settings |
| Linked object | One Rhino object paired with one QGIS feature |
| Native payload | Exact serialized Rhino geometry |
| Proxy | Display geometry derived from the payload |
| Class A / B / C | Editable both sides / editable in Rhino only / QGIS reference or unsupported ([03](docs/03-GEOMETRY.md)) |
| Baseline | Hashes of both sides at the last successful sync |
| Edit buffer | QGIS uncommitted layer changes |

## References

- [Rhino.Inside.Revit v1.0](https://www.rhino3d.com/inside/revit/1.0/): main inspiration for user experience and Grasshopper behavior ([09](docs/09-GRASSHOPPER.md)).
- [Rhino.Inside-ArcGIS-Pro](https://github.com/nicoazel/Rhino.Inside-ArcGIS-Pro): experimental alpha, MIT. Only its README and add-in entry files were reviewed. We borrow: start Rhino on demand, separate core/GIS/Rhino/Grasshopper modules, layer pairing, stable IDs, preview before write, unload guards. Unlike QGIS, ArcGIS Pro is a .NET host.
- [ArcRhino](https://github.com/nicoazel/ArcRhino): AECTech 2019 hackathon bridge between Rhino and ArcGIS Pro; moves GIS points, lines and polygons into Rhino with their data attached. Reference only: GitHub shows no licence (checked 2026-11-29), so none of its code is used. Only its description and README were read.
- [rhino.inside-cpython](https://github.com/mcneel/rhino.inside-cpython) and [PyPI](https://pypi.org/project/rhinoinside/): 0.8.2 (June 2025) in the copy read; Windows, 64-bit.
- [RhinoCore API](https://developer.rhino3d.com/api/rhinocommon/type/rhino.runtime.inprocess.rhinocore/)
- [McNeel: Rhino.Inside QGIS thread](https://discourse.mcneel.com/t/rhino-inside-qgis/108198): no working result.
- [McNeel: Rhino.Inside for Rhino 8](https://discourse.mcneel.com/t/rhino-inside-for-rhino-8-and-wip/205360)
