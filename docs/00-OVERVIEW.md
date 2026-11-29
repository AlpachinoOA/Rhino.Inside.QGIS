# 00 Overview

Design background: the core idea, the decisions taken, terms and sources.

## The core idea

QGIS has no native Brep or SubD geometry, and it cannot represent general NURBS surfaces. Converting these to GIS geometry loses information. So every linked object has two representations on **one QGIS feature**:

1. **Native payload:** the exact Rhino geometry, serialized into a field. It rebuilds the object in Rhino.
2. **GIS proxy:** an ordinary QGIS geometry (point, line or polygon, with Z) for display, selection, labelling and spatial analysis.

Simple types (points, polylines, planar polygons) can be edited from either side. Complex types are **edited in Rhino**; QGIS shows the proxy and can edit the attributes. See [03](03-GEOMETRY.md).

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
| Class A / B / C | Editable both sides / editable in Rhino only / QGIS reference or unsupported ([03](03-GEOMETRY.md)) |
| Baseline | Hashes of both sides at the last successful sync |
| Edit buffer | QGIS uncommitted layer changes |

## References

- [Rhino.Inside.Revit v1.0](https://www.rhino3d.com/inside/revit/1.0/): main inspiration for user experience and Grasshopper behavior ([09](09-GRASSHOPPER.md)).
- [Rhino.Inside-ArcGIS-Pro](https://github.com/nicoazel/Rhino.Inside-ArcGIS-Pro): experimental alpha, MIT. Only its README and add-in entry files were reviewed. We borrow: start Rhino on demand, separate core/GIS/Rhino/Grasshopper modules, layer pairing, stable IDs, preview before write, unload guards. Unlike QGIS, ArcGIS Pro is a .NET host.
- [ArcRhino](https://github.com/nicoazel/ArcRhino): AECTech 2019 hackathon bridge between Rhino and ArcGIS Pro; moves GIS points, lines and polygons into Rhino with their data attached. Reference only: GitHub shows no licence (checked 2026-11-29), so none of its code is used. Only its description and README were read.
- [rhino.inside-cpython](https://github.com/mcneel/rhino.inside-cpython) and [PyPI](https://pypi.org/project/rhinoinside/): 0.8.2 (June 2025) in the copy read; Windows, 64-bit.
- [RhinoCore API](https://developer.rhino3d.com/api/rhinocommon/type/rhino.runtime.inprocess.rhinocore/)
- [McNeel: Rhino.Inside QGIS thread](https://discourse.mcneel.com/t/rhino-inside-qgis/108198): no working result.
- [McNeel: Rhino.Inside for Rhino 8](https://discourse.mcneel.com/t/rhino-inside-for-rhino-8-and-wip/205360)
