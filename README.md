# Rhino.Inside.QGIS

Rhino 8 and Grasshopper running **inside the QGIS process**, with a **live two-way link** between QGIS layers and Rhino objects, covering Rhino geometry types (Brep, Mesh, SubD, points, curves, lines and more) and their **key-value attributes**, with a **UI in both applications**.

Status: **M1–M9 passed on automated tests** (hands-on testing deferred to the end). The live link works both ways with all supported Rhino geometry and key-value attributes. Edits sync in under 0.5 s on small links and 1.4–2.6 s with 10,000 objects. A dockable Rhino panel with RQ commands is optional. Grasshopper has 14 QGIS components with tracking. Technical hardening (M10) is done, but **it is not release-ready** ([blockers](docs/13-TRACEABILITY.md#release-blockers)). Progress: [milestones](docs/07-MILESTONES.md#progress-tracker).

## Documents

| Document | Contents |
|---|---|
| [CLAUDE.md](CLAUDE.md) | Entry point and rules for AI agents |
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

## Environment (checked on the development machine, 2026-11-28)

| Component | Version |
|---|---|
| OS | Windows 11 |
| QGIS | 3.40.15 LTR (Qt5, Python 3.12) |
| Rhino | 8.32.26160.13001 |
| .NET Desktop Runtime | 8.0.31 (9.x also installed) |
| pythonnet, rhinoinside | not in QGIS site-packages; pinned in [requirements](spikes/requirements-m1.txt), installed to `vendor/site` |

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
- [rhino.inside-cpython](https://github.com/mcneel/rhino.inside-cpython) and [PyPI](https://pypi.org/project/rhinoinside/): 0.8.2 (June 2025) in the copy read; Windows, 64-bit.
- [RhinoCore API](https://developer.rhino3d.com/api/rhinocommon/type/rhino.runtime.inprocess.rhinocore/)
- [McNeel: Rhino.Inside QGIS thread](https://discourse.mcneel.com/t/rhino-inside-qgis/108198): no working result.
- [McNeel: Rhino.Inside for Rhino 8](https://discourse.mcneel.com/t/rhino-inside-for-rhino-8-and-wip/205360)
